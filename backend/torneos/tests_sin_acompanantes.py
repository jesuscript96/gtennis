"""17/12/2026: en el calendario que reciben las familias (correo y PDF) no
salen los entrenadores que van a cada torneo. Dentro de la app se siguen viendo."""
from datetime import date
from unittest import mock

from evaluaciones.models import DatosInforme

from . import mensual, pdf, por_jugador
from .models import CorreoTorneos, Participante
from .tests_jugador_y_correo import Base


class SinAcompanantesTests(Base):
    def setUp(self):
        super().setUp()
        Participante.objects.create(torneo=self.t, jugador=self.ana, nombre="Ana Pérez")
        Participante.objects.create(torneo=self.otro, jugador=self.ana, nombre="Ana Pérez")
        # A Ana la lleva Blas; a los torneos van Mario y, al otro, «un padre».
        self.t.acompanantes.add(self.mario)
        self.otro.acompanante_nota = "acompaña un padre"
        self.otro.save(update_fields=["acompanante_nota"])

    def assertSinAcompanantes(self, *textos):
        todo = "\n".join(textos)
        self.assertIn("ITF J30 Silla", todo)
        for fuera in ("Mario", "un padre", "Acompaña", "Coach travelling"):
            self.assertNotIn(fuera, todo)

    def test_en_el_correo(self):
        mensual.generar(date.today().replace(day=1))
        _, texto, html = mensual.mensaje(CorreoTorneos.objects.get(jugador=self.ana))
        self.assertSinAcompanantes(texto, html)

    def test_en_el_correo_en_ingles(self):
        DatosInforme.objects.create(jugador=self.ana, idioma="EN")
        mensual.generar(date.today().replace(day=1))
        _, texto, html = mensual.mensaje(CorreoTorneos.objects.get(jugador=self.ana))
        self.assertIn("Entries until", html)
        self.assertSinAcompanantes(texto, html)

    def test_en_el_pdf(self):
        with mock.patch("torneos.pdf.foto_de", return_value=""):
            for idioma in ("ES", "EN"):
                html = pdf.html(por_jugador.ficha(self.ana), por_jugador.torneos_de(self.ana), idioma)
                self.assertSinAcompanantes(html)
                # El entrenador del jugador sí sigue en la cabecera.
                self.assertIn("Blas", html)

    def test_en_la_app_se_siguen_viendo(self):
        r = self.api(self.u_pablo).get(f"/api/torneos/jugador/{self.ana.id}/")
        por_nombre = {t["nombre"]: t for t in r.data["torneos"]}
        self.assertEqual(por_nombre["ITF J30 Silla"]["acompanantes"], ["Mario"])
        self.assertEqual(por_nombre["ITF J30 Valencia"]["acompanante_nota"], "acompaña un padre")
        r = self.api(self.u_pablo).get(f"/api/torneos/{self.t.id}/")
        self.assertEqual([e["nombre"] for e in r.data["acompanantes_detalle"]], ["Mario"])
