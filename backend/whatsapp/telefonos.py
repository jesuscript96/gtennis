"""Teléfonos para WhatsApp: se guardan en formato internacional, solo cifras
(«34600112233»), que es como los pide Meta y como llegan en las respuestas."""
import re


class TelefonoMalo(ValueError):
    """El teléfono no vale para WhatsApp; el texto dice por qué."""


def normalizar(texto):
    """«600 11 22 33», «+34 600-112-233» o «0034…» → «34600112233». Sin prefijo
    se entiende que es español; uno de fuera tiene que llevarlo."""
    crudo = str(texto or "").strip()
    cifras = re.sub(r"\D", "", crudo)
    if not cifras:
        raise TelefonoMalo("Pon el teléfono.")
    con_prefijo = crudo.startswith("+")
    if not con_prefijo and cifras.startswith("00"):
        cifras, con_prefijo = cifras[2:], True
    if not con_prefijo:
        if len(cifras) == 9:
            cifras = "34" + cifras
        elif not (len(cifras) == 11 and cifras.startswith("34")):
            raise TelefonoMalo(f"«{crudo}»: si es de fuera de España, ponlo con su prefijo (por ejemplo, +44…).")
    if cifras.startswith("34"):
        if len(cifras) != 11:
            raise TelefonoMalo(f"«{crudo}»: a un número español le tocan 9 cifras.")
        if cifras[2] not in "67":
            raise TelefonoMalo(f"«{crudo}» es un fijo: para WhatsApp hace falta un móvil.")
    if not 8 <= len(cifras) <= 15 or cifras.startswith("0"):
        raise TelefonoMalo(f"«{crudo}» no parece un teléfono completo.")
    return cifras


def sugerido(texto):
    """Lo que se puede aprovechar del teléfono de la ficha, o «»."""
    try:
        return normalizar(texto)
    except TelefonoMalo:
        return ""


def bonito(telefono):
    """«+34 600 11 22 33» para enseñarlo."""
    t = str(telefono or "")
    if len(t) == 11 and t.startswith("34"):
        return f"+34 {t[2:5]} {t[5:7]} {t[7:9]} {t[9:]}"
    return f"+{t}" if t else ""
