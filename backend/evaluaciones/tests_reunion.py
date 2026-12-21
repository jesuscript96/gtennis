"""Reunión del entrenador con el jugador antes de enviar el informe (02/12/2026).

Con el informe validado, el entrenador que hizo el tenis pone el día y la hora
de la reunión y confirma que la ha hecho; hasta entonces solo dirección y el
head coach que lo valida pueden enviarlo a la familia. Los invitados no pasan
por reunión y corregir el informe después no obliga a repetirla.
"""
from datetime import datetime, timedelta
from unittest import mock

from django.core import mail
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from academy.models import Aviso, Coach, Entrenador, Escuela, Invitado, Jugador
from users.models import Funcion, User

from . import informes, recordatorios
from .models import Evaluacion, EvaluacionFisica, Informe, RecordatorioReunion

DEST = [{"email": "familia@example.com", "quien": "Madre"}]


@override_settings(EMAIL_HOST="smtp.prueba", CORREO_GMAIL="", ANTHROPIC_API_KEY="",
                   GOOGLE_SERVICE_ACCOUNT_JSON="", DRIVE_INFORMES_ID="", DRIVE_CT_USUARIO="",
                   DEFAULT_FROM_EMAIL="gestion@gtennis.com")
class Base(TestCase):
    """Santi es el head coach rojo; Patricio, entrenador de su color, evalúa a
    Ana (Alto rendimiento). Alberto valida tardes (Nino). Administración envía."""

    def setUp(self):
        pdf = mock.patch.object(informes, "pdf_de", return_value=("informe.pdf", b"%PDF-1.4 prueba"))
        pdf.start()
        self.addCleanup(pdf.stop)
        mk = lambda n, r: User.objects.create_user(username=n, password="x", role=r)  # noqa: E731
        self.dir = mk("dir", User.Role.SUPERADMIN)
        self.adm = mk("administracion", User.Role.ADMINISTRACION)
        self.alberto = mk("alberto.sanz", User.Role.ENTRENADOR)
        Funcion.objects.create(usuario=self.alberto, codigo="VALIDA_INFORMES")
        Funcion.objects.create(usuario=self.alberto, codigo="COORDINA_TARDES")
        self.santi = mk("santi", User.Role.COACH)
        self.u_patricio = mk("patricio", User.Role.ENTRENADOR)
        self.u_otro = mk("otro", User.Role.ENTRENADOR)
        self.patricio = Entrenador.objects.create(nombre="Patricio", user=self.u_patricio)
        self.otro = Entrenador.objects.create(nombre="Otro", user=self.u_otro)
        Coach.objects.create(nombre="Santi", color="rojo", user=self.santi).entrenadores.add(self.patricio,
                                                                                               self.otro)
        ar, _ = Escuela.objects.get_or_create(nombre="Alto Rendimiento")
        ct, _ = Escuela.objects.update_or_create(nombre="Competición de tardes", defaults={"solo_informes": True})
        self.ana = Jugador.objects.create(nombre="Ana Rojo", escuela=ar, entrenador_responsable=self.patricio)
        self.nino = Jugador.objects.create(nombre="Nino Tardes", escuela=ct, activo=False)
        self.tom = Jugador.objects.create(nombre="Tom Guest", escuela=ar)
        Invitado.objects.create(nombre="Tom Guest", entrenador_solicitante=self.patricio,
                                estado=Invitado.Estado.APROBADO, jugador_creado=self.tom)

    def informe(self, jugador, estado="VALIDADO", evaluador=None, validado_por=None, dias=0):
        evaluador = evaluador or self.u_patricio
        t = Evaluacion.objects.create(jugador=jugador, evaluador=evaluador, estado="TERMINADA",
                                      nombre_evaluador=getattr(getattr(evaluador, "entrenador", None), "nombre", ""))
        f = (EvaluacionFisica.objects.create(jugador=jugador, estado="TERMINADA")
             if jugador != self.ana else None)
        validado = timezone.now() - timedelta(days=dias) if estado == "VALIDADO" else None
        return Informe.objects.create(jugador=jugador, tenis=t, fisica=f, estado=estado, destinatarios=DEST,
                                      validado_en=validado, validado_por=validado_por if validado else None)

    def api(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def reunion(self, user, inf, **datos):
        return self.api(user).post(f"/api/informes/{inf.id}/reunion/", datos, format="json")

    def enviar(self, user, inf, cuando=None):
        return self.api(user).post(f"/api/informes/{inf.id}/enviar/", {"cuando": cuando} if cuando else {},
                                   format="json")


class AprobarTests(Base):
    def test_al_aprobar_el_entrenador_tiene_que_fijar_la_reunion(self):
        inf = self.informe(self.ana, estado="PENDIENTE")
        r = self.api(self.santi).post(f"/api/informes/{inf.id}/aprobar/", {"destinatarios": DEST}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["falta_reunion"])
        aviso = Aviso.objects.get(usuario=self.u_patricio)
        self.assertIn("fija la reunión", aviso.titulo)
        self.assertEqual(mail.outbox, [])

    def test_tardes_aprobado_por_quien_no_envia_no_avisa_hasta_la_reunion(self):
        # Quien valida sin enviar: otro con «Valida informes», no Alberto, que
        # desde el 21/12/2026 envía los de tardes.
        salva = User.objects.create_user(username="salva", password="x", role=User.Role.ENTRENADOR)
        Funcion.objects.create(usuario=salva, codigo="VALIDA_INFORMES")
        inf = self.informe(self.nino, estado="PENDIENTE", evaluador=salva)
        r = self.api(salva).post(f"/api/informes/{inf.id}/aprobar/", {"destinatarios": DEST}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(Aviso.objects.filter(titulo__contains="listo para enviar").exists())
        self.assertEqual(self.reunion(salva, inf, hecha=True).status_code, 200)
        avisados = set(Aviso.objects.filter(titulo__contains="listo para enviar").values_list("usuario__username",
                                                                                               flat=True))
        self.assertEqual(avisados, {"dir", "administracion", "alberto.sanz"})

    def test_tardes_lo_aprueba_alberto_y_lo_envia_el(self):
        inf = self.informe(self.nino, estado="PENDIENTE", evaluador=self.alberto)
        r = self.api(self.alberto).post(f"/api/informes/{inf.id}/aprobar/", {"destinatarios": DEST}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["puede_enviar"])
        self.assertEqual(self.reunion(self.alberto, inf, hecha=True).status_code, 200)
        self.assertFalse(Aviso.objects.filter(titulo__contains="listo para enviar").exists())
        self.assertEqual(self.enviar(self.alberto, inf).status_code, 200)
        self.assertEqual(len(mail.outbox), 1)

    def test_invitado_sin_reunion(self):
        inf = self.informe(self.tom, estado="PENDIENTE")
        r = self.api(self.dir).post(f"/api/informes/{inf.id}/aprobar/", {"destinatarios": DEST}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["reunion"])
        self.assertFalse(r.json()["falta_reunion"])
        self.assertFalse(Aviso.objects.filter(titulo__contains="reunión").exists())
        self.assertEqual(self.enviar(self.adm, inf).status_code, 200)
        self.assertEqual(self.reunion(self.dir, inf, hecha=True).status_code, 403)


class EnvioTests(Base):
    def test_administracion_espera_a_la_reunion(self):
        inf = self.informe(self.ana, validado_por=self.santi)
        for cuando in (None, "manana"):
            r = self.enviar(self.adm, inf, cuando)
            self.assertEqual(r.status_code, 400, r.content)
            self.assertIn("Falta la reunión", r.json()["detail"])
        self.assertEqual(mail.outbox, [])
        self.assertEqual(self.reunion(self.u_patricio, inf, hecha=True, nota="Vino con su madre").status_code, 200)
        self.assertEqual(self.enviar(self.adm, inf).status_code, 200)
        inf.refresh_from_db()
        self.assertFalse(inf.enviado_sin_reunion)
        self.assertEqual(len(mail.outbox), 1)

    def test_direccion_y_head_coach_pueden_enviar_antes(self):
        for quien in (self.dir, self.santi):
            inf = self.informe(self.ana, validado_por=self.santi)
            r = self.enviar(quien, inf)
            self.assertEqual(r.status_code, 200, r.content)
            inf.refresh_from_db()
            self.assertTrue(inf.enviado_sin_reunion)
            # La reunión sigue pendiente y se puede confirmar después.
            self.assertTrue(inf.falta_reunion)
            self.assertEqual(self.reunion(self.u_patricio, inf, hecha=True).status_code, 200)

    def test_programado_por_direccion_sale_aunque_no_haya_reunion(self):
        inf = self.informe(self.ana)
        self.assertEqual(self.enviar(self.dir, inf, "manana").status_code, 200)
        inf.refresh_from_db()
        self.assertEqual(informes.enviar_programados(inf.envio_programado + timedelta(minutes=1)), 1)
        inf.refresh_from_db()
        self.assertTrue(inf.enviado_sin_reunion)

    def test_lo_enviado_antes_no_pide_reunion(self):
        inf = self.informe(self.ana)
        Informe.objects.filter(pk=inf.pk).update(enviado_en=timezone.now(), enviado_por=self.dir)
        r = self.api(self.dir).get(f"/api/informes/{inf.id}/")
        self.assertIsNone(r.json()["reunion"])
        self.assertFalse(r.json()["falta_reunion"])
        self.assertEqual(self.enviar(self.adm, inf).status_code, 200)  # reenviar


class ReunionTests(Base):
    def test_el_entrenador_fija_y_confirma_aunque_no_entre_en_informes(self):
        inf = self.informe(self.ana, validado_por=self.santi)
        r = self.reunion(self.u_patricio, inf, cuando="2026-12-12T18:00")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["reunion"]["prevista"].startswith("2026-12-12T18:00"))
        self.assertTrue(r.json()["reunion"]["es_mia"])
        r = self.reunion(self.u_patricio, inf, hecha=True, nota="  Bien  ")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNotNone(r.json()["reunion"]["hecha_en"])
        inf.refresh_from_db()
        self.assertEqual((inf.reunion_hecha_por, inf.reunion_nota), (self.u_patricio, "Bien"))
        # A Santi, que lo aprobó y lo envía, le llega que ya puede enviarlo.
        self.assertTrue(Aviso.objects.filter(usuario=self.santi, titulo__contains="listo para enviar").exists())
        # Sigue sin entrar al resto de Informes.
        self.assertEqual(self.api(self.u_patricio).get(f"/api/informes/{inf.id}/").status_code, 403)

    def test_quitar_la_fecha(self):
        inf = self.informe(self.ana)
        self.reunion(self.u_patricio, inf, cuando="2026-12-12T18:00")
        r = self.reunion(self.u_patricio, inf, cuando=None)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["reunion"]["prevista"])

    def test_otro_entrenador_no_puede(self):
        inf = self.informe(self.ana)
        r = self.reunion(self.u_otro, inf, hecha=True)
        self.assertIn(r.status_code, (403, 404))
        inf.refresh_from_db()
        self.assertIsNone(inf.reunion_hecha_en)

    def test_quien_valida_puede_hacerlo_en_su_nombre(self):
        for quien in (self.santi, self.dir):
            inf = self.informe(self.ana)
            self.assertEqual(self.reunion(quien, inf, hecha=True).status_code, 200)

    def test_solo_con_el_informe_validado(self):
        inf = self.informe(self.ana, estado="PENDIENTE")
        r = self.reunion(self.dir, inf, cuando="2026-12-12T18:00")
        self.assertEqual(r.status_code, 400)

    def test_fecha_no_valida(self):
        inf = self.informe(self.ana)
        self.assertEqual(self.reunion(self.u_patricio, inf, cuando="mañana").status_code, 400)

    def test_deshacer(self):
        inf = self.informe(self.ana)
        self.reunion(self.u_patricio, inf, hecha=True)
        r = self.reunion(self.u_patricio, inf, hecha=False)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["reunion"]["hecha_en"])
        # Programado para salir: primero se cancela el envío.
        self.reunion(self.u_patricio, inf, hecha=True)
        self.assertEqual(self.enviar(self.adm, inf, "manana").status_code, 200)
        self.assertEqual(self.reunion(self.u_patricio, inf, hecha=False).status_code, 400)
        # Ya enviado después de la reunión: se queda hecha.
        self.api(self.adm).post(f"/api/informes/{inf.id}/cancelar_envio/", {}, format="json")
        self.assertEqual(self.enviar(self.adm, inf).status_code, 200)
        self.assertEqual(self.reunion(self.u_patricio, inf, hecha=False).status_code, 400)

    def test_corregir_despues_no_obliga_a_repetirla(self):
        inf = self.informe(self.ana, validado_por=self.santi)
        self.reunion(self.u_patricio, inf, hecha=True)
        self.assertEqual(self.api(self.santi).post(f"/api/informes/{inf.id}/reabrir/", {}, format="json")
                         .status_code, 200)
        Informe.objects.filter(pk=inf.pk).update(estado="PENDIENTE")
        Aviso.objects.all().delete()
        r = self.api(self.santi).post(f"/api/informes/{inf.id}/aprobar/", {"destinatarios": DEST}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.json()["falta_reunion"])
        self.assertFalse(Aviso.objects.filter(titulo__contains="fija la reunión").exists())
        self.assertEqual(self.enviar(self.adm, inf).status_code, 200)

    def test_en_la_lista_de_evaluaciones_del_entrenador(self):
        inf = self.informe(self.ana)
        ls = self.api(self.u_patricio).get("/api/evaluaciones/").json()
        r = next(e for e in ls if e["id"] == inf.tenis_id)["informe"]["reunion"]
        self.assertEqual((r["es_mia"], r["puede"], r["puede_enviar_antes"]), (True, True, False))
        ls = self.api(self.santi).get("/api/evaluaciones/").json()
        r = next(e for e in ls if e["id"] == inf.tenis_id)["informe"]["reunion"]
        self.assertEqual((r["es_mia"], r["puede"], r["puede_enviar_antes"]), (False, True, True))


