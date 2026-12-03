"""El grupo amarillo (bloque de Dani Gimeno) pasa a informe de texto (03/12/2026).

Solo pone la marca en el bloque: las evaluaciones que ya existen siguen con
notas (cada una guarda su formato); las nuevas de sus jugadores salen en texto.
Hacia atrás, se quita la marca.
"""
from django.db import migrations


def marcar(apps, schema_editor):
    Coach = apps.get_model("academy", "Coach")
    Coach.objects.filter(color="amarillo").update(informe_texto=True)


def desmarcar(apps, schema_editor):
    Coach = apps.get_model("academy", "Coach")
    Coach.objects.filter(color="amarillo").update(informe_texto=False)


class Migration(migrations.Migration):

    dependencies = [
        ("academy", "0069_informe_texto"),
    ]

    operations = [
        migrations.RunPython(marcar, desmarcar),
    ]
