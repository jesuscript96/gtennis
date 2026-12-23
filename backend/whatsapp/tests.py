"""15/12/2026: los informes y el calendario de torneos también por WhatsApp.
Nada de esto llama a Meta: la red está simulada."""
import hashlib
import hmac
import json
from datetime import datetime, timedelta
from io import StringIO
from unittest import mock

import requests
from django.core import mail
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from academy.models import Aviso, Coach, Entrenador, Jugador
from evaluaciones import informes
from evaluaciones.models import DatosInforme, Evaluacion, Informe
from torneos import mensual
from torneos.models import CorreoTorneos, Participante, Torneo
from users.models import User

from . import meta, plantillas, servicio, voz
from .models import Ajustes, Contacto, ContactoEntrenador, Mensaje, Recibido
from .telefonos import TelefonoMalo, bonito, normalizar, sugerido

MADRE, PADRE = "34600112233", "34611223344"
MEDIODIA = timezone.make_aware(datetime(2026, 12, 15, 12, 0))


class TelefonosTests(SimpleTestCase):
    def test_los_deja_en_internacional(self):
        for texto in ("600 11 22 33", "+34 600-112-233", "0034600112233", "34600112233", "(600) 112.233"):
            self.assertEqual(normalizar(texto), MADRE, texto)
        self.assertEqual(normalizar("+86 138 0013 8000"), "8613800138000")
        self.assertEqual(normalizar("0044 7911 123456"), "447911123456")

    def test_los_que_no_valen_dicen_por_que(self):
        for texto, motivo in (("", "Pon el"), ("961 81 46 55", "fijo"), ("60011223", "prefijo"),
                              ("+34 6001122", "9 cifras"), ("7911123456", "prefijo"), ("+1234", "completo")):
            with self.assertRaisesMessage(TelefonoMalo, motivo):
                normalizar(texto)
        self.assertEqual(sugerido("madre 600112233 / padre 611223344"), "")

    def test_se_leen_bien(self):
        self.assertEqual(bonito(MADRE), "+34 600 11 22 33")
        self.assertEqual(bonito("447911123456"), "+447911123456")


class PlantillasTests(SimpleTestCase):
    def test_cumplen_lo_que_pide_meta(self):
        for p in plantillas.TODAS.values():
            # A las familias y a los inscritos, en su idioma; a los entrenadores y responsables, en español.
            self.assertEqual(set(p.cuerpo), {"ES"} if p in plantillas.A_ENTRENADORES + plantillas.A_RESPONSABLES else {"ES", "EN"})
            self.assertLessEqual(len(p.botones), 3)
            self.assertTrue(all(len(b) <= 25 for b in p.botones))
            for i, cuerpo in p.cuerpo.items():
                with self.subTest(p.nombre, idioma=i):
                    self.assertLessEqual(len(cuerpo), 1024)
                    self.assertLessEqual(len(p.pie[i]), 60)
                    self.assertEqual(p.huecos(i), len(p.ejemplo[i]))
                    self.assertFalse(cuerpo.startswith("{{") or cuerpo.endswith("}}"))
                    self.assertRegex(p.nombre, r"^[a-z0-9_]+$")
                    self.assertNotIn("{{", p.texto(i, p.ejemplo[i]))


class RespuestaFalsa:
    def __init__(self, datos, estado=200):
        self.datos, self.status_code, self.ok = datos, estado, estado < 400

    def json(self):
        return self.datos


@override_settings(EMAIL_HOST="smtp.prueba", CORREO_GMAIL="", DEFAULT_FROM_EMAIL="gestion@gtennis.com",
                   ANTHROPIC_API_KEY="", GOOGLE_SERVICE_ACCOUNT_JSON="", WHATSAPP_TOKEN="clave", WHATSAPP_PHONE_ID="111",
                   WHATSAPP_CUENTA_ID="222", WHATSAPP_APP_ID="333", WHATSAPP_APP_SECRET="secreto",
                   WHATSAPP_VERIFY_TOKEN="verifica")
class Base(TestCase):
    def setUp(self):
        self.ent = Entrenador.objects.create(nombre="Patricio")
        self.u_dir = User.objects.create_user(username="dir", password="x", role=User.Role.SUPERADMIN, first_name="Sergio")
        self.u_adm = User.objects.create_user(username="mireia", password="x", role=User.Role.ADMINISTRACION)
        self.u_santi = User.objects.create_user(username="santi", password="x", role=User.Role.COACH,
                                                email="santi@gtennis.com")
        Coach.objects.create(nombre="Santi", user=self.u_santi, color="naranja").entrenadores.set([self.ent])
        self.ana = Jugador.objects.create(nombre="Ana Pérez", entrenador_responsable=self.ent, email="familia@x.es",
                                          telefono="600 11 22 33")
        self.inf = Informe.objects.create(
            jugador=self.ana, tenis=Evaluacion.objects.create(jugador=self.ana, evaluador=self.u_dir, estado="TERMINADA"),
            estado="VALIDADO", validado_en=timezone.now(), destinatarios=[{"email": "familia@x.es", "quien": "Madre"}])
        self.ajustes = Ajustes.objects.create(modo=Ajustes.Modo.ACTIVO, envia_informes=True)
        self.peticiones, self.respuestas = [], []
        for p in (mock.patch.object(informes, "pdf_de", return_value=("Ana.pdf", b"%PDF")),
                  mock.patch.object(servicio, "cuando_toca", side_effect=lambda a=None: a or timezone.now()),
                  mock.patch("whatsapp.meta.requests.request", side_effect=self._meta)):
            p.start()
            self.addCleanup(p.stop)

    def _meta(self, metodo, url, **kw):
        self.peticiones.append((metodo, url.split("/v25.0/")[1], kw))
        if url.endswith("/media"):
            return RespuestaFalsa({"id": f"pdf{len(self.peticiones)}"})
        if self.respuestas:
            r = self.respuestas.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
        return RespuestaFalsa({"messages": [{"id": f"wamid.{len(self.peticiones)}"}]})

    def contacto(self, telefono=MADRE, quien="Madre", acepta=True, jugador=None):
        return Contacto.objects.create(jugador=jugador or self.ana, telefono=telefono, quien=quien, acepta=acepta)

    def api(self, u):
        c = APIClient()
        c.force_authenticate(u)
        return c

    def enviados(self):
        return [kw["json"] for _, ruta, kw in self.peticiones if ruta == "111/messages"]

    def enviar_informe(self):
        informes.enviar(self.inf, self.u_dir)
        servicio.despachar_pendientes()
        return Mensaje.objects.filter(tipo="INFORME").order_by("pk")


