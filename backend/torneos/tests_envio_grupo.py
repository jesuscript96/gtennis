"""11/12/2026 (Sergio): en el PDF y el correo, el día de cierre de la
inscripción y no cuántos días quedan; y un botón para que el head coach mande
el calendario a las familias de un grupo cuando quiera."""
from datetime import date, timedelta
from unittest import mock

from django.core import mail
from django.test import override_settings

from academy.models import Aviso, Coach
from evaluaciones.models import DatosInforme

from . import mensual, pdf
from .models import CorreoTorneos, EnvioGrupo, NormasTorneos, Participante
from .tests_jugador_y_correo import PDF_FALSO, Base


class CierreConElDiaTests(Base):
    def test_el_dia_y_no_lo_que_queda(self):
        hoy = date(2026, 12, 10)
        f = {"cierre_inscripcion": date(2026, 12, 18)}
        c = pdf._cierre(f, pdf.textos("ES"), "ES", hoy)
        self.assertEqual((c["clase"], c["fecha"]), ("abierta", "vie 18 dic"))
        self.assertNotIn("quedan", c)
        self.assertEqual(pdf._cierre(f, pdf.textos("EN"), "EN", hoy)["fecha"], "Fri 18 Dec")
        # El mismo día que cierra, igual: nada de «cierra hoy».
        self.assertEqual(pdf._cierre(f, pdf.textos("ES"), "ES", date(2026, 12, 18))["fecha"], "vie 18 dic")
        self.assertEqual(pdf._cierre(f, pdf.textos("ES"), "ES", date(2026, 12, 19))["clase"], "cerrada")

    def test_en_el_correo_tampoco(self):
        Participante.objects.create(torneo=self.t, jugador=self.ana, nombre="Ana Pérez")
        mensual.generar(date.today().replace(day=1))
        _, texto, html = mensual.mensaje(CorreoTorneos.objects.get(jugador=self.ana))
        dia = pdf.fecha_cierre(self.t.cierre_inscripcion)
        self.assertIn(f"Inscripción hasta {dia}", texto)
        self.assertIn(dia, html)
        self.assertNotIn("quedan", texto + html)


