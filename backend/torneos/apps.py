from django.apps import AppConfig


class TorneosConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "torneos"
    verbose_name = "Calendario de torneos"

    def ready(self):
        from django.db.models.signals import post_save

        from academy.models import Jugador

        from .nombres import al_guardar_jugador

        # Corregir el nombre en la ficha lo corrige también en los torneos.
        post_save.connect(al_guardar_jugador, sender=Jugador, dispatch_uid="torneos_nombre_de_la_ficha")
