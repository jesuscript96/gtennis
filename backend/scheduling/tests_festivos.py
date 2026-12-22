"""Festivos (22/12/2026): el motor no coloca a nadie en la mañana, la tarde o
el día que dirección declara festivo; a mano, desde el cuadrante, sí se puede,
y eso se queda al rehacer."""
from datetime import datetime, time, timedelta

from django.utils import timezone
from rest_framework.test import APIClient

from academy.models import Aviso, HorarioJugador, PistaNoDisponible, Turno
from engine.service import generate
from scheduling.festivos import bloques_abiertos
from scheduling.management.commands.programador import generar_dia
from scheduling.models import Asignacion, Festivo, QuitadoAMano
from scheduling.tests_no_disponibles import Base as BasePistas
from users.models import User


class Base(BasePistas):
    def setUp(self):
        super().setUp()
        self.t1 = Turno.objects.get(codigo="T1")
        self.dir = User.objects.create_user(username="dir", password="x",
                                            role=User.Role.SUPERADMIN)
        self.api = APIClient()
        self.api.force_authenticate(self.dir)

    def festivo(self, ambito="DIA", fecha=None, nombre=""):
        return Festivo.objects.create(fecha=fecha or self.lunes, ambito=ambito, nombre=nombre)

    def doble(self, nombre):
        """Entrena el lunes por la mañana y por la tarde."""
        j = self.jugador(nombre)
        HorarioJugador.objects.filter(jugador=j).update(entrena_tarde=True, turno_tarde=self.t1)
        return j

    def declarar(self, api=None, **datos):
        return (api or self.api).post(
            "/api/festivos/", {"desde": self.lunes.isoformat(), **datos}, format="json")

    def colocar(self, j, pista=None, turno=None):
        return self.api.post("/api/asignaciones/manual_assign/", {
            "jugador_id": j.id, "semana": self.semana.id, "dia": 0,
            "turno": (turno or self.m1).id, "pista": (pista or self.p1).id}, format="json")

    def panel(self):
        r = self.api.get(f"/api/semanas/{self.semana.id}/panel/?dia=0")
        return {j["nombre"]: j for g in r.data["por_entrenador"] + r.data["sin_entrenador"]
                for j in g["jugadores"]}


class MotorTests(Base):
    def test_dia_entero_no_coloca_a_nadie_ni_deja_banquillo(self):
        self.doble("Ana"), self.doble("Bea")
        self.festivo()
        rep = generate(self.semana, dias=[0])
        self.assertFalse(Asignacion.objects.filter(semana=self.semana).exists())
        self.assertEqual(rep["unassigned"], [])

    def test_por_la_manana_la_tarde_si_se_entrena(self):
        ana, bea = self.doble("Ana"), self.doble("Bea")
        self.festivo("MANANA")
        generate(self.semana, dias=[0])
        self.assertIsNone(self.de(ana))
        self.assertIsNotNone(self.de(ana, self.t1))
        self.assertIsNotNone(self.de(bea, self.t1))

    def test_por_la_tarde_la_manana_si_se_entrena(self):
        ana = self.doble("Ana")
        self.doble("Bea")
        self.festivo("TARDE")
        generate(self.semana, dias=[0])
        self.assertIsNotNone(self.de(ana))
        self.assertIsNone(self.de(ana, self.t1))

    def test_otro_dia_no_cambia_nada(self):
        ana = self.jugador("Ana")
        self.festivo(fecha=self.lunes + timedelta(days=1))
        generate(self.semana, dias=[0])
        self.assertIsNotNone(self.de(ana))

    def test_lo_puesto_a_mano_se_queda_y_lo_demas_se_va(self):
        ana, bea = self.jugador("Ana"), self.jugador("Bea")
        self.festivo()
        self.pon(self.p1, self.pablo, ana, manual=True)
        self.pon(self.p2, self.ivan, bea)
        generate(self.semana, dias=[0])
        self.assertEqual(self.de(ana).pista, self.p1)
        self.assertEqual(self.de(ana).entrenador, self.pablo)
        self.assertIsNone(self.de(bea))

    def test_a_mano_en_una_pista_cerrada_tambien_se_queda(self):
        ana = self.jugador("Ana")
        self.festivo()
        PistaNoDisponible.objects.create(pista=self.p1, fecha=self.lunes)
        self.pon(self.p1, self.pablo, ana, manual=True)
        generate(self.semana, dias=[0])
        self.assertIsNotNone(self.de(ana))

    def test_desde_cero_lo_vacia(self):
        ana = self.jugador("Ana")
        self.festivo()
        self.pon(self.p1, self.pablo, ana, manual=True)
        generate(self.semana, dias=[0], mantener_manual=False)
        self.assertIsNone(self.de(ana))


