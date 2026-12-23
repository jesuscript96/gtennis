"""23/12/2026: la pantalla de conversaciones. Meta está simulado."""
from datetime import timedelta
from unittest import mock

from django.utils import timezone

from academy.models import Aviso, Jugador
from evaluaciones.models import DatosInforme

from . import conversaciones, partes, servicio, tests, tests_partes
from .models import Contacto, ContactoEntrenador, Conversacion, Mensaje, Recibido
from .tests import MADRE, PADRE

URL = "/api/whatsapp/conversaciones/"
FUERA = "34699887766"


class Base(tests.Base):
    escribe, llama, estado = tests.WebhookTests.escribe, tests.WebhookTests.llama, tests.WebhookTests.estado
    URL = tests.WebhookTests.URL

    def setUp(self):
        super().setUp()
        self.contacto()

    def lista(self, u=None):
        r = self.api(u or self.u_adm).get(URL)
        self.assertEqual(r.status_code, 200, r.data)
        return r.data

    def chat(self, telefono=MADRE):
        return Conversacion.objects.get_or_create(clave=telefono)[0]

    def hilo(self, telefono=MADRE):
        return self.api(self.u_adm).get(f"{URL}{self.chat(telefono).pk}/").data

    def pide(self, que, datos=None, telefono=MADRE, u=None):
        return self.api(u or self.u_adm).post(f"{URL}{self.chat(telefono).pk}/{que}/", datos or {}, format="json")

    def textos(self):
        return [(j["to"], j["text"]["body"]) for j in self.enviados() if j["type"] == "text"]


class ConversacionesTests(Base):
    def test_solo_direccion_y_administracion(self):
        self.assertEqual(self.api(self.u_dir).get(URL).status_code, 200)
        self.assertEqual(self.api(self.u_santi).get(URL).status_code, 403)
        for que in ("leida", "responder", "asistente"):
            self.assertEqual(self.pide(que, u=self.u_santi).status_code, 403)
        self.assertEqual(self.api(self.u_adm).get(f"{URL}999/").status_code, 404)

    def test_se_ve_lo_que_sale_y_lo_que_contestan(self):
        self.enviar_informe()
        # Meta da la hora de lo que llega sin decimales: que no caigan en el mismo segundo.
        Mensaje.objects.update(enviado_en=timezone.now() - timedelta(minutes=1))
        self.escribe("¿Podemos hablar?")
        servicio.despachar_pendientes()
        (c,) = self.lista()
        self.assertEqual((c["tipo"], c["nombre"], c["detalle"], c["sin_leer"], c["ha_escrito"]),
                         ("familia", "Madre de Ana Pérez", "Familia", 1, True))
        lineas = self.hilo()["lineas"]
        self.assertEqual([(x["de"], x.get("que")) for x in lineas],
                         [("app", "Informe"), ("ellos", None), ("app", "Respuesta automática")])
        self.assertTrue(lineas[0]["lleva_pdf"])

    def test_quien_no_esta_en_la_lista_y_quien_no_ha_escrito(self):
        self.enviar_informe()
        self.escribe("Hola, ¿hay plaza en el torneo?", telefono=FUERA)
        por = {c["telefono"]: c for c in self.lista()}
        self.assertEqual(por["+34 699 88 77 66"]["tipo"], "otro")
        self.assertEqual(por["+34 699 88 77 66"]["nombre"], "María")
        self.assertFalse(por["+34 600 11 22 33"]["ha_escrito"])

    def test_hermanos_en_un_solo_chat(self):
        luis = Jugador.objects.create(nombre="Luis Pérez")
        self.contacto(jugador=luis)
        self.escribe("Hola")
        (c,) = self.lista()
        self.assertEqual(c["nombre"], "Madre de Ana Pérez, Luis Pérez")
        Contacto.objects.update(quien="María")
        self.assertEqual((self.lista()[0]["nombre"], self.lista()[0]["detalle"]), ("María", "Familia de Ana Pérez, Luis Pérez"))

    def test_leer_quita_la_marca_y_solo_avanza(self):
        self.escribe("Uno")
        self.escribe("Dos", wamid="wamid.in2")
        self.assertEqual(self.api(self.u_adm).get("/api/whatsapp/").data["sin_leer"], 1)  # chats, no mensajes
        uno, dos = Recibido.objects.order_by("pk").values_list("pk", flat=True)
        self.assertEqual(self.pide("leida", {"hasta": uno}).data, {"sin_leer": 1})
        self.assertEqual(self.lista()[0]["sin_leer"], 1)
        self.assertEqual(self.pide("leida", {"hasta": 10 ** 9}).data, {"sin_leer": 0})
        self.pide("leida", {"hasta": uno})
        self.assertEqual(self.chat().leido_hasta, dos)
        self.assertEqual(self.pide("leida", {"hasta": "x"}).status_code, 400)

    def test_una_reaccion_no_pide_que_la_lean(self):
        self.escribe("", type="reaction", reaction={"emoji": "👍"})
        (c,) = self.lista()
        self.assertEqual((c["sin_leer"], c["ultimo"]), (0, "👍"))
        self.assertIsNone(self.hilo()["se_puede_hasta"])

    def test_quien_no_ensena_su_telefono(self):
        self.llama({"contacts": [{"user_id": "ES.123", "profile": {"name": "María"}}], "messages": [
            {"from_user_id": "ES.123", "id": "w1", "timestamp": str(int(timezone.now().timestamp())), "type": "text",
             "text": {"body": "Hola"}}]})
        c = self.lista()[0]
        self.assertEqual((c["nombre"], c["telefono"]), ("María", ""))
        r = self.pide("responder", {"texto": "Hola"}, telefono="ES.123")
        self.assertEqual(r.status_code, 400)
        self.assertIn("no enseña su teléfono", r.data["detail"])


