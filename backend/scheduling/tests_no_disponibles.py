"""Pistas no disponibles (21/12/2026): las rápidas del Resort, ocupadas por el
club algunos lunes de 10:30 a 12:30, o una pista que no se usa porque llueve.
El motor no mete a nadie, el cierre gana al 📌, una resina cerrada cuenta como
ocupada para abrir la de Satélites, y al cerrar una pista con gente se puede
recolocar su pista entera en otra libre de la misma franja."""
from datetime import date, timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from academy.models import (
    Coach, Division, Entrenador, HorarioJugador, Jugador, Pista, PistaNoDisponible,
    PreferenciaSuperficie, Sede, Turno,
)
from engine.service import generate
from scheduling.models import Asignacion, ConfiguracionMotor, Semana
from users.models import User


def lunes_que_viene():
    hoy = timezone.localdate()
    return hoy + timedelta(days=7 - hoy.weekday())


class Base(TestCase):
    def setUp(self):
        cfg = ConfiguracionMotor.objects.first() or ConfiguracionMotor.objects.create()
        cfg.time_limit_s = 2
        cfg.modo_satelites = ConfiguracionMotor.ModoSatelites.RESCATE
        cfg.save()
        for modelo, campo in ((Jugador, "activo"), (Entrenador, "activo"),
                              (Pista, "activa"), (Sede, "activa")):
            modelo.objects.update(**{campo: False})
        self.m1, self.m2 = Turno.objects.get(codigo="M1"), Turno.objects.get(codigo="M2")
        self.resort = Sede.objects.create(nombre="Resort prueba", densidad_default=2,
                                          densidad_max=2)
        self.p1 = Pista.objects.create(sede=self.resort, numero=1, superficie="TIERRA")
        self.p2 = Pista.objects.create(sede=self.resort, numero=2, superficie="TIERRA")
        self.p7 = Pista.objects.create(sede=self.resort, numero=7, superficie="RESINA")
        self.sat, _ = Sede.objects.update_or_create(nombre="Satélites", defaults=dict(
            es_satelite=True, orden_desbordamiento=1, activa=True,
            densidad_default=2, densidad_max=4))
        self.s1, _ = Pista.objects.update_or_create(
            sede=self.sat, numero=1, defaults=dict(superficie="TIERRA", activa=True))
        self.s5, _ = Pista.objects.update_or_create(
            sede=self.sat, numero=5, defaults=dict(superficie="RESINA", activa=True))
        self.pablo = Entrenador.objects.create(nombre="Pablo")
        self.ivan = Entrenador.objects.create(nombre="Iván")
        self.lunes = lunes_que_viene()
        self.semana, _ = Semana.objects.get_or_create(fecha_inicio=self.lunes)

    def jugador(self, nombre, nivel=5, turno=None):
        d, _ = Division.objects.get_or_create(nivel=nivel)
        j = Jugador.objects.create(nombre=nombre, activo=True, division=d, sexo="CHICO", edad=20)
        HorarioJugador.objects.create(jugador=j, dia=0, entrena_manana=True,
                                      entrena_tarde=False, turno_manana=turno or self.m1)
        return j

    def cerrar(self, pista, turno=None, fecha=None):
        return PistaNoDisponible.objects.create(pista=pista, fecha=fecha or self.lunes,
                                                turno=turno)

    def de(self, j, turno=None):
        return Asignacion.objects.filter(semana=self.semana, dia=0, jugador=j,
                                         turno=turno or self.m1).first()

    def pon(self, pista, coach, *jugadores, turno=None, manual=False):
        return [Asignacion.objects.create(
            semana=self.semana, dia=0, turno=turno or self.m1, pista=pista, jugador=j,
            entrenador=coach, manual=manual) for j in jugadores]


