from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class Sede(models.Model):
    """Venue. Desde el 23/11/2026 solo hay dos: el Resort (la base) y
    «Satélites», donde va lo que no cabe en el Resort (las viejas Sta.
    Bárbara, Poli Bétera y Mas Camarena, sin distinguir)."""

    nombre = models.CharField(max_length=80, unique=True)
    es_satelite = models.BooleanField(default=False)
    # Auto-pairing fills 2 players/court by default; a court can be pushed
    # manually up to `densidad_max` (4) to force-add a "no disponible" player.
    densidad_default = models.PositiveSmallIntegerField(default=2)
    densidad_max = models.PositiveSmallIntegerField(default=4)
    # Order in which satellites receive overflow.
    orden_desbordamiento = models.PositiveSmallIntegerField(default=0)
    activa = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Sede"
        verbose_name_plural = "Sedes"
        ordering = ["es_satelite", "orden_desbordamiento", "nombre"]

    def __str__(self):
        return self.nombre


class Pista(models.Model):
    class Superficie(models.TextChoices):
        TIERRA = "TIERRA", "Tierra batida"
        RESINA = "RESINA", "Resina"

    sede = models.ForeignKey(Sede, on_delete=models.CASCADE, related_name="pistas")
    numero = models.PositiveSmallIntegerField()
    superficie = models.CharField(
        max_length=10, choices=Superficie.choices, default=Superficie.RESINA
    )
    activa = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Pista"
        verbose_name_plural = "Pistas"
        unique_together = ("sede", "numero")
        ordering = ["sede", "numero"]

    def __str__(self):
        return f"{self.sede.nombre} · Pista {self.numero}"


class Turno(models.Model):
    """The 4 fixed daily shifts (PRD §02)."""

    class Bloque(models.TextChoices):
        MANANA = "MANANA", "Mañana"
        TARDE = "TARDE", "Tarde"

    codigo = models.CharField(max_length=4, unique=True)  # M1, M2, T1, T2
    nombre = models.CharField(max_length=40)
    bloque = models.CharField(max_length=10, choices=Bloque.choices)
    hora_inicio = models.TimeField()
    hora_fin = models.TimeField()
    # Horario de temporada de verano (julio y agosto). Si está vacío se usa el
    # horario normal todo el año.
    hora_inicio_verano = models.TimeField(null=True, blank=True)
    hora_fin_verano = models.TimeField(null=True, blank=True)
    orden = models.PositiveSmallIntegerField(default=0)
    # Las franjas de escuela de tarde existen en el cuadrante pero todavía no
    # entran en el reparto automático. Se apagan sin borrarlas.
    activo = models.BooleanField(
        default=True, help_text="Si no, el motor no reparte en este turno."
    )

    class Meta:
        verbose_name = "Turno"
        verbose_name_plural = "Turnos"
        ordering = ["orden"]

    @staticmethod
    def es_temporada_verano(fecha):
        return fecha is not None and fecha.month in (7, 8)

    def horas(self, fecha=None):
        """(hora_inicio, hora_fin) efectivas para una fecha: horario de verano
        en julio/agosto si está definido, si no el horario normal."""
        from datetime import date

        fecha = fecha or date.today()
        if self.es_temporada_verano(fecha) and self.hora_inicio_verano and self.hora_fin_verano:
            return self.hora_inicio_verano, self.hora_fin_verano
        return self.hora_inicio, self.hora_fin

    def __str__(self):
        return f"{self.codigo} ({self.hora_inicio:%H:%M}-{self.hora_fin:%H:%M})"


class PistaNoDisponible(models.Model):
    """Una pista que un día, en una franja o el día entero, no se puede usar
    (21/12/2026: las rápidas del Resort, ocupadas por el club los lunes de
    10:30 a 12:30; o una pista que no se usa porque llueve un poco). El motor
    no pone a nadie en ella y el cuadrante la enseña en gris."""

    class Motivo(models.TextChoices):
        OCUPADA = "OCUPADA", "Ocupada por el club"
        LLUVIA = "LLUVIA", "Lluvia"
        MANTENIMIENTO = "MANTENIMIENTO", "Mantenimiento"
        OTRO = "OTRO", "Otro"

    pista = models.ForeignKey(Pista, on_delete=models.CASCADE,
                              related_name="no_disponible")
    fecha = models.DateField()
    # Sin franja = el día entero.
    turno = models.ForeignKey(Turno, on_delete=models.CASCADE, null=True, blank=True,
                              related_name="pistas_no_disponibles")
    motivo = models.CharField(max_length=14, choices=Motivo.choices,
                              default=Motivo.OCUPADA)
    nota = models.CharField(max_length=200, blank=True)
    creada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Pista no disponible"
        verbose_name_plural = "Pistas no disponibles"
        ordering = ["fecha", "pista__sede__nombre", "pista__numero", "turno__orden"]

    def __str__(self):
        cuando = self.turno.codigo if self.turno_id else "todo el día"
        return f"{self.pista} · {self.fecha:%d/%m/%Y} · {cuando}"

    @classmethod
    def del_dia(cls, fecha, turnos):
        """{(turno_id, pista_id)} que no se pueden usar ese día entre `turnos`
        (ids o Turno): las de día entero cuentan en todas."""
        ids = {getattr(t, "id", t) for t in turnos}
        out = set()
        for turno_id, pista_id in cls.objects.filter(fecha=fecha).values_list(
                "turno_id", "pista_id"):
            if turno_id is None:
                out |= {(t, pista_id) for t in ids}
            elif turno_id in ids:
                out.add((turno_id, pista_id))
        return out

    @classmethod
    def de(cls, fecha, turno_id, pista_id):
        """La que cierra esa pista en esa franja, o None."""
        return (cls.objects.filter(fecha=fecha, pista_id=pista_id)
                .filter(models.Q(turno_id=turno_id) | models.Q(turno__isnull=True))
                .order_by("turno_id").first())


class Division(models.Model):
    """Competitive level. Neighbour rule (PRD §4.1): a player of division N may
    only pair with divisions N-1, N, N+1."""

    nivel = models.PositiveSmallIntegerField(unique=True)
    nombre = models.CharField(max_length=40, blank=True)

    class Meta:
        verbose_name = "División"
        verbose_name_plural = "Divisiones"
        ordering = ["nivel"]

    def __str__(self):
        return self.nombre or f"División {self.nivel}"


