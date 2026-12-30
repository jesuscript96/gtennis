"""Cuánta gente entrena cada día, en las pestañas del Cuadrante (17/12/2026).

Run: python manage.py test scheduling.tests_jugadores_dia
"""
from datetime import date, time

from django.test import TestCase
from rest_framework.test import APIClient

from academy.models import Jugador, Pista, Sede, Turno
from scheduling.models import Asignacion, AusenciaJugador, Semana
from users.models import User

LUNES = date(2026, 9, 14)


class JugadoresPorDiaTests(TestCase):
    def setUp(self):
        Sede.objects.update(activa=False)
        sede = Sede.objects.create(nombre="Prueba", densidad_default=2,
                                   densidad_max=2, activa=True)
        self.p1 = Pista.objects.create(sede=sede, numero=1, superficie="TIERRA")
        self.p2 = Pista.objects.create(sede=sede, numero=2, superficie="TIERRA")
        self.m1, _ = Turno.objects.get_or_create(
            codigo="M1", defaults={"nombre": "M1", "bloque": Turno.Bloque.MANANA,
                                   "hora_inicio": time(8, 30), "hora_fin": time(10, 0), "orden": 1})
        self.t1, _ = Turno.objects.get_or_create(
            codigo="T1", defaults={"nombre": "T1", "bloque": Turno.Bloque.TARDE,
                                   "hora_inicio": time(16, 0), "hora_fin": time(17, 30), "orden": 4})
        self.semana, _ = Semana.objects.get_or_create(fecha_inicio=LUNES)
        self.api = APIClient()
        self.api.force_authenticate(User.objects.create_user(
            username="ivan", password="x", role=User.Role.SUPERADMIN))

    def _pon(self, jugador, dia, turno, pista):
        Asignacion.objects.create(semana=self.semana, dia=dia, turno=turno,
                                  pista=pista, jugador=jugador)

    def _por_dia(self, dia=0):
        r = self.api.get(f"/api/semanas/{self.semana.id}/cuadrante/?dia={dia}")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["jugadores_por_dia"]

    def test_cada_jugador_cuenta_una_vez_y_la_falta_de_todo_el_dia_no_cuenta(self):
        carlos = Jugador.objects.create(nombre="Carlos")
        ana = Jugador.objects.create(nombre="Ana")
        luis = Jugador.objects.create(nombre="Luis")
        # Martes: Carlos mañana y tarde (uno), Ana con falta todo el día (no
        # cuenta), Luis falta por la mañana pero viene por la tarde (cuenta).
        self._pon(carlos, 1, self.m1, self.p1)
        self._pon(carlos, 1, self.t1, self.p1)
        self._pon(ana, 1, self.m1, self.p2)
        self._pon(luis, 1, self.m1, self.p2)
        self._pon(luis, 1, self.t1, self.p1)
        AusenciaJugador.objects.create(jugador=ana, fecha_inicio=date(2026, 9, 15),
                                       fecha_fin=date(2026, 9, 15), ambito="DIA")
        AusenciaJugador.objects.create(jugador=luis, fecha_inicio=date(2026, 9, 15),
                                       fecha_fin=date(2026, 9, 15), ambito="MANANA")
        # Jueves: Ana sí viene.
        self._pon(ana, 3, self.m1, self.p1)

        self.assertEqual(self._por_dia(), [0, 2, 0, 1, 0, 0, 0])
        # Sale igual pida el día que pida: es para las siete pestañas.
        self.assertEqual(self._por_dia(3), [0, 2, 0, 1, 0, 0, 0])
