from django.conf import settings
from django.db import models

from academy.models import Entrenador, Jugador, Pista, Turno


class Estado(models.TextChoices):
    """The state matrix (PRD §03). Colours mirror the academy's real Excel."""

    DISPONIBLE = "DISPONIBLE", "Disponible"          # green
    AUSENCIA_JUGADOR = "AUSENCIA_JUGADOR", "Ausencia jugador"  # red
    CALENTAMIENTO = "CALENTAMIENTO", "Calentamiento"  # yellow
    EN_TORNEO = "EN_TORNEO", "En torneo"              # orange
    CLIMATOLOGIA = "CLIMATOLOGIA", "Climatología"      # blue
    AUSENCIA_COACH = "AUSENCIA_COACH", "Ausencia coach"  # purple
    # Lo contrario de una ausencia: el entrenador apunta que ese día, en esa
    # franja, el alumno viene aunque su horario no lo diga.
    EXTRA = "EXTRA", "Viene además"  # teal


class SubtipoAusencia(models.TextChoices):
    LESION = "LESION", "Lesión"
    ENFERMEDAD = "ENFERMEDAD", "Baja por enfermedad"
    ESTUDIOS = "ESTUDIOS", "Estudios"
    PRUEBA_MEDICA = "PRUEBA_MEDICA", "Prueba médica"
    VACACIONES = "VACACIONES", "Vacaciones"
    MILONGA = "MILONGA", "Milonga"
    # Pedido el 23/11/2026: el alumno no viene porque toca descansar.
    DESCANSO = "DESCANSO", "Descanso"


class Ambito(models.TextChoices):
    """Temporalidad de una disponibilidad/ausencia."""

    DIA = "DIA", "Todo el día"
    MANANA = "MANANA", "Toda la mañana"
    TARDE = "TARDE", "Toda la tarde"
    M1 = "M1", "Turno M1 (8:30-10:00)"
    M2 = "M2", "Turno M2 (10:30-12:30)"
    JP = "JP", "Junior Program (12:30-14:30)"
    T1 = "T1", "Turno T1 (14:15-15:30)"
    T2 = "T2", "Turno T2 (15:30-17:30)"


# Estados que dejan al jugador fuera del emparejamiento automático ese
# día/turno. AUSENCIA_JUGADOR entra aquí: si el entrenador ha declarado que el
# alumno está lesionado, enfermo, de vacaciones o de exámenes, no está en el
# club y no puede ocupar una plaza de pista. Antes solo se le bajaba la
# prioridad, con lo que marcar una ausencia no la sacaba del cuadrante y el
# parte de los viernes no servía de nada.
#
# EN_TORNEO también: el que se va a un torneo no está en el club. Antes solo
# le bajaba la prioridad y el motor lo metía a rellenar hueco, con lo que el
# entrenador declaraba el torneo y el alumno seguía saliendo en pista.
ESTADOS_EXCLUYENTES = {
    Estado.CLIMATOLOGIA,
    Estado.AUSENCIA_JUGADOR,
    Estado.EN_TORNEO,
}

# Estados que solo restan prioridad: el jugador sigue por el club y llena
# hueco después de los plenamente disponibles. Hoy ninguno.
ESTADOS_DEPRIORIZADOS: set = set()

DIAS = [
    (0, "Lunes"), (1, "Martes"), (2, "Miércoles"),
    (3, "Jueves"), (4, "Viernes"), (5, "Sábado"), (6, "Domingo"),
]
# El domingo solo se llena a mano (30/12/2026): el motor, la generación de las
# 19:00 y «Rehacer» trabajan de lunes a sábado y no lo tocan.
DOMINGO = 6
DIAS_MOTOR = [d for d, _ in DIAS if d != DOMINGO]


