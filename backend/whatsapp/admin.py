from django.contrib import admin

from .models import Ajustes, Contacto, Conversacion, Mensaje, Recibido


@admin.register(Contacto)
class ContactoAdmin(admin.ModelAdmin):
    list_display = ("jugador", "quien", "telefono", "acepta", "acepta_en", "baja_en")
    search_fields = ("jugador__nombre", "telefono")


@admin.register(Mensaje)
class MensajeAdmin(admin.ModelAdmin):
    list_display = ("creado_en", "tipo", "jugador", "telefono", "estado", "error")
    list_filter = ("estado", "tipo")
    search_fields = ("jugador__nombre", "telefono", "wamid")


@admin.register(Recibido)
class RecibidoAdmin(admin.ModelAdmin):
    list_display = ("recibido_en", "jugador", "telefono", "texto", "reenviado_en")


admin.site.register(Ajustes)


@admin.register(Conversacion)
class ConversacionAdmin(admin.ModelAdmin):
    list_display = ("clave", "persona", "persona_hasta", "leido_por")
    search_fields = ("clave",)
