from django.apps import AppConfig


class AsistenciaConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "asistencia"
    verbose_name = "Asistencia: cómo quedó cada día"

    def ready(self):
        from datetime import timedelta

        from django.db.models.signals import post_delete, post_save, pre_save

        from academy.models import VacacionesEntrenador
        from scheduling.models import AusenciaJugador, Disponibilidad, SateliteUsado

        from . import registro

        # Faltas de jugadores y ausencias de entrenadores, que van por fechas.
        # Al acortar una, los días que se quitan ya no están en la fila: hay que
        # quedarse con el rango que tenía.
        def antes(sender, instance, raw=False, **kwargs):
            instance._rango_antes = None if raw or not instance.pk else (
                sender.objects.filter(pk=instance.pk)
                .values_list("fecha_inicio", "fecha_fin").first())

        def de_quien(instance):
            if isinstance(instance, AusenciaJugador):
                return {"jugador_id": instance.jugador_id}
            return {"entrenador_id": instance.entrenador_id}

        def por_fechas(sender, instance, raw=False, **kwargs):
            if raw:
                return
            # Recién creada puede traer la fecha en texto («2026-10-26»).
            desde, hasta = (sender._meta.get_field(c).to_python(getattr(instance, c))
                            for c in ("fecha_inicio", "fecha_fin"))
            previo = getattr(instance, "_rango_antes", None)
            if previo:
                desde, hasta = min(desde, previo[0]), max(hasta, previo[1])
            registro.tocado(desde, hasta, **de_quien(instance))

        # «Viene además», que va por semana y día. El cuadrante no va por señales
        # (rehacer un día borra y crea cien filas): avisa `scheduling.historial`.
        def por_dia(sender, instance, raw=False, **kwargs):
            if raw or not instance.semana_id:
                return
            fecha = instance.semana.fecha_inicio + timedelta(days=instance.dia)
            registro.tocado(fecha, fecha)

        for modelo in (AusenciaJugador, VacacionesEntrenador):
            uid = f"asistencia_{modelo.__name__}"
            pre_save.connect(antes, sender=modelo, weak=False, dispatch_uid=f"{uid}_antes")
            post_save.connect(por_fechas, sender=modelo, weak=False, dispatch_uid=f"{uid}_guardada")
            post_delete.connect(por_fechas, sender=modelo, weak=False, dispatch_uid=f"{uid}_borrada")
        # A qué satélite se fue, que a veces se indica días después.
        def por_fecha(sender, instance, raw=False, **kwargs):
            if not raw:
                registro.tocado(instance.fecha, instance.fecha)

        post_save.connect(por_fecha, sender=SateliteUsado, weak=False,
                          dispatch_uid="asistencia_SateliteUsado_guardado")
        post_delete.connect(por_fecha, sender=SateliteUsado, weak=False,
                            dispatch_uid="asistencia_SateliteUsado_borrado")
        post_save.connect(por_dia, sender=Disponibilidad, weak=False,
                          dispatch_uid="asistencia_Disponibilidad_guardada")
        post_delete.connect(por_dia, sender=Disponibilidad, weak=False,
                            dispatch_uid="asistencia_Disponibilidad_borrada")
