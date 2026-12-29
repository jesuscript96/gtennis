"""Qué sale por WhatsApp, a quién y cuándo (15/12/2026). La conversación con los
entrenadores va en `partes`.

El informe y el calendario salen por WhatsApp cuando salen por correo, con el
mismo PDF y a quien haya dado permiso, si están encendidos (cada uno tiene su
interruptor en los ajustes): se apuntan en la cola y el programador
los manda en el minuto siguiente, nunca entre las 22:00 y las 8:00. Que
WhatsApp falle no afecta al correo, que ya ha salido.

Desde el 21/12/2026, el calendario de alto rendimiento sale solo por WhatsApp
si la familia lo tiene, y por correo si no lo tiene o si no le llega a nadie
(`torneos.mensual.enviar` y `_respaldo`)."""
import logging
import re
import unicodedata
from datetime import datetime, time, timedelta

from django.core.cache import cache
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from academy import envios
from scheduling.corte import cerrado

from . import meta, plantillas, voz
from .models import Ajustes, Contacto, ContactoEntrenador, Conversacion, InscritoUTR, Mensaje, Recibido
from .telefonos import bonito, sugerido

log = logging.getLogger(__name__)

SILENCIO_DESDE, SILENCIO_HASTA = time(22, 0), time(8, 0)
ESPERAS = [1, 5, 20, 60]        # minutos antes de cada reintento
ATASCADO = timedelta(minutes=10)
REPETIDO = timedelta(minutes=2)  # un segundo clic no lo manda dos veces
VENTANA = timedelta(hours=24)
POR_MINUTO = 40
E, T = Mensaje.Estado, Mensaje.Tipo
CON_CALENDARIO = {plantillas.CALENDARIO.nombre, plantillas.CALENDARIO_JUGADOR.nombre,
                  plantillas.CALENDARIO_ACTUALIZADO.nombre}


class WhatsAppError(Exception):
    """Algo que el usuario tiene que saber (se devuelve como 400)."""


# ---------------------------------------------------------------- a quién y cuándo

def modo():
    """El modo que vale de verdad: sin la clave de Meta, todo es simulación."""
    return Ajustes.actuales().modo if meta.configurado() else Ajustes.Modo.SIMULACION


def sale_de_verdad(telefono, ajustes=None):
    ajustes = ajustes or Ajustes.actuales()
    if not meta.configurado():
        return False
    if ajustes.modo == Ajustes.Modo.ACTIVO:
        return True
    return ajustes.modo == Ajustes.Modo.PRUEBA and telefono in (ajustes.telefonos_prueba or [])


def salen(tipo):
    """Si a las familias les llegan por WhatsApp los informes o los calendarios."""
    a = Ajustes.actuales()
    return a.envia_informes if tipo == T.INFORME else a.envia_calendarios


def a_moviles(jugador, tipo, a_todos=False):
    """Los móviles a los que van sus informes o sus calendarios: los de los
    padres, el del jugador o todos, según lo elegido en su ficha (18/12/2026)."""
    if a_todos:  # un envío a todos, diga lo que diga la ficha (23/12/2026)
        return list(jugador.contactos_whatsapp.all())
    de = envios.quienes(jugador, envios.INFORMES if tipo == T.INFORME else envios.CALENDARIOS)
    return [c for c in jugador.contactos_whatsapp.all() if c.de in de]


def contactos_de(jugador, tipo, a_todos=False):
    return [c for c in a_moviles(jugador, tipo, a_todos) if c.recibe]


def es_del_jugador(contacto):
    """Si ese móvil lo lee el propio jugador: está dado de alta como suyo o es
    el que tiene como suyo en la ficha (aunque también sea el de los padres)."""
    return contacto.de == Contacto.De.JUGADOR or (
        contacto.telefono == sugerido(contacto.jugador.telefono_jugador))


def aprobada(plantilla, idioma):
    """Si Meta ya deja mandar esa plantilla. Se pregunta como mucho cada minuto;
    si no contesta, que no."""
    clave = f"whatsapp-aprobada-{plantilla.nombre}-{idioma}"
    ok = cache.get(clave)
    if ok is None:
        try:
            p = meta.plantillas().get((plantilla.nombre, plantillas.IDIOMA_META[idioma])) or {}
        except meta.MetaError:
            p = {}
        ok = p.get("status") == "APPROVED"
        cache.set(clave, ok, 60)
    return ok


def cuando_toca(ahora=None):
    """Ahora mismo o, de noche, a las 8:00."""
    local = timezone.localtime(ahora or timezone.now())
    if SILENCIO_HASTA <= local.time() < SILENCIO_DESDE:
        return local
    dia = local.date() + timedelta(days=1 if local.time() >= SILENCIO_DESDE else 0)
    return timezone.make_aware(datetime.combine(dia, SILENCIO_HASTA))