class MotorTests(Base):
    def test_no_mete_a_nadie_en_la_pista_cerrada(self):
        self.cerrar(self.p1, self.m1)
        ana, bea = self.jugador("Ana"), self.jugador("Bea")
        generate(self.semana, dias=[0], bloques=["MANANA"])
        self.assertEqual(self.de(ana).pista, self.p2)
        self.assertEqual(self.de(bea).pista, self.p2)
        self.assertFalse(Asignacion.objects.filter(semana=self.semana, pista=self.p1).exists())

    def test_cerrada_en_otra_franja_si_se_usa(self):
        self.cerrar(self.p1, self.m2)
        ana, bea = self.jugador("Ana"), self.jugador("Bea")
        generate(self.semana, dias=[0], bloques=["MANANA"])
        self.assertEqual(self.de(ana).pista, self.p1)

    def test_el_dia_entero_cierra_todas_las_franjas(self):
        self.cerrar(self.p1)
        ana = self.jugador("Ana")
        generate(self.semana, dias=[0], bloques=["MANANA"])
        self.assertNotEqual(self.de(ana).pista, self.p1)

    def test_el_cierre_gana_al_pin(self):
        ana, bea = self.jugador("Ana"), self.jugador("Bea")
        self.pon(self.p1, self.pablo, ana, bea, manual=True)
        self.cerrar(self.p1, self.m1)
        rep = generate(self.semana, dias=[0], bloques=["MANANA"])
        self.assertIsNotNone(self.de(ana))
        self.assertNotEqual(self.de(ana).pista, self.p1)
        self.assertNotEqual(self.de(bea).pista, self.p1)
        self.assertEqual(len(rep["desalojados"]), 2)

    def test_resina_cerrada_cuenta_como_ocupada_para_satelites(self):
        # Sin esto, quien necesita resina se quedaba en el banquillo: la
        # resina de Satélites solo se abre si la del Resort está ocupada.
        for p in (self.p1, self.p2):
            self.pon(p, self.pablo, self.jugador(f"Fijo A{p.numero}", 4),
                     self.jugador(f"Fijo B{p.numero}", 4), manual=True)
        self.cerrar(self.p7, self.m1)
        javi = self.jugador("Javi", 6)
        PreferenciaSuperficie.objects.create(jugador=javi, superficie="RESINA", estricta=True)
        generate(self.semana, dias=[0], bloques=["MANANA"])
        self.assertEqual(self.de(javi).pista, self.s5)


