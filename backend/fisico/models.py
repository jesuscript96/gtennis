"""Lesiones, tests físicos y movilidad de Alto rendimiento (17/12/2026).

Va aparte de los informes de rendimiento (`evaluaciones`): de momento es un
informe interno del equipo físico. Cuando esté probado y Sergio lo dé por
bueno se verá si se junta con el informe que va a las familias.

- Una lesión es un episodio (de cuándo a cuándo y qué es); las faltas con
  motivo «Lesión» del cuadrante cuelgan de ella (`AusenciaJugador.lesion`).
  El entrenador apunta la falta; el fisio la especifica.
- Los catálogos (zonas y estructuras de lesión, tests de movilidad y sus
  pesos, pruebas físicas) están en la base de datos y se cargan desde los
  Excel que corrige el fisio (`cargar_catalogo_fisico`), sin tocar código.
"""
from django.conf import settings
from django.db import models
from django.utils import timezone


class Tejido(models.TextChoices):
    MUSCULO = "MUSCULO", "Músculo"
    TENDON = "TENDON", "Tendón"
    ARTICULACION = "ARTICULACION", "Articulación"
    HUESO = "HUESO", "Hueso"
    OTRO = "OTRO", "Otro"


class ZonaLesion(models.Model):
    """Primer paso al especificar una lesión: dónde (rodilla, muñeca…)."""

    codigo = models.SlugField(max_length=40, unique=True)
    nombre = models.CharField(max_length=80)
    # Rodilla o muñeca tienen lado; la zona lumbar, no.
    con_lado = models.BooleanField(default=True)
    orden = models.PositiveSmallIntegerField(default=0)
    activa = models.BooleanField(default=True)

    class Meta:
        ordering = ["orden", "nombre"]
        verbose_name = "zona de lesión"
        verbose_name_plural = "zonas de lesión"

    def __str__(self):
        return self.nombre


class EstructuraLesion(models.Model):
    """Tercer paso: qué estructura concreta (ligamento cruzado anterior,
    tendón rotuliano…) dentro de una zona y un tejido. Si el fisio la quita
    del Excel no se borra (hay lesiones que la usan): se desactiva."""

    zona = models.ForeignKey(ZonaLesion, on_delete=models.CASCADE, related_name="estructuras")
    tejido = models.CharField(max_length=14, choices=Tejido.choices)
    nombre = models.CharField(max_length=120)
    orden = models.PositiveSmallIntegerField(default=0)
    activa = models.BooleanField(default=True)

    class Meta:
        ordering = ["zona__orden", "tejido", "orden", "nombre"]
        constraints = [models.UniqueConstraint(fields=["zona", "tejido", "nombre"], name="estructura_lesion_unica")]
        verbose_name = "estructura de lesión"
        verbose_name_plural = "estructuras de lesión"

    def __str__(self):
        return f"{self.zona} · {self.get_tejido_display()} · {self.nombre}"


class TipoLesion(models.Model):
    """Qué le pasa (opcional): contractura, esguince leve, fractura por estrés…
    Depende del tejido."""

    tejido = models.CharField(max_length=14, choices=Tejido.choices)
    nombre = models.CharField(max_length=80)
    orden = models.PositiveSmallIntegerField(default=0)
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ["tejido", "orden", "nombre"]
        constraints = [models.UniqueConstraint(fields=["tejido", "nombre"], name="tipo_lesion_unico")]
        verbose_name = "tipo de lesión"
        verbose_name_plural = "tipos de lesión"

    def __str__(self):
        return f"{self.get_tejido_display()} · {self.nombre}"


