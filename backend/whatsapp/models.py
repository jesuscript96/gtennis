"""WhatsApp a las familias (15/12/2026): los informes aprobados y el calendario
de torneos, además del correo. Va por la API oficial de Meta (Cloud API).

Aquí se guarda a quién se puede escribir (`Contacto`, con su permiso), cada
mensaje que sale y hasta dónde ha llegado (`Mensaje`) y lo que contestan
(`Recibido`). Nada sale de verdad a las familias hasta que dirección pone el
modo «Activo» (`Ajustes`)."""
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
    """Un móvil de la familia (o del jugador mayor de edad). Sin `acepta` no se
    le escribe: Meta exige haber pedido permiso antes."""

    MAXIMO = 2  # como los correos de la familia

    jugador = models.ForeignKey("academy.Jugador", on_delete=models.CASCADE, related_name="contactos_whatsapp")
    telefono = models.CharField(max_length=15, db_index=True)  # «34600112233»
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
        return f"{self.jugador} · {self.quien or 'Familia'} · {bonito(self.telefono)}"

    @property
    def recibe(self):
        return self.acepta and self.baja_en is None


class Mensaje(models.Model):
    """Un mensaje de la aplicación y hasta dónde ha llegado."""

    class Tipo(models.TextChoices):
        INFORME = "INFORME", "Informe"
        CALENDARIO = "CALENDARIO", "Calendario de torneos"
        RESPUESTA = "RESPUESTA", "Respuesta automática"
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
    telefono = models.CharField(max_length=15, db_index=True)
    quien = models.CharField(max_length=40, blank=True)
    # Vacía en las respuestas: dentro de las 24 h siguientes a un mensaje de la
    # familia se puede contestar con texto libre, sin plantilla aprobada.
    plantilla = models.CharField(max_length=60, blank=True)
    idioma = models.CharField(max_length=2, default="ES")
    variables = models.JSONField(default=list, blank=True)
    texto = models.TextField(blank=True)  # tal y como se lee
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
    """Lo que contesta una familia. Se le reenvía por correo a gestion@ y a su
    head coach, como cuando responden a un correo."""

    wamid = models.CharField(max_length=200, unique=True)
    telefono = models.CharField(max_length=15, blank=True, db_index=True)
    # Quien usa nombre de usuario en WhatsApp puede llegar sin teléfono.
    usuario_meta = models.CharField(max_length=80, blank=True)
    nombre_perfil = models.CharField(max_length=80, blank=True)
    tipo = models.CharField(max_length=20)
    texto = models.TextField(blank=True)
    jugador = models.ForeignKey("academy.Jugador", on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+")
    respuesta_a = models.ForeignKey(Mensaje, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="respuestas")
    recibido_en = models.DateTimeField(default=timezone.now)
    reenviar = models.BooleanField(default=False)
    reenviado_en = models.DateTimeField(null=True, blank=True)
    reenvio_intentos = models.PositiveSmallIntegerField(default=0)

    class Meta:
        verbose_name = "Respuesta por WhatsApp"
        verbose_name_plural = "Respuestas por WhatsApp"
        ordering = ["-recibido_en", "-pk"]

    def __str__(self):
        return f"{bonito(self.telefono)}: {self.texto[:40]}"
