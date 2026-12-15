from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import WhatsAppViewSet
from .webhook import webhook

router = DefaultRouter()
router.register("whatsapp", WhatsAppViewSet, basename="whatsapp")

# El de Meta, sin usuario: se comprueba su firma.
urlpatterns = [path("whatsapp/webhook/", webhook, name="whatsapp-webhook"), *router.urls]