class Semana(models.Model):
    """A weekly cuadrante. The engine produces a draft; Iván publishes it."""

    class EstadoSemana(models.TextChoices):
        BORRADOR = "BORRADOR", "Borrador"
        PUBLICADO = "PUBLICADO", "Publicado"

    fecha_inicio = models.DateField(unique=True, help_text="Lunes de la semana")
    estado = models.CharField(
        max_length=12, choices=EstadoSemana.choices, default=EstadoSemana.BORRADOR
    )
    generado_at = models.DateTimeField(null=True, blank=True)
    publicado_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Semana"
        verbose_name_plural = "Semanas"
        ordering = ["-fecha_inicio"]

    def __str__(self):
        return f"Semana {self.fecha_inicio} ({self.get_estado_display()})"


class QuitadoAMano(models.Model):
    """Alguien quitó a este jugador de una pista desde el cuadrante.

    Rehacer el día respeta los cambios a mano: lo que se puso a mano se queda,
    y a quien se mandó al banquillo el motor no le vuelve a poner en ese bloque
    (mañana o tarde) ese día. Si después se le coloca a mano, manda la
    asignación manual.
    """

    semana = models.ForeignKey(
        "Semana", on_delete=models.CASCADE, related_name="quitados"
    )
    dia = models.PositiveSmallIntegerField()
    turno = models.ForeignKey(Turno, on_delete=models.CASCADE)
    jugador = models.ForeignKey(Jugador, on_delete=models.CASCADE)
    creado_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Quitado a mano"
        verbose_name_plural = "Quitados a mano"
        unique_together = ("semana", "dia", "turno", "jugador")

    def __str__(self):
        return f"{self.jugador} · D{self.dia} {self.turno.codigo}"


class GeneracionProgramada(models.Model):
    """La generación automática de un día en su corte (19:00 del día anterior;
    viernes 16:30 para el sábado). Una fila por día: así no se repite aunque
    el proceso se reinicie, y queda constancia de si salió bien."""

    fecha = models.DateField(unique=True)
    iniciada_at = models.DateTimeField(auto_now_add=True)
    terminada_at = models.DateTimeField(null=True, blank=True)
    ok = models.BooleanField(default=False)
    detalle = models.TextField(blank=True)

    class Meta:
        verbose_name = "Generación programada"
        verbose_name_plural = "Generaciones programadas"
        ordering = ["-fecha"]

    def __str__(self):
        return f"{self.fecha} ({'ok' if self.ok else 'pendiente/fallo'})"


class CambioSemana(models.Model):
    """Una foto del cuadrante justo antes de un cambio a mano, para deshacer.

    Guarda la semana entera y no solo lo tocado: son doscientas filas de nada y
    así deshacer es restaurar, sin tener que saber qué hizo cada operación
    (mover una pista entera mueve hasta ocho filas y cambia dos entrenadores).
    Se conservan las últimas `MAXIMO` de cada semana.
    """

    # 20 hasta el 11/11/2026; con la foto de la generación de las 19:00 y de
    # «viene además» se llenaba antes y se perdía el rastro de los cambios a mano.
    MAXIMO = 60

    semana = models.ForeignKey(
        "Semana", on_delete=models.CASCADE, related_name="cambios"
    )
    descripcion = models.CharField(max_length=120)
    foto = models.JSONField(default=list)
    creado_at = models.DateTimeField(auto_now_add=True)
    creado_por = models.ForeignKey(
        "users.User", on_delete=models.SET_NULL, null=True, blank=True
    )

    class Meta:
        verbose_name = "Cambio a mano"
        verbose_name_plural = "Cambios a mano"
        ordering = ["-creado_at", "-id"]

    def __str__(self):
        return f"{self.semana} · {self.descripcion}"


