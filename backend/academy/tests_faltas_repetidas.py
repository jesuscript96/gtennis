"""La misma falta de un entrenador no se apunta dos veces, y se ve quién la apuntó (28/12/2026)."""
from django.test import TestCase
from rest_framework.test import APIClient

from academy.models import Entrenador, VacacionesEntrenador
from users.models import User


class FaltasRepetidasTests(TestCase):
    def setUp(self):
        self.u = User.objects.create_user(username="blas.prueba", password="x", role=User.Role.ENTRENADOR)
        self.jefe = User.objects.create_user(username="jefe", password="x", role=User.Role.SUPERADMIN,
                                             first_name="Iván")
        self.blas = Entrenador.objects.create(nombre="Blas Prueba", user=self.u)

    def _post(self, ini, fin=None, quien=None, **k):
        api = APIClient()
        api.force_authenticate(quien or self.u)
        return api.post(f"/api/mi-agenda/ausencias/?entrenador={self.blas.id}", {
            "fecha_inicio": f"2027-03-{ini:02}", "fecha_fin": f"2027-03-{fin or ini:02}",
            "motivo": "Vacaciones", **k}, format="json")

    def _dias(self):
        return [(v.fecha_inicio.day, v.fecha_fin.day, v.ambito)
                for v in VacacionesEntrenador.objects.filter(entrenador=self.blas).order_by("fecha_inicio", "id")]

    def test_el_mismo_dia_no_se_repite_aunque_cambie_el_motivo(self):
        self.assertEqual(self._post(2).status_code, 200)
        for k in ({}, {"motivo": "Descanso"}, {"ambito": "M1"}, {"ambito": "TARDE"},
                  {"hora_desde": "09:00", "hora_hasta": "10:00"}):
            r = self._post(2, **k)
            self.assertEqual(r.status_code, 409, k)
            self.assertIn("02/03 (Vacaciones)", r.json()["error"])
        self.assertEqual(self._dias(), [(2, 2, "DIA")])

    def test_de_un_periodo_solo_entran_los_dias_que_faltaban(self):
        self._post(3)
        self._post(5)
        self.assertEqual(self._post(2, 6).status_code, 200)
        self.assertEqual(self._dias(), [(2, 2, "DIA"), (3, 3, "DIA"), (4, 4, "DIA"),
                                        (5, 5, "DIA"), (6, 6, "DIA")])

    def test_partes_distintas_del_dia_si_entran(self):
        self.assertEqual(self._post(2, ambito="M1").status_code, 200)
        self.assertEqual(self._post(2, ambito="M2").status_code, 200)
        self.assertEqual(self._post(2, ambito="M1").status_code, 409)
        self.assertEqual(self._post(2, ambito="TARDE").status_code, 200)
        self.assertEqual(self._post(2, ambito="T1").status_code, 409)
        self.assertEqual(self._post(2).status_code, 200)  # todo el día amplía

    def test_las_mismas_horas_no_y_otras_si(self):
        h = {"hora_desde": "09:00", "hora_hasta": "10:00"}
        self.assertEqual(self._post(2, **h).status_code, 200)
        self.assertEqual(self._post(2, **h).status_code, 409)
        self.assertEqual(self._post(2, hora_desde="12:00", hora_hasta="13:00").status_code, 200)

    def test_se_ve_quien_la_apunto(self):
        self._post(2)
        r = self._post(3, quien=self.jefe)
        self.assertEqual([x["apuntada_por"] for x in r.json()], ["Blas Prueba", "Iván"])
        VacacionesEntrenador.objects.update(creada_por=None)
        api = APIClient()
        api.force_authenticate(self.jefe)
        r = api.get(f"/api/mi-agenda/ausencias/?entrenador={self.blas.id}")
        self.assertEqual([x["apuntada_por"] for x in r.json()], [None, None])

    def test_tampoco_por_la_api_de_vacaciones(self):
        self._post(2)
        api = APIClient()
        api.force_authenticate(self.jefe)
        r = api.post("/api/vacaciones/", {"entrenador": self.blas.id, "fecha_inicio": "2027-03-02",
                                          "fecha_fin": "2027-03-02"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self._dias(), [(2, 2, "DIA")])
