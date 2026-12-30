"""El correo del día 1 a las familias con sus torneos (25/11/2026).

Cada mes, el día 1, se prepara un correo por jugador que tenga torneos ese mes
o el siguiente (si sale con el mes ya empezado, lo que queda de él y los dos
siguientes): los torneos (confirmados y por confirmar, cada uno marcado),
con la fecha de cierre de inscripción destacada si aún no ha pasado, y al
final las normas de torneos de G Tenis. Sale cuando lo valida su head coach o
dirección; hasta entonces se enseña con los datos del momento, y al validarlo
se guarda tal cual y eso es lo que se envía (el programador lo manda en el
minuto siguiente, con el PDF del jugador adjunto).

Además, el head coach (o dirección) puede mandar cuando quiera el calendario a
las familias de un grupo, por ejemplo tras un cambio (11/12/2026): un correo
igual, que dice que es una actualización, ya validado (`mandar_al_grupo`). Y a
una sola familia, desde la página del jugador, entrene ahora o esté de baja
(16/12/2026, Iván; `mandar_al_jugador`).

Destinatarios e idioma, los mismos que los informes: el correo de la ficha y
el segundo de «Datos de la familia»; si la familia es de inglés, en inglés.
Las respuestas van a gestion@ y a su head coach.

Por dónde (21/12/2026): en alto rendimiento, por WhatsApp a los móviles de la
familia con permiso, con el mismo PDF, y solo por ahí; si no tiene ninguno, o
si el WhatsApp no le llega a nadie (falla, o en un día Meta no dice que se haya
entregado), por correo. En Competición de tardes, por correo como siempre.
"""
import logging
from datetime import date, timedelta

from django.db import transaction
from django.utils import timezone

from django.db.models import Q

from academy import envios
from academy.models import Aviso, Jugador, q_sin_baja
from academy.permissions import es_coach, es_direccion

from . import circuito, pdf
from .models import CorreoTorneos, EnvioGrupo, NormasTorneos, Participante, Torneo
from .por_jugador import _fecha, ficha, resumen, torneos_de

log = logging.getLogger(__name__)

PLANTILLA = pdf.PLANTILLA.parent / "correo.html"
HORA_GENERAR = 8  # el día 1, a partir de las 8:00


class CorreoError(Exception):
    """Algo que el usuario tiene que saber (se devuelve como 400)."""


def primero_de_mes(d):
    return d.replace(day=1)


def mes_siguiente(d):
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1)


def fin_del_tramo(mes, hoy=None):
    """Hasta dónde llega el correo de `mes`. El día 1, ese mes y el siguiente;
    con el mes ya empezado (desde el día 2), lo que queda de él y los dos
    siguientes (Sergio, 10/12/2026: que la familia vea siempre dos meses por
    delante). Se cuenta desde el día en que se prepara o se valida."""
    desde = _desde(mes, hoy)
    fin = primero_de_mes(desde)
    for _ in range(2 if desde.day == 1 else 3):
        fin = mes_siguiente(fin)
    return fin - timedelta(days=1)


def _desde(mes, hoy=None):
    """El día 1 es el propio mes; si se prepara o valida más tarde, desde hoy:
    a la familia no se le cuentan torneos que ya han terminado."""
    return max(mes, hoy or timezone.localdate())


def meses_del_tramo(desde, hasta):
    """El primer día de cada mes que toca el tramo."""
    out, m = [], primero_de_mes(desde)
    while m <= hasta:
        out.append(m)
        m = mes_siguiente(m)
    return out


def _torneos(jugador, mes):
    return torneos_de(jugador, desde=_desde(mes), hasta=fin_del_tramo(mes))


def jugadores_con_torneos(mes):
    """Los que tienen algún torneo ese mes o el siguiente y siguen entrenando.

    También los de baja a los que alguien ha apuntado a propósito («Ver también
    los de baja», 10/12/2026): están fuera una temporada y hay que mandarles el
    calendario para cuando vuelvan. A quien se fue sin más no le llega."""
    fin = fin_del_tramo(mes)
    ids = (Participante.objects.filter(jugador__isnull=False, torneo__fecha_fin__gte=_desde(mes))
           .exclude(torneo__estado=Torneo.Estado.CANCELADO)
           .values_list("jugador_id", "torneo__fecha_inicio", "torneo__qualy_inicio", "aunque_de_baja"))
    con, aunque_baja = set(), set()
    for j, ini, q, baja_ok in ids:
        if min(d for d in (ini, q) if d) <= fin:
            con.add(j)
            if baja_ok:
                aunque_baja.add(j)
    # Los de Competición de tardes tienen la ficha inactiva, pero juegan torneos.
    siguen = (Q(activo=True) | Q(escuela__solo_informes=True)) & q_sin_baja(_desde(mes), volveran=True)
    return (Jugador.objects.filter(pk__in=con).filter(siguen | Q(pk__in=aunque_baja))
            .distinct().order_by("nombre"))


# ---------------------------------------------------------------- quién valida

def puede_validar(user, correo):
    """Su head coach (el de su grupo en torneos; en Competición de tardes,
    quien la coordina) o dirección."""
    return puede_mandar_a(user, correo.jugador)