class Entrenador(models.Model):
    """Active user with a cluster of ~7-8 players."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="entrenador",
    )
    nombre = models.CharField(max_length=120)
    activo = models.BooleanField(default=True)
    # Free-text availability until structured via Sésame (e.g. "M, J, V y S").
    disponibilidad_notas = models.CharField(max_length=200, blank=True)
    # Manual fallback button (PRD §06): overrides Sésame for the current week.
    disponible_semana = models.BooleanField(default=True)
    # Entrenador de refuerzo: no entra en el reparto automático, pero sigue en
    # el banquillo del cuadrante para meterlo en una pista a mano cuando hace
    # falta. Es lo de Sergio, Iván y Jorge: están, pero no se les da grupo.
    reserva = models.BooleanField(
        default=False,
        verbose_name="Solo a mano (banquillo)",
        help_text="El motor no le asigna pistas; se le coloca a mano desde el "
                  "cuadrante.",
    )
    # Orden en que el motor saca a los del banquillo cuando faltan
    # entrenadores para cubrir las pistas que lo necesitan (22/10/2026: Dani
    # Gimeno, Sergio Gallego, Iván Gallego y Jorge García). Vacío = no sale.
    # Dani no es de banquillo: lleva su pista con los suyos y, si no la
    # lleva, es el primero en salir.
    orden_banquillo = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="Orden en el banquillo",
        help_text="1 = el primero que sale cuando faltan entrenadores. Vacío = "
                  "el motor no le saca para cubrir pistas.",
    )
    # Más estricto que el banquillo: el motor no le pone NUNCA, ni aunque un
    # contrato le llame ni para cubrir una pista de grupo alto. Solo entra si
    # alguien lo arrastra a una pista en el cuadrante. Es lo de Álvaro
    # Mantoan, Alberto Sanz y Jorge Milla: no llevan alumnos.
    solo_manual = models.BooleanField(
        default=False,
        verbose_name="Nunca en automático",
        help_text="El motor nunca le asigna pistas; solo se le coloca a mano "
                  "desde el cuadrante.",
    )
    # Lo contrario: en cada franja que trabaja, el motor le da pista antes que
    # a cualquier otro entrenador (21/12/2026: Alberto Sanz y Jorge Milla, de
    # Competición de tardes, que los sábados llevan pista en M1 y en M2). Qué
    # días trabaja lo dice su jornada (`HorarioEntrenador`). Pesa más que el
    # color y el grupo, pero no rompe un veto ni deja una pista sin cubrir.
    siempre_con_pista = models.BooleanField(
        default=False,
        verbose_name="Siempre con pista",
        help_text="Cuando trabaja, el motor le da pista antes que a los demás "
                  "entrenadores.",
    )
    # Photo in EU object storage (S3-compatible); signed-URL ref.
    foto_url = models.URLField(blank=True)

    # --- Scope de gestión (declarar ausencias) -----------------------------
    # Si True, este entrenador puede gestionar a TODOS los jugadores activos
    # (caso de Sergio hoy). Si False, solo los de `jugadores_gestionados`.
    gestiona_todos_jugadores = models.BooleanField(
        default=False,
        help_text="Acceso a declarar ausencias de todos los jugadores.",
    )
    # Subconjunto explícito de jugadores que este entrenador puede gestionar
    # cuando no tiene acceso total. Independiente del `cluster` de emparejamiento
    # (entrenador_responsable), que es una relación distinta del motor.
    jugadores_gestionados = models.ManyToManyField(
        "Jugador",
        blank=True,
        related_name="entrenadores_gestores",
    )
    # Entrenador que solo entra en pista con unos jugadores (14/10/2026: Dani
    # Gimeno, con Taberner, Sánchez, Brancaccio, López, Córdoba y Milev). Mañana
    # y tarde: lleva una pista solo de ellos —el motor intenta juntarlos— y si
    # no viene ninguno o ya están cubiertos, se queda en el banquillo. Vacío =
    # entrena como cualquiera.
    solo_con = models.ManyToManyField(
        "Jugador",
        blank=True,
        related_name="entrenadores_dedicados",
        verbose_name="Solo entra en pista con",
    )
    # Su sitio, de izquierda a derecha, en su bloque de la página de Grupos.
    orden_grupo = models.PositiveSmallIntegerField(default=0)
    # Dos entrenadores que llevan el mismo grupo (Mario Muniesa y Jorge
    # Ibáñez, 17/11/2026) salen en Grupos como UNA columna, la del principal,
    # que se llama «Mario Muniesa / Jorge Ibáñez». Aquí el segundo apunta al
    # primero. La gestión sigue siendo la de siempre: responsable el principal
    # y cogestor el otro (así lo ven los dos).
    columna_con = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="en_su_columna", verbose_name="Comparte columna con",
        help_text="En Grupos sale junto a este entrenador, en una sola columna. "
                  "Vacío = columna propia.",
    )

    # El grupo que entrena: de la división `desde` a la `hasta` (p. ej. Dani
    # Gimeno, de la 1 a la 2). Vacío = cualquiera. No es una regla dura: si no
    # queda nadie de ese grupo el motor le pone otro, pero cuesta, y cuanto más
    # arriba es el alumno más cuesta — el grupo 1 es el más estricto.
    division_desde = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="Entrena desde la división",
        help_text="La más alta de su grupo (la 1 es la mejor). Vacío = cualquiera.",
    )
    division_hasta = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="hasta la división",
        help_text="La más baja de su grupo. Vacío = cualquiera.",
    )

    def distancia_division(self, nivel):
        """Cuántas divisiones se sale este alumno del grupo del entrenador."""
        if nivel is None or (self.division_desde is None and self.division_hasta is None):
            return 0
        desde = self.division_desde if self.division_desde is not None else nivel
        hasta = self.division_hasta if self.division_hasta is not None else nivel
        desde, hasta = min(desde, hasta), max(desde, hasta)
        return max(0, desde - nivel, nivel - hasta)

    # Histórico: las divisiones que entrenaba. Desde septiembre de 2026 la
    # división solo empareja alumnos y con quién entrena cada uno lo dicen sus
    # porcentajes (`ResponsableJugador`); el motor ya no lo mira.
    divisiones_habilitadas = models.ManyToManyField(
        "Division",
        blank=True,
        related_name="entrenadores",
    )
    # En qué franja da clase, igual que el alumno. Vacío = cualquiera: entra
    # siempre que haya jugadores suyos disponibles, que es el caso normal.
    # Para "los martes no vengo por la tarde" está `HorarioEntrenador`, que va
    # por día; esto es la franja fija de toda la semana.
    turno_manana = models.ForeignKey(
        "Turno", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="entrenadores_manana",
        limit_choices_to={"codigo__in": ["M1", "M2"]},
        help_text="M1 (8:30) o M2 (10:30). Vacío = cualquiera.",
    )
    turno_tarde = models.ForeignKey(
        "Turno", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="entrenadores_tarde",
        limit_choices_to={"codigo__in": ["T1", "T2"]},
        help_text="T1 (14:15) o T2 (15:30). Vacío = cualquiera.",
    )

    class Meta:
        verbose_name = "Entrenador"
        verbose_name_plural = "Entrenadores"
        ordering = ["nombre"]

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.columna_con_id and self.pk and self.columna_con_id == self.pk:
            raise ValidationError({"columna_con": "No puede compartir columna consigo mismo."})
        if self.columna_con_id and self.columna_con.columna_con_id:
            raise ValidationError({
                "columna_con": "Esa persona ya comparte columna con otra: elige a la principal."})
        if self.pk and self.columna_con_id and self.en_su_columna.exists():
            raise ValidationError({
                "columna_con": "Otros comparten columna con este entrenador: pasa a ser principal."})

    def __str__(self):
        return self.nombre

    def companeros_de_grupo(self):
        """Los entrenadores de sus grupos de gestión, él incluido (vacío si
        no está en ninguno)."""
        return Entrenador.objects.filter(
            coaches__in=Coach.objects.filter(activo=True, entrenadores=self)
            .exclude(color="")
        ).distinct()

    def q_jugadores(self):
        """Filtro de los jugadores a su alcance: los que gestiona (responsable
        o comparte la gestión), los que entrena (porcentajes de
        ResponsableJugador) y los que gestionan los demás de su grupo de
        gestión. La lista antigua de acceso (`jugadores_gestionados`) ya no
        cuenta (10/11/2026): se revisa con `manage.py lista_antigua_acceso`."""
        from django.db.models import Q

        grupo = self.companeros_de_grupo()
        return (
            Q(entrenador_responsable=self)
            | Q(cogestores=self)
            | Q(responsables__entrenador=self)
            | Q(entrenador_responsable__in=grupo)
            | Q(cogestores__in=grupo)
        )

    def jugadores_permitidos(self):
        """Queryset de jugadores activos que este entrenador puede gestionar."""
        activos = Jugador.objects.filter(activo=True)
        if self.gestiona_todos_jugadores:
            return activos
        return activos.filter(self.q_jugadores()).distinct()

    def puede_gestionar(self, jugador):
        """¿Puede este entrenador declarar ausencias de `jugador`?"""
        if self.gestiona_todos_jugadores:
            return True
        return self.jugadores_permitidos().filter(pk=jugador.pk).exists()


class HorarioEntrenador(models.Model):
    """Qué bloques trabaja un entrenador cada día de la semana.

    Es su patrón estable: "los martes solo por la mañana", "los viernes no
    vengo". Por defecto trabaja mañana y tarde, así que NO hace falta crear
    filas para quien tiene jornada completa — sin fila, ambas cuentan como
    disponibles.

    No confundir con `DisponibilidadEntrenador`, que es la excepción de una
    semana concreta (un torneo, una tarde libre), ni con
    `VacacionesEntrenador`, que es un periodo largo con fechas.
    """

    DIAS = [
        (0, "Lunes"), (1, "Martes"), (2, "Miércoles"),
        (3, "Jueves"), (4, "Viernes"), (5, "Sábado"),
    ]

    entrenador = models.ForeignKey(
        Entrenador, on_delete=models.CASCADE, related_name="horario"
    )
    dia = models.PositiveSmallIntegerField(choices=DIAS)
    manana = models.BooleanField(default=True, verbose_name="Trabaja por la mañana")
    tarde = models.BooleanField(default=True, verbose_name="Trabaja por la tarde")

    class Meta:
        verbose_name = "Jornada del entrenador"
        verbose_name_plural = "Jornada semanal"
        unique_together = ("entrenador", "dia")
        ordering = ["entrenador", "dia"]

    def trabaja(self, bloque):
        return self.manana if bloque == Turno.Bloque.MANANA else self.tarde

    def __str__(self):
        partes = [b for b, v in (("mañana", self.manana), ("tarde", self.tarde)) if v]
        return f"{self.entrenador} · {self.get_dia_display()}: {' y '.join(partes) or 'libre'}"


class Coach(models.Model):
    """Rol intermedio (#16): por encima del entrenador y por debajo de la
    dirección deportiva. Tiene un conjunto de entrenadores a su cargo y ve a
    todos los jugadores de esos entrenadores."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="coach",
    )
    nombre = models.CharField(max_length=120)
    activo = models.BooleanField(default=True)
    entrenadores = models.ManyToManyField(
        "Entrenador", blank=True, related_name="coaches",
    )
    # Grupo de gestión (13/10/2026): los bloques de Dani, Pablo y Santi son
    # los colores de la tabla del club. Un bloque con color es un grupo: cada
    # entrenador ve y edita también a los jugadores que gestionan los demás del
    # bloque, y los suyos le salen primero. Los bloques de Sergio e Iván, que
    # abarcan a todos, no llevan color: si no, cualquier entrenador vería a la
    # academia entera.
    class Color(models.TextChoices):
        AMARILLO = "amarillo", "Amarillo"
        TURQUESA = "turquesa", "Turquesa"
        NARANJA = "naranja", "Naranja"
        VERDE = "verde", "Verde"
        AZUL = "azul", "Azul"
        MORADO = "morado", "Morado"

    color = models.CharField(
        max_length=12, choices=Color.choices, blank=True,
        verbose_name="Color del grupo de gestión",
        help_text="Con color, sus entrenadores ven y editan a los jugadores "
                  "que gestionan los demás del bloque. Vacío: no es un grupo.",
    )
    # Informe de texto (03/12/2026): los jugadores de este bloque (por quien
    # les gestiona) se evalúan con un comentario libre que la IA pasa a limpio,
    # en tenis y en física, en vez de con notas. El grupo amarillo (Dani).
    # Desde el 22/12/2026 es con lo que se empieza: quien evalúa puede elegir
    # notas mientras la evaluación está a medias (`evaluaciones.catalogo.elige_formato`).
    informe_texto = models.BooleanField(
        default=False, db_default=False, verbose_name="Informe de texto",
        help_text="Sus jugadores se evalúan con un texto libre (tenis y física) en vez de con notas.",
    )

    class Meta:
        verbose_name = "Coach"
        verbose_name_plural = "Coaches"
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre


