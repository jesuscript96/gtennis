"""Recordatorios del ciclo de informes de Competición de tardes (27/10/2026).

Una vez al día (lo llama el programador): a quien evalúa se le recuerda la
primera evaluación de un jugador nuevo a la semana de su alta, y la siguiente
a los 75 días («toca pronto») y a los 90 («vencido») de validar el último; a
los 90 se avisa también a quien valida. Cada recordatorio se da una sola vez
(`RecordatorioInforme`) y se agrupa en un aviso por persona con la lista de
jugadores, para no llenar la bandeja de avisos.
"""
from collections import defaultdict
from datetime import date

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone

from academy.models import Aviso, Jugador
from academy.permissions import usuarios_direccion, usuarios_valida_informes, ve_informes

from . import informes
from .models import AsignacionFisica, AsignacionInforme, Informe, RecordatorioInforme

SIN_ALTA = date(2000, 1, 1)
ETAPA = {"primera": RecordatorioInforme.Etapa.PRIMERA, "pronto": RecordatorioInforme.Etapa.D75,
         "vencido": RecordatorioInforme.Etapa.D90}


def _jugadores():
    hoy = timezone.localdate()
    from django.db.models import Q
    return (Jugador.objects.filter(escuela__solo_informes=True)
            .filter(Q(fecha_baja__isnull=True) | Q(fecha_baja__gte=hoy)).select_related("escuela"))


def _jugadores_alto_rendimiento():
    hoy = timezone.localdate()
    from django.db.models import Q
    return (Jugador.objects.filter(activo=True, invitaciones__isnull=True).exclude(escuela__solo_informes=True)
            .filter(Q(fecha_baja__isnull=True) | Q(fecha_baja__gte=hoy))
            .select_related("entrenador_responsable__user").prefetch_related("cogestores__user"))