def puede_mandar_a(user, jugador):
    """Quién manda el calendario a la familia de `jugador`, esté o no de baja:
    los mismos que validan su correo del día 1."""
    from .views import es_de_mi_grupo

    if es_direccion(user):
        return True
    return circuito.hace_de_head_coach(user) and es_de_mi_grupo(user, jugador)


def visibles(user):
    """Los correos que ve cada uno: dirección todos; el head coach (y quien
    coordina tardes), los de su grupo."""
    from .views import _q_de_mi_grupo

    qs = CorreoTorneos.objects.select_related("jugador", "validado_por__entrenador")
    if es_direccion(user):
        return qs
    if not circuito.hace_de_head_coach(user):
        return qs.none()
    q = _q_de_mi_grupo(user)
    return qs if q is None else qs.filter(jugador__in=Jugador.objects.filter(q))


def head_coaches(jugador):
    """Quién atiende a la familia si responde: su head coach; en Competición
    de tardes, quien la coordina (como en los informes)."""
    from academy.scope import coaches_del_entrenador

    from .serializers import es_de_tardes

    if es_de_tardes(jugador):
        from evaluaciones.informes import coordinadores

        return [u for u in coordinadores() if u.is_active]
    return [u for u in coaches_del_entrenador(jugador.entrenador_responsable) if u.is_active]


# ---------------------------------------------------------------- contenido

def idioma_de(jugador):
    from evaluaciones.informes import idioma_familia

    return idioma_familia(jugador)


def destinatarios_de(jugador, a_todos=False):
    from evaluaciones.informes import destinatarios_propuestos

    return destinatarios_propuestos(jugador, envios.CALENDARIOS, a_todos)


def es_del_jugador(jugador, destinatario):
    """Si ese correo lo lee el propio jugador: va marcado como suyo o, siendo
    mayor de edad, es el que tiene como suyo en la ficha."""
    from evaluaciones.informes import AL_JUGADOR

    if destinatario.get("quien") == AL_JUGADOR:
        return True
    suyo = (jugador.email_jugador or "").lower()
    return bool(suyo) and destinatario["email"].lower() == suyo and (jugador.edad or 0) >= 18


# ---------------------------------------------------------------- por dónde sale

# Si en un día Meta no ha dicho que el WhatsApp le haya llegado a nadie, por correo.
SIN_ENTREGAR = timedelta(hours=24)


def moviles_para(jugador, ajustes=None, a_todos=False):
    """Alto rendimiento (21/12/2026): los móviles a los que el calendario le
    llegaría de verdad por WhatsApp. Vacío en Competición de tardes, si la
    familia no tiene móvil con permiso, si los calendarios por WhatsApp están
    apagados o si WhatsApp no está en «Activo» para esos números: entonces va
    por correo."""
    from whatsapp import servicio
    from whatsapp.models import Ajustes, Mensaje

    from .serializers import es_de_tardes

    if es_de_tardes(jugador):
        return []
    ajustes = ajustes or Ajustes.actuales()
    if not ajustes.envia_calendarios:
        return []
    return [c for c in servicio.contactos_de(jugador, Mensaje.Tipo.CALENDARIO, a_todos)
            if servicio.sale_de_verdad(c.telefono, ajustes)]


def canal_previsto(jugador, destinatarios=None, ajustes=None):
    """Por dónde le saldría hoy: WHATSAPP, CORREO o «» (no tiene ni lo uno ni
    lo otro). `destinatarios`: los correos ya elegidos; si no, los de la ficha."""
    if moviles_para(jugador, ajustes):
        return CorreoTorneos.Canal.WHATSAPP
    if destinatarios is None:
        destinatarios = destinatarios_de(jugador)
    return CorreoTorneos.Canal.CORREO if destinatarios else ""


def canal_de(correo, ajustes=None):
    """Por dónde ha salido `correo` o, si aún no, por dónde saldría."""
    E_ = CorreoTorneos.Estado
    if correo.estado == E_.ENVIADO:
        return correo.canal or CorreoTorneos.Canal.CORREO
    if correo.estado == E_.DESCARTADO:
        return ""
    if correo.canal == CorreoTorneos.Canal.CORREO:  # no le llegó el WhatsApp: sale por correo
        return correo.canal
    return canal_previsto(correo.jugador, correo.destinatarios if correo.estado == E_.VALIDADO else None, ajustes)


def falta_contacto(jugador):
    """Qué le falta para que le llegue, para decirlo en un aviso."""
    from .serializers import es_de_tardes

    correo = envios.falta_correo(jugador, envios.CALENDARIOS)
    return correo if es_de_tardes(jugador) else f"WhatsApp con permiso ni {correo}"


def normas(idioma):
    n = NormasTorneos.actuales()
    return (n.texto_en if idioma == "EN" and n.texto_en.strip() else n.texto) or ""


def contenido(correo):
    """Lo que dice el correo: lo guardado si ya está validado; si no, los
    datos de ahora mismo."""
    if correo.estado != CorreoTorneos.Estado.PENDIENTE and correo.contenido:
        return correo.contenido
    return _contenido(correo.jugador, correo.mes)


def _contenido(jugador, mes, actualizacion=False):
    idioma = idioma_de(jugador)
    c = {
        "idioma": idioma, "jugador": ficha(jugador), "mes": mes.isoformat(),
        "desde": _desde(mes).isoformat(), "hasta": fin_del_tramo(mes).isoformat(),
        "torneos": _torneos(jugador, mes), "normas": normas(idioma),
    }
    if actualizacion:
        c["actualizacion"] = True
    return c