class Disponibilidad(models.Model):
    """Coach-entered override of a player's state for a given day/shift. The
    default (no row) means DISPONIBLE. This is the Friday 17:00 input."""

    semana = models.ForeignKey(
        Semana, on_delete=models.CASCADE, related_name="disponibilidades"
    )
    jugador = models.ForeignKey(Jugador, on_delete=models.CASCADE)
    dia = models.PositiveSmallIntegerField(choices=DIAS)
    # Temporalidad: todo el día / toda la mañana / toda la tarde / un turno.
    ambito = models.CharField(
        max_length=10, choices=Ambito.choices, default=Ambito.DIA
    )
    # Legacy (ya no se usa para el alcance; lo resuelve `ambito`).
    turno = models.ForeignKey(
        Turno, on_delete=models.CASCADE, null=True, blank=True
    )
    estado = models.CharField(max_length=20, choices=Estado.choices)
    subtipo = models.CharField(
        max_length=20, choices=SubtipoAusencia.choices, blank=True
    )
    nota = models.CharField(max_length=200, blank=True)
    # Llegó después del corte de ese día (ver `scheduling.corte`).
    tardia = models.BooleanField(default=False)

    class Meta:
        verbose_name = "Disponibilidad"
        verbose_name_plural = "Disponibilidades"
        unique_together = ("semana", "jugador", "dia", "ambito")

    def __str__(self):
        return f"{self.jugador} · D{self.dia} · {self.get_estado_display()}"


class AusenciaJugador(models.Model):
    """Una ausencia larga de un jugador, con fecha de ida y de vuelta.

    `Disponibilidad` sirve para el parte de una semana concreta: una fila por
    jugador y día. Para una lesión de tres semanas eso son quince filas a mano,
    y el entrenador no las va a meter. Aquí se declara una sola vez —del 2 de
    noviembre al 15 de diciembre— y el motor la respeta todos los días que
    caigan dentro, sin importar de qué semana sean.

    El ámbito permite que sea parcial: todo el día, solo las mañanas, o una
    franja concreta ("los martes por la tarde no puede, tiene fisio").
    """

    jugador = models.ForeignKey(
        "academy.Jugador", on_delete=models.CASCADE, related_name="ausencias"
    )
    fecha_inicio = models.DateField()
    fecha_fin = models.DateField()
    ambito = models.CharField(
        max_length=10, choices=Ambito.choices, default=Ambito.DIA,
        help_text="Todo el día, una parte de la jornada o una franja concreta.",
    )
    estado = models.CharField(
        max_length=20, choices=Estado.choices, default=Estado.AUSENCIA_JUGADOR
    )
    subtipo = models.CharField(
        max_length=20, choices=SubtipoAusencia.choices, blank=True
    )
    # Franja horaria concreta, para las ausencias de un solo día: "el miércoles
    # no está de 8:30 a 10:00" o "llega a las 10:30". Vacías = todo el ámbito.
    # No tienen sentido en un rango largo: una lesión de tres semanas no es de
    # ocho a diez, y el formulario solo las pide cuando ida y vuelta coinciden.
    hora_desde = models.TimeField(
        null=True, blank=True, help_text="Solo para ausencias de un día."
    )
    hora_hasta = models.TimeField(null=True, blank=True)
    nota = models.CharField(max_length=200, blank=True)
    declarada_por = models.ForeignKey(
        "academy.Entrenador", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="ausencias_declaradas",
    )
    # Quién la apuntó, sea quien sea (10/11/2026): antes, si la metía alguien
    # sin ficha de entrenador (dirección), quedaba sin autor.
    creada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="faltas_apuntadas",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    # Declarada después del corte de su primer día (19:00 del día anterior;
    # viernes 16:30 para el sábado): no entró en la generación.
    tardia = models.BooleanField(default=False)
    # La lesión de la que cuelga (17/12/2026, app `fisico`): la pone la app al
    # apuntar una falta por lesión de un jugador de Alto rendimiento. Al partir
    # la falta («Ha vuelto», quitar días) los dos trozos siguen colgando de ella.
    lesion = models.ForeignKey(
        "fisico.Lesion", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="faltas",
    )

    class Meta:
        verbose_name = "Ausencia por fechas"
        verbose_name_plural = "Ausencias por fechas"
        ordering = ["-fecha_inicio"]

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.fecha_fin < self.fecha_inicio:
            raise ValidationError("La vuelta no puede ser anterior a la ida.")
        if (self.hora_desde or self.hora_hasta) and self.fecha_fin != self.fecha_inicio:
            raise ValidationError(
                "Las horas solo valen para una ausencia de un único día."
            )
        if self.hora_desde and self.hora_hasta and self.hora_hasta <= self.hora_desde:
            raise ValidationError("La hora de fin debe ser posterior a la de inicio.")

    def cubre(self, fecha):
        return self.fecha_inicio <= fecha <= self.fecha_fin

    def afecta(self, hora_inicio, hora_fin):
        """¿Pisa esta ausencia un turno que va de `hora_inicio` a `hora_fin`?

        Sin horas, la ausencia cubre el ámbito entero. Con horas, solo los
        turnos que se solapan con la ventana: así "llega a las 10:30" deja
        fuera la franja de 8:30 y respeta la de 10:30.
        """
        if not self.hora_desde and not self.hora_hasta:
            return True
        desde = self.hora_desde or hora_inicio
        hasta = self.hora_hasta or hora_fin
        return desde < hora_fin and hasta > hora_inicio

    def __str__(self):
        return f"{self.jugador} · {self.fecha_inicio}–{self.fecha_fin} ({self.get_estado_display()})"


