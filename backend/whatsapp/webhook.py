"""Adonde llama Meta: si cada mensaje ha salido, se ha entregado o se ha leído,
y lo que contestan las familias. Es público, así que no se atiende nada que no
venga firmado con el secreto de la aplicación."""
import hashlib
import hmac
import json
import logging

from django.conf import settings
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from . import servicio

log = logging.getLogger(__name__)


def firma_valida(cuerpo, cabecera):
    secreto = settings.WHATSAPP_APP_SECRET
    if not secreto or not (cabecera or "").startswith("sha256="):
        return False
    esperada = hmac.new(secreto.encode(), cuerpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperada.encode(), cabecera[7:].encode())


@csrf_exempt
@require_http_methods(["GET", "POST"])
def webhook(request):
    if request.method == "GET":
        # Al darlo de alta, Meta comprueba que es nuestro.
        clave = settings.WHATSAPP_VERIFY_TOKEN
        dada = request.GET.get("hub.verify_token", "")
        if (clave and request.GET.get("hub.mode") == "subscribe"
                and hmac.compare_digest(dada.encode(), clave.encode())):
            return HttpResponse(request.GET.get("hub.challenge", "")[:200], content_type="text/plain")
        return HttpResponse(status=403)
    if not firma_valida(request.body, request.headers.get("X-Hub-Signature-256")):
        return HttpResponse(status=403)
    try:
        datos = json.loads(request.body)
        cambios = [c for e in datos.get("entry") or [] for c in e.get("changes") or []]
    except (ValueError, AttributeError, TypeError):
        return HttpResponse(status=400)
    for c in cambios:
        if c.get("field") == "messages":
            _con_cuidado(_atender, c.get("value") or {})
    # Siempre 200: con otra cosa, Meta lo repite durante días.
    return HttpResponse("ok", content_type="text/plain")


def _atender(valor):
    numero = (valor.get("metadata") or {}).get("phone_number_id")
    if numero and settings.WHATSAPP_PHONE_ID and numero != settings.WHATSAPP_PHONE_ID:
        return  # de otro número de la misma cuenta
    for s in valor.get("statuses") or []:
        _con_cuidado(servicio.apuntar_estado, s)
    perfiles = {p.get("wa_id") or p.get("user_id"): (p.get("profile") or {}).get("name")
                for p in valor.get("contacts") or []}
    for m in valor.get("messages") or []:
        _con_cuidado(lambda m: servicio.recibir(m, perfiles.get(m.get("from") or m.get("from_user_id"))), m)


def _con_cuidado(fn, *args):
    """Uno que falle no se lleva por delante a los demás."""
    try:
        fn(*args)
    except Exception:  # noqa: BLE001
        log.exception("WhatsApp: no se ha podido atender un aviso de Meta")
