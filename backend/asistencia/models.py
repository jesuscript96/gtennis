"""El registro de asistencia (18/12/2026): cómo quedó cada día de entreno.

El cuadrante y las faltas son datos vivos: se rehacen, se corrigen y se borran
al dar de baja una ficha. Aquí queda una copia aparte, un día = un
`DiaGuardado`, con una fila por sesión de cada jugador y otra por franja de
cada entrenador. Los nombres, la pista, la hora y el motivo van escritos en la
fila: si mañana se borra un jugador o cambia el horario del club, lo que pasó
en octubre sigue aquí igual.

Lo escribe `asistencia.registro`; nadie lo edita a mano. Si se corrige una
falta o una pista de un día pasado, la fila se pone al día y el cambio queda
apuntado en `CambioDia`, con quién y cuándo.
"""
from django.conf import settings
from django.db import models


class DiaGuardado(models.Model):
    class SinEntreno(models.TextChoices):
        DIA = "DIA", "Todo el día"
        MANANA = "MANANA", "Por la mañana"
        TARDE = "TARDE", "Por la tarde"

    fecha = models.DateField(unique=True)
    guardado_at = models.DateTimeField(auto_now_add=True)
    # Días de antes de que existiera el registro, sacados del cuadrante y de
    # las faltas que seguían guardados.
    reconstruido = models.BooleanField(default=False)
    # Festivo, lluvia…: el cuadrante estaba hecho pero no se entrenó. Las filas
    # se quedan y no cuentan.
    sin_entreno = models.CharField(max_length=8, choices=SinEntreno.choices, blank=True)
    sin_entreno_motivo = models.CharField(max_length=120, blank=True)

    class Meta:
        verbose_name = "día guardado"
        verbose_name_plural = "días guardados"
        ordering = ["-fecha"]

    def __str__(self):
        return f"{self.fecha:%d/%m/%Y}"

    def cuenta(self, bloque):
        """¿Cuentan las sesiones de ese bloque, o no se entrenó?"""
        return self.sin_entreno not in ("DIA", bloque)


class SesionJugador(models.Model):
    """Una sesión de un jugador: la que hizo, la que se perdió o la que le
    tocaba y no tuvo pista."""

    class Estado(models.TextChoices):
        ENTRENA = "ENTRENA", "Entrena"
        FALTA = "FALTA", "Falta"
        SIN_PISTA = "SIN_PISTA", "Sin pista"

    dia = models.ForeignKey(DiaGuardado, on_delete=models.CASCADE, related_name="jugadores")
    jugador = models.ForeignKey("academy.Jugador", on_delete=models.SET_NULL,
                                null=True, blank=True, related_name="+")
    nombre = models.CharField(max_length=150)
    division = models.PositiveSmallIntegerField(null=True, blank=True)
    escuela = models.CharField(max_length=120, blank=True)
    invitado = models.BooleanField(default=False)

    bloque = models.CharField(max_length=10)
    # La franja en que entrenó. Si no tuvo pista, las que le tocaban («M1/M2»).
    turno = models.CharField(max_length=30)
    hora_inicio = models.TimeField(null=True, blank=True)
    hora_fin = models.TimeField(null=True, blank=True)
    # Le tocaba por su horario. False: solo vino porque se le colocó a mano.
    esperado = models.BooleanField(default=True)

    estado = models.CharField(max_length=10, choices=Estado.choices)
    motivo = models.CharField(max_length=200, blank=True)
    nota = models.CharField(max_length=200, blank=True)
    # La falta llegó después del corte (19:00 del día anterior).
    tardia = models.BooleanField(default=False)
    apuntada_por = models.CharField(max_length=150, blank=True)

    sede = models.CharField(max_length=120, blank=True)
    pista = models.PositiveSmallIntegerField(null=True, blank=True)
    superficie = models.CharField(max_length=20, blank=True)
    entrenador = models.ForeignKey("academy.Entrenador", on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name="+")
    entrenador_nombre = models.CharField(max_length=150, blank=True)

    class Meta:
        verbose_name = "sesión de un jugador"
        verbose_name_plural = "sesiones de jugadores"
        ordering = ["dia__fecha", "hora_inicio", "turno", "pista", "nombre"]


class SesionEntrenador(models.Model):
    """Una franja de un entrenador: si dio clase, si no estaba o si estaba
    libre, sin pista."""

    class Estado(models.TextChoices):
        DA_CLASE = "DA_CLASE", "Da clase"
        NO_ESTA = "NO_ESTA", "No está"
        SIN_PISTA = "SIN_PISTA", "Sin pista"

    dia = models.ForeignKey(DiaGuardado, on_delete=models.CASCADE, related_name="entrenadores")
    entrenador = models.ForeignKey("academy.Entrenador", on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name="+")
    nombre = models.CharField(max_length=150)

    bloque = models.CharField(max_length=10)
    turno = models.CharField(max_length=10)
    hora_inicio = models.TimeField()
    hora_fin = models.TimeField()
    minutos = models.PositiveSmallIntegerField()
    # Le tocaba por su jornada. False: solo estuvo porque se le puso a mano.
    esperado = models.BooleanField(default=True)

    estado = models.CharField(max_length=10, choices=Estado.choices)
    motivo = models.CharField(max_length=200, blank=True)
    pistas = models.CharField(max_length=120, blank=True)
    # Cuántos jugadores tuvo de verdad, sin contar a los que faltaron.
    jugadores = models.PositiveSmallIntegerField(default=0)

    class Meta:
        verbose_name = "franja de un entrenador"
        verbose_name_plural = "franjas de entrenadores"
        ordering = ["dia__fecha", "hora_inicio", "nombre"]


class CambioDia(models.Model):
    """Lo que se corrigió de un día después de guardarlo."""

    dia = models.ForeignKey(DiaGuardado, on_delete=models.CASCADE, related_name="cambios")
    creado_at = models.DateTimeField(auto_now_add=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                null=True, blank=True, related_name="+")
    quien = models.CharField(max_length=150, blank=True)
    texto = models.CharField(max_length=400)

    class Meta:
        verbose_name = "cambio de un día guardado"
        verbose_name_plural = "cambios de días guardados"
        ordering = ["-creado_at", "-id"]