class DisponibilidadEntrenador(models.Model):
    """Disponibilidad de un entrenador para un día de la semana (#10). Lo puede
    editar el propio entrenador desde su perfil. Sin fila = disponible todo el
    día. Permite 'de torneo por la tarde pero entreno por la mañana' con una
    ventana horaria [hora_desde, hora_hasta]."""

    class EstadoCoach(models.TextChoices):
        DISPONIBLE = "DISPONIBLE", "Disponible"
        TORNEO = "TORNEO", "En torneo (parcial)"
        AUSENTE = "AUSENTE", "No disponible"

    semana = models.ForeignKey(
        Semana, on_delete=models.CASCADE, related_name="disponibilidades_entrenador"
    )
    entrenador = models.ForeignKey(
        Entrenador, on_delete=models.CASCADE, related_name="disponibilidades"
    )
    dia = models.PositiveSmallIntegerField(choices=DIAS)
    estado = models.CharField(
        max_length=12, choices=EstadoCoach.choices, default=EstadoCoach.DISPONIBLE
    )
    # Ventana en la que SÍ puede entrenar (vacío = todo el día). Con estado
    # TORNEO se usa para acotar las horas realmente disponibles.
    hora_desde = models.TimeField(null=True, blank=True)
    hora_hasta = models.TimeField(null=True, blank=True)
    nota = models.CharField(max_length=200, blank=True)

    class Meta:
        verbose_name = "Disponibilidad de entrenador"
        verbose_name_plural = "Disponibilidades de entrenador"
        unique_together = ("semana", "entrenador", "dia")

    def disponible_en(self, hora_inicio, hora_fin):
        """¿Está disponible durante todo el turno [hora_inicio, hora_fin]?"""
        if self.estado == self.EstadoCoach.AUSENTE:
            return False
        if self.hora_desde and hora_inicio < self.hora_desde:
            return False
        if self.hora_hasta and hora_fin > self.hora_hasta:
            return False
        return True

    def __str__(self):
        return f"{self.entrenador} · D{self.dia} · {self.get_estado_display()}"