def q_sin_baja(dia, volveran=False):
    """Filtro de jugadores que el día `dia` no están de baja: sin fecha de
    baja, con ella por llegar o ya de vuelta (30/12/2026).

    Con `volveran`, también los que están fuera pero tienen puesta la fecha de
    vuelta: siguen siendo de la academia (grupos, torneos, calendarios)."""
    vuelta = models.Q(fecha_vuelta__gt=models.F("fecha_baja"))
    if not volveran:
        vuelta &= models.Q(fecha_vuelta__lte=dia)
    return models.Q(fecha_baja__isnull=True) | models.Q(fecha_baja__gte=dia) | vuelta


class Jugador(models.Model):
    """Passive data entity — never logs in (PRD §01)."""

    class Categoria(models.TextChoices):
        ALTO_RENDIMIENTO = "ALTO_RENDIMIENTO", "Alto rendimiento"
        PROFESIONAL = "PROFESIONAL", "Profesional nacional"

    class Envio(models.TextChoices):
        PADRES = "PADRES", "A los padres"
        JUGADOR = "JUGADOR", "Al jugador"
        AMBOS = "AMBOS", "A los padres y al jugador"

    nombre = models.CharField(max_length=120)
    # Código de cliente del software de gestión de la escuela. Clave estable
    # para reconciliar contra los Excel de alumnos (fuente de la verdad).
    codigo_cliente = models.PositiveIntegerField(
        null=True, blank=True, unique=True, db_index=True
    )
    # Escuela a la que pertenece (Alto Rendimiento / Junior Program, #6).
    escuela = models.ForeignKey(
        "Escuela", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="jugadores",
    )
    categoria = models.CharField(
        max_length=20, choices=Categoria.choices, blank=True
    )
    # La fecha de nacimiento es el dato que se teclea; la edad se recalcula
    # sola en cada `save()` y se guarda para poder filtrar y ordenar por ella.
    # Se mantiene escribible porque de los alumnos antiguos solo consta la edad.
    fecha_nacimiento = models.DateField(null=True, blank=True)
    edad = models.PositiveSmallIntegerField(null=True, blank=True)
    es_menor = models.BooleanField(default=False)
    # Día exacto en que el alumno entra en la academia. Hay altas a mitad de
    # mes ("entra el 16") y hasta ese día el motor no debe meterlo en ningún
    # entrenamiento. Vacío = ya estaba, entra desde siempre.
    fecha_alta = models.DateField(
        null=True, blank=True, verbose_name="Fecha de alta",
        help_text="Desde qué día entra en los entrenamientos. Vacío = desde siempre.",
    )
    fecha_baja = models.DateField(
        null=True, blank=True, verbose_name="Fecha de baja",
        help_text="Último día que entrena. Vacío = sigue en activo.",
    )
    # Quien se va una temporada y vuelve (30/12/2026): entre la baja y este
    # día no entrena; desde este día, otra vez como siempre. Hasta entonces la
    # única manera de que volviera era borrar la baja el mismo día.
    fecha_vuelta = models.DateField(
        null=True, blank=True, verbose_name="Fecha de vuelta",
        help_text="Desde qué día vuelve a entrenar tras la baja. Vacío = no se sabe o no vuelve.",
    )
    # Contactos (18/12/2026): `email` y `telefono` son de los padres (todo lo
    # que había hasta entonces se da por suyo; su segundo correo está en
    # `evaluaciones.DatosInforme`) y los del jugador van aparte. A quién va
    # cada cosa se elige por separado: ver `academy.envios`.
    email = models.EmailField(blank=True)
    telefono = models.CharField(max_length=60, blank=True)
    email_jugador = models.EmailField(blank=True, db_default="", verbose_name="Correo del jugador")
    telefono_2 = models.CharField(max_length=60, blank=True, db_default="",
                                  verbose_name="Segundo teléfono de los padres")
    telefono_jugador = models.CharField(max_length=60, blank=True, db_default="",
                                        verbose_name="Teléfono del jugador")
    informes_a = models.CharField(max_length=8, choices=Envio.choices, default=Envio.PADRES, db_default=Envio.PADRES,
                                  verbose_name="Los informes se envían")
    calendarios_a = models.CharField(max_length=8, choices=Envio.choices, default=Envio.PADRES,
                                     db_default=Envio.PADRES, verbose_name="Los calendarios se envían")
    # GDPR Art. 9 + minors: explicit consent required to store health states.
    consentimiento_rgpd = models.BooleanField(default=False)
    division = models.ForeignKey(
        Division, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="jugadores",
    )
    entrenador_responsable = models.ForeignKey(
        Entrenador, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="cluster",
    )
    # Gestión compartida (06/10/2026: Mario y Jorge Ibáñez llevan a los mismos
    # alumnos). Cuentan igual que el responsable: el alumno les sale marcado
    # como «Gestión» y declaran sus faltas.
    cogestores = models.ManyToManyField(
        Entrenador, blank=True, related_name="jugadores_cogestionados",
        verbose_name="Comparte la gestión con",
    )
    # Photo lives in EU object storage (S3-compatible); we keep a signed-URL ref.
    foto_url = models.URLField(blank=True)
    activo = models.BooleanField(default=True)
    notas = models.CharField(max_length=200, blank=True)
    # --- Dosis de entrenamiento (#18) --------------------------------------
    # `sesiones_semana` ya no la usa el motor (septiembre de 2026): no hay cupo
    # semanal, se da por hecho que viene todos los días y lo que no, se declara.
    # Se conserva porque la rellenan las importaciones. `sesiones_dia_max` sí:
    # nadie entra más veces al día de las que marca.
    sesiones_semana = models.PositiveSmallIntegerField(
        null=True, blank=True,
        help_text="Sesiones/semana objetivo. Vacío = valor por defecto del motor.",
    )
    sesiones_dia_max = models.PositiveSmallIntegerField(
        null=True, blank=True,
        help_text="Máximo de sesiones el mismo día. Vacío = valor por defecto.",
    )
    # En qué franja entra este jugador. Por defecto entrena dos turnos al día,
    # uno de mañana y otro de tarde; estos campos fijan cuáles. Vacío = el
    # motor elige la que mejor encaje dentro del bloque.
    turno_manana = models.ForeignKey(
        "Turno", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="jugadores_manana",
        limit_choices_to={"codigo__in": ["M1", "M2"]},
        help_text="M1 (8:30) o M2 (10:30). Vacío = cualquiera.",
    )
    turno_tarde = models.ForeignKey(
        "Turno", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="jugadores_tarde",
        limit_choices_to={"codigo__in": ["T1", "T2"]},
        help_text="T1 (14:15) o T2 (15:30). Vacío = cualquiera.",
    )
    # Chico o chica. Hace falta para una regla dura del club: un chico no
    # entrena con una chica de nivel más bajo. Vacío = sin declarar, y entonces
    # la regla no se le aplica.
    class Sexo(models.TextChoices):
        CHICO = "CHICO", "Chico"
        CHICA = "CHICA", "Chica"

    sexo = models.CharField(
        max_length=5, choices=Sexo.choices, blank=True, default="",
        help_text="Un chico no comparte pista con una chica de división más "
                  "baja. Vacío = sin declarar, no se le aplica la regla.",
    )

    # Con qué divisiones comparte pista. El club admite una horquilla (±2 hoy,
    # `ConfiguracionMotor.vecindad_max`), pero hay alumnos que solo entrenan con
    # su nivel o con el de encima. Esto es regla DURA —no se rompe nunca—, al
    # contrario que `pareja_division`, que solo desempata. La D1 es la más alta,
    # así que «la de encima» es la de número menor.
    class Vecindad(models.TextChoices):
        CLUB = "CLUB", "La del club"
        SOLO = "SOLO", "Solo su división"
        ARRIBA = "ARRIBA", "Su división y la de encima (D−1)"
        ABAJO = "ABAJO", "Su división y la de debajo (D+1)"
        AMBAS = "AMBAS", "Su división y las dos vecinas (±1)"

    vecindad = models.CharField(
        max_length=6, choices=Vecindad.choices, default=Vecindad.CLUB,
        verbose_name="Con qué divisiones entrena",
        help_text="Regla dura. «La del club» usa la horquilla general; el resto "
                  "la estrecha solo para este alumno.",
    )

    # La regla de vecindad no cambia; esto decide hacia qué lado tira cuando
    # puede elegir. OJO al sentido: la División 1 es la MÁS ALTA, así que
    # «hacia arriba» es emparejarle con la división de número menor.
    class ParejaDivision(models.TextChoices):
        ARRIBA = "ARRIBA", "Hacia arriba (división mejor, D-1)"
        ABAJO = "ABAJO", "Hacia abajo (división de debajo, D+1)"

    # Nulo = le da igual. Se deja nulo y no vacío porque el formulario de la
    # app manda «—» como null.
    pareja_division = models.CharField(
        max_length=6, choices=ParejaDivision.choices, null=True, blank=True,
        verbose_name="Se empareja preferentemente",
        help_text="Siempre dentro de ±1 división. Vacío = le da igual.",
    )

    # Alumno «de relleno»: se coloca al final, donde quepa. No abre pista él
    # solo ni le sube la prioridad haberse quedado fuera. Nace de la petición
    # «despriorizar y ver dónde encaja al final».
    sin_prioridad = models.BooleanField(
        default=False, verbose_name="Sin prioridad",
        help_text="Se coloca el último, solo en pistas ya abiertas por otros.",
    )

    # «Hay gente que no puede ir a satélite» (14/12/2026, Vicent y Natalia).
    # Regla dura, la misma que ya tenían los invitados: el motor nunca le
    # manda a Satélites y, si se abren, tiene preferencia para quedarse con
    # pista en el Resort. A mano sí se le puede poner. Se marca en la ficha,
    # en sus Reglas o en Rencillas; la cambian dirección y los head coaches.
    solo_resort = models.BooleanField(
        default=False, verbose_name="No va a Satélites",
        help_text="Solo entrena en el Resort: el motor nunca le manda a Satélites.",
    )

    # Puesto dentro de su división (27/10/2026): 1 = el mejor. Se ordena
    # arrastrando en la pestaña Divisiones. Es preferencia, no regla: el motor
    # junta a los de ranking cercano, y entre divisiones el último de la D2
    # queda pegado al primero de la D3. Vacío = la división aún no tiene
    # ranking (el motor la trata como hasta ahora).
    orden_division = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="Puesto en su división",
        help_text="1 = el mejor de su división. Se cambia arrastrando en Divisiones.",
    )

    class Meta:
        verbose_name = "Jugador"
        verbose_name_plural = "Jugadores"
        ordering = ["nombre"]

    @classmethod
    def puesto_al_final(cls, division_id, sin=None):
        """El puesto del último de la división +1 si la división tiene ranking;
        si no lo tiene (o no hay división), None."""
        if division_id is None:
            return None
        qs = cls.objects.filter(division_id=division_id, activo=True,
                                orden_division__isnull=False)
        if sin is not None:
            qs = qs.exclude(pk=sin)
        ultimo = qs.aggregate(m=models.Max("orden_division"))["m"]
        return None if ultimo is None else ultimo + 1

    def save(self, *args, **kwargs):
        # La fecha de nacimiento manda: si está, recalcula la edad actual.
        if self.fecha_nacimiento is not None:
            from datetime import date

            today = date.today()
            self.edad = (
                today.year
                - self.fecha_nacimiento.year
                - (
                    (today.month, today.day)
                    < (self.fecha_nacimiento.month, self.fecha_nacimiento.day)
                )
            )
        if self.edad is not None:
            self.es_menor = self.edad < 18
        # Competición de tardes (escuela «solo informes») no entrena en el
        # cuadrante: su ficha está siempre inactiva, se guarde desde donde se
        # guarde. «+ Nuevo» en Jugadores las creaba activas y el motor las
        # colocaba (15/12/2026, Mateo Camacho).
        if self.activo and self.escuela_id and self.escuela.solo_informes:
            self.activo = False
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = sorted(set(kwargs["update_fields"]) | {"activo"})
        # Quien cambia de división entra el último de la nueva (o sin puesto si
        # esa división aún no tiene ranking).
        update_fields = kwargs.get("update_fields")
        if self.pk and (update_fields is None or "division" in update_fields):
            antes = (Jugador.objects.filter(pk=self.pk)
                     .values_list("division_id", flat=True).first())
            if antes != self.division_id:
                self.orden_division = Jugador.puesto_al_final(self.division_id, sin=self.pk)
                if update_fields is not None:
                    kwargs["update_fields"] = list(update_fields) + ["orden_division"]
        elif not self.pk and self.orden_division is None:
            self.orden_division = Jugador.puesto_al_final(self.division_id)
        # Quien vuelve de una baja a una división que ya tiene ranking también
        # entra el último (23/11/2026: Lucca se reactivó en la D2 sin puesto).
        if (self.pk and self.activo and self.orden_division is None and self.division_id
                and (update_fields is None or {"activo", "division"} & set(update_fields))):
            puesto = Jugador.puesto_al_final(self.division_id, sin=self.pk)
            if puesto is not None:
                self.orden_division = puesto
                if kwargs.get("update_fields") is not None:
                    kwargs["update_fields"] = sorted(
                        set(kwargs["update_fields"]) | {"orden_division"})
        super().save(*args, **kwargs)

    def __str__(self):
        return self.nombre

    def en_alta(self, fecha):
        """¿Está este jugador dado de alta el día `fecha`?

        El alta a mitad de mes es lo normal en la academia: el alumno figura ya
        en la ficha pero no debe salir en el cuadrante hasta el día que empieza.
        """
        if self.fecha_alta is not None and fecha < self.fecha_alta:
            return False
        if self.fecha_baja is not None and fecha > self.fecha_baja:
            return self.vuelve and fecha >= self.fecha_vuelta
        return True

    @property
    def vuelve(self):
        """¿Tiene puesta la vuelta de su última baja?"""
        return (self.fecha_baja is not None and self.fecha_vuelta is not None
                and self.fecha_vuelta > self.fecha_baja)

    def repartir_porcentajes(self):
        """Devuelve sus porcentajes a la regla de dirección (`academy.pesos`):
        los secundarios (prioridad ≥ 2) con el mínimo y los principales a partes
        iguales con lo que queda."""
        from .pesos import reparto_por_defecto

        resp = list(self.responsables.filter(activo=True).order_by("prioridad", "id"))
        reparto = {
            e: (p, c) for e, p, c in reparto_por_defecto(
                [r.entrenador_id for r in resp if r.prioridad <= 1],
                [r.entrenador_id for r in resp if r.prioridad > 1],
            )
        }
        for r in resp:
            prioridad, pct = reparto[r.entrenador_id]
            if (r.prioridad, r.porcentaje_objetivo) != (prioridad, pct):
                r.prioridad, r.porcentaje_objetivo = prioridad, pct
                r.save(update_fields=["prioridad", "porcentaje_objetivo"])


