"""Alto rendimiento y Competición de tardes por separado (10/12/2026): cada
evaluación dice su circuito y el panel de Informes dice dónde acaban los
validados."""

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from academy.models import Escuela, Jugador
from users.models import User

from .models import Evaluacion

RUTA_AR = "CLUB › Alto rendimiento › 26/27"
RUTA_CT = "CLUB › Competicion tardes › 26/27"


@override_settings(DRIVE_AR_RUTA=RUTA_AR, DRIVE_CT_RUTA=RUTA_CT, GOOGLE_SERVICE_ACCOUNT_JSON="", DRIVE_CT_USUARIO="")
class CircuitosTests(TestCase):
    def setUp(self):
        self.dir = User.objects.create_user(username="dir", password="x", role=User.Role.SUPERADMIN)
        ar, _ = Escuela.objects.get_or_create(nombre="Alto Rendimiento")
        tardes = Escuela.objects.create(nombre="Competición tardes (prueba)", solo_informes=True)
        self.ana = Jugador.objects.create(nombre="Ana AR", escuela=ar)
        self.tito = Jugador.objects.create(nombre="Tito Tardes", escuela=tardes, activo=False)
        for j in (self.ana, self.tito):
            Evaluacion.objects.create(jugador=j, evaluador=self.dir, nombre_evaluador="Dir")
        self.api = APIClient()
        self.api.force_authenticate(self.dir)

    def test_cada_evaluacion_dice_su_circuito(self):
        r = self.api.get("/api/evaluaciones/")
        self.assertEqual(r.status_code, 200)
        circuito = {e["jugador_nombre"]: e["circuito"] for e in r.json()}
        self.assertEqual(circuito["Ana AR"], "alto_rendimiento")
        self.assertEqual(circuito["Tito Tardes"], "tardes")

    def test_el_panel_dice_donde_se_guardan_los_validados(self):
        r = self.api.get("/api/informes/panel/")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertTrue(d["ve_alto_rendimiento"])
        self.assertFalse(d["drive"]["activo"])
        self.assertEqual(d["drive"]["rutas"]["alto_rendimiento"]["validados"], f"{RUTA_AR} › Validados")
        self.assertEqual(d["drive"]["rutas"]["tardes"]["pendientes"], f"{RUTA_CT} › Por validar")
