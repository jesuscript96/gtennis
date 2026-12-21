"""23/12/2026: un envío del calendario a todos los móviles (padres y jugador),
diga lo que diga la ficha, y hablándole de tú al jugador."""
from datetime import timedelta
from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.utils import timezone

from academy.models import Jugador
from torneos import mensual
from torneos.models import CorreoTorneos, Participante, Torneo

from . import meta, servicio
from .models import Contacto, Mensaje
from .tests import MADRE, PADRE, Base

HIJA = "34644555666"


class ATodosTests(Base):
    def setUp(self):
        super().setUp()
        cache.clear()
        hoy = timezone.localdate()
        t = Torneo.objects.create(nombre="ITF J30 Silla", fecha_inicio=hoy + timedelta(days=3),
                                  fecha_fin=hoy + timedelta(days=6))
        Participante.objects.create(torneo=t, jugador=self.ana, nombre="Ana Pérez", certeza="CONFIRMADO")
        for p in (mock.patch.object(mensual, "pdf_de", return_value=("calendario.pdf", b"%PDF")),
                  mock.patch.object(servicio, "cuando_toca", side_effect=lambda ahora=None: ahora or timezone.now())):
            p.start()
            self.addCleanup(p.stop)
        self.estado = "APPROVED"
        p = mock.patch.object(meta, "plantillas", side_effect=lambda: {
            ("calendario_torneos_jugador_v1", "es"): {"status": self.estado}})
        p.start()
        self.addCleanup(p.stop)

    def mandar(self, **mas):
        grupo = next(iter(mensual.grupos_para(self.u_dir)))
        r = self.api(self.u_dir).post("/api/torneos-correos/grupo/", {"grupo": grupo, **mas}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        mensual.enviar_validados()
        servicio.despachar_pendientes()
        return {j["to"]: j["template"]["name"] for j in self.enviados()}

    def moviles(self):
        self.contacto()
        self.contacto(PADRE, "Padre")
        Contacto.objects.create(jugador=self.ana, telefono=HIJA, de="JUGADOR", acepta=True)

    def test_a_todos_aunque_la_ficha_diga_padres(self):
        self.moviles()
        self.assertEqual(self.mandar(a_todos=True, actualizacion=False), {
            MADRE: "calendario_torneos_v1", PADRE: "calendario_torneos_v1", HIJA: "calendario_torneos_jugador_v1"})
        self.assertEqual(len(mail.outbox), 0)
        m = Mensaje.objects.get(telefono=HIJA)
        self.assertEqual(len(m.variables), 1)
        self.assertIn("tu calendario de torneos para", m.texto)

    def test_sin_aprobar_va_el_texto_de_siempre(self):
        self.estado = "PENDING"
        self.moviles()
        self.assertEqual(set(self.mandar(a_todos=True, actualizacion=False).values()), {"calendario_torneos_v1"})

    def test_sin_pedirlo_sigue_lo_de_la_ficha(self):
        self.moviles()
        self.assertEqual(self.mandar(), {MADRE: "calendario_torneos_actualizado_v1",
                                         PADRE: "calendario_torneos_actualizado_v1"})

    def test_ficha_solo_al_jugador_y_movil_dado_de_alta_como_de_los_padres(self):
        self.contacto()
        Jugador.objects.filter(pk=self.ana.pk).update(calendarios_a="JUGADOR", telefono_jugador=f"+{MADRE}")
        self.assertEqual(self.mandar(a_todos=True, actualizacion=False), {MADRE: "calendario_torneos_jugador_v1"})

    def test_por_correo_uno_a_los_padres_y_otro_al_jugador(self):
        Jugador.objects.filter(pk=self.ana.pk).update(email_jugador="ana@x.es")
        self.assertEqual(self.mandar(a_todos=True, actualizacion=False), {})
        self.assertEqual([m.to for m in mail.outbox], [["familia@x.es"], ["ana@x.es"]])
        self.assertIn("a los que está apuntado Ana Pérez", mail.outbox[0].body)
        self.assertTrue(mail.outbox[1].subject.startswith("Tus torneos de"))
        self.assertIn("Estos son tus torneos de", mail.outbox[1].body)

    def test_si_no_llega_a_nadie_por_correo_a_todos(self):
        Jugador.objects.filter(pk=self.ana.pk).update(email_jugador="ana@x.es")
        self.contacto()
        self.mandar(a_todos=True, actualizacion=False)
        m = Mensaje.objects.get()
        servicio.apuntar_estado({"id": m.wamid, "status": "failed", "timestamp": "1766300000",
                                 "errors": [{"code": 131049, "title": "No"}]})
        mensual.enviar_validados()
        self.assertEqual([x.to for x in mail.outbox], [["familia@x.es"], ["ana@x.es"]])
        self.assertEqual(CorreoTorneos.objects.get().canal, "CORREO")