class HorarioJugador(models.Model):
    """Qué franjas entrena un jugador cada día de la semana.

    El alumno hace por defecto dos turnos al día, uno de mañana y otro de
    tarde, pero no siempre los mismos: puede venir a primera hora los lunes y
    a segunda los miércoles. Esto es el patrón semanal estable, no las
    ausencias de una semana concreta — para eso está `Disponibilidad`.

    Sin fila para un día, valen `Jugador.turno_manana` / `turno_tarde`; y si
    esos también están vacíos, el motor elige la franja que mejor encaje.
    Dejar un turno a nulo con la fila creada significa "ese día no entrena en
    ese bloque".
    """

    DIAS = [
        (0, "Lunes"), (1, "Martes"), (2, "Miércoles"),
        (3, "Jueves"), (4, "Viernes"), (5, "Sábado"),
    ]

    jugador = models.ForeignKey(
        "Jugador", on_delete=models.CASCADE, related_name="horario"
    )
    dia = models.PositiveSmallIntegerField(choices=DIAS)
    turno_manana = models.ForeignKey(
        "Turno", on_delete=models.CASCADE, null=True, blank=True,
        related_name="horarios_manana",
        limit_choices_to={"bloque": "MANANA", "activo": True,
                          "codigo__in": ["M1", "M2"]},
        verbose_name="Turno de mañana",
    )
    turno_tarde = models.ForeignKey(
        "Turno", on_delete=models.CASCADE, null=True, blank=True,
        related_name="horarios_tarde",
        limit_choices_to={"bloque": "TARDE", "activo": True,
                          "codigo__in": ["T1", "T2"]},
        verbose_name="Turno de tarde",
    )
    # Hay tres respuestas por bloque, no dos, y el turno a nulo solo sabía decir
    # una: "ese día no entrena por la tarde" y "ese día entrena por la tarde en
    # la franja que salga" se escribían igual. Así, declarar que un alumno no
    # viene un martes por la tarde le sacaba también de las mañanas del martes.
    entrena_manana = models.BooleanField(
        default=True, verbose_name="Entrena por la mañana",
        help_text="Si no, ese día no entrena por la mañana. Con el turno vacío, "
                  "entrena en la franja que mejor encaje.",
    )
    entrena_tarde = models.BooleanField(
        default=True, verbose_name="Entrena por la tarde",
        help_text="Si no, ese día no entrena por la tarde. Con el turno vacío, "
                  "entrena en la franja que mejor encaje.",
    )

    class Meta:
        verbose_name = "Horario del jugador"
        verbose_name_plural = "Horario semanal"
        unique_together = ("jugador", "dia")
        ordering = ["jugador", "dia"]

    def clean(self):
        if self.turno_manana and self.turno_manana.bloque != Turno.Bloque.MANANA:
            raise ValidationError(
                f"{self.turno_manana.codigo} no es un turno de mañana."
            )
        if self.turno_tarde and self.turno_tarde.bloque != Turno.Bloque.TARDE:
            raise ValidationError(
                f"{self.turno_tarde.codigo} no es un turno de tarde."
            )

    def __str__(self):
        m = self.turno_manana.codigo if self.turno_manana else "—"
        t = self.turno_tarde.codigo if self.turno_tarde else "—"
        return f"{self.jugador} · {self.get_dia_display()}: {m} / {t}"