class InformeTests(Base):
    def test_sale_el_correo_y_el_whatsapp_con_el_mismo_pdf(self):
        self.contacto()
        self.contacto(PADRE, "Padre")
        ms = self.enviar_informe()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual([m.estado for m in ms], ["ENVIADO", "ENVIADO"])
        # El PDF de padre y madre se sube una vez.
        self.assertEqual([r for _, r, _ in self.peticiones], ["111/media", "111/messages", "111/messages"])
        j = self.enviados()[0]
        self.assertEqual((j["to"], j["type"]), (MADRE, "template"))
        self.assertEqual((j["template"]["name"], j["template"]["language"]), ("informe_jugador_v1", {"code": "es"}))
        self.assertEqual(j["template"]["components"][0]["parameters"][0]["document"], {"id": "pdf1", "filename": "Ana.pdf"})
        self.assertEqual(j["template"]["components"][1]["parameters"], [{"type": "text", "text": "Ana Pérez"}])
        self.assertIn("el informe de Ana Pérez", ms[0].texto)
        self.assertEqual(self.peticiones[0][2]["headers"]["Authorization"], "Bearer clave")

    def test_en_el_idioma_de_la_familia(self):
        DatosInforme.objects.create(jugador=self.ana, idioma="EN")
        self.contacto()
        self.enviar_informe()
        self.assertEqual(self.enviados()[0]["template"]["language"], {"code": "en"})

    def test_va_a_quien_se_ha_elegido(self):
        """18/12/2026: a los padres, al jugador o a los dos, y cada cosa por su lado."""
        self.contacto()
        Contacto.objects.create(jugador=self.ana, telefono=PADRE, de="JUGADOR", acepta=True)
        for a, moviles in (("PADRES", [MADRE]), ("JUGADOR", [PADRE]), ("AMBOS", [MADRE, PADRE])):
            self.ana.informes_a = a
            self.assertEqual([c.telefono for c in servicio.contactos_de(self.ana, "INFORME")], moviles)
            self.assertEqual([c.telefono for c in servicio.contactos_de(self.ana, "CALENDARIO")], [MADRE])
        Jugador.objects.filter(pk=self.ana.pk).update(informes_a="JUGADOR", email_jugador="ana@x.es")
        self.inf.refresh_from_db()
        d = self.api(self.u_dir).get(f"/api/informes/{self.inf.id}/").data
        self.assertEqual([c["quien"] for c in d["whatsapp"]["contactos"]], ["Jugador"])
        self.inf = Informe.objects.get(pk=self.inf.pk)
        self.assertEqual([(m.telefono, m.quien) for m in self.enviar_informe()], [(PADRE, "Jugador")])

    def test_si_se_cambia_a_quien_va_mientras_espera_no_sale(self):
        self.contacto()
        informes.enviar(self.inf, self.u_dir)
        Jugador.objects.filter(pk=self.ana.pk).update(informes_a="JUGADOR")
        servicio.despachar_pendientes()
        self.assertEqual(Mensaje.objects.get().estado, "ANULADO")
        self.assertEqual(self.peticiones, [])

    def test_sin_permiso_o_de_baja_no_se_le_escribe(self):
        self.contacto(acepta=False)
        c = self.contacto(PADRE, "Padre")
        c.baja_en = timezone.now()
        c.save()
        self.assertFalse(self.enviar_informe().exists())
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(self.peticiones, [])

    def test_si_retira_el_permiso_mientras_espera_no_sale(self):
        c = self.contacto()
        informes.enviar(self.inf, self.u_dir)
        c.delete()
        servicio.despachar_pendientes()
        self.assertEqual(Mensaje.objects.get().estado, "ANULADO")
        self.assertEqual(self.peticiones, [])

    def test_si_el_informe_se_reabre_antes_de_salir_se_anula(self):
        self.contacto()
        informes.enviar(self.inf, self.u_dir)
        informes.reabrir(self.inf, self.u_dir)
        servicio.despachar_pendientes()
        self.assertEqual(Mensaje.objects.get().estado, "ANULADO")
        self.assertEqual(self.enviados(), [])

    def test_un_doble_clic_no_lo_manda_dos_veces(self):
        self.contacto()
        informes.enviar(self.inf, self.u_dir)
        informes.enviar(self.inf, self.u_dir)
        self.assertEqual(Mensaje.objects.count(), 1)

    def test_si_whatsapp_se_rompe_el_correo_sale_igual(self):
        self.contacto()
        with mock.patch.object(servicio, "_encolar", side_effect=RuntimeError("pum")), self.assertLogs("whatsapp.servicio"):
            informes.enviar(self.inf, self.u_dir)
        self.inf.refresh_from_db()
        self.assertIsNotNone(self.inf.enviado_en)
        self.assertEqual(len(mail.outbox), 1)

    def test_la_prueba_por_correo_no_manda_whatsapp(self):
        self.contacto()
        informes.enviar_prueba(self.inf, "yo@x.es")
        self.assertFalse(Mensaje.objects.exists())

    def test_la_pantalla_del_informe_dice_como_ha_ido(self):
        self.contacto()
        self.enviar_informe()
        w = self.api(self.u_dir).get(f"/api/informes/{self.inf.id}/").data["whatsapp"]
        self.assertEqual(w["contactos"], [{"quien": "Madre", "telefono": "+34 600 11 22 33"}])
        self.assertEqual([(m["quien"], m["estado"]) for m in w["mensajes"]], [("Madre", "ENVIADO")])

    def test_al_enviarlo_la_respuesta_ya_lo_trae(self):
        self.contacto()
        r = self.api(self.u_dir).post(f"/api/informes/{self.inf.id}/enviar/", {}, format="json")
        self.assertEqual([m["estado"] for m in r.data["whatsapp"]["mensajes"]], ["PENDIENTE"], r.data)

    def test_quien_no_lo_puede_enviar_no_ve_el_movil(self):
        u = User.objects.create_user(username="evalua", password="x", role=User.Role.ENTRENADOR)
        self.inf.tenis.evaluador = u
        self.inf.tenis.save()
        self.contacto()
        r = self.api(u).get(f"/api/informes/{self.inf.id}/")
        if r.status_code == 200:  # si no entra, tampoco lo ve
            self.assertEqual(r.data["whatsapp"]["contactos"][0]["telefono"], "")


