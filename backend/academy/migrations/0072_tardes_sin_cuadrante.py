"""Competición de tardes no entra al cuadrante (15/12/2026).

Las fichas de una escuela «solo informes» que estaban activas (en prod, Mateo
Camacho y Ruohan Xu) pasan a inactivas. Desde ahora lo garantiza
`Jugador.save`. No se toca nada más: ni sus informes, ni sus torneos, ni las
pistas de semanas pasadas. Hacia atrás no se reactiva a nadie.
"""
from django.db import migrations


def desactivar(apps, schema_editor):
    Jugador = apps.get_model("academy", "Jugador")
    Jugador.objects.filter(activo=True, escuela__solo_informes=True).update(activo=False)


class Migration(migrations.Migration):

    dependencies = [
        ("academy", "0071_jugador_solo_resort"),
    ]

    operations = [
        migrations.RunPython(desactivar, migrations.RunPython.noop),
    ]