class CambioHorario(models.Model):
    """Un horario distinto durante unas fechas (22/12/2026, Vanusa en Navidad:
    del 23 al 30 viene en M1 o M2, la que salga). Dentro del rango manda sobre
    el horario habitual; al acabar vuelve solo al de siempre. Las faltas y los
    «viene además» mandan sobre él, igual que sobre el habitual."""

    jugador = models.ForeignKey(
        "Jugador", on_delete=models.CASCADE, related_name="cambios_horario")
    fecha_inicio = models.DateField()
    fecha_fin = models.DateField()
    nota = models.CharField(max_length=200, blank=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Cambio de horario por fechas"
        verbose_name_plural = "Cambios de horario por fechas"
        ordering = ["fecha_inicio", "id"]

    def __str__(self):
        return f"{self.jugador} · {self.fecha_inicio}–{self.fecha_fin}"


class CambioHorarioDia(models.Model):
    """Qué hace un día de la semana dentro de un `CambioHorario`. Las mismas
    tres respuestas por bloque que `HorarioJugador`. Un día sin fila sigue con
    su horario habitual."""

    cambio = models.ForeignKey(CambioHorario, on_delete=models.CASCADE, related_name="dias")
    dia = models.PositiveSmallIntegerField(choices=HorarioJugador.DIAS)
    entrena_manana = models.BooleanField(default=True)
    turno_manana = models.ForeignKey(
        "Turno", on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    entrena_tarde = models.BooleanField(default=True)
    turno_tarde = models.ForeignKey(
        "Turno", on_delete=models.CASCADE, null=True, blank=True, related_name="+")

    class Meta:
        verbose_name = "Día de un cambio de horario"
        verbose_name_plural = "Días de un cambio de horario"
        unique_together = ("cambio", "dia")
        ordering = ["dia"]


class ResponsableJugador(models.Model):
    """Con quién entrena un alumno y en qué proporción (`academy.pesos`).

    Prioridad 1 es su principal y 2 un secundario, que lleva como mínimo un
    10%. El porcentaje es la parte de sus entrenamientos con este entrenador, y
    el motor se acerca a él a lo largo de la semana. Quién le gestiona es otra
    cosa: `Jugador.entrenador_responsable`. Sin porcentajes, entrena con su
    responsable."""

    jugador = models.ForeignKey(
        Jugador, on_delete=models.CASCADE, related_name="responsables"
    )
    entrenador = models.ForeignKey(
        Entrenador, on_delete=models.CASCADE, related_name="jugadores_responsable"
    )
    # 1 = principal; 2 = secundario.
    prioridad = models.PositiveSmallIntegerField(default=1)
    # % de entrenos que se desea que este jugador haga con este entrenador.
    porcentaje_objetivo = models.PositiveSmallIntegerField(
        default=0, help_text="0-100. La suma por jugador no debería pasar de 100."
    )
    activo = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Responsable de jugador"
        verbose_name_plural = "Responsables de jugador"
        unique_together = ("jugador", "entrenador")
        ordering = ["jugador", "prioridad"]

    def clean(self):
        if self.porcentaje_objetivo > 100:
            raise ValidationError("El porcentaje no puede superar 100.")

    def __str__(self):
        return f"{self.jugador} → {self.entrenador} (P{self.prioridad}, {self.porcentaje_objetivo}%)"


class Rencilla(models.Model):
    """Explicit cross-veto (PRD §4.2). Hard constraint: these two players are
    never placed on the same court or training group, regardless of division."""

    jugador_a = models.ForeignKey(
        Jugador, on_delete=models.CASCADE, related_name="rencillas_a"
    )
    jugador_b = models.ForeignKey(
        Jugador, on_delete=models.CASCADE, related_name="rencillas_b"
    )
    activa = models.BooleanField(default=True)
    motivo = models.CharField(max_length=200, blank=True)

    class Meta:
        verbose_name = "Rencilla"
        verbose_name_plural = "Rencillas (vetos)"
        unique_together = ("jugador_a", "jugador_b")

    def clean(self):
        if self.jugador_a_id == self.jugador_b_id:
            raise ValidationError("Una rencilla necesita dos jugadores distintos.")

    def save(self, *args, **kwargs):
        # Normalise ordering so (A,B) and (B,A) collapse to one row.
        if self.jugador_a_id and self.jugador_b_id and self.jugador_a_id > self.jugador_b_id:
            self.jugador_a_id, self.jugador_b_id = self.jugador_b_id, self.jugador_a_id
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.jugador_a} ✗ {self.jugador_b}"


class Contrato(models.Model):
    """Sponsorship contract (PRD §4.4): an elite player must be paired with a
    specific coach in >=1 morning shift and >=1 afternoon shift, when both are
    available."""

    jugador = models.ForeignKey(
        Jugador, on_delete=models.CASCADE, related_name="contratos"
    )
    entrenador = models.ForeignKey(
        Entrenador, on_delete=models.CASCADE, related_name="contratos"
    )
    activo = models.BooleanField(default=True)

    class Tipo(models.TextChoices):
        # Duro: el entrenador va con ese jugador siempre que coincidan.
        DURO = "DURO", "Duro · siempre con él"
        # Blando: primero su grupo; con el jugador del contrato solo cuando
        # hacerlo no deja otra pista sin entrenador.
        BLANDO = "BLANDO", "Blando · cuando pueda"

    tipo = models.CharField(
        max_length=6, choices=Tipo.choices, default=Tipo.DURO,
        help_text="Duro: siempre con él. Blando: primero su grupo, y con este "
                  "jugador cuando no deje ninguna pista sin entrenador.",
    )

    class Meta:
        verbose_name = "Contrato de patrocinio"
        verbose_name_plural = "Contratos de patrocinio"
        unique_together = ("jugador", "entrenador")

    def __str__(self):
        return f"{self.jugador} → {self.entrenador}"


class VetoEntrenador(models.Model):
    """Un jugador que NO debe entrenar con un entrenador concreto.

    Es la rencilla de `Rencilla` pero entre alumno y entrenador: el motor nunca
    pone a ese entrenador en una pista donde esté el alumno. Regla dura; si no
    queda nadie más, la pista se queda sin entrenador antes que romperla.
    """

    jugador = models.ForeignKey(
        Jugador, on_delete=models.CASCADE, related_name="vetos_entrenador"
    )
    entrenador = models.ForeignKey(
        Entrenador, on_delete=models.CASCADE, related_name="vetado_por"
    )
    activo = models.BooleanField(default=True)
    nota = models.CharField(max_length=200, blank=True)

    class Meta:
        verbose_name = "Veto de entrenador"
        verbose_name_plural = "Vetos de entrenador"
        unique_together = ("jugador", "entrenador")

    def __str__(self):
        return f"{self.jugador} ✗ {self.entrenador}"


class PreferenciaEntrenadorFranja(models.Model):
    """«Si entrena en M1, entrena con Iván».

    A diferencia del contrato, que vale para toda la semana, esto solo se
    activa en la franja indicada: fuera de ella el alumno va con quien le
    toque por porcentajes.
    """

    class Tipo(models.TextChoices):
        DURO = "DURO", "Duro · siempre que entrene en esa franja"
        BLANDO = "BLANDO", "Blando · cuando se pueda"

    jugador = models.ForeignKey(
        Jugador, on_delete=models.CASCADE, related_name="preferencias_franja"
    )
    turno = models.ForeignKey(
        Turno, on_delete=models.CASCADE, related_name="preferencias_jugador"
    )
    entrenador = models.ForeignKey(
        Entrenador, on_delete=models.CASCADE, related_name="preferencias_franja"
    )
    tipo = models.CharField(
        max_length=6, choices=Tipo.choices, default=Tipo.DURO
    )
    activa = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Entrenador por franja"
        verbose_name_plural = "Entrenadores por franja"
        unique_together = ("jugador", "turno", "entrenador")

    def __str__(self):
        return f"{self.jugador} · {self.turno.codigo} → {self.entrenador}"


class VacacionesEntrenador(models.Model):
    """El calendario del entrenador: los días o ratos en que no puede dar
    clase, con su motivo (vacaciones, torneo, baja…). El motor lo excluye en
    esas fechas.

    Desde el 10/11/2026 es el único sitio donde se apunta que un entrenador no
    está (decisión «un solo calendario del entrenador»): sustituye a «Disp.
    entrenadores» (`scheduling.DisponibilidadEntrenador`) y al interruptor
    «Disponible esta semana» de su ficha.
    """

    entrenador = models.ForeignKey(
        Entrenador, on_delete=models.CASCADE, related_name="vacaciones"
    )
    fecha_inicio = models.DateField()
    fecha_fin = models.DateField()
    motivo = models.CharField(max_length=200, blank=True)

    # Qué se pierde: el día entero, un bloque o una franja. Espejo de
    # `scheduling.models.Ambito` (no se importa: scheduling depende de academy).
    class Ambito(models.TextChoices):
        DIA = "DIA", "Todo el día"
        MANANA = "MANANA", "Toda la mañana"
        TARDE = "TARDE", "Toda la tarde"
        M1 = "M1", "Turno M1"
        M2 = "M2", "Turno M2"
        JP = "JP", "Junior Program"
        T1 = "T1", "Turno T1"
        T2 = "T2", "Turno T2"

    ambito = models.CharField(
        max_length=10, choices=Ambito.choices, default=Ambito.DIA,
        help_text="Todo el día, un bloque o una franja concreta.",
    )

    # Horas en que no está, para un solo día ("de 8:30 a 10:00 no puede").
    # Vacías = todo el ámbito.
    hora_desde = models.TimeField(null=True, blank=True)
    hora_hasta = models.TimeField(null=True, blank=True)
    creada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, null=True)
    # Al apuntarla se le quitó de sus pistas (24/12/2026, `scheduling.
    # falta_entrenador`). Las de antes y las de las cargas no las tocaban.
    quita_pistas = models.BooleanField(default=False, editable=False)

    def afecta_turno(self, turno, fecha=None):
        """¿Deja al entrenador fuera de este turno?"""
        if self.ambito not in (self.Ambito.DIA, turno.bloque, turno.codigo):
            return False
        if not self.hora_desde and not self.hora_hasta:
            return True
        ini, fin = turno.horas(fecha)
        desde = self.hora_desde or ini
        hasta = self.hora_hasta or fin
        return desde < fin and hasta > ini

    class Meta:
        verbose_name = "Vacaciones de entrenador"
        verbose_name_plural = "Vacaciones de entrenadores"
        ordering = ["fecha_inicio"]

    def clean(self):
        if self.fecha_fin < self.fecha_inicio:
            raise ValidationError("La fecha de fin no puede ser anterior al inicio.")

    def cubre(self, fecha):
        return self.fecha_inicio <= fecha <= self.fecha_fin

    def __str__(self):
        return f"{self.entrenador} · {self.fecha_inicio}–{self.fecha_fin}"


