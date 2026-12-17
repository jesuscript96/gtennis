"""Lo que se habla con Meta (Cloud API de WhatsApp). Solo red: qué se manda y a
quién se decide en `servicio`."""
import logging
from urllib.parse import urlparse

import requests
from django.conf import settings

log = logging.getLogger(__name__)

GRAPH = "https://graph.facebook.com"
ESPERA = (10, 60)  # segundos para conectar y para contestar

# Los fallos que Meta numera, dichos para quien lo lee en la aplicación.
MOTIVOS = {
    131026: "Ese número no tiene WhatsApp, o tiene una versión muy antigua.",
    131030: "Con el número de prueba de Meta, solo se puede escribir a los teléfonos autorizados en su panel.",
    131047: "Han pasado más de 24 horas desde su último mensaje: ya no se le puede contestar con texto libre.",
    131049: "Meta no lo ha entregado por sus límites de mensajes por persona. Se puede probar más tarde.",
    131050: "Esa persona ha bloqueado este tipo de mensajes en su WhatsApp.",
    131042: "Meta no ha podido cobrar: hay que revisar la tarjeta de la cuenta de WhatsApp.",
    131037: "Meta aún no ha aprobado el nombre del número.",
    131031: "Meta ha restringido la cuenta de WhatsApp: hay que mirarlo en su panel.",
    368: "Meta ha restringido la cuenta de WhatsApp: hay que mirarlo en su panel.",
    131053: "Meta no ha admitido el PDF.",
    132000: "La plantilla aprobada en Meta no coincide con la de la aplicación.",
    132001: "Meta aún no ha aprobado esta plantilla en ese idioma.",
    132012: "La plantilla aprobada en Meta no coincide con la de la aplicación.",
    132015: "Meta ha parado esta plantilla por quejas de quienes la reciben.",
    132016: "Meta ha desactivado esta plantilla por quejas de quienes la reciben.",
    133010: "El número no está dado de alta en la API de WhatsApp.",
    131045: "El número no está dado de alta en la API de WhatsApp.",
    190: "La clave de WhatsApp ha caducado o no es válida.",
    0: "La clave de WhatsApp ha caducado o no es válida.",
    10: "La clave de WhatsApp no tiene permiso para enviar.",
    3: "La clave de WhatsApp no tiene permiso para enviar.",
    200: "La clave de WhatsApp no tiene permiso para enviar.",
}
# Pasan solos: se vuelve a intentar.
PASAJEROS = {1, 2, 4, 80007, 130429, 131000, 131016, 131056, 131057, 133004}


class MetaError(Exception):
    """`reintentar`: es seguro volver a probar (no ha salido). `dudoso`: no se
    sabe si ha salido, así que no se repite solo."""

    def __init__(self, texto, codigo="", reintentar=False, dudoso=False):
        super().__init__(texto)
        self.codigo = str(codigo)
        self.reintentar = reintentar
        self.dudoso = dudoso


def faltan():
    """Lo que falta por configurar para poder enviar."""
    return [n for n in ("WHATSAPP_TOKEN", "WHATSAPP_PHONE_ID") if not getattr(settings, n, "")]


def configurado():
    return not faltan()


def motivo(codigo, texto=""):
    try:
        conocido = MOTIVOS.get(int(codigo))
    except (TypeError, ValueError):
        conocido = None
    return conocido or (f"Meta dice: {texto}" if texto else "Meta no ha dado el motivo.")[:300]


def _pedir(metodo, ruta, **kw):
    cabeceras = {"Authorization": f"Bearer {settings.WHATSAPP_TOKEN}", **kw.pop("headers", {})}
    url = f"{GRAPH}/{settings.WHATSAPP_API_VERSION}/{ruta}"
    try:
        r = requests.request(metodo, url, headers=cabeceras, timeout=ESPERA, **kw)
    except requests.ConnectTimeout as e:
        raise MetaError("No se ha podido conectar con Meta.", reintentar=True) from e
    except requests.ConnectionError as e:
        # Cortada a medias: puede haber llegado la petición.
        raise MetaError("Se ha cortado la conexión con Meta.", dudoso=True) from e
    except requests.RequestException as e:
        raise MetaError("Meta no ha contestado a tiempo.", dudoso=True) from e
    try:
        datos = r.json()
    except ValueError:
        datos = {}
    if r.ok and not datos.get("error"):
        return datos
    error = datos.get("error") or {}
    codigo = error.get("code", r.status_code)
    detalle = (error.get("error_data") or {}).get("details") or error.get("message") or ""
    log.warning("WhatsApp: %s %s → %s %s %s", metodo, ruta.split("/")[-1], r.status_code, codigo, detalle[:200])
    pasajero = codigo in PASAJEROS or r.status_code == 429 or r.status_code >= 500
    raise MetaError(motivo(codigo, detalle), codigo=codigo, reintentar=pasajero)


# De dónde da Meta los archivos que manda la gente: solo ahí va la clave.
SERVIDORES_DE_ARCHIVOS = (".fbsbx.com", ".facebook.com", ".fbcdn.net", ".whatsapp.net")


