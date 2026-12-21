"""25/11/2026: circuito de validación en dos pasos, página y PDF del jugador
y el correo del día 1 a las familias."""
from datetime import date, datetime, timedelta
from unittest import mock

from django.core import mail
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from academy.models import Aviso, Coach, Entrenador, Jugador, ResponsableJugador
from evaluaciones.models import DatosInforme
from users.models import User

from . import mensual
from .models import CorreoTorneos, NormasTorneos, Participante, Torneo

PDF_FALSO = b"%PDF-1.4 falso"


class Base(TestCase):
    def setUp(self):
        self.blas = Entrenador.objects.create(nombre="Blas")
        self.mario = Entrenador.objects.create(nombre="Mario")
        self.ana = Jugador.objects.create(nombre="Ana Pérez", entrenador_responsable=self.blas, email="familia.ana@x.es")
        self.leo = Jugador.objects.create(nombre="Leo", entrenador_responsable=self.mario)
        ResponsableJugador.objects.create(jugador=self.ana, entrenador=self.blas, prioridad=1)
        ResponsableJugador.objects.create(jugador=self.leo, entrenador=self.mario, prioridad=1)
        self.u_blas = User.objects.create_user(username="blas", password="x", role=User.Role.ENTRENADOR)
        self.blas.user = self.u_blas
        self.blas.save(update_fields=["user"])
        self.u_pablo = User.objects.create_user(username="pablo", password="x", role=User.Role.COACH,
                                                email="pablo@gtennis.com")
        Coach.objects.create(nombre="Pablo", user=self.u_pablo, color="turquesa").entrenadores.set([self.blas])
        self.u_santi = User.objects.create_user(username="santi", password="x", role=User.Role.COACH)
        Coach.objects.create(nombre="Santi", user=self.u_santi, color="naranja").entrenadores.set([self.mario])
        self.u_dir = User.objects.create_user(username="dir", password="x", role=User.Role.SUPERADMIN)
        hoy = date.today()
        self.t = Torneo.objects.create(nombre="ITF J30 Silla", lugar="Silla", circuito="ITF Junior",
                                       fecha_inicio=hoy + timedelta(days=14), fecha_fin=hoy + timedelta(days=20),
                                       cierre_inscripcion=hoy + timedelta(days=5))
        self.otro = Torneo.objects.create(nombre="ITF J30 Valencia", fecha_inicio=hoy + timedelta(days=21),
                                          fecha_fin=hoy + timedelta(days=27),
                                          cierre_inscripcion=hoy - timedelta(days=1))
        self.pasado = Torneo.objects.create(nombre="W15 Villena", fecha_inicio=hoy - timedelta(days=10),
                                            fecha_fin=hoy - timedelta(days=4))

    def api(self, u):
        c = APIClient()
        c.force_authenticate(u)
        return c

    def apuntar(self, u, jugador, torneo=None):
        return self.api(u).post("/api/torneos-participantes/", {"torneo": (torneo or self.t).id,
                                                               "jugador": jugador.id}, format="json")


