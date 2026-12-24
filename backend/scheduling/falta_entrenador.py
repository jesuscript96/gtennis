"""La falta de un entrenador con el cuadrante ya hecho (24/12/2026).

Hasta ahora solo se guardaba en su calendario y él seguía puesto en su pista,
sin que nadie lo supiera. Ahora se le quita al momento de lo que todavía no ha
empezado, lo apunte él, su head coach o dirección, y se avisa con quién está
libre a esa hora. Los jugadores no se mueven y el sustituto lo pone una
persona. Al borrar la falta no se le recoloca: puede haber ya otro en su sitio.
"""
from collections import defaultdict
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from academy.models import (
    Aviso, Coach, Entrenador, HorarioEntrenador, Turno, VacacionesEntrenador,
)

from .avisos_corte import DIAS_CORTOS, _quien, destinatarios_direccion
from .corte import lunes_y_dia
from .models import Asignacion, Semana


def _por_empezar(fecha, turno, local):
    return fecha > local.date() or (
        fecha == local.date() and turno.horas(fecha)[0] > local.time())


def _filas(v, local):
    """Lo puesto en el cuadrante en las fechas de la falta que aún no ha
    empezado: [(fecha, asignación)]."""
    desde = max(v.fecha_inicio, local.date())
    if v.fecha_fin < desde:
        return []
    qs = Asignacion.objects.filter(
        semana__fecha_inicio__gte=lunes_y_dia(desde)[0],
        semana__fecha_inicio__lte=v.fecha_fin,
    ).select_related("semana", "turno", "pista__sede").order_by(
        "semana__fecha_inicio", "dia", "turno__orden", "pista__sede__es_satelite",
        "pista__numero")
    out = []
    for a in qs:
        fecha = a.semana.fecha_inicio + timedelta(days=a.dia)
        if (desde <= fecha <= v.fecha_fin and v.afecta_turno(a.turno, fecha)
                and _por_empezar(fecha, a.turno, local)):
            out.append((fecha, a))
    return out


def _del_dia(fecha):
    """(faltas, jornada) de los entrenadores ese día, como los pide el motor."""
    faltas = defaultdict(list)
    for v in VacacionesEntrenador.objects.filter(
            fecha_inicio__lte=fecha, fecha_fin__gte=fecha):
        faltas[v.entrenador_id].append(v)
    jornada = {(h.entrenador_id, h.dia): (h.manana, h.tarde)
               for h in HorarioEntrenador.objects.filter(dia=fecha.weekday())}
    return faltas, jornada


def _puede(c, turno, fecha, faltas, jornada):
    from engine.service import motivo_no_disponible

    return motivo_no_disponible(
        c, fecha.weekday(), turno, fecha, faltas, jornada, {}) is None


def libres(fecha, turno):
    """Los que pueden dar esa franja y no están en otra pista a esa hora. Los
    de banquillo, al final."""
    lunes, dia = lunes_y_dia(fecha)
    ini, fin = turno.horas(fecha)
    pisan = [t.id for t in Turno.objects.all()
             if t.horas(fecha)[0] < fin and t.horas(fecha)[1] > ini]
    ocupados = set(Asignacion.objects.filter(
        semana__fecha_inicio=lunes, dia=dia, turno_id__in=pisan,
        entrenador__isnull=False).values_list("entrenador_id", flat=True))
    faltas, jornada = _del_dia(fecha)
    return [c for c in Entrenador.objects.filter(activo=True).order_by("reserva", "solo_manual", "nombre")
            if c.id not in ocupados and _puede(c, turno, fecha, faltas, jornada)]


def _dia(fecha):
    return f"{DIAS_CORTOS[fecha.weekday()]} {fecha.day}"


def _pista(p):
    return f"pista {p.numero}" + (f" ({p.sede.nombre})" if p.sede.es_satelite else "")


def _avisar(entrenador, titulo, mensaje):
    """A dirección y a los head coaches del entrenador, también si lo ha
    apuntado uno de ellos: el aviso lleva lo que hay que arreglar."""
    usuarios = {u.id: u for u in destinatarios_direccion()}
    for coach in Coach.objects.filter(
            activo=True, user__is_active=True, entrenadores=entrenador).select_related("user"):
        usuarios[coach.user_id] = coach.user
    for u in usuarios.values():
        Aviso.objects.create(usuario=u, tipo=Aviso.Tipo.CORTE,
                             titulo=titulo[:160], mensaje=mensaje)