class Lesion(models.Model):
    """Un episodio de lesión de un jugador.

    Empieza «por especificar» cuando un entrenador apunta una falta por lesión
    (o la abre a mano el equipo físico) y el fisio la especifica. Acaba el día
    que el jugador vuelve a entrenar (`fecha_alta`): lo dice el entrenador o
    el fisio, o la falta con «Ha vuelto». Mientras está abierta, las faltas por
    lesión del jugador se suman a esta sin volver a avisar.
    """

    class Estado(models.TextChoices):
        POR_ESPECIFICAR = "POR_ESPECIFICAR", "Por especificar"
        ESPECIFICADA = "ESPECIFICADA", "Especificada"

    class Lado(models.TextChoices):
        IZQUIERDO = "I", "Izquierdo"
        DERECHO = "D", "Derecho"
        AMBOS = "A", "Ambos"

    class Mecanismo(models.TextChoices):
        # Siguiendo la forma de aparición del consenso del COI y su extensión
        # para el tenis, dicho en llano.
        DE_GOLPE = "DE_GOLPE", "De golpe (un gesto, una torcedura, un golpe)"
        SOBRE_CARGADA = "SOBRE_CARGADA", "De golpe, en algo que ya venía molestando"
        POCO_A_POCO = "POCO_A_POCO", "Poco a poco (sobrecarga)"
        NO_CLARO = "NO_CLARO", "No está claro"

    class Donde(models.TextChoices):
        TENIS = "TENIS", "Entrenando tenis"
        FISICO = "FISICO", "En preparación física"
        PARTIDO = "PARTIDO", "En un partido o torneo"
        FUERA = "FUERA", "Fuera de la academia"

    class Origen(models.TextChoices):
        FALTA = "FALTA", "Falta por lesión"
        A_MANO = "A_MANO", "Abierta por el equipo físico"
        HISTORICO = "HISTORICO", "Faltas anteriores agrupadas"

    jugador = models.ForeignKey("academy.Jugador", on_delete=models.CASCADE, related_name="lesiones")
    estado = models.CharField(max_length=16, choices=Estado.choices, default=Estado.POR_ESPECIFICAR)
    origen = models.CharField(max_length=10, choices=Origen.choices, default=Origen.FALTA)
    fecha_inicio = models.DateField(default=timezone.localdate)
    # Primer día que vuelve a entrenar. Vacía = sigue lesionado.
    fecha_alta = models.DateField(null=True, blank=True)

    zona = models.ForeignKey(ZonaLesion, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    lado = models.CharField(max_length=1, choices=Lado.choices, blank=True)
    tejido = models.CharField(max_length=14, choices=Tejido.choices, blank=True)
    estructura = models.ForeignKey(EstructuraLesion, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    # «Otra»: lo que no está en la lista, escrito por el fisio.
    estructura_otra = models.CharField(max_length=120, blank=True)
    tipo = models.ForeignKey(TipoLesion, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    mecanismo = models.CharField(max_length=14, choices=Mecanismo.choices, blank=True)
    donde = models.CharField(max_length=8, choices=Donde.choices, blank=True)
    # Lo confirma el fisio; la app solo lo sugiere (misma zona y lado poco después).
    recaida = models.BooleanField(default=False)
    nota = models.TextField(blank=True)

    creada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    especificada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                         blank=True, related_name="+")
    especificada_en = models.DateTimeField(null=True, blank=True)
    alta_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name="+")
    creada = models.DateTimeField(auto_now_add=True)
    actualizada = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-fecha_inicio", "-id"]
        verbose_name = "lesión"
        verbose_name_plural = "lesiones"

    def __str__(self):
        return f"{self.jugador} · {self.descripcion() or 'por especificar'} · {self.fecha_inicio:%d/%m/%Y}"

    @property
    def abierta(self):
        return self.fecha_alta is None

    def descripcion(self):
        """«Rodilla derecha · Tendón rotuliano» (lo que se sabe)."""
        partes = []
        if self.zona_id:
            zona = self.zona.nombre
            if self.lado == self.Lado.AMBOS:
                zona += " (las dos)"
            elif self.lado:
                zona += " " + ("izquierda" if self.lado == self.Lado.IZQUIERDO else "derecha")
            partes.append(zona)
        que = self.estructura.nombre if self.estructura_id else self.estructura_otra
        if que:
            partes.append(que)
        elif self.tejido:
            partes.append(self.get_tejido_display())
        if self.tipo_id:
            partes.append(self.tipo.nombre.lower())
        return " · ".join(partes)


# --- Tests físicos (los de la hoja de Josep) ------------------------------

class PruebaFisica(models.Model):
    """Un test objetivo: peso muerto, CMJ, T test, VAM, peso…"""

    class Bloque(models.TextChoices):
        FUERZA = "FUERZA", "Fuerza"
        SALTO = "SALTO", "Saltos"
        AGILIDAD = "AGILIDAD", "Agilidad"
        RESISTENCIA = "RESISTENCIA", "Resistencia"
        COMPOSICION = "COMPOSICION", "Composición corporal"
        OTRA = "OTRA", "Otras"

    class Mejor(models.TextChoices):
        MAS = "MAS", "Más es mejor"
        MENOS = "MENOS", "Menos es mejor"
        NEUTRO = "", "Ni mejor ni peor"

    class Tipo(models.TextChoices):
        VALOR = "VALOR", "Un número"
        # Carrera incremental: se apuntan la velocidad de salida y el tiempo
        # aguantado, y la app calcula la velocidad final (VAM).
        VAM = "VAM", "Carrera incremental"

    codigo = models.SlugField(max_length=40, unique=True)
    nombre = models.CharField(max_length=80)
    bloque = models.CharField(max_length=12, choices=Bloque.choices, default=Bloque.OTRA)
    unidad = models.CharField(max_length=12, blank=True)
    por_lado = models.BooleanField(default=False)
    mejor = models.CharField(max_length=5, choices=Mejor.choices, default=Mejor.MAS, blank=True)
    tipo = models.CharField(max_length=6, choices=Tipo.choices, default=Tipo.VALOR)
    # VAM: {"inicio": 10, "incremento": 1, "etapa_s": 60} (sale a 10 km/h y
    # sube 1 cada minuto; la salida se puede cambiar al apuntarla).
    ajustes = models.JSONField(default=dict, blank=True)
    ayuda = models.CharField(max_length=200, blank=True)
    orden = models.PositiveSmallIntegerField(default=0)
    activa = models.BooleanField(default=True)

    class Meta:
        ordering = ["orden", "nombre"]
        verbose_name = "prueba física"
        verbose_name_plural = "pruebas físicas"

    def __str__(self):
        return self.nombre


class SesionTests(models.Model):
    """Los tests de un jugador en un día (como una columna de la hoja de Josep)."""

    class Fase(models.TextChoices):
        PRETEMPORADA = "PRETEMPORADA", "Pretemporada"
        COMPETICION = "COMPETICION", "Temporada de competición"

    jugador = models.ForeignKey("academy.Jugador", on_delete=models.CASCADE, related_name="sesiones_tests")
    fecha = models.DateField(default=timezone.localdate)
    # La fuerza sube en pretemporada y no importa que baje en competición: el
    # informe lo dice para que nadie se asuste.
    fase = models.CharField(max_length=12, choices=Fase.choices, blank=True)
    notas = models.TextField(blank=True)
    hecha_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name="+")
    nombre_autor = models.CharField(max_length=120, blank=True)
    creada = models.DateTimeField(auto_now_add=True)
    actualizada = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["jugador", "-fecha"]
        constraints = [models.UniqueConstraint(fields=["jugador", "fecha"], name="sesion_tests_unica")]
        verbose_name = "sesión de tests"
        verbose_name_plural = "sesiones de tests"

    def __str__(self):
        return f"{self.jugador} · tests {self.fecha:%d/%m/%Y}"


