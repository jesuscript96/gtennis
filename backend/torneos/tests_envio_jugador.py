"""16/12/2026 (Iván): que cualquier jugador que haya pasado por la app pueda
recibir su calendario de torneos, aunque ya no entrene. Desde su página, su
head coach o dirección se lo mandan a su familia y solo a ella."""
from datetime import date, timedelta
from unittest import mock

from django.core import mail
from django.test import override_settings

from academy.models import Jugador
from evaluaciones.models import DatosInforme

from . import mensual
from .models import CorreoTorneos, EnvioGrupo, NormasTorneos, Participante, Torneo
from .tests_jugador_y_correo import PDF_FALSO, Base


@override_settings(EMAIL_HOST="smtp.prueba", CORREO_GMAIL="", DEFAULT_FROM_EMAIL="gestion@gtennis.com")
class EnvioAUnJugadorTests(Base):
    def setUp(self):
        super().setUp()
        # Como Arrow: de baja desde hace un mes, de la columna de Mario (grupo de Santi).
        self.arrow = Jugador.objects.create(nombre="Arrow", entrenador_responsable=self.mario,
                                            email="familia.arrow@x.es", fecha_baja=date.today() - timedelta(days=25))
        NormasTorneos.objects.create(texto="- Mínimo 3 jugadores")
        for p in (mock.patch("torneos.pdf.foto_de", return_value=""),
                  mock.patch("torneos.pdf.generar", return_value=PDF_FALSO)):
            p.start()
            self.addCleanup(p.stop)

    def url(self, j):
        return f"/api/torneos-correos/jugador/{j.id}/"

    def apuntar_de_baja(self, u):
        r = self.api(u).post("/api/torneos-participantes/apuntar/",
                             {"torneo": self.t.id, "jugadores": [self.arrow.id], "con_baja": True}, format="json")
        self.assertEqual(r.data["apuntados"], 1, r.data)

    def test_santi_apunta_al_de_baja_y_le_manda_el_calendario(self):
        Participante.objects.create(torneo=self.t, jugador=self.ana, nombre="Ana Pérez")
        self.apuntar_de_baja(self.u_santi)
        c = self.api(self.u_santi)
        v = c.get(self.url(self.arrow))
        self.assertEqual(v.status_code, 200, v.data)
        self.assertEqual((v.data["n_torneos"], v.data["por_confirmar"], v.data["de_baja"]), (1, 1, True))
        self.assertEqual(v.data["destinatarios"][0]["email"], "familia.arrow@x.es")
        self.assertIn("ITF J30 Silla", v.data["html"])
        self.assertFalse(CorreoTorneos.objects.exists())  # Verlo no manda nada.
        r = c.post(self.url(self.arrow), {}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(mensual.enviar_validados(), 1)
        # Solo a su familia, con el PDF y las normas.
        self.assertEqual(len(mail.outbox), 1)
        m = mail.outbox[0]
        self.assertEqual(m.to, ["familia.arrow@x.es"])
        self.assertTrue(m.subject.startswith("Torneos de "), m.subject)
        self.assertIn("Mínimo 3 jugadores", m.body)
        self.assertEqual(m.attachments[0][2], "application/pdf")
        # Sigue de baja.
        self.arrow.refresh_from_db()
        self.assertEqual(self.arrow.fecha_baja, date.today() - timedelta(days=25))

    def test_al_jugador_si_asi_se_ha_elegido(self):
        """18/12/2026: el calendario, a los padres, al jugador o a los dos."""
        self.apuntar_de_baja(self.u_dir)
        Jugador.objects.filter(pk=self.arrow.pk).update(calendarios_a="JUGADOR")
        c = self.api(self.u_santi)
        v = c.get(self.url(self.arrow)).data
        self.assertEqual((v["calendarios_a"], v["destinatarios"]), ("JUGADOR", []))
        r = c.post(self.url(self.arrow), {}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("correo del jugador", str(r.data))
        # El que se escribe al mandarlo se queda como suyo; el de los padres, igual.
        r = c.post(self.url(self.arrow), {"destinatarios": [{"email": "arrow@x.es", "quien": "Jugador"}]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        mensual.enviar_validados()
        self.assertEqual(mail.outbox[0].to, ["arrow@x.es"])
        self.arrow.refresh_from_db()
        self.assertEqual((self.arrow.email, self.arrow.email_jugador), ("familia.arrow@x.es", "arrow@x.es"))

    def test_el_segundo_dice_que_es_una_actualizacion(self):
        self.apuntar_de_baja(self.u_dir)
        c = self.api(self.u_dir)
        c.post(self.url(self.arrow), {}, format="json")
        mensual.enviar_validados()
        CorreoTorneos.objects.update(validado_en=CorreoTorneos.objects.get().validado_en - timedelta(minutes=3))
        self.assertTrue(c.get(self.url(self.arrow)).data["asunto"].startswith("Calendario actualizado"))
        self.assertEqual(c.post(self.url(self.arrow), {}, format="json").status_code, 200)
        mensual.enviar_validados()
        self.assertTrue(mail.outbox[1].subject.startswith("Calendario actualizado"))

    def test_santi_e_ivan_a_la_vez_no_lo_mandan_dos_veces(self):
        self.apuntar_de_baja(self.u_santi)
        self.assertEqual(self.api(self.u_santi).post(self.url(self.arrow), {}, format="json").status_code, 200)
        r = self.api(self.u_dir).post(self.url(self.arrow), {}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("lo ha mandado santi", r.data["detail"])
        self.assertEqual((CorreoTorneos.objects.count(), EnvioGrupo.objects.count()), (1, 1))

    def test_si_fallo_se_puede_volver_a_mandar_enseguida(self):
        self.apuntar_de_baja(self.u_dir)
        c = self.api(self.u_dir)
        c.post(self.url(self.arrow), {}, format="json")
        CorreoTorneos.objects.update(envio_error="buzón lleno")
        self.assertEqual(c.get(f"/api/torneos/jugador/{self.arrow.id}/").data["calendario"]["ultimo"]["envio_error"],
                         "buzón lleno")
        self.assertEqual(c.post(self.url(self.arrow), {}, format="json").status_code, 200)

    def test_quien_puede(self):
        self.apuntar_de_baja(self.u_dir)
        # Otro head coach y los entrenadores, no; y ni siquiera ven el botón.
        for u in (self.u_pablo, self.u_blas):
            for r in (self.api(u).get(self.url(self.arrow)), self.api(u).post(self.url(self.arrow), {}, format="json")):
                self.assertEqual(r.status_code, 403)
            self.assertIsNone(self.api(u).get(f"/api/torneos/jugador/{self.arrow.id}/").data["calendario"])
        for u in (self.u_santi, self.u_dir):
            d = self.api(u).get(f"/api/torneos/jugador/{self.arrow.id}/").data["calendario"]
            self.assertEqual((d["n_torneos"], d["ultimo"]), (1, None))
        self.assertFalse(CorreoTorneos.objects.exists())

    def test_la_pagina_dice_cuando_se_mando_y_quien(self):
        self.apuntar_de_baja(self.u_santi)
        self.api(self.u_santi).post(self.url(self.arrow), {}, format="json")
        url = f"/api/torneos/jugador/{self.arrow.id}/"
        u = self.api(self.u_dir).get(url).data["calendario"]["ultimo"]
        self.assertEqual((u["estado"], u["por"]), ("VALIDADO", "santi"))
        mensual.enviar_validados()
        self.assertEqual(self.api(self.u_dir).get(url).data["calendario"]["ultimo"]["estado"], "ENVIADO")
        # Y queda en el historial de «Correos a familias».
        envios = self.api(self.u_santi).get("/api/torneos-correos/grupo/").data["envios"]
        self.assertEqual([(e["grupo_nombre"], e["n"], e["enviados"]) for e in envios], [("Arrow", 1, 1)])
        self.assertEqual(self.api(self.u_pablo).get("/api/torneos-correos/grupo/").data["envios"], [])

    def test_sin_torneos_en_esas_fechas(self):
        lejos = date.today() + timedelta(days=200)
        t = Torneo.objects.create(nombre="Lejos", fecha_inicio=lejos, fecha_fin=lejos + timedelta(days=3))
        Participante.objects.create(torneo=t, jugador=self.arrow, nombre="Arrow")
        r = self.api(self.u_dir).post(self.url(self.arrow), {}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("no tiene torneos en", r.data["detail"])
        self.assertEqual(self.api(self.u_dir).get(self.url(self.arrow)).data["n_torneos"], 0)

    def test_sin_correo_se_escribe_y_se_queda_en_la_ficha(self):
        Participante.objects.create(torneo=self.t, jugador=self.leo, nombre="Leo")
        c = self.api(self.u_santi)
        r = c.post(self.url(self.leo), {}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("no tiene WhatsApp con permiso ni correo de la familia", r.data["detail"])
        r = c.post(self.url(self.leo), {"destinatarios": [{"email": "no-es-un-correo"}]}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(c.post(self.url(self.leo), {"destinatarios": "x"}, format="json").status_code, 400)
        self.assertFalse(EnvioGrupo.objects.exists())
        r = c.post(self.url(self.leo), {"destinatarios": [{"email": "padre.leo@x.es"}]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.leo.refresh_from_db()
        self.assertEqual(self.leo.email, "padre.leo@x.es")
        mensual.enviar_validados()
        self.assertEqual(mail.outbox[0].to, ["padre.leo@x.es"])

    def test_en_ingles_y_sin_tocar_el_del_dia_1(self):
        DatosInforme.objects.create(jugador=self.ana, idioma="EN")
        Participante.objects.create(torneo=self.t, jugador=self.ana, nombre="Ana Pérez")
        mes = date.today().replace(day=1)
        mensual.generar(mes)
        v = self.api(self.u_pablo).get(self.url(self.ana)).data
        self.assertEqual((v["idioma"], v["mes_por_validar"]), ("EN", mes))
        self.assertTrue(v["asunto"].startswith("Ana Pérez's tournaments"))
        self.api(self.u_pablo).post(self.url(self.ana), {}, format="json")
        self.assertEqual(CorreoTorneos.objects.get(envio__isnull=True).estado, "PENDIENTE")
        self.assertEqual(mensual.generar(mes), 0)