def _encolar(tipo, plantilla, jugador, idioma, variables, usuario, una_vez_desde=None, a_todos=False,
             al_jugador=None, **origen):
    """Un mensaje por cada móvil con permiso. Devuelve los creados.
    `al_jugador`: (plantilla, variables) para el móvil del propio jugador.
    `una_vez_desde`: a quien ya se le mandó (de verdad) desde ese momento, no
    se le repite."""
    if not salen(tipo):
        return []
    nuevos = []
    for c in contactos_de(jugador, tipo, a_todos):
        p, v = al_jugador if al_jugador and es_del_jugador(c) else (plantilla, variables)
        ya = Mensaje.objects.filter(tipo=tipo, telefono=c.telefono, **origen).exclude(estado__in=[E.FALLIDO, E.ANULADO])
        if ya.filter(creado_en__gte=timezone.now() - REPETIDO).exists():
            continue
        if una_vez_desde and ya.exclude(estado=E.SIMULADO).filter(creado_en__gte=una_vez_desde).exists():
            continue
        nuevos.append(Mensaje.objects.create(
            tipo=tipo, jugador=jugador, telefono=c.telefono, quien=c.nombre, plantilla=p.nombre,
            idioma=idioma, variables=v, texto=p.texto(idioma, v),
            salir_desde=cuando_toca(), creado_por=usuario, **origen))
    for x in origen.values():
        # Venía precargado de antes de enviarlo: que la pantalla vea estos.
        getattr(x, "_prefetched_objects_cache", {}).pop("mensajes_whatsapp", None)
    return nuevos


def _sin_romper(fn):
    """Lo de WhatsApp va detrás del correo: si falla, se apunta en el registro
    del servidor y el envío del correo sigue su curso."""
    def envuelta(*args, **kw):
        try:
            with transaction.atomic():
                return fn(*args, **kw)
        except Exception:  # noqa: BLE001
            log.exception("WhatsApp: no se ha podido apuntar el mensaje")
            return []
    return envuelta


@_sin_romper
def informe_enviado(inf, usuario):
    """Acaba de salir por correo el informe `inf`. A quien ya lo tiene por
    WhatsApp (con «Enviar por WhatsApp», 21/12/2026) no se le vuelve a mandar
    esta versión: para eso está el botón."""
    from evaluaciones.informes import idioma_pdf

    return _encolar(T.INFORME, plantillas.INFORME, inf.jugador, idioma_pdf(inf), [inf.jugador.nombre], usuario,
                    una_vez_desde=inf.validado_en, informe=inf)


def no_sale_por_whatsapp(jugador, tipo, ajustes=None):
    """Por qué no le llegaría ahora por WhatsApp, o «» si le llegaría a alguien
    de verdad (no simulado)."""
    ajustes = ajustes or Ajustes.actuales()
    if not (ajustes.envia_informes if tipo == T.INFORME else ajustes.envia_calendarios):
        return ("Los informes por WhatsApp están apagados (Jugadores › WhatsApp › Ajustes)." if tipo == T.INFORME
                else "Los calendarios por WhatsApp están apagados (Jugadores › WhatsApp › Ajustes).")
    contactos = contactos_de(jugador, tipo)
    if not contactos:
        return "No tiene ningún móvil de WhatsApp con permiso (se apuntan en Jugadores › WhatsApp)."
    if not any(sale_de_verdad(c.telefono, ajustes) for c in contactos):
        return ("WhatsApp está en modo «Solo teléfonos de prueba» o en simulación: a esta familia no le llegaría "
                "(lo cambia dirección en Jugadores › WhatsApp › Ajustes).")
    return ""


def informe_por_whatsapp(inf, usuario):
    """«Enviar por WhatsApp» (21/12/2026): el informe sale solo por WhatsApp.
    Si no le llegaría a nadie, lo dice (WhatsAppError) y no se apunta nada."""
    from evaluaciones.informes import idioma_pdf

    motivo = no_sale_por_whatsapp(inf.jugador, T.INFORME)
    if motivo:
        raise WhatsAppError(motivo)
    nuevos = _encolar(T.INFORME, plantillas.INFORME, inf.jugador, idioma_pdf(inf), [inf.jugador.nombre], usuario,
                      informe=inf)
    if not nuevos:
        raise WhatsAppError("Acaba de mandarse por WhatsApp hace un momento.")
    return nuevos


def _de_calendario(correo):
    """(plantilla, idioma, variables) del mensaje que lleva el calendario `correo`."""
    from torneos import mensual

    c = mensual.contenido(correo)
    idioma = c.get("idioma") or "ES"
    plantilla = plantillas.CALENDARIO_ACTUALIZADO if c.get("actualizacion") else plantillas.CALENDARIO
    return plantilla, idioma, [c["jugador"]["nombre"], mensual._meses(c, idioma)]


@_sin_romper
def calendario_enviado(correo):
    """Acaba de salir por correo el calendario de torneos `correo`."""
    plantilla, idioma, variables = _de_calendario(correo)
    return _encolar(T.CALENDARIO, plantilla, correo.jugador, idioma, variables, correo.validado_por,
                    correo_torneos=correo)


@_sin_romper
def calendario_por_whatsapp(correo):
    """Alto rendimiento (21/12/2026): el calendario sale por WhatsApp en vez de
    por correo. Devuelve los mensajes apuntados; ninguno, y va por correo.
    Al jugador se le habla de «tu calendario» (23/12/2026) en cuanto Meta
    apruebe ese texto; mientras, el de siempre."""
    plantilla, idioma, variables = _de_calendario(correo)
    suyo = plantillas.CALENDARIO_JUGADOR
    al_jugador = ((suyo, variables[1:]) if plantilla is plantillas.CALENDARIO and aprobada(suyo, idioma) else None)
    return _encolar(T.CALENDARIO, plantilla, correo.jugador, idioma, variables, correo.validado_por,
                    a_todos=correo.a_todos, al_jugador=al_jugador, correo_torneos=correo)


