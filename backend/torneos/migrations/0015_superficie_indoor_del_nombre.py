"""Superficie del nombre, 2ª pasada (09/12/2026):

- Indoor Hard / Indoor Clay para los que el nombre dice indoor («Hazebrouck
  M25 Indoor - Hard», «J60 Belgrado (tierra indoor)», «Roanne Fra 100 indoor
  H»), si están en Hard o Clay y el nombre dice esa misma superficie.
- Los que no tienen superficie y la llevan abreviada al final del nombre, como
  en el calendario ATP («Campinas CH 75 Cl», «Adelaide ATP 250 H», «Basilea Sui
  500 Hi», «Cesenatico Ita Eur 50 Ih»), o que ahora se leen como indoor.

Lo que alguien puso a mano distinto de lo que dice el nombre no se toca. Lo que
cambia queda en el archivo de migraciones: deshacerla lo deja como estaba. Los
patrones son una copia de `torneos/nivel.py` de ese día, para que la migración
no cambie si ese fichero cambia."""
import re

from django.db import migrations

from users import archivo_migraciones as archivo

NOMBRE = "torneos.0015_superficie_indoor_del_nombre"
SUPERFICIES = (
    # «indoor H» = indoor hard («Roanne Fra 100 indoor H»).
    ("HARD", re.compile(r"\b(hard|dura|r[aá]pida)\b|\bindoor\s+h\b", re.I)),
    ("CLAY", re.compile(r"\b(clay|tierra|arcilla)\b", re.I)),
    ("GRASS", re.compile(r"\b(grass|hierba|c[ée]sped)\b", re.I)),
)
INDOOR = re.compile(r"\b(indoor|cubiert[ao]s?)\b", re.I)
ABREVIATURAS = {
    "H": "HARD", "C": "CLAY", "Cl": "CLAY", "G": "GRASS",
    "Hi": "INDOOR_HARD", "Ih": "INDOOR_HARD", "IH": "INDOOR_HARD", "HI": "INDOOR_HARD",
    "Ic": "INDOOR_CLAY", "Icl": "INDOOR_CLAY", "ICl": "INDOOR_CLAY",
}
ABREVIATURA = re.compile(r"\s(" + "|".join(ABREVIATURAS) + r")\)?\s*$")


def del_nombre(nombre):
    halladas = [c for c, patron in SUPERFICIES if patron.search(nombre)]
    if not halladas:
        m = ABREVIATURA.search(nombre)
        return ABREVIATURAS[m.group(1)] if m else ""
    if len(halladas) != 1:
        return ""
    if halladas[0] in ("HARD", "CLAY") and INDOOR.search(nombre):
        return f"INDOOR_{halladas[0]}"
    return halladas[0]


def rellenar(apps, schema_editor):
    Torneo = apps.get_model("torneos", "Torneo")
    for t in Torneo.objects.filter(superficie__in=["", "HARD", "CLAY"]):
        nueva = del_nombre(t.nombre)
        if not nueva or nueva == t.superficie:
            continue
        if t.superficie and nueva != f"INDOOR_{t.superficie}":
            continue
        archivo.guardar(apps, NOMBRE, "cambiado", t, campos=["superficie"])
        Torneo.objects.filter(pk=t.pk).update(superficie=nueva)


def deshacer(apps, schema_editor):
    archivo.deshacer(apps, NOMBRE)


class Migration(migrations.Migration):

    dependencies = [("torneos", "0014_superficie_indoor"), ("users", "0005_archivo_migraciones")]

    operations = [migrations.RunPython(rellenar, deshacer)]