@override_settings(EMAIL_HOST="smtp.prueba", CORREO_GMAIL="", DEFAULT_FROM_EMAIL="gestion@gtennis.com")
class EnvioAlGrupoTests(Base):
    URL = "/api/torneos-correos/grupo/"

    def setUp(self):
        super().setUp()
        Participante.objects.create(torneo=self.t, jugador=self.ana, nombre="Ana Pérez")
        Participante.objects.create(torneo=self.t, jugador=self.leo, nombre="Leo")
        NormasTorneos.objects.create(texto="- Mínimo 3 jugadores")
        self.turquesa = f"color-{Coach.objects.get(user=self.u_pablo).id}"
        self.naranja = f"color-{Coach.objects.get(user=self.u_santi).id}"
        for p in (mock.patch("torneos.pdf.foto_de", return_value=""),
                  mock.patch("torneos.pdf.generar", return_value=PDF_FALSO)):
            p.start()
            self.addCleanup(p.stop)

    def test_cada_head_coach_ve_sus_grupos(self):
        r = self.api(self.u_pablo).get(self.URL)
        self.assertEqual(r.status_code, 200)
        self.assertEqual([(g["grupo"], g["n"]) for g in r.data["grupos"]], [(self.turquesa, 1)])
        self.assertIsNone(r.data["elegido"])
        r = self.api(self.u_pablo).get(f"{self.URL}?grupo={self.turquesa}")
        self.assertEqual([j["nombre"] for j in r.data["elegido"]["jugadores"]], ["Ana Pérez"])
        self.assertEqual(r.data["elegido"]["jugadores"][0]["destinatarios"][0]["email"], "familia.ana@x.es")
        # El de otro grupo no se lo enseña.
        self.assertIsNone(self.api(self.u_pablo).get(f"{self.URL}?grupo={self.naranja}").data["elegido"])
        self.assertEqual(len(self.api(self.u_dir).get(self.URL).data["grupos"]), 2)
        self.assertEqual(self.api(self.u_blas).get(self.URL).status_code, 403)

    def test_lo_manda_en_el_minuto_siguiente_como_actualizacion(self):
        DatosInforme.objects.create(jugador=self.ana, idioma="EN")
        r = self.api(self.u_pablo).post(self.URL, {"grupo": self.turquesa}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data["n"], r.data["sin_correo"]), (1, []))
        c = CorreoTorneos.objects.get(envio__isnull=False)
        self.assertEqual((c.jugador, c.estado, c.validado_por), (self.ana, "VALIDADO", self.u_pablo))
        self.assertTrue(c.contenido["actualizacion"])
        self.assertEqual(mensual.enviar_validados(), 1)
        m = mail.outbox[0]
        self.assertEqual(m.to, ["familia.ana@x.es"])
        self.assertTrue(m.subject.startswith("Updated calendar · Ana Pérez's tournaments in "), m.subject)
        self.assertIn("Here is the updated calendar", m.body)
        self.assertIn("Mínimo 3 jugadores", m.body)
        self.assertEqual(m.attachments[0][2], "application/pdf")
        # Dirección se entera.
        self.assertTrue(Aviso.objects.filter(para_direccion=True, titulo__contains="calendario de torneos a Grupo turquesa").exists())
        # Y en la pantalla, cómo ha ido.
        envio = self.api(self.u_pablo).get(self.URL).data["envios"][0]
        self.assertEqual((envio["n"], envio["enviados"], envio["fallidos"]), (1, 1, 0))
        self.assertEqual(envio["filas"][0]["nombre"], "Ana Pérez")
        # Santi no ve los envíos del grupo de Pablo.
        self.assertEqual(self.api(self.u_santi).get(self.URL).data["envios"], [])

    def test_un_segundo_clic_no_lo_manda_dos_veces(self):
        self.assertEqual(self.api(self.u_pablo).post(self.URL, {"grupo": self.turquesa}, format="json").status_code, 200)
        r = self.api(self.u_dir).post(self.URL, {"grupo": self.turquesa}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("acaba de salir", r.data["detail"])
        EnvioGrupo.objects.update(creado_en=EnvioGrupo.objects.get().creado_en - timedelta(minutes=3))
        self.assertEqual(self.api(self.u_dir).post(self.URL, {"grupo": self.turquesa}, format="json").status_code, 200)
        self.assertEqual(CorreoTorneos.objects.filter(jugador=self.ana).count(), 2)
        # Si lo manda dirección, no se avisa a sí misma.
        self.assertEqual(Aviso.objects.filter(para_direccion=True).count(), 1)

    def test_solo_a_su_grupo_y_a_quien_tiene_correo(self):
        r = self.api(self.u_pablo).post(self.URL, {"grupo": self.naranja}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.api(self.u_santi).post(self.URL, {"grupo": self.naranja}, format="json")
        self.assertEqual(r.status_code, 400)  # Leo no tiene correo de la familia
        self.assertIn("Ninguna familia", r.data["detail"])
        self.assertFalse(EnvioGrupo.objects.exists())

    def test_no_se_mezcla_con_el_del_dia_1(self):
        mes = date.today().replace(day=1)
        self.api(self.u_pablo).post(self.URL, {"grupo": self.turquesa}, format="json")
        url = f"/api/torneos-correos/?mes={mes:%Y-%m}"
        self.assertEqual(self.api(self.u_dir).get(url).data["filas"], [])
        # El del día 1 se sigue preparando aunque ya le haya llegado uno al grupo.
        self.assertEqual(mensual.generar(mes), 2)
        self.assertEqual(len(self.api(self.u_dir).get(url).data["filas"]), 2)
        # Uno del grupo no vuelve a «Por validar».
        c = CorreoTorneos.objects.get(envio__isnull=False)
        r = self.api(self.u_pablo).post(f"/api/torneos-correos/{c.id}/recuperar/", {}, format="json")
        self.assertEqual(r.status_code, 400)