# ---------------------------------------------------------------- salir

class YaNoToca(Exception):
    pass


def _pdf(m, calendario=None):
    """(nombre, contenido) del PDF que lleva el mensaje. `calendario`: el de un
    jugador de verdad, en una prueba (no se guarda)."""
    if calendario is not None:
        from torneos import mensual

        return mensual.pdf_de(calendario)
    if m.informe_id:
        from evaluaciones import informes
        from evaluaciones.models import Informe

        if m.informe.estado != Informe.Estado.VALIDADO:
            raise YaNoToca("El informe se ha vuelto a abrir antes de que saliera.")
        return informes.pdf_de(m.informe, m.idioma)
    if m.correo_torneos_id:
        from torneos import mensual

        return mensual.pdf_de(m.correo_torneos)
    if m.plantilla in CON_CALENDARIO:
        return calendario_de_muestra(m.idioma)
    return pdf_de_muestra()


def pdf_de_muestra():
    """Un PDF sin datos de nadie, para las pruebas y la revisión de Meta."""
    from weasyprint import HTML

    html = ("<meta charset='utf-8'><style>body{font-family:sans-serif;padding:2cm;color:#1a2b3c}h1{font-size:22pt}"
            "</style><h1>G Tennis</h1><p>Documento de ejemplo. Aquí va el informe o el calendario de torneos "
            "de cada jugador.</p><p>Sample document.</p>")
    return "G Tennis - ejemplo.pdf", HTML(string=html).write_pdf()


def _meses_de_muestra(idioma):
    from torneos import mensual, pdf

    uno = mensual.mes_siguiente(timezone.localdate())
    dos = mensual.mes_siguiente(uno)
    return uno, dos, pdf.lista_meses([uno, dos], idioma)


def calendario_de_muestra(idioma):
    """El calendario con el diseño de verdad y torneos inventados: para enseñar
    cómo llega sin usar los datos de un jugador."""
    from torneos import mensual, pdf

    uno, dos, meses = _meses_de_muestra(idioma)

    def torneo(n, lugar, desde, dias, superficie, confirmado):
        cierre = desde - timedelta(days=14)
        return {"nombre": f"{'Sample tournament' if idioma == 'EN' else 'Torneo de ejemplo'} {n}", "lugar": lugar,
                "fecha_inicio": desde, "fecha_fin": desde + timedelta(days=dias), "superficie": superficie,
                "confirmado": confirmado, "cierre_inscripcion": cierre,
                "inscripcion_abierta": cierre >= timezone.localdate()}

    tierra, dura = ("Clay", "Hard") if idioma == "EN" else ("Tierra batida", "Dura")
    torneos = [torneo(1, "Valencia", uno + timedelta(days=15), 5, tierra, True),
               torneo(2, "Murcia", dos + timedelta(days=1), 6, dura, True),
               torneo(3, "Barcelona", dos + timedelta(days=15), 6, tierra, False)]
    return mensual.calendario_pdf({"nombre": plantillas.CALENDARIO.ejemplo[idioma][0]}, torneos,
                                  pdf.textos(idioma)["meses_correo"].format(meses=meses), meses, idioma,
                                  mensual.normas(idioma), "")


def _coger(m):
    """Lo marca como «saliendo» y confirma que nadie más lo tiene."""
    ahora = timezone.now()
    return bool(Mensaje.objects.filter(pk=m.pk, estado=E.PENDIENTE)
                .update(estado=E.ENVIANDO, cogido_en=ahora, intentos=F("intentos") + 1))