class Asignacion(models.Model):
    """One engine-produced cell: a player on a court, in a shift, on a day.
    Two (or up to 4) per (semana, dia, turno, pista)."""

    semana = models.ForeignKey(
        Semana, on_delete=models.CASCADE, related_name="asignaciones"
    )
    dia = models.PositiveSmallIntegerField(choices=DIAS)
    turno = models.ForeignKey(Turno, on_delete=models.PROTECT)
    pista = models.ForeignKey(Pista, on_delete=models.PROTECT)
    jugador = models.ForeignKey(Jugador, on_delete=models.CASCADE)
    entrenador = models.ForeignKey(
        Entrenador, on_delete=models.SET_NULL, null=True, blank=True
    )
    estado = models.CharField(
        max_length=20, choices=Estado.choices, default=Estado.DISPONIBLE
    )
    # Puesto a mano. Basta uno para fijar su pista entera —compañeros y
    # entrenador— en esa franja: al rehacer se queda como está y no entra nadie
    # más (15/12/2026, `engine.service._pistas_fijadas`).
    manual = models.BooleanField(default=False)
    # Puesto por el motor en un hueco que quedaba, saltándose reglas base
    # (división, chico/chica, edad) para que nadie se quede sin entrenar
    # (14/10/2026). `motivo_forzado` dice cuáles.
    forzada = models.BooleanField(default=False)
    motivo_forzado = models.CharField(max_length=200, blank=True)

    class Meta:
        verbose_name = "Asignación"
        verbose_name_plural = "Asignaciones"
        unique_together = ("semana", "dia", "turno", "jugador")
        ordering = ["dia", "turno__orden", "pista"]

    def __str__(self):
        return f"D{self.dia} {self.turno.codigo} {self.pista}: {self.jugador}"

    def save(self, *args, **kwargs):
        # Si alguien la mueve a mano, ya no es cosa del motor.
        if self.manual:
            self.forzada, self.motivo_forzado = False, ""
        super().save(*args, **kwargs)


class AvisoBanquillo(models.Model):
    """Por qué se ha quedado alguien sin pista en un bloque, cuando había
    hueco y no se le pudo meter por una regla suya (rencilla, superficie,
    veto de entrenador). Se rehace con cada generación del bloque."""

    semana = models.ForeignKey(Semana, on_delete=models.CASCADE, related_name="+")
    dia = models.PositiveSmallIntegerField(choices=DIAS)
    bloque = models.CharField(max_length=10)
    jugador = models.ForeignKey(Jugador, on_delete=models.CASCADE, related_name="+")
    motivo = models.CharField(max_length=200)

    class Meta:
        verbose_name = "Aviso de banquillo"
        verbose_name_plural = "Avisos de banquillo"


