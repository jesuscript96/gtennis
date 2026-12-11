"""Mandar el calendario a un grupo cuando se quiera (11/12/2026). Deshacerla
borra los correos de esos envíos: con ellos no volvería la regla de uno por
jugador y mes."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def borrar_los_de_grupo(apps, schema_editor):
    apps.get_model("torneos", "CorreoTorneos").objects.filter(envio__isnull=False).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('academy', '0070_amarillo_informe_texto'),
        ('torneos', '0017_nombre_de_la_ficha'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='EnvioGrupo',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('grupo', models.CharField(max_length=30)),
                ('grupo_nombre', models.CharField(max_length=120)),
                ('desde', models.DateField()),
                ('hasta', models.DateField()),
                ('creado_en', models.DateTimeField(auto_now_add=True)),
            ],
            options={
                'verbose_name': 'Calendario mandado a un grupo',
                'verbose_name_plural': 'Calendarios mandados a un grupo',
                'ordering': ['-creado_en'],
            },
        ),
        migrations.RemoveConstraint(
            model_name='correotorneos',
            name='correo_torneos_unico_por_mes',
        ),
        migrations.AddField(
            model_name='enviogrupo',
            name='creado_por',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='correotorneos',
            name='envio',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='correos', to='torneos.enviogrupo'),
        ),
        migrations.RunPython(migrations.RunPython.noop, borrar_los_de_grupo),
        migrations.AddConstraint(
            model_name='correotorneos',
            constraint=models.UniqueConstraint(condition=models.Q(('envio__isnull', True)), fields=('jugador', 'mes'), name='correo_torneos_unico_por_mes'),
        ),
    ]