def despachar(m, subidos=None, calendario=None):
    """Manda un mensaje de la cola (o lo deja como simulado). `subidos`: los PDF
    ya subidos en esta tanda, para no subir dos veces el de padre y madre.
    `calendario`: ver `_pdf`."""
    subidos = {} if subidos is None else subidos
    if not _coger(m):
        return m
    m.refresh_from_db()
    if m.tipo in (T.INFORME, T.CALENDARIO):
        suyo = Contacto.objects.filter(jugador=m.jugador, telefono=m.telefono, acepta=True, baja_en__isnull=True).first()
        if suyo is None:
            # Se dio de baja o se quitó el móvil mientras esperaba.
            return _cerrar(m, E.ANULADO, "Ya no quiere mensajes o se ha quitado su móvil.")
        if suyo.pk not in {c.pk for c in a_moviles(m.jugador, m.tipo, bool(m.correo_torneos_id and m.correo_torneos.a_todos))}:
            return _cerrar(m, E.ANULADO, "En la ficha del jugador se ha elegido enviarlo a otra persona.")
    if m.tipo in (T.INFORME, T.CALENDARIO) and not salen(m.tipo):
        # Se apagó mientras esperaba.
        return _cerrar(m, E.ANULADO, "Este tipo de mensaje está apagado en los ajustes de WhatsApp.")
    if m.tipo == T.PARTE and m.plantilla and not ContactoEntrenador.objects.filter(
            telefono=m.telefono, acepta=True, baja_en__isnull=True).exists():
        return _cerrar(m, E.ANULADO, "Ya no quiere mensajes o se ha quitado su móvil.")
    if m.tipo == T.UTR:
        suyas = InscritoUTR.objects.filter(telefono=m.telefono)
        if suyas.exists() and not suyas.filter(baja_en__isnull=True).exists():
            return _cerrar(m, E.ANULADO, "Ya no quiere mensajes.")
    if m.tipo == T.PARTE and m.plantilla and cerrado(m.parte.fecha):
        # Se quedó esperando a un reintento: «para mañana» ya no sería verdad.
        return _cerrar(m, E.ANULADO, "No pudo salir antes del cierre del día.")
    if not sale_de_verdad(m.telefono):
        return _cerrar(m, E.SIMULADO)
    try:
        if m.plantilla:
            p = plantillas.TODAS[m.plantilla]
            pdf = None
            if p.documento:
                clave = (m.plantilla, m.informe_id, m.correo_torneos_id, m.idioma)
                if clave not in subidos:
                    nombre, contenido = _pdf(m, calendario)
                    subidos[clave] = (meta.subir_pdf(nombre, contenido), nombre)
                pdf = subidos[clave]
            wamid = meta.enviar_plantilla(m.telefono, m.plantilla, plantillas.IDIOMA_META[m.idioma], m.variables, pdf,
                                          [b["id"] for b in m.opciones.get("botones", [])])
        elif m.opciones:
            wamid = meta.enviar_opciones(m.telefono, m.texto, m.opciones)
        else:
            wamid = meta.enviar_texto(m.telefono, m.texto)
    except YaNoToca as e:
        return _cerrar(m, E.ANULADO, str(e))
    except meta.MetaError as e:
        if e.reintentar and m.intentos <= len(ESPERAS):
            m.estado = E.PENDIENTE
            m.error, m.codigo_error = str(e)[:300], e.codigo[:20]
            m.salir_desde = timezone.now() + timedelta(minutes=ESPERAS[m.intentos - 1])
            if m.tipo not in (T.RESPUESTA, T.PARTE, T.ASISTENTE) and (m.tipo != T.MANUAL or m.plantilla):
                m.salir_desde = cuando_toca(m.salir_desde)
            m.save(update_fields=["estado", "error", "codigo_error", "salir_desde"])
            return m
        texto = str(e) + (" Puede que sí le haya llegado: no se repite solo." if e.dudoso else "")
        return _fallo(m, texto, e.codigo)
    except Exception as e:  # noqa: BLE001 — un PDF que no se puede hacer, por ejemplo
        log.exception("WhatsApp: no sale el mensaje %s", m.pk)
        return _fallo(m, f"No se ha podido preparar: {e}")
    m.wamid, m.enviado_en, m.error, m.codigo_error = wamid, timezone.now(), "", ""
    m.estado = E.ENVIADO
    m.save(update_fields=["wamid", "enviado_en", "error", "codigo_error", "estado"])
    return m


def _cerrar(m, estado, error=""):
    m.estado, m.error = estado, error[:300]
    m.save(update_fields=["estado", "error"])
    if estado in (E.ANULADO, E.SIMULADO):
        _respaldo(m)
    return m


def _fallo(m, texto, codigo=""):
    m.estado, m.error, m.codigo_error = E.FALLIDO, texto[:300], str(codigo)[:20]
    m.save(update_fields=["estado", "error", "codigo_error"])
    _avisar_fallo(m, _respaldo(m))
    return m


def _respaldo(m):
    """Alto rendimiento (21/12/2026): si el calendario que salió solo por
    WhatsApp no le llega a nadie de la familia, sale por correo en el minuto
    siguiente. Devuelve si es así."""
    if m.tipo != T.CALENDARIO or not m.correo_torneos_id:
        return False
    from torneos import mensual

    return mensual.por_correo_si_no_llega(m.correo_torneos)


def _avisar_fallo(m, por_correo=False):
    """A quien lo mandó, para que lo sepa: el correo ya salió o sale ahora."""
    if m.tipo == T.UTR:  # lo manda la aplicación: que lo sepa dirección y llame
        from academy.models import Aviso
        from academy.permissions import usuarios_direccion

        Aviso.objects.bulk_create([Aviso(
            usuario=u, tipo=Aviso.Tipo.GENERAL,
            titulo=f"No ha llegado un WhatsApp del torneo UTR a {m.quien or bonito(m.telefono)}"[:160],
            mensaje=f"Decía: «{m.texto[:300]}». {m.error} Su móvil: {bonito(m.telefono)}.") for u in usuarios_direccion()])
        return
    if m.creado_por_id is None or m.tipo not in (T.INFORME, T.CALENDARIO, T.MANUAL):
        return
    from academy.models import Aviso
    from torneos.models import CorreoTorneos

    if m.tipo == T.MANUAL:
        Aviso.objects.create(
            usuario=m.creado_por, tipo=Aviso.Tipo.GENERAL,
            titulo=f"No ha llegado tu WhatsApp a {m.quien or bonito(m.telefono)}"[:160],
            mensaje=f"Le escribiste: «{m.texto[:200]}». {m.error} Lo tienes en WhatsApp › Conversaciones.")
        return
    que = "el informe" if m.tipo == T.INFORME else "el calendario de torneos"
    if por_correo:
        luego = "Sale ahora por correo en su lugar."
    elif m.correo_torneos_id and m.correo_torneos.canal == CorreoTorneos.Canal.WHATSAPP:
        luego = "Le sigue saliendo al otro móvil de la familia."
    elif m.informe_id and m.informe.enviado_canal == "WHATSAPP":
        # Salió solo por WhatsApp (21/12/2026): no le ha llegado por ningún sitio.
        luego = "Solo se mandó por WhatsApp: vuelve a probar o envíalo por correo desde el informe."
    else:
        luego = "Por correo sí ha salido."
    Aviso.objects.create(
        usuario=m.creado_por, tipo=Aviso.Tipo.GENERAL,
        titulo=f"No ha llegado el WhatsApp de {m.jugador.nombre}"[:160],
        mensaje=f"Era {que}, para {m.quien or 'la familia'} ({bonito(m.telefono)}). {m.error} {luego}")


