"""Rellena el nivel (M15, M25, J30…) y la superficie (Hard, Clay, Grass) de los
torneos que lo dicen en el nombre y los tienen vacíos (04/12/2026). Lo que
cambia queda en el archivo de migraciones: deshacerla lo deja como estaba.
Los patrones son una copia de `torneos/nivel.py` de ese día, para que la
migración no cambie si ese fichero cambia."""
import re

from django.db import migrations

from users import archivo_migraciones as archivo

NOMBRE = "torneos.0013_nivel_y_superficie_del_nombre"
NIVEL = re.compile(r"\b([MWJ])\s?(15|25|30|35|40|50|60|75|100|200|300|500)\b")
SUPERFICIES = (
    ("HARD", re.compile(r"\b(hard|dura|r[aá]pida)\b", re.I)),
    ("CLAY", re.compile(r"\b(clay|tierra|arcilla)\b", re.I)),
    ("GRASS", re.compile(r"\b(grass|hierba|c[ée]sped)\b", re.I)),
)


def rellenar(apps, schema_editor):
    Torneo = apps.get_model("torneos", "Torneo")
    for t in Torneo.objects.all():
        cambios = {}
        if not t.nivel:
            m = NIVEL.search(t.nombre)
            if m:
                cambios["nivel"] = f"{m.group(1)}{m.group(2)}"
        if not t.superficie:
            halladas = [c for c, patron in SUPERFICIES if patron.search(t.nombre)]
            if len(halladas) == 1:
                cambios["superficie"] = halladas[0]
        if cambios:
            archivo.guardar(apps, NOMBRE, "cambiado", t, campos=list(cambios))
            Torneo.objects.filter(pk=t.pk).update(**cambios)


def deshacer(apps, schema_editor):
    archivo.deshacer(apps, NOMBRE)


class Migration(migrations.Migration):

    dependencies = [("torneos", "0012_superficie"), ("users", "0005_archivo_migraciones")]

    operations = [migrations.RunPython(rellenar, deshacer)]