ASUNTO = {
    "ES": "Torneos de {meses} · {nombre} · G Tenis",
    "EN": "{nombre}'s tournaments in {meses} · G Tenis",
}
# El que manda el head coach a su grupo cuando quiere (11/12/2026).
ASUNTO_ACTUALIZADO = {
    "ES": "Calendario actualizado · Torneos de {meses} · {nombre} · G Tenis",
    "EN": "Updated calendar · {nombre}'s tournaments in {meses} · G Tenis",
}
TEXTOS = {
    "ES": {
        "hola": "Hola:",
        "intro": "Estos son los torneos de {meses} a los que está apuntado {nombre}.",
        "intro_act": "Os mandamos actualizado el calendario de los torneos de {meses} a los que está apuntado {nombre}.",
        "intro_jug": "Estos son tus torneos de {meses}.",
        "intro_act_jug": "Te mandamos actualizado el calendario de tus torneos de {meses}.",
        "intro_pend": "Los marcados «Por confirmar» aún los está revisando el club; os avisaremos si cambia algo.",
        "inscripcion": "Fijaos en la fecha de inscripción de cada torneo: las que siguen abiertas van destacadas.",
        "adjunto": "Os adjuntamos también el calendario en PDF.",
        "dudas": "Si tenéis cualquier duda, responded a este correo: le llegará a su head coach y a la dirección deportiva.",
        "firma": "Un saludo,\nDirección deportiva · G Tenis",
        "lugar": "Lugar", "fechas": "Fechas",
    },
    "EN": {
        "hola": "Hello,",
        "intro": "These are the tournaments in {meses} that {nombre} is entered in.",
        "intro_act": "Here is the updated calendar of the tournaments in {meses} that {nombre} is entered in.",
        "intro_jug": "These are your tournaments in {meses}.",
        "intro_act_jug": "Here is the updated calendar of your tournaments in {meses}.",
        "intro_pend": "Those marked “To be confirmed” are still being reviewed by the club; we will let you know if anything changes.",
        "inscripcion": "Please check the entry deadlines: the ones still open are highlighted.",
        "adjunto": "The calendar is also attached as a PDF.",
        "dudas": "If you have any questions, just reply to this email: it will reach their head coach and our sports management team.",
        "firma": "Kind regards,\nSports management · G Tenis",
        "lugar": "Venue", "fechas": "Dates",
    },
}


# Al propio jugador, de tú (23/12/2026). Lo demás, igual que a los padres.
ASUNTO_JUGADOR = {"ES": "Tus torneos de {meses} · G Tenis", "EN": "Your tournaments in {meses} · G Tenis"}
ASUNTO_ACTUALIZADO_JUGADOR = {
    "ES": "Calendario actualizado · Tus torneos de {meses} · G Tenis",
    "EN": "Updated calendar · Your tournaments in {meses} · G Tenis",
}
TEXTOS_JUGADOR = {
    "ES": {
        "intro_pend": "Los marcados «Por confirmar» aún los está revisando el club; te avisaremos si cambia algo.",
        "inscripcion": "Fíjate en la fecha de inscripción de cada torneo: las que siguen abiertas van destacadas.",
        "adjunto": "Te adjuntamos también el calendario en PDF.",
        "dudas": "Si tienes cualquier duda, responde a este correo: le llegará a tu head coach y a la dirección deportiva.",
    },
    "EN": {"dudas": "If you have any questions, just reply to this email: it will reach your head coach and our sports management team."},
}


def _meses(c, idioma):
    """«diciembre, enero y febrero»: los meses que cubre el correo. Los
    validados antes del 10/12/2026 no guardaban el tramo: eran dos meses."""
    mes = _fecha(c["mes"])
    desde = _fecha(c["desde"]) if c.get("desde") else mes
    hasta = _fecha(c["hasta"]) if c.get("hasta") else mes_siguiente(mes_siguiente(mes)) - timedelta(days=1)
    return pdf.lista_meses(meses_del_tramo(desde, hasta), idioma)