def despachar_pendientes(ahora=None):
    """Lo llama el programador cada minuto."""
    ahora = ahora or timezone.now()
    for m in Mensaje.objects.filter(estado=E.ENVIANDO, cogido_en__lt=ahora - ATASCADO).select_related("jugador", "creado_por"):
        _fallo(m, "El servidor se paró mientras salía. Puede que sí le haya llegado: no se repite solo.")
    subidos, n = {}, 0
    cola = (Mensaje.objects.filter(estado=E.PENDIENTE, salir_desde__lte=ahora)
            .select_related("jugador", "informe__jugador", "informe__tenis", "correo_torneos__jugador", "creado_por")
            .order_by("salir_desde", "pk")[:POR_MINUTO])
    for m in cola:
        if despachar(m, subidos).estado == E.ENVIADO:
            n += 1
    return n


def reintentar(m):
    if m.estado not in (E.FALLIDO, E.SIMULADO):
        raise WhatsAppError("Solo se repite uno que no ha llegado o que fue simulado.")
    if m.tipo not in (T.INFORME, T.CALENDARIO):
        raise WhatsAppError("Este no se repite.")
    if not salen(m.tipo):
        raise WhatsAppError("Los informes por WhatsApp están apagados en los ajustes." if m.tipo == T.INFORME
                            else "Los calendarios por WhatsApp están apagados en los ajustes.")
    if not sale_de_verdad(m.telefono):
        raise WhatsAppError("WhatsApp está en simulación para ese número: no saldría nada.")
    m.estado, m.error, m.codigo_error, m.intentos = E.PENDIENTE, "", "", 0
    m.wamid, m.enviado_en, m.entregado_en, m.leido_en = None, None, None, None
    m.salir_desde = cuando_toca()
    m.save()
    return m


def _solo_de_prueba(telefono):
    if telefono not in (Ajustes.actuales().telefonos_prueba or []):
        raise WhatsAppError("Las pruebas solo van a los teléfonos de prueba: añádelo antes a la lista.")


def enviar_prueba_de(telefono, jugador, usuario):
    """El calendario de verdad de `jugador`, tal como le llegaría hoy a su
    familia, ya mismo y solo a un teléfono de prueba (18/12/2026). A la familia
    no le llega nada y no cuenta como mandado. El mensaje no se enlaza con el
    jugador: si contesta quien prueba, no es su familia."""
    from torneos import mensual

    _solo_de_prueba(telefono)
    correo = mensual.correo_de_uno(jugador)
    if not correo.contenido["torneos"]:
        raise WhatsAppError(f"{jugador.nombre} no tiene torneos en estos meses.")
    p, idioma, variables = _de_calendario(correo)
    m = Mensaje.objects.create(tipo=T.PRUEBA, telefono=telefono, quien=f"Prueba: {jugador.nombre}"[:40],
                               plantilla=p.nombre, idioma=idioma, variables=variables,
                               texto=p.texto(idioma, variables), creado_por=usuario)
    return despachar(m, calendario=correo)


def enviar_prueba(telefono, plantilla, idioma, usuario):
    """Una plantilla con datos de ejemplo, ya mismo, a un teléfono de prueba."""
    _solo_de_prueba(telefono)
    p = plantillas.TODAS.get(plantilla)
    if p is None or idioma not in p.cuerpo:
        raise WhatsAppError("Elige el mensaje que quieres probar.")
    variables = p.ejemplo[idioma]
    if p.nombre in CON_CALENDARIO:
        variables = [*variables[:-1], _meses_de_muestra(idioma)[2]]
    m = Mensaje.objects.create(tipo=T.PRUEBA, telefono=telefono, quien="Prueba", plantilla=p.nombre, idioma=idioma,
                               variables=variables, texto=p.texto(idioma, variables), creado_por=usuario)
    return despachar(m)


# ---------------------------------------------------------------- lo que cuenta Meta después

ORDEN = {E.ENVIANDO: 0, E.ENVIADO: 1, E.ENTREGADO: 2, E.LEIDO: 3}
ESTADO_META = {"sent": E.ENVIADO, "delivered": E.ENTREGADO, "read": E.LEIDO}


def _hora(sello):
    try:
        return datetime.fromtimestamp(int(sello), tz=timezone.get_current_timezone())
    except (TypeError, ValueError, OverflowError, OSError):
        return timezone.now()