class RecordatoriosTests(Base):
    def hora(self, dias=0, h=9):
        d = timezone.localdate() + timedelta(days=dias)
        return timezone.make_aware(datetime(d.year, d.month, d.day, h, 0))

    def titulos(self, user):
        return list(Aviso.objects.filter(usuario=user).values_list("titulo", flat=True))

    def test_a_los_7_dias_sin_fecha_una_sola_vez(self):
        self.informe(self.ana, dias=6)
        self.assertEqual(recordatorios.revisar_reuniones(self.hora()), 0)
        self.assertEqual(recordatorios.revisar_reuniones(self.hora(1)), 1)
        self.assertEqual(self.titulos(self.u_patricio), ["Informe validado sin fecha de reunión"])
        self.assertEqual(recordatorios.revisar_reuniones(self.hora(2)), 0)

    def test_con_fecha_no_hay_aviso_de_7_dias_y_si_el_mismo_dia_y_el_siguiente(self):
        inf = self.informe(self.ana, dias=8)
        inf.reunion_prevista = self.hora(1, h=18)
        inf.save()
        self.assertEqual(recordatorios.revisar_reuniones(self.hora()), 0)
        self.assertEqual(recordatorios.revisar_reuniones(self.hora(1)), 1)
        aviso = Aviso.objects.get(usuario=self.u_patricio)
        self.assertEqual(aviso.titulo, "Hoy tienes reunión con el jugador")
        self.assertIn("Ana Rojo a las 18:00", aviso.mensaje)
        self.assertEqual(recordatorios.revisar_reuniones(self.hora(2)), 1)
        self.assertIn("¿Hiciste la reunión?", self.titulos(self.u_patricio))
        self.assertEqual(recordatorios.revisar_reuniones(self.hora(3)), 0)

    def test_a_los_14_dias_tambien_al_head_coach(self):
        self.informe(self.ana, dias=14)
        self.assertEqual(recordatorios.revisar_reuniones(self.hora()), 1)
        self.assertEqual(self.titulos(self.u_patricio), ["Reunión pendiente desde hace dos semanas"])
        aviso = Aviso.objects.get(usuario=self.santi)
        self.assertEqual(aviso.titulo, "Reuniones con jugadores sin hacer")
        self.assertIn("Ana Rojo (Patricio)", aviso.mensaje)

    def test_tardes_a_quien_coordina(self):
        self.informe(self.nino, evaluador=self.u_patricio, dias=15)
        recordatorios.revisar_reuniones(self.hora())
        self.assertIn("Reuniones con jugadores sin hacer", self.titulos(self.alberto))

    def test_nada_si_esta_hecha_o_es_invitado(self):
        inf = self.informe(self.ana, dias=20)
        inf.reunion_hecha_en = timezone.now()
        inf.save()
        self.informe(self.tom, dias=20)
        self.assertEqual(recordatorios.revisar_reuniones(self.hora()), 0)
        self.assertFalse(RecordatorioReunion.objects.exists())
        self.assertFalse(Aviso.objects.exists())

    def test_agrupa_por_persona(self):
        self.informe(self.ana, dias=7)
        otra = Jugador.objects.create(nombre="Eva Rojo", escuela=self.ana.escuela,
                                      entrenador_responsable=self.patricio)
        self.informe(otra, dias=7)
        self.assertEqual(recordatorios.revisar_reuniones(self.hora()), 2)
        aviso = Aviso.objects.get(usuario=self.u_patricio)
        self.assertEqual(aviso.titulo, "Informe validado sin fecha de reunión (2)")
        self.assertIn("Ana Rojo, Eva Rojo", aviso.mensaje)


