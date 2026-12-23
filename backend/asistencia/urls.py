from django.urls import path

from . import views

urlpatterns = [
    path("asistencia/", views.ResumenView.as_view()),
    path("asistencia/detalle/", views.DetalleView.as_view()),
    path("asistencia/personas/", views.PersonasView.as_view()),
    path("asistencia/persona/", views.PersonaView.as_view()),
    path("asistencia/persona/excel/", views.PersonaExcelView.as_view()),
    path("asistencia/dia/", views.DiaView.as_view()),
    path("asistencia/excel/", views.ExcelView.as_view()),
]