def apuntar_estado(s):
    """Un aviso de estado. Pueden llegar repetidos y desordenados: solo se avanza."""
    with transaction.atomic():
        m = Mensaje.objects.select_for_update().filter(wamid=s.get("id") or "-").first()
        if m is None:
            return None
        cuando = _hora(s.get("timestamp"))
        categoria = (s.get("pricing") or {}).get("category")
        if categoria:
            m.categoria = str(categoria)[:30]
        if s.get("status") == "failed":
            if m.estado in (E.ENTREGADO, E.LEIDO, E.FALLIDO):
                return m
            error = (s.get("errors") or [{}])[0]
            detalle = (error.get("error_data") or {}).get("details") or error.get("title") or ""
            m.save(update_fields=["categoria"])
            return _fallo(m, meta.motivo(error.get("code"), detalle), error.get("code") or "")
        nuevo = ESTADO_META.get(s.get("status"))
        if nuevo is None:
            return m
        if nuevo in (E.ENTREGADO, E.LEIDO) and m.entregado_en is None:
            m.entregado_en = cuando
        if nuevo == E.LEIDO and m.leido_en is None:
            m.leido_en = cuando
        if m.estado not in ORDEN or ORDEN[nuevo] > ORDEN[m.estado]:
            m.estado, m.error, m.codigo_error = nuevo, "", ""
        m.save()
        return m


# ---------------------------------------------------------------- lo que contestan

BAJAS = {"BAJA", "STOP", "UNSUBSCRIBE", "DAR DE BAJA", "DARME DE BAJA"}
ALTAS = {"ALTA", "START"}
ADJUNTOS = {"image": "una foto", "video": "un vídeo", "audio": "un audio", "voice": "un audio",
            "document": "un documento", "sticker": "un sticker", "location": "una ubicación",
            "contacts": "un contacto"}


def _clave(texto):
    t = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Z ]", "", t.upper()).strip()


def _texto_de(m):
    tipo = m.get("type") or ""
    if tipo == "text":
        return (m.get("text") or {}).get("body") or ""
    if tipo == "button":
        return (m.get("button") or {}).get("text") or ""
    if tipo == "interactive":
        i = m.get("interactive") or {}
        return (i.get("button_reply") or i.get("list_reply") or {}).get("title") or ""
    if tipo == "reaction":
        return (m.get("reaction") or {}).get("emoji") or ""
    pie = (m.get(tipo) or {}).get("caption") if isinstance(m.get(tipo), dict) else ""
    que = ADJUNTOS.get(tipo)
    return f"[Ha mandado {que}; la aplicación no lo guarda]{f' {pie}' if pie else ''}" if que else ""


def _boton_de(m):
    """El identificador del botón o de la fila que ha tocado."""
    if m.get("type") == "button":
        return str((m.get("button") or {}).get("payload") or "")[:200]
    i = (m.get("interactive") or {}) if m.get("type") == "interactive" else {}
    return str((i.get("button_reply") or i.get("list_reply") or {}).get("id") or "")[:200]


def _entrenador_de(telefono, previo):
    """El entrenador que escribe, o None si es una familia. Un móvil puede ser
    las dos cosas: manda a qué contesta y, si no, lo último que se le mandó."""
    c = ContactoEntrenador.objects.filter(telefono=telefono).select_related("entrenador").first() if telefono else None
    if c is None:
        return None
    if InscritoUTR.objects.filter(telefono=telefono, torneo__fecha__gte=timezone.localdate()).exists():
        # También juega un torneo UTR: hasta que pase se le atiende como a los
        # demás inscritos, salvo si está contestando a quién le falta hoy.
        if previo is None or not (previo.parte_id or previo.tipo in (T.UTR, T.ASISTENTE)):
            previo = (Mensaje.objects.filter(telefono=telefono, tipo__in=[T.PARTE, T.UTR, T.ASISTENTE],
                                             creado_en__gte=timezone.now() - VENTANA).order_by("-pk").first())
        return c.entrenador if previo is not None and previo.parte_id else None
    if previo is None or not (previo.jugador_id or previo.parte_id):
        previo = (Mensaje.objects.filter(telefono=telefono, tipo__in=[T.INFORME, T.CALENDARIO, T.PARTE])
                  .order_by("-pk").first())
    return None if previo is not None and previo.jugador_id else c.entrenador


def _recibir_de_entrenador(r):
    """Si no es una baja, sigue en la conversación del día."""
    from . import partes

    clave = _clave(r.texto) if r.tipo == "text" else ""
    if clave in BAJAS | ALTAS:
        ContactoEntrenador.objects.filter(telefono=r.telefono).update(
            baja_en=timezone.now() if clave in BAJAS else None)
        if clave in BAJAS:
            Mensaje.objects.filter(telefono=r.telefono, estado=E.PENDIENTE, tipo__in=[T.PARTE, T.MANUAL]).update(
                estado=E.ANULADO, error="Ha pedido la baja.")
        _contestar(r, "baja_entrenador" if clave in BAJAS else "alta_entrenador", "ES")
        return r
    if not r.boton and Conversacion.con_persona(r.telefono):
        # Alguien le está escribiendo a mano: esto es para esa persona. Los
        # botones sí, que son la respuesta a una pregunta del asistente.
        if r.adjunto:
            voz.en_segundo_plano(r.pk, "es", [j.nombre for j in partes.sus_jugadores(r.entrenador)])
        return r
    r.atender = True
    r.save(update_fields=["atender"])
    partes.en_segundo_plano(r.pk)
    return r