class ModosTests(Base):
    def test_en_simulacion_no_sale_nada(self):
        Ajustes.objects.update(modo="SIMULACION")
        self.contacto()
        self.assertEqual([m.estado for m in self.enviar_informe()], ["SIMULADO"])
        self.assertEqual(self.peticiones, [])

    def test_de_fabrica_va_en_simulacion_y_solo_los_calendarios(self):
        Ajustes.objects.all().delete()
        self.contacto()
        self.assertEqual(servicio.modo(), "SIMULACION")
        self.assertFalse(Ajustes.actuales().envia_informes)
        self.assertTrue(Ajustes.actuales().envia_calendarios)
        self.assertFalse(self.enviar_informe().exists())
        self.assertEqual(len(mail.outbox), 1)

    def test_sin_la_clave_todo_es_simulacion(self):
        self.contacto()
        with override_settings(WHATSAPP_TOKEN=""):
            self.assertEqual([m.estado for m in self.enviar_informe()], ["SIMULADO"])
            self.assertEqual(servicio.modo(), "SIMULACION")
        self.assertEqual(self.peticiones, [])

    def test_en_prueba_solo_a_los_telefonos_de_prueba(self):
        Ajustes.objects.update(modo="PRUEBA", telefonos_prueba=[PADRE])
        self.contacto()
        self.contacto(PADRE, "Padre")
        self.assertEqual([m.estado for m in self.enviar_informe()], ["SIMULADO", "ENVIADO"])
        self.assertEqual([j["to"] for j in self.enviados()], [PADRE])

    def test_una_prueba_con_datos_de_ejemplo(self):
        Ajustes.objects.update(modo="PRUEBA", telefonos_prueba=[PADRE])
        with mock.patch("torneos.pdf.generar", return_value=b"%PDF") as generar:
            r = self.api(self.u_dir).post("/api/whatsapp/prueba/", {
                "telefono": "611 22 33 44", "plantilla": "calendario_torneos_v1", "idioma": "EN"}, format="json")
        self.assertEqual((r.status_code, r.data["estado"]), (200, "ENVIADO"), r.data)
        meses = servicio._meses_de_muestra("EN")[2]
        self.assertIn(meses, r.data["texto"])
        self.assertEqual(self.enviados()[0]["type"], "template")
        self.assertEqual((generar.call_args.args[0]["nombre"], len(generar.call_args.args[1])), ("Ana Pérez", 3))
        r = self.api(self.u_dir).post("/api/whatsapp/prueba/", {
            "telefono": "600 11 22 33", "plantilla": "calendario_torneos_v1"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(len(self.enviados()), 1)


class MuestraTests(Base):
    def test_el_calendario_inventado_se_puede_hacer(self):
        for idioma in ("ES", "EN"):
            nombre, contenido = servicio.calendario_de_muestra(idioma)
            self.assertTrue(contenido.startswith(b"%PDF"))
            self.assertIn("Ana Pérez", nombre)

    def test_el_de_un_jugador_se_puede_hacer_sin_guardarlo(self):
        hoy = timezone.localdate()
        t = Torneo.objects.create(nombre="ITF J30 Silla", fecha_inicio=hoy + timedelta(days=3),
                                  fecha_fin=hoy + timedelta(days=6))
        Participante.objects.create(torneo=t, jugador=self.ana, nombre="Ana Pérez", certeza="CONFIRMADO")
        nombre, contenido = servicio._pdf(None, mensual.correo_de_uno(self.ana))
        self.assertTrue(contenido.startswith(b"%PDF"))
        self.assertIn("Ana Pérez", nombre)


class ApagadosTests(Base):
    """16/12/2026: de momento, solo los calendarios."""

    def test_sin_informes_solo_sale_el_correo(self):
        Ajustes.objects.update(envia_informes=False)
        self.contacto()
        self.assertFalse(self.enviar_informe().exists())
        self.assertEqual((len(mail.outbox), self.peticiones), (1, []))
        d = self.api(self.u_dir).get(f"/api/informes/{self.inf.pk}/").data
        self.assertEqual(d["whatsapp"]["contactos"], [])

    def test_lo_que_esperaba_no_sale_si_se_apaga(self):
        self.contacto()
        informes.enviar(self.inf, self.u_dir)
        Ajustes.objects.update(envia_informes=False)
        servicio.despachar_pendientes()
        m = Mensaje.objects.get()
        self.assertEqual((m.estado, self.peticiones), ("ANULADO", []))
        Mensaje.objects.update(estado="SIMULADO")
        r = self.api(self.u_dir).post(f"/api/whatsapp/mensajes/{m.pk}/reintentar/")
        self.assertEqual(r.status_code, 400)
        self.assertIn("apagados", str(r.data))

    def test_se_encienden_y_apagan_en_los_ajustes(self):
        url = "/api/whatsapp/ajustes/"
        r = self.api(self.u_dir).put(url, {"envia_informes": False}, format="json")
        self.assertEqual((r.data["envia_calendarios"], r.data["envia_informes"]), (True, False))
        r = self.api(self.u_dir).put(url, {"envia_calendarios": False}, format="json")
        self.assertEqual((r.data["envia_calendarios"], r.data["envia_informes"]), (False, False))
        self.assertEqual(self.api(self.u_adm).put(url, {"envia_informes": True}, format="json").status_code, 403)


class NocheTests(SimpleTestCase):
    def test_de_diez_de_la_noche_a_ocho_espera(self):
        h = lambda d, hh, mm=0: timezone.make_aware(datetime(2026, 12, d, hh, mm))  # noqa: E731
        for ahora, sale in ((h(15, 12), h(15, 12)), (h(15, 21, 59), h(15, 21, 59)), (h(15, 22), h(16, 8)),
                            (h(16, 0, 30), h(16, 8)), (h(16, 7, 59), h(16, 8)), (h(16, 8), h(16, 8))):
            self.assertEqual(servicio.cuando_toca(ahora), sale)


class FallosTests(Base):
    def error(self, codigo, estado=400, texto="x"):
        return RespuestaFalsa({"error": {"code": codigo, "message": texto}}, estado)

    def test_uno_pasajero_se_vuelve_a_intentar(self):
        self.contacto()
        self.respuestas = [self.error(131016, 503)]
        m = self.enviar_informe()[0]
        self.assertEqual((m.estado, m.intentos), ("PENDIENTE", 1))
        self.assertEqual(servicio.despachar_pendientes(), 0)  # aún no toca
        self.assertEqual(servicio.despachar_pendientes(timezone.now() + timedelta(minutes=2)), 1)
        m.refresh_from_db()
        self.assertEqual((m.estado, m.error), ("ENVIADO", ""))
        self.assertFalse(Aviso.objects.filter(titulo__startswith="No ha llegado").exists())

    def test_a_la_quinta_se_da_por_fallido(self):
        self.contacto()
        self.respuestas = [self.error(131016, 503) for _ in range(9)]
        self.enviar_informe()
        for i in range(8):
            servicio.despachar_pendientes(timezone.now() + timedelta(days=i + 1))
        m = Mensaje.objects.get()
        self.assertEqual((m.estado, m.intentos), ("FALLIDO", 5))

    def test_uno_definitivo_se_dice_a_quien_lo_mando(self):
        self.contacto()
        self.respuestas = [self.error(132001)]
        m = self.enviar_informe()[0]
        self.assertEqual((m.estado, m.codigo_error), ("FALLIDO", "132001"))
        a = Aviso.objects.get(usuario=self.u_dir, titulo="No ha llegado el WhatsApp de Ana Pérez")
        self.assertIn("aún no ha aprobado esta plantilla", a.mensaje)
        self.assertIn("Por correo sí ha salido", a.mensaje)

    def test_si_no_se_sabe_si_ha_salido_no_se_repite(self):
        self.contacto()
        self.respuestas = [requests.ReadTimeout()]
        m = self.enviar_informe()[0]
        self.assertEqual(m.estado, "FALLIDO")
        self.assertIn("Puede que sí le haya llegado", m.error)

    def test_si_el_servidor_se_para_a_medias(self):
        self.contacto()
        informes.enviar(self.inf, self.u_dir)
        Mensaje.objects.update(estado="ENVIANDO", cogido_en=timezone.now() - timedelta(minutes=11))
        servicio.despachar_pendientes()
        self.assertEqual(Mensaje.objects.get().estado, "FALLIDO")
        self.assertEqual(self.enviados(), [])

    def test_repetirlo_a_mano(self):
        self.contacto()
        self.respuestas = [self.error(131042)]
        m = self.enviar_informe()[0]
        url = f"/api/whatsapp/mensajes/{m.id}/reintentar/"
        self.assertEqual(self.api(self.u_dir).post(url).data["estado"], "PENDIENTE")
        servicio.despachar_pendientes()
        m.refresh_from_db()
        self.assertEqual(m.estado, "ENVIADO")
        self.assertEqual(self.api(self.u_dir).post(url).status_code, 400)  # ya ha salido


class CalendarioTests(Base):
    def setUp(self):
        super().setUp()
        hoy = timezone.localdate()
        t = Torneo.objects.create(nombre="ITF J30 Silla", fecha_inicio=hoy + timedelta(days=3),
                                  fecha_fin=hoy + timedelta(days=6))
        Participante.objects.create(torneo=t, jugador=self.ana, nombre="Ana Pérez", certeza="CONFIRMADO")
        p = mock.patch.object(mensual, "pdf_de", return_value=("calendario.pdf", b"%PDF"))
        p.start()
        self.addCleanup(p.stop)

    def test_sale_al_validarlo(self):
        self.contacto()
        mensual.generar()
        c = CorreoTorneos.objects.get(jugador=self.ana)
        mensual.validar(c, self.u_santi)
        self.assertEqual(mensual.enviar_validados(), 1)
        self.assertEqual(servicio.despachar_pendientes(), 1)
        j = self.enviados()[0]["template"]
        self.assertEqual(j["name"], "calendario_torneos_v1")
        self.assertEqual(j["components"][1]["parameters"][0]["text"], "Ana Pérez")
        m = Mensaje.objects.get()
        self.assertEqual((m.creado_por, m.correo_torneos), (self.u_santi, c))
        fila = self.api(self.u_santi).get("/api/torneos-correos/").data["filas"][0]
        self.assertEqual(fila["whatsapp"]["mensajes"][0]["estado"], "ENVIADO")

    def test_apagados_no_salen(self):
        Ajustes.objects.update(envia_calendarios=False)
        self.contacto()
        mensual.generar()
        mensual.validar(CorreoTorneos.objects.get(jugador=self.ana), self.u_santi)
        self.assertEqual(mensual.enviar_validados(), 1)
        self.assertFalse(Mensaje.objects.exists())
        fila = self.api(self.u_santi).get("/api/torneos-correos/").data["filas"][0]
        self.assertEqual(fila["whatsapp"], {"contactos": [], "mensajes": []})

    def test_de_prueba_el_de_un_jugador_de_verdad(self):
        """18/12/2026: a un teléfono de prueba, tal como le llegaría a su familia."""
        Ajustes.objects.update(modo="PRUEBA", telefonos_prueba=[PADRE])
        self.contacto()  # la familia de verdad: no le llega nada
        ContactoEntrenador.objects.create(entrenador=self.ent, telefono=PADRE, acepta=True)
        datos = {"telefono": "611 22 33 44", "jugador": self.ana.pk}
        r = self.api(self.u_dir).post("/api/whatsapp/prueba/", datos, format="json")
        self.assertEqual((r.status_code, r.data["tipo"], r.data["estado"]), (200, "PRUEBA", "ENVIADO"), r.data)
        (j,) = self.enviados()
        self.assertEqual((j["to"], j["template"]["name"]), (PADRE, "calendario_torneos_v1"))
        self.assertEqual(j["template"]["components"][1]["parameters"][0]["text"], "Ana Pérez")
        self.assertEqual(mensual.pdf_de.call_args.args[0].jugador, self.ana)
        # No cuenta como mandado, no sale ningún correo y quien prueba sigue siendo entrenador.
        self.assertEqual((CorreoTorneos.objects.count(), len(mail.outbox)), (0, 0))
        m = Mensaje.objects.get()
        self.assertIsNone(m.jugador)
        self.assertEqual(servicio._entrenador_de(PADRE, m), self.ent)

        for mal in ({**datos, "telefono": "600 11 22 33"}, {**datos, "jugador": 999999}, {**datos, "jugador": "x"}):
            self.assertEqual(self.api(self.u_dir).post("/api/whatsapp/prueba/", mal, format="json").status_code, 400)
        Participante.objects.all().delete()
        self.assertEqual(self.api(self.u_dir).post("/api/whatsapp/prueba/", datos, format="json").status_code, 400)
        self.assertEqual(self.api(self.u_santi).post("/api/whatsapp/prueba/", datos, format="json").status_code, 403)
        self.assertEqual(len(self.enviados()), 1)

    def test_el_del_grupo_dice_que_hay_cambios(self):
        self.contacto()
        grupo = next(iter(mensual.grupos_para(self.u_santi)))
        mensual.mandar_al_grupo(self.u_santi, grupo)
        mensual.enviar_validados()
        servicio.despachar_pendientes()
        self.assertEqual(self.enviados()[0]["template"]["name"], "calendario_torneos_actualizado_v1")

    def test_si_whatsapp_se_rompe_el_correo_queda_enviado(self):
        self.contacto()
        mensual.generar()
        mensual.validar(CorreoTorneos.objects.get(), self.u_santi)
        with mock.patch.object(servicio, "_encolar", side_effect=RuntimeError("pum")), self.assertLogs("whatsapp.servicio"):
            self.assertEqual(mensual.enviar_validados(), 1)
        self.assertEqual(CorreoTorneos.objects.get().estado, "ENVIADO")


class EscucharTests(Base):
    """La nota de voz se escucha en otro proceso, con el modelo de Whisper."""

    def corre(self, salida="", codigo=0):
        return mock.patch("whatsapp.voz.subprocess.run", return_value=mock.Mock(
            returncode=codigo, stdout=salida, stderr="Traceback: algo"))

    def test_lo_que_dice(self):
        with self.corre('{"texto": " Eva no viene ", "segundos": 4.2}\n') as run, \
                override_settings(WHISPER_MODELO="/modelos/whisper-small", WHISPER_PYTHON=""):
            self.assertEqual(voz.escuchar(b"ogg", "es", ["Eva Ruiz", "Lucca Bianchi"]), "Eva no viene")
        orden = run.call_args.args[0]
        self.assertEqual(orden[1:3], ["-I", str(voz.SCRIPT)])
        self.assertEqual(orden[4:], ["es", "/modelos/whisper-small", "G Tennis. Jugadores: Eva Ruiz, Lucca Bianchi."])

    def test_si_falla(self):
        with self.corre(codigo=-9), self.assertLogs("whatsapp", "ERROR"), self.assertRaises(voz.NoSeHaPodido) as e:
            voz.escuchar(b"ogg")
        self.assertFalse(e.exception.definitivo)
        with self.corre("nada"), self.assertRaises(voz.NoSeHaPodido):
            voz.escuchar(b"ogg")

    def test_si_es_muy_largo(self):
        with self.corre('{"largo": true, "segundos": 200}'), self.assertRaises(voz.NoSeHaPodido) as e:
            voz.escuchar(b"ogg")
        self.assertTrue(e.exception.definitivo)
        self.assertIn("más de 3 minutos", str(e.exception))

    def test_el_audio_se_baja_de_meta_con_la_clave(self):
        self.respuestas = [RespuestaFalsa({"url": "https://lookaside.fbsbx.com/whatsapp_business/attachments/?mid=7"})]
        with mock.patch("whatsapp.meta.requests.get", return_value=mock.Mock(ok=True, content=b"ogg")) as get:
            self.assertEqual(meta.bajar("audio7"), b"ogg")
        self.assertEqual(self.peticiones[-1][:2], ("GET", "audio7"))
        self.assertEqual(get.call_args.kwargs["headers"], {"Authorization": "Bearer clave"})

    def test_la_clave_solo_va_a_meta(self):
        self.respuestas = [RespuestaFalsa({"url": "https://otro.example.com/a.ogg"})]
        with mock.patch("whatsapp.meta.requests.get") as get, self.assertRaises(meta.MetaError):
            meta.bajar("audio7")
        get.assert_not_called()


class WebhookTests(Base):
    URL = "/api/whatsapp/webhook/"

    def setUp(self):
        super().setUp()
        self.contacto()

    def llama(self, valor, secreto="secreto", firma=None):
        cuerpo = json.dumps({"object": "whatsapp_business_account", "entry": [{"id": "222", "changes": [
            {"field": "messages", "value": {"metadata": {"phone_number_id": "111"}, **valor}}]}]}).encode()
        firma = firma or "sha256=" + hmac.new(secreto.encode(), cuerpo, hashlib.sha256).hexdigest()
        return self.client.post(self.URL, cuerpo, content_type="application/json", headers={"x-hub-signature-256": firma})

    def estado(self, wamid, status, **extra):
        return self.llama({"statuses": [{"id": wamid, "status": status, "timestamp": "1797336000", **extra}]})

    def escribe(self, texto, wamid="wamid.in1", telefono=MADRE, **extra):
        return self.llama({"contacts": [{"wa_id": telefono, "profile": {"name": "María"}}], "messages": [
            {"from": telefono, "id": wamid, "timestamp": str(int(timezone.now().timestamp())), "type": "text",
             "text": {"body": texto}, **extra}]})

    def test_el_alta_en_meta(self):
        r = self.client.get(self.URL, {"hub.mode": "subscribe", "hub.verify_token": "verifica", "hub.challenge": "123"})
        self.assertEqual((r.status_code, r.content, r["Content-Type"]), (200, b"123", "text/plain"))
        self.assertEqual(self.client.get(self.URL, {"hub.mode": "subscribe", "hub.verify_token": "otra"}).status_code, 403)
        with override_settings(WHATSAPP_VERIFY_TOKEN=""):
            self.assertEqual(self.client.get(self.URL, {"hub.mode": "subscribe", "hub.verify_token": ""}).status_code, 403)

    def test_sin_la_firma_de_meta_no_se_atiende(self):
        m = self.enviar_informe()[0]
        valor = {"statuses": [{"id": m.wamid, "status": "read"}]}
        self.assertEqual(self.llama(valor, secreto="otro").status_code, 403)
        self.assertEqual(self.llama(valor, firma="sha256=ñ").status_code, 403)
        with override_settings(WHATSAPP_APP_SECRET=""):
            self.assertEqual(self.llama(valor, secreto="").status_code, 403)
        m.refresh_from_db()
        self.assertEqual(m.estado, "ENVIADO")

    def test_entregado_y_leido_aunque_lleguen_desordenados(self):
        m = self.enviar_informe()[0]
        self.assertEqual(self.estado(m.wamid, "read").status_code, 200)
        self.estado(m.wamid, "delivered", pricing={"category": "utility"})
        self.estado(m.wamid, "sent")
        m.refresh_from_db()
        self.assertEqual((m.estado, m.categoria), ("LEIDO", "utility"))
        self.assertIsNotNone(m.entregado_en)
        self.assertEqual(self.estado("wamid.desconocido", "read").status_code, 200)

    def test_no_entregado_avisa_una_vez(self):
        m = self.enviar_informe()[0]
        for _ in range(2):
            self.estado(m.wamid, "failed", errors=[{"code": 131026, "title": "Message undeliverable"}])
        m.refresh_from_db()
        self.assertEqual(m.estado, "FALLIDO")
        self.assertIn("no tiene WhatsApp", m.error)
        self.assertEqual(Aviso.objects.filter(usuario=self.u_dir, titulo__startswith="No ha llegado").count(), 1)

    def test_si_contestan_se_responde_y_llega_por_correo(self):
        m = self.enviar_informe()[0]
        mail.outbox.clear()
        self.assertEqual(self.escribe("¿Podemos hablar?", context={"id": m.wamid}).status_code, 200)
        self.escribe("¿Podemos hablar?", context={"id": m.wamid})  # Meta lo repite
        self.escribe("Mañana mejor", wamid="wamid.in2")
        self.assertEqual(Recibido.objects.count(), 2)
        r = Recibido.objects.get(wamid="wamid.in1")
        self.assertEqual((r.jugador, r.respuesta_a, r.nombre_perfil), (self.ana, m, "María"))
        servicio.despachar_pendientes()
        textos = [j["text"]["body"] for j in self.enviados() if j["type"] == "text"]
        self.assertEqual(len(textos), 1)  # una respuesta automática al día
        self.assertIn("Este número solo manda los informes", textos[0])
        self.assertEqual(servicio.reenviar_recibidos(), 2)
        self.assertEqual(servicio.reenviar_recibidos(), 0)
        correo = mail.outbox[0]
        self.assertEqual(correo.to, ["gestion@gtennis.com", "santi@gtennis.com"])
        self.assertEqual(correo.subject, "WhatsApp de Madre (familia de Ana Pérez) · G Tenis")
        self.assertIn("¿Podemos hablar?", correo.body)

    def oye(self, wamid="wamid.voz1"):
        return self.llama({"contacts": [{"wa_id": MADRE, "profile": {"name": "María"}}], "messages": [
            {"from": MADRE, "id": wamid, "timestamp": str(int(timezone.now().timestamp())), "type": "audio",
             "audio": {"id": "audio7", "mime_type": "audio/ogg; codecs=opus", "voice": True}}]})

    def test_un_audio_de_la_familia_llega_por_correo_con_lo_que_dice(self):
        self.enviar_informe()
        mail.outbox.clear()
        with mock.patch.object(voz, "en_segundo_plano") as aparte:
            self.assertEqual(self.oye().status_code, 200)
        r = Recibido.objects.get(wamid="wamid.voz1")
        aparte.assert_called_once_with(r.pk, "es", ["Ana Pérez"])
        self.assertEqual(servicio.reenviar_recibidos(), 0)  # espera a saber lo que dice
        with mock.patch.object(meta, "bajar", return_value=b"ogg") as baja, \
                mock.patch.object(voz, "escuchar", return_value="¿Mañana a qué hora entrena Ana?") as oido:
            voz.transcribir(r, "es", ["Ana Pérez"])
        baja.assert_called_once_with("audio7")
        oido.assert_called_once_with(b"ogg", "es", ["Ana Pérez"])
        self.assertEqual(servicio.reenviar_recibidos(), 1)
        self.assertIn("ha mandado un audio por WhatsApp", mail.outbox[0].body)
        self.assertIn("¿Mañana a qué hora entrena Ana?", mail.outbox[0].body)
        r = self.api(self.u_dir).get("/api/whatsapp/mensajes/").data["recibidos"][0]
        self.assertEqual(r["texto"], "🎤 ¿Mañana a qué hora entrena Ana?")

    def test_si_no_se_ha_podido_escuchar_el_correo_sale_igual(self):
        with mock.patch.object(voz, "en_segundo_plano"):
            self.oye()
        self.assertEqual(servicio.reenviar_recibidos(), 0)
        with mock.patch("django.utils.timezone.now", return_value=timezone.now() + timedelta(minutes=8)):
            self.assertEqual(servicio.reenviar_recibidos(), 1)
        self.assertIn("[Ha mandado un audio; la aplicación no lo guarda]", mail.outbox[-1].body)

    def test_baja_y_alta(self):
        hermano = Jugador.objects.create(nombre="Leo Pérez", entrenador_responsable=self.ent)
        self.contacto(jugador=hermano)
        informes.enviar(self.inf, self.u_dir)
        self.escribe("Baja.")
        self.assertEqual(Contacto.objects.filter(telefono=MADRE, baja_en__isnull=True).count(), 0)
        self.assertEqual(Mensaje.objects.get(tipo="INFORME").estado, "ANULADO")
        servicio.despachar_pendientes()
        self.assertIn("no te mandaremos más", self.enviados()[-1]["text"]["body"])
        self.escribe("ALTA", wamid="wamid.in2")
        self.assertEqual(Contacto.objects.filter(telefono=MADRE, baja_en__isnull=True).count(), 2)

    def test_hablar_de_la_baja_no_da_de_baja(self):
        self.escribe("Ana está de baja por el tobillo")
        self.assertIsNone(Contacto.objects.get().baja_en)

    def test_una_foto_y_un_emoji(self):
        self.llama({"messages": [{"from": MADRE, "id": "f", "type": "image", "image": {"caption": "mira"}, "timestamp": "1"},
                                 {"from": MADRE, "id": "e", "type": "reaction", "reaction": {"emoji": "👍"}, "timestamp": "1"}]})
        self.assertIn("una foto", Recibido.objects.get(wamid="f").texto)
        self.assertFalse(Recibido.objects.get(wamid="e").reenviar)

    def test_lo_de_otro_numero_de_la_cuenta_no_se_atiende(self):
        self.llama({"metadata": {"phone_number_id": "999"}, "messages": [
            {"from": MADRE, "id": "x", "type": "text", "text": {"body": "hola"}}]})
        self.assertFalse(Recibido.objects.exists())

    def test_uno_raro_no_tapa_a_los_demas(self):
        with self.assertLogs("whatsapp.webhook"):
            self.llama({"messages": ["??", {"from": MADRE, "id": "bien", "type": "text", "text": {"body": "hola"}}]})
        self.assertTrue(Recibido.objects.filter(wamid="bien").exists())


class PantallaTests(Base):
    def test_quien_entra(self):
        self.assertEqual(self.api(self.u_dir).get("/api/whatsapp/").status_code, 200)
        self.assertEqual(self.api(self.u_adm).get("/api/whatsapp/familias/").status_code, 200)
        self.assertEqual(self.api(self.u_santi).get("/api/whatsapp/familias/").status_code, 403)
        self.assertIn(APIClient().get("/api/whatsapp/").status_code, (401, 403))
        self.assertEqual(self.api(self.u_adm).put("/api/whatsapp/ajustes/", {"modo": "ACTIVO"}, format="json").status_code, 403)
        self.assertEqual(self.api(self.u_adm).post("/api/whatsapp/prueba/", {}, format="json").status_code, 403)

    def test_los_moviles_de_una_familia(self):
        fila = next(f for f in self.api(self.u_adm).get("/api/whatsapp/familias/").data if f["jugador"] == self.ana.id)
        self.assertEqual((fila["nombre"], fila["sugeridos"], fila["contactos"]), ("Ana Pérez", ["+34 600 11 22 33"], []))
        url = f"/api/whatsapp/familias/{self.ana.id}/"
        r = self.api(self.u_adm).put(url, {"contactos": [
            {"telefono": "600 11 22 33", "quien": "Madre", "acepta": True},
            {"telefono": "+34 611223344", "quien": "Padre", "acepta": False}, {"telefono": ""}]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual([(c["telefono"], c["recibe"]) for c in r.data["contactos"]],
                         [("+34 600 11 22 33", True), ("+34 611 22 33 44", False)])
        self.assertEqual(r.data["sugeridos"], [])
        c = Contacto.objects.get(telefono=MADRE)
        self.assertEqual(c.anotado_por, self.u_adm)
        cuando = c.acepta_en
        # Guardar otra vez no cambia la fecha del permiso ni borra una baja.
        Contacto.objects.filter(pk=c.pk).update(baja_en=timezone.now())
        r = self.api(self.u_adm).put(url, {"contactos": [{"telefono": "600112233", "quien": "Mamá", "acepta": True}]}, format="json")
        c.refresh_from_db()
        self.assertEqual((c.acepta_en, c.quien, c.recibe), (cuando, "Mamá", False))
        self.assertEqual(Contacto.objects.count(), 1)

    def test_el_movil_del_jugador_va_aparte(self):
        Jugador.objects.filter(pk=self.ana.pk).update(telefono_jugador="622334455")
        url = f"/api/whatsapp/familias/{self.ana.id}/"
        padres = [{"telefono": "600112233", "acepta": True}, {"telefono": "611223344", "acepta": True}]
        suyo = {"telefono": "622334455", "de": "JUGADOR", "acepta": True}
        fila = next(f for f in self.api(self.u_adm).get("/api/whatsapp/familias/").data if f["jugador"] == self.ana.id)
        self.assertEqual((fila["sugerido_jugador"], fila["calendarios_a"]), ("+34 622 33 44 55", "PADRES"))
        r = self.api(self.u_adm).put(url, {"contactos": [*padres, suyo]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual([c["de"] for c in r.data["contactos"]], ["PADRES", "PADRES", "JUGADOR"])
        self.assertEqual(r.data["sugerido_jugador"], "")
        dos = [suyo, {"telefono": "633445566", "de": "JUGADOR"}]
        self.assertEqual(self.api(self.u_adm).put(url, {"contactos": dos}, format="json").status_code, 400)
        self.assertEqual(self.api(self.u_adm).put(url, {"contactos": [{**suyo, "de": "ABUELA"}]}, format="json").status_code, 400)

    def test_un_movil_que_no_vale(self):
        url = f"/api/whatsapp/familias/{self.ana.id}/"
        self.contacto()
        r = self.api(self.u_dir).put(url, {"contactos": [{"telefono": "961814655", "acepta": True}]}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("fijo", r.data["detail"])
        self.assertTrue(Contacto.objects.filter(telefono=MADRE).exists())  # no se pierde lo que había
        tres = [{"telefono": f"60011223{i}"} for i in range(3)]
        self.assertEqual(self.api(self.u_dir).put(url, {"contactos": tres}, format="json").status_code, 400)

    def test_los_modos(self):
        url = "/api/whatsapp/ajustes/"
        r = self.api(self.u_dir).put(url, {"modo": "PRUEBA", "telefonos_prueba": ["600 00 00 07"]}, format="json")
        self.assertEqual((r.data["modo"], r.data["telefonos_prueba"]), ("PRUEBA", ["+34 600 00 00 07"]))
        with override_settings(WHATSAPP_TOKEN=""):
            r = self.api(self.u_dir).put(url, {"modo": "ACTIVO"}, format="json")
            self.assertEqual(r.status_code, 400)
            self.assertEqual(self.api(self.u_dir).get("/api/whatsapp/").data["modo_efectivo"], "SIMULACION")
        self.assertEqual(Ajustes.actuales().modo, "PRUEBA")

    def test_la_lista_de_mensajes(self):
        self.contacto()
        self.enviar_informe()
        d = self.api(self.u_adm).get("/api/whatsapp/mensajes/").data
        self.assertEqual([(m["jugador_nombre"], m["estado"]) for m in d["mensajes"]], [("Ana Pérez", "ENVIADO")])

    def test_como_va_la_revision_de_meta(self):
        self.respuestas = [RespuestaFalsa({"data": [{"name": "informe_jugador_v1", "language": "es", "status": "APPROVED"}]})]
        d = self.api(self.u_dir).get("/api/whatsapp/plantillas/").data
        self.assertEqual((d["estados"]["informe_jugador_v1:ES"], d["estados"]["informe_jugador_v1:EN"]), ("APPROVED", ""))


class ComandoTests(Base):
    def test_sin_enviar_solo_enseña(self):
        out = StringIO()
        self.respuestas = [RespuestaFalsa({"data": []})]
        call_command("whatsapp_plantillas", stdout=out)
        self.assertEqual([r for m, r, _ in self.peticiones], ["222/message_templates"])
        self.assertIn("sin mandar", out.getvalue())

    def test_manda_a_revisar_las_que_faltan(self):
        ya = [{"name": n, "language": i, "status": "APPROVED"} for n in list(plantillas.TODAS)[1:] for i in ("es", "en")]
        self.respuestas = [RespuestaFalsa({"data": ya}), RespuestaFalsa({"id": "upload:1"}), RespuestaFalsa({"h": "4::aW"}),
                           RespuestaFalsa({"status": "PENDING"}), RespuestaFalsa({"status": "PENDING"})]
        with mock.patch("whatsapp.management.commands.whatsapp_plantillas.pdf_de_muestra", return_value=("e.pdf", b"%PDF")):
            call_command("whatsapp_plantillas", "--enviar", stdout=StringIO())
        creadas = [kw["json"] for m, r, kw in self.peticiones if m == "POST" and r == "222/message_templates"]
        self.assertEqual([(c["name"], c["language"], c["category"]) for c in creadas],
                         [("informe_jugador_v1", "es", "UTILITY"), ("informe_jugador_v1", "en", "UTILITY")])
        self.assertEqual(creadas[0]["components"][0],
                         {"type": "HEADER", "format": "DOCUMENT", "example": {"header_handle": ["4::aW"]}})