class ApiTests(Base):
    def setUp(self):
        super().setUp()
        self.api = APIClient()
        self.dir = User.objects.create_user(username="dir", password="x",
                                            role=User.Role.SUPERADMIN)
        self.api.force_authenticate(self.dir)

    def como(self, user):
        api = APIClient()
        api.force_authenticate(user)
        return api

    def crear(self, api=None, **datos):
        datos = {"pistas": [self.p7.id], "fechas": [self.lunes.isoformat()],
                 "turnos": [self.m2.id], **datos}
        return (api or self.api).post("/api/pistas-no-disponibles/", datos, format="json")

    def test_quien_puede_cerrar_pistas(self):
        entrenador = User.objects.create_user(username="ent", password="x",
                                              role=User.Role.ENTRENADOR)
        self.assertEqual(self.crear(self.como(entrenador)).status_code, 403)
        adm = User.objects.create_user(username="adm", password="x",
                                       role=User.Role.ADMINISTRACION)
        self.assertEqual(self.crear(self.como(adm)).status_code, 201)
        dani = User.objects.create_user(username="dani", password="x", role=User.Role.COACH)
        Coach.objects.create(nombre="Dani", user=dani)
        r = self.crear(self.como(dani), turnos=[self.m1.id])
        self.assertEqual(r.status_code, 201, r.content)
        # Leer, cualquiera (el cuadrante las pinta).
        self.assertEqual(self.como(entrenador).get("/api/pistas-no-disponibles/").status_code, 200)
        me = self.como(adm).get("/api/auth/me/").json()
        self.assertTrue(me.get("cierra_pistas"))

    def test_varios_dias_y_pistas_de_una_vez_sin_repetir(self):
        fechas = [(self.lunes + timedelta(days=7 * i)).isoformat() for i in range(3)]
        r = self.crear(pistas=[self.p7.id, self.p2.id], fechas=fechas)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(len(r.json()["creados"]), 6)
        self.assertEqual(len(self.crear(pistas=[self.p7.id, self.p2.id], fechas=fechas)
                             .json()["creados"]), 0)
        # El día entero sustituye a las franjas sueltas de esa pista y día.
        r = self.crear(fechas=[fechas[0]], turnos=[])
        self.assertEqual(len(r.json()["creados"]), 1)
        self.assertEqual(PistaNoDisponible.objects.filter(
            pista=self.p7, fecha=self.lunes).count(), 1)
        self.assertEqual(len(self.crear(fechas=[fechas[0]]).json()["creados"]), 0)

    def test_dias_pasados_no_y_domingos_si(self):
        ayer = (timezone.localdate() - timedelta(days=1)).isoformat()
        self.assertEqual(self.crear(fechas=[ayer]).status_code, 400)
        domingo = (self.lunes + timedelta(days=6)).isoformat()
        self.assertEqual(self.crear(fechas=[domingo]).status_code, 201)

    def test_avisa_de_quien_esta_y_lo_recoloca_en_una_libre(self):
        ana, bea = self.jugador("Ana", turno=self.m2), self.jugador("Bea", turno=self.m2)
        carla = self.jugador("Carla", turno=self.m2)
        self.pon(self.p7, self.pablo, ana, bea, turno=self.m2, manual=True)
        self.pon(self.p1, self.ivan, carla, turno=self.m2)
        r = self.crear()
        af = r.json()["afectados"]
        self.assertEqual(len(af), 1)
        self.assertEqual(set(af[0]["jugadores"]), {"Ana", "Bea"})
        self.assertEqual(af[0]["entrenador"], "Pablo")
        ids = [c["id"] for c in r.json()["creados"]]
        r = self.api.post("/api/pistas-no-disponibles/recolocar/", {"ids": ids}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(len(r.json()["movidas"]), 1)
        # A la libre del mismo sitio (la 1 está ocupada), con su entrenador y su 📌.
        a = self.de(ana, self.m2)
        self.assertEqual((a.pista, a.entrenador, a.manual), (self.p2, self.pablo, True))
        self.assertEqual(self.de(bea, self.m2).pista, self.p2)
        self.assertEqual(self.de(carla, self.m2).pista, self.p1)
        # Se puede deshacer.
        r = self.api.post(f"/api/semanas/{self.semana.id}/deshacer/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.de(ana, self.m2).pista, self.p7)

    def test_quien_no_necesita_resina_sale_de_ella_a_tierra(self):
        # Resort lleno: a Satélites, y a tierra aunque viniera de la resina.
        for p in (self.p1, self.p2):
            self.pon(p, self.ivan, self.jugador(f"Fijo {p.numero}", turno=self.m2), turno=self.m2)
        ana, bea = self.jugador("Ana", turno=self.m2), self.jugador("Bea", turno=self.m2)
        self.pon(self.p7, self.pablo, ana, bea, turno=self.m2)
        ids = [c["id"] for c in self.crear().json()["creados"]]
        r = self.api.post("/api/pistas-no-disponibles/recolocar/", {"ids": ids}, format="json")
        self.assertEqual(r.json()["movidas"][0]["a_pista"], self.s1.id)

    def test_quien_necesita_resina_va_a_la_resina_de_satelites(self):
        ana, bea = self.jugador("Ana", turno=self.m2), self.jugador("Bea", turno=self.m2)
        PreferenciaSuperficie.objects.create(jugador=ana, superficie="RESINA", estricta=True)
        self.pon(self.p7, self.pablo, ana, bea, turno=self.m2)
        ids = [c["id"] for c in self.crear().json()["creados"]]
        r = self.api.post("/api/pistas-no-disponibles/recolocar/", {"ids": ids}, format="json")
        self.assertEqual(r.json()["movidas"][0]["a_pista"], self.s5.id)

    def test_sin_pista_libre_lo_dice_y_no_toca_nada(self):
        for p in (self.p1, self.p2, self.s1, self.s5):
            p.activa = False
            p.save()
        ana = self.jugador("Ana", turno=self.m2)
        self.pon(self.p7, self.pablo, ana, turno=self.m2)
        ids = [c["id"] for c in self.crear().json()["creados"]]
        r = self.api.post("/api/pistas-no-disponibles/recolocar/", {"ids": ids}, format="json")
        self.assertEqual(len(r.json()["sin_sitio"]), 1)
        self.assertEqual(self.de(ana, self.m2).pista, self.p7)

    def test_poner_a_mano_en_una_cerrada_pregunta(self):
        ana = self.jugador("Ana", turno=self.m2)
        a = self.pon(self.p1, self.pablo, ana, turno=self.m2)[0]
        self.crear()
        datos = {"asignacion": a.id, "pista": self.p7.id}
        r = self.api.post("/api/asignaciones/mover/", datos, format="json")
        self.assertEqual(r.status_code, 409)
        self.assertTrue(r.json()["pregunta_no_disponible"])
        self.assertEqual(self.de(ana, self.m2).pista, self.p1)
        r = self.api.post("/api/asignaciones/mover/", {**datos, "aun_asi": True}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.de(ana, self.m2).pista, self.p7)

    def test_traer_del_banquillo_o_mover_la_pista_entera_tambien_pregunta(self):
        ana, bea = self.jugador("Ana", turno=self.m2), self.jugador("Bea", turno=self.m2)
        self.pon(self.p1, self.pablo, ana, turno=self.m2)
        self.crear()
        r = self.api.post("/api/asignaciones/manual_assign/", {
            "jugador_id": bea.id, "semana": self.semana.id, "dia": 0, "turno": self.m2.id,
            "pista": self.p7.id}, format="json")
        self.assertEqual(r.status_code, 409)
        r = self.api.post("/api/asignaciones/mover_pista/", {
            "semana": self.semana.id, "dia": 0, "turno": self.m2.id,
            "desde_pista": self.p1.id, "pista": self.p7.id}, format="json")
        self.assertEqual(r.status_code, 409)
        self.assertTrue(r.json()["pregunta_no_disponible"])

    def test_el_cuadrante_la_trae(self):
        self.crear(nota="Clase del club")
        r = self.api.get(f"/api/semanas/{self.semana.id}/cuadrante/?dia=0").json()
        self.assertEqual(len(r["no_disponibles"]), 1)
        c = r["no_disponibles"][0]
        self.assertEqual((c["pista"], c["turno"], c["motivo_txt"], c["nota"]),
                         (self.p7.id, self.m2.id, "Ocupada por el club", "Clase del club"))
        r = self.api.get(f"/api/semanas/{self.semana.id}/tabla/").json()
        self.assertEqual(r["no_disponibles"][0]["dia"], 0)
        self.assertEqual(self.api.get(f"/api/semanas/{self.semana.id}/cuadrante/?dia=1")
                         .json()["no_disponibles"], [])

    def test_lista_con_quien_esta_y_se_borra(self):
        ana = self.jugador("Ana", turno=self.m2)
        self.pon(self.p7, self.pablo, ana, turno=self.m2)
        cid = self.crear().json()["creados"][0]["id"]
        lista = self.api.get("/api/pistas-no-disponibles/").json()
        self.assertEqual(lista[0]["afectados"][0]["jugadores"], ["Ana"])
        self.assertEqual(self.api.delete(f"/api/pistas-no-disponibles/{cid}/").status_code, 204)
        self.assertFalse(PistaNoDisponible.objects.exists())
