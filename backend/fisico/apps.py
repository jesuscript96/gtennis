from django.apps import AppConfig


class FisicoConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "fisico"
    verbose_name = "Físico: lesiones, tests y movilidad"

    def ready(self):
        from django.db.models.signals import post_delete, post_save

        from scheduling.models import AusenciaJugador

        from . import lesiones

        def guardada(sender, instance, raw=False, **kwargs):
            if not raw:
                lesiones.al_guardar_falta(instance)

        def borrada(sender, instance, **kwargs):
            lesiones.limpiar(instance.lesion_id)

        post_save.connect(guardada, sender=AusenciaJugador, dispatch_uid="fisico_falta_guardada")
        post_delete.connect(borrada, sender=AusenciaJugador, dispatch_uid="fisico_falta_borrada")
