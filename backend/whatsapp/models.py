"""WhatsApp a las familias (15/12/2026): los informes aprobados y el calendario
de torneos, además del correo. Va por la API oficial de Meta (Cloud API).

Y la conversación de cada tarde con los entrenadores, sobre quién falta al día
siguiente (`Parte`, ver `partes.py`).

Aquí se guarda a quién se puede escribir (`Contacto` y `ContactoEntrenador`, con
su permiso), cada mensaje que sale y hasta dónde ha llegado (`Mensaje`) y lo que
contestan (`Recibido`). Nada sale de verdad hasta que dirección pone el modo
«Activo» (`Ajustes`)."""
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from .telefonos import bonito


class Ajustes(models.Model):
    """Una sola fila."""

    class Modo(models.TextChoices):
        SIMULACION = "SIMULACION", "Simulación"
        PRUEBA = "PRUEBA", "Solo teléfonos de prueba"
        ACTIVO = "ACTIVO", "Activo"

    modo = models.CharField(max_length=10, choices=Modo.choices, default=Modo.SIMULACION)
    telefonos_prueba = models.JSONField(default=list, blank=True)
    # Qué les llega a las familias. De momento, solo los calendarios (16/12/2026).
    envia_calendarios = models.BooleanField(default=True)
    envia_informes = models.BooleanField(default=False)
    # La pregunta de cada tarde a los entrenadores: apagada hasta que dirección
    # la encienda. Sale estos minutos antes del cierre de cada día (19:00; el
    # viernes, 16:30 para el sábado), para que dé tiempo a contestar.
    parte_activo = models.BooleanField(default=False)
    parte_antelacion = models.PositiveSmallIntegerField(default=90)
    # La IA contesta a familias, jugadores y gente de fuera (`asistente.py`).
    # Apagado, solo a los teléfonos de prueba.
    asistente_activo = models.BooleanField(default=False, db_default=False)
    cambiado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                     blank=True, related_name="+")
    cambiado_en = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Ajustes de WhatsApp"
        verbose_name_plural = "Ajustes de WhatsApp"

    def __str__(self):
        return f"WhatsApp: {self.get_modo_display()}"

    @classmethod
    def actuales(cls):
        return cls.objects.order_by("pk").first() or cls()