def mensaje(correo, al_jugador=False):
    """(asunto, texto, html) del correo, sin enviarlo: el de los padres o el del
    propio jugador. El PDF va aparte (`pdf_de`)."""
    c = contenido(correo)
    idioma = c.get("idioma") or "ES"
    meses = _meses(c, idioma)
    nombre = c["jugador"]["nombre"]
    tx = {**TEXTOS[idioma], **(TEXTOS_JUGADOR[idioma] if al_jugador else {})}
    t = pdf.textos(idioma)
    r = resumen(c["torneos"])
    act = bool(c.get("actualizacion"))
    if al_jugador:
        asuntos = ASUNTO_ACTUALIZADO_JUGADOR if act else ASUNTO_JUGADOR
    else:
        asuntos = ASUNTO_ACTUALIZADO if act else ASUNTO
    asunto = asuntos[idioma].format(meses=meses, nombre=nombre)
    hoy = date.today()
    filas = []
    for f in c["torneos"]:
        cierre = pdf._cierre(f, t, idioma, hoy)
        filas.append({
            "nombre": f["nombre"], "lugar": f.get("lugar") or "",
            "circuito": " · ".join(x for x in (f.get("circuito"), f.get("nivel"), f.get("superficie")) if x),
            "fechas": pdf.rango(f["fecha_inicio"], f["fecha_fin"], idioma),
            "previa": (f'{t["previa"]}: {pdf.rango(f["qualy_inicio"], f.get("qualy_fin") or f["qualy_inicio"], idioma)}'
                       if f.get("qualy_inicio") else ""),
            "confirmado": f["confirmado"], "cierre": cierre,
            "borrado": (f'{t["borrado"]} {pdf.fecha_corta(f["fecha_borrado"], idioma)}'
                        if f.get("fecha_borrado") and _fecha(f["fecha_borrado"]) >= hoy else ""),
        })
    datos = {
        "tx": tx, "t": t, "asunto": asunto, "torneos": filas,
        "intro": tx[("intro_act" if act else "intro") + ("_jug" if al_jugador else "")].format(meses=meses, nombre=nombre),
        "hay_pendientes": r["por_confirmar"] > 0, "hay_abiertas": r["inscripciones_abiertas"] > 0,
        "normas": pdf.normas_en_parrafos(c.get("normas") or ""), "firma": tx["firma"].split("\n"),
    }
    html = pdf.pintar(PLANTILLA, datos)
    texto = _texto_plano(datos, tx, t)
    return asunto, texto, html


def _texto_plano(d, tx, t):
    lineas = [tx["hola"], "", d["intro"]]
    if d["hay_pendientes"]:
        lineas.append(tx["intro_pend"])
    lineas.append("")
    for f in d["torneos"]:
        estado = t["confirmado"] if f["confirmado"] else t["por_confirmar"]
        lineas.append(f"• {f['fechas']} · {f['nombre']} ({estado})")
        if f["lugar"]:
            lineas.append(f"  {tx['lugar']}: {f['lugar']}")
        if f["previa"]:
            lineas.append(f"  {f['previa']}")
        c = f["cierre"]
        lineas.append(f"  {c['etq']}{(' ' + c['fecha']) if c['fecha'] else ''}"
                      + ("  ◀" if c["clase"] == "abierta" else ""))
        if f["borrado"]:
            lineas.append(f"  {f['borrado']}")
        lineas.append("")
    if d["normas"]:
        lineas += [t["normas"].upper(), ""]
        for b in d["normas"]:
            lineas += [f"- {i}" for i in b["lista"]] if "lista" in b else [b["texto"]]
        lineas.append("")
    lineas += [tx["adjunto"], tx["dudas"], "", *d["firma"]]
    return "\n".join(lineas)


def pdf_de(correo):
    """El calendario de esos meses en PDF, para adjuntar."""
    c = contenido(correo)
    idioma = c.get("idioma") or "ES"
    meses = _meses(c, idioma)
    return calendario_pdf(c["jugador"], c["torneos"], pdf.textos(idioma)["meses_correo"].format(meses=meses),
                          meses, idioma, c.get("normas") or "", pdf.foto_de(correo.jugador))


def calendario_pdf(jugador_ficha, torneos, subtitulo, sufijo, idioma, normas_, foto):
    """(nombre del fichero, PDF): el del correo y los que se descargan desde
    la app (`calendarios`) se hacen igual."""
    contenido_pdf = pdf.generar(jugador_ficha, torneos, idioma=idioma, subtitulo=subtitulo,
                                normas=normas_, foto=foto)
    return pdf.nombre_fichero(jugador_ficha["nombre"], sufijo), contenido_pdf


def resumen_de(correo):
    """Para la lista: cuántos torneos, cuántos por confirmar, inscripciones abiertas."""
    return resumen(contenido(correo)["torneos"])


# ---------------------------------------------------------------- el circuito

def _avisar(usuarios, titulo, mensaje_):
    for u in {u.id: u for u in usuarios if u is not None}.values():
        Aviso.objects.create(usuario=u, tipo=Aviso.Tipo.GENERAL, titulo=titulo[:160], mensaje=mensaje_)


def generar(mes=None, usuario=None):
    """Prepara los correos de `mes` (el actual si no se dice) que falten. Se
    puede repetir: no duplica ni toca los que ya hay. Avisa a cada head coach
    de los de su grupo y a dirección. Devuelve cuántos ha creado."""
    from .views import es_de_mi_grupo

    mes = primero_de_mes(mes or timezone.localdate())
    ya = set(CorreoTorneos.objects.filter(mes=mes, envio__isnull=True).values_list("jugador_id", flat=True))
    nuevos = [CorreoTorneos(jugador=j, mes=mes, idioma=idioma_de(j))
              for j in jugadores_con_torneos(mes) if j.id not in ya]
    CorreoTorneos.objects.bulk_create(nuevos)
    if nuevos:
        m1 = pdf.MESES["ES"][mes.month - 1]
        titulo = f"Correos de torneos de {m1}: {len(nuevos)} por validar"
        texto = ("Cada familia recibe sus torneos de este mes y del siguiente (si se valida con el mes ya "
                 "empezado, de lo que queda y los dos siguientes) con las normas de torneos. "
                 "Salen en cuanto los valida su head coach o dirección: en Torneos › Correos a familias.")
        Aviso.objects.create(para_direccion=True, tipo=Aviso.Tipo.GENERAL, titulo=titulo, mensaje=texto)
        from academy.models import Coach

        from evaluaciones.informes import coordinadores

        quienes = [c.user for c in Coach.objects.filter(activo=True, user__isnull=False).select_related("user")
                   if es_coach(c.user)]
        # Quien coordina Competición de tardes, por los de tardes.
        quienes += [u for u in coordinadores() if u.is_active and circuito.hace_de_head_coach(u)]
        for u in {u.id: u for u in quienes}.values():
            n = sum(1 for x in nuevos if es_de_mi_grupo(u, x.jugador))
            if n:
                _avisar([u], f"Correos de torneos de {m1}: {n} de tu grupo por validar", texto)
    return len(nuevos)


