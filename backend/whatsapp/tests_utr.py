"""23/12/2026: los inscritos en los torneos UTR. Que nadie reciba lo que no es
suyo, y los avisos cuando alguien no se presenta. Claude y Meta, simulados."""
from datetime import time, timedelta
from io import StringIO
from unittest import mock

from django.core import mail
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase
from django.utils import timezone

from academy.models import Aviso

from . import asistente, servicio, utr
from .models import ContactoEntrenador, InscritoUTR, Mensaje, NoPresentado, Parte, Recibido, TorneoUTR
from .tests import MADRE
from .tests_asistente import ConAsistente
from .tests_conversaciones import FUERA

PABLO, LUIS, RESPONSABLE = "34622000001", "34622000002", "34633000001"


class SeparadosTests(SimpleTestCase):
    """Lo que no se le da a Claude no lo puede mezclar."""

    ESCUELA = ("alto rendimiento", "gtennis.com/programas", "617 800 514", "gestion@", "Reserva Pista", "festivo")
    NORMAS_UTR = ("W.O.", "punto de oro", "tie-break", "Lluvia", "admin@", "banco")

    def tiene(self, quien, cosas):
        s = asistente.sistema(quien, puede_wo=quien in ("utr", "los_dos"))
        return [x for x in cosas if x in s]

    def test_a_cada_uno_lo_suyo(self):
        self.assertEqual(self.tiene("utr", self.ESCUELA), [])
        self.assertEqual(self.tiene("utr", self.NORMAS_UTR), list(self.NORMAS_UTR))
        for quien in ("escuela", "nadie"):
            self.assertEqual(self.tiene(quien, self.NORMAS_UTR), [])
            self.assertEqual(self.tiene(quien, self.ESCUELA), list(self.ESCUELA))
            self.assertIn("UTR Sports", asistente.sistema(quien))
        self.assertEqual(self.tiene("los_dos", self.ESCUELA + self.NORMAS_UTR), list(self.ESCUELA + self.NORMAS_UTR))

    def test_solo_un_inscrito_puede_decir_que_no_juega(self):
        self.assertNotIn("no_juega", asistente.sistema("escuela"))
        self.assertNotIn("no_juega", asistente._esquema("escuela", False)["properties"])
        self.assertIn("no_juega", asistente._esquema("utr", True)["required"])
        self.assertEqual(asistente._esquema("utr", True)["required"][-1], "respuesta")


class ConTorneo(ConAsistente):
    def setUp(self):
        super().setUp()
        self.t = TorneoUTR.objects.create(fecha=timezone.localdate() + timedelta(days=2),
                                          responsables=[{"nombre": "Eva", "telefono": RESPONSABLE}])
        self.carlos = self.inscribe("Carlos Ruiz", FUERA, hora=time(9, 30), pista="3")
        self.pablo = self.inscribe("Pablo Gil", PABLO)
        self.luis = self.inscribe("Luis Sanz", LUIS, idioma="EN")
        self.inscribe("Otro Grupo", "34622000009", grupo="A")
        p = mock.patch.object(servicio, "aprobada", return_value=True)
        self.aprobada = p.start()
        self.addCleanup(p.stop)

    def inscribe(self, nombre, telefono, grupo="B", **kw):
        return InscritoUTR.objects.create(torneo=self.t, nombre=nombre, telefono=telefono, grupo=grupo, **kw)

    def no_juega(self, *rivales, jugador="Carlos Ruiz"):
        self.dice = {"para_el_equipo": "", "respuesta": "", "sobre_el_utr": True,
                     "no_juega": [{"jugador": jugador, "rival": r} for r in rivales]}

    def toca(self, si=True, telefono=FUERA, wamid="wb"):
        botones = Mensaje.objects.exclude(opciones={}).latest("pk").opciones["botones"]
        b = botones[0 if si else 1]
        self.escribe("", wamid=wamid, telefono=telefono, type="interactive",
                     interactive={"type": "button_reply", "button_reply": {"id": b["id"], "title": b["titulo"]}})
        servicio.despachar_pendientes()

    def avisos(self):
        return {m.telefono: m for m in Mensaje.objects.filter(tipo="UTR")}


