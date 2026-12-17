"""Las notas de voz que llegan por WhatsApp, a texto. El audio se baja de Meta y
se escucha en el propio servidor (`escuchar.py`): no sale a ningún otro
servicio ni se guarda; solo queda el texto, en `Recibido.texto`."""
import fcntl
import json
import logging
import subprocess
import sys
import tempfile
import threading
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import connection

from . import meta
from .escuchar import MAXIMO
from .models import Recibido

log = logging.getLogger(__name__)

AUDIOS = ("audio", "voice")
ESPERA = 300  # segundos: lo más que se deja escuchando un audio
# Mientras se escucha uno, no lo repesca nadie más (ni el correo a gestion@).
ESCUCHANDO = timedelta(seconds=ESPERA + 120)
CERROJO = Path(tempfile.gettempdir()) / "gtennis-escuchar.lock"
SCRIPT = Path(__file__).with_name("escuchar.py")


class NoSeHaPodido(Exception):
    """`definitivo`: no se arregla probando otra vez; el texto es para quien
    lo ha mandado."""

    def __init__(self, texto, definitivo=False):
        super().__init__(texto)
        self.definitivo = definitivo


def adjunto_de(m):
    """El identificador del audio en Meta, si lo que ha llegado es un audio."""
    tipo = m.get("type") or ""
    return str((m.get(tipo) or {}).get("id") or "")[:100] if tipo in AUDIOS else ""


def pista(nombres):
    """Lo que se le da a Whisper para que escriba bien los nombres."""
    return ("G Tennis. Jugadores: " + ", ".join(nombres) + ".")[:800] if nombres else "G Tennis."


def escuchar(contenido, idioma="es", nombres=()):
    """El texto de un audio. De uno en uno en cada máquina: cada uno ocupa
    casi 1 GB mientras dura."""
    with tempfile.NamedTemporaryFile(suffix=".ogg") as f, open(CERROJO, "w") as cerrojo:
        f.write(contenido)
        f.flush()
        fcntl.flock(cerrojo, fcntl.LOCK_EX)
        try:
            r = subprocess.run(
                [settings.WHISPER_PYTHON or sys.executable, "-I", str(SCRIPT), f.name, idioma,
                 settings.WHISPER_MODELO, pista(nombres)],
                capture_output=True, text=True, timeout=ESPERA)
        except subprocess.TimeoutExpired as e:
            raise NoSeHaPodido("Ha tardado demasiado en escucharlo.") from e
        finally:
            fcntl.flock(cerrojo, fcntl.LOCK_UN)
    if r.returncode != 0:
        log.error("WhatsApp: no se ha podido escuchar un audio (%s): %s", r.returncode, r.stderr[-1500:])
        raise NoSeHaPodido("No se ha podido escuchar.")
    try:
        datos = json.loads(r.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError) as e:
        raise NoSeHaPodido("No se ha podido escuchar.") from e
    if datos.get("largo"):
        raise NoSeHaPodido(f"Tu audio dura más de {MAXIMO // 60} minutos y no lo puedo escuchar. ¿Me lo "
                           "escribes o me mandas uno más corto?", definitivo=True)
    return str(datos.get("texto") or "").strip()


def a_la_vista(r):
    """Cómo se enseña en la pantalla lo que ha llegado: un audio, con su marca."""
    return f"🎤 {r.texto or '(un audio sin palabras)'}" if r.transcrito else r.texto


def transcribir(r, idioma="es", nombres=()):
    """Baja el audio de un `Recibido`, lo escucha y deja el texto en él."""
    texto = escuchar(meta.bajar(r.adjunto), idioma, nombres)
    Recibido.objects.filter(pk=r.pk).update(texto=texto, transcrito=True)
    r.texto, r.transcrito = texto, True
    return texto


def en_segundo_plano(pk, idioma="es", nombres=()):
    """El audio de una familia: se escucha aparte, para que el correo a gestion@
    lleve lo que dice. Si no se puede, el correo sale igual, sin el texto."""
    def corre():
        try:
            r = Recibido.objects.filter(pk=pk, transcrito=False).first()
            if r is not None:
                transcribir(r, idioma, nombres)
        except Exception:  # noqa: BLE001
            log.exception("WhatsApp: no se ha podido escuchar el audio %s", pk)
        finally:
            connection.close()

    threading.Thread(target=corre, daemon=True).start()