def revisar(ahora=None):
    """Lo llama el programador: el día 1, desde las 8:00, prepara los del mes."""
    ahora = timezone.localtime(ahora or timezone.now())
    if ahora.day != 1 or ahora.hour < HORA_GENERAR:
        return 0
    return generar(ahora.date())


def _para(jugador, destinatarios=None):
    """A quién va: los correos de la ficha o, si se han escrito a mano
    (`destinatarios`, lista de {email, quien}), esos, que se guardan en ella."""
    if destinatarios is None:
        return destinatarios_de(jugador)
    from django.core.exceptions import ValidationError as ErrorDjango
    from django.core.validators import validate_email

    from evaluaciones.informes import guardar_correos_en_ficha

    limpios = []
    for d in destinatarios:
        email = str(d.get("email") or "").strip()
        if not email:
            continue
        try:
            validate_email(email)
        except ErrorDjango:
            raise CorreoError(f"«{email}» no es un correo válido.")
        limpios.append({"email": email, "quien": str(d.get("quien") or "Familia").strip()[:40]})
    guardar_correos_en_ficha(jugador, limpios, envios.CALENDARIOS)
    return limpios


def validar(correo, usuario, destinatarios=None):
    """Lo deja listo para salir con lo que dice ahora mismo. `destinatarios`
    (lista de {email, quien}) sustituye a los de la ficha y se guarda en ella."""
    if correo.estado != CorreoTorneos.Estado.PENDIENTE:
        raise CorreoError(f"El correo de {correo.jugador.nombre} ya está {correo.get_estado_display().lower()}.")
    if not puede_validar(usuario, correo):
        raise CorreoError(f"{correo.jugador.nombre} no es de tu grupo: lo valida su head coach o dirección.")
    destinatarios = _para(correo.jugador, destinatarios)
    if not destinatarios and not moviles_para(correo.jugador):
        raise CorreoError(f"{correo.jugador.nombre} no tiene {falta_contacto(correo.jugador)}: "
                          "añádelo antes de validar.")
    c = contenido(correo)
    if not c["torneos"]:
        raise CorreoError(f"{correo.jugador.nombre} ya no tiene torneos en estas fechas: márcalo como «No se envía».")
    correo.contenido = c
    correo.idioma = c["idioma"]
    correo.destinatarios = destinatarios
    correo.estado = CorreoTorneos.Estado.VALIDADO
    correo.validado_por = usuario
    correo.validado_en = timezone.now()
    correo.envio_error = ""
    correo.canal = ""
    correo.save()
    return correo


def descartar(correo, usuario):
    if correo.estado not in (CorreoTorneos.Estado.PENDIENTE, CorreoTorneos.Estado.VALIDADO):
        raise CorreoError("Ese correo ya ha salido.")
    if not puede_validar(usuario, correo):
        raise CorreoError(f"{correo.jugador.nombre} no es de tu grupo.")
    correo.estado = CorreoTorneos.Estado.DESCARTADO
    correo.validado_por, correo.validado_en = usuario, timezone.now()
    correo.save(update_fields=["estado", "validado_por", "validado_en"])
    return correo


def recuperar(correo, usuario):
    """Vuelve a «Por validar» uno descartado, o uno validado que no ha salido
    (por ejemplo, porque falló el envío)."""
    if correo.estado == CorreoTorneos.Estado.ENVIADO:
        raise CorreoError("Ese correo ya ha salido.")
    if correo.envio_id:
        raise CorreoError("Los de un envío al grupo no vuelven a «Por validar»: si hace falta, manda otra vez "
                          "el calendario al grupo.")
    if not puede_validar(usuario, correo):
        raise CorreoError(f"{correo.jugador.nombre} no es de tu grupo.")
    correo.estado = CorreoTorneos.Estado.PENDIENTE
    correo.contenido = {}
    correo.validado_por, correo.validado_en = None, None
    correo.envio_error = ""
    correo.canal = ""
    correo.save(update_fields=["estado", "contenido", "validado_por", "validado_en", "envio_error", "canal"])
    return correo


def reintentar(correo, usuario):
    """Un validado cuyo envío falló: que el programador lo vuelva a intentar."""
    if correo.estado != CorreoTorneos.Estado.VALIDADO:
        raise CorreoError("Solo se reintenta un correo validado que no ha salido.")
    if not puede_validar(usuario, correo):
        raise CorreoError(f"{correo.jugador.nombre} no es de tu grupo.")
    correo.envio_error = ""
    correo.save(update_fields=["envio_error"])
    return correo