class QuienEsTests(ConTorneo):
    def test_se_le_reconoce_por_el_movil(self):
        self.assertEqual([asistente.quien_es(t) for t in (FUERA, MADRE, "34699000000")], ["utr", "escuela", "nadie"])
        self.escribe("¿A qué hora juego?", telefono=FUERA)
        kw = self.redactar.call_args.kwargs
        self.assertEqual((kw["quien"], kw["puede_wo"]), ("utr", True))
        for x in ("Carlos Ruiz", "Grupo B", "Pablo Gil, Luis Sanz", "a las 09:30, pista 3", "Responsable del torneo: Eva"):
            self.assertIn(x, kw["ficha"])
        for x in ("Otro Grupo", "scuela", "Calendario", bonito_sin(PABLO)):
            self.assertNotIn(x, kw["ficha"])

    def test_a_la_escuela_nada_del_utr(self):
        self.escribe("¿Qué torneos tiene Ana?")
        kw = self.redactar.call_args.kwargs
        self.assertEqual((kw["quien"], kw["puede_wo"]), ("escuela", False))
        self.assertNotIn("UTR", kw["ficha"])

    def test_quien_esta_en_los_dos_sitios_los_lleva_separados(self):
        self.inscribe("Ana Pérez", MADRE)
        self.escribe("¿Cuándo juega?")
        kw = self.redactar.call_args.kwargs
        self.assertEqual(kw["quien"], "los_dos")
        escuela, _, torneo = kw["ficha"].partition("EN EL TORNEO UTR")
        self.assertIn("Jugador de la escuela", escuela)
        self.assertIn("Rivales", torneo)
        self.assertNotIn("Rivales", escuela)

    def entrenador(self, telefono=FUERA):
        ContactoEntrenador.objects.create(entrenador=self.ent, telefono=telefono, acepta=True)
        return Parte.objects.create(entrenador=self.ent, fecha=timezone.localdate())

    def test_un_entrenador_sigue_con_sus_faltas(self):
        self.entrenador("34622000077")
        with mock.patch("whatsapp.partes.en_segundo_plano") as faltas:
            self.escribe("Ana falta mañana", telefono="34622000077")
        self.assertTrue(faltas.called)
        self.assertFalse(self.redactar.called)

    def test_un_entrenador_inscrito_es_un_inscrito(self):
        """29/12/2026: Sergio, que es entrenador, hace de jugador."""
        parte = self.entrenador()
        with mock.patch("whatsapp.partes.en_segundo_plano") as faltas:
            self.escribe("¿A qué hora juego?", telefono=FUERA)
            self.assertEqual(self.redactar.call_args.kwargs["quien"], "utr")
            # Dice que no va y toca el botón: también es del torneo.
            self.no_juega("Pablo Gil")
            self.escribe("No puedo contra Pablo", wamid="w2", telefono=FUERA)
            self.toca()
            self.assertEqual(set(self.avisos()), {PABLO, RESPONSABLE})
            self.assertFalse(faltas.called)
            # Si se le acaba de preguntar quién falta, contesta a eso.
            Mensaje.objects.create(tipo="PARTE", parte=parte, telefono=FUERA, texto="¿Falta alguien?", wamid="wp")
            self.escribe("Falta Ana", wamid="w3", telefono=FUERA)
            self.assertEqual(faltas.call_count, 1)
            # Y cuando el torneo pasa, vuelve a ser solo entrenador.
            Mensaje.objects.all().delete()
            TorneoUTR.objects.update(fecha=timezone.localdate() - timedelta(days=1))
            self.escribe("Falta Ana", wamid="w4", telefono=FUERA)
            self.assertEqual(faltas.call_count, 2)

    def test_no_lee_lo_que_se_hablo_de_otros_jugadores(self):
        parte = self.entrenador()
        Mensaje.objects.create(tipo="PARTE", parte=parte, telefono=FUERA, texto="Ana Pérez falta por lesión")
        Mensaje.objects.create(tipo="PRUEBA", telefono=FUERA, texto="Calendario de torneos de Leo Pérez")
        Mensaje.objects.create(tipo="UTR", telefono=FUERA, texto="Hola, Carlos. Ya estás en el torneo.")
        Recibido.objects.create(wamid="viejo", telefono=FUERA, entrenador=self.ent, texto="Ana está mala",
                                recibido_en=timezone.now() - timedelta(days=1))
        self.escribe("¿Qué bola se usa?", telefono=FUERA)
        charla = self.redactar.call_args.kwargs["charla"]
        self.assertIn("Ya estás en el torneo", charla)
        for x in ("Ana", "Leo"):
            self.assertNotIn(x, charla)

    def test_en_conversaciones_se_distinguen(self):
        self.escribe("Hola", telefono=FUERA)
        c = next(x for x in self.lista() if x["nombre"] == "Carlos Ruiz")
        self.assertEqual((c["tipo"], c["detalle"]), ("utr", f"Torneo UTR del {self.t.fecha:%d/%m}"))

    def test_sin_grupos_todavia(self):
        InscritoUTR.objects.update(grupo="", hora=None)
        f = utr.ficha(FUERA)
        self.assertIn("Grupo y rivales: aún no se han publicado", f)
        self.assertIn("Horario: aún no se ha publicado", f)
        self.assertFalse(utr.puede_avisar(FUERA))

    def test_la_baja_es_del_utr(self):
        self.escribe("BAJA", telefono=FUERA)
        servicio.despachar_pendientes()
        self.assertIn("torneo UTR", self.textos()[0][1])
        self.carlos.refresh_from_db()
        self.assertIsNotNone(self.carlos.baja_en)
        self.escribe("ALTA", wamid="w2", telefono=FUERA)
        self.carlos.refresh_from_db()
        self.assertIsNone(self.carlos.baja_en)


