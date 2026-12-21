"""21/12/2026: «Enviar por WhatsApp» en el informe, y quien coordina
Competición de tardes (Alberto Sanz) envía los de tardes. Nada de esto llama a
Meta: la red está simulada (ver `tests.Base`)."""
from django.core import mail
from django.utils import timezone

from academy.models import Aviso, Escuela, Jugador
from evaluaciones import informes
from evaluaciones.models import Evaluacion, Informe
from users.models import Funcion, User

from . import servicio
from .models import Ajustes, Mensaje
from .tests import MADRE, PADRE, Base, RespuestaFalsa


class EnviarPorWhatsAppTests(Base):
    def setUp(self):
        super().setUp()
        tardes = Escuela.objects.create(nombre="Competición de tardes", solo_informes=True)
        self.alberto = User.objects.create_user(username="alberto.sanz", password="x", role=User.Role.ENTRENADOR)
        for codigo in ("COORDINA_TARDES", "VALIDA_INFORMES"):
            Funcion.objects.create(usuario=self.alberto, codigo=codigo)
        # Sin correo de la familia: por WhatsApp sí se puede.
        self.leo = Jugador.objects.create(nombre="Leo Gil", escuela=tardes, activo=False, telefono="611 22 33 44")
        self.inf_t = Informe.objects.create(
            jugador=self.leo, tenis=Evaluacion.objects.create(jugador=self.leo, evaluador=self.alberto,
                                                              estado="TERMINADA"),
            estado="VALIDADO", validado_en=timezone.now(), validado_por=self.alberto,
            reunion_hecha_en=timezone.now())

    def url(self, inf, que="enviar-whatsapp"):
        return f"/api/informes/{inf.id}/{que}/"

    def test_alberto_envia_por_whatsapp_un_informe_de_tardes_sin_correo(self):
        self.contacto(PADRE, "Padre", jugador=self.leo)
        r = self.api(self.alberto).post(self.url(self.inf_t), {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.data["enviado_canal"], r.data["enviado_por_nombre"] is not None), ("WHATSAPP", True))
        self.assertEqual([(m["telefono"], m["estado"]) for m in r.data["whatsapp"]["mensajes"]],
                         [("+34 611 22 33 44", "PENDIENTE")])
        servicio.despachar_pendientes()
        self.assertEqual(mail.outbox, [])  # solo WhatsApp
        self.assertEqual([j["to"] for j in self.enviados()], [PADRE])
        self.assertEqual(self.enviados()[0]["template"]["name"], "informe_jugador_v1")
        inf = Informe.objects.get(pk=self.inf_t.pk)
        self.assertIsNotNone(inf.enviado_en)
        self.assertEqual(inf.enviado_por, self.alberto)
        # Ya no está en «Por enviar».
        lista = self.api(self.alberto).get("/api/informes/panel/").data
        self.assertTrue(lista["puede_enviar"])

    def test_alberto_envia_los_de_tardes_por_correo_pero_no_los_de_alto_rendimiento(self):
        Jugador.objects.filter(pk=self.leo.pk).update(email="padres.leo@x.es")
        self.assertEqual(self.api(self.alberto).post(self.url(self.inf_t, "enviar"), {}, format="json").status_code, 200)
        self.assertEqual(mail.outbox[0].to, ["padres.leo@x.es"])
        self.assertEqual(Informe.objects.get(pk=self.inf_t.pk).enviado_canal, "CORREO")
        for que in ("enviar", "enviar-whatsapp"):  # ni los ve
            self.assertEqual(self.api(self.alberto).post(self.url(self.inf, que), {}, format="json").status_code, 404)
        self.assertFalse(informes.puede_enviar(self.alberto, self.inf))

    def test_si_lo_aprueba_alberto_no_se_avisa_a_direccion_para_enviarlo(self):
        Informe.objects.filter(pk=self.inf_t.pk).update(estado="PENDIENTE", validado_en=None, validado_por=None)
        r = self.api(self.alberto).post(self.url(self.inf_t, "aprobar"), {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(Aviso.objects.filter(titulo__contains="listo para enviar").exists())

    def test_sin_reunion_alberto_espera_y_direccion_no(self):
        self.contacto(PADRE, "Padre", jugador=self.leo)
        Informe.objects.filter(pk=self.inf_t.pk).update(reunion_hecha_en=None)
        r = self.api(self.alberto).post(self.url(self.inf_t), {}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Falta la reunión", r.data["detail"])
        self.assertFalse(Mensaje.objects.exists())
        r = self.api(self.u_dir).post(self.url(self.inf_t), {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(Informe.objects.get(pk=self.inf_t.pk).enviado_sin_reunion)

    def test_dice_por_que_no_sale_y_no_lo_da_por_enviado(self):
        c = self.api(self.alberto)
        casos = []
        r = c.get(f"/api/informes/{self.inf_t.id}/")
        casos.append(r.data["whatsapp"]["no_sale"])
        self.contacto(PADRE, "Padre", jugador=self.leo)
        Ajustes.objects.filter(pk=self.ajustes.pk).update(modo=Ajustes.Modo.PRUEBA, telefonos_prueba=[MADRE])
        casos.append(c.get(f"/api/informes/{self.inf_t.id}/").data["whatsapp"]["no_sale"])
        Ajustes.objects.filter(pk=self.ajustes.pk).update(modo=Ajustes.Modo.ACTIVO, envia_informes=False)
        casos.append(c.get(f"/api/informes/{self.inf_t.id}/").data["whatsapp"]["no_sale"])
        for motivo, esperado in zip(casos, ("ningún móvil", "Solo teléfonos de prueba", "apagados")):
            self.assertIn(esperado, motivo)
        r = c.post(self.url(self.inf_t), {}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("apagados", r.data["detail"])
        self.assertIsNone(Informe.objects.get(pk=self.inf_t.pk).enviado_en)
        Ajustes.objects.filter(pk=self.ajustes.pk).update(envia_informes=True)
        self.assertEqual(c.get(f"/api/informes/{self.inf_t.id}/").data["whatsapp"]["no_sale"], "")

    def test_quien_no_lo_envia_no_ve_el_boton(self):
        self.contacto(PADRE, "Padre", jugador=self.leo)
        salva = User.objects.create_user(username="salva", password="x", role=User.Role.ENTRENADOR)
        Funcion.objects.create(usuario=salva, codigo="VALIDA_INFORMES")
        r = self.api(salva).get(f"/api/informes/{self.inf_t.id}/")
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(r.data["whatsapp"]["no_sale"])
        self.assertEqual(self.api(salva).post(self.url(self.inf_t), {}, format="json").status_code, 403)

    def test_un_doble_clic_no_lo_manda_dos_veces(self):
        self.contacto(PADRE, "Padre", jugador=self.leo)
        self.assertEqual(self.api(self.alberto).post(self.url(self.inf_t), {}, format="json").status_code, 200)
        r = self.api(self.alberto).post(self.url(self.inf_t), {}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("hace un momento", r.data["detail"])
        self.assertEqual(Mensaje.objects.count(), 1)

    def test_si_ya_lo_tiene_por_whatsapp_el_correo_no_se_lo_repite(self):
        self.contacto()  # la madre de Ana
        informes.enviar_por_whatsapp(self.inf, self.u_dir)
        servicio.despachar_pendientes()
        self.inf.refresh_from_db()
        self.assertEqual(self.inf.enviado_canal, "WHATSAPP")
        informes.enviar(self.inf, self.u_dir)
        servicio.despachar_pendientes()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(Mensaje.objects.filter(tipo="INFORME").count(), 1)
        self.assertEqual(Informe.objects.get(pk=self.inf.pk).enviado_canal, "CORREO")
        # Al revés: salió por correo (con su WhatsApp) y luego, el botón: va otra vez, a propósito.
        Mensaje.objects.update(creado_en=timezone.now() - servicio.REPETIDO * 2)
        informes.enviar_por_whatsapp(self.inf, self.u_dir)
        self.assertEqual(Mensaje.objects.filter(tipo="INFORME").count(), 2)
        self.assertEqual(Informe.objects.get(pk=self.inf.pk).enviado_canal, "CORREO")  # el correo ya salió

    def test_si_no_llega_y_solo_iba_por_whatsapp_el_aviso_no_dice_que_salio_por_correo(self):
        self.contacto(PADRE, "Padre", jugador=self.leo)
        self.respuestas.append(RespuestaFalsa({"error": {"code": 131026, "message": "No es de WhatsApp"}}, 400))
        informes.enviar_por_whatsapp(self.inf_t, self.alberto)
        servicio.despachar_pendientes()
        aviso = Aviso.objects.get(usuario=self.alberto)
        self.assertIn("Solo se mandó por WhatsApp", aviso.mensaje)
        self.assertNotIn("Por correo sí", aviso.mensaje)