def responder_a(jugador):
    """gestion@ y su head coach (los que tienen correo en Club › Personas)."""
    from evaluaciones.informes import _correo_de_la_cuenta

    lista = [_correo_de_la_cuenta()] + [u.email for u in head_coaches(jugador) if u.email]
    vistos, out = set(), []
    for e in lista:
        if e and e.lower() not in vistos:
            vistos.add(e.lower())
            out.append(e)
    return out


def enviar(correo):
    """Lo saca: en alto rendimiento, por WhatsApp si la familia lo tiene (y
    solo por ahí); si no, por correo. Ver el principio del módulo."""
    if correo.estado != CorreoTorneos.Estado.VALIDADO:
        raise CorreoError("Solo salen los correos validados.")
    if correo.canal != CorreoTorneos.Canal.CORREO and _por_whatsapp(correo):
        return correo
    return _por_correo(correo)


def _por_whatsapp(correo):
    """Lo deja en la cola de WhatsApp (sale con el programador, nunca de 22:00
    a 8:00) y lo da por enviado. False si no tiene a quién."""
    from whatsapp.servicio import calendario_por_whatsapp

    if not moviles_para(correo.jugador, a_todos=correo.a_todos) or not calendario_por_whatsapp(correo):
        return False
    correo.estado, correo.canal = CorreoTorneos.Estado.ENVIADO, CorreoTorneos.Canal.WHATSAPP
    correo.enviado_en, correo.envio_error = timezone.now(), ""
    correo.save(update_fields=["estado", "canal", "enviado_en", "envio_error"])
    return True


def _por_correo(correo):
    from django.conf import settings
    from django.core.mail import EmailMultiAlternatives

    from evaluaciones.informes import correo_configurado

    from .serializers import es_de_tardes

    if not correo_configurado():
        raise CorreoError("El envío por correo aún no está configurado en el servidor.")
    para = [d for d in correo.destinatarios if d.get("email")]
    if not para:
        # Alto rendimiento: no tenía correo y el WhatsApp no le ha llegado. Se
        # apunta el motivo para no intentarlo (ni avisar) cada minuto.
        correo.envio_error = (f"No le ha llegado por WhatsApp y no tiene "
                              f"{envios.falta_correo(correo.jugador, envios.CALENDARIOS)}.")
        correo.save(update_fields=["envio_error"])
        raise CorreoError(correo.envio_error)
    try:
        nombre_pdf, contenido_pdf = pdf_de(correo)
        mensajes = []
        for suyo in (False, True):  # uno a los padres y otro, de tú, al jugador
            quienes = [d["email"] for d in para if es_del_jugador(correo.jugador, d) is suyo]
            if not quienes:
                continue
            asunto, texto, html = mensaje(correo, al_jugador=suyo)
            m = EmailMultiAlternatives(asunto, texto, settings.DEFAULT_FROM_EMAIL, quienes,
                                       reply_to=responder_a(correo.jugador))
            m.attach_alternative(html, "text/html")
            m.attach(nombre_pdf, contenido_pdf, "application/pdf")
            mensajes.append(m)
        for m in mensajes:
            m.send(fail_silently=False)
    except Exception as e:  # noqa: BLE001 — se guarda el motivo y se avisa
        log.warning("No sale el correo de torneos de %s", correo.jugador, exc_info=True)
        correo.envio_error = str(e)[:300] or e.__class__.__name__
        correo.save(update_fields=["envio_error"])
        raise CorreoError(f"No se ha podido enviar: {e}")
    correo.estado, correo.canal = CorreoTorneos.Estado.ENVIADO, CorreoTorneos.Canal.CORREO
    correo.enviado_en = timezone.now()
    correo.envio_error = ""
    correo.save(update_fields=["estado", "canal", "enviado_en", "envio_error"])
    if es_de_tardes(correo.jugador):
        # Competición de tardes: además por WhatsApp a quien haya dado permiso
        # (15/12/2026). En alto rendimiento, si ha ido por correo es porque el
        # WhatsApp no tenía a quién o no llegó.
        from whatsapp.servicio import calendario_enviado
        calendario_enviado(correo)
    return correo


def por_correo_si_no_llega(correo):
    """Salió por WhatsApp y no le ha llegado a nadie de la familia (falló, se
    anuló o se quedó en simulación): vuelve a «saliendo», ahora por correo, y
    el programador lo manda en el minuto siguiente. Devuelve si lo ha hecho."""
    from whatsapp.models import Mensaje

    E_ = Mensaje.Estado
    with transaction.atomic():
        c = CorreoTorneos.objects.select_for_update().filter(
            pk=correo.pk, estado=CorreoTorneos.Estado.ENVIADO, canal=CorreoTorneos.Canal.WHATSAPP).first()
        if c is None or c.mensajes_whatsapp.exclude(estado__in=[E_.FALLIDO, E_.ANULADO, E_.SIMULADO]).exists():
            return False
        c.estado, c.canal, c.envio_error = CorreoTorneos.Estado.VALIDADO, CorreoTorneos.Canal.CORREO, ""
        c.save(update_fields=["estado", "canal", "envio_error"])
    return True


