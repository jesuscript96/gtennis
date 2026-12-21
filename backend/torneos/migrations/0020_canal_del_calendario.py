"""Por dónde sale cada calendario de torneos (21/12/2026): en alto rendimiento,
por WhatsApp si la familia lo tiene y, si no o si no le llega, por correo. Los
que ya han salido se quedan con el campo vacío (salieron por correo)."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('torneos', '0019_validar_el_torneo'),
    ]

    operations = [
        migrations.AddField(
            model_name='correotorneos',
            name='canal',
            field=models.CharField(blank=True, choices=[('CORREO', 'Correo'), ('WHATSAPP', 'WhatsApp')], default='', max_length=8),
        ),
    ]