class PreferenciaSuperficie(models.Model):
    """Preferencia de superficie de un jugador (#1): tierra batida o pista
    rápida, por un periodo (fecha_desde/hasta) o indefinida. Si es estricta, el
    motor no lo asigna a pistas de otra superficie."""

    jugador = models.ForeignKey(
        Jugador, on_delete=models.CASCADE, related_name="preferencias_superficie"
    )
    superficie = models.CharField(max_length=10, choices=Pista.Superficie.choices)
    fecha_desde = models.DateField(null=True, blank=True)
    fecha_hasta = models.DateField(null=True, blank=True)
    estricta = models.BooleanField(
        default=True,
        help_text="Si está marcada, el motor nunca lo pone en otra superficie.",
    )

    class Meta:
        verbose_name = "Preferencia de superficie"
        verbose_name_plural = "Preferencias de superficie"
        ordering = ["jugador", "-fecha_desde"]

    def activa_en(self, fecha):
        if self.fecha_desde and fecha < self.fecha_desde:
            return False
        if self.fecha_hasta and fecha > self.fecha_hasta:
            return False
        return True

    def __str__(self):
        return f"{self.jugador} → {self.get_superficie_display()}"


class PreferenciaPareja(models.Model):
    """Pareja preferida (#5): dos jugadores que deben (HARD, misma pista) o
    preferentemente (SOFT, bonus) entrenar juntos. Nace de invitados o de
    peticiones manuales."""

    class Tipo(models.TextChoices):
        HARD = "HARD", "Obligatoria (misma pista)"
        SOFT = "SOFT", "Preferente (bonus)"
        # 26/11/2026 (María y Silvia): pueden entrenar juntos más días que el
        # tope semanal. Ni obliga ni da puntos por juntarlos.
        SIN_TOPE = "SIN_TOPE", "Pueden repetir más días (sin tope)"

    jugador = models.ForeignKey(
        Jugador, on_delete=models.CASCADE, related_name="parejas_pref"
    )
    jugador_objetivo = models.ForeignKey(
        Jugador, on_delete=models.CASCADE, related_name="parejas_pref_objetivo"
    )
    tipo = models.CharField(max_length=8, choices=Tipo.choices, default=Tipo.HARD)
    activa = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Preferencia de pareja"
        verbose_name_plural = "Preferencias de pareja"
        unique_together = ("jugador", "jugador_objetivo")

    def __str__(self):
        return f"{self.jugador} + {self.jugador_objetivo} ({self.tipo})"


