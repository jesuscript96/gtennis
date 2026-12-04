"""Orden y color del calendario de torneos según quién da de alta cada torneo
(04/12/2026, decisión del club).

Los torneos que da de alta Dani Gimeno salen en amarillo (es el calendario de
su grupo). En cada semana van primero los de Dani, luego los de Pablo y luego
los de Santi; el resto (los del Excel, los de dirección…) después, como antes.
Va por nombre de usuario, como `views.TORNEOS_TODA_LA_ACADEMIA`.
"""

# De quién van primero, en este orden.
ORDEN_CREADORES = ("daniel.gimeno", "pablo.gil", "santi.panzarassa")
# Los suyos, en amarillo.
EN_AMARILLO = "daniel.gimeno"


def _usuario(torneo):
    return torneo.creado_por.username if torneo.creado_por_id and torneo.creado_por else ""


def orden_creador(torneo):
    """0 Dani, 1 Pablo, 2 Santi, 3 el resto."""
    u = _usuario(torneo)
    return ORDEN_CREADORES.index(u) if u in ORDEN_CREADORES else len(ORDEN_CREADORES)


def en_amarillo(torneo):
    return _usuario(torneo) == EN_AMARILLO
