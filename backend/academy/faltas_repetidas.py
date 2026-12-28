"""No apuntar dos veces la misma falta de un entrenador (28/12/2026).

El calendario dejaba declarar otra vez un día que ya la tenía, y al quitar una
quedaba la otra. Aquí se ve qué días de los pedidos ya están cubiertos: por una
falta de todo el día, por una del mismo bloque o franja, o por una de las
mismas horas. Una más amplia que la que había (todo el día sobre M1) sí entra.
"""
from datetime import timedelta

from .models import Turno, VacacionesEntrenador


def _cubre(v, ambito, desde, hasta, bloques):
    if v.hora_desde or v.hora_hasta:
        return (v.ambito, v.hora_desde, v.hora_hasta) == (ambito, desde, hasta)
    return v.ambito in ("DIA", ambito, bloques.get(ambito))


def tramos_nuevos(entrenador, ini, fin, ambito, desde=None, hasta=None, menos=None):
    """(tramos sin cubrir [(ini, fin)], faltas que ya cubren el resto)."""
    bloques = dict(Turno.objects.values_list("codigo", "bloque"))
    qs = VacacionesEntrenador.objects.filter(
        entrenador=entrenador, fecha_inicio__lte=fin, fecha_fin__gte=ini)
    ya = [v for v in qs.exclude(pk=menos) if _cubre(v, ambito, desde, hasta, bloques)]
    tramos, d = [], ini
    while d <= fin:
        if not any(v.cubre(d) for v in ya):
            if tramos and tramos[-1][1] == d - timedelta(days=1):
                tramos[-1] = (tramos[-1][0], d)
            else:
                tramos.append((d, d))
        d += timedelta(days=1)
    return tramos, ya


def texto_repetidas(ya):
    """«26/12 (Vacaciones), 31/12 (Vacaciones)»."""
    return ", ".join(
        f"{v.fecha_inicio:%d/%m}"
        + (f" al {v.fecha_fin:%d/%m}" if v.fecha_fin != v.fecha_inicio else "")
        + (f" ({v.motivo})" if v.motivo else "")
        for v in ya)