class ResponderTests(Base):
    def test_le_llega_y_el_asistente_se_calla(self):
        self.escribe("¿Podemos hablar?")
        Mensaje.objects.filter(tipo="RESPUESTA").delete()
        r = self.pide("responder", {"texto": " Claro, ¿te llamo a las 5? "})
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(self.textos(), [(MADRE, "Claro, ¿te llamo a las 5?")])
        m = Mensaje.objects.get(tipo="MANUAL")
        self.assertEqual((m.estado, m.jugador, m.creado_por, m.quien), ("ENVIADO", self.ana, self.u_adm, "Madre de Ana Pérez"))
        self.assertEqual((r.data["lineas"][-1]["de"], r.data["lineas"][-1]["quien"]), ("persona", "mireia"))
        self.assertEqual(r.data["persona"]["nombre"], "mireia")
        self.escribe("Perfecto", wamid="wamid.in2")
        servicio.despachar_pendientes()
        self.assertEqual(len(self.textos()), 1)  # sin «Este número solo manda…»

    def test_solo_en_las_24_horas_siguientes(self):
        self.enviar_informe()
        r = self.pide("responder", {"texto": "Hola"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("24 horas", r.data["detail"])
        self.escribe("Hola")
        self.assertIsNotNone(self.hilo()["se_puede_hasta"])
        Recibido.objects.update(recibido_en=timezone.now() - timedelta(hours=25))
        self.assertIsNone(self.hilo()["se_puede_hasta"])
        self.assertEqual(self.pide("responder", {"texto": "Hola"}).status_code, 400)
        self.assertEqual(self.textos(), [])

    def test_ni_vacio_ni_larguisimo_ni_dos_veces(self):
        self.escribe("Hola")
        for texto in ("", "   ", None, "a" * 4097):
            self.assertEqual(self.pide("responder", {"texto": texto}).status_code, 400)
        self.assertEqual(self.pide("responder", {"texto": "Hola"}).status_code, 200)
        self.assertEqual(self.pide("responder", {"texto": "Hola"}).status_code, 400)
        self.assertEqual(len(self.textos()), 1)

    def test_en_simulacion_no_sale(self):
        self.ajustes.modo = "SIMULACION"
        self.ajustes.save()
        self.escribe("Hola")
        r = self.pide("responder", {"texto": "Hola"})
        self.assertEqual(r.data["lineas"][-1]["estado"], "SIMULADO")
        self.assertEqual(self.textos(), [])

    def test_si_no_llega_se_entera_quien_lo_escribio(self):
        self.escribe("Hola")
        self.pide("responder", {"texto": "¿Te llamo?"})
        self.estado(Mensaje.objects.get(tipo="MANUAL").wamid, "failed", errors=[{"code": 131026}])
        aviso = Aviso.objects.get(usuario=self.u_adm)
        self.assertEqual(aviso.titulo, "No ha llegado tu WhatsApp a Madre de Ana Pérez")

    def test_la_baja_vale_aunque_la_lleve_una_persona(self):
        self.escribe("Hola")
        self.pide("asistente", {"parado": True})
        self.escribe("BAJA", wamid="wamid.in2")
        self.assertIsNotNone(self.lista()[0]["baja_en"])


class EscribirPrimeroTests(Base):
    """Pasadas 24 horas, o a quien no ha escrito: el texto aprobado por Meta."""

    def setUp(self):
        super().setUp()
        p = mock.patch.object(servicio, "aprobada", return_value=True)
        self.aprobada = p.start()
        self.addCleanup(p.stop)

    def plantillas(self):
        return [(j["to"], j["template"]["name"], j["template"]["language"]["code"],
                 [x["text"] for x in j["template"]["components"][0]["parameters"]])
                for j in self.enviados() if j["type"] == "template"]

    def test_sale_del_numero_de_la_escuela_y_su_respuesta_es_para_quien_escribio(self):
        self.assertEqual([(c["nombre"], c["ultimo_en"]) for c in self.lista()], [("Madre de Ana Pérez", None)])
        texto = "Hola, familia de Ana Pérez. Te escribimos de G Tennis y nos gustaría hablar contigo. Contéstanos por aquí cuando puedas."
        self.assertEqual(self.hilo()["abrir"], {"texto": texto, "motivo": ""})
        r = self.pide("abrir")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(self.plantillas(), [(MADRE, "abrir_chat_v1", "es", ["familia de Ana Pérez"])])
        self.assertEqual([(x["de"], x["texto"], x["estado"]) for x in r.data["lineas"]], [("persona", texto, "ENVIADO")])
        self.assertIn("Ya se le ha escrito", r.data["abrir"]["motivo"])
        self.assertEqual(self.pide("abrir").status_code, 400)  # no dos veces
        self.assertEqual(self.pide("responder", {"texto": "Hola"}).status_code, 400)  # aún no ha contestado
        self.escribe("Dime")
        servicio.despachar_pendientes()
        self.assertEqual(self.textos(), [])  # ni «Este número solo manda…»
        h = self.hilo()
        self.assertEqual((h["persona"]["nombre"], h["abrir"]), ("mireia", None))
        self.assertEqual(Aviso.objects.get(usuario=self.u_adm).titulo, "Te ha contestado Madre de Ana Pérez por WhatsApp")
        self.assertEqual(self.pide("responder", {"texto": "¿Puede venir el sábado?"}).status_code, 200)
        self.assertEqual(self.textos(), [(MADRE, "¿Puede venir el sábado?")])
        self.escribe("Sí", wamid="wamid.in2")
        self.assertEqual(Aviso.objects.filter(usuario=self.u_adm).count(), 1)

    def test_no_hace_falta_si_acaba_de_escribir(self):
        self.escribe("Hola")
        self.assertEqual(self.pide("abrir").status_code, 400)
        self.assertEqual(self.plantillas(), [])

    def test_sin_permiso_de_baja_o_sin_aprobar_no_sale(self):
        self.aprobada.return_value = False
        self.assertIn("Meta aún está revisando", self.pide("abrir").data["detail"])
        self.aprobada.return_value = True
        Contacto.objects.update(acepta=False)
        self.assertIn("no ha dado permiso", self.pide("abrir").data["detail"])
        Contacto.objects.update(acepta=True, baja_en=timezone.now())
        self.assertIn("Pidió no recibir", self.pide("abrir").data["detail"])
        self.assertEqual((self.enviados(), self.api(self.u_santi).post(f"{URL}{self.chat().pk}/abrir/").status_code), ([], 403))

    def test_de_noche_espera_a_las_ocho_y_una_baja_lo_para(self):
        manana = timezone.now() + timedelta(hours=9)
        with mock.patch.object(servicio, "cuando_toca", return_value=manana):
            r = self.pide("abrir")
        self.assertEqual((r.data["lineas"][-1]["estado"], r.data["lineas"][-1]["sale_en"]), ("PENDIENTE", manana))
        self.assertEqual(self.enviados(), [])
        self.escribe("BAJA")
        self.assertEqual(Mensaje.objects.get(tipo="MANUAL").estado, "ANULADO")
        self.assertFalse(Conversacion.con_persona(MADRE))

    def test_como_se_le_llama(self):
        def saludo(telefono=MADRE):
            return conversaciones._saludo(self.chat(telefono))

        Contacto.objects.update(quien="María (madre)")
        self.assertEqual(saludo(), ("ES", "María"))
        self.contacto(jugador=Jugador.objects.create(nombre="Luis Pérez"), quien="Mamá")
        Contacto.objects.filter(jugador=self.ana).update(quien="")
        self.assertEqual(saludo(), ("ES", "familia de Ana Pérez y Luis Pérez"))
        Contacto.objects.create(jugador=self.ana, telefono=PADRE, de="JUGADOR", acepta=True)
        self.assertEqual(saludo(PADRE), ("ES", "Ana"))
        DatosInforme.objects.update_or_create(jugador=self.ana, defaults={"idioma": "EN"})
        self.assertEqual(saludo(), ("EN", "Ana Pérez and Luis Pérez's family"))
        self.assertEqual(saludo(FUERA), ("ES", "qué tal"))
        self.escribe("Hola", telefono=FUERA)
        self.assertEqual(saludo(FUERA), ("ES", "María"))


class ConUnEntrenadorTests(tests_partes.Base):
    """Patricio, con el reloj de la prueba en el miércoles a las 17:30."""

    def setUp(self):
        super().setUp()
        self.tel = ContactoEntrenador.objects.get(entrenador=self.ent).telefono
        self.c = Conversacion.objects.create(clave=self.tel)

    def recibe(self, texto, wamid, **extra):
        self.lecturas = [tests_partes.lee("vienen_todos")]
        return servicio.recibir({"from": self.tel, "id": wamid, "type": "text", "text": {"body": texto},
                                 "timestamp": str(int(timezone.now().timestamp())), **extra})

    def test_parado_el_asistente_no_contesta_y_queda_por_leer(self):
        conversaciones.llevar(self.c, self.u_dir)
        r = self.recibe("Luego te digo", "w1")
        r.refresh_from_db()
        self.assertEqual((r.atender, r.parte), (False, None))
        self.assertEqual(Mensaje.objects.filter(telefono=self.tel).count(), 0)
        self.assertEqual(conversaciones.cuantas_sin_leer(), 1)

    def test_lo_que_atiende_el_asistente_no_pide_que_lo_lean(self):
        self.recibe("No falta nadie", "w1")
        self.assertIsNotNone(Recibido.objects.get(wamid="w1").parte)
        self.assertEqual(conversaciones.cuantas_sin_leer(), 0)

    def test_la_parada_caduca_sola(self):
        conversaciones.llevar(self.c, self.u_dir)
        self.assertTrue(Conversacion.con_persona(self.tel))
        self.ahora += timedelta(hours=25)
        self.assertFalse(Conversacion.con_persona(self.tel))
        self.recibe("No falta nadie", "w1")
        self.assertIsNotNone(Recibido.objects.get(wamid="w1").parte)

    def test_la_pregunta_de_la_tarde_se_lo_devuelve(self):
        self.ajustes.parte_activo = True
        self.ajustes.save()
        conversaciones.llevar(self.c, self.u_dir)
        self.assertEqual(partes.preguntar(self.ahora), 1)
        self.assertFalse(Conversacion.con_persona(self.tel))

    def test_parado_los_botones_si_se_atienden(self):
        self.ajustes.parte_activo = True
        self.ajustes.save()
        partes.preguntar(self.ahora)
        boton = Mensaje.objects.filter(telefono=self.tel).latest("pk").opciones["botones"][0]
        conversaciones.llevar(self.c, self.u_dir)
        self.recibe("", "w1", type="button", button={"payload": boton["id"], "text": boton["titulo"]})
        self.assertIsNotNone(Recibido.objects.get(wamid="w1").parte)

    def test_se_escribe_a_un_entrenador(self):
        with mock.patch.object(servicio, "sale_de_verdad", return_value=True):
            self.recibe("No falta nadie", "w1")
            m = conversaciones.responder(self.c, "Gracias", self.u_dir)
        self.assertEqual((m.estado, m.quien, m.jugador), ("ENVIADO", "Patricio", None))
        q = conversaciones.quienes([self.tel])[self.tel]
        self.assertEqual((q["tipo"], q["nombre"], q["detalle"]), ("entrenador", "Patricio", "Entrenador"))

    def test_escribirle_primero_a_un_entrenador(self):
        with mock.patch.object(servicio, "aprobada", return_value=True):
            m = conversaciones.abrir(self.c, self.u_dir)
        self.assertEqual((m.variables, m.jugador, m.idioma), (["Patricio"], None, "ES"))
        r = self.recibe("Dime", "w1")
        r.refresh_from_db()
        self.assertEqual((r.entrenador, r.parte), (self.ent, None))  # es para quien le escribió, no una falta
        self.assertTrue(Conversacion.con_persona(self.tel))
