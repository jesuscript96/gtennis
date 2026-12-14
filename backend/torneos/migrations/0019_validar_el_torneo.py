"""Validar el torneo, aparte de confirmar a cada jugador (14/12/2026).

Los torneos que aún no han empezado (ni su previa) quedan «por validar»: los
valida cualquier head coach o dirección. Los jugados o en juego y los
cancelados se quedan como están. Los jugadores no se tocan.

Lo que cambia queda en el archivo de migraciones: deshacerla lo deja como
estaba.
"""
from datetime import date

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


from users import archivo_migraciones as archivo

NOMBRE = "torneos.0019_validar_el_torneo"


def aplicar(apps, schema_editor):
    Torneo = apps.get_model("torneos", "Torneo")
    hoy = date.today()
    for t in Torneo.objects.filter(estado="VALIDADO"):
        empieza = min(d for d in (t.qualy_inicio, t.fecha_inicio) if d)
        if empieza > hoy:
            archivo.guardar(apps, NOMBRE, "cambiado", t, campos=["estado"])
            Torneo.objects.filter(pk=t.pk).update(estado="POR_VALIDAR")


def deshacer(apps, schema_editor):
    archivo.deshacer(apps, NOMBRE)


class Migration(migrations.Migration):

    dependencies = [
        ('torneos', '0018_envio_al_grupo'),
        ('users', '0005_archivo_migraciones'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='torneo',
            name='validado_en',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='torneo',
            name='validado_por',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='torneos_que_valido', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AlterField(
            model_name='torneo',
            name='estado',
            field=models.CharField(choices=[('POR_VALIDAR', 'Por validar'), ('VALIDADO', 'Validado'), ('CANCELADO', 'Cancelado')], default='VALIDADO', max_length=11),
        ),
        migrations.RunPython(aplicar, deshacer),
    ]