class Contacto(models.Model):
    """Un móvil de los padres o del propio jugador (`de`, 18/12/2026). Sin
    `acepta` no se le escribe: Meta exige haber pedido permiso antes. A cuál va
    cada cosa se elige en la ficha del jugador (`academy.envios`)."""

    class De(models.TextChoices):
        PADRES = "PADRES", "De los padres"
        JUGADOR = "JUGADOR", "Del jugador"

    MAXIMO = {De.PADRES: 2, De.JUGADOR: 1}  # como los correos de la ficha

    jugador = models.ForeignKey("academy.Jugador", on_delete=models.CASCADE, related_name="contactos_whatsapp")
    telefono = models.CharField(max_length=15, db_index=True)  # «34600112233»
    de = models.CharField(max_length=8, choices=De.choices, default=De.PADRES, db_default=De.PADRES)
    quien = models.CharField(max_length=40, blank=True)
    acepta = models.BooleanField(default=False)
    acepta_en = models.DateTimeField(null=True, blank=True)
    anotado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                    blank=True, related_name="+")
    # Ha contestado BAJA: no se le escribe aunque siga marcado que acepta.
    baja_en = models.DateTimeField(null=True, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "WhatsApp de una familia"
        verbose_name_plural = "WhatsApp de las familias"
        ordering = ["jugador__nombre", "pk"]
        constraints = [models.UniqueConstraint(fields=["jugador", "telefono"], name="whatsapp_contacto_unico")]

    def __str__(self):
        return f"{self.jugador} · {self.nombre} · {bonito(self.telefono)}"

    @property
    def nombre(self):
        return self.quien or ("Jugador" if self.de == self.De.JUGADOR else "Familia")

    @property
    def recibe(self):
        return self.acepta and self.baja_en is None


class ContactoEntrenador(models.Model):
    """El móvil de un entrenador y su permiso para preguntarle por las faltas."""

    entrenador = models.OneToOneField("academy.Entrenador", on_delete=models.CASCADE, related_name="whatsapp")
    telefono = models.CharField(max_length=15, unique=True)
    acepta = models.BooleanField(default=False)
    acepta_en = models.DateTimeField(null=True, blank=True)
    anotado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                    blank=True, related_name="+")
    baja_en = models.DateTimeField(null=True, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "WhatsApp de un entrenador"
        verbose_name_plural = "WhatsApp de los entrenadores"
        ordering = ["entrenador__nombre"]

    def __str__(self):
        return f"{self.entrenador} · {bonito(self.telefono)}"

    @property
    def recibe(self):
        return self.acepta and self.baja_en is None


class TorneoUTR(models.Model):
    """Un torneo UTR que organiza G Tennis (23/12/2026), con los responsables a
    los que se avisa: [{"nombre", "telefono"}]. Nada que ver con `torneos`."""

    fecha = models.DateField(unique=True)
    responsables = models.JSONField(default=list, blank=True)

    class Meta:
        verbose_name = "Torneo UTR"
        verbose_name_plural = "Torneos UTR"
        ordering = ["fecha"]

    def __str__(self):
        return f"Torneo UTR del {self.fecha:%d/%m/%Y}"


class InscritoUTR(models.Model):
    """Quien se ha apuntado en UTR. Por este móvil se le reconoce cuando escribe.
    El grupo, la hora y la pista de su primer partido llegan tras el cierre."""

    torneo = models.ForeignKey(TorneoUTR, on_delete=models.CASCADE, related_name="inscritos")
    nombre = models.CharField(max_length=80)
    telefono = models.CharField(max_length=15, db_index=True)
    idioma = models.CharField(max_length=2, default="ES")
    grupo = models.CharField(max_length=10, blank=True)
    hora = models.TimeField(null=True, blank=True)
    pista = models.CharField(max_length=20, blank=True)
    baja_en = models.DateTimeField(null=True, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Inscrito en un torneo UTR"
        verbose_name_plural = "Inscritos en los torneos UTR"
        ordering = ["torneo", "pk"]
        constraints = [models.UniqueConstraint(fields=["torneo", "nombre"], name="whatsapp_inscrito_utr_unico")]

    def __str__(self):
        return f"{self.nombre} · {self.torneo.fecha:%d/%m/%Y}"


class NoPresentado(models.Model):
    """Ha confirmado que no va a jugar ese partido: el rival gana por W.O."""

    ausente = models.ForeignKey(InscritoUTR, on_delete=models.CASCADE, related_name="+")
    rival = models.ForeignKey(InscritoUTR, on_delete=models.CASCADE, related_name="+")
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Partido UTR sin presentarse"
        verbose_name_plural = "Partidos UTR sin presentarse"
        constraints = [models.UniqueConstraint(fields=["ausente", "rival"], name="whatsapp_no_presentado_unico")]

    def __str__(self):
        return f"{self.ausente.nombre} no juega contra {self.rival.nombre}"


class Parte(models.Model):
    """La conversación con un entrenador sobre quién falta un día. Las faltas
    se guardan donde siempre (`AusenciaJugador`); aquí, por dónde va la charla."""

    class Paso(models.TextChoices):
        CONFIRMAR = "CONFIRMAR", "¿Son correctas las faltas apuntadas?"
        RESTO = "RESTO", "¿Vienen los demás?"
        DIME = "DIME", "Esperando a que diga quién"
        RATO = "RATO", "Esperando a que diga cuánto rato"
        GUARDAR = "GUARDAR", "Esperando su «sí» para guardar"
        HECHO = "HECHO", "Contestado"

    entrenador = models.ForeignKey("academy.Entrenador", on_delete=models.CASCADE, related_name="partes_whatsapp")
    fecha = models.DateField()
    paso = models.CharField(max_length=10, choices=Paso.choices, default=Paso.RESTO)
    # Sube con cada pregunta: los botones de una anterior ya no valen.
    vuelta = models.PositiveIntegerField(default=0)
    # Lo que ha dicho y aún no ha confirmado: {"cambios": [...], "resto": bool}.
    propuesta = models.JSONField(default=dict, blank=True)
    guardado = models.JSONField(default=list, blank=True)  # los cambios que ya dijo que sí
    # Cuándo le preguntó la aplicación. Vacío si ha escrito él por su cuenta.
    preguntado_en = models.DateTimeField(null=True, blank=True)
    contestado_en = models.DateTimeField(null=True, blank=True)
    cerrado_en = models.DateTimeField(null=True, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)
    # Desde la pantalla, haciendo de entrenador: ni sale nada ni se apunta ninguna falta.
    ensayo = models.BooleanField(default=False)
    ensayado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True,
                                     related_name="+")

    class Meta:
        verbose_name = "Parte de faltas por WhatsApp"
        verbose_name_plural = "Partes de faltas por WhatsApp"
        ordering = ["-fecha", "entrenador__nombre"]
        constraints = [models.UniqueConstraint(fields=["entrenador", "fecha"], condition=models.Q(ensayo=False),
                                               name="whatsapp_un_parte_por_dia")]

    def __str__(self):
        return f"{self.entrenador} · {self.fecha:%d/%m/%Y} · {self.get_paso_display()}"


class Mensaje(models.Model):
    """Un mensaje de la aplicación y hasta dónde ha llegado."""

    class Tipo(models.TextChoices):
        INFORME = "INFORME", "Informe"
        CALENDARIO = "CALENDARIO", "Calendario de torneos"
        PARTE = "PARTE", "Faltas de un entrenador"
        UTR = "UTR", "Torneo UTR"
        RESPUESTA = "RESPUESTA", "Respuesta automática"
        ASISTENTE = "ASISTENTE", "Asistente"
        MANUAL = "MANUAL", "Escrito a mano"
        PRUEBA = "PRUEBA", "Prueba"

    class Estado(models.TextChoices):
        PENDIENTE = "PENDIENTE", "En cola"
        ENVIANDO = "ENVIANDO", "Saliendo"
        ENVIADO = "ENVIADO", "Enviado"
        ENTREGADO = "ENTREGADO", "Entregado"
        LEIDO = "LEIDO", "Leído"
        FALLIDO = "FALLIDO", "No ha llegado"
        SIMULADO = "SIMULADO", "Simulado"
        ANULADO = "ANULADO", "Anulado"

    tipo = models.CharField(max_length=12, choices=Tipo.choices)
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.PENDIENTE, db_index=True)
    jugador = models.ForeignKey("academy.Jugador", on_delete=models.CASCADE, null=True, blank=True,
                                related_name="mensajes_whatsapp")
    parte = models.ForeignKey(Parte, on_delete=models.CASCADE, null=True, blank=True, related_name="mensajes")
    telefono = models.CharField(max_length=15, blank=True, db_index=True)
    quien = models.CharField(max_length=40, blank=True)
    # Vacía en las respuestas: dentro de las 24 h siguientes a un mensaje de la
    # familia se puede contestar con texto libre, sin plantilla aprobada.
    plantilla = models.CharField(max_length=60, blank=True)
    idioma = models.CharField(max_length=2, default="ES")
    variables = models.JSONField(default=list, blank=True)
    texto = models.TextField(blank=True)  # tal y como se lee
    # Lo que se puede tocar debajo: {"botones": [{id, titulo}]} (hasta tres) o
    # {"lista": [{id, titulo, detalle}], "abrir": "Elegir"} (hasta diez).
    opciones = models.JSONField(default=dict, blank=True)
    # El PDF se hace al salir, de aquí:
    informe = models.ForeignKey("evaluaciones.Informe", on_delete=models.CASCADE, null=True, blank=True,
                                related_name="mensajes_whatsapp")
    correo_torneos = models.ForeignKey("torneos.CorreoTorneos", on_delete=models.CASCADE, null=True, blank=True,
                                       related_name="mensajes_whatsapp")

    salir_desde = models.DateTimeField(default=timezone.now)
    intentos = models.PositiveSmallIntegerField(default=0)
    # Identificador de Meta: con él llegan después «entregado» y «leído».
    wamid = models.CharField(max_length=200, null=True, blank=True, unique=True)
    error = models.CharField(max_length=300, blank=True)
    codigo_error = models.CharField(max_length=20, blank=True)
    categoria = models.CharField(max_length=30, blank=True)  # la tarifa que aplica Meta: «utility», «service»…
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                   blank=True, related_name="+")
    creado_en = models.DateTimeField(auto_now_add=True)
    cogido_en = models.DateTimeField(null=True, blank=True)
    enviado_en = models.DateTimeField(null=True, blank=True)
    entregado_en = models.DateTimeField(null=True, blank=True)
    leido_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Mensaje de WhatsApp"
        verbose_name_plural = "Mensajes de WhatsApp"
        ordering = ["-creado_en", "-pk"]
        indexes = [models.Index(fields=["estado", "salir_desde"], name="whatsapp_cola")]

    def __str__(self):
        return f"{self.get_tipo_display()} · {bonito(self.telefono)} · {self.get_estado_display()}"


