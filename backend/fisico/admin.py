from django.contrib import admin

from . import models


@admin.register(models.Lesion)
class LesionAdmin(admin.ModelAdmin):
    list_display = ("jugador", "estado", "fecha_inicio", "fecha_alta", "zona", "lado", "tejido", "estructura")
    list_filter = ("estado", "origen", "zona", "tejido")
    search_fields = ("jugador__nombre", "estructura_otra", "nota")
    raw_id_fields = ("jugador",)


class EstructuraInline(admin.TabularInline):
    model = models.EstructuraLesion
    extra = 0


@admin.register(models.ZonaLesion)
class ZonaAdmin(admin.ModelAdmin):
    list_display = ("nombre", "codigo", "con_lado", "orden", "activa")
    inlines = [EstructuraInline]


@admin.register(models.TipoLesion)
class TipoAdmin(admin.ModelAdmin):
    list_display = ("nombre", "tejido", "orden", "activo")
    list_filter = ("tejido",)


@admin.register(models.PruebaFisica)
class PruebaAdmin(admin.ModelAdmin):
    list_display = ("nombre", "codigo", "bloque", "unidad", "por_lado", "mejor", "tipo", "orden", "activa")


class MedicionInline(admin.TabularInline):
    model = models.Medicion
    extra = 0


@admin.register(models.SesionTests)
class SesionAdmin(admin.ModelAdmin):
    list_display = ("jugador", "fecha", "fase", "nombre_autor")
    raw_id_fields = ("jugador",)
    inlines = [MedicionInline]


class ItemInline(admin.TabularInline):
    model = models.ItemMovilidad
    extra = 0


@admin.register(models.TestMovilidad)
class TestMovilidadAdmin(admin.ModelAdmin):
    list_display = ("nombre", "codigo", "peso", "orden", "activo")
    inlines = [ItemInline]


@admin.register(models.ValoracionMovilidad)
class ValoracionAdmin(admin.ModelAdmin):
    list_display = ("jugador", "fecha", "nombre_evaluador")
    raw_id_fields = ("jugador",)
