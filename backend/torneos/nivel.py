"""Nivel y superficie de un torneo sacados de su nombre (04/12/2026).

El club pidió ver en el listado si un ITF M es M15 o M25 y si se juega en
Hard o Clay. Casi todos los nombres lo dicen («Manacor M15 $15 Outdoor -
Hard», «ITF J200 Hammamet (tierra)»): se rellena solo lo que está vacío y lo
demás se escribe en la ficha.

09/12/2026: también Indoor Hard e Indoor Clay («Hazebrouck M25 Indoor -
Hard», «J60 Belgrado (tierra indoor)») y la abreviatura del final de los
Challenger y ATP («Campinas CH 75 Cl», «Basilea Sui 500 Hi»). Indoor sin decir
la superficie no se adivina.
"""
import re

NIVEL = re.compile(r"\b([MWJ])\s?(15|25|30|35|40|50|60|75|100|200|300|500)\b")
SUPERFICIES = (
    # «indoor H» = indoor hard («Roanne Fra 100 indoor H»).
    ("HARD", re.compile(r"\b(hard|dura|r[aá]pida)\b|\bindoor\s+h\b", re.I)),
    ("CLAY", re.compile(r"\b(clay|tierra|arcilla)\b", re.I)),
    ("GRASS", re.compile(r"\b(grass|hierba|c[ée]sped)\b", re.I)),
)
INDOOR = re.compile(r"\b(indoor|cubiert[ao]s?)\b", re.I)
# Abreviatura al final del nombre, como en el calendario ATP («Campinas CH 75
# Cl», «Adelaide ATP 250 H», «Basilea Sui 500 Hi», «Cesenatico Ita Eur 50 Ih»).
# Solo si el nombre no dice la superficie con palabras.
ABREVIATURAS = {
    "H": "HARD", "C": "CLAY", "Cl": "CLAY", "G": "GRASS",
    "Hi": "INDOOR_HARD", "Ih": "INDOOR_HARD", "IH": "INDOOR_HARD", "HI": "INDOOR_HARD",
    "Ic": "INDOOR_CLAY", "Icl": "INDOOR_CLAY", "ICl": "INDOOR_CLAY",
}
ABREVIATURA = re.compile(r"\s(" + "|".join(ABREVIATURAS) + r")\)?\s*$")


def nivel_del_nombre(nombre):
    """«M25», «J100», «W15»… o "" si el nombre no lo dice."""
    m = NIVEL.search(nombre or "")
    return f"{m.group(1)}{m.group(2)}" if m else ""


def superficie_del_nombre(nombre):
    """«HARD», «CLAY», «GRASS», «INDOOR_HARD» o «INDOOR_CLAY» si el nombre dice
    una sola superficie (con palabras o con la abreviatura del final); si no, ""."""
    nombre = nombre or ""
    halladas = [codigo for codigo, patron in SUPERFICIES if patron.search(nombre)]
    if not halladas:
        m = ABREVIATURA.search(nombre)
        return ABREVIATURAS[m.group(1)] if m else ""
    if len(halladas) != 1:
        return ""
    if halladas[0] in ("HARD", "CLAY") and INDOOR.search(nombre):
        return f"INDOOR_{halladas[0]}"
    return halladas[0]