def bonito_sin(telefono):
    from .telefonos import bonito
    return bonito(telefono)


class NoSePresentaTests(ConTorneo):
    def test_primero_se_le_pide_que_lo_confirme(self):
        self.no_juega("pablo gil", "Luis Sanz")
        self.escribe("no puedo ir a ningún partido", telefono=FUERA)
        m = Mensaje.objects.latest("pk")
        self.assertIn("¿Confirmas que Carlos Ruiz no va a jugar contra Pablo Gil y Luis Sanz? Esos partidos se pierden", m.texto)
        self.assertEqual([b["titulo"] for b in m.opciones["botones"]], ["Sí, no voy", "No, sí que voy"])
        self.assertEqual((self.avisos(), NoPresentado.objects.count()), ({}, 0))
        self.assertIn("Se le ha pedido que lo confirme", Recibido.objects.get().nota)

    def test_si_pregunta_otra_cosa_a_la_vez_no_se_pierde(self):
        self.no_juega("Luis Sanz")
        self.dice |= {"respuesta": "Tu entrenador puede estar en el banco.", "para_el_equipo": "Pide una factura."}
        self.escribe("no juego con Luis. ¿Puede estar mi entrenador? ¿Y la factura?", telefono=FUERA)
        m = Mensaje.objects.filter(tipo="ASISTENTE").get()
        self.assertRegex(m.texto, r"(?s)^Soy el asistente.*en el banco\.\n\n¿Confirmas que Carlos Ruiz")
        self.assertTrue(Recibido.objects.get().nota.endswith("que lo confirme. Pide una factura."))
        self.assertIn("Pide una factura", self.avisos()[RESPONSABLE].texto)

    def test_con_el_si_se_avisa_al_rival_y_al_responsable(self):
        self.no_juega("Luis Sanz")
        self.escribe("no voy al partido con Luis", telefono=FUERA)
        self.toca()
        a = self.avisos()
        self.assertEqual(set(a), {LUIS, RESPONSABLE})
        self.assertEqual((a[LUIS].plantilla, a[LUIS].idioma, a[LUIS].estado), ("utr_rival_no_se_presenta_v1", "EN", "ENVIADO"))
        self.assertIn("Carlos Ruiz will not play the match against you: you win it by walkover", a[LUIS].texto)
        self.assertIn("Carlos Ruiz, del grupo B, ha confirmado que no va a jugar contra Luis Sanz", a[RESPONSABLE].texto)
        self.assertEqual(self.textos()[-1], (FUERA, "Hecho: avisamos a Luis Sanz y al responsable del torneo. "
                                                    "¿Vas a jugar contra Pablo Gil? Si tampoco puedes, dímelo cuanto antes."))
        self.assertIn("Confirmado y avisado", Recibido.objects.latest("pk").nota)
        self.assertIn("gana ese partido por W.O.", utr.ficha(LUIS))
        # Tocarlo otra vez no repite nada.
        self.toca(wamid="wb2")
        self.assertEqual(Mensaje.objects.filter(tipo="UTR").count(), 2)

    def test_con_el_no_no_sale_nada(self):
        self.no_juega("Luis Sanz")
        self.escribe("creo que no voy", telefono=FUERA)
        self.toca(si=False)
        self.assertEqual((self.avisos(), NoPresentado.objects.count()), ({}, 0))
        self.assertIn("no cambiamos nada", self.textos()[-1][1])

    def test_tambien_vale_escribir_que_si(self):
        self.no_juega("Luis Sanz")
        self.escribe("no voy", telefono=FUERA)
        self.escribe("Sí", wamid="w2", telefono=FUERA)
        self.assertEqual(NoPresentado.objects.count(), 1)
        self.assertEqual(self.redactar.call_count, 1)

    def test_el_boton_de_otro_no_vale(self):
        self.no_juega("Luis Sanz")
        self.escribe("no voy", telefono=FUERA)
        self.toca(telefono=PABLO)
        self.assertEqual((self.avisos(), NoPresentado.objects.count()), ({}, 0))

    def test_solo_con_rivales_de_su_grupo_y_con_su_nombre(self):
        for jugador, rival in (("Carlos Ruiz", "Otro Grupo"), ("Pablo Gil", "Luis Sanz"), ("Carlos Ruiz", "Nadie")):
            self.assertIsNone(utr.emparejar(FUERA, [{"jugador": jugador, "rival": rival}]))

    def test_si_meta_no_ha_aprobado_los_textos_lo_lleva_el_equipo(self):
        self.aprobada.return_value = False
        self.dice = {"para_el_equipo": "Carlos no va a jugar.", "respuesta": "Se lo paso.", "sobre_el_utr": True}
        self.escribe("no voy", telefono=FUERA)
        self.assertFalse(self.redactar.call_args.kwargs["puede_wo"])
        self.assertEqual((self.avisos(), Recibido.objects.get().reenviar), ({}, True))

    def test_si_el_rival_no_quiere_whatsapp_se_le_dice_al_responsable(self):
        InscritoUTR.objects.filter(pk=self.luis.pk).update(baja_en=timezone.now())
        self.no_juega("Luis Sanz")
        self.escribe("no voy", telefono=FUERA)
        self.toca()
        self.assertEqual({m.telefono for m in Mensaje.objects.filter(tipo="UTR")}, {RESPONSABLE})
        self.assertEqual(Mensaje.objects.filter(tipo="UTR").count(), 2)
        self.assertIn("OJO: Luis Sanz no quiere WhatsApp", Recibido.objects.latest("pk").nota)

    def test_si_no_van_ninguno_de_los_dos_no_gana_nadie(self):
        NoPresentado.objects.create(ausente=self.luis, rival=self.carlos)
        self.no_juega("Luis Sanz")
        self.escribe("no voy", telefono=FUERA)
        self.toca()
        self.assertEqual(set(self.avisos()), {RESPONSABLE})

    def test_si_un_aviso_no_llega_lo_sabe_direccion(self):
        m = Mensaje.objects.create(tipo="UTR", telefono=LUIS, quien="Luis Sanz", texto="Ganas por W.O.")
        servicio._fallo(m, "No tiene WhatsApp.")
        a = Aviso.objects.get(usuario=self.u_dir)
        self.assertIn("Luis Sanz", a.titulo)

    def test_lo_que_no_sabe_le_llega_al_responsable_si_el_torneo_esta_cerca(self):
        self.dice = {"para_el_equipo": "Pide jugar una hora más tarde.", "respuesta": "Se lo paso.", "sobre_el_utr": True}
        self.escribe("¿puedo jugar más tarde?", telefono=FUERA)
        self.assertIn("Motivo: Pide jugar una hora más tarde.", self.avisos()[RESPONSABLE].texto)
        TorneoUTR.objects.update(fecha=timezone.localdate() + timedelta(days=20))
        self.escribe("¿y el siguiente?", wamid="w2", telefono=FUERA)
        self.assertEqual(Mensaje.objects.filter(tipo="UTR").count(), 1)
        with mock.patch("evaluaciones.informes.correo_configurado", return_value=True):
            servicio.reenviar_recibidos()
        self.assertIn("Carlos Ruiz (inscrito en el torneo UTR del", mail.outbox[0].subject)

    def test_un_responsable_que_contesta_no_habla_con_la_ia(self):
        self.escribe("ok", telefono=RESPONSABLE)
        self.escribe("BAJA", wamid="w2", telefono=RESPONSABLE)
        servicio.despachar_pendientes()
        self.assertFalse(self.redactar.called)
        self.assertEqual(self.textos(), [])  # no se le dice que se le ha dado de baja: seguiría recibiéndolos
        self.assertEqual(Recibido.objects.filter(reenviar=True).count(), 2)


