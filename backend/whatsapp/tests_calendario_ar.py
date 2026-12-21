"""21/12/2026: en alto rendimiento, el calendario de torneos sale por WhatsApp
si la familia lo tiene, y por correo si no lo tiene o si no le llega. En
Competición de tardes, por correo como siempre. Nada de esto llama a Meta."""
from datetime import timedelta
from unittest import mock

from django.core import mail
from django.test import override_settings
from django.utils import timezone

from academy.models import Aviso, Escuela, Jugador
from torneos import mensual
from torneos.models import CorreoTorneos, Participante, Torneo

from . import servicio
from .models import Ajustes, Contacto, Mensaje
from .tests import MADRE, PADRE, Base

WA, CORREO = CorreoTorneos.Canal.WHATSAPP, CorreoTorneos.Canal.CORREO


class CalendarioPorWhatsAppTests(Base):
    def setUp(self):
        super().setUp()
        hoy = timezone.localdate()
        self.torneo = Torneo.objects.create(nombre="ITF J30 Silla", fecha_inicio=hoy + timedelta(days=3),
                                            fecha_fin=hoy + timedelta(days=6))
        Participante.objects.create(torneo=self.torneo, jugador=self.ana, nombre="Ana Pérez", certeza="CONFIRMADO")
        p = mock.patch.object(mensual, "pdf_de", return_value=("calendario.pdf", b"%PDF"))
        p.start()
        self.addCleanup(p.stop)

    def validado(self, jugador=None, quien=None):
        mensual.generar()
        c = CorreoTorneos.objects.get(jugador=jugador or self.ana)
        mensual.validar(c, quien or self.u_santi)
        return c

    def fila(self):
        mensual.generar()  # el del mes, si aún no estaba (no duplica)
        return self.api(self.u_santi).get("/api/torneos-correos/").data["filas"][0]

    def falla(self, m, codigo=131049):
        servicio.apuntar_estado({"id": m.wamid, "status": "failed", "timestamp": "1766300000",
                                 "errors": [{"code": codigo, "title": "No se ha entregado"}]})

    def test_con_whatsapp_sale_solo_por_whatsapp(self):
        self.contacto()
        self.assertEqual(self.fila()["canal"], WA)
        c = self.validado()
        self.assertEqual(mensual.enviar_validados(), 1)
        c.refresh_from_db()
        self.assertEqual((c.estado, c.canal), ("ENVIADO", WA))
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(servicio.despachar_pendientes(), 1)
        (j,) = self.enviados()
        self.assertEqual((j["to"], j["template"]["name"]), (MADRE, "calendario_torneos_v1"))
        fila = self.fila()
        self.assertEqual((fila["canal"], fila["whatsapp"]["mensajes"][0]["estado"]), (WA, "ENVIADO"))

    def test_sin_movil_sale_por_correo(self):
        self.contacto(acepta=False)  # sin permiso no cuenta
        self.assertEqual(self.fila()["canal"], CORREO)
        c = self.validado()
        mensual.enviar_validados()
        c.refresh_from_db()
        self.assertEqual((c.estado, c.canal), ("ENVIADO", CORREO))
        self.assertEqual(mail.outbox[0].to, ["familia@x.es"])
        self.assertFalse(Mensaje.objects.exists())

    def test_sin_correo_pero_con_whatsapp_se_valida_y_sale(self):
        Jugador.objects.filter(pk=self.ana.pk).update(email="")
        self.contacto()
        c = self.validado()
        self.assertEqual(c.destinatarios, [])
        mensual.enviar_validados()
        servicio.despachar_pendientes()
        self.assertEqual((len(mail.outbox), len(self.enviados())), (0, 1))

    def test_sin_whatsapp_ni_correo_no_se_valida(self):
        Jugador.objects.filter(pk=self.ana.pk).update(email="")
        self.assertEqual(self.fila()["canal"], "")
        with self.assertRaisesMessage(mensual.CorreoError, "no tiene WhatsApp con permiso ni correo de la familia"):
            self.validado()

    def test_si_whatsapp_no_esta_activo_va_por_correo(self):
        """En prueba, a la familia no le llegaría nada: por correo, y sin WhatsApp simulado."""
        Ajustes.objects.update(modo=Ajustes.Modo.PRUEBA, telefonos_prueba=[PADRE])
        self.contacto()
        self.assertEqual(self.fila()["canal"], CORREO)
        c = self.validado()
        mensual.enviar_validados()
        c.refresh_from_db()
        self.assertEqual((c.canal, len(mail.outbox)), (CORREO, 1))
        self.assertFalse(Mensaje.objects.exists())

    def test_si_falla_el_whatsapp_sale_por_correo(self):
        self.contacto()
        c = self.validado()
        mensual.enviar_validados()
        servicio.despachar_pendientes()
        self.falla(Mensaje.objects.get())
        c.refresh_from_db()
        self.assertEqual((c.estado, c.canal), ("VALIDADO", CORREO))
        self.assertEqual(self.fila()["canal"], CORREO)
        aviso = Aviso.objects.get(usuario=self.u_santi, titulo__startswith="No ha llegado el WhatsApp")
        self.assertIn("Sale ahora por correo en su lugar.", aviso.mensaje)
        self.assertEqual(mensual.enviar_validados(), 1)
        c.refresh_from_db()
        self.assertEqual((c.estado, c.canal), ("ENVIADO", CORREO))
        self.assertEqual(mail.outbox[0].to, ["familia@x.es"])
        # El WhatsApp no se repite.
        self.assertEqual(Mensaje.objects.count(), 1)

    def test_si_meta_lo_rechaza_al_mandarlo_sale_por_correo(self):
        from .tests import RespuestaFalsa

        self.contacto()
        c = self.validado()
        mensual.enviar_validados()
        self.respuestas = [RespuestaFalsa({"error": {"code": 131026, "message": "No es de WhatsApp"}}, 400)]
        servicio.despachar_pendientes()
        self.assertEqual(Mensaje.objects.get().estado, "FALLIDO")
        mensual.enviar_validados()
        c.refresh_from_db()
        self.assertEqual((c.estado, c.canal, len(mail.outbox)), ("ENVIADO", CORREO, 1))

    def test_si_falla_y_no_tiene_correo_se_avisa_una_vez(self):
        Jugador.objects.filter(pk=self.ana.pk).update(email="")
        self.contacto()
        c = self.validado()
        mensual.enviar_validados()
        servicio.despachar_pendientes()
        self.falla(Mensaje.objects.get())
        self.assertEqual(mensual.enviar_validados(), 0)
        self.assertEqual(mensual.enviar_validados(), 0)
        c.refresh_from_db()
        self.assertEqual(c.estado, "VALIDADO")
        self.assertIn("No le ha llegado por WhatsApp y no tiene correo de la familia", c.envio_error)
        self.assertEqual(Aviso.objects.filter(titulo__startswith="No ha salido el calendario").count(), 1)
        self.assertEqual(len(mail.outbox), 0)

    def test_con_dos_moviles_basta_con_que_llegue_a_uno(self):
        self.contacto()
        self.contacto(PADRE, "Padre")
        c = self.validado()
        mensual.enviar_validados()
        servicio.despachar_pendientes()
        self.falla(Mensaje.objects.get(telefono=MADRE))
        c.refresh_from_db()
        self.assertEqual((c.estado, c.canal), ("ENVIADO", WA))
        self.assertIn("Le sigue saliendo al otro móvil", Aviso.objects.get(usuario=self.u_santi, titulo__startswith="No ha llegado").mensaje)
        self.falla(Mensaje.objects.get(telefono=PADRE))
        c.refresh_from_db()
        self.assertEqual((c.estado, c.canal), ("VALIDADO", CORREO))

    def test_si_se_anula_sale_por_correo(self):
        """Se quita el permiso mientras espera en la cola."""
        self.contacto()
        c = self.validado()
        mensual.enviar_validados()
        Contacto.objects.update(acepta=False)
        servicio.despachar_pendientes()
        self.assertEqual(Mensaje.objects.get().estado, "ANULADO")
        mensual.enviar_validados()
        c.refresh_from_db()
        self.assertEqual((c.estado, c.canal, len(mail.outbox)), ("ENVIADO", CORREO, 1))

    @override_settings(WHATSAPP_APP_SECRET="secreto", WHATSAPP_VERIFY_TOKEN="verifica")
    def test_si_en_un_dia_no_le_llega_sale_por_correo(self):
        self.contacto()
        c = self.validado()
        mensual.enviar_validados()
        servicio.despachar_pendientes()
        manana = timezone.now() + timedelta(hours=25)
        self.assertEqual(mensual.por_correo_los_que_no_llegan(timezone.now() + timedelta(hours=23)), 0)
        self.assertEqual(mensual.por_correo_los_que_no_llegan(manana), 1)
        self.assertEqual(mensual.por_correo_los_que_no_llegan(manana), 0)  # ya va por correo
        mensual.enviar_validados()
        c.refresh_from_db()
        self.assertEqual((c.estado, c.canal, len(mail.outbox)), ("ENVIADO", CORREO, 1))

    @override_settings(WHATSAPP_APP_SECRET="secreto", WHATSAPP_VERIFY_TOKEN="verifica")
    def test_si_le_ha_llegado_no_sale_el_correo(self):
        self.contacto()
        self.validado()
        mensual.enviar_validados()
        servicio.despachar_pendientes()
        servicio.apuntar_estado({"id": Mensaje.objects.get().wamid, "status": "delivered", "timestamp": "1766300000"})
        self.assertEqual(mensual.por_correo_los_que_no_llegan(timezone.now() + timedelta(days=3)), 0)

    @override_settings(WHATSAPP_APP_SECRET="", WHATSAPP_VERIFY_TOKEN="")
    def test_sin_avisos_de_entrega_no_se_da_por_perdido(self):
        self.contacto()
        self.validado()
        mensual.enviar_validados()
        servicio.despachar_pendientes()
        self.assertEqual(mensual.por_correo_los_que_no_llegan(timezone.now() + timedelta(days=3)), 0)

    def test_al_grupo_tambien_los_que_solo_tienen_whatsapp(self):
        Jugador.objects.filter(pk=self.ana.pk).update(email="")
        self.contacto()
        grupo = next(iter(mensual.grupos_para(self.u_santi)))
        r = self.api(self.u_santi).get(f"/api/torneos-correos/grupo/?grupo={grupo}").data
        self.assertEqual(r["elegido"]["jugadores"][0]["canal"], WA)
        envio, n, sin = mensual.mandar_al_grupo(self.u_santi, grupo)
        self.assertEqual((n, sin), (1, []))
        mensual.enviar_validados()
        servicio.despachar_pendientes()
        self.assertEqual(self.enviados()[0]["template"]["name"], "calendario_torneos_actualizado_v1")
        self.assertEqual(len(mail.outbox), 0)

    def test_a_un_jugador_que_solo_tiene_whatsapp(self):
        Jugador.objects.filter(pk=self.ana.pk).update(email="")
        self.contacto()
        r = self.api(self.u_santi).get(f"/api/torneos-correos/jugador/{self.ana.pk}/")
        self.assertEqual(r.data["canal"], WA)
        r = self.api(self.u_santi).post(f"/api/torneos-correos/jugador/{self.ana.pk}/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        mensual.enviar_validados()
        self.assertEqual(servicio.despachar_pendientes(), 1)
        self.assertEqual(len(mail.outbox), 0)

    def test_tardes_sigue_por_correo_y_ademas_whatsapp(self):
        """«Todo esto aplica solo a alto rendimiento»: en tardes, como antes."""
        tardes = Escuela.objects.create(nombre="Competición de tardes", solo_informes=True)
        leo = Jugador.objects.create(nombre="Leo Tardes", escuela=tardes, activo=False, email="leo@x.es")
        Participante.objects.create(torneo=self.torneo, jugador=leo, nombre="Leo Tardes", certeza="CONFIRMADO")
        self.contacto(jugador=leo)
        self.assertEqual(mensual.canal_previsto(leo), CORREO)
        c = self.validado(leo, self.u_dir)
        mensual.enviar_validados()
        c.refresh_from_db()
        self.assertEqual((c.estado, c.canal), ("ENVIADO", CORREO))
        self.assertEqual(mail.outbox[-1].to, ["leo@x.es"])
        self.assertEqual(Mensaje.objects.get().correo_torneos, c)
