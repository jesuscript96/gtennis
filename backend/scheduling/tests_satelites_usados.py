"""A qué satélite se fue (22/12/2026): se indica por mañana o tarde, vale para
todas sus pistas salvo las que se digan, y la ventana solo pregunta por hoy."""
import io
from datetime import date, datetime, timedelta
from unittest.mock import patch

from django.utils import timezone
from openpyxl import load_workbook
from rest_framework.test import APIClient

from academy.models import Pista, Sede, Turno
from engine.service import generate
from scheduling.models import AusenciaJugador, SateliteUsado
from scheduling.tests_no_disponibles import Base as BasePistas
from users.models import User


class Base(BasePistas):
    def setUp(self):
        super().setUp()
        self.t1 = Turno.objects.get(codigo="T1")
        self.api = self.cliente("dir", User.Role.SUPERADMIN)
        self.entrenador = self.cliente("ent", User.Role.ENTRENADOR)
        self.es_dia(self.lunes)

    def cliente(self, nombre, rol):
        api = APIClient()
        api.force_authenticate(User.objects.create_user(username=nombre, password="x", role=rol))
        return api

    def es_dia(self, fecha, hora=9):
        """Hace como si hoy fuera `fecha`."""
        if hasattr(self, "_reloj"):
            self._reloj.stop()
        ahora = timezone.make_aware(datetime(fecha.year, fecha.month, fecha.day, hora))
        self._reloj = patch("scheduling.satelites.timezone.localdate",
                            lambda *a, **k: ahora.date())
        self._reloj.start()
        self.addCleanup(self._parar)

    def _parar(self):
        try:
            self._reloj.stop()
        except RuntimeError:
            pass

    def indicar(self, nombre="Mas Camarena", api=None, bloque="MANANA", **mas):
        return (api or self.api).post("/api/satelites-usados/", {
            "fecha": self.lunes.isoformat(), "bloque": bloque, "nombre": nombre, **mas},
            format="json")

    def pendientes(self, api=None):
        return (api or self.api).get("/api/satelites-usados/pendientes/").data["bloques"]

    def cuadrante(self):
        return self.api.get(f"/api/semanas/{self.semana.id}/cuadrante/?dia=0").data

    def satelite_en_cuadrante(self):
        return {a["jugador_nombre"]: a["satelite"] for a in self.cuadrante()["asignaciones"]}


class IndicarTests(Base):
    def test_vale_para_todas_las_pistas_de_la_manana(self):
        self.pon(self.s1, self.pablo, self.jugador("Ana"))
        self.pon(self.s5, None, self.jugador("Bea"), turno=self.m2)
        self.pon(self.p1, self.ivan, self.jugador("Carla"))
        self.assertEqual(self.indicar().status_code, 200)
        self.assertEqual(self.satelite_en_cuadrante(),
                         {"Ana": "Mas Camarena", "Bea": "Mas Camarena", "Carla": None})

    def test_una_pista_a_otro_satelite(self):
        self.pon(self.s1, self.pablo, self.jugador("Ana"))
        self.pon(self.s5, None, self.jugador("Bea"))
        self.indicar(pistas={str(self.s5.id): "Poli Bétera"})
        self.assertEqual(self.satelite_en_cuadrante(), {"Ana": "Mas Camarena", "Bea": "Poli Bétera"})
        # Volver a indicarlo sin excepciones las quita.
        self.indicar("Sta. Bárbara")
        self.assertEqual(self.satelite_en_cuadrante(), {"Ana": "Sta. Bárbara", "Bea": "Sta. Bárbara"})
        self.assertEqual(SateliteUsado.objects.count(), 1)

    def test_la_tarde_va_aparte(self):
        ana = self.jugador("Ana")
        self.pon(self.s1, self.pablo, ana)
        self.pon(self.s1, self.pablo, ana, turno=self.t1)
        self.indicar()
        self.assertEqual([b["bloque"] for b in self.pendientes()], ["TARDE"])

    def test_se_conserva_al_rehacer(self):
        self.jugador("Ana")
        for p in (self.p1, self.p2, self.p7):
            self.cerrar(p)
        self.indicar()
        generate(self.semana, dias=[0])
        self.assertEqual(self.satelite_en_cuadrante(), {"Ana": "Mas Camarena"})

    def test_otro_escrito_a_mano_se_recuerda_y_no_se_duplica(self):
        self.pon(self.s1, self.pablo, self.jugador("Ana"))
        self.indicar("  Club  de Liria ")
        self.assertIn("Club de Liria", self.cuadrante()["satelites"]["opciones"])
        self.indicar("club de liria")
        self.assertEqual(SateliteUsado.objects.get().nombre, "Club de Liria")
        self.indicar("mas camarena")
        self.assertEqual(SateliteUsado.objects.get().nombre, "Mas Camarena")

    def test_borrar_lo_indicado(self):
        self.pon(self.s1, self.pablo, self.jugador("Ana"))
        self.indicar()
        self.indicar("")
        self.assertFalse(SateliteUsado.objects.exists())
        self.assertEqual(len(self.pendientes()), 1)

    def test_datos_malos(self):
        self.assertEqual(self.indicar(bloque="NOCHE").status_code, 400)
        self.assertEqual(self.indicar(fecha="ayer").status_code, 400)
        self.assertEqual(self.indicar(fecha="2026-11-20").status_code, 400)
        self.assertEqual(self.indicar("x" * 81).status_code, 400)
        self.assertEqual(self.indicar(pistas={str(self.p1.id): "Poli Bétera"}).status_code, 400)
        self.assertEqual(self.indicar(pistas={"a": "Poli Bétera"}).status_code, 400)
        self.assertEqual(self.indicar("", pistas={str(self.s1.id): "Poli Bétera"}).status_code, 400)

    def test_solo_quien_toca_el_cuadrante(self):
        self.pon(self.s1, self.pablo, self.jugador("Ana"))
        self.assertEqual(self.indicar(api=self.entrenador).status_code, 403)
        self.assertEqual(self.pendientes(self.entrenador), [])
        self.assertEqual(self.entrenador.get("/api/satelites-usados/").status_code, 403)
        self.assertEqual(self.entrenador.get("/api/satelites-usados/excel/").status_code, 403)


