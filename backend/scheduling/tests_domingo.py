"""El domingo solo se llena a mano (30/12/2026). Run: python manage.py test scheduling.tests_domingo"""
from datetime import date, datetime, time, timedelta
from unittest import mock

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from academy.models import Aviso, Entrenador, Jugador, Pista, Sede, Turno
from engine.service import franjas_que_tocan, generate
from scheduling.festivos import bloques_abiertos, hay_reparto
from scheduling.management.commands.programador import generar_dia
from scheduling.models import Asignacion, AusenciaJugador, Semana
from users.models import User

LUNES = date(2026, 11, 9)
DOMINGO = LUNES + timedelta(days=6)


def reloj(fecha, hora, minuto=0):
    return mock.patch("django.utils.timezone.now", return_value=timezone.make_aware(
        datetime.combine(fecha, time(hora, minuto))))


class DomingoTests(TestCase):
    def setUp(self):
        Sede.objects.update(activa=False)
        Jugador.objects.update(activo=False)
        Entrenador.objects.update(activo=False)
        sede = Sede.objects.create(nombre="Prueba", densidad_default=2, densidad_max=4, activa=True)
        self.p1, self.p2 = (Pista.objects.create(sede=sede, numero=n, superficie="TIERRA") for n in (1, 3))
        self.m1, self.t1 = Turno.objects.get(codigo="M1"), Turno.objects.get(codigo="T1")
        self.ana, self.luis = (Jugador.objects.create(nombre=n) for n in ("Ana", "Luis"))
        self.coach = Entrenador.objects.create(nombre="Blas")
        self.semana = Semana.objects.create(fecha_inicio=LUNES)
        self.admin = User.objects.create_user(username="dir", password="x", role=User.Role.SUPERADMIN)
        self.api = APIClient()
        self.api.force_authenticate(self.admin)

    def poner(self, jugador, dia=6, turno=None, pista=None):
        r = self.api.post("/api/asignaciones/manual_assign/", {
            "jugador_id": jugador.id, "semana": self.semana.id, "dia": dia,
            "turno": (turno or self.m1).id, "pista": (pista or self.p1).id}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        return Asignacion.objects.get(pk=r.json()["id"])

    def domingo(self):
        return sorted(Asignacion.objects.filter(semana=self.semana, dia=6).values_list(
            "jugador__nombre", "turno__codigo", "pista__numero", "entrenador__nombre"))

    def test_se_pone_se_mueve_se_le_pone_entrenador_y_se_deshace(self):
        a = self.poner(self.ana)
        r = self.api.post("/api/asignaciones/set_coach/", {
            "semana": self.semana.id, "dia": 6, "turno": self.m1.id, "pista": self.p1.id,
            "entrenador_id": self.coach.id}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.domingo(), [("Ana", "M1", 1, "Blas")])
        r = self.api.post("/api/asignaciones/mover/", {
            "asignacion": a.id, "dia": 6, "turno": self.t1.id, "pista": self.p2.id}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.domingo(), [("Ana", "T1", 3, None)])
        r = self.api.post(f"/api/semanas/{self.semana.id}/deshacer/")
        self.assertIn("domingo", r.json()["deshecho"])
        self.assertEqual(self.domingo(), [("Ana", "M1", 1, "Blas")])

    def test_el_cuadrante_y_el_panel_del_domingo(self):
        self.poner(self.ana)
        AusenciaJugador.objects.create(jugador=self.luis, fecha_inicio=DOMINGO, fecha_fin=DOMINGO,
                                       estado="AUSENCIA_JUGADOR", ambito="DIA")
        eva = Jugador.objects.create(nombre="Eva")
        Jugador.objects.create(nombre="Baja", fecha_baja=LUNES)
        c = self.api.get(f"/api/semanas/{self.semana.id}/cuadrante/?dia=6").json()
        self.assertEqual(len(c["asignaciones"]), 1)
        self.assertEqual(c["jugadores_por_dia"], [0, 0, 0, 0, 0, 0, 1])
        self.assertIsNone(c["sin_generar"])
        p = self.api.get(f"/api/semanas/{self.semana.id}/panel/?dia=6").json()
        js = {j["nombre"]: j for g in p["por_entrenador"] + p["sin_entrenador"] for j in g["jugadores"]}
        self.assertEqual(set(js), {"Ana", "Luis", "Eva"})
        self.assertFalse(js["Ana"]["festivo"])
        self.assertTrue(js[eva.nombre]["festivo"] and not js[eva.nombre]["viene"])
        self.assertTrue(js["Luis"]["falta"] and not js["Luis"]["festivo"])
        self.assertEqual(len(self.api.get(f"/api/semanas/{self.semana.id}/tabla/").json()["dias"]), 7)

    def test_el_motor_no_lo_toca_ni_lo_llena(self):
        self.poner(self.ana)
        generate(self.semana)
        self.assertEqual(self.domingo(), [("Ana", "M1", 1, None)])
        self.assertTrue(Asignacion.objects.filter(semana=self.semana, dia=0).exists())
        generate(self.semana, dias=[6], mantener_manual=False)
        self.assertEqual(self.domingo(), [("Ana", "M1", 1, None)])

    def test_rehacer_el_domingo_no_y_la_semana_desde_cero_lo_deja(self):
        self.poner(self.ana)
        url = f"/api/semanas/{self.semana.id}/generar/"
        with reloj(LUNES - timedelta(days=2), 10):
            self.assertEqual(self.api.post(url, {"solo_dia": 6}, format="json").status_code, 400)
            r = self.api.post(url, {"manual": "rehacer"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.domingo(), [("Ana", "M1", 1, None)])

    def test_un_domingo_preparado_no_hace_que_la_semana_parezca_hecha(self):
        self.poner(self.ana)
        self.assertFalse(hay_reparto(self.semana))
        with reloj(LUNES - timedelta(days=1), 19):
            self.assertIn("semana entera", generar_dia(LUNES).detalle)
        self.assertEqual(set(Asignacion.objects.filter(semana=self.semana).values_list("dia", flat=True)),
                         set(range(7)))
        self.assertEqual(self.domingo(), [("Ana", "M1", 1, None)])

    def test_no_le_toca_a_nadie(self):
        self.assertEqual(franjas_que_tocan(self.semana, 6), [])
        self.assertEqual(bloques_abiertos(DOMINGO), set())

    def test_una_falta_avisa_solo_si_esta_puesto_y_aunque_falten_dias(self):
        def falta(j):
            return self.api.post("/api/ausencias-fechas/", {
                "jugador": j.id, "fecha_inicio": str(DOMINGO), "fecha_fin": str(DOMINGO),
                "estado": "AUSENCIA_JUGADOR", "ambito": "DIA"}, format="json")
        self.poner(self.ana)
        otro = User.objects.create_user(username="dir2", password="x", role=User.Role.SUPERADMIN)
        with reloj(LUNES + timedelta(days=2), 10):
            self.assertEqual(falta(self.luis).status_code, 201)
            self.assertFalse(Aviso.objects.filter(usuario=otro).exists())
            self.assertEqual(falta(self.ana).status_code, 201)
        self.assertIn("Falta en domingo: Ana", Aviso.objects.get(usuario=otro).titulo)

    def test_la_agenda_lo_ensena_solo_si_entrena(self):
        def dias(j):
            r = self.api.get(f"/api/jugadores/{j.id}/agenda/?fecha={LUNES}")
            return [d["nombre"] for d in r.json()["dias"]]
        self.poner(self.ana)
        self.assertEqual(dias(self.ana)[-1], "Domingo")
        self.assertEqual(dias(self.luis)[-1], "Sábado")

    def test_la_asistencia_guarda_solo_a_quien_se_puso(self):
        from asistencia.registro import guardar

        self.poner(self.ana)
        Asignacion.objects.filter(semana=self.semana, dia=6).update(entrenador=self.coach)
        Entrenador.objects.create(nombre="Otro")
        with reloj(DOMINGO, 21):
            dia = guardar(DOMINGO)
        self.assertEqual([(s.nombre, s.estado) for s in dia.jugadores.all()], [("Ana", "ENTRENA")])
        self.assertEqual([s.nombre for s in dia.entrenadores.all()], ["Blas"])
