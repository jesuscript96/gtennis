"""La falta de un entrenador le quita de sus pistas (24/12/2026)."""
from datetime import date, datetime, time
from unittest import mock

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from academy.models import (
    Aviso, Coach, Entrenador, HorarioEntrenador, Jugador, Pista, Sede, Turno,
    VacacionesEntrenador,
)
from scheduling.models import Asignacion, CambioSemana, Semana
from users.models import User

LUNES = date(2026, 9, 14)


def a_las(dia, hora, minuto=0):
    return mock.patch("django.utils.timezone.now", return_value=timezone.make_aware(
        datetime.combine(date(2026, 9, dia), time(hora, minuto))))


class FaltaEntrenadorTests(TestCase):
    def setUp(self):
        Sede.objects.update(activa=False)
        sede = Sede.objects.create(nombre="Prueba", densidad_default=2, densidad_max=2, activa=True)
        self.p1, self.p3 = (Pista.objects.create(sede=sede, numero=n, superficie="TIERRA") for n in (1, 3))
        Turno.objects.all().delete()
        self.m1 = Turno.objects.create(codigo="M1", nombre="M1", bloque="MANANA", orden=1,
                                       hora_inicio=time(8, 30), hora_fin=time(10, 0))
        self.m2 = Turno.objects.create(codigo="M2", nombre="M2", bloque="MANANA", orden=2,
                                       hora_inicio=time(10, 0), hora_fin=time(11, 30))
        self.semana = Semana.objects.create(fecha_inicio=LUNES)
        self.u = {n: User.objects.create_user(username=n, password="x", role=r) for n, r in [
            ("victor", User.Role.COACH), ("dani", User.Role.COACH), ("pablo", User.Role.COACH),
            ("ivan", User.Role.SUPERADMIN)]}
        Entrenador.objects.update(activo=False)  # los que trae la base de fábrica
        self.victor = Entrenador.objects.create(nombre="Víctor", user=self.u["victor"])
        self.blas = Entrenador.objects.create(nombre="Blas")
        self.javi = Entrenador.objects.create(nombre="Javi")
        self.mario = Entrenador.objects.create(nombre="Mario")
        self.sergio = Entrenador.objects.create(nombre="Sergio", reserva=True)
        HorarioEntrenador.objects.create(entrenador=self.mario, dia=1, manana=False, tarde=True)
        Coach.objects.create(nombre="Dani", user=self.u["dani"]).entrenadores.add(self.victor)
        Coach.objects.create(nombre="Pablo", user=self.u["pablo"]).entrenadores.add(self.blas)
        # Martes: Víctor en M1 (pista 1, dos jugadores) y M2; Blas en M1. Miércoles, Víctor en M1.
        self.m1_a = self._pon("A", 1, self.m1, self.p1, self.victor, manual=True)
        self.m1_b = self._pon("B", 1, self.m1, self.p1, self.victor)
        self.m1_c = self._pon("C", 1, self.m1, self.p3, self.blas)
        self.m2_d = self._pon("D", 1, self.m2, self.p1, self.victor)
        self.mie = self._pon("E", 2, self.m1, self.p1, self.victor)

    def _pon(self, nombre, dia, turno, pista, ent, **k):
        return Asignacion.objects.create(
            semana=self.semana, dia=dia, turno=turno, pista=pista, entrenador=ent,
            jugador=Jugador.objects.create(nombre=nombre), **k)

    def _api(self, quien):
        api = APIClient()
        api.force_authenticate(self.u[quien])
        return api

    def _falta(self, quien="victor", ini=15, fin=15, **k):
        ruta = "/api/mi-agenda/ausencias/" + ("" if quien == "victor" else f"?entrenador={self.victor.id}")
        r = self._api(quien).post(ruta, {
            "fecha_inicio": f"2026-09-{ini}", "fecha_fin": f"2026-09-{fin}", "motivo": "Enfermo", **k},
            format="json")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()[-1]["id"]

    def _con_victor(self):
        return set(Asignacion.objects.filter(entrenador=self.victor).values_list("jugador__nombre", flat=True))

    def test_se_le_quita_y_los_jugadores_se_quedan(self):
        with a_las(14, 20):
            self._falta()
        self.assertEqual(self._con_victor(), {"E"})
        self.assertEqual(Asignacion.objects.count(), 5)
        self.m1_a.refresh_from_db(), self.m1_b.refresh_from_db(), self.m1_c.refresh_from_db()
        self.assertEqual((self.m1_a.manual, self.m1_b.manual), (True, False))
        self.assertEqual(self.m1_c.entrenador, self.blas)

    def test_avisa_a_direccion_y_a_su_head_coach_con_los_libres(self):
        with a_las(14, 20):
            self._falta()
        self.assertEqual(sorted(Aviso.objects.values_list("usuario__username", flat=True)), ["dani", "ivan"])
        a = Aviso.objects.first()
        self.assertEqual(a.titulo, "Víctor no viene: mar 15 · 2 pistas sin entrenador")
        # Blas da clase en M1; Mario no trabaja por la mañana; Sergio, de banquillo, al final.
        self.assertIn("mar 15, M1, pista 1. Libres: Javi, Sergio.", a.mensaje)
        self.assertIn("mar 15, M2, pista 1. Libres: Blas, Javi, Sergio.", a.mensaje)

    def test_solo_la_franja_o_las_horas_que_falta(self):
        with a_las(14, 12):
            self._falta(ambito="M2")
        self.assertEqual(self._con_victor(), {"A", "B", "E"})
        with a_las(14, 12):
            self._falta(ini=16, fin=16, hora_desde="09:00", hora_hasta="09:30")
        self.assertEqual(self._con_victor(), {"A", "B"})

    def test_lo_empezado_o_pasado_no_se_toca(self):
        with a_las(15, 9):
            self._falta()
        self.assertEqual(self._con_victor(), {"A", "B", "E"})
        with a_las(17, 9):
            self._falta(ini=14, fin=16)
        self.assertEqual(self._con_victor(), {"A", "B", "E"})
        self.assertEqual(Aviso.objects.count(), 2)

    def test_si_no_estaba_puesto_no_avisa_ni_deja_paso(self):
        with a_las(14, 12):
            self._falta(ini=18, fin=30)
        self.assertFalse(Aviso.objects.exists())
        self.assertFalse(CambioSemana.objects.exists())

    def test_la_apunta_su_head_coach_y_se_puede_deshacer(self):
        with a_las(14, 12):
            self._falta(quien="dani", ini=15, fin=16)
            self.assertEqual(self._con_victor(), set())
            self.assertEqual(Aviso.objects.filter(usuario=self.u["dani"]).count(), 1)
            r = self._api("ivan").post(f"/api/semanas/{self.semana.id}/deshacer/")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self._con_victor(), {"A", "B", "D", "E"})

    def test_al_borrar_la_falta_no_vuelve_solo_y_se_avisa(self):
        with a_las(14, 12):
            pk = self._falta()
            Asignacion.objects.filter(dia=1, turno=self.m2).update(entrenador=self.javi)
            Aviso.objects.all().delete()
            self._api("victor").delete(f"/api/mi-agenda/ausencias/{pk}/")
        self.assertEqual(self._con_victor(), {"E"})
        a = Aviso.objects.filter(usuario=self.u["ivan"]).get()
        self.assertEqual(a.titulo, "Víctor vuelve a estar disponible: mar 15")
        self.assertIn("mar 15, M1. Sin entrenador: pista 1.\nmar 15, M2.", a.mensaje)

    def test_borrar_una_falta_pasada_o_tapada_por_otra_no_avisa(self):
        with a_las(14, 12):
            # La misma no se puede repetir (28/12/2026): primero solo M1 y luego
            # todo el día, que la tapa.
            una, _otra = self._falta(ambito="M1"), self._falta()
            Aviso.objects.all().delete()
            self._api("victor").delete(f"/api/mi-agenda/ausencias/{una}/")
        self.assertFalse(Aviso.objects.exists())

    def test_desde_vacaciones_crear_alargar_y_acortar(self):
        api = self._api("ivan")
        with a_las(14, 12):
            r = api.post("/api/vacaciones/", {"entrenador": self.victor.id, "fecha_inicio": "2026-09-15",
                                              "fecha_fin": "2026-09-15", "motivo": "Torneo"}, format="json")
            self.assertEqual(r.status_code, 201, r.content)
            self.assertEqual(self._con_victor(), {"E"})
            url = f"/api/vacaciones/{r.json()['id']}/"
            # Dirección le vuelve a poner sabiéndolo: alargar la falta no se lo quita.
            Asignacion.objects.filter(pk=self.m2_d.pk).update(entrenador=self.victor, manual=True)
            api.patch(url, {"fecha_fin": "2026-09-16"}, format="json")
            self.assertEqual(self._con_victor(), {"D"})
            Aviso.objects.all().delete()
            api.patch(url, {"fecha_fin": "2026-09-15"}, format="json")
        self.assertEqual(Aviso.objects.filter(usuario=self.u["ivan"]).get().titulo,
                         "Víctor vuelve a estar disponible: mié 16")

    def test_asistencia_no_estuvo_o_le_volvieron_a_poner(self):
        from asistencia.models import SesionEntrenador
        from asistencia.registro import guardar

        with a_las(14, 20):
            self._falta()
        VacacionesEntrenador.objects.update(created_at=timezone.make_aware(datetime(2026, 9, 14, 20)))
        Asignacion.objects.filter(pk=self.m2_d.pk).update(entrenador=self.victor, manual=True)
        with a_las(15, 21):
            guardar(date(2026, 9, 15))
        estados = dict(SesionEntrenador.objects.filter(entrenador=self.victor).values_list("turno", "estado"))
        self.assertEqual(estados, {"M1": SesionEntrenador.Estado.NO_ESTA,
                                   "M2": SesionEntrenador.Estado.DA_CLASE})