class AvisoTests(Base):
    def test_pregunta_solo_por_hoy(self):
        self.pon(self.s1, self.pablo, self.jugador("Ana"))
        self.es_dia(self.lunes - timedelta(days=1), 20)
        self.assertEqual(self.pendientes(), [])
        self.assertFalse(self.cuadrante()["satelites"]["bloques"][0]["falta_indicar"])
        self.es_dia(self.lunes)
        self.assertEqual(self.pendientes()[0]["jugadores"], ["Ana"])
        # Al día siguiente ya no pregunta, pero el lunes queda marcado.
        self.es_dia(self.lunes + timedelta(days=1))
        self.assertEqual(self.pendientes(), [])
        self.assertEqual(self.cuadrante()["satelites_sin_indicar"], [0])
        self.indicar()
        self.assertEqual(self.cuadrante()["satelites_sin_indicar"], [])

    def test_indicado_la_vispera_ya_no_pregunta(self):
        self.pon(self.s1, self.pablo, self.jugador("Ana"))
        self.es_dia(self.lunes - timedelta(days=1), 20)
        self.indicar()
        self.es_dia(self.lunes)
        self.assertEqual(self.pendientes(), [])

    def test_nadie_en_satelites_no_pregunta(self):
        self.pon(self.p1, self.pablo, self.jugador("Ana"))
        self.assertEqual(self.pendientes(), [])

    def test_si_todos_tienen_falta_no_pregunta(self):
        ana = self.jugador("Ana")
        self.pon(self.s1, self.pablo, ana)
        AusenciaJugador.objects.create(jugador=ana, fecha_inicio=self.lunes, fecha_fin=self.lunes,
                                       estado="AUSENCIA_JUGADOR")
        self.assertEqual(self.pendientes(), [])

    def test_la_semana_marca_los_dias(self):
        self.pon(self.s1, self.pablo, self.jugador("Ana"))
        r = self.api.get(f"/api/semanas/{self.semana.id}/tabla/")
        self.assertEqual(r.data["satelites_sin_indicar"], [0])


class ListadoTests(Base):
    def test_listado_y_filtros(self):
        ana, bea = self.jugador("Ana"), self.jugador("Bea")
        self.pon(self.s1, self.pablo, ana)
        self.pon(self.s1, self.pablo, ana, turno=self.m2)
        self.pon(self.s5, None, bea)
        rango = {"desde": self.lunes.isoformat(), "hasta": self.lunes.isoformat()}
        r = self.api.get("/api/satelites-usados/", rango).data
        self.assertEqual([f["satelite"] for f in r["filas"]], [None] * 3)
        self.indicar(pistas={str(self.s5.id): "Poli Bétera"})
        r = self.api.get("/api/satelites-usados/", rango).data
        self.assertEqual(r["totales"], [
            {"satelite": "Mas Camarena", "jugadores_dia": 1, "dias": 1},
            {"satelite": "Poli Bétera", "jugadores_dia": 1, "dias": 1}])
        r = self.api.get("/api/satelites-usados/", {**rango, "satelite": "Poli Bétera"}).data
        self.assertEqual([f["jugador_nombre"] for f in r["filas"]], ["Bea"])
        r = self.api.get("/api/satelites-usados/", {**rango, "q": "an"}).data
        self.assertEqual({f["jugador_nombre"] for f in r["filas"]}, {"Ana"})
        r = self.api.get("/api/satelites-usados/", {**rango, "satelite": "sin"}).data
        self.assertEqual(r["filas"], [])

    def test_no_ensena_dias_por_venir(self):
        self.pon(self.s1, self.pablo, self.jugador("Ana"))
        self.es_dia(self.lunes - timedelta(days=1))
        r = self.api.get("/api/satelites-usados/", {
            "desde": "2026-11-23", "hasta": self.lunes.isoformat()}).data
        self.assertEqual(r["filas"], [])

    def test_excel(self):
        self.pon(self.s1, self.pablo, self.jugador("Ana"))
        self.indicar("=1+1")
        r = self.api.get("/api/satelites-usados/excel/", {
            "desde": self.lunes.isoformat(), "hasta": self.lunes.isoformat()})
        hoja = load_workbook(io.BytesIO(r.content)).active
        self.assertEqual([c.value for c in hoja[2]][1:], ["M1", "Ana", "=1+1", 1, "Pablo"])
        self.assertEqual(hoja["D2"].data_type, "s")

    def test_agendas(self):
        ana = self.jugador("Ana")
        self.pon(self.s1, self.pablo, ana)
        url = f"/api/jugadores/{ana.id}/agenda/?fecha={self.lunes}"
        self.assertIn("Satélites", str(self.api.get(url).data))
        self.indicar()
        self.assertIn("Mas Camarena", str(self.api.get(url).data))

    def test_una_sede_con_nombre_propio_ya_lo_dice(self):
        poli = Sede.objects.update_or_create(nombre="Poli Bétera", defaults=dict(
            es_satelite=True, activa=False))[0]
        pista = Pista.objects.update_or_create(sede=poli, numero=1, defaults=dict(activa=False))[0]
        self.pon(pista, self.pablo, self.jugador("Ana"))
        self.assertEqual(self.satelite_en_cuadrante(), {"Ana": "Poli Bétera"})
        self.assertEqual(self.pendientes(), [])
