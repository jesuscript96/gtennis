"""Informes › Jugadores › «Por hacer» también en Alto rendimiento (10/12/2026).

El panel de Informes devuelve, además de los de Competición de tardes, los de
Alto rendimiento (`jugadores_ar`): a dirección todos y al head coach los de su
color, con su ciclo y su informe en curso, para ver a quién le falta el
informe. La lista se llama «Por hacer» en toda la app (antes «Les toca»)."""
from datetime import timedelta

from django.utils import timezone

from academy.models import Aviso, Entrenador

from . import recordatorios
from .models import Informe
from .tests_head_coach_envia import Base


class PorHacerAltoRendimientoTests(Base):
    def panel(self, user):
        r = self.api(user).get("/api/informes/panel/")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def ar(self, user):
        """Los de Alto rendimiento de esta prueba (la base trae más jugadores
        de las migraciones), por nombre."""
        mios = {self.ana.id, self.leo.id, self.sin.id, self.nino.id}
        return {j["nombre"]: j for j in self.panel(user)["jugadores_ar"] if j["id"] in mios}

    def test_direccion_ve_a_todos_los_de_alto_rendimiento(self):
        ar = self.ar(self.dir)
        self.assertEqual(sorted(ar), ["Ana Rojo", "Leo Turquesa", "Sin Responsable"])
        # Los de tardes siguen en su lista, no en la de Alto rendimiento.
        self.assertIn("Nino Tardes", [j["nombre"] for j in self.panel(self.dir)["jugadores"]])
        ana = ar["Ana Rojo"]
        self.assertEqual(ana["ciclo"]["estado"], "primera")
        self.assertIsNone(ana["informe"])
        self.assertTrue(ana["puede_tenis"])
        self.assertEqual(ana["evaluador"]["nombre"], "Patricio")
        self.assertEqual(ana["evaluador"]["ids"], [self.u_patricio.id])
        self.assertIsNone(ar["Sin Responsable"]["evaluador"])

    def test_head_coach_ve_solo_los_de_su_color(self):
        ar = self.ar(self.santi)
        self.assertEqual(sorted(ar), ["Ana Rojo"])
        self.assertTrue(ar["Ana Rojo"]["puede_tenis"])
        self.assertEqual(sorted(self.ar(self.pablo)), ["Leo Turquesa"])

    def test_quien_valida_tardes_no_ve_alto_rendimiento(self):
        self.assertEqual(self.panel(self.alberto)["jugadores_ar"], [])

    def test_cogestor_en_el_nombre(self):
        luis = Entrenador.objects.create(nombre="Luis")
        self.ana.cogestores.add(luis)
        self.assertEqual(self.ar(self.dir)["Ana Rojo"]["evaluador"]["nombre"], "Patricio y Luis")

    def test_validado_hace_poco_no_esta_por_hacer(self):
        self.informe(self.ana)
        ana = self.ar(self.dir)["Ana Rojo"]
        self.assertEqual(ana["ciclo"]["estado"], "al_dia")
        self.assertIsNotNone(ana["ultimo"])

    def test_informe_en_marcha(self):
        inf = self.informe(self.leo, estado="PENDIENTE")
        leo = self.ar(self.dir)["Leo Turquesa"]
        self.assertEqual(leo["informe"]["id"], inf.id)
        self.assertEqual(leo["informe"]["estado"], "PENDIENTE")

    def test_bajas_e_inactivos_fuera(self):
        self.leo.fecha_baja = timezone.localdate() - timedelta(days=1)
        self.leo.save()
        self.sin.activo = False
        self.sin.save()
        self.assertEqual(sorted(self.ar(self.dir)), ["Ana Rojo"])

    def test_el_aviso_lleva_a_por_hacer(self):
        inf = self.informe(self.sin)
        Informe.objects.filter(pk=inf.pk).update(validado_en=timezone.now() - timedelta(days=80))
        recordatorios.revisar()
        aviso = Aviso.objects.get(usuario=self.dir, titulo__startswith="Toca pronto")
        self.assertIn("Informes › Jugadores › Por hacer", aviso.mensaje)