def revisar(hoy=None):
    """Da los recordatorios que tocan hoy. Devuelve cuántos jugadores entraron."""
    hoy = hoy or timezone.localdate()
    por_usuario = defaultdict(lambda: defaultdict(list))  # usuario -> etapa -> [nombres]
    usuarios = {}
    nuevos = 0
    validadores = usuarios_valida_informes()
    # Sin entrenador asignado, el recordatorio va al coordinador para que lo reparta.
    sin_asignar = informes.coordinadores() or informes.evaluadores_tenis_por_defecto()
    asignados = dict(AsignacionInforme.objects.filter(evaluador__is_active=True)
                     .values_list("jugador_id", "evaluador_id"))
    # La física, al preparador asignado (19/11/2026); sin asignar, a todo el
    # equipo de física de tardes, como antes del reparto.
    fisicos = informes.preparadores()
    fisico_de = dict(AsignacionFisica.objects.filter(evaluador__is_active=True)
                     .values_list("jugador_id", "evaluador_id"))
    externos = informes.externos()  # hacen la física por su cuenta (18/12/2026)
    for j in _jugadores():
        c = informes.ciclo(j, hoy)
        if c["estado"] not in ETAPA:
            continue
        # Si ya hay un informe en marcha después del último validado, no hace falta recordar.
        abierto = informes.informe_abierto(j, crear=False)
        if abierto is not None and (abierto.tenis_id or abierto.fisica_id):
            continue
        # Fecha fija de cada ciclo (alta o última validación); sin alta, una fija
        # para que el «primer informe» se recuerde una vez y no cada día.
        referencia = c["desde"] or SIN_ALTA
        try:
            with transaction.atomic():
                RecordatorioInforme.objects.create(jugador=j, etapa=ETAPA[c["estado"]], referencia=referencia)
        except IntegrityError:
            continue  # ya recordado
        nuevos += 1
        if j.id in externos:
            destinatarios = []
        elif j.id in fisico_de:
            destinatarios = [(fisico_de[j.id], c["estado"])]
        else:
            destinatarios = [(u, c["estado"]) for u in fisicos]
        if j.id in asignados:
            destinatarios.append((asignados[j.id], c["estado"]))
        else:
            destinatarios += [(u, "sin_asignar") for u in sin_asignar]
        if c["estado"] == "vencido":
            destinatarios += [(u, c["estado"]) for u in validadores]
        for u, etapa in destinatarios:
            if u is None:
                continue
            if isinstance(u, int):
                u = usuarios.get(u) or get_user_model().objects.get(pk=u)
            usuarios[u.pk] = u
            if j.nombre not in por_usuario[u.pk][etapa]:
                por_usuario[u.pk][etapa].append(j.nombre)
    # Alto rendimiento (10/11/2026, decisión 12): mismo ciclo de 75 y 90 días
    # desde su último informe validado, a quien le gestiona (su columna de
    # Grupos). Sin informe validado todavía no se recuerda nada: así no salta
    # un aviso por cada alumno el primer día (el club no quiere ese aviso
    # inicial, 12/11/2026). Lo vencido o sin gestor, también a dirección, que
    # es quien valida los de Alto rendimiento.
    direccion = usuarios_direccion()
    for j in _jugadores_alto_rendimiento().distinct():
        if informes.ultimo_validado(j) is None:
            continue
        c = informes.ciclo(j, hoy)
        if c["estado"] not in ("pronto", "vencido"):
            continue
        abierto = informes.informe_abierto(j, crear=False)
        if abierto is not None and abierto.tenis_id:
            continue
        try:
            with transaction.atomic():
                RecordatorioInforme.objects.create(jugador=j, etapa=ETAPA[c["estado"]], referencia=c["desde"])
        except IntegrityError:
            continue
        nuevos += 1
        gestores = [e.user for e in [j.entrenador_responsable, *j.cogestores.all()]
                    if e is not None and e.user_id and e.user.is_active]
        destinatarios = [(u, c["estado"]) for u in gestores]
        if c["estado"] == "vencido" or not gestores:
            destinatarios += [(u, c["estado"]) for u in direccion]
        # Y a quien tenga asignada su física (19/11/2026), aunque sea opcional.
        if j.id in fisico_de:
            destinatarios.append((fisico_de[j.id], c["estado"]))
        for u, etapa in destinatarios:
            if isinstance(u, int):
                u = usuarios.get(u) or get_user_model().objects.get(pk=u)
            usuarios[u.pk] = u
            if j.nombre not in por_usuario[u.pk][etapa]:
                por_usuario[u.pk][etapa].append(j.nombre)
    textos = {
        "primera": ("Toca el primer informe", "Jugadores de Competición de tardes que aún no tienen informe"),
        "pronto": ("Toca pronto el siguiente informe", "Han pasado 75 días desde su último informe"),
        "vencido": ("Informe vencido", "Han pasado 90 días desde su último informe"),
        "sin_asignar": ("Informe por hacer y sin entrenador",
                        "Tienen el informe por hacer y aún no tienen entrenador asignado"),
    }
    for uid, etapas in por_usuario.items():
        for etapa, nombres in etapas.items():
            titulo, explica = textos[etapa]
            lista = ", ".join(nombres[:12]) + (f" y {len(nombres) - 12} más" if len(nombres) > 12 else "")
            # Cada uno, a la pantalla que puede abrir: el entrenador de Alto
            # rendimiento no entra en Informes; su parte se hace en Evaluaciones.
            # El preparador físico, a su lista de jugadores (19/11/2026).
            if getattr(usuarios[uid], "is_preparador", False):
                donde = "Evaluaciones físicas › Jugadores"
            else:
                # Desde el 10/12/2026 la lista se llama «Por hacer» en Informes
                # (pestaña Jugadores), en tardes y en Alto rendimiento.
                donde = ("Rendimiento → Informes › Jugadores › Por hacer" if ve_informes(usuarios[uid])
                         else "Rendimiento → Evaluaciones")
            Aviso.objects.create(usuario=usuarios[uid], tipo=Aviso.Tipo.GENERAL,
                                 titulo=f"{titulo}: {len(nombres)} jugador{'es' if len(nombres) != 1 else ''}",
                                 mensaje=f"{explica}: {lista}. Lo tienes en {donde}.")
    return nuevos


# --- Reunión con el jugador (02/12/2026) ---------------------------------------
# Con el informe validado, el entrenador que hizo el tenis se reúne con el
# jugador. Se le recuerda: a los 7 días de validar si aún no ha puesto fecha;
# el día de la reunión; el día siguiente si no la ha confirmado; y a los 14
# días sin reunión, también al head coach (en tardes, a quien coordina).

REUNION_SIN_FECHA = 7
REUNION_VENCIDA = 14


def _head_coaches_reunion(inf):
    if inf.circuito == "tardes":
        coaches = informes.coordinadores()
    else:
        coaches = informes.head_coaches_de(inf.jugador)
    if not coaches and inf.validado_por is not None and inf.validado_por.is_active:
        coaches = [inf.validado_por]
    return coaches