class ListaTests(ConTorneo):
    CSV = ("Nombre;Móvil;Grupo;Hora;Pista;Idioma\nCarlos Ruiz;600 99 88 77;C;9:30;2;\nJohn Doe;+44 7911 123456;C;10.15;4;inglés\n"
           "Mal Puesto;12;C;;;\nJohn Doe;+44 7911 123456;C;;;\n")

    def corre(self, *args):
        salida, errores = StringIO(), StringIO()
        with mock.patch("sys.stdin", StringIO(self.CSV)):
            call_command("utr", *args, stdout=salida, stderr=errores)
        return salida.getvalue(), errores.getvalue()

    def test_primero_ensena_y_luego_guarda(self):
        args = ("cargar", str(self.t.fecha), "-")
        salida, errores = self.corre(*args)
        self.assertIn("No se ha guardado nada", salida)
        self.assertIn("Pablo Gil ya no está en la lista", salida)
        self.assertIn("Fila 4, Mal Puesto", errores)
        self.assertIn("Fila 5, John Doe: está repetido", errores)
        self.assertEqual((self.t.inscritos.count(), self.t.inscritos.filter(grupo="C").count()), (4, 0))
        self.corre(*args, "--guardar", "--responsable", "Eva=633000001", "--responsable", "Juan=633 00 00 02")
        self.t.refresh_from_db()
        self.assertEqual([x["telefono"] for x in self.t.responsables], [RESPONSABLE, "34633000002"])
        j = InscritoUTR.objects.get(nombre="John Doe")
        self.assertEqual((j.telefono, j.idioma, j.hora, j.pista), ("447911123456", "EN", time(10, 15), "4"))
        self.assertEqual(self.t.inscritos.count(), 5)
        self.corre(*args, "--guardar", "--quitar")
        self.assertEqual(self.t.inscritos.count(), 2)

    def test_la_bienvenida_y_el_horario_una_vez_a_cada_uno(self):
        salida, _ = self.corre("avisar", str(self.t.fecha), "bienvenida")
        self.assertIn("4 mensajes que saldrían", salida)
        self.assertEqual(Mensaje.objects.count(), 0)
        self.corre("avisar", str(self.t.fecha), "bienvenida", "--enviar")
        servicio.despachar_pendientes()
        self.assertEqual(Mensaje.objects.filter(plantilla="utr_bienvenida_v1", estado="ENVIADO").count(), 4)
        self.assertIn("0 mensajes", self.corre("avisar", str(self.t.fecha), "bienvenida", "--enviar")[0])
        salida, _ = self.corre("avisar", str(self.t.fecha), "horario")
        self.assertIn("a las 09:30 en la pista 3. Tus rivales son Pablo Gil y Luis Sanz", salida)
        self.assertIn("Pablo Gil: NO, le falta la hora", salida)

    def test_los_fallos_se_explican(self):
        for args in (("ver", "2030-01-01"), ("avisar", str(self.t.fecha), "otra")):
            with self.assertRaises(CommandError):
                self.corre(*args)