class Recibido(models.Model):
    """Lo que contesta una familia —se le reenvía por correo a gestion@ y a su
    head coach, como cuando responden a un correo— o un entrenador, que lo
    atiende la conversación del día (`partes.py`)."""

    wamid = models.CharField(max_length=200, unique=True)
    telefono = models.CharField(max_length=15, blank=True, db_index=True)
    # Quien usa nombre de usuario en WhatsApp puede llegar sin teléfono.
    usuario_meta = models.CharField(max_length=80, blank=True)
    nombre_perfil = models.CharField(max_length=80, blank=True)
    tipo = models.CharField(max_length=20)
    texto = models.TextField(blank=True)
    # Una nota de voz: su identificador en Meta, y si ya está pasada a texto
    # (entonces `texto` es lo que dice; el audio no se guarda).
    adjunto = models.CharField(max_length=100, blank=True)
    transcrito = models.BooleanField(default=False)
    jugador = models.ForeignKey("academy.Jugador", on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+")
    entrenador = models.ForeignKey("academy.Entrenador", on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    parte = models.ForeignKey(Parte, on_delete=models.CASCADE, null=True, blank=True, related_name="recibidos")
    boton = models.CharField(max_length=200, blank=True)  # el identificador del que ha tocado
    respuesta_a = models.ForeignKey(Mensaje, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="respuestas")
    recibido_en = models.DateTimeField(default=timezone.now)
    # Lo que aún no ha contestado el asistente.
    atender = models.BooleanField(default=False)
    # Contestado por el asistente sin que haga falta nadie y, si hace falta,
    # qué tiene que saber o hacer el equipo.
    atendido = models.BooleanField(default=False, db_default=False)
    nota = models.CharField(max_length=300, blank=True, default="", db_default="")
    atender_intentos = models.PositiveSmallIntegerField(default=0)
    reenviar = models.BooleanField(default=False)
    reenviado_en = models.DateTimeField(null=True, blank=True)
    reenvio_intentos = models.PositiveSmallIntegerField(default=0)

    class Meta:
        indexes = [models.Index(fields=["atender"], name="whatsapp_por_atender", condition=models.Q(atender=True))]
        verbose_name = "Respuesta por WhatsApp"
        verbose_name_plural = "Respuestas por WhatsApp"
        ordering = ["-recibido_en", "-pk"]

    def __str__(self):
        return f"{bonito(self.telefono)}: {self.texto[:40]}"


class Conversacion(models.Model):
    """Un chat, para seguirlo desde la pantalla (23/12/2026): hasta dónde se ha
    leído y si lo lleva una persona. Los mensajes son los de siempre (`Mensaje`
    y `Recibido`), por su teléfono. Ver `conversaciones.py`."""

    PARADA = timedelta(hours=24)

    # El teléfono o, de quien escribe sin enseñarlo, su identificador en Meta.
    clave = models.CharField(max_length=80, unique=True)
    leido_hasta = models.BigIntegerField(default=0)  # el último `Recibido` que alguien ha visto
    leido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                  blank=True, related_name="+")
    # Mientras la lleva una persona, el asistente se calla. Caduca sola: si a
    # alguien se le olvida, las faltas de un entrenador no se quedan sin apuntar.
    persona_hasta = models.DateTimeField(null=True, blank=True)
    persona = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                blank=True, related_name="+")

    class Meta:
        verbose_name = "Conversación de WhatsApp"
        verbose_name_plural = "Conversaciones de WhatsApp"

    def __str__(self):
        return bonito(self.clave) if self.clave.isdigit() else self.clave

    @property
    def telefono(self):
        return self.clave if self.clave.isdigit() else ""

    @property
    def la_lleva_una_persona(self):
        return self.persona_hasta is not None and self.persona_hasta > timezone.now()

    @classmethod
    def con_persona(cls, telefono):
        return bool(telefono) and cls.objects.filter(clave=telefono, persona_hasta__gt=timezone.now()).exists()

    @classmethod
    def vuelve_el_asistente(cls, telefono):
        cls.objects.filter(clave=telefono).update(persona_hasta=None, persona=None)
