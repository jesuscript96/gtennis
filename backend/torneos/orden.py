"""Orden y color del calendario de torneos (04/12/2026, decisión del club).

En amarillo, y los primeros de cada semana:

- Los torneos profesionales, los dé de alta quien los dé (15/12/2026): ITF M
  (M15, M25…), ITF W (W15, W35…), Challenger, ATP y WTA. Antes iba solo por
  quién lo daba de alta y los que metía dirección para el grupo de Dani salían
  en blanco.
- Los que da de alta Dani Gimeno, sean del tipo que sean (es el calendario de
  su grupo).

Después van los de Pablo, luego los de Santi y luego el resto (los del Excel,
los de dirección…). Quién los dio de alta va por nombre de usuario, como
`views.TORNEOS_TODA_LA_ACADEMIA`.
"""
import re

# Los suyos, siempre en amarillo.
EN_AMARILLO = "daniel.gimeno"
# Detrás de los amarillos, en este orden.
ORDEN_CREADORES = ("pablo.gil", "santi.panzarassa")

# «ITF M», «ITF W», «ITF M y W», «Challenger», «ATP», «WTA». No «ITF Junior»
# ni «MARCA».
CIRCUITO_PRO = re.compile(r"\b(challengers?|atp|wta)\b|\bitf\s+[mw]\d*\b", re.I)
# «M25», «W75». No «J60».
NIVEL_PRO = re.compile(r"^[MW]\s?\d+$", re.I)
# Solo si no se ha dicho el circuito: «CH Oeiras POR 75».
NOMBRE_PRO = re.compile(r"\b(challengers?|ch|atp|wta)\b", re.I)


def _usuario(torneo):
    return torneo.creado_por.username if torneo.creado_por_id and torneo.creado_por else ""


def es_profesional(torneo):
    """ITF M, ITF W, Challenger, ATP o WTA: lo dice el circuito o el nivel (que
    se rellena solo con el «M25» del nombre); sin circuito, el nombre."""
    circuito = (torneo.circuito or "").strip()
    if CIRCUITO_PRO.search(circuito) or NIVEL_PRO.match((torneo.nivel or "").strip()):
        return True
    return not circuito and bool(NOMBRE_PRO.search(torneo.nombre or ""))


def en_amarillo(torneo):
    return _usuario(torneo) == EN_AMARILLO or es_profesional(torneo)


def orden_creador(torneo):
    """0 los amarillos, 1 Pablo, 2 Santi, 3 el resto."""
    if en_amarillo(torneo):
        return 0
    u = _usuario(torneo)
    return 1 + (ORDEN_CREADORES.index(u) if u in ORDEN_CREADORES else len(ORDEN_CREADORES))