class CambioDeEntrenadorTests(Base):
    """21/12/2026: el jugador cambia de entrenador después de la evaluación. Aquí
    Otro hizo el tenis de Ana y ahora la lleva Patricio (su responsable): el de
    ahora también fija y confirma la reunión, y le llegan sus avisos."""

    def hora(self, dias=0, h=9):
        d = timezone.localdate() + timedelta(days=dias)
        return timezone.make_aware(datetime(d.year, d.month, d.day, h, 0))

    def test_el_entrenador_de_ahora_fija_y_confirma(self):
        inf = self.informe(self.ana, evaluador=self.u_otro, validado_por=self.santi)
        r = self.reunion(self.u_patricio, inf, cuando="2026-12-22T18:00")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["reunion"]["es_mia"], r.json()["reunion"]["por_gestion"]), (True, True))
        r = self.reunion(self.u_patricio, inf, hecha=True)
        self.assertEqual(r.status_code, 200, r.content)
        inf.refresh_from_db()
        self.assertEqual(inf.reunion_hecha_por, self.u_patricio)
        self.assertTrue(Aviso.objects.filter(usuario=self.santi, titulo__contains="listo para enviar").exists())
        # Sigue sin entrar al resto de Informes.
        self.assertEqual(self.api(self.u_patricio).get(f"/api/informes/{inf.id}/").status_code, 403)

    def test_quien_hizo_el_tenis_tambien_puede(self):
        inf = self.informe(self.ana, evaluador=self.u_otro)
        self.assertEqual(self.reunion(self.u_otro, inf, cuando="2026-12-22T18:00").status_code, 200)

    def test_un_entrenador_que_no_le_lleva_no_puede(self):
        u = User.objects.create_user(username="tercero", password="x", role=User.Role.ENTRENADOR)
        Entrenador.objects.create(nombre="Tercero", user=u)
        inf = self.informe(self.ana, evaluador=self.u_otro)
        self.assertIn(self.reunion(u, inf, hecha=True).status_code, (403, 404))
        # Ni el de ahora si ya no está activo.
        self.patricio.activo = False
        self.patricio.save()
        self.assertIn(self.reunion(self.u_patricio, inf, hecha=True).status_code, (403, 404))
        inf.refresh_from_db()
        self.assertIsNone(inf.reunion_hecha_en)

    def test_sale_en_sus_reuniones_de_evaluaciones(self):
        inf = self.informe(self.ana, evaluador=self.u_otro)
        ls = self.api(self.u_patricio).get("/api/evaluaciones/").json()
        r = next(e for e in ls if e["id"] == inf.tenis_id)["informe"]["reunion"]
        self.assertEqual((r["es_mia"], r["por_gestion"], r["puede"], r["puede_enviar_antes"]),
                         (True, True, True, False))
        ls = self.api(self.u_otro).get("/api/evaluaciones/").json()
        r = next(e for e in ls if e["id"] == inf.tenis_id)["informe"]["reunion"]
        self.assertEqual((r["es_mia"], r["por_gestion"], r["puede"]), (True, False, True))

    def test_al_aprobar_avisa_a_los_dos(self):
        inf = self.informe(self.ana, estado="PENDIENTE", evaluador=self.u_otro)
        r = self.api(self.santi).post(f"/api/informes/{inf.id}/aprobar/", {"destinatarios": DEST}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        avisados = set(Aviso.objects.filter(titulo__contains="fija la reunión")
                       .values_list("usuario__username", flat=True))
        self.assertEqual(avisados, {"otro", "patricio"})
        self.assertFalse(Aviso.objects.filter(usuario=self.u_otro, titulo__endswith="validado").exists())

    def test_recordatorios_a_los_dos(self):
        self.informe(self.ana, evaluador=self.u_otro, dias=7)
        self.assertEqual(recordatorios.revisar_reuniones(self.hora()), 1)
        avisados = set(Aviso.objects.filter(titulo="Informe validado sin fecha de reunión")
                       .values_list("usuario__username", flat=True))
        self.assertEqual(avisados, {"otro", "patricio"})

    def test_a_los_14_dias_el_head_coach_una_vez(self):
        self.informe(self.ana, evaluador=self.u_otro, dias=14)
        recordatorios.revisar_reuniones(self.hora())
        self.assertEqual(Aviso.objects.filter(usuario=self.santi).count(), 1)
        self.assertEqual(Aviso.objects.filter(titulo="Reunión pendiente desde hace dos semanas").count(), 2)

    def test_quien_comparte_la_gestion_puede_pero_no_se_le_apunta(self):
        # Patricio hizo el tenis y la sigue llevando; Otro comparte su gestión.
        self.ana.cogestores.add(self.otro)
        inf = self.informe(self.ana, estado="PENDIENTE")
        self.api(self.santi).post(f"/api/informes/{inf.id}/aprobar/", {"destinatarios": DEST}, format="json")
        avisados = set(Aviso.objects.filter(titulo__contains="fija la reunión")
                       .values_list("usuario__username", flat=True))
        self.assertEqual(avisados, {"patricio"})
        ls = self.api(self.u_otro).get("/api/evaluaciones/").json()
        r = next(e for e in ls if e["id"] == inf.tenis_id)["informe"]["reunion"]
        self.assertEqual((r["es_mia"], r["puede"]), (False, True))
        self.assertEqual(self.reunion(self.u_otro, inf, cuando="2026-12-22T18:00").status_code, 200)

    def test_si_quien_evaluo_comparte_ahora_la_gestion_no_se_avisa_al_responsable(self):
        self.ana.cogestores.add(self.otro)
        inf = self.informe(self.ana, evaluador=self.u_otro)
        self.assertIsNone(informes.responsable_reunion(inf))