def _si_se_le_esperaba(r):
    """Contesta a quien le escribió primero desde Conversaciones: sigue siendo
    para esa persona, no para el asistente, y se le avisa."""
    from academy.models import Aviso

    m = (Mensaje.objects.filter(telefono=r.telefono).exclude(estado__in=[E.ANULADO, E.FALLIDO])
         .select_related("creado_por").order_by("-pk").first())
    if m is None or m.plantilla != plantillas.ABRIR_CHAT.nombre or _clave(r.texto) in BAJAS:
        return
    if r.recibido_en < m.creado_en.replace(microsecond=0) or Conversacion.con_persona(r.telefono):
        return  # venía de antes, o ya se está hablando
    Conversacion.objects.update_or_create(clave=r.telefono, defaults={
        "persona": m.creado_por, "persona_hasta": timezone.now() + Conversacion.PARADA})
    if m.creado_por_id:
        Aviso.objects.create(
            usuario=m.creado_por, tipo=Aviso.Tipo.GENERAL,
            titulo=f"Te ha contestado {m.quien or bonito(m.telefono)} por WhatsApp"[:160],
            mensaje="Ya puedes escribirle en WhatsApp › Conversaciones, durante 24 horas.")


def recibir(m, perfil=""):
    """Guarda lo que ha mandado una familia o un entrenador y decide qué hacer
    con ello. Meta puede repetir el mismo: se atiende una vez."""
    from . import asistente, utr

    telefono = re.sub(r"\D", "", m.get("from") or "")[:15]
    previo = Mensaje.objects.filter(wamid=(m.get("context") or {}).get("id") or "-").select_related("jugador").first()
    ent = _entrenador_de(telefono, previo)
    contacto = Contacto.objects.filter(telefono=telefono).order_by("-acepta", "pk").first() if telefono else None
    ultimo = (Mensaje.objects.filter(telefono=telefono, jugador__isnull=False).order_by("-creado_en").first()
              if telefono else None)
    jugador = (previo.jugador if previo else None) or (ultimo.jugador if ultimo else None) or (
        contacto.jugador if contacto else None)
    r, nuevo = Recibido.objects.get_or_create(wamid=(m.get("id") or "")[:200], defaults={
        "telefono": telefono, "usuario_meta": str(m.get("from_user_id") or "")[:80],
        "nombre_perfil": str(perfil or "")[:80], "tipo": (m.get("type") or "")[:20], "texto": _texto_de(m),
        "adjunto": voz.adjunto_de(m),
        "jugador": None if ent else jugador, "entrenador": ent, "boton": _boton_de(m), "respuesta_a": previo, "recibido_en": _hora(m.get("timestamp"))})
    if not nuevo or r.tipo in ("reaction", "system", "unsupported"):
        return r
    if telefono:
        _si_se_le_esperaba(r)
    if ent is not None and previo is not None and previo.tipo == T.UTR:
        # Un entrenador que es responsable del torneo contesta a un aviso: no va de faltas.
        r.reenviar = True
        r.save(update_fields=["reenviar"])
        return r
    if ent is not None:
        return _recibir_de_entrenador(r)
    clave = _clave(r.texto) if r.tipo in ("text", "button", "interactive") else ""
    idioma = (previo or ultimo).idioma if (previo or ultimo) else "ES"
    solo_utr = contacto is None and bool(telefono) and InscritoUTR.objects.filter(telefono=telefono).exists()
    if contacto is None and not solo_utr and utr.es_responsable(telefono):
        r.reenviar = True  # contesta a un aviso del torneo: lo lee una persona, también si pide la baja
    elif clave in BAJAS and telefono:
        # A todos los jugadores que tenga ese móvil (hermanos).
        Contacto.objects.filter(telefono=telefono, baja_en__isnull=True).update(baja_en=timezone.now())
        InscritoUTR.objects.filter(telefono=telefono, baja_en__isnull=True).update(baja_en=timezone.now())
        Mensaje.objects.filter(telefono=telefono, estado=E.PENDIENTE).exclude(tipo=T.RESPUESTA).update(
            estado=E.ANULADO, error="Ha pedido la baja.")
        _contestar(r, "baja_utr" if solo_utr else "baja", idioma)
        r.reenviar = True
    elif clave in ALTAS and telefono and (solo_utr or Contacto.objects.filter(telefono=telefono, acepta=True).exists()):
        Contacto.objects.filter(telefono=telefono).update(baja_en=None)
        InscritoUTR.objects.filter(telefono=telefono).update(baja_en=None)
        _contestar(r, "alta_utr" if solo_utr else "alta", idioma)
    elif utr.respuesta(r):
        utr.contestar(r, utr.respuesta(r))
        return r
    elif asistente.contesta(telefono):
        r.atender = True
        r.save(update_fields=["atender"])
        asistente.en_segundo_plano(r.pk)
        return r
    else:
        ya = Mensaje.objects.filter(telefono=telefono, tipo__in=[T.RESPUESTA, T.MANUAL],
                                    creado_en__gte=timezone.now() - VENTANA)
        if telefono and not ya.exists() and not Conversacion.con_persona(telefono):
            _contestar(r, "generica", idioma)
        r.reenviar = True
    r.save(update_fields=["reenviar"])
    if r.adjunto:  # una nota de voz: el correo a gestion@ esperará a lo que dice
        voz.en_segundo_plano(r.pk, idioma.lower(), [r.jugador.nombre] if r.jugador else ())
    return r


