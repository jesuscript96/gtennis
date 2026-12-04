"""Nivel y superficie de un torneo sacados de su nombre (04/12/2026).

El club pidió ver en el listado si un ITF M es M15 o M25 y si se juega en
Hard o Clay. Casi todos los nombres lo dicen («Manacor M15 $15 Outdoor -
Hard», «ITF J200 Hammamet (tierra)»): se rellena solo lo que está vacío y lo
demás se escribe en la ficha.
"""
import re

NIVEL = re.compile(r"\b([MWJ])\s?(15|25|30|35|40|50|60|75|100|200|300|500)\b")
SUPERFICIES = (
    ("HARD", re.compile(r"\b(hard|dura|r[aá]pida)\b", re.I)),
    ("CLAY", re.compile(r"\b(clay|tierra|arcilla)\b", re.I)),
    ("GRASS", re.compile(r"\b(grass|hierba|c[ée]sped)\b", re.I)),
)


def nivel_del_nombre(nombre):
    """«M25», «J100», «W15»… o "" si el nombre no lo dice."""
    m = NIVEL.search(nombre or "")
    return f"{m.group(1)}{m.group(2)}" if m else ""


def superficie_del_nombre(nombre):
    """«HARD», «CLAY» o «GRASS» si el nombre dice una sola; si no, ""."""
    halladas = [codigo for codigo, patron in SUPERFICIES if patron.search(nombre or "")]
    return halladas[0] if len(halladas) == 1 else ""