class ConfiguracionMotor(models.Model):
    """Singleton: tunable weights and parameters of the pairing engine (PRD
    criteria). Editable from the admin / management panel without code changes.
    Soft criteria are weights; some hard rules can be toggled/parametrised."""

    peso_asignacion = models.PositiveIntegerField(
        default=1000, help_text="Prioridad de que todos jueguen (dominante)."
    )
    peso_satelite = models.PositiveIntegerField(
        default=5, help_text="Penalización por usar una pista satélite."
    )
    peso_central = models.PositiveIntegerField(
        default=100, help_text="Bonus por jugador asignado a pista no satélite (rellenar GTennis primero)."
    )
    peso_division_entrenador = models.PositiveIntegerField(
        default=1000,
        help_text="Cuánto cuesta que un entrenador coja un grupo que no es el "
                  "suyo, por cada división de distancia. Pesa más cuanto más "
                  "arriba está el alumno: el grupo 1 es el más estricto. Nunca "
                  "deja una pista sin entrenador.",
    )
    peso_pista_division = models.PositiveIntegerField(
        default=50,
        help_text="Cuánto tira cada división hacia su pista: la 1 a la pista 1 "
                  "y así. Es un desempate —ordena las pistas cuando hay "
                  "sitio—, nunca deja a nadie fuera.",
    )
    peso_resina = models.PositiveIntegerField(
        default=300,
        help_text="Coste de abrir una pista de resina. La academia entrena en "
                  "tierra: la resina solo se usa cuando ya no queda tierra o "
                  "cuando el alumno la tiene declarada en su ficha.",
    )
    peso_repeticion = models.PositiveIntegerField(
        default=10, help_text="Penalización por repetir pareja (rotación)."
    )
    max_dias_misma_pista = models.PositiveSmallIntegerField(
        default=2,
        verbose_name="Máx. días juntos a la semana",
        help_text="Regla dura: dos alumnos no comparten pista más de estos "
                  "días en la semana, aunque tengan la pareja declarada (salvo "
                  "las parejas que «pueden repetir más días»). Mañana y tarde "
                  "del mismo día cuentan como uno. 0 = sin tope.",
    )
    aplicar_vecindad = models.BooleanField(
        default=True, help_text="Aplicar la regla de vecindad de divisiones."
    )
    vecindad_max = models.PositiveSmallIntegerField(
        default=1,
        help_text="Diferencia máxima de división dentro de una pista. A 1 "
                  "(N±1) quedan fuera el 30% de las parejas que la dirección "
                  "deportiva forma de verdad; a 2, solo el 9%.",
    )
    time_limit_s = models.PositiveSmallIntegerField(
        default=10, help_text="Tiempo máx. del solver por turno (segundos)."
    )
    # --- Dosis de entrenamiento (#18) --------------------------------------
    # No hay cupo semanal: se da por hecho que todos vienen todos los días, y
    # lo que no, se declara (ausencias, horario). Solo quedan los topes del día.
    sesiones_dia_max_default = models.PositiveSmallIntegerField(
        default=2, help_text="Máximo de sesiones el mismo día por jugador."
    )
    sesiones_bloque_max = models.PositiveSmallIntegerField(
        default=1,
        help_text="Máximo de sesiones en el mismo bloque (mañana o tarde). "
                  "En los cuadrantes reales, de 249 jugadores con doble sesión "
                  "en un día, 248 la hacen mañana+tarde y solo 1 dos mañanas.",
    )
    peso_densidad = models.PositiveIntegerField(
        default=400,
        help_text="Penalización por cada jugador por encima de la densidad "
                  "normal de la pista (2). Permite subir a 3-4 solo cuando "
                  "hace falta para que alguien entrene.",
    )
    peso_pareja = models.PositiveIntegerField(
        default=5000,
        help_text="Bonus por juntar una pareja preferente. Va en la misma "
                  "escala que peso_asignacion x prioridad: desempata entre "
                  "compañeros igual de válidos sin llegar a dejar a nadie fuera.",
    )
    peso_pista_abierta = models.PositiveIntegerField(
        default=500,
        help_text="Coste de abrir una pista. Hace que el motor agrupe de dos "
                  "en dos en vez de repartir clases individuales.",
    )
    nivel_solo_tierra = models.PositiveSmallIntegerField(
        default=2,
        verbose_name="Divisiones que no pisan resina",
        help_text="Las divisiones hasta esta no entrenan en resina salvo que "
                  "se les declare la superficie en la ficha. 0 lo desactiva.",
    )
    tolerancia_division = models.PositiveSmallIntegerField(
        default=2,
        verbose_name="Divisiones que un entrenador se sale de su grupo",
        help_text="Límite, no coste: Dani Gimeno lleva el grupo 1-2 y con 2 "
                  "llega hasta la 4, pero no acaba con un D7. Solo cede en la "
                  "pista que, con el límite puesto, no admitiría a nadie.",
    )
    peso_orden_pista = models.PositiveIntegerField(
        default=60,
        verbose_name="Coste de abrir una pista lejos de la primera",
        help_text="Cierra los huecos: antes de abrir la 5 se abre la 4.",
    )
    nivel_protegido = models.PositiveSmallIntegerField(
        default=2,
        verbose_name="Divisiones que nunca se quedan sin entrenador",
        help_text="Sus pistas se cubren las primeras y, si no llega el reparto, "
                  "se saca a un entrenador del banquillo. 0 lo desactiva.",
    )
    peso_individual = models.PositiveIntegerField(
        default=1200,
        verbose_name="Coste de una pista de un solo jugador",
        help_text="Antes una pareja y una pista vacía que dos individuales. "
                  "Dos individuales tienen que costar más que estirar la "
                  "vecindad, o el motor nunca juntará a los que le sobran.",
    )
    peso_exceso_pistas = models.PositiveIntegerField(
        default=600,
        verbose_name="Coste de abrir más pistas que entrenadores",
        help_text="Por la mañana es una preferencia (no puede haber tres por "
                  "pista, así que a veces no salen las cuentas). Por la tarde "
                  "es un tope y no se usa.",
    )
    peso_relajar_vecindad = models.PositiveIntegerField(
        default=800,
        verbose_name="Coste de estirar división o edad",
        help_text="Lo que cuesta juntar a dos que se pasan por una división o "
                  "un año. Solo se paga cuando evita dejarlos solos.",
    )
    peso_segunda_franja_tarde = models.PositiveIntegerField(
        default=2500,
        verbose_name="Coste de mandar a alguien a T2",
        help_text="Por la tarde todos a T1 mientras quepan, aunque haya que "
                  "hacer pistas de tres. T2 solo cuando T1 está lleno.",
    )
    capacidad_manana = models.PositiveSmallIntegerField(
        default=2,
        verbose_name="Máximo de jugadores por pista (mañana)",
    )
    capacidad_tarde = models.PositiveSmallIntegerField(
        default=3,
        verbose_name="Máximo de jugadores por pista (tarde)",
    )
    peso_densidad_tarde = models.PositiveIntegerField(
        default=1000,
        verbose_name="Coste del tercer jugador en una pista (tarde)",
        help_text="Tiene que estar POR ENCIMA de peso_pista_abierta, para que "
                  "mientras quede un entrenador libre se abra otra pista en vez "
                  "de meter a un tercero; y por debajo de peso_pista_abierta + "
                  "peso_individual, para que con un número impar salga el trío "
                  "y no la clase individual.",
    )
    estiron_division = models.PositiveSmallIntegerField(
        default=1,
        verbose_name="Divisiones que se pueden estirar",
        help_text="Solo por la tarde, y solo para quien usa la horquilla del "
                  "club; el alumno que tiene la suya declarada en la ficha no "
                  "se estira nunca.",
    )
    estiron_edad = models.PositiveSmallIntegerField(
        default=1, verbose_name="Años de edad que se pueden estirar",
    )
    # 29/10/2026: «las diferencias de edad no son tan relevantes». Apagado, la
    # edad no impide juntar a nadie: solo es preferencia (a igualdad, el motor
    # junta a los de edad parecida). Encendido, vuelven las bandas de edad
    # como regla dura (10-14 años ±2, 15-18 ±3).
    edad_obligatoria = models.BooleanField(
        default=False, verbose_name="La edad es regla dura",
        help_text="Apagado: la edad solo es preferencia y nunca impide una pareja.",
    )

    peso_equilibrio_franjas = models.PositiveIntegerField(
        default=200,
        help_text="Cuánto cuesta cada jugador de desequilibrio entre las "
                  "franjas de un bloque (8:30 y 10:30; 14:15 y 15:30). Se "
                  "reparten en proporción a los entrenadores de cada franja. "
                  "Por debajo de lo que cuesta abrir una pista, para no partir "
                  "parejas en individuales solo por cuadrar.",
    )
    peso_carga_entrenador = models.PositiveIntegerField(
        default=4,
        help_text="Cuánto pesa equilibrar la carga entre entrenadores frente "
                  "a respetar los % objetivo de cada jugador.",
    )
    permitir_individuales = models.BooleanField(
        default=True,
        help_text="Permitir pistas de un solo jugador (clase particular) "
                  "cuando no hay con quién emparejarlo.",
    )
    class ModoSatelites(models.TextChoices):
        NUNCA = "NUNCA", "Nunca"
        RESCATE = "RESCATE", "Cuando el Resort se llena (solo mañanas)"
        SIEMPRE = "SIEMPRE", "Cuando el Resort se llena, también por la tarde"

    # 23/11/2026: solo Resort y Satélites. Lo que no cabe en el Resort abre en
    # Satélites tantas pistas como hagan falta, con un entrenador por cada dos
    # pistas, el mismo en las dos franjas del bloque. Por la tarde solo en
    # «SIEMPRE». (El modo «desbordar», que metía los satélites en el reparto,
    # ya no existe.)
    modo_satelites = models.CharField(
        max_length=10, choices=ModoSatelites.choices, default=ModoSatelites.RESCATE,
        help_text="Cuándo usa el motor los Satélites.",
    )

    class Meta:
        verbose_name = "Configuración del motor"
        verbose_name_plural = "Configuración del motor"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def get_solo(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self):
        return "Configuración del motor"


