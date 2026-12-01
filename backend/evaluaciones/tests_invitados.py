"""Informes de invitados (01/12/2026): dirección elige, cuando quiere, el
entrenador que evalúa el tenis de un invitado (cualquiera) y el preparador que
evalúa la física. El informe lleva las dos partes y lo validan (y envían)
dirección y el head coach de ese entrenador."""
from unittest import mock

from django.core import mail
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from academy.models import Aviso, Coach, Entrenador, Escuela, Invitado, Jugador, VisitaInvitado
from academy.scope import jugadores_que_evalua
from users.models import Funcion, User

from . import catalogo, correo, drive, informes, pdf, recordatorios
from .models import AsignacionFisica, AsignacionInforme, Evaluacion, Informe, RecordatorioInforme
from .tests import SIN_CAPTURA_DE_PLANTILLAS

TENIS = {k: 7 for k in catalogo.CRITERIOS}
FISICO = {k: 6 for k in catalogo.CRITERIOS_FISICO}
DEST = [{"email": "guest@example.com", "quien": "Padre"}]


@SIN_CAPTURA_DE_PLANTILLAS
@override_settings(EMAIL_HOST="smtp.prueba", CORREO_GMAIL="", ANTHROPIC_API_KEY="",
                   GOOGLE_SERVICE_ACCOUNT_JSON="", DRIVE_INFORMES_ID="", DRIVE_CT_USUARIO="",
                   DEFAULT_FROM_EMAIL="gestion@gtennis.com")
