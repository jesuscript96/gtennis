"""El primer borrador de los catálogos (17/12/2026): lista de lesiones, tests
de movilidad de ejemplo y las pruebas físicas de la hoja de Josep. Después
manda lo que se cargue con `cargar_catalogo_fisico` desde los Excel."""
from django.db import migrations

NOMBRES = ("ZonaLesion", "EstructuraLesion", "TipoLesion", "TestMovilidad", "ItemMovilidad", "PruebaFisica")


def cargar(apps, schema_editor):
    from fisico.catalogo import cargar as cargar_catalogo, semilla_como_datos

    cargar_catalogo({n: apps.get_model("fisico", n) for n in NOMBRES}, **semilla_como_datos())


def quitar(apps, schema_editor):
    for n in reversed(NOMBRES):
        apps.get_model("fisico", n).objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [("fisico", "0001_initial")]
    operations = [migrations.RunPython(cargar, quitar)]
