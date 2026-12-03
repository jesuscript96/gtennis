"""Competición de tardes con la física opcional (03/12/2026), como Alto
rendimiento: con el tenis terminado se valida y se envía; la física se suma al
PDF si el preparador la hace, y si la empieza hay que terminarla antes de
aprobar. Los invitados siguen necesitando las dos partes (tests_invitados)."""
import importlib

from django.apps import apps as django_apps
from django.test import TestCase, override_settings

from academy.models import Aviso, Escuela, Jugador
from users.models import ArchivoMigracion

from . import pdf
from .correo import correo
from .models import Evaluacion, EvaluacionFisica, Informe
from .tests import SIN_CAPTURA_DE_PLANTILLAS
from .tests_informe import InformeTests

DEST = {"destinatarios": [{"email": "fam@x.com", "quien": "Familia"}]}


@SIN_CAPTURA_DE_PLANTILLAS
@override_settings(ANTHROPIC_API_KEY="", GOOGLE_SERVICE_ACCOUNT_JSON="", DRIVE_INFORMES_ID="", DRIVE_CT_USUARIO="")
class TardesFisicaOpcionalTests(TestCase):
    setUp = InformeTests.setUp
    api = InformeTests.api
    _tenis = InformeTests._tenis
    _fisico = InformeTests._fisico

    def _pendiente(self):
        t = self._tenis()
        r = self.api(self.salva).post(f"/api/evaluaciones/{t}/terminar/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        inf = Informe.objects.get()
        self.assertEqual((inf.estado, inf.fisica_id, inf.completo, inf.fisica_opcional), ("PENDIENTE", None, True, True))
        return inf

    def test_se_aprueba_solo_con_el_tenis(self):
        inf = self._pendiente()
        r = self.api(self.alberto).get(f"/api/informes/{inf.id}/")
        self.assertEqual((r.data["circuito"], r.data["fisica_opcional"]), ("tardes", True))
        r = self.api(self.alberto).post(f"/api/informes/{inf.id}/aprobar/", DEST, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        inf.refresh_from_db()
        self.assertEqual(inf.estado, "VALIDADO")
        self.assertIsNone(pdf.datos_informe(inf)["fisico"])

    def test_el_correo_solo_nombra_al_preparador_si_hay_fisica(self):
        _, sin = correo("Asier", "ES", "tardes", con_fisica=False)
        _, con = correo("Asier", "ES", "tardes", con_fisica=True)
        self.assertIn("valoración de su entrenador de tenis.", sin)
        self.assertNotIn("preparador", sin)
        self.assertIn("valoración de su entrenador de tenis y de su preparador físico.", con)
        _, en = correo("Asier", "EN", "tardes", con_fisica=False)
        self.assertIn("assessment of their tennis coach.", en)

    def test_la_fisica_empezada_no_deja_aprobar(self):
        inf = self._pendiente()
        r = self.api(self.josep).post("/api/evaluaciones-fisicas/", {"jugador": self.nino.id}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        inf.refresh_from_db()
        self.assertEqual((inf.fisica_id, inf.estado), (r.data["id"], "PENDIENTE"))
        r = self.api(self.alberto).post(f"/api/informes/{inf.id}/aprobar/", DEST, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("física está empezada", str(r.data))

    def test_la_fisica_despues_de_aprobar_se_suma_al_informe(self):
        inf = self._pendiente()
        self.assertEqual(self.api(self.alberto).post(f"/api/informes/{inf.id}/aprobar/", DEST, format="json")
                         .status_code, 200)
        f = self._fisico()
        inf.refresh_from_db()
        # El mismo informe, reabierto para sumarle la física; no uno nuevo.
        self.assertEqual(Informe.objects.count(), 1)
        self.assertEqual((inf.estado, inf.version, inf.fisica_id), ("EN_CURSO", 2, f))
        self.api(self.josep).post(f"/api/evaluaciones-fisicas/{f}/terminar/", {}, format="json")
        inf.refresh_from_db()
        self.assertEqual(inf.estado, "PENDIENTE")
        self.assertIsNotNone(pdf.datos_informe(inf)["fisico"])


@override_settings(ANTHROPIC_API_KEY="", GOOGLE_SERVICE_ACCOUNT_JSON="", DRIVE_INFORMES_ID="", DRIVE_CT_USUARIO="")
class MigracionTardesFisicaOpcionalTests(TestCase):
    """Los de tardes a medias con el tenis terminado pasan a validar; se deshace entera."""

    setUp_base = InformeTests.setUp

    def setUp(self):
        self.setUp_base()
        self.mig = importlib.import_module("evaluaciones.migrations.0022_tardes_fisica_opcional")

    def _informe(self, nombre, tenis, escuela=None, fisica=None):
        j = Jugador.objects.create(nombre=nombre, escuela=escuela or self.ct, activo=False)
        t = Evaluacion.objects.create(jugador=j, evaluador=self.salva, estado=tenis)
        f = EvaluacionFisica.objects.create(jugador=j, evaluador=self.josep, estado=fisica) if fisica else None
        return Informe.objects.create(jugador=j, tenis=t, fisica=f, estado="EN_CURSO")

    def test_aplica_y_deshace(self):
        listo = self._informe("Bruno Listo", "TERMINADA")
        con_fisica = self._informe("Carla Medias", "TERMINADA", fisica="BORRADOR")
        sin_tenis = self._informe("Dario Sin", "BORRADOR")
        ar = self._informe("Eva Alto", "TERMINADA", escuela=Escuela.objects.create(nombre="Alto rendimiento"))
        Aviso.objects.all().delete()

        self.mig.aplicar(django_apps, None)
        estados = dict(Informe.objects.values_list("jugador__nombre", "estado"))
        self.assertEqual(estados, {"Bruno Listo": "PENDIENTE", "Carla Medias": "PENDIENTE",
                                   "Dario Sin": "EN_CURSO", "Eva Alto": "EN_CURSO"})
        # El aviso, uno solo y a quien coordina tardes.
        aviso = Aviso.objects.get()
        self.assertEqual((aviso.usuario, aviso.titulo), (self.alberto, "2 informes de tardes listos para validar"))
        self.assertIn("Bruno Listo, Carla Medias", aviso.mensaje)

        self.mig.deshacer(django_apps, None)
        for inf in (listo, con_fisica, sin_tenis, ar):
            inf.refresh_from_db()
            self.assertEqual(inf.estado, "EN_CURSO")
        self.assertFalse(Aviso.objects.exists())
        self.assertFalse(ArchivoMigracion.objects.filter(migracion=self.mig.NOMBRE).exists())