class InvitadosTests(TestCase):
    """Santi (rojo) lleva a Patricio; Pablo (turquesa) a Mario. Josep y Alex
    son preparadores. Tom es un invitado que viene hoy."""

    def setUp(self):
        p = mock.patch.object(informes, "pdf_de", return_value=("informe.pdf", b"%PDF-1.4 prueba"))
        p.start()
        self.addCleanup(p.stop)
        mk = lambda n, r, **kw: User.objects.create_user(username=n, password="x", role=r, **kw)  # noqa: E731
        self.dir = mk("dir", User.Role.SUPERADMIN)
        self.santi = mk("santi", User.Role.COACH, email="santi@gtennis.com")
        self.pablo = mk("pablo", User.Role.COACH)
        self.u_patricio = mk("patricio", User.Role.ENTRENADOR)
        self.u_mario = mk("mario", User.Role.ENTRENADOR)
        self.patricio = Entrenador.objects.create(nombre="Patricio", user=self.u_patricio)
        self.mario = Entrenador.objects.create(nombre="Mario", user=self.u_mario)
        Entrenador.objects.create(nombre="Pablo Gil", user=self.pablo)
        Coach.objects.create(nombre="Santi", color="rojo", user=self.santi).entrenadores.add(self.patricio)
        Coach.objects.create(nombre="Pablo", color="turquesa", user=self.pablo).entrenadores.add(self.mario)
        self.josep = mk("josep.mari", User.Role.PREPARADOR)
        self.alex = mk("alex.ante", User.Role.PREPARADOR)

        ar, _ = Escuela.objects.get_or_create(nombre="Alto Rendimiento")
        self.ana = Jugador.objects.create(nombre="Ana Rojo", escuela=ar, entrenador_responsable=self.patricio)
        self.tom = Jugador.objects.create(nombre="Tom Guest", activo=False)
        inv = Invitado.objects.create(nombre="Tom Guest", entrenador_solicitante=self.patricio,
                                      estado=Invitado.Estado.APROBADO, jugador_creado=self.tom)
        VisitaInvitado.objects.create(invitado=inv, fecha=timezone.localdate(),
                                      estado=VisitaInvitado.Estado.APROBADA)

    def api(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def asignar(self, **datos):
        r = self.api(self.dir).post("/api/informes/invitados/asignar/", {"jugador": self.tom.id, **datos},
                                    format="json")
        self.assertEqual(r.status_code, 200, r.content)
        return next(j for j in r.json()["jugadores"] if j["id"] == self.tom.id)

    def tenis(self, user):
        c = self.api(user)
        r = c.post("/api/evaluaciones/", {"jugador": self.tom.id}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        c.patch(f"/api/evaluaciones/{r.data['id']}/", {"puntuaciones": TENIS, "fortalezas_original": ["Saque"],
                                                       "mejoras_original": ["Revés"]}, format="json")
        r = c.post(f"/api/evaluaciones/{r.data['id']}/terminar/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        return r.data["id"]

    def fisica(self, user):
        c = self.api(user)
        r = c.post("/api/evaluaciones-fisicas/", {"jugador": self.tom.id}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        c.patch(f"/api/evaluaciones-fisicas/{r.data['id']}/",
                {"puntuaciones": FISICO, "textos": {"puntos_fuertes": "Rápido"}}, format="json")
        r = c.post(f"/api/evaluaciones-fisicas/{r.data['id']}/terminar/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        return r.data["id"]

    # --- Asignar ---------------------------------------------------------------

    def test_solo_direccion_ve_la_lista_y_asigna(self):
        for u in (self.santi, self.u_patricio, self.josep):
            self.assertEqual(self.api(u).get("/api/informes/invitados/").status_code, 403)
            r = self.api(u).post("/api/informes/invitados/asignar/",
                                 {"jugador": self.tom.id, "entrenador": self.u_mario.id}, format="json")
            self.assertEqual(r.status_code, 403)
        r = self.api(self.dir).get("/api/informes/invitados/")
        self.assertEqual(r.status_code, 200)
        datos = r.json()
        self.assertEqual([j["nombre"] for j in datos["jugadores"]], ["Tom Guest"])
        self.assertTrue(datos["jugadores"][0]["visitas"]["hoy"])
        # Cualquier entrenador o head coach; los preparadores, aparte.
        entrenadores = {p["id"] for p in datos["entrenadores"]}
        self.assertTrue({self.u_patricio.id, self.u_mario.id, self.santi.id, self.pablo.id} <= entrenadores)
        # También quien coordina tardes aunque su ficha de entrenador esté inactiva.
        alberto = User.objects.create_user(username="alberto.sanz", password="x", role=User.Role.ENTRENADOR)
        Entrenador.objects.create(nombre="Alberto Sanz", user=alberto, activo=False)
        Funcion.objects.create(usuario=alberto, codigo="COORDINA_TARDES")
        self.assertIn(alberto, informes.entrenadores_invitados())
        self.assertNotIn(self.josep.id, entrenadores)
        self.assertEqual({p["id"] for p in datos["preparadores"]}, {self.josep.id, self.alex.id})

    def test_asigna_entrenador_y_preparador_con_aviso(self):
        fila = self.asignar(entrenador=self.u_mario.id, preparador=self.josep.id)
        self.assertEqual(fila["evaluador"]["id"], self.u_mario.id)
        self.assertEqual(fila["preparador"]["id"], self.josep.id)
        self.assertTrue(Aviso.objects.filter(usuario=self.u_mario, titulo__contains="Tom Guest").exists())
        self.assertTrue(Aviso.objects.filter(usuario=self.josep, titulo__contains="física").exists())
        # Solo cambia lo que se manda; null lo quita.
        fila = self.asignar(preparador=self.alex.id)
        self.assertEqual((fila["evaluador"]["id"], fila["preparador"]["id"]), (self.u_mario.id, self.alex.id))
        fila = self.asignar(entrenador=None)
        self.assertIsNone(fila["evaluador"])
        self.assertFalse(AsignacionInforme.objects.filter(jugador=self.tom).exists())

    def test_no_deja_asignar_a_quien_no_toca(self):
        c = self.api(self.dir)
        r = c.post("/api/informes/invitados/asignar/", {"jugador": self.tom.id, "entrenador": self.josep.id},
                   format="json")
        self.assertEqual(r.status_code, 400)
        r = c.post("/api/informes/invitados/asignar/", {"jugador": self.tom.id, "preparador": self.u_mario.id},
                   format="json")
        self.assertEqual(r.status_code, 400)
        r = c.post("/api/informes/invitados/asignar/", {"jugador": self.ana.id, "entrenador": self.u_mario.id},
                   format="json")
        self.assertEqual(r.status_code, 400)

    # --- Quién evalúa ------------------------------------------------------------

    def test_solo_el_asignado_lo_evalua(self):
        self.asignar(entrenador=self.u_mario.id, preparador=self.josep.id)
        jug = self.api(self.u_mario).get("/api/evaluaciones/jugadores/").json()
        self.assertEqual([(j["nombre"], j["invitado"]) for j in jug], [("Tom Guest", True)])
        self.assertNotIn("Tom Guest", [j["nombre"] for j in self.api(self.u_patricio).get(
            "/api/evaluaciones/jugadores/").json()])
        r = self.api(self.u_patricio).post("/api/evaluaciones/", {"jugador": self.tom.id}, format="json")
        self.assertEqual(r.status_code, 403)
        # La física, su preparador; el otro, no.
        fis = self.api(self.josep).get("/api/evaluaciones-fisicas/jugadores/").json()
        self.assertIn(("Tom Guest", True), [(j["nombre"], j["invitado"]) for j in fis])
        self.assertNotIn("Tom Guest", [j["nombre"] for j in self.api(self.alex).get(
            "/api/evaluaciones-fisicas/jugadores/").json()])
        r = self.api(self.alex).post("/api/evaluaciones-fisicas/", {"jugador": self.tom.id}, format="json")
        self.assertEqual(r.status_code, 403)
        # En el reparto de física sale aparte, como invitado.
        rep = self.api(self.josep).get("/api/evaluaciones-fisicas/reparto/").json()
        fila = next(j for j in rep["jugadores"] if j["id"] == self.tom.id)
        self.assertEqual((fila["circuito"], fila["evaluador"]["id"]), ("invitado", self.josep.id))
        # Sin asignar, nadie más que dirección; y no entra en Alto rendimiento.
        self.assertNotIn(self.tom, jugadores_que_evalua(self.santi, base=Jugador.objects.all()))

    # --- El circuito -------------------------------------------------------------

    def test_circuito_completo_valida_el_head_coach_del_entrenador(self):
        self.asignar(entrenador=self.u_patricio.id, preparador=self.josep.id)
        t = self.tenis(self.u_patricio)
        inf = Informe.objects.get(jugador=self.tom)
        self.assertEqual((inf.circuito, inf.estado), ("invitado", "EN_CURSO"))  # falta la física
        self.fisica(self.josep)
        inf.refresh_from_db()
        self.assertEqual(inf.estado, "PENDIENTE")
        self.assertEqual(Evaluacion.objects.get(pk=t).escala, 10)
        # Avisa a dirección y a Santi (head coach de Patricio); a Pablo, no.
        listo = Aviso.objects.filter(titulo__contains="listo para validar")
        self.assertTrue(listo.filter(usuario=self.dir).exists())
        self.assertTrue(listo.filter(usuario=self.santi).exists())
        self.assertFalse(listo.filter(usuario=self.pablo).exists())
        # Santi lo ve en «Por validar»; Pablo ni lo ve.
        pend = self.api(self.santi).get("/api/informes/", {"estado": "PENDIENTE"}).json()
        self.assertEqual([(i["id"], i["circuito"], i["puede_validar"]) for i in pend],
                         [(inf.id, "invitado", True)])
        self.assertEqual(self.api(self.pablo).get("/api/informes/", {"estado": "PENDIENTE"}).json(), [])
        self.assertEqual(self.api(self.pablo).post(f"/api/informes/{inf.id}/aprobar/", {}, format="json")
                         .status_code, 404)
        # Santi también ve las dos evaluaciones para revisarlas y corrige el tenis.
        self.assertEqual(self.api(self.santi).get(f"/api/evaluaciones/{t}/").status_code, 200)
        # Lo aprueba y lo envía: texto de invitados y respuestas a gestion@ y a Santi.
        r = self.api(self.santi).post(f"/api/informes/{inf.id}/aprobar/",
                                      {"destinatarios": DEST, "enviar": "ahora"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        inf.refresh_from_db()
        self.assertEqual((inf.estado, inf.validado_por, inf.enviado_por), ("VALIDADO", self.santi, self.santi))
        self.assertEqual(len(mail.outbox), 1)
        m = mail.outbox[0]
        self.assertEqual(m.to, ["guest@example.com"])
        self.assertIn("Gracias por entrenar con nosotros", m.body)
        self.assertEqual(m.subject, "Informe de Tom Guest · G Tenis")
        self.assertEqual(m.reply_to, ["gestion@gtennis.com", "santi@gtennis.com"])
        validado = Aviso.objects.get(usuario=self.u_patricio, titulo__contains="validado")
        self.assertNotIn("90 días", validado.mensaje)
        # El correo escrito al aprobar se queda en la ficha del invitado.
        self.tom.refresh_from_db()
        self.assertEqual(self.tom.email, "guest@example.com")

    def test_un_head_coach_asignado_valida_el_suyo(self):
        self.asignar(entrenador=self.pablo.id, preparador=self.alex.id)
        self.tenis(self.pablo)
        self.fisica(self.alex)
        inf = Informe.objects.get(jugador=self.tom)
        self.assertEqual(inf.estado, "PENDIENTE")
        self.assertTrue(informes.puede_validar(self.pablo, inf))
        self.assertFalse(informes.puede_validar(self.santi, inf))
        self.assertTrue(informes.puede_enviar(self.pablo, inf))
        r = self.api(self.pablo).post(f"/api/informes/{inf.id}/devolver/",
                                      {"partes": ["fisico"], "nota": "Revisa la agilidad"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(Aviso.objects.filter(usuario=self.alex, titulo__contains="devuelto").exists())

    def test_sin_recordatorios_de_ciclo(self):
        self.asignar(entrenador=self.u_patricio.id, preparador=self.josep.id)
        recordatorios.revisar()
        self.assertFalse(RecordatorioInforme.objects.filter(jugador=self.tom).exists())

    # --- PDF, correo y Drive ---------------------------------------------------------

    def test_pdf_correo_y_carpeta_de_invitados(self):
        self.asignar(entrenador=self.u_patricio.id, preparador=self.josep.id)
        self.tenis(self.u_patricio)
        self.fisica(self.josep)
        inf = Informe.objects.get(jugador=self.tom)
        d = pdf.datos_informe(inf, "ES")
        self.assertEqual(d["t"]["academia"], "Jugador invitado")
        self.assertNotIn("trimestral", d["fisico"]["sub"])
        etiquetas = " ".join(t["etiqueta"] for t in d["fisico"]["textos"])
        self.assertNotIn("trimestre", etiquetas)
        self.assertNotIn("ciclo", etiquetas)
        asunto, texto = correo.correo("Tom", "EN", "invitado")
        self.assertIn("Thank you for training with us", texto)
        self.assertEqual(asunto, "Tom's report · G Tenis")
        with mock.patch.object(drive, "_carpeta_inv", return_value="inv") as inv, \
                mock.patch.object(drive, "_carpeta_ar") as ar, mock.patch.object(drive, "_carpeta_ct") as ct:
            self.assertEqual(drive._carpeta_circuito(None, inf, "pendientes"), "inv")
        inv.assert_called_once()
        ar.assert_not_called()
        ct.assert_not_called()

    def test_la_fisica_es_obligatoria_en_invitados(self):
        self.asignar(entrenador=self.u_patricio.id)
        self.tenis(self.u_patricio)
        inf = Informe.objects.get(jugador=self.tom)
        self.assertFalse(inf.completo)
        self.assertEqual(inf.estado, "EN_CURSO")
        # Dirección puede hacer la física aunque no haya preparador asignado.
        self.fisica(self.dir)
        inf.refresh_from_db()
        self.assertEqual(inf.estado, "PENDIENTE")
        self.assertFalse(AsignacionFisica.objects.filter(jugador=self.tom).exists())