def por_correo_los_que_no_llegan(ahora=None):
    """Los que salieron por WhatsApp hace más de un día sin que Meta diga que
    le han llegado a nadie de la familia (un móvil apagado, o que no acepta
    mensajes de quien no conoce): también por correo. Solo si están conectados
    los avisos de entrega de Meta: sin ellos nunca se sabría que ha llegado."""
    from django.conf import settings

    from whatsapp.models import Mensaje

    if not (settings.WHATSAPP_APP_SECRET and settings.WHATSAPP_VERIFY_TOKEN):
        return 0
    limite = (ahora or timezone.now()) - SIN_ENTREGAR
    E_ = Mensaje.Estado
    n = 0
    for c in (CorreoTorneos.objects.filter(estado=CorreoTorneos.Estado.ENVIADO, canal=CorreoTorneos.Canal.WHATSAPP,
                                           enviado_en__lt=limite)
              .exclude(mensajes_whatsapp__entregado_en__isnull=False)
              .exclude(mensajes_whatsapp__estado__in=[E_.PENDIENTE, E_.ENVIANDO]).distinct()):
        with transaction.atomic():
            if CorreoTorneos.objects.filter(pk=c.pk, estado=CorreoTorneos.Estado.ENVIADO,
                                            canal=CorreoTorneos.Canal.WHATSAPP).update(
                    estado=CorreoTorneos.Estado.VALIDADO, canal=CorreoTorneos.Canal.CORREO, envio_error=""):
                n += 1
    return n


def enviar_validados():
    """Lo llama el programador cada minuto: manda los validados que aún no han
    salido. Si uno falla no se reintenta solo (queda el motivo, y se avisa a
    quien lo validó, que puede volver a intentarlo). Si el servidor no tiene el
    correo configurado, esperan sin hacer nada (y sin avisar cada minuto)."""
    from evaluaciones.informes import correo_configurado

    if not correo_configurado():
        return 0
    # Los de WhatsApp que en un día no han llegado: vuelven a salir, por correo.
    por_correo_los_que_no_llegan()
    enviados = 0
    for correo in (CorreoTorneos.objects.filter(estado=CorreoTorneos.Estado.VALIDADO, envio_error="")
                   .select_related("jugador__escuela", "validado_por")):
        with transaction.atomic():
            # Que dos programadores no manden el mismo dos veces.
            fresco = CorreoTorneos.objects.select_for_update().filter(
                pk=correo.pk, estado=CorreoTorneos.Estado.VALIDADO, envio_error="").first()
            if fresco is None:
                continue
            try:
                enviar(fresco)
                enviados += 1
            except CorreoError as e:
                _avisar([correo.validado_por], f"No ha salido el calendario de torneos de {correo.jugador.nombre}",
                        f"{e} En Torneos › Correos a familias puedes revisarlo y volver a validarlo.")
    return enviados


# ---------------------------------------------------------------- al grupo, cuando se quiera

# Un segundo clic (o dos head coaches a la vez) no manda dos veces lo mismo.
ESPERA_REPETIR = timedelta(minutes=2)


def puede_mandar(user):
    return es_direccion(user) or circuito.hace_de_head_coach(user)


def tramo_de_hoy():
    """(mes, desde, hasta): el mismo tramo que el correo del mes si se validara hoy."""
    mes = primero_de_mes(timezone.localdate())
    return mes, _desde(mes), fin_del_tramo(mes)


def grupos_para(user, grupo=None):
    """{clave: {grupo, nombre, orden, jugadores}}: los grupos de color (o
    Competición de tardes) a los que `user` puede mandar el calendario, con
    los jugadores que lo recibirían: los que tienen torneos en el tramo y él
    valida (los de su grupo; dirección, todos)."""
    from . import calendarios, grupos as grupos_
    from .views import _q_de_mi_grupo

    if not puede_mandar(user):
        return {}
    mes, _, _ = tramo_de_hoy()
    q = None if es_direccion(user) else _q_de_mi_grupo(user)
    mios = None if q is None else set(Jugador.objects.filter(q).values_list("pk", flat=True))
    mapa = grupos_.Mapa()
    out = {}
    for j in jugadores_con_torneos(mes):
        if mios is not None and j.pk not in mios:
            continue
        g = calendarios.grupo_de(j, mapa)
        if grupo and g["grupo"] != grupo:
            continue
        d = out.setdefault(g["grupo"], {"grupo": g["grupo"], "nombre": g["grupo_nombre"],
                                        "orden": g["grupo_orden"], "jugadores": []})
        d["jugadores"].append(j)
    return out