class Escuela(models.Model):
    """Escuela/programa dentro del club (#6): p. ej. Alto Rendimiento y Junior
    Program, que en verano comparten pistas en horarios distintos."""

    nombre = models.CharField(max_length=80, unique=True)
    activa = models.BooleanField(default=True)
    orden = models.PositiveSmallIntegerField(default=0)
    # #6: si se fija, los jugadores de esta escuela SOLO entrenan en ese turno
    # (p. ej. Junior Program solo en M2) y no salen en el resto de turnos.
    turno_unico = models.ForeignKey(
        "Turno", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="escuelas_exclusivas",
    )
    # #6: sus jugadores solo se ubican en el Resort (nunca en clubs satélite).
    solo_central = models.BooleanField(default=False)
    # 21/10/2026: escuela cuyos alumnos solo existen para los informes de
    # rendimiento (Competición de tardes). Sus fichas siguen inactivas: no
    # entran al cuadrante, ni a faltas ni a grupos.
    solo_informes = models.BooleanField(default=False)

    class Meta:
        verbose_name = "Escuela"
        verbose_name_plural = "Escuelas"
        ordering = ["orden", "nombre"]

    def __str__(self):
        return self.nombre


class Aviso(models.Model):
    """Aviso in-app que se muestra en el perfil del usuario (sin notificaciones
    externas). Lo usan los movimientos de escuela (#4), invitados (#5) y
    mantenimiento (#13)."""

    class Tipo(models.TextChoices):
        MOVIMIENTO = "MOVIMIENTO", "Movimiento de escuela"
        INVITADO = "INVITADO", "Invitado"
        MANTENIMIENTO = "MANTENIMIENTO", "Mantenimiento"
        CORTE = "CORTE", "Cambio tras el corte"
        GENERACION = "GENERACION", "Generación del día"
        GENERAL = "GENERAL", "General"

    # Destinatario concreto (un entrenador) o, si para_direccion=True, la
    # dirección deportiva (cualquier Super Admin lo ve).
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True,
        related_name="avisos",
    )
    para_direccion = models.BooleanField(default=False)
    tipo = models.CharField(max_length=14, choices=Tipo.choices, default=Tipo.GENERAL)
    titulo = models.CharField(max_length=160)
    mensaje = models.TextField(blank=True)
    leido = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Aviso"
        verbose_name_plural = "Avisos"
        ordering = ["leido", "-created_at"]

    def __str__(self):
        return f"[{self.get_tipo_display()}] {self.titulo}"


