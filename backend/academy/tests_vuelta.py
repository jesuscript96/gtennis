"""Quien se va y vuelve: baja y fecha de vuelta (30/12/2026)."""
from datetime import date, timedelta

from django.test import TestCase
from rest_framework.test import APIClient

from academy.models import Jugador, q_sin_baja
from users.models import User

BAJA, VUELTA = date(2026, 12, 21), date(2027, 1, 11)


class VueltaTests(TestCase):
    def setUp(self):
        self.api = APIClient()
        self.api.force_authenticate(User.objects.create_user(
            username="dir", password="x", role=User.Role.SUPERADMIN))
        self.j = Jugador.objects.create(nombre="Jaehun", fecha_alta=date(2026, 11, 20))

    def guarda(self, **datos):
        r = self.api.patch(f"/api/jugadores/{self.j.id}/", datos, format="json")
        self.j.refresh_from_db()
        return r

    def test_no_entrena_mientras_esta_fuera_y_si_al_volver(self):
        self.assertEqual(self.guarda(fecha_baja=BAJA, fecha_vuelta=VUELTA).status_code, 200)
        for dia, entrena in ((date(2026, 11, 19), False), (BAJA, True), (BAJA + timedelta(days=1), False),
                             (VUELTA - timedelta(days=1), False), (VUELTA, True), (date(2027, 6, 1), True)):
            with self.subTest(dia=dia):
                self.assertEqual(self.j.en_alta(dia), entrena)
                if dia >= BAJA:
                    self.assertEqual(Jugador.objects.filter(pk=self.j.pk).filter(q_sin_baja(dia)).exists(), entrena)
                    self.assertTrue(Jugador.objects.filter(pk=self.j.pk).filter(q_sin_baja(dia, volveran=True)).exists())

    def test_el_motor_no_le_cuenta_hasta_que_vuelve(self):
        from datetime import time

        from academy.models import HorarioJugador, Turno
        from engine.service import quien_viene
        from scheduling.models import Semana

        m1 = Turno.objects.get_or_create(codigo="M1", defaults={
            "nombre": "M1", "bloque": "MANANA", "hora_inicio": time(8, 30), "hora_fin": time(10, 0)})[0]
        for d in range(5):
            HorarioJugador.objects.create(jugador=self.j, dia=d, entrena_manana=True,
                                          entrena_tarde=False, turno_manana=m1)
        self.guarda(fecha_baja=BAJA, fecha_vuelta=VUELTA)
        self.assertIn(self.j.id, quien_viene(Semana(fecha_inicio=BAJA), 0))
        self.assertNotIn(self.j.id, quien_viene(Semana(fecha_inicio=BAJA), 1))
        self.assertIn(self.j.id, quien_viene(Semana(fecha_inicio=VUELTA), 0))

    def test_sin_vuelta_sigue_de_baja(self):
        self.guarda(fecha_baja=BAJA)
        self.assertFalse(self.j.en_alta(VUELTA))
        self.assertFalse(Jugador.objects.filter(pk=self.j.pk).filter(q_sin_baja(VUELTA, volveran=True)).exists())

    def test_fechas_en_orden(self):
        self.assertIn("fecha_vuelta", self.guarda(fecha_vuelta=VUELTA).json())
        self.assertIn("fecha_vuelta", self.guarda(fecha_baja=BAJA, fecha_vuelta=BAJA).json())
        # Poner la vuelta en «Fecha de alta» dejaba al jugador fuera siempre.
        self.assertIn("fecha_alta", self.guarda(fecha_baja=BAJA, fecha_alta=VUELTA).json())

    def test_otra_baja_despues_de_volver_quita_la_vuelta_de_antes(self):
        self.guarda(fecha_baja=BAJA, fecha_vuelta=VUELTA)
        otra = date(2027, 3, 1)
        self.assertEqual(self.guarda(fecha_baja=otra, fecha_vuelta=VUELTA).status_code, 200)
        self.assertIsNone(self.j.fecha_vuelta)
        self.assertFalse(self.j.en_alta(otra + timedelta(days=1)))

    def test_borrar_la_baja_borra_la_vuelta(self):
        self.guarda(fecha_baja=BAJA, fecha_vuelta=VUELTA)
        self.assertEqual(self.guarda(fecha_baja=None, fecha_vuelta=VUELTA).status_code, 200)
        self.assertIsNone(self.j.fecha_vuelta)
        self.assertTrue(self.j.en_alta(BAJA + timedelta(days=5)))

    def test_en_grupos_sigue_saliendo_con_su_vuelta(self):
        hoy = date.today()
        self.guarda(fecha_baja=hoy - timedelta(days=3), fecha_vuelta=hoy + timedelta(days=9))
        r = self.api.get("/api/grupos/").json()
        fila = next(f for f in r["sin_grupo"] if f["id"] == self.j.id)
        self.assertEqual(fila["fecha_vuelta"], (hoy + timedelta(days=9)).isoformat())
