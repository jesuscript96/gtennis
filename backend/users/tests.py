"""Cuenta propia: cambiar la contraseña."""
from importlib import import_module

from django.apps import apps
from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from torneos.orden import ORDEN_CREADORES
from users.models import User


class CambiarPasswordTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="blas", password="inicial123", role=User.Role.ENTRENADOR)
        self.api = APIClient()
        self.api.force_authenticate(self.user)

    def _post(self, actual, nueva):
        return self.api.post("/api/auth/password/",
                             {"actual": actual, "nueva": nueva}, format="json")

    def test_la_cambia_y_devuelve_token_nuevo(self):
        viejo = Token.objects.create(user=self.user).key
        r = self._post("inicial123", "otracosa456")
        self.assertEqual(r.status_code, 200, r.data)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("otracosa456"))
        self.assertNotEqual(r.data["token"], viejo)

    def test_sin_la_actual_no_la_cambia(self):
        r = self._post("loquesea", "otracosa456")
        self.assertEqual(r.status_code, 400)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("inicial123"))

    def test_la_nueva_tiene_un_minimo(self):
        r = self._post("inicial123", "corta")
        self.assertEqual(r.status_code, 400)

    def test_no_vale_la_misma(self):
        r = self._post("inicial123", "inicial123")
        self.assertEqual(r.status_code, 400)

    def test_sin_sesion_no_se_puede(self):
        api = APIClient()
        r = api.post("/api/auth/password/",
                     {"actual": "inicial123", "nueva": "otracosa456"}, format="json")
        self.assertIn(r.status_code, (401, 403))


class UsuarioSantiTests(TestCase):
    """15/12/2026: «santi.panzarassa» pasa a «santi.panzarasa» en la misma cuenta."""

    def setUp(self):
        self.mig = import_module("users.migrations.0008_usuario_santi_panzarasa")

    def test_misma_cuenta_con_el_nombre_bueno_y_se_puede_deshacer(self):
        u = User.objects.create_user(username="santi.panzarassa", password="inicial123",
                                     role=User.Role.COACH)
        token = Token.objects.create(user=u).key
        self.mig.aplicar(apps, None)
        entrar = lambda nombre: APIClient().post(  # noqa: E731
            "/api/auth/token/", {"username": nombre, "password": "inicial123"}, format="json")
        r = entrar("santi.panzarasa")
        self.assertEqual((r.status_code, r.data["id"], r.data["token"]), (200, u.pk, token), r.data)
        self.assertEqual(entrar("santi.panzarassa").status_code, 400)
        self.mig.deshacer(apps, None)
        u.refresh_from_db()
        self.assertEqual(u.username, "santi.panzarassa")

    def test_sin_la_cuenta_no_hace_nada_y_con_las_dos_se_para(self):
        self.mig.aplicar(apps, None)
        self.assertFalse(User.objects.filter(username="santi.panzarasa").exists())
        User.objects.create_user(username="santi.panzarassa", password="x")
        User.objects.create_user(username="santi.panzarasa", password="x")
        with self.assertRaises(RuntimeError):
            self.mig.aplicar(apps, None)

    def test_el_orden_de_torneos_lo_busca_por_el_nombre_bueno(self):
        self.assertIn(self.mig.BIEN, ORDEN_CREADORES)