class Festivo(models.Model):
    """Un día, una mañana o una tarde en que el club no entrena (22/12/2026).
    Lo declara dirección. El motor no coloca a nadie; a mano, desde el
    cuadrante, sí se puede poner a jugadores y entrenadores."""

    class Ambito(models.TextChoices):
        DIA = "DIA", "Todo el día"
        MANANA = "MANANA", "Por la mañana"
        TARDE = "TARDE", "Por la tarde"

    BLOQUES = {
        "DIA": frozenset({"MANANA", "TARDE"}),
        "MANANA": frozenset({"MANANA"}),
        "TARDE": frozenset({"TARDE"}),
    }

    # Una fila por fecha: mañana y tarde a la vez es el día entero.
    fecha = models.DateField(unique=True)
    ambito = models.CharField(max_length=6, choices=Ambito.choices, default=Ambito.DIA)
    nombre = models.CharField(max_length=80, blank=True)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["fecha"]

    def __str__(self):
        return f"{self.fecha:%d/%m/%Y} · {self.get_ambito_display()} {self.nombre}".strip()

    @property
    def bloques(self):
        return self.BLOQUES[self.ambito]

    @classmethod
    def bloques_de(cls, fecha):
        """Los bloques (MANANA, TARDE) que ese día son festivos."""
        f = cls.objects.filter(fecha=fecha).first()
        return f.bloques if f else frozenset()