def mandar_al_grupo(user, grupo, a_todos=False, actualizacion=True):
    """Prepara, ya validado, un correo por familia del grupo con su calendario
    de hoy (lo que queda del mes y los dos siguientes); el programador los
    manda en el minuto siguiente. Devuelve (envío, cuántos, nombres sin
    correo de la familia). `a_todos`: a los padres y al jugador, diga lo que
    diga la ficha. `actualizacion`: si se dice que hay cambios."""
    g = grupos_para(user, grupo).get(grupo)
    if g is None:
        raise CorreoError("En ese grupo no tienes jugadores con torneos en estas fechas.")
    reciente = (EnvioGrupo.objects.filter(grupo=grupo, creado_en__gte=timezone.now() - ESPERA_REPETIR)
                .select_related("creado_por").first())
    if reciente is not None:
        quien = reciente.creado_por.get_full_name() or reciente.creado_por.username if reciente.creado_por else "alguien"
        raise CorreoError(f"El calendario de {g['nombre']} acaba de salir (lo ha mandado {quien} a las "
                          f"{timezone.localtime(reciente.creado_en):%H:%M}): espera un par de minutos para "
                          "mandarlo otra vez.")
    mes, desde, hasta = tramo_de_hoy()
    ahora = timezone.now()
    nuevos, sin_correo = [], []
    for j in g["jugadores"]:
        para = destinatarios_de(j, a_todos)
        if not para and not moviles_para(j, a_todos=a_todos):
            sin_correo.append(j.nombre)
            continue
        c = _contenido(j, mes, actualizacion=actualizacion)
        if not c["torneos"]:
            continue
        nuevos.append(CorreoTorneos(
            jugador=j, mes=mes, estado=CorreoTorneos.Estado.VALIDADO, contenido=c, idioma=c["idioma"],
            destinatarios=para, validado_por=user, validado_en=ahora, a_todos=a_todos,
        ))
    if not nuevos:
        raise CorreoError(f"Ninguna familia de {g['nombre']} tiene correo ni WhatsApp: añádelo en sus fichas.")
    with transaction.atomic():
        envio = EnvioGrupo.objects.create(grupo=grupo, grupo_nombre=g["nombre"], desde=desde, hasta=hasta,
                                          creado_por=user)
        for c in nuevos:
            c.envio = envio
        CorreoTorneos.objects.bulk_create(nuevos)
    if not es_direccion(user):
        quien = user.get_full_name() or user.username
        Aviso.objects.create(
            para_direccion=True, tipo=Aviso.Tipo.GENERAL,
            titulo=f"{quien} ha mandado el calendario de torneos a {g['nombre']}"[:160],
            mensaje=f"{len(nuevos)} familias, con los torneos de "
                    f"{pdf.lista_meses(meses_del_tramo(desde, hasta))}. En Torneos › Correos a familias.",
        )
    return envio, len(nuevos), sin_correo


# ---------------------------------------------------------------- a un solo jugador

def grupo_de_uno(jugador):
    """La clave de `EnvioGrupo` de un calendario mandado a un solo jugador."""
    return f"jugador-{jugador.pk}"


def mandados(jugador):
    """Lo que ya se ha mandado (o está saliendo) a su familia, lo último
    primero: el del día 1, el de un envío a su grupo o el suyo solo."""
    return (CorreoTorneos.objects.filter(
                jugador=jugador, estado__in=[CorreoTorneos.Estado.VALIDADO, CorreoTorneos.Estado.ENVIADO])
            .select_related("validado_por__entrenador").order_by("-validado_en", "-id"))


def correo_de_uno(jugador):
    """El correo de `jugador` con su calendario de hoy, sin guardar. Dice que
    es una actualización solo si la familia ya ha recibido alguno."""
    mes, _, _ = tramo_de_hoy()
    ya = CorreoTorneos.objects.filter(jugador=jugador, estado=CorreoTorneos.Estado.ENVIADO).exists()
    c = _contenido(jugador, mes, actualizacion=ya)
    return CorreoTorneos(jugador=jugador, mes=mes, estado=CorreoTorneos.Estado.VALIDADO, contenido=c,
                         idioma=c["idioma"], destinatarios=destinatarios_de(jugador))


def mandar_al_jugador(user, jugador, destinatarios=None):
    """Manda su calendario de hoy (lo que queda del mes y los dos siguientes)
    a la familia de un jugador, entrene ahora o esté de baja (16/12/2026, Iván:
    «que todos los que han pasado por la app puedan recibirlo»). Queda ya
    validado, en un envío de uno, y lo saca el programador en el minuto
    siguiente. `destinatarios`, como en `validar`."""
    if not puede_mandar_a(user, jugador):
        raise CorreoError(f"{jugador.nombre} no es de tu grupo: el calendario se lo manda su head coach o dirección.")
    _, desde, hasta = tramo_de_hoy()
    correo = correo_de_uno(jugador)
    if not correo.contenido["torneos"]:
        raise CorreoError(f"{jugador.nombre} no tiene torneos en {pdf.lista_meses(meses_del_tramo(desde, hasta))}: "
                          "apúntale antes a alguno.")
    with transaction.atomic():
        # Con la ficha cogida: dos personas a la vez no lo mandan dos veces.
        Jugador.objects.select_for_update().get(pk=jugador.pk)
        ahora = timezone.now()
        reciente = mandados(jugador).filter(validado_en__gte=ahora - ESPERA_REPETIR, envio_error="").first()
        if reciente is not None:
            u = reciente.validado_por
            quien = (u.get_full_name() or u.username) if u else "alguien"
            raise CorreoError(f"El calendario de {jugador.nombre} acaba de salir (lo ha mandado {quien} a las "
                              f"{timezone.localtime(reciente.validado_en):%H:%M}): espera un par de minutos para "
                              "mandarlo otra vez.")
        correo.destinatarios = _para(jugador, destinatarios)
        if not correo.destinatarios and not moviles_para(jugador):
            raise CorreoError(f"{jugador.nombre} no tiene {falta_contacto(jugador)}: "
                              "escríbelo antes de mandarlo.")
        correo.envio = EnvioGrupo.objects.create(grupo=grupo_de_uno(jugador), grupo_nombre=jugador.nombre[:120],
                                                 desde=desde, hasta=hasta, creado_por=user)
        correo.validado_por, correo.validado_en = user, ahora
        correo.save()
    return correo