def revisar_reuniones(ahora=None):
    """Da los recordatorios de reunión que tocan. Cada uno, una sola vez
    (`RecordatorioReunion`), agrupado en un aviso por persona. Devuelve
    cuántos recordatorios nuevos ha dado."""
    from .models import RecordatorioReunion

    Etapa = RecordatorioReunion.Etapa
    ahora = timezone.localtime(ahora or timezone.now())
    hoy = ahora.date()
    por_usuario = defaultdict(lambda: defaultdict(list))  # usuario -> etapa -> [textos]
    usuarios = {}
    nuevos = 0
    pendientes = (Informe.objects.filter(estado=Informe.Estado.VALIDADO, reunion_hecha_en__isnull=True,
                                         validado_en__isnull=False)
                  .select_related("jugador__escuela", "jugador__entrenador_responsable__user", "tenis__evaluador",
                                  "validado_por")
                  .order_by("validado_en", "id"))
    for inf in pendientes:
        if not inf.falta_reunion:
            continue  # invitados y lo enviado antes de que hubiera reunión
        ent = informes.entrenador_reunion(inf)
        if ent is not None and not ent.is_active:
            ent = None
        # Si el jugador ha cambiado de entrenador desde la evaluación, también
        # el de ahora, que puede hacer la reunión (21/12/2026).
        quienes = [u for u in (ent, informes.responsable_reunion(inf)) if u is not None]
        dias = (hoy - timezone.localtime(inf.validado_en).date()).days
        toca = []  # (etapa, referencia, [(usuario, clave del texto, texto)])
        nombre = inf.jugador.nombre
        if inf.reunion_prevista:
            prevista = timezone.localtime(inf.reunion_prevista)
            if prevista.date() == hoy and quienes:
                toca.append((Etapa.HOY, prevista.date(),
                             [(u, "hoy", f"{nombre} a las {prevista:%H:%M}") for u in quienes]))
            elif prevista.date() < hoy and quienes:
                toca.append((Etapa.CONFIRMAR, prevista.date(), [(u, "confirmar", nombre) for u in quienes]))
        elif REUNION_SIN_FECHA <= dias < REUNION_VENCIDA and quienes:
            toca.append((Etapa.D7, timezone.localtime(inf.validado_en).date(), [(u, "d7", nombre) for u in quienes]))
        if dias >= REUNION_VENCIDA:
            quien = inf.tenis.nombre_evaluador if inf.tenis_id and inf.tenis.nombre_evaluador else "sin entrenador"
            avisar = [(u, "d14", nombre) for u in quienes]
            avisar += [(u, "d14_coach", f"{nombre} ({quien})") for u in _head_coaches_reunion(inf)
                       if all(u.pk != q.pk for q in quienes)]
            toca.append((Etapa.D14, timezone.localtime(inf.validado_en).date(), avisar))
        for etapa, referencia, avisar in toca:
            try:
                with transaction.atomic():
                    RecordatorioReunion.objects.create(informe=inf, etapa=etapa, referencia=referencia)
            except IntegrityError:
                continue  # ya recordado
            nuevos += 1
            for u, clave, texto in avisar:
                usuarios[u.pk] = u
                por_usuario[u.pk][clave].append(texto)
    textos = {
        "hoy": ("Hoy tienes reunión con el jugador",
                "Hoy te reúnes para comentar su informe con: {lista}. Cuando la hayas hecho, confírmalo en {donde}."),
        "confirmar": ("¿Hiciste la reunión?",
                      "Tenías reunión para comentar el informe con: {lista}. Si ya la has hecho, confírmalo en "
                      "{donde}; si no, pon otra fecha. Hasta que la confirmes no se envía a la familia."),
        "d7": ("Informe validado sin fecha de reunión",
               "Hace una semana que se validó y aún no tiene fecha de reunión con el jugador: {lista}. "
               "Ponla en {donde}."),
        "d14": ("Reunión pendiente desde hace dos semanas",
                "Aún no consta la reunión para comentar el informe con: {lista}. Hasta que la confirmes en "
                "{donde} no se envía a la familia."),
        "d14_coach": ("Reuniones con jugadores sin hacer",
                      "Hace dos semanas que se validaron y aún no consta la reunión del entrenador con el jugador: "
                      "{lista}. Los tienes en Rendimiento → Informes; si hace falta, puedes enviarlos sin esperar."),
    }
    for uid, claves in por_usuario.items():
        for clave, lista in claves.items():
            titulo, mensaje = textos[clave]
            donde = "Rendimiento → Evaluaciones"
            Aviso.objects.create(usuario=usuarios[uid], tipo=Aviso.Tipo.GENERAL,
                                 titulo=titulo if len(lista) == 1 else f"{titulo} ({len(lista)})",
                                 mensaje=mensaje.format(lista=", ".join(lista), donde=donde))
    return nuevos