def bajar(adjunto):
    """Un archivo que ha mandado alguien (una nota de voz). Meta da primero una
    dirección que caduca en minutos y luego el archivo, con la misma clave."""
    url = str(_pedir("GET", adjunto).get("url") or "")
    servidor = urlparse(url).hostname or ""
    if not url.startswith("https://") or not servidor.endswith(SERVIDORES_DE_ARCHIVOS):
        raise MetaError("Meta no ha dado el archivo.")
    try:
        r = requests.get(url, headers={"Authorization": f"Bearer {settings.WHATSAPP_TOKEN}"}, timeout=ESPERA)
    except requests.RequestException as e:
        raise MetaError("No se ha podido bajar el archivo de Meta.", reintentar=True) from e
    if not r.ok:
        raise MetaError(f"Meta no ha dado el archivo ({r.status_code}).", reintentar=True)
    return r.content


def subir_pdf(nombre, contenido):
    """Sube el PDF (Meta lo guarda 30 días) y devuelve su identificador."""
    try:
        d = _pedir("POST", f"{settings.WHATSAPP_PHONE_ID}/media",
                   data={"messaging_product": "whatsapp", "type": "application/pdf"},
                   files={"file": (nombre, contenido, "application/pdf")})
    except MetaError as e:
        # Subir otra vez el PDF no molesta a nadie.
        raise MetaError(str(e), e.codigo, reintentar=e.reintentar or e.dudoso) from e
    return d["id"]


def _enviar(telefono, cuerpo):
    d = _pedir("POST", f"{settings.WHATSAPP_PHONE_ID}/messages",
               json={"messaging_product": "whatsapp", "recipient_type": "individual", "to": telefono, **cuerpo})
    try:
        return d["messages"][0]["id"]
    except (KeyError, IndexError) as e:
        raise MetaError("Meta ha contestado sin identificador del mensaje.", dudoso=True) from e


def enviar_plantilla(telefono, plantilla, idioma, variables, pdf=None, botones=()):
    """`pdf`: (identificador, nombre del fichero). `botones`: lo que devuelve cada
    uno al tocarlo, en el orden de la plantilla. Devuelve el id del mensaje."""
    partes = []
    if pdf:
        partes.append({"type": "header", "parameters": [
            {"type": "document", "document": {"id": pdf[0], "filename": pdf[1]}}]})
    if variables:
        partes.append({"type": "body", "parameters": [
            # Meta rechaza saltos de línea, tabuladores y más de 4 espacios seguidos.
            {"type": "text", "text": " ".join(str(v).split())} for v in variables]})
    partes += [{"type": "button", "sub_type": "quick_reply", "index": str(i),
                "parameters": [{"type": "payload", "payload": b}]} for i, b in enumerate(botones)]
    return _enviar(telefono, {"type": "template", "template": {
        "name": plantilla, "language": {"code": idioma}, "components": partes}})


def enviar_texto(telefono, texto):
    return _enviar(telefono, {"type": "text", "text": {"body": texto, "preview_url": False}})


def enviar_opciones(telefono, texto, opciones):
    """Texto con botones o con una lista debajo. Como el texto libre, solo en las
    24 h siguientes a que haya escrito."""
    if opciones.get("lista"):
        que = {"type": "list", "action": {"button": opciones["abrir"], "sections": [{"rows": [
            {"id": o["id"], "title": o["titulo"], **({"description": o["detalle"]} if o.get("detalle") else {})}
            for o in opciones["lista"]]}]}}
    else:
        que = {"type": "button", "action": {"buttons": [
            {"type": "reply", "reply": {"id": o["id"], "title": o["titulo"]}} for o in opciones["botones"]]}}
    return _enviar(telefono, {"type": "interactive", "interactive": {**que, "body": {"text": texto}}})


# ---------------------------------------------------------------- plantillas

def plantillas():
    """{(nombre, idioma de Meta): estado} de las que hay en la cuenta."""
    if not (settings.WHATSAPP_TOKEN and settings.WHATSAPP_CUENTA_ID):
        return {}
    d = _pedir("GET", f"{settings.WHATSAPP_CUENTA_ID}/message_templates",
               params={"fields": "name,language,status,category,rejected_reason", "limit": 200})
    return {(p["name"], p["language"]): p for p in d.get("data", [])}


def subir_ejemplo(nombre, contenido):
    """El PDF de muestra que Meta pide para revisar una plantilla con documento."""
    s = _pedir("POST", f"{settings.WHATSAPP_APP_ID}/uploads",
               params={"file_name": nombre, "file_length": len(contenido), "file_type": "application/pdf"})
    d = _pedir("POST", s["id"], data=contenido,
               headers={"Authorization": f"OAuth {settings.WHATSAPP_TOKEN}", "file_offset": "0",
                        "Content-Type": "application/octet-stream"})
    return d["h"]


def crear_plantilla(nombre, idioma, categoria, componentes):
    return _pedir("POST", f"{settings.WHATSAPP_CUENTA_ID}/message_templates",
                  json={"name": nombre, "language": idioma, "category": categoria, "components": componentes})
