from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("fisico/lesiones", views.LesionViewSet, basename="fisico-lesion")
router.register("fisico/jugadores", views.JugadorFisicoViewSet, basename="fisico-jugador")
router.register("fisico/sesiones", views.SesionTestsViewSet, basename="fisico-sesion")
router.register("fisico/valoraciones", views.ValoracionViewSet, basename="fisico-valoracion")

urlpatterns = [path("fisico/catalogo/", views.CatalogoView.as_view())] + router.urls
