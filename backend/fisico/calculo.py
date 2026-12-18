"""Cuentas de la parte física: la nota de movilidad, la VAM y el IMC.

Nota de un test de movilidad (sobre 10):
    10 × (1 − puntos perdidos / puntos posibles)
Cada ítem vale su peso (1 a 3). «Leve» pierde la mitad del peso y «marcado»,
el peso entero. Si el test tiene ítems por lado, se calcula la nota de cada
lado (los ítems sin lado cuentan en los dos) y la del test es la del PEOR
lado, como en los tests de movimiento habituales. La nota global es la media
de los tests hechos, pesada por el peso de cada test.

La misma cuenta está en el frontend (`lib/fisico.js`) para enseñarla mientras
se marca; la que se guarda y se enseña después es esta.
"""
from decimal import Decimal, ROUND_HALF_UP

# 0 = no, 1 = leve, 2 = marcado → parte del peso que se pierde.
FRACCION = {0: 0.0, 1: 0.5, 2: 1.0}
LADOS = ("I", "D")


def _nivel(valor):
    try:
        v = int(valor)
    except (TypeError, ValueError):
        return 0
    return v if v in FRACCION else 0


def _redondear(x):
    return float(Decimal(str(x)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def nota_test(items, marcas_test):
    """`items`: [{"codigo", "peso", "por_lado"}]; `marcas_test`: {codigo: nivel
    o {"I": nivel, "D": nivel}}. Devuelve {"nota", "I", "D"} (I y D solo si el
    test tiene algún ítem por lado) o None si no hay ítems."""
    total = sum(i["peso"] for i in items)
    if not total:
        return None
    marcas_test = marcas_test or {}
    con_lado = any(i["por_lado"] for i in items)

    def perdidos(lado):
        p = 0.0
        for i in items:
            m = marcas_test.get(i["codigo"], 0)
            if i["por_lado"]:
                nivel = _nivel(m.get(lado) if isinstance(m, dict) else m)
            else:
                nivel = _nivel(m if not isinstance(m, dict) else max(_nivel(v) for v in m.values()) if m else 0)
            p += i["peso"] * FRACCION[nivel]
        return p

    if not con_lado:
        return {"nota": _redondear(10 * (1 - perdidos(None) / total))}
    por_lado = {lado: _redondear(10 * (1 - perdidos(lado) / total)) for lado in LADOS}
    return {"nota": min(por_lado.values()), **por_lado}


def notas_valoracion(catalogo, marcas):
    """`catalogo`: [{"codigo", "peso", "items": [...]}] (tests activos o no:
    los de una valoración vieja se siguen calculando). Devuelve
    {"tests": {codigo: {"nota", "I", "D"}}, "global": nota | None}."""
    tests, suma, pesos = {}, 0.0, 0
    for t in catalogo:
        if t["codigo"] not in (marcas or {}):
            continue
        r = nota_test(t["items"], marcas[t["codigo"]])
        if r is None:
            continue
        tests[t["codigo"]] = r
        suma += r["nota"] * t["peso"]
        pesos += t["peso"]
    return {"tests": tests, "global": _redondear(suma / pesos) if pesos else None}


def vam(velocidad_inicial, tiempo_s, incremento=1, etapa_s=60):
    """Velocidad final de la carrera incremental (km/h).

    Se sale a `velocidad_inicial` y cada `etapa_s` segundos se sube
    `incremento`. Vale la velocidad de la última etapa completa más la parte
    de la siguiente que aguantó: con salida a 8 km/h y 10:31 aguantados,
    hizo 10 etapas (de 8 a 17 km/h) y 31 s de la de 18 → 17 + 31/60 ≈ 17,5.
    """
    v0, t = float(velocidad_inicial), float(tiempo_s)
    if t <= 0:
        return None
    completas = int(t // etapa_s)
    resto = t - completas * etapa_s
    if completas == 0:
        return _redondear(v0 * resto / etapa_s) if resto else None
    return _redondear(v0 + (completas - 1) * incremento + incremento * resto / etapa_s)


def imc(peso_kg, altura_cm):
    if not peso_kg or not altura_cm:
        return None
    m = float(altura_cm) / 100
    return _redondear(float(peso_kg) / (m * m))


def tiempo_a_segundos(texto):
    """«10:31», «10,31» o «10.31» (minutos y segundos, como en la hoja de
    Josep) o un número de segundos → segundos."""
    if texto is None:
        return None
    s = str(texto).strip().replace(",", ":").replace(".", ":").replace("'", ":").rstrip('"')
    if not s:
        return None
    if ":" in s:
        mm, _, ss = s.partition(":")
        ss = ss or "0"
        if not (mm.isdigit() and ss.isdigit()) or int(ss) >= 60:
            raise ValueError("El tiempo va en minutos y segundos: 10:31.")
        return int(mm) * 60 + int(ss)
    if s.isdigit():
        return int(s)
    raise ValueError("El tiempo va en minutos y segundos: 10:31.")