class Invitado(models.Model):
    """Un invitado: la persona, con su ficha deportiva y lo que mira el motor
    (#5; desde el 14/10/2026, una sola ficha por persona). Los días que viene
    son sus `VisitaInvitado`: volver a invitarle es añadirle días, sin tocar
    la ficha. Dirección aprueba la ficha la primera vez y cada visita."""

    class Estado(models.TextChoices):
        PENDIENTE = "PENDIENTE", "Pendiente"
        APROBADO = "APROBADO", "Aprobado"
        RECHAZADO = "RECHAZADO", "Rechazado"

    nombre = models.CharField(max_length=120)
    entrenador_solicitante = models.ForeignKey(
        Entrenador, on_delete=models.CASCADE, related_name="invitados"
    )
    # Grupo anfitrión: un jugador del grupo del entrenador donde encajar al
    # invitado (para que el sistema lo ubique con esos jugadores).
    grupo_anfitrion = models.ForeignKey(
        Jugador, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="invitados_anfitrion",
    )
    estado = models.CharField(
        max_length=10, choices=Estado.choices, default=Estado.PENDIENTE
    )
    aprobado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="invitados_aprobados",
    )
    # Jugador temporal creado al aprobar, para poder ubicarlo en el cuadrante.
    # El mismo jugador todas las veces que viene, con su historial.
    jugador_creado = models.ForeignKey(
        Jugador, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="invitaciones",
    )
    nota = models.CharField(max_length=200, blank=True)
    # Datos propios del invitado (#5): al aprobar, el jugador temporal se crea
    # con estos datos y no hereda ciegamente los del grupo anfitrión.
    division = models.ForeignKey(
        "Division", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    edad = models.PositiveSmallIntegerField(null=True, blank=True)
    superficie_pref = models.CharField(
        max_length=10, choices=Pista.Superficie.choices, blank=True
    )
    # Pareja preferida: con qué jugador quiere entrenar (#5).
    jugar_con = models.ForeignKey(
        Jugador, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    pareja_estricta = models.BooleanField(default=True)
    # 14/10/2026: el invitado se da de alta como un jugador nuevo, con su ficha
    # deportiva y todo lo que mira el motor, y solo entre estas fechas.
    sexo = models.CharField(max_length=5, choices=Jugador.Sexo.choices, blank=True)
    vecindad = models.CharField(
        max_length=6, choices=Jugador.Vecindad.choices, default=Jugador.Vecindad.CLUB)
    pareja_division = models.CharField(
        max_length=6, choices=Jugador.ParejaDivision.choices, blank=True)
    sin_prioridad = models.BooleanField(default=False)
    sesiones_dia_max = models.PositiveSmallIntegerField(null=True, blank=True)
    superficie_estricta = models.BooleanField(default=True)
    escuela = models.ForeignKey(
        "Escuela", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    # Con quién no debe coincidir en pista (rencillas).
    no_coincidir_con = models.ManyToManyField(Jugador, blank=True, related_name="+")
    # Entrenador con quien entrena (contrato) y con quién no (vetos).
    entrena_con = models.ForeignKey(
        Entrenador, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    entrena_con_estricto = models.BooleanField(default=False)
    no_entrena_con = models.ManyToManyField(Entrenador, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Invitado"
        verbose_name_plural = "Invitados"
        ordering = ["estado", "-created_at"]

    def __str__(self):
        return f"{self.nombre} ({self.get_estado_display()})"


class VisitaInvitado(models.Model):
    """Un día que viene un invitado, con su mañana y su tarde. Cada visita la
    aprueba dirección; el motor solo cuenta las aprobadas."""

    class Estado(models.TextChoices):
        PENDIENTE = "PENDIENTE", "Pendiente"
        APROBADA = "APROBADA", "Aprobada"
        RECHAZADA = "RECHAZADA", "Rechazada"

    invitado = models.ForeignKey(Invitado, on_delete=models.CASCADE, related_name="visitas")
    fecha = models.DateField()
    # Por bloque: None = ese bloque no viene; "" = la franja que mejor encaje;
    # o el código de la franja (M1/M2, T1/T2).
    manana = models.CharField(max_length=2, null=True, blank=True)
    tarde = models.CharField(max_length=2, null=True, blank=True)
    # Tipo de pista que necesita ese día (27/10/2026): vacío = la de su ficha.
    # Manda sobre la ficha solo ese día, y es estricta: «viene a preparar un
    # torneo en tierra».
    superficie = models.CharField(
        max_length=10, choices=Pista.Superficie.choices, blank=True)
    solicitante = models.ForeignKey(
        Entrenador, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.PENDIENTE)
    aprobado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Visita de invitado"
        verbose_name_plural = "Visitas de invitados"
        ordering = ["fecha", "invitado__nombre"]
        constraints = [
            models.UniqueConstraint(fields=["invitado", "fecha"], name="una_visita_por_dia"),
        ]

    def __str__(self):
        return f"{self.invitado.nombre} {self.fecha:%d/%m} ({self.get_estado_display()})"


class TareaMantenimiento(models.Model):
    """Tarea de mantenimiento del club (#13). Con aviso in-app; el aviso al
    móvil del personal queda para cuando exista un canal de notificación."""

    class Estado(models.TextChoices):
        PENDIENTE = "PENDIENTE", "Pendiente"
        EN_CURSO = "EN_CURSO", "En curso"
        HECHA = "HECHA", "Hecha"

    titulo = models.CharField(max_length=160)
    descripcion = models.TextField(blank=True)
    responsable = models.CharField(max_length=120, blank=True)
    fecha_limite = models.DateField(null=True, blank=True)
    estado = models.CharField(
        max_length=10, choices=Estado.choices, default=Estado.PENDIENTE
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Tarea de mantenimiento"
        verbose_name_plural = "Tareas de mantenimiento"
        ordering = ["estado", "fecha_limite", "-created_at"]

    def __str__(self):
        return self.titulo


class Feedback(models.Model):
    """Peticiones / feedback del club: quién lo pide, qué prioridad merece y
    qué se solicita. Backlog editable por Super Admin y entrenadores."""

    class Prioridad(models.TextChoices):
        ALTA = "ALTA", "Alta"
        MEDIA = "MEDIA", "Media"
        BAJA = "BAJA", "Baja"

    class EstadoFeedback(models.TextChoices):
        NUEVO = "NUEVO", "Nuevo"
        EN_PROGRESO = "EN_PROGRESO", "En progreso"
        HECHO = "HECHO", "Implementado"
        AJENO = "AJENO", "Ajeno a esta plataforma"
        DESCARTADO = "DESCARTADO", "Descartado"

    # Quién da el feedback / hace la petición (texto libre; puede ser alguien
    # que no tiene usuario en el sistema).
    autor = models.CharField(max_length=120)
    prioridad = models.CharField(
        max_length=6, choices=Prioridad.choices, default=Prioridad.MEDIA
    )
    titulo = models.CharField(max_length=160, blank=True)
    # Qué se solicita.
    descripcion = models.TextField()
    estado = models.CharField(
        max_length=12, choices=EstadoFeedback.choices, default=EstadoFeedback.NUEVO
    )
    # Usuario logueado que registró la entrada (si lo hubo).
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="feedback_creados",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Feedback / petición"
        verbose_name_plural = "Feedback y peticiones"
        ordering = ["-created_at"]

    def __str__(self):
        return f"[{self.get_prioridad_display()}] {self.titulo or self.descripcion[:40]}"