class SateliteUsado(models.Model):
    """A qué satélite se fue un día, por la mañana o por la tarde (22/12/2026).
    El motor reparte a «Satélites» sin distinguir; cuál se usa lo sabe quien
    lleva el cuadrante la tarde antes o esa misma mañana.

    La fila sin pista vale para todas las de ese bloque; una con pista, solo
    para esa, cuando se han usado dos satélites a la vez. Va por fecha y no por
    asignación: así se conserva aunque se rehaga el día."""

    fecha = models.DateField()
    bloque = models.CharField(max_length=10, choices=Turno.Bloque.choices)
    pista = models.ForeignKey(Pista, on_delete=models.CASCADE, null=True, blank=True,
                              related_name="+")
    nombre = models.CharField(max_length=80)
    puesto_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Satélite usado"
        verbose_name_plural = "Satélites usados"
        ordering = ["-fecha", "bloque", "pista"]
        constraints = [
            models.UniqueConstraint(fields=["fecha", "bloque"], name="satelite_por_bloque",
                                    condition=models.Q(pista__isnull=True)),
            models.UniqueConstraint(fields=["fecha", "bloque", "pista"],
                                    name="satelite_por_pista"),
        ]

    def __str__(self):
        return f"{self.fecha:%d/%m/%Y} · {self.get_bloque_display()}: {self.nombre}"