def _contestar(r, cual, idioma):
    """Texto libre, dentro de las 24 h. Sale con el programador; de noche
    también: acaba de escribir."""
    textos = plantillas.RESPUESTAS[cual]
    return Mensaje.objects.create(tipo=T.RESPUESTA, jugador=r.jugador, telefono=r.telefono, idioma=idioma,
                                  texto=textos.get(idioma, textos["ES"]))


def reenviar_recibidos():
    """Manda por correo a gestion@ y al head coach lo que han contestado. Si el
    correo falla, se prueba hasta cinco veces; en la pantalla sigue estando."""
    from django.conf import settings
    from django.core.mail import EmailMessage

    from evaluaciones.informes import _correo_de_la_cuenta, correo_configurado
    from torneos.mensual import responder_a

    if not correo_configurado():
        return 0
    n = 0
    for r in (Recibido.objects.filter(reenviar=True, reenviado_en__isnull=True, reenvio_intentos__lt=5)
              # Un audio que aún se está escuchando: luego, con lo que dice.
              .exclude(adjunto__gt="", transcrito=False, recibido_en__gt=timezone.now() - voz.ESCUCHANDO)
              .select_related("jugador__entrenador_responsable", "respuesta_a").order_by("pk")[:20]):
        Recibido.objects.filter(pk=r.pk).update(reenvio_intentos=F("reenvio_intentos") + 1)
        contacto = Contacto.objects.filter(telefono=r.telefono, jugador=r.jugador).first() if r.telefono else None
        quien = (contacto.quien if contacto else "") or r.nombre_perfil or "Alguien"
        de = f"{quien} (familia de {r.jugador.nombre})" if r.jugador else quien
        inscrito = InscritoUTR.objects.filter(telefono=r.telefono).order_by("-torneo__fecha", "pk").first() if r.telefono else None
        if inscrito is not None and not r.jugador:
            de = f"{inscrito.nombre} (inscrito en el torneo UTR del {inscrito.torneo.fecha:%d/%m})"
        if r.transcrito:
            lineas = [f"{de} ha mandado un audio por WhatsApp. Dice (pasado a texto automáticamente, puede "
                      "tener algún error):", "", r.texto or "(no se entiende nada)", ""]
        else:
            lineas = [f"{de} ha contestado por WhatsApp:", "", r.texto or "(sin texto)", ""]
        if r.respuesta_a and r.respuesta_a.texto:
            lineas += [f"Contestaba a: {r.respuesta_a.get_tipo_display().lower()} del "
                       f"{timezone.localtime(r.respuesta_a.creado_en):%d/%m/%Y}.", ""]
        if r.nota:
            lineas += [f"Lo pasa el asistente: {r.nota}", ""]
        if r.telefono:
            lineas += [f"Su móvil: {bonito(r.telefono)}.", ""]
        lineas.append("Si respondes a este correo, la familia no lo recibe. Dirección y Administración pueden "
                      "contestarle desde la aplicación, en WhatsApp › Conversaciones, en las 24 horas siguientes.")
        para = responder_a(r.jugador) if r.jugador else [_correo_de_la_cuenta()]
        try:
            EmailMessage(f"WhatsApp de {de} · G Tenis"[:200].replace("\n", " "), "\n".join(lineas),
                         settings.DEFAULT_FROM_EMAIL, para).send(fail_silently=False)
        except Exception:  # noqa: BLE001
            log.warning("No se ha podido reenviar la respuesta %s", r.pk, exc_info=True)
            continue
        Recibido.objects.filter(pk=r.pk).update(reenviado_en=timezone.now())
        n += 1
    return n


# ---------------------------------------------------------------- para las pantallas

def resumen(mensajes, contactos, con_telefono=True, encendido=True):
    """Lo que se enseña junto a un informe o un calendario: a quién le llega
    por WhatsApp y cómo ha ido. Con lo precargado, sin más consultas.
    `encendido`: lo que dice `salen`; apagado, no le va a llegar a nadie."""
    ultimos = {}
    for m in sorted(mensajes, key=lambda m: m.pk):
        ultimos[m.telefono] = m
    ver = bonito if con_telefono else (lambda t: "")
    return {
        "contactos": [{"quien": c.nombre, "telefono": ver(c.telefono)} for c in contactos
                      if encendido and c.recibe],
        "mensajes": [{
            "id": m.pk, "quien": m.quien or "Familia", "telefono": ver(m.telefono), "estado": m.estado,
            "estado_display": m.get_estado_display(), "error": m.error,
            "sale_en": m.salir_desde if m.estado == E.PENDIENTE else None,
            "cuando": m.leido_en or m.entregado_en or m.enviado_en or m.creado_en,
        } for m in ultimos.values()],
    }
