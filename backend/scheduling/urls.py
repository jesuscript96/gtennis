from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views
from .festivos import FestivoViewSet
from .no_disponibles import PistaNoDisponibleViewSet

router = DefaultRouter()
router.register("semanas", views.SemanaViewSet)
router.register("ausencias-fechas", views.AusenciaJugadorViewSet, basename="ausencia-fechas")
router.register("disponibilidades", views.DisponibilidadViewSet, basename="disponibilidad")
router.register("disponibilidades-entrenador", views.DisponibilidadEntrenadorViewSet, basename="disponibilidad-entrenador")
router.register("asignaciones", views.AsignacionViewSet)
router.register("pistas-no-disponibles", PistaNoDisponibleViewSet, basename="pista-no-disponible")
router.register("festivos", FestivoViewSet, basename="festivo")

urlpatterns = router.urls + [
    path("configuracion/", views.ConfiguracionView.as_view()),
    path("ahora/", views.AhoraView.as_view()),
]