class CuadranteTests(Base):
    def test_se_coloca_jugador_y_entrenador_desde_el_banquillo(self):
        ana = self.jugador("Ana")
        self.festivo(nombre="Reyes")
        self.assertTrue(self.panel()["Ana"]["festivo"])
        self.assertFalse(self.panel()["Ana"]["viene"])
        self.assertEqual(self.colocar(ana).status_code, 201)
        r = self.api.post("/api/asignaciones/set_coach/", {
            "semana": self.semana.id, "dia": 0, "turno": self.m1.id,
            "pista": self.p1.id, "entrenador_id": self.pablo.id}, format="json")
        self.assertEqual(r.status_code, 200)
        generate(self.semana, dias=[0])
        self.assertEqual(self.de(ana).entrenador, self.pablo)
        self.assertFalse(self.panel()["Ana"]["festivo"])
        r = self.api.get(f"/api/semanas/{self.semana.id}/cuadrante/?dia=0")
        self.assertEqual(r.data["festivo"]["nombre"], "Reyes")

    def test_con_pista_por_la_tarde_tambien_se_le_puede_poner_por_la_manana(self):
        ana = self.doble("Ana")
        self.festivo("MANANA")
        self.pon(self.p1, self.pablo, ana, turno=self.t1)
        p = self.panel()["Ana"]
        self.assertTrue(p["tiene_asignacion"])
        self.assertTrue(p["festivo"])
        self.assertEqual(self.colocar(ana).status_code, 201)

    def test_quitarle_en_festivo_no_le_deja_fuera_si_deja_de_serlo(self):
        ana = self.jugador("Ana")
        f = self.festivo()
        self.colocar(ana)
        self.api.delete(f"/api/asignaciones/{self.de(ana).id}/")
        self.assertFalse(QuitadoAMano.objects.exists())
        f.delete()
        generate(self.semana, dias=[0])
        self.assertIsNotNone(self.de(ana))

    def test_la_semana_trae_sus_festivos(self):
        self.festivo("TARDE", self.lunes + timedelta(days=1))
        r = self.api.get(f"/api/semanas/{self.semana.id}/tabla/")
        self.assertEqual([(f["dia"], f["bloques"]) for f in r.data["festivos"]],
                         [(1, ["TARDE"])])

    def test_viene_ademas_no_mete_a_nadie_en_festivo(self):
        ana = self.jugador("Ana")
        self.festivo()
        r = self.api.post(f"/api/jugadores/{ana.id}/extra/", {
            "fecha": self.lunes.isoformat(), "turno": "M1"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("festivo", r.data["error"])

    def test_la_agenda_del_jugador_no_dice_que_entrena(self):
        ana = self.doble("Ana")
        self.festivo("MANANA", nombre="Reyes")
        r = self.api.get(f"/api/jugadores/{ana.id}/agenda/?fecha={self.lunes}")
        lunes = r.data["dias"][0]
        self.assertEqual([s["turno"] for s in lunes["sesiones"]], ["T1"])
        self.assertEqual(lunes["festivo"]["nombre"], "Reyes")


class DeclararTests(Base):
    def test_solo_direccion(self):
        for i, rol in enumerate((User.Role.ENTRENADOR, User.Role.ADMINISTRACION)):
            u = User.objects.create_user(username=f"u{i}", password="x", role=rol)
            api = APIClient()
            api.force_authenticate(u)
            self.assertEqual(self.declarar(api).status_code, 403)
            self.assertEqual(api.get("/api/festivos/").status_code, 200)
            f = self.festivo()
            self.assertEqual(api.delete(f"/api/festivos/{f.id}/").status_code, 403)
            f.delete()

    def test_pregunta_antes_de_vaciar_y_se_puede_deshacer(self):
        ana, bea = self.doble("Ana"), self.jugador("Bea")
        self.pon(self.p1, self.pablo, ana, bea, manual=True)
        self.pon(self.p1, self.pablo, ana, turno=self.t1)
        r = self.declarar(ambito="MANANA")
        self.assertEqual(r.status_code, 409)
        self.assertIn("2 jugadores", r.data["detalle"][0])
        self.assertFalse(Festivo.objects.exists())
        self.assertEqual(Asignacion.objects.count(), 3)
        r = self.declarar(ambito="MANANA", confirmar=True)
        self.assertEqual((r.status_code, r.data["vaciados"]), (201, 2))
        self.assertIsNone(self.de(ana))
        self.assertIsNotNone(self.de(ana, self.t1))
        self.api.post(f"/api/semanas/{self.semana.id}/deshacer/")
        self.assertIsNotNone(self.de(ana))

    def test_ampliar_al_dia_entero_respeta_lo_puesto_a_mano_en_festivo(self):
        ana = self.jugador("Ana")
        self.declarar(ambito="MANANA", nombre="Reyes")
        self.colocar(ana)
        r = self.declarar(ambito="TARDE")
        self.assertEqual(r.status_code, 201)
        f = Festivo.objects.get()
        self.assertEqual((f.ambito, f.nombre), ("DIA", "Reyes"))
        self.assertIsNotNone(self.de(ana))

    def test_varios_dias_sin_domingos(self):
        r = self.declarar(hasta=(self.lunes + timedelta(days=7)).isoformat())
        self.assertEqual(r.status_code, 201)
        self.assertEqual(Festivo.objects.count(), 7)
        self.assertFalse(any(f.fecha.weekday() == 6 for f in Festivo.objects.all()))

    def test_fechas_que_no_valen(self):
        ayer = timezone.localdate() - timedelta(days=1)
        miercoles = self.lunes + timedelta(days=2)
        for datos in ({"desde": ayer.isoformat()}, {"desde": "x"}, {"ambito": "NOCHE"},
                      {"desde": miercoles.isoformat(), "ambito": "TARDE"},
                      {"hasta": ayer.isoformat()}):
            self.assertEqual(self.declarar(**datos).status_code, 400, datos)

    def test_quitarlo_devuelve_el_dia_al_motor(self):
        ana = self.jugador("Ana")
        f = self.festivo()
        self.assertEqual(self.api.delete(f"/api/festivos/{f.id}/").status_code, 204)
        generate(self.semana, dias=[0])
        self.assertIsNotNone(self.de(ana))


class ProgramadorTests(Base):
    def test_avisa_de_que_es_festivo(self):
        ana = self.jugador("Ana")
        martes = self.lunes + timedelta(days=1)
        self.pon(self.p1, self.pablo, ana)
        self.festivo(fecha=martes, nombre="Reyes")
        self.assertTrue(generar_dia(martes).ok)
        a = Aviso.objects.filter(usuario=self.dir).latest("id")
        self.assertIn("es festivo", a.titulo)
        self.assertIn("Reyes", a.mensaje)

    def test_lo_puesto_en_el_festivo_no_impide_generar_la_semana_entera(self):
        ana, bea = self.jugador("Ana"), self.jugador("Bea")
        HorarioJugador.objects.create(jugador=bea, dia=1, entrena_manana=True,
                                      entrena_tarde=False, turno_manana=self.m1)
        self.festivo()
        self.pon(self.p1, self.pablo, ana, manual=True)
        generar_dia(self.lunes)
        self.assertIsNotNone(self.de(ana))
        self.assertTrue(Asignacion.objects.filter(dia=1, jugador=bea).exists())


class OtrosTests(Base):
    def test_whatsapp_no_pregunta_por_un_festivo(self):
        from whatsapp.partes import les_toca, se_entrena

        ana = self.jugador("Ana")
        self.assertIn(ana.id, les_toca(self.lunes))
        f = self.festivo("MANANA")
        self.assertEqual(les_toca(self.lunes), set())
        self.assertFalse(se_entrena(self.lunes, "M1"))
        self.assertTrue(se_entrena(self.lunes, "T1"))
        self.assertTrue(se_entrena(self.lunes, "DIA"))
        f.delete()
        self.festivo()
        self.assertFalse(se_entrena(self.lunes, "DIA"))
        self.assertEqual(bloques_abiertos(self.lunes), set())

    def test_quitar_una_falta_en_festivo_no_pide_hacer_hueco(self):
        from unittest import mock

        from scheduling.avisos_corte import avisar

        ana = self.jugador("Ana")
        tarde = timezone.make_aware(datetime.combine(self.lunes - timedelta(days=1), time(20)))
        with mock.patch("scheduling.avisos_corte.timezone.now", return_value=tarde):
            self.assertTrue(avisar(ana, self.lunes, self.lunes, "DIA", "quita_falta"))
            self.festivo()
            self.assertEqual(avisar(ana, self.lunes, self.lunes, "DIA", "quita_falta"), [])

    def test_hoy_no_ensena_una_franja_festiva_vacia(self):
        ana = self.doble("Ana")
        self.festivo("MANANA")
        generate(self.semana, dias=[0])
        r = self.api.get("/api/ahora/")
        self.assertEqual(r.data["turno_mostrado"], "T1", r.data["status"])
        self.assertIsNotNone(self.de(ana, self.t1))
