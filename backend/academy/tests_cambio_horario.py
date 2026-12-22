"""Cambio de horario por fechas (22/12/2026): del 23 al 30 viene en M1 o M2, la
que salga, y después vuelve sola a su horario habitual."""
from datetime import timedelta

from django.utils import timezone
from rest_framework.test import APIClient

from academy.models import CambioHorario, CambioHorarioDia, Coach, HorarioJugador
from engine.service import generate, quien_viene
from scheduling.models import AusenciaJugador, Asignacion, Semana
from scheduling.tests_no_disponibles import Base
from users.models import User


class CambioHorarioTests(Base):
    def setUp(self):
        super().setUp()
        self.dir = User.objects.create_user(username="dir", password="x", role=User.Role.SUPERADMIN)
        self.vanusa = self.jugador("Vanusa", turno=self.m2)

    def como(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def cuerpo(self, desde=None, hasta=None, **fila):
        desde = desde or self.lunes
        hasta = hasta or desde
        base = {"entrena_manana": True, "turno_manana": None,
                "entrena_tarde": False, "turno_tarde": None, **fila}
        return {"jugador": self.vanusa.id, "fecha_inicio": str(desde), "fecha_fin": str(hasta),
                "dias": [{"dia": d, **base} for d in range(6)]}

    def crear(self, user=None, **kw):
        return self.como(user or self.dir).post(
            "/api/cambios-horario/", self.cuerpo(**kw), format="json")

    def franjas(self, semana=None):
        return set(Asignacion.objects.filter(
            semana=semana or self.semana, dia=0, jugador=self.vanusa,
        ).values_list("turno__codigo", flat=True))

    def test_el_motor_usa_el_cambio_y_luego_vuelve_al_habitual(self):
        otro = self.jugador("Otra", turno=self.m1)
        self.assertEqual(self.crear(turno_manana=self.m1.id).status_code, 201)
        siguiente = Semana.objects.create(fecha_inicio=self.lunes + timedelta(days=7))
        generate(self.semana, dias=[0])
        generate(siguiente, dias=[0])
        self.assertEqual(self.franjas(), {"M1"})
        self.assertEqual(self.franjas(siguiente), {"M2"})
        self.assertTrue(Asignacion.objects.filter(jugador=otro, turno=self.m1).exists())
        self.assertEqual(HorarioJugador.objects.get(jugador=self.vanusa).turno_manana, self.m2)

    def test_la_que_salga(self):
        """De normal es de M2. Con M2 sin pistas entra en M1, y con las dos
        franjas abiertas hace una sola sesión."""
        self.crear()
        generate(self.semana, dias=[0])
        self.assertEqual(len(self.franjas()), 1)
        for p in (self.p1, self.p2, self.p7, self.s1, self.s5):
            self.cerrar(p, self.m2)
        generate(self.semana, dias=[0])
        self.assertEqual(self.franjas(), {"M1"})

    def test_no_entrena_y_banquillo(self):
        self.crear(entrena_manana=False)
        generate(self.semana, dias=[0])
        self.assertEqual(self.franjas(), set())
        self.assertNotIn(self.vanusa.id, quien_viene(self.semana, 0))

    def test_la_falta_manda(self):
        self.crear()
        AusenciaJugador.objects.create(
            jugador=self.vanusa, fecha_inicio=self.lunes, fecha_fin=self.lunes)
        generate(self.semana, dias=[0])
        self.assertEqual(self.franjas(), set())

    def test_solo_guarda_los_dias_del_rango(self):
        r = self.crear(hasta=self.lunes + timedelta(days=2))
        self.assertEqual([f["dia"] for f in r.json()["dias"]], [0, 1, 2])

    def test_no_se_pisan_dos_cambios(self):
        self.assertEqual(self.crear(hasta=self.lunes + timedelta(days=4)).status_code, 201)
        r = self.crear(desde=self.lunes + timedelta(days=4), hasta=self.lunes + timedelta(days=9))
        self.assertEqual(r.status_code, 400)
        self.assertIn("Ya tiene otro cambio", str(r.json()))

    def test_fechas_imposibles(self):
        hoy = timezone.localdate()
        self.assertEqual(self.crear(hasta=self.lunes - timedelta(days=1)).status_code, 400)
        self.assertEqual(self.crear(desde=hoy - timedelta(days=5),
                                    hasta=hoy - timedelta(days=1)).status_code, 400)
        domingo = self.lunes + timedelta(days=6)
        self.assertEqual(self.crear(desde=domingo).status_code, 400)

    def test_editar(self):
        cid = self.crear().json()["id"]
        cuerpo = self.cuerpo(hasta=self.lunes + timedelta(days=1), turno_manana=self.m1.id)
        r = self.como(self.dir).patch(f"/api/cambios-horario/{cid}/", cuerpo, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual([(f["dia"], f["turno_manana"]) for f in r.json()["dias"]],
                         [(0, self.m1.id), (1, self.m1.id)])

    def test_quitar_uno_empezado_conserva_lo_pasado(self):
        hoy = timezone.localdate()
        c = CambioHorario.objects.create(jugador=self.vanusa, fecha_inicio=hoy - timedelta(days=3),
                                         fecha_fin=hoy + timedelta(days=3))
        CambioHorarioDia.objects.create(cambio=c, dia=0)
        self.assertEqual(self.como(self.dir).delete(f"/api/cambios-horario/{c.id}/").status_code, 204)
        c.refresh_from_db()
        self.assertEqual(c.fecha_fin, hoy - timedelta(days=1))

    def test_quien_puede(self):
        adm = User.objects.create_user(username="adm", password="x", role=User.Role.ADMINISTRACION)
        self.assertEqual(self.crear(adm).status_code, 403)
        ent = User.objects.create_user(username="ent", password="x", role=User.Role.ENTRENADOR)
        self.pablo.user = ent
        self.pablo.save()
        self.vanusa.entrenador_responsable = self.pablo
        self.vanusa.save()
        self.assertEqual(self.crear(ent).status_code, 403)
        # El head coach, a los suyos y no a los de otro grupo.
        hc = User.objects.create_user(username="hc", password="x", role=User.Role.COACH)
        coach = Coach.objects.create(nombre="HC", user=hc)
        coach.entrenadores.set([self.ivan])
        self.assertEqual(self.crear(hc).status_code, 403)
        coach.entrenadores.set([self.pablo])
        self.assertEqual(self.crear(hc).status_code, 201)
        # Y el entrenador lo ve, pero no lo quita.
        r = self.como(ent).get(f"/api/cambios-horario/?jugador={self.vanusa.id}")
        fila = r.json()["results"][0]
        self.assertEqual(self.como(ent).delete(f"/api/cambios-horario/{fila['id']}/").status_code, 403)

    def test_sale_en_su_agenda(self):
        self.crear(turno_manana=self.m1.id)
        r = self.como(self.dir).get(f"/api/jugadores/{self.vanusa.id}/agenda/?fecha={self.lunes}")
        dia = r.json()["dias"][0]
        self.assertEqual(dia["cambio_horario"], "mañana: M1 · tarde: no entrena")
        self.assertEqual([s["turno"] for s in dia["sesiones"]], ["M1"])