class Medicion(models.Model):
    class Lado(models.TextChoices):
        UNICO = "", "—"
        IZQUIERDO = "I", "Izquierdo"
        DERECHO = "D", "Derecho"

    sesion = models.ForeignKey(SesionTests, on_delete=models.CASCADE, related_name="mediciones")
    prueba = models.ForeignKey(PruebaFisica, on_delete=models.PROTECT, related_name="mediciones")
    lado = models.CharField(max_length=1, choices=Lado.choices, blank=True, default="")
    valor = models.DecimalField(max_digits=8, decimal_places=2)
    # VAM: {"velocidad_inicial": 8, "tiempo_s": 631}.
    datos = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["sesion", "prueba", "lado"], name="medicion_unica")]
        verbose_name = "medición"
        verbose_name_plural = "mediciones"


# --- Movilidad (el fisio) ---------------------------------------------------

class TestMovilidad(models.Model):
    """Un test de movilidad (sentadilla con brazos arriba…). Su nota sobre 10
    sale de lo que se marca en sus ítems y de sus pesos (`calculo.py`)."""

    codigo = models.SlugField(max_length=40, unique=True)
    nombre = models.CharField(max_length=100)
    descripcion = models.TextField(blank=True)
    # Peso del test en la nota global de movilidad.
    peso = models.PositiveSmallIntegerField(default=1)
    orden = models.PositiveSmallIntegerField(default=0)
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ["orden", "nombre"]
        verbose_name = "test de movilidad"
        verbose_name_plural = "tests de movilidad"

    def __str__(self):
        return self.nombre


class ItemMovilidad(models.Model):
    """Lo que se mira en un test («la rodilla se va hacia dentro»), con su
    peso del 1 al 3 y si se marca en cada lado."""

    test = models.ForeignKey(TestMovilidad, on_delete=models.CASCADE, related_name="items")
    codigo = models.SlugField(max_length=40)
    texto = models.CharField(max_length=160)
    peso = models.PositiveSmallIntegerField(default=1)
    por_lado = models.BooleanField(default=False)
    orden = models.PositiveSmallIntegerField(default=0)
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ["test__orden", "orden", "id"]
        constraints = [models.UniqueConstraint(fields=["test", "codigo"], name="item_movilidad_unico")]
        verbose_name = "ítem de movilidad"
        verbose_name_plural = "ítems de movilidad"

    def __str__(self):
        return f"{self.test} · {self.texto}"


class ValoracionMovilidad(models.Model):
    """Los tests de movilidad de un jugador en un día.

    Se guardan las marcas, no las notas: si el fisio cambia los pesos, las
    notas de todas las valoraciones (también las de antes) se recalculan y
    siguen siendo comparables.
    `marcas` = {"sentadilla": {"valgo": {"I": 1, "D": 2}, "tronco": 0, …}, …}
    (0 = no, 1 = leve, 2 = marcado). Un test que no aparece no se hizo.
    """

    jugador = models.ForeignKey("academy.Jugador", on_delete=models.CASCADE, related_name="valoraciones_movilidad")
    fecha = models.DateField(default=timezone.localdate)
    marcas = models.JSONField(default=dict, blank=True)
    # {"sentadilla": "Le cuesta por el tobillo derecho"}.
    notas = models.JSONField(default=dict, blank=True)
    observaciones = models.TextField(blank=True)
    evaluador = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name="+")
    nombre_evaluador = models.CharField(max_length=120, blank=True)
    creada = models.DateTimeField(auto_now_add=True)
    actualizada = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["jugador", "-fecha", "-id"]
        verbose_name = "valoración de movilidad"
        verbose_name_plural = "valoraciones de movilidad"

    def __str__(self):
        return f"{self.jugador} · movilidad {self.fecha:%d/%m/%Y}"