@transaction.atomic
def al_declarar(v, usuario=None, antes=None):
    """Quita al entrenador de las pistas que tapa la falta `v` y avisa. Con
    `antes` (cómo estaba la falta al editarla) solo mira lo que se ha añadido:
    a quien dirección volvió a poner sabiéndolo no se le quita otra vez.
    Devuelve los huecos: [(fecha, turno, pista)]."""
    from .historial import registrar

    # La asistencia distingue así «se le quitó, y si está es que le volvieron
    # a poner» de las faltas de antes, que no tocaban el cuadrante.
    if not v.quita_pistas:
        v.quita_pistas = True
        v.save(update_fields=["quita_pistas"])

    local = timezone.localtime(timezone.now())
    # Dirección puede estar moviendo la misma semana: se espera a que acabe.
    list(Semana.objects.select_for_update(no_key=True).filter(
        fecha_inicio__gte=lunes_y_dia(v.fecha_inicio)[0], fecha_inicio__lte=v.fecha_fin))
    suyas = [(f, a) for f, a in _filas(v, local) if a.entrenador_id == v.entrenador_id
             and not (antes and antes.cubre(f) and antes.afecta_turno(a.turno, f))]
    if not suyas:
        return []
    ent = v.entrenador
    for semana_id in dict.fromkeys(a.semana_id for _f, a in suyas):
        registrar(semana_id, f"Quitar a {ent.nombre} de sus pistas (ha declarado falta)", usuario)
    # Sin marcarlas como puestas a mano: si se rehace el día, el motor puede
    # ponerles entrenador.
    Asignacion.objects.filter(pk__in=[a.pk for _f, a in suyas]).update(entrenador=None)

    huecos = list({(f, a.turno_id, a.pista_id): (f, a.turno, a.pista) for f, a in suyas}.values())
    lineas = []
    for fecha, turno, pista in huecos:
        nombres = ", ".join(c.nombre for c in libres(fecha, turno))
        lineas.append(f"{_dia(fecha)}, {turno.codigo}, {_pista(pista)}. "
                      + (f"Libres: {nombres}." if nombres else "No hay nadie libre a esa hora."))
    dias = list(dict.fromkeys(_dia(f) for f, _t, _p in huecos))
    cuando = dias[0] if len(dias) == 1 else f"{dias[0]} a {dias[-1]}"
    n = len(huecos)
    motivo = f" ({v.motivo})" if v.motivo else ""
    _avisar(ent, f"{ent.nombre} no viene: {cuando} · "
                 + ("1 pista sin entrenador" if n == 1 else f"{n} pistas sin entrenador"),
            f"Lo ha apuntado {_quien(usuario)}{motivo}. Se le ha quitado del cuadrante y los "
            f"jugadores siguen en su pista. Hay que poner a otro a mano:\n" + "\n".join(lineas))
    return huecos


@transaction.atomic
def al_quitar(v, usuario=None):
    """La falta `v` se ha borrado o acortado (ya guardado): si vuelve a poder
    en alguna franja que ya está montada y no tiene pista, se avisa."""
    local = timezone.localtime(timezone.now())
    ent, dias, franjas = v.entrenador, {}, defaultdict(list)
    if not ent.activo:
        return
    puestas = _filas(v, local)
    ocupadas = {(f, a.turno_id) for f, a in puestas if a.entrenador_id == ent.id}
    for fecha, a in puestas:
        if fecha not in dias:
            dias[fecha] = _del_dia(fecha)
        if (fecha, a.turno_id) not in ocupadas and _puede(ent, a.turno, fecha, *dias[fecha]):
            sin = franjas[(fecha, a.turno.codigo)]
            if a.entrenador_id is None and a.pista not in sin:
                sin.append(a.pista)
    if not franjas:
        return
    lineas = [f"{_dia(f)}, {codigo}" + (
        ". Sin entrenador: " + ", ".join(_pista(p) for p in sin) if sin else "") + "."
        for (f, codigo), sin in franjas.items()]
    unicos = list(dict.fromkeys(_dia(f) for f, _c in franjas))
    cuando = unicos[0] if len(unicos) == 1 else f"{unicos[0]} a {unicos[-1]}"
    _avisar(ent, f"{ent.nombre} vuelve a estar disponible: {cuando}",
            f"{_quien(usuario)} ha quitado su falta. No se le ha vuelto a poner en el "
            f"cuadrante: si hace falta, hay que ponerle a mano. Puede en:\n" + "\n".join(lineas))
