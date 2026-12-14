"""«No va a Satélites» por jugador (14/12/2026).

Además del campo, marca a los dos que lo pidió el club: Vicent Baixauli
Sospedra (cliente 10276) y Natalia Ioana Botea (cliente 11801). Se buscan por
código de cliente y, si no lo tienen, por el nombre. Al deshacer se borra la
columna, así que no hace falta desmarcarlos.
"""
from django.db import migrations, models

MARCADOS = (
    (10276, "Vicent Baixauli Sospedra"),
    (11801, "Natalia Ioana Botea"),
)


def marcar(apps, schema_editor):
    Jugador = apps.get_model("academy", "Jugador")
    for codigo, nombre in MARCADOS:
        qs = Jugador.objects.filter(codigo_cliente=codigo)
        if not qs.exists():
            qs = Jugador.objects.filter(nombre__iexact=nombre)
        qs.update(solo_resort=True)


class Migration(migrations.Migration):

    dependencies = [
        ("academy", "0070_amarillo_informe_texto"),
    ]

    operations = [
        migrations.AddField(
            model_name="jugador",
            name="solo_resort",
            field=models.BooleanField(
                default=False,
                help_text="Solo entrena en el Resort: el motor nunca le manda a Satélites.",
                verbose_name="No va a Satélites",
            ),
        ),
        migrations.RunPython(marcar, migrations.RunPython.noop),
    ]
