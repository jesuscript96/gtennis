"""Administración mete invitados y ve el cuadrante (04/12/2026, Mireia).

Lo que mete queda aprobado al momento, como lo de dirección. El cuadrante lo
ve (día, semana y «Hoy») pero no lo toca: eso es la función «Toca el
cuadrante». Si el invitado es para un día ya cerrado (pasado el corte de las
19:00), no entra solo y se avisa para que alguien le haga hueco.
"""
from datetime import date, datetime, time
from unittest import mock

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from academy.models import (
    Aviso, Coach, Division, Entrenador, Invitado, Jugador, Pista, Sede, Turno,
)
from scheduling.models import Asignacion, Semana
from users.models import User

LUNES = date(2026, 12, 7)
MARTES = date(2026, 12, 8)


def a_las(fecha, hora, minuto=0):
    return timezone.make_aware(datetime.combine(fecha, time(hora, minuto)))


def reloj(momento):
    return mock.patch("django.utils.timezone.now", return_value=momento)


class AdministracionInvitadosYCuadranteTests(TestCase):
    def setUp(self):
        self.u_dir = User.objects.create_user(username="dir", password="x", role=User.Role.SUPERADMIN)
        self.u_adm = User.objects.create_user(
            username="mireia", password="x", role=User.Role.ADMINISTRACION)
        self.u_victor = User.objects.create_user(
            username="victor", password="x", role=User.Role.ENTRENADOR)
        self.victor = Entrenador.objects.create(nombre="Víctor", user=self.u_victor)
        self.u_dani = User.objects.create_user(username="dani", password="x", role=User.Role.COACH)
        Coach.objects.create(nombre="Dani", color="amarillo", user=self.u_dani).entrenadores.add(self.victor)
        self.u_pablo = User.objects.create_user(username="pablo", password="x", role=User.Role.COACH)
        Coach.objects.create(nombre="Pablo", color="turquesa", user=self.u_pablo)  # otro grupo
        self.d3, _ = Division.objects.get_or_create(nivel=3)

        Sede.objects.update(activa=False)
        sede = Sede.objects.create(nombre="Prueba", densidad_default=2, densidad_max=2, activa=True)
        pista = Pista.objects.create(sede=sede, numero=1, superficie="TIERRA")
        m1, _ = Turno.objects.get_or_create(
            codigo="M1", defaults={"nombre": "M1", "bloque": Turno.Bloque.MANANA,
                                   "hora_inicio": time(8, 30), "hora_fin": time(10, 0), "orden": 1})
        self.semana, _ = Semana.objects.get_or_create(fecha_inicio=LUNES)
        self.asig = Asignacion.objects.create(
            semana=self.semana, dia=1, turno=m1, pista=pista,
            jugador=Jugador.objects.create(nombre="Carlos", entrenador_responsable=self.victor),
            entrenador=self.victor)

    def api(self, user):
        c = APIClient()
        c.force_authenticate(User.objects.get(pk=user.pk))
        return c

    def _meter(self, fechas, sin_entrenador=False):
        datos = {"nombre": "Chicote", "division": self.d3.id, "fechas": fechas}
        if not sin_entrenador:
            datos["entrenador_solicitante"] = self.victor.id
        return self.api(self.u_adm).post("/api/invitados/", datos, format="json")

    def test_su_perfil_le_deja_meter_invitados_y_no_tocar_el_cuadrante(self):
        me = self.api(self.u_adm).get("/api/auth/me/").json()
        self.assertIs(me["aprueba_invitados"], True)
        self.assertIs(me["toca_cuadrante"], False)
        # El entrenador sigue sin poder.
        self.assertIs(self.api(self.u_victor).get("/api/auth/me/").json()["aprueba_invitados"], False)

    def test_mete_un_invitado_de_un_dia_ya_aprobado(self):
        with reloj(a_las(date(2026, 12, 4), 10)):
            r = self._meter({MARTES.isoformat(): {"manana": "M1"}})
        self.assertEqual(r.status_code, 201, r.content)
        inv = Invitado.objects.get(pk=r.json()["id"])
        self.assertEqual((inv.estado, inv.aprobado_por, inv.entrenador_solicitante),
                         ("APROBADO", self.u_adm, self.victor))
        self.assertIsNotNone(inv.jugador_creado_id)
        self.assertEqual(list(inv.visitas.values_list("estado", flat=True)), ["APROBADA"])
        # Nada pendiente para dirección y, antes del corte, ningún aviso de corte.
        self.assertFalse(Aviso.objects.filter(titulo__startswith="Invitado pendiente").exists())
        self.assertFalse(Aviso.objects.filter(tipo=Aviso.Tipo.CORTE).exists())

        # Volver a invitarle otro día: también aprobado al momento.
        with reloj(a_las(date(2026, 12, 4), 10)):
            r = self.api(self.u_adm).post(f"/api/invitados/{inv.id}/dias/",
                                          {"fechas": {"2026-12-10": {"tarde": ""}}}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(sorted(inv.visitas.values_list("estado", flat=True)), ["APROBADA", "APROBADA"])

    def test_ve_los_entrenadores_para_elegir_quien_lo_trae_pero_no_los_cambia(self):
        c = self.api(self.u_adm)
        r = c.get("/api/entrenadores/")
        self.assertEqual(r.status_code, 200, r.content)
        filas = r.json()["results"] if isinstance(r.json(), dict) else r.json()
        self.assertIn(self.victor.id, [e["id"] for e in filas])
        self.assertEqual(c.patch(f"/api/entrenadores/{self.victor.id}/",
                                 {"nombre": "Otro"}, format="json").status_code, 403)
        self.assertEqual(c.post("/api/entrenadores/", {"nombre": "Nuevo"}, format="json").status_code, 403)
        self.assertEqual(c.delete(f"/api/entrenadores/{self.victor.id}/").status_code, 403)

    def test_tiene_que_decir_que_entrenador_lo_trae(self):
        r = self._meter({MARTES.isoformat(): {"manana": "M1"}}, sin_entrenador=True)
        self.assertEqual(r.status_code, 403, r.content)
        self.assertFalse(Invitado.objects.exists())

    def test_para_un_dia_ya_cerrado_avisa_para_colocarlo(self):
        # Lunes a las 20:00: el martes ya está generado y no se rehace solo.
        with reloj(a_las(LUNES, 20)):
            r = self._meter({MARTES.isoformat(): {"manana": "M1"}})
        self.assertEqual(r.status_code, 201, r.content)
        avisos = Aviso.objects.filter(tipo=Aviso.Tipo.CORTE)
        # Dirección, el head coach que le ve y el entrenador que lo trae; no
        # quien lo ha metido ni el head coach de otro grupo.
        self.assertEqual(set(avisos.values_list("usuario__username", flat=True)),
                         {"dir", "dani", "victor"})
        aviso = avisos.first()
        self.assertTrue(aviso.titulo.startswith("Invitado tras el corte: Chicote"), aviso.titulo)
        self.assertIn("mar 8", aviso.titulo)
        self.assertIn("hay que hacerle hueco a mano", aviso.mensaje)

    def test_ve_el_cuadrante_y_hoy_pero_no_lo_cambia(self):
        c = self.api(self.u_adm)
        self.assertEqual(c.get("/api/semanas/").status_code, 200)
        r = c.get(f"/api/semanas/{self.semana.id}/cuadrante/?dia=1")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(len(r.json()["asignaciones"]), 1)
        self.assertEqual(c.get(f"/api/semanas/{self.semana.id}/tabla/").status_code, 200)
        self.assertEqual(c.get("/api/ahora/").status_code, 200)

        self.assertEqual(c.post(f"/api/semanas/{self.semana.id}/generar/",
                                {"solo_dia": 1}, format="json").status_code, 403)
        self.assertEqual(c.patch(f"/api/asignaciones/{self.asig.id}/",
                                 {"entrenador": None}, format="json").status_code, 403)
        self.assertEqual(c.delete(f"/api/asignaciones/{self.asig.id}/").status_code, 403)
        self.assertTrue(Asignacion.objects.filter(pk=self.asig.pk).exists())