class CircuitoTests(Base):
    def test_validar_varios_es_confirmar(self):
        p1 = self.apuntar(self.u_blas, self.ana).data["id"]
        p2 = self.apuntar(self.u_blas, self.ana, self.otro).data["id"]
        p3 = Participante.objects.create(torneo=self.t, jugador=self.leo, nombre="Leo",
                                         certeza=Participante.Certeza.PENDIENTE).id
        Aviso.objects.all().delete()
        r = self.api(self.u_pablo).post("/api/torneos-participantes/validar/", {"ids": [p1, p2, p3]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["validados"], 2)
        self.assertEqual(r.data["saltados"], ["Leo: no es de tu grupo"])
        # Desde el 14/12/2026 el head coach confirma a los de su grupo, sin
        # esperar a dirección ni avisarla.
        self.assertEqual(set(Participante.objects.filter(certeza="CONFIRMADO", confirmado_por=self.u_pablo)
                             .values_list("id", flat=True)), {p1, p2})
        self.assertFalse(Aviso.objects.exists())
        # Dirección confirma también al de otro grupo; lo ya confirmado se salta.
        r = self.api(self.u_dir).post("/api/torneos-participantes/validar/", {"ids": [p1, p2, p3]}, format="json")
        self.assertEqual(r.data["validados"], 1)
        self.assertEqual(len(r.data["saltados"]), 2)
        self.assertEqual(Participante.objects.get(pk=p3).confirmado_por, self.u_dir)

    def test_el_entrenador_no_valida(self):
        pid = self.apuntar(self.u_blas, self.ana).data["id"]
        r = self.api(self.u_blas).post("/api/torneos-participantes/validar/", {"ids": [pid]}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_si_el_head_coach_mueve_uno_confirmado_vuelve_a_por_confirmar(self):
        pid = self.apuntar(self.u_dir, self.ana).data["id"]
        self.assertEqual(Participante.objects.get(pk=pid).certeza, "CONFIRMADO")
        self.api(self.u_pablo).patch(f"/api/torneos-participantes/{pid}/", {"torneo": self.otro.id}, format="json")
        p = Participante.objects.get(pk=pid)
        self.assertEqual((p.torneo, p.certeza, p.confirmado_por), (self.otro, "VALIDADO_COACH", None))

    def test_deshacer_la_validacion(self):
        pid = self.apuntar(self.u_blas, self.ana).data["id"]
        self.api(self.u_pablo).post("/api/torneos-participantes/validar/", {"ids": [pid]}, format="json")
        r = self.api(self.u_pablo).post("/api/torneos-cambios/deshacer/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        p = Participante.objects.get(pk=pid)
        self.assertEqual((p.certeza, p.confirmado_por), ("PENDIENTE", None))
        # Y al revés: deshacer en una foto con el visto bueno lo devuelve.
        self.api(self.u_pablo).post("/api/torneos-participantes/validar/", {"ids": [pid]}, format="json")
        self.api(self.u_pablo).patch(f"/api/torneos-participantes/{pid}/", {"detalle": "con hotel"}, format="json")
        self.api(self.u_pablo).post("/api/torneos-cambios/deshacer/", {}, format="json")
        p = Participante.objects.get(pk=pid)
        self.assertEqual((p.certeza, p.confirmado_por, p.detalle), ("CONFIRMADO", self.u_pablo, ""))


class PaginaJugadorTests(Base):
    def test_sus_torneos_por_delante(self):
        Participante.objects.create(torneo=self.pasado, jugador=self.ana, nombre="Ana Pérez")
        Participante.objects.create(torneo=self.t, jugador=self.ana, nombre="Ana Pérez", detalle="con Blas")
        Participante.objects.create(torneo=self.otro, jugador=self.ana, nombre="Ana Pérez", certeza="PENDIENTE")
        self.t.acompanantes.add(self.blas)
        r = self.api(self.u_blas).get(f"/api/torneos/jugador/{self.ana.id}/")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["jugador"]["nombre"], "Ana Pérez")
        self.assertEqual(r.data["jugados"], 1)
        self.assertEqual([(t["nombre"], t["confirmado"], t["espera"], t["inscripcion_abierta"])
                          for t in r.data["torneos"]],
                         [("ITF J30 Silla", True, None, True), ("ITF J30 Valencia", False, "head_coach", False)])
        self.assertEqual(r.data["torneos"][0]["acompanantes"], ["Blas"])
        self.assertEqual((r.data["resumen"]["total"], r.data["resumen"]["confirmados"],
                          r.data["resumen"]["proximo_cierre"]), (2, 1, self.t.cierre_inscripcion))

    def test_el_pdf(self):
        Participante.objects.create(torneo=self.t, jugador=self.ana, nombre="Ana Pérez", detalle="NOTA INTERNA")
        with mock.patch("torneos.pdf.foto_de", return_value=""):
            from torneos import pdf, por_jugador

            html = pdf.html(por_jugador.ficha(self.ana), por_jugador.torneos_de(self.ana))
            self.assertIn("ITF J30 Silla", html)
            self.assertIn("Inscripción hasta", html)
            self.assertNotIn("NOTA INTERNA", html)
            with mock.patch("torneos.pdf.generar", return_value=PDF_FALSO) as gen:
                r = self.api(self.u_blas).get(f"/api/torneos/jugador/{self.ana.id}/pdf/?idioma=EN")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertIn("attachment", r["Content-Disposition"])
        self.assertIn("Torneos%20Ana%20P%C3%A9rez%20", r["Content-Disposition"])
        self.assertEqual(gen.call_args.kwargs["idioma"], "EN")

    def test_el_pdf_de_verdad(self):
        """WeasyPrint saca un PDF (sin red: sin foto)."""
        Participante.objects.create(torneo=self.t, jugador=self.ana, nombre="Ana Pérez")
        from torneos import pdf, por_jugador

        contenido = pdf.generar(por_jugador.ficha(self.ana), por_jugador.torneos_de(self.ana),
                                normas="Puntualidad.\n- Llevar dos raquetas\n- Avisar si no vas")
        self.assertTrue(contenido.startswith(b"%PDF"))


@override_settings(EMAIL_HOST="smtp.prueba", CORREO_GMAIL="", DEFAULT_FROM_EMAIL="gestion@gtennis.com")
class CorreoMensualTests(Base):
    def setUp(self):
        super().setUp()
        self.mes = date.today().replace(day=1)
        Participante.objects.create(torneo=self.t, jugador=self.ana, nombre="Ana Pérez")
        Participante.objects.create(torneo=self.otro, jugador=self.ana, nombre="Ana Pérez", certeza="VALIDADO_COACH")
        Participante.objects.create(torneo=self.t, jugador=self.leo, nombre="Leo")
        NormasTorneos.objects.create(texto="Normas del club:\n- Puntualidad\n- Dos raquetas")
        self.p_foto = mock.patch("torneos.pdf.foto_de", return_value="")
        self.p_pdf = mock.patch("torneos.pdf.generar", return_value=PDF_FALSO)
        self.p_foto.start()
        self.p_pdf.start()
        self.addCleanup(self.p_foto.stop)
        self.addCleanup(self.p_pdf.stop)

    def test_se_prepara_el_dia_1_una_vez_y_avisa(self):
        self.assertEqual(mensual.revisar(timezone.make_aware(datetime(2026, 12, 2, 9, 0))), 0)
        self.assertEqual(mensual.revisar(timezone.make_aware(datetime(2026, 12, 1, 7, 59))), 0)
        n = mensual.generar(self.mes)
        self.assertEqual(n, 2)
        self.assertEqual(mensual.generar(self.mes), 0)
        titulos = {(a.usuario_id, a.para_direccion): a.titulo for a in Aviso.objects.all()}
        self.assertIn((None, True), titulos)
        self.assertIn("1 de tu grupo", titulos[(self.u_pablo.id, False)])
        self.assertIn("1 de tu grupo", titulos[(self.u_santi.id, False)])

    def test_no_a_los_de_baja_ni_sin_torneos(self):
        self.leo.activo = False
        self.leo.save()
        Jugador.objects.create(nombre="Sin torneos", entrenador_responsable=self.blas)
        mensual.generar(self.mes)
        self.assertEqual(list(CorreoTorneos.objects.values_list("jugador__nombre", flat=True)), ["Ana Pérez"])

    def test_cada_head_coach_ve_y_valida_los_suyos(self):
        mensual.generar(self.mes)
        url = f"/api/torneos-correos/?mes={self.mes:%Y-%m}"
        self.assertEqual([f["nombre"] for f in self.api(self.u_pablo).get(url).data["filas"]], ["Ana Pérez"])
        self.assertEqual(len(self.api(self.u_dir).get(url).data["filas"]), 2)
        self.assertEqual(self.api(self.u_blas).get(url).status_code, 403)
        leo = CorreoTorneos.objects.get(jugador=self.leo)
        r = self.api(self.u_pablo).post("/api/torneos-correos/validar/", {"ids": [leo.id]}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_la_vista_previa(self):
        mensual.generar(self.mes)
        c = CorreoTorneos.objects.get(jugador=self.ana)
        r = self.api(self.u_pablo).get(f"/api/torneos-correos/{c.id}/")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertIn("Ana Pérez", r.data["asunto"])
        self.assertIn("ITF J30 Silla", r.data["html"])
        # La inscripción abierta, destacada; la que ya cerró, no.
        self.assertIn("Inscripción hasta", r.data["html"])
        self.assertIn("Inscripción cerrada", r.data["html"])
        self.assertIn("Por confirmar", r.data["html"])
        self.assertIn("Dos raquetas", r.data["html"])
        self.assertIn("◀", r.data["texto"])
        self.assertEqual(r.data["destinatarios"], [{"email": "familia.ana@x.es", "quien": "Familia"}])
        self.assertEqual(r.data["responder_a"], ["gestion@gtennis.com", "pablo@gtennis.com"])
        self.assertEqual((r.data["n_torneos"], r.data["por_confirmar"], r.data["inscripciones_abiertas"]), (2, 1, 1))

    def test_validar_congela_y_el_programador_lo_envia(self):
        mensual.generar(self.mes)
        c = CorreoTorneos.objects.get(jugador=self.ana)
        r = self.api(self.u_pablo).post("/api/torneos-correos/validar/", {"ids": [c.id]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        c.refresh_from_db()
        self.assertEqual((c.estado, c.validado_por), ("VALIDADO", self.u_pablo))
        # Lo que cambie después ya no entra en este correo.
        Participante.objects.filter(jugador=self.ana, torneo=self.otro).delete()
        self.assertEqual(mensual.enviar_validados(), 1)
        self.assertEqual(len(mail.outbox), 1)
        m = mail.outbox[0]
        self.assertEqual(m.to, ["familia.ana@x.es"])
        self.assertEqual(m.reply_to, ["gestion@gtennis.com", "pablo@gtennis.com"])
        self.assertIn("ITF J30 Valencia", m.body)
        html = m.alternatives[0][0]
        self.assertIn("ITF J30 Valencia", html)
        self.assertEqual(m.attachments[0][1], PDF_FALSO)
        self.assertTrue(m.attachments[0][0].startswith("Torneos Ana Pérez"))
        c.refresh_from_db()
        self.assertEqual(c.estado, "ENVIADO")
        self.assertEqual(mensual.enviar_validados(), 0)

    def test_sin_correo_no_se_valida_salvo_que_se_escriba(self):
        mensual.generar(self.mes)
        c = CorreoTorneos.objects.get(jugador=self.leo)
        r = self.api(self.u_santi).post("/api/torneos-correos/validar/", {"ids": [c.id]}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("ni correo de la familia", r.data["detail"])
        r = self.api(self.u_santi).post("/api/torneos-correos/validar/",
                                        {"ids": [c.id], "destinatarios": [{"email": "no-vale"}]}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.api(self.u_santi).post("/api/torneos-correos/validar/",
                                        {"ids": [c.id], "destinatarios": [{"email": "papa.leo@x.es", "quien": "Padre"}]},
                                        format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.leo.refresh_from_db()
        self.assertEqual(self.leo.email, "papa.leo@x.es")

    def test_en_ingles_si_la_familia_es_de_ingles(self):
        DatosInforme.objects.create(jugador=self.ana, idioma="EN")
        NormasTorneos.objects.update(texto_en="Club rules:\n- Be on time")
        mensual.generar(self.mes)
        c = CorreoTorneos.objects.get(jugador=self.ana)
        asunto, texto, html = mensual.mensaje(c)
        self.assertIn("tournaments", asunto)
        self.assertIn("Entries until", html)
        self.assertIn("Be on time", html)

    def test_un_envio_que_falla_avisa_y_se_reintenta(self):
        mensual.generar(self.mes)
        c = CorreoTorneos.objects.get(jugador=self.ana)
        self.api(self.u_pablo).post("/api/torneos-correos/validar/", {"ids": [c.id]}, format="json")
        Aviso.objects.all().delete()
        with mock.patch("django.core.mail.EmailMultiAlternatives.send", side_effect=OSError("Gmail caído")):
            self.assertEqual(mensual.enviar_validados(), 0)
        c.refresh_from_db()
        self.assertEqual((c.estado, c.envio_error), ("VALIDADO", "Gmail caído"))
        self.assertEqual(Aviso.objects.get().usuario, self.u_pablo)
        self.assertEqual(mensual.enviar_validados(), 0)  # no se reintenta solo
        r = self.api(self.u_pablo).post(f"/api/torneos-correos/{c.id}/reintentar/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(mensual.enviar_validados(), 1)

    def test_sin_correo_configurado_esperan_sin_avisar(self):
        mensual.generar(self.mes)
        c = CorreoTorneos.objects.get(jugador=self.ana)
        self.api(self.u_pablo).post("/api/torneos-correos/validar/", {"ids": [c.id]}, format="json")
        Aviso.objects.all().delete()
        with override_settings(EMAIL_HOST="", EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
            self.assertEqual(mensual.enviar_validados(), 0)
            self.assertEqual(mensual.enviar_validados(), 0)
        c.refresh_from_db()
        self.assertEqual((c.estado, c.envio_error), ("VALIDADO", ""))
        self.assertFalse(Aviso.objects.exists())
        self.assertEqual(mensual.enviar_validados(), 1)

    def test_descartar_y_recuperar(self):
        mensual.generar(self.mes)
        c = CorreoTorneos.objects.get(jugador=self.ana)
        self.assertEqual(self.api(self.u_pablo).post(f"/api/torneos-correos/{c.id}/descartar/").data["estado"],
                         "DESCARTADO")
        self.assertEqual(mensual.enviar_validados(), 0)
        self.assertEqual(self.api(self.u_pablo).post(f"/api/torneos-correos/{c.id}/recuperar/").data["estado"],
                         "PENDIENTE")

    def test_normas_las_escribe_direccion(self):
        url = "/api/torneos-correos/normas/"
        self.assertEqual(self.api(self.u_pablo).get(url).data["puede_editar"], False)
        self.assertEqual(self.api(self.u_pablo).put(url, {"texto": "x"}, format="json").status_code, 403)
        r = self.api(self.u_dir).put(url, {"texto": "Nuevas normas"}, format="json")
        self.assertEqual((r.status_code, r.data["texto"]), (200, "Nuevas normas"))

    def test_generar_a_mano_solo_direccion(self):
        url = "/api/torneos-correos/generar/"
        self.assertEqual(self.api(self.u_pablo).post(url, {}, format="json").status_code, 403)
        r = self.api(self.u_dir).post(url, {"mes": f"{self.mes:%Y-%m}"}, format="json")
        self.assertEqual(r.data["creados"], 2)


@override_settings(EMAIL_HOST="smtp.prueba", CORREO_GMAIL="", DEFAULT_FROM_EMAIL="gestion@gtennis.com")
class CompeticionTardesTests(Base):
    """25/11/2026: quien coordina Competición de tardes (Alberto Sanz) da de
    alta torneos y lleva en ellos a los de tardes, como un head coach."""

    def setUp(self):
        super().setUp()
        from academy.models import Escuela
        from users.models import Funcion

        ct = Escuela.objects.create(nombre="Competición de tardes", solo_informes=True)
        # Los de tardes tienen la ficha inactiva y no tienen entrenador.
        self.asier = Jugador.objects.create(nombre="Asier", escuela=ct, activo=False, email="asier@x.es")
        self.u_alberto = User.objects.create_user(username="alberto.sanz", password="x", role=User.Role.ENTRENADOR,
                                                  email="alberto@gtennis.com")
        Entrenador.objects.create(nombre="Alberto Sanz", user=self.u_alberto)
        Funcion.objects.create(usuario=self.u_alberto, codigo="COORDINA_TARDES")

    def test_da_de_alta_torneos(self):
        r = self.api(self.u_alberto).post("/api/torneos/", {"nombre": "Copa Tardes", "fecha_inicio": "2027-01-10",
                                                           "fecha_fin": "2027-01-11"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(self.api(self.u_alberto).get("/api/auth/me/").data["lleva_torneos"], True)

    def test_apunta_a_los_de_tardes_y_espera_a_direccion(self):
        lista = self.api(self.u_alberto).get(f"/api/torneos-participantes/jugadores/?torneo={self.t.id}").data
        self.assertEqual([j["nombre"] for j in lista], ["Asier"])
        r = self.apuntar(self.u_alberto, self.asier)
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual((r.data["certeza"], r.data["de_baja"]), ("VALIDADO_COACH", False))
        # A los de la academia no.
        self.assertEqual(self.apuntar(self.u_alberto, self.ana).status_code, 403)
        # Lo ve dirección para el visto bueno final, y Alberto puede moverlo.
        urls = "/api/torneos-participantes/por_confirmar/"
        self.assertEqual([x["nombre"] for x in self.api(self.u_dir).get(urls).data], ["Asier"])
        self.assertEqual(self.api(self.u_alberto).patch(f"/api/torneos-participantes/{r.data['id']}/",
                                                        {"torneo": self.otro.id}, format="json").status_code, 200)

    def test_los_head_coaches_no_los_tocan(self):
        lista = self.api(self.u_pablo).get(f"/api/torneos-participantes/jugadores/?torneo={self.t.id}").data
        self.assertNotIn("Asier", [j["nombre"] for j in lista])
        self.assertEqual(self.apuntar(self.u_pablo, self.asier).status_code, 403)
        self.assertEqual(self.apuntar(self.u_dir, self.asier).status_code, 201)

    def test_dado_de_baja_en_tardes(self):
        self.asier.fecha_baja = date.today() - timedelta(days=1)
        self.asier.save()
        self.assertEqual(self.apuntar(self.u_alberto, self.asier).status_code, 400)

    def test_su_pagina_y_su_correo(self):
        Participante.objects.create(torneo=self.t, jugador=self.asier, nombre="Asier", certeza="PENDIENTE")
        r = self.api(self.u_alberto).get(f"/api/torneos/jugador/{self.asier.id}/")
        self.assertEqual((r.data["jugador"]["de_baja"], len(r.data["torneos"])), (False, 1))
        self.assertIn("Asier", [f["nombre"] for f in self.api(self.u_dir).get("/api/torneos/por_jugador/").data
                                if not f["de_baja"]])
        mes = date.today().replace(day=1)
        with mock.patch("torneos.pdf.foto_de", return_value=""), \
                mock.patch("torneos.pdf.generar", return_value=PDF_FALSO):
            mensual.generar(mes)
            c = CorreoTorneos.objects.get(jugador=self.asier)
            self.assertIn("1 de tu grupo", Aviso.objects.get(usuario=self.u_alberto).titulo)
            self.assertEqual([f["nombre"] for f in self.api(self.u_alberto).get(
                f"/api/torneos-correos/?mes={mes:%Y-%m}").data["filas"]], ["Asier"])
            # Las respuestas de la familia, a gestion@ y a quien coordina tardes.
            self.assertEqual(self.api(self.u_alberto).get(f"/api/torneos-correos/{c.id}/").data["responder_a"],
                             ["gestion@gtennis.com", "alberto@gtennis.com"])
            r = self.api(self.u_alberto).post("/api/torneos-correos/validar/", {"ids": [c.id]}, format="json")
            self.assertEqual(r.data["validados"], 1)
            self.assertEqual(mensual.enviar_validados(), 1)
        self.assertEqual(mail.outbox[0].to, ["asier@x.es"])
        # Pablo (head coach) no ve el correo de un jugador de tardes.
        self.assertEqual(self.api(self.u_pablo).get(f"/api/torneos-correos/?mes={mes:%Y-%m}").data["filas"], [])


class FiltroCircuitosTests(Base):
    def test_varios_circuitos_a_la_vez(self):
        Torneo.objects.filter(pk=self.otro.pk).update(circuito="Challenger")
        Torneo.objects.filter(pk=self.pasado.pk).update(circuito="MARCA")
        c = self.api(self.u_blas)
        nombres = lambda url: sorted(t["nombre"] for t in c.get(url).data)  # noqa: E731
        self.assertEqual(nombres("/api/torneos/?circuito=ITF+Junior"), ["ITF J30 Silla"])
        self.assertEqual(nombres("/api/torneos/?circuito=ITF+Junior&circuito=Challenger"),
                         ["ITF J30 Silla", "ITF J30 Valencia"])
        self.assertEqual(len(c.get("/api/torneos/").data), 3)


class NivelSuperficieYColorTests(Base):
    """04/12/2026: nivel (M15/M25…) y superficie en el listado; los torneos del
    grupo de color de quien mira, destacados."""

    def test_del_nombre(self):
        from .nivel import nivel_del_nombre, superficie_del_nombre

        self.assertEqual(nivel_del_nombre("Manacor M15 $15 Outdoor - Hard"), "M15")
        self.assertEqual(nivel_del_nombre("ITF J200 Hammamet (tierra), Túnez."), "J200")
        self.assertEqual(nivel_del_nombre("Ankara Challenger 50"), "")
        self.assertEqual(superficie_del_nombre("Manacor M15 $15 Outdoor - Hard"), "HARD")
        self.assertEqual(superficie_del_nombre("ITF J200 Hammamet (tierra), Túnez."), "CLAY")
        self.assertEqual(superficie_del_nombre("Mutua Madrid"), "")
        # 09/12/2026: Indoor Hard e Indoor Clay; «Outdoor» no es indoor e
        # indoor sin superficie no se adivina.
        self.assertEqual(superficie_del_nombre("J60 Belgrado (tierra indoor)"), "INDOOR_CLAY")
        self.assertEqual(superficie_del_nombre("Hazebrouck M25 $30 Indoor - Hard"), "INDOOR_HARD")
        self.assertEqual(superficie_del_nombre("Koblenz(indoor hard)100"), "INDOOR_HARD")
        self.assertEqual(superficie_del_nombre("Torneo pista cubierta (dura)"), "INDOOR_HARD")
        self.assertEqual(superficie_del_nombre("Wimbledon Indoor Grass"), "GRASS")
        self.assertEqual(superficie_del_nombre("Lille Indoor 125"), "")
        self.assertEqual(superficie_del_nombre("Roanne Fra 100 indoor H"), "INDOOR_HARD")
        self.assertEqual(superficie_del_nombre("Hamburg Hospitality Open"), "")
        # Abreviatura del final, como en el calendario ATP.
        self.assertEqual(superficie_del_nombre("Campinas CH 75 Cl"), "CLAY")
        self.assertEqual(superficie_del_nombre("Barleta 75 C"), "CLAY")
        self.assertEqual(superficie_del_nombre("Adelaide ATP 250 H"), "HARD")
        self.assertEqual(superficie_del_nombre("Hertogenbosch 250 G"), "GRASS")
        self.assertEqual(superficie_del_nombre("Basilea Sui 500 Hi"), "INDOOR_HARD")
        self.assertEqual(superficie_del_nombre("Cesenatico Ita Eur 50 Ih"), "INDOOR_HARD")
        self.assertEqual(superficie_del_nombre("Torneo Territorial I"), "")
        self.assertEqual(superficie_del_nombre("Chengdu Jm"), "")
        # Si lo dice con palabras, manda eso.
        self.assertEqual(superficie_del_nombre("Open tierra batida C"), "CLAY")

    def test_al_dar_de_alta_y_al_editar(self):
        c = self.api(self.u_pablo)
        r = c.post("/api/torneos/", {"nombre": "Manacor M25 Outdoor - Clay", "fecha_inicio": "2027-02-01",
                                     "fecha_fin": "2027-02-07"}, format="json")
        self.assertEqual((r.status_code, r.data["nivel"], r.data["superficie"]), (201, "M25", "CLAY"), r.data)
        r = c.patch(f"/api/torneos/{r.data['id']}/", {"superficie": "HARD"}, format="json")
        self.assertEqual(r.data["superficie"], "HARD")
        # Deshacer devuelve la superficie de antes.
        c.post("/api/torneos-cambios/deshacer/", {}, format="json")
        self.assertEqual(Torneo.objects.get(pk=r.data["id"]).superficie, "CLAY")

    def test_indoor_al_dar_de_alta_y_a_mano(self):
        """09/12/2026: Indoor Hard e Indoor Clay se rellenan del nombre y se
        pueden elegir a mano."""
        c = self.api(self.u_pablo)
        r = c.post("/api/torneos/", {"nombre": "Lille M25 $30 Indoor - Hard", "fecha_inicio": "2027-02-01",
                                     "fecha_fin": "2027-02-07"}, format="json")
        self.assertEqual((r.status_code, r.data["superficie"]), (201, "INDOOR_HARD"), r.data)
        r = c.patch(f"/api/torneos/{r.data['id']}/", {"superficie": "INDOOR_CLAY"}, format="json")
        self.assertEqual((r.status_code, r.data["superficie"]), (200, "INDOOR_CLAY"), r.data)
        t = Torneo.objects.get(pk=r.data["id"])
        self.assertEqual(t.get_superficie_display(), "Indoor Clay")

    def test_amarillo_los_de_dani_y_orden_dani_pablo_santi(self):
        """04/12/2026: amarillo = los que da de alta Dani Gimeno; en cada semana,
        primero los de Dani, luego Pablo, luego Santi y luego el resto."""
        u_dani = User.objects.create_user(username="daniel.gimeno", password="x", role=User.Role.COACH)
        Coach.objects.create(nombre="Dani", user=u_dani, color="amarillo")
        self.u_pablo.username = "pablo.gil"
        self.u_pablo.save()
        self.u_santi.username = "santi.panzarasa"
        self.u_santi.save()
        alta = lambda u, n: self.api(u).post(  # noqa: E731
            "/api/torneos/", {"nombre": n, "fecha_inicio": "2027-03-01", "fecha_fin": "2027-03-07"}, format="json")
        for u, n in ((self.u_santi, "De Santi"), (self.u_dir, "De dirección"), (u_dani, "De Dani"), (self.u_pablo, "De Pablo")):
            self.assertEqual(alta(u, n).status_code, 201)
        lista = self.api(self.u_blas).get("/api/torneos/?desde=2027-03-01&hasta=2027-03-07").data
        datos = {t["nombre"]: (t["orden_creador"], t["amarillo"]) for t in lista}
        self.assertEqual(datos, {"De Dani": (0, True), "De Pablo": (1, False), "De Santi": (2, False),
                                 "De dirección": (3, False)})
        # Un jugador amarillo no pinta de amarillo un torneo que no es de Dani.
        self.assertNotIn("color", lista[0]["jugadores"][0] if lista[0]["jugadores"] else {})
        self.assertNotIn("mi_color", self.api(self.u_blas).get("/api/torneos/resumen/").data)

    def test_amarillo_los_profesionales_los_ponga_quien_los_ponga(self):
        """15/12/2026: M, W, Challenger, ATP y WTA, en amarillo y los primeros,
        también los de dirección; Junior, MARCA y demás, no."""
        def alta(u, nombre, circuito=""):
            r = self.api(u).post("/api/torneos/", {"nombre": nombre, "circuito": circuito, "fecha_inicio": "2027-03-01",
                                                   "fecha_fin": "2027-03-07"}, format="json")
            self.assertEqual(r.status_code, 201, r.data)
        si = [("M15 Tunez", "ITF M"), ("W75 Tunez", "ITF W"), ("Caltanissetta 25 Cl", "ITF M y W"),
              ("Cap Cana Dom 175 H", "Challenger"), ("Conde de Godo BCN", "ATP"), ("Madrid", "WTA"),
              ("M25 Antalya", ""), ("CH Oeiras POR 75", "")]
        no = [("ITF J60 Nice", "ITF Junior"), ("Marca - Club de Tenis Carlet", "MARCA"),
              ("Warriors Tour Master I", "TTK Warriors"), ("Mutua Murcia", "Mutua Madrid Open Sub-16"),
              ("UTR PTT Barcelona Men", "UTR Pro Tennis Tour"), ("Champions Cup - Madrid", "Champions Cup/Bowl"),
              ("ITF J30 Porto", ""), ("Copa de Navidad", "")]
        for i, (nombre, circuito) in enumerate(si + no):
            alta((self.u_dir, self.u_pablo, self.u_santi)[i % 3], nombre, circuito)
        lista = self.api(self.u_blas).get("/api/torneos/?desde=2027-03-01&hasta=2027-03-07").data
        self.assertEqual({t["nombre"] for t in lista if t["amarillo"]}, {n for n, _ in si})
        self.assertEqual({t["nombre"] for t in lista if t["orden_creador"] == 0}, {n for n, _ in si})


@override_settings(EMAIL_HOST="smtp.prueba", CORREO_GMAIL="", DEFAULT_FROM_EMAIL="gestion@gtennis.com")
class TramoDelCorreoTests(Base):
    """10/12/2026 (Sergio): el día 1, ese mes y el siguiente; con el mes ya
    empezado (desde el día 2), lo que queda de él y los dos siguientes. El PDF
    de la página del jugador cubre lo mismo y lleva las normas."""

    MES = date(2030, 3, 1)

    def setUp(self):
        super().setUp()
        self.marta = Jugador.objects.create(nombre="Marta", entrenador_responsable=self.blas, email="marta@x.es")
        self.mayo = Torneo.objects.create(nombre="ITF J60 Mayo", fecha_inicio=date(2030, 5, 10),
                                          fecha_fin=date(2030, 5, 12))
        Participante.objects.create(torneo=self.mayo, jugador=self.marta, nombre="Marta")
        NormasTorneos.objects.create(texto="Normas del club:\n- Mínimo 3 jugadores", texto_en="Rules:\n- At least 3 players")
        for p in (mock.patch("torneos.pdf.foto_de", return_value=""),
                  mock.patch("torneos.pdf.generar", return_value=PDF_FALSO)):
            p.start()
            self.addCleanup(p.stop)

    def hoy(self, d):
        return mock.patch.object(mensual.timezone, "localdate", return_value=d)

    def test_fin_del_tramo(self):
        casos = [
            (date(2026, 12, 1), date(2026, 12, 1), date(2027, 1, 31)),   # el día 1: dic + ene
            (date(2026, 12, 1), date(2026, 12, 2), date(2027, 2, 28)),   # ya empezado: + feb
            (date(2026, 12, 1), date(2026, 12, 31), date(2027, 2, 28)),
            (date(2027, 1, 1), date(2026, 12, 20), date(2027, 2, 28)),   # preparado antes de tiempo
        ]
        for mes, hoy, fin in casos:
            self.assertEqual(mensual.fin_del_tramo(mes, hoy), fin, (mes, hoy))

    def test_nombres_de_los_meses(self):
        from torneos import pdf

        tres = [date(2026, 12, 1), date(2027, 1, 1), date(2027, 2, 1)]
        self.assertEqual(pdf.lista_meses(tres), "diciembre, enero y febrero")
        self.assertEqual(pdf.lista_meses(tres[:2], "EN"), "December and January")
        self.assertEqual(pdf.lista_meses(tres[:1]), "diciembre")
        # Un correo validado antes del cambio no guardaba el tramo: eran dos meses.
        self.assertEqual(mensual._meses({"mes": "2026-12-01"}, "ES"), "diciembre y enero")

    def test_el_dia_1_no_entra_el_tercer_mes_y_el_2_si(self):
        with self.hoy(self.MES):
            self.assertNotIn(self.marta, mensual.jugadores_con_torneos(self.MES))
        with self.hoy(date(2030, 3, 2)):
            self.assertIn(self.marta, mensual.jugadores_con_torneos(self.MES))
            self.assertEqual(mensual.generar(self.MES), 1)
            c = CorreoTorneos.objects.get(jugador=self.marta)
            asunto, texto, html = mensual.mensaje(c)
            self.assertEqual(asunto, "Torneos de marzo, abril y mayo · Marta · G Tenis")
            self.assertIn("torneos de marzo, abril y mayo", texto)
            self.assertIn("ITF J60 Mayo", html)
            self.assertIn("Mínimo 3 jugadores", html)
            nombre, _ = mensual.pdf_de(c)
            self.assertEqual(nombre, "Torneos Marta marzo, abril y mayo.pdf")
            # Al validar se guarda el tramo con el contenido.
            self.api(self.u_pablo).post("/api/torneos-correos/validar/", {"ids": [c.id]}, format="json")
            c.refresh_from_db()
            self.assertEqual((c.estado, c.contenido["desde"], c.contenido["hasta"]),
                             ("VALIDADO", "2030-03-02", "2030-05-31"))
        # Validado, ya no cambia aunque pasen los días.
        with self.hoy(date(2030, 4, 1)):
            self.assertEqual(mensual.mensaje(c)[0], "Torneos de marzo, abril y mayo · Marta · G Tenis")

    def test_el_pdf_de_la_pagina_lleva_el_tramo_y_las_normas(self):
        from torneos import pdf

        lejos = Torneo.objects.create(nombre="Lejos", fecha_inicio=date.today() + timedelta(days=120),
                                      fecha_fin=date.today() + timedelta(days=122))
        Participante.objects.create(torneo=self.t, jugador=self.ana, nombre="Ana Pérez")
        Participante.objects.create(torneo=lejos, jugador=self.ana, nombre="Ana Pérez")
        r = self.api(self.u_blas).get(f"/api/torneos/jugador/{self.ana.id}/pdf/")
        self.assertEqual(r.status_code, 200)
        args, kwargs = pdf.generar.call_args
        self.assertEqual([f["nombre"] for f in args[1]], ["ITF J30 Silla"])
        self.assertIn("Mínimo 3 jugadores", kwargs["normas"])
        self.assertTrue(kwargs["subtitulo"].startswith("Torneos de "))
        r = self.api(self.u_blas).get(f"/api/torneos/jugador/{self.ana.id}/pdf/?idioma=EN")
        self.assertIn("At least 3 players", pdf.generar.call_args.kwargs["normas"])
        # La página sigue enseñando toda la temporada.
        r = self.api(self.u_blas).get(f"/api/torneos/jugador/{self.ana.id}/")
        self.assertEqual([t["nombre"] for t in r.data["torneos"]], ["ITF J30 Silla", "Lejos"])


class CalendariosCuandoQuieranTests(Base):
    """10/12/2026 (Sergio): el PDF cuando se quiera, eligiendo las fechas, y
    los de un grupo de una vez en un ZIP."""

    def setUp(self):
        super().setUp()
        self.lejos = Torneo.objects.create(nombre="Lejos", fecha_inicio=date.today() + timedelta(days=120),
                                           fecha_fin=date.today() + timedelta(days=122))
        Participante.objects.create(torneo=self.t, jugador=self.ana, nombre="Ana Pérez")
        Participante.objects.create(torneo=self.lejos, jugador=self.ana, nombre="Ana Pérez")
        NormasTorneos.objects.create(texto="- Mínimo 3 jugadores")
        for p in (mock.patch("torneos.pdf.foto_de", return_value=""),
                  mock.patch("torneos.pdf.generar", return_value=PDF_FALSO)):
            p.start()
            self.addCleanup(p.stop)

    def test_periodos(self):
        from torneos import calendarios as cal

        hoy = date(2026, 12, 10)
        self.assertEqual(cal.periodo("correo", hoy=hoy), (hoy, date(2027, 2, 28)))
        self.assertEqual(cal.periodo("temporada", hoy=hoy), (hoy, None))
        self.assertEqual(cal.periodo("fechas", date(2027, 1, 1), date(2027, 3, 31), hoy=hoy),
                         (date(2027, 1, 1), date(2027, 3, 31)))
        with self.assertRaises(cal.PeriodoError):
            cal.periodo("fechas", date(2027, 3, 1), date(2027, 1, 1))
        with self.assertRaises(cal.PeriodoError):
            cal.periodo("siempre")
        self.assertEqual(cal.titulo("fechas", date(2026, 12, 10), date(2027, 2, 28)),
                         ("Torneos del 10 dic al 28 feb", "del 10 dic al 28 feb"))
        self.assertTrue(cal.titulo("temporada", date(2026, 12, 10), None, "EN")[0].startswith("Tournaments from "))
        self.assertTrue(cal.titulo("temporada", date(2026, 12, 10), None)[0].startswith("Torneos desde el 10"))

    def pide(self, url):
        from torneos import pdf

        r = self.api(self.u_blas).get(url)
        return r, (pdf.generar.call_args if pdf.generar.called else None)

    def test_el_pdf_del_jugador_con_el_periodo_elegido(self):
        url = f"/api/torneos/jugador/{self.ana.id}/pdf/"
        r, llamada = self.pide(url)
        self.assertEqual([f["nombre"] for f in llamada.args[1]], ["ITF J30 Silla"])
        r, llamada = self.pide(url + "?periodo=temporada")
        self.assertEqual([f["nombre"] for f in llamada.args[1]], ["ITF J30 Silla", "Lejos"])
        self.assertIn("Mínimo 3 jugadores", llamada.kwargs["normas"])
        hasta = date.today() + timedelta(days=200)
        r, llamada = self.pide(url + f"?periodo=fechas&desde={self.lejos.fecha_inicio}&hasta={hasta}")
        self.assertEqual([f["nombre"] for f in llamada.args[1]], ["Lejos"])
        self.assertTrue(llamada.kwargs["subtitulo"].startswith("Torneos del "))
        r = self.api(self.u_blas).get(url + "?periodo=fechas&desde=2027-03-01&hasta=2027-01-01")
        self.assertEqual(r.status_code, 400)
        self.assertIn("antes", r.data["detail"])
        r = self.api(self.u_blas).get(url + "?periodo=fechas&desde=2027-02-31")
        self.assertEqual(r.status_code, 400)

    def test_los_de_un_grupo_en_un_zip(self):
        import io
        import zipfile

        from torneos import pdf

        DatosInforme.objects.create(jugador=self.ana, idioma="EN")
        url = (f"/api/torneos/calendarios/?jugadores={self.ana.id},{self.leo.id}"
               f"&periodo=temporada&grupo=Grupo turquesa · Pablo")
        r = self.api(self.u_blas).get(url)  # cualquiera con sesión, como el PDF de uno
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/zip")
        self.assertIn("Calendarios%20de%20torneos%20Grupo%20turquesa", r["Content-Disposition"])
        nombres = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
        # Leo no tiene torneos por delante: fuera.
        self.assertEqual(len(nombres), 1)
        self.assertTrue(nombres[0].startswith("Torneos Ana Pérez"))
        # En el idioma de su familia, salvo que se pida otro.
        self.assertEqual(pdf.generar.call_args.kwargs["idioma"], "EN")
        self.api(self.u_blas).get(url + "&idioma=ES")
        self.assertEqual(pdf.generar.call_args.kwargs["idioma"], "ES")
        r = self.api(self.u_blas).get(f"/api/torneos/calendarios/?jugadores={self.leo.id}")
        self.assertEqual((r.status_code, r.data["detail"]), (400, "Ninguno tiene torneos en esas fechas."))
        r = self.api(self.u_blas).get("/api/torneos/calendarios/?jugadores=")
        self.assertEqual(r.status_code, 400)

    def test_dos_fichas_con_el_mismo_nombre_no_se_pisan(self):
        import io
        import zipfile

        otra = Jugador.objects.create(nombre="Ana Pérez", entrenador_responsable=self.mario)
        Participante.objects.create(torneo=self.otro, jugador=otra, nombre="Ana Pérez")
        r = self.api(self.u_blas).get(f"/api/torneos/calendarios/?jugadores={self.ana.id},{otra.id}&periodo=temporada")
        self.assertEqual(len(set(zipfile.ZipFile(io.BytesIO(r.content)).namelist())), 2)

    def test_cada_fila_lleva_su_grupo(self):
        from academy.models import Escuela

        tardes = Escuela.objects.create(nombre="Competición de tardes", solo_informes=True)
        lola = Jugador.objects.create(nombre="Lola", escuela=tardes, activo=False)
        Participante.objects.create(torneo=self.t, jugador=lola, nombre="Lola")
        Participante.objects.create(torneo=self.t, jugador=self.leo, nombre="Leo")
        Participante.objects.create(torneo=self.t, nombre="Sin ficha")
        filas = {f["nombre"]: f for f in self.api(self.u_blas).get("/api/torneos/por_jugador/").data}
        self.assertEqual(filas["Ana Pérez"]["grupo_nombre"], "Grupo turquesa · Pablo")
        self.assertEqual(filas["Leo"]["grupo_nombre"], "Grupo naranja · Santi")
        self.assertEqual(filas["Lola"]["grupo"], "tardes")
        self.assertEqual(filas["Sin ficha"]["grupo"], "sin-grupo")
        self.assertIn("qualy_inicio", filas["Ana Pérez"]["torneos"][0])

