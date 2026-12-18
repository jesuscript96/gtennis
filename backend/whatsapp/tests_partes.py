"""15/12/2026: la conversación con los entrenadores sobre quién falta mañana. Ni
Meta ni Claude: la red y lo que entiende de cada texto están simulados."""
import hashlib
import hmac
import json
from datetime import date, datetime, time, timedelta
from unittest import mock

from django.test import override_settings
from django.utils import timezone

from academy.models import Aviso, Entrenador, Jugador, Turno, VacacionesEntrenador
from evaluaciones.ia import IANoDisponible
from scheduling.models import AusenciaJugador, Estado
from users.models import User

from . import interprete, meta, partes, plantillas, servicio, voz
from .models import Ajustes, Contacto, ContactoEntrenador, Mensaje, Parte, Recibido
from .tests import MADRE, Base as BaseWhatsApp

SANTI = "34655443322"
MIE, JUE, VIE = date(2026, 12, 16), date(2026, 12, 17), date(2026, 12, 18)
P = Parte.Paso


def momento(dia, h, m=0):
    return timezone.make_aware(datetime.combine(dia, time(h, m)))


def lee(intencion="cambios", *cambios, resto=False, pregunta=""):
    return {"intencion": intencion, "cambios": list(cambios), "resto_viene": resto, "pregunta": pregunta}


def cambio(jugador, accion="falta", desde="2026-12-17", hasta=None, rato="DIA", hora_desde="", hora_hasta="",
           motivo="SIN_MOTIVO", nota=""):
    return {"jugador": jugador.pk, "accion": accion, "desde": desde, "hasta": desde if hasta is None else hasta,
            "rato": rato, "hora_desde": hora_desde, "hora_hasta": hora_hasta, "motivo": motivo, "nota": nota}


class Base(BaseWhatsApp):
    """Miércoles 16, 17:30. Al entrenador (Patricio en la base) le toca Ana, y
    aquí se le suman Luis, Marco, Pablo, Eva y Hugo."""

    def setUp(self):
        super().setUp()
        self.ahora = momento(MIE, 17, 30)
        for p in (mock.patch("django.utils.timezone.now", side_effect=self._reloj),
                  # Los «por defecto, ahora» guardan la función de verdad: también con el reloj de la prueba
                  # (si no, el día en que pasa la prueba decide si el mensaje «ya puede salir»).
                  *(mock.patch.object(campo, "_get_default", lambda: timezone.now())
                    for campo in (Mensaje._meta.get_field("salir_desde"), Recibido._meta.get_field("recibido_en"))),
                  mock.patch.object(partes, "en_segundo_plano", side_effect=partes.atender),
                  mock.patch.object(interprete, "leer", side_effect=self._leer)):
            p.start()
            self.addCleanup(p.stop)
        for codigo, bloque, ini, fin in (("M1", "MANANA", (8, 30), (10, 0)), ("M2", "MANANA", (10, 30), (12, 30)),
                                         ("T1", "TARDE", (14, 15), (15, 30)), ("T2", "TARDE", (15, 30), (17, 30))):
            Turno.objects.update_or_create(codigo=codigo, defaults={
                "bloque": bloque, "hora_inicio": time(*ini), "hora_fin": time(*fin), "activo": True})
        self.u_ent = User.objects.create_user(username="patricio", password="x", role=User.Role.ENTRENADOR)
        self.ent.user = self.u_ent
        self.ent.save()
        self.luis, self.marco, self.pablo, self.eva, self.hugo = (
            Jugador.objects.create(nombre=n, entrenador_responsable=self.ent)
            for n in ("Luis Gil", "Marco Sanz", "Pablo Rey", "Eva Ruiz", "Hugo Lara"))
        self.movil = ContactoEntrenador.objects.create(entrenador=self.ent, telefono=SANTI, acepta=True)
        self.ajustes.parte_activo = True
        self.ajustes.save()
        self.leidos, self.lecturas, self.n = [], [], 0

    def _reloj(self):
        self.ahora += timedelta(milliseconds=1)
        return self.ahora

    def _leer(self, texto, **kw):
        self.leidos.append((texto, kw))
        r = self.lecturas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    def falta(self, jugador, desde=JUE, hasta=None, **kw):
        kw.setdefault("estado", Estado.AUSENCIA_JUGADOR)
        return AusenciaJugador.objects.create(jugador=jugador, fecha_inicio=desde, fecha_fin=hasta or desde, **kw)

    def preguntar(self):
        n = partes.preguntar()
        servicio.despachar_pendientes()
        return n

    # ---- lo que manda Meta

    def llega(self, contenido, telefono=SANTI, a=None):
        self.n += 1
        self.ahora += timedelta(seconds=2)  # Meta da la hora sin decimales
        m = {"from": telefono, "id": f"wamid.de{self.n}", "timestamp": str(int(self.ahora.timestamp())), **contenido}
        if a is not None:
            m["context"] = {"id": a.wamid}
        cuerpo = json.dumps({"entry": [{"changes": [{"field": "messages", "value": {
            "metadata": {"phone_number_id": "111"}, "messages": [m]}}]}]}).encode()
        firma = "sha256=" + hmac.new(b"secreto", cuerpo, hashlib.sha256).hexdigest()
        r = self.client.post("/api/whatsapp/webhook/", cuerpo, content_type="application/json",
                             headers={"X-Hub-Signature-256": firma})
        self.assertEqual(r.status_code, 200)

    def escribe(self, texto, *lecturas, **kw):
        self.lecturas = list(lecturas)
        self.llega({"type": "text", "text": {"body": texto}}, **kw)
        return self.ultimo().texto

    def toca(self, titulo, m=None):
        """Toca el botón o la fila de la lista que pone eso."""
        m = m or self.ultimo()
        o = next(o for o in m.opciones.get("botones", []) + m.opciones.get("lista", []) if o["titulo"] == titulo)
        if m.plantilla:
            que = {"type": "button", "button": {"text": titulo, "payload": o["id"]}}
        elif "lista" in m.opciones:
            que = {"type": "interactive", "interactive": {"type": "list_reply", "list_reply": o}}
        else:
            que = {"type": "interactive", "interactive": {"type": "button_reply", "button_reply": {
                "id": o["id"], "title": titulo}}}
        self.llega(que, a=m)
        return self.ultimo().texto

    def ultimo(self):
        return Mensaje.objects.filter(telefono=SANTI).order_by("-pk").first()

    def parte(self):
        return Parte.objects.get(ensayo=False)

    def de(self, jugador):
        return list(AusenciaJugador.objects.filter(jugador=jugador).order_by("fecha_inicio", "pk"))


class PreguntarTests(Base):
    def test_a_su_hora_y_una_sola_vez(self):
        self.ahora = momento(MIE, 17, 29)
        self.assertEqual(self.preguntar(), 0)
        self.ahora = momento(MIE, 17, 30)
        self.assertEqual(self.preguntar(), 1)
        self.assertEqual(self.preguntar(), 0)
        self.assertEqual(len(self.enviados()), 1)

    def test_pasado_el_cierre_ya_no(self):
        self.ahora = momento(MIE, 19, 0)
        self.assertEqual(self.preguntar(), 0)

    def test_el_viernes_antes_y_el_sabado_nadie(self):
        for dia, h, m, abre in ((VIE, 14, 59, False), (VIE, 15, 0, True), (date(2026, 12, 19), 17, 30, False)):
            self.ahora = momento(dia, h, m)
            self.assertEqual(partes.hora_de_preguntar(date(2026, 12, 19)), momento(VIE, 15))
            with mock.patch.object(partes, "les_toca", return_value={self.ana.pk}):
                self.assertEqual(bool(self.preguntar()), abre, (dia, h))

    def test_apagado_de_fabrica(self):
        self.assertFalse(Ajustes().parte_activo)
        Ajustes.objects.update(parte_activo=False)
        self.assertEqual(self.preguntar(), 0)

    def test_la_plantilla_con_las_faltas_que_hay(self):
        self.falta(self.ana, MIE, VIE, subtipo="LESION")
        self.falta(self.luis, estado=Estado.EN_TORNEO)
        self.preguntar()
        t = self.enviados()[0]["template"]
        self.assertEqual(t["name"], "parte_faltas_v1")
        textos = [p["text"] for p in t["components"][0]["parameters"]]
        self.assertEqual(textos[:2], ["Patricio", "jueves 17"])
        self.assertEqual(textos[2], "Ana Pérez (hasta el 18/12) y Luis Gil (torneo)")  # la lesión no se cuenta
        botones = [c for c in t["components"] if c["type"] == "button"]
        self.assertEqual([b["index"] for b in botones], ["0", "1"])
        self.assertTrue(botones[0]["parameters"][0]["payload"].endswith(":si"))
        self.assertEqual(self.parte().paso, P.CONFIRMAR)

    def test_sin_faltas_pregunta_por_todos(self):
        self.preguntar()
        t = self.enviados()[0]["template"]
        self.assertEqual(t["name"], "parte_sin_faltas_v1")
        self.assertIn("Ana Pérez, Eva Ruiz, Hugo Lara, Luis Gil, Marco Sanz y Pablo Rey", self.ultimo().texto)

    def test_a_quien_no(self):
        ContactoEntrenador.objects.update(acepta=False)
        self.assertEqual(self.preguntar(), 0)
        ContactoEntrenador.objects.update(acepta=True, baja_en=self.ahora)
        self.assertEqual(self.preguntar(), 0)
        ContactoEntrenador.objects.update(baja_en=None)
        v = VacacionesEntrenador.objects.create(entrenador=self.ent, fecha_inicio=JUE, fecha_fin=JUE, motivo="Vacaciones")
        self.assertEqual(self.preguntar(), 0)
        v.motivo = "Torneo en Girona"  # los que no han ido con él siguen entrenando
        v.save()
        self.assertEqual(self.preguntar(), 1)

    def test_si_ese_dia_no_le_toca_a_nadie_suyo(self):
        Jugador.objects.update(entrenador_responsable=None)
        self.assertEqual(self.preguntar(), 0)
        self.assertFalse(Parte.objects.exists())

    def test_los_de_tardes_y_los_de_otro_no_salen(self):
        otro = Entrenador.objects.create(nombre="Otro")
        Jugador.objects.filter(pk=self.hugo.pk).update(entrenador_responsable=otro)
        self.preguntar()
        self.assertNotIn("Hugo", self.ultimo().texto)

    def test_no_interrumpe_si_ya_esta_escribiendo(self):
        self.ahora = momento(MIE, 17, 25)
        self.escribe("Eva no viene", lee("cambios", cambio(self.eva)))
        self.ahora = momento(MIE, 17, 30)
        self.assertEqual(self.preguntar(), 0)
        self.ahora = momento(MIE, 17, 45)
        self.assertEqual(self.preguntar(), 1)


class ConversacionTests(Base):
    def test_el_ejemplo_entero(self):
        """Tres faltas apuntadas: las confirma y cuenta otra escribiendo."""
        for j in (self.ana, self.luis, self.marco):
            self.falta(j)
        self.preguntar()
        self.assertIn("tienes apuntadas estas faltas: Ana Pérez, Luis Gil y Marco Sanz.", self.ultimo().texto)
        self.assertEqual(self.toca("Sí, es correcto"),
                         "Vale. ¿Y los demás: Eva Ruiz, Hugo Lara y Pablo Rey? ¿Vienen todos?")
        t = self.escribe("Eva tiene médico, llega a las 11",
                         lee("cambios", cambio(self.eva, hora_hasta="11:00", motivo="PRUEBA_MEDICA")))
        self.assertIn("• Eva Ruiz falta mañana, jueves 17, hasta las 11:00 (prueba médica).", t)
        self.assertEqual(self.de(self.eva), [])  # hasta que no dice que sí, nada
        t = self.toca("Sí, guárdalo")
        self.assertIn("Guardado. ¿Y los demás: Hugo Lara y Pablo Rey?", t)
        (f,) = self.de(self.eva)
        self.assertEqual((f.fecha_inicio, f.fecha_fin, f.ambito, f.hora_desde, f.hora_hasta, f.estado, f.subtipo),
                         (JUE, JUE, "DIA", None, time(11), "AUSENCIA_JUGADOR", "PRUEBA_MEDICA"))
        self.assertEqual((f.declarada_por, f.creada_por, f.tardia), (self.ent, self.u_ent, False))
        t = self.toca("Vienen todos")
        self.assertIn("faltan Ana Pérez, Eva Ruiz (hasta las 11:00), Luis Gil y Marco Sanz", t)
        self.assertEqual(self.parte().paso, P.HECHO)
        self.assertIsNotNone(self.parte().cerrado_en)
        n = Mensaje.objects.count()
        self.escribe("Gracias!")
        self.assertEqual(Mensaje.objects.count(), n)  # a un «gracias» no se contesta

    def test_todo_con_botones_sin_escribir(self):
        self.preguntar()
        self.assertIn("¿Quién falta?", self.toca("Falta alguno"))
        self.assertEqual([o["titulo"] for o in self.ultimo().opciones["lista"]],
                         ["Ana Pérez", "Eva Ruiz", "Hugo Lara", "Luis Gil", "Marco Sanz", "Pablo Rey"])
        self.assertIn("Hugo Lara: ¿a qué falta", self.toca("Hugo Lara"))
        self.assertIn("Hugo Lara falta mañana, jueves 17, solo por la tarde.", self.toca("Solo la tarde"))
        self.toca("Sí, guárdalo")
        self.assertEqual([f.ambito for f in self.de(self.hugo)], ["TARDE"])
        self.assertEqual(self.leidos, [])

    def test_un_dia_sin_tardes_no_pregunta_el_rato(self):
        self.ahora = momento(date(2026, 12, 15), 17, 30)  # el miércoles solo hay mañana
        self.preguntar()
        self.toca("Falta alguno")
        self.assertIn("Hugo Lara falta mañana, miércoles 16.", self.toca("Hugo Lara"))

    def test_una_de_tarde_en_miercoles_no_es_una_falta(self):
        """T1 y T2 apuntadas hasta el viernes: el miércoles solo hay mañana y viene."""
        for franja in ("T1", "T2"):
            self.falta(self.luis, MIE, VIE, ambito=franja, subtipo="LESION")
        self.ahora = momento(date(2026, 12, 15), 17, 30)
        self.preguntar()
        self.assertIn("no tienes apuntada ninguna falta", self.ultimo().texto)
        t = self.escribe("Hugo no viene por la tarde", lee("cambios", cambio(self.hugo, desde="2026-12-16", rato="TARDE")))
        self.assertIn("Mañana, miércoles 16, no hay entreno a esa hora: no hace falta apuntar lo de Hugo Lara.", t)

    def test_t1_y_t2_se_dicen_de_una_vez(self):
        for franja in ("T1", "T2"):
            self.falta(self.luis, MIE, VIE, ambito=franja)
        self.preguntar()
        self.assertIn("estas faltas: Luis Gil (solo por la tarde, hasta el 18/12).", self.ultimo().texto)

    def test_quien_ya_se_ha_ido_no_cuenta(self):
        Jugador.objects.filter(pk=self.hugo.pk).update(fecha_baja=date(2026, 12, 15))
        Jugador.objects.filter(pk=self.eva.pk).update(fecha_baja=MIE)  # hoy es su último día
        self.preguntar()
        self.assertIn("Les toca entrenar a: Ana Pérez, Luis Gil, Marco Sanz y Pablo Rey.", self.ultimo().texto)
        self.assertEqual(partes.sus_jugadores(self.ent).count(), 5)

    def test_tras_contarlo_todo_un_cambio_no_vuelve_a_preguntar(self):
        self.preguntar()
        self.toca("Vienen todos")
        self.escribe("Eva se va de vacaciones el 22", lee("cambios", cambio(self.eva, desde="2026-12-22")))
        t = self.toca("Sí, guárdalo")
        self.assertEqual(t, "Guardado. Perfecto, Patricio: mañana, jueves 17, vienen todos. Si cambia algo, "
                            "escríbemelo por aquí.")
        self.escribe("y Hugo mañana tampoco", lee("cambios", cambio(self.hugo)))
        self.toca("No")
        self.escribe("Hugo no viene", lee("cambios", cambio(self.hugo)))
        self.assertIn("falta Hugo Lara", self.toca("Sí, guárdalo"))
        n = Mensaje.objects.count()
        self.escribe("gracias crack")
        self.assertEqual(Mensaje.objects.count(), n)

    def test_decir_que_no_no_guarda(self):
        self.preguntar()
        self.escribe("Eva no viene", lee("cambios", cambio(self.eva)))
        self.assertIn("No guardo nada.", self.toca("No"))
        self.assertEqual(self.de(self.eva), [])

    def test_corregir_una_que_si_viene(self):
        self.falta(self.luis, MIE, date(2026, 12, 20), estado=Estado.EN_TORNEO)
        self.falta(self.ana)
        self.preguntar()
        t = self.toca("Hay que corregir")
        self.assertIn("¿Quién sí viene?", t)
        self.assertEqual([o["titulo"] for o in self.ultimo().opciones["lista"]], ["Ana Pérez", "Luis Gil"])
        t = self.toca("Luis Gil")
        self.assertIn("Luis Gil sí viene desde mañana, jueves 17: le quito la falta que tenía hasta el domingo 20.", t)
        t = self.toca("Sí, guárdalo")  # por Luis ya no pregunta
        self.assertIn("¿Y los demás: Eva Ruiz, Hugo Lara, Marco Sanz y Pablo Rey?", t)
        (f,) = self.de(self.luis)
        self.assertEqual((f.fecha_inicio, f.fecha_fin, f.estado), (MIE, MIE, "EN_TORNEO"))

    def test_si_viene_por_la_tarde_deja_la_de_la_manana(self):
        """17/12: Natalia, de estudios por la mañana y con otra falta por la
        tarde. Quitar la de la tarde no puede llevarse la de los estudios."""
        self.falta(self.eva, ambito="MANANA", subtipo="ESTUDIOS")
        self.falta(self.eva, ambito="TARDE")
        self.preguntar()
        t = self.escribe("Eva al final por la tarde sí viene", lee("cambios", cambio(self.eva, "viene", rato="TARDE")))
        self.assertIn("Eva Ruiz sí viene mañana, jueves 17, por la tarde: le quito la falta.", t)
        self.toca("Sí, guárdalo")
        self.assertEqual([(f.ambito, f.subtipo) for f in self.de(self.eva)], [("MANANA", "ESTUDIOS")])

    def test_una_de_tarde_no_borra_la_de_la_manana(self):
        self.falta(self.eva, ambito="MANANA", subtipo="ESTUDIOS")
        self.preguntar()
        t = self.escribe("Eva tampoco viene por la tarde", lee("cambios", cambio(self.eva, rato="TARDE")))
        self.assertIn("Eva Ruiz falta mañana, jueves 17, solo por la tarde.", t)  # no «cambia lo que tenía»
        self.toca("Sí, guárdalo")
        self.assertEqual(sorted(f.ambito for f in self.de(self.eva)), ["MANANA", "TARDE"])

    def test_si_viene_por_la_tarde_con_falta_de_todo_el_dia(self):
        self.falta(self.eva)
        self.preguntar()
        t = self.escribe("Eva sí viene por la tarde", lee("cambios", cambio(self.eva, "viene", rato="TARDE")))
        self.assertIn("Eva Ruiz tiene apuntada una falta de más rato. ¿A qué parte del día sigue faltando?", t)
        self.assertEqual([f.ambito for f in self.de(self.eva)], ["DIA"])

    def test_si_viene_por_la_tarde_y_no_tenia_falta_de_tarde(self):
        self.falta(self.eva, ambito="MANANA")
        self.preguntar()
        t = self.escribe("Eva sí viene por la tarde", lee("cambios", cambio(self.eva, "viene", rato="TARDE")))
        self.assertIn("Eva Ruiz no tenía ninguna falta apuntada mañana, jueves 17, por la tarde.", t)

    def test_cambiar_el_rato_de_una_larga_solo_toca_ese_dia(self):
        self.falta(self.marco, MIE, VIE, subtipo="LESION")
        self.preguntar()
        t = self.escribe("Marco mañana solo falta por la tarde",
                         lee("cambios", cambio(self.marco, rato="TARDE", motivo="LESION")))
        self.assertIn("Marco Sanz falta mañana, jueves 17, solo por la tarde (lesión); cambia lo que tenía apuntado.", t)
        self.toca("Sí, guárdalo")
        self.assertEqual([(f.fecha_inicio, f.fecha_fin, f.ambito) for f in self.de(self.marco)],
                         [(MIE, MIE, "DIA"), (JUE, JUE, "TARDE"), (VIE, VIE, "DIA")])

    def test_una_nueva_que_solo_pisa_parte_de_otra(self):
        self.falta(self.marco, VIE, date(2026, 12, 22), subtipo="LESION")
        self.preguntar()
        self.escribe("Marco no viene mañana ni el viernes, está malo",
                     lee("cambios", cambio(self.marco, hasta="2026-12-18", motivo="ENFERMEDAD")))
        self.toca("Sí, guárdalo")
        self.assertEqual([(f.fecha_inicio, f.fecha_fin, f.subtipo) for f in self.de(self.marco)],
                         [(JUE, VIE, "ENFERMEDAD"), (date(2026, 12, 19), date(2026, 12, 22), "LESION")])

    def test_varios_dias_y_el_resto_viene(self):
        self.preguntar()
        t = self.escribe("Eva está mala hasta el viernes y los demás bien",
                         lee("cambios", cambio(self.eva, hasta="2026-12-18", motivo="ENFERMEDAD"), resto=True))
        self.assertIn("Eva Ruiz falta desde mañana, jueves 17, hasta el viernes 18 (enfermedad).", t)
        t = self.toca("Sí, guárdalo")
        self.assertIn("Guardado. Perfecto, Patricio: para mañana, jueves 17, falta Eva Ruiz (hasta el 18/12).", t)
        self.assertEqual(self.parte().paso, P.HECHO)

    def test_ir_sumando_antes_de_guardar(self):
        self.preguntar()
        self.escribe("Eva no viene", lee("cambios", cambio(self.eva)))
        t = self.escribe("y Hugo tampoco", lee("cambios", cambio(self.eva), cambio(self.hugo)))
        self.assertEqual([c["jugador"] for c in self.leidos[1][1]["pendientes"]], [self.eva.pk])
        self.assertIn("Eva Ruiz falta", t)
        self.assertIn("Hugo Lara falta", t)
        self.escribe("sí")
        self.assertEqual((len(self.de(self.eva)), len(self.de(self.hugo))), (1, 1))

    def test_si_y_no_escritos_no_gastan_claude(self):
        self.falta(self.ana)
        self.preguntar()
        self.assertIn("¿Y los demás", self.escribe("Sí!"))
        self.assertIn("Perfecto", self.escribe("vienen todos"))
        self.assertEqual(self.leidos, [])

    def test_una_duda_se_pregunta_y_se_recuerda(self):
        self.preguntar()
        self.assertEqual(self.escribe("Carlos no viene", lee("duda", pregunta="¿Quién es Carlos?")), "¿Quién es Carlos?")
        self.escribe("perdón, Hugo", lee("cambios", cambio(self.hugo)))
        self.assertIn("Entrenador: Carlos no viene\nAplicación: ¿Quién es Carlos?", self.leidos[1][1]["charla"])

    def test_si_claude_no_esta_quedan_los_botones(self):
        self.preguntar()
        with self.assertLogs("whatsapp", "WARNING"):
            t = self.escribe("Eva no viene", IANoDisponible("x"))
        self.assertIn("no puedo leer lo que escribes", t)
        self.assertEqual(len(self.ultimo().opciones["botones"]), 2)

    def test_fotos(self):
        self.preguntar()
        self.llega({"type": "image", "image": {"id": "1"}})
        self.assertIn("Entiendo los mensajes escritos y los audios, pero no las fotos", self.ultimo().texto)

    def test_otra_cosa(self):
        self.preguntar()
        self.assertIn("solo llevo las faltas", self.escribe("¿Cuándo se cobra?", lee("otro")))
        self.toca("Vienen todos")
        self.assertIn("gestion@gtennis.com", self.escribe("¿Cuándo se cobra?", lee("otro")))

    def test_un_boton_viejo_no_confirma_otra_cosa(self):
        self.preguntar()
        self.escribe("Eva no viene", lee("cambios", cambio(self.eva)))
        viejo = self.ultimo()
        self.escribe("no, es Hugo", lee("cambios", cambio(self.hugo)))
        t = self.toca("Sí, guárdalo", viejo)
        self.assertIn("Ese botón era de una pregunta anterior. Apunto:\n• Hugo Lara", t)
        self.assertEqual(self.de(self.eva) + self.de(self.hugo), [])

    def test_tocar_dos_veces_si_guarda_una(self):
        self.preguntar()
        self.escribe("Eva no viene", lee("cambios", cambio(self.eva)))
        m = self.ultimo()
        self.toca("Sí, guárdalo", m)
        self.toca("Sí, guárdalo", m)
        self.assertEqual(len(self.de(self.eva)), 1)

    def test_meta_repite_el_mismo_aviso(self):
        self.preguntar()
        self.escribe("Eva no viene", lee("cambios", cambio(self.eva)))
        n = Mensaje.objects.count()
        self.n -= 1
        self.llega({"type": "text", "text": {"body": "Eva no viene"}})
        self.assertEqual(Mensaje.objects.count(), n)


class LoQueNoCuadraTests(Base):
    def setUp(self):
        super().setUp()
        self.preguntar()

    def prueba(self, *cambios):
        return self.escribe("x", lee("cambios", *cambios))

    def test_no_se_propone(self):
        ajeno = Jugador.objects.create(nombre="De Otro", entrenador_responsable=Entrenador.objects.create(nombre="Otro"))
        for c, pega in ((cambio(ajeno), "no encuentro en tu grupo"),
                        (cambio(self.eva, desde="2026-12-14"), "ya ha pasado"),
                        (cambio(self.eva, hasta="2026-12-01"), "No me cuadran las fechas"),
                        (cambio(self.eva, hasta="2027-12-01"), "No me cuadran las fechas"),
                        (cambio(self.eva, desde="mañana"), "No me ha quedado clara la fecha"),
                        (cambio(self.eva, hasta="2026-12-18", hora_hasta="11:00"), "No me cuadran las horas"),
                        (cambio(self.eva, hora_desde="12:00", hora_hasta="11:00"), "No me cuadran las horas"),
                        (cambio(self.eva, "viene"), "Eva Ruiz no tenía ninguna falta")):
            with self.subTest(pega):
                self.assertIn(pega, self.prueba(c))
                self.assertEqual(self.parte().paso, P.RESTO)
        self.assertFalse(AusenciaJugador.objects.exists())

    def test_lo_bueno_sigue_adelante(self):
        t = self.prueba(cambio(self.hugo), cambio(self.eva, "viene"))
        self.assertIn("Eva Ruiz no tenía ninguna falta", t)
        self.assertIn("• Hugo Lara falta", t)

    def test_lo_que_ya_estaba(self):
        self.falta(self.eva, MIE, VIE, subtipo="LESION")
        self.assertIn("Lo de Eva Ruiz ya estaba apuntado", self.prueba(cambio(self.eva)))
        self.assertIn("(enfermedad); cambia lo que tenía", self.prueba(cambio(self.eva, motivo="ENFERMEDAD")))

    def test_si_deja_de_ser_suyo_antes_de_confirmar(self):
        self.prueba(cambio(self.eva), cambio(self.hugo))
        Jugador.objects.filter(pk=self.eva.pk).update(entrenador_responsable=None)
        self.toca("Sí, guárdalo")
        self.assertEqual((self.de(self.eva), len(self.de(self.hugo))), ([], 1))


class TrasElCierreTests(Base):
    def test_se_apunta_como_tardia_y_se_dice(self):
        self.preguntar()
        self.ahora = momento(MIE, 20, 15)
        t = self.escribe("Eva no viene", lee("cambios", cambio(self.eva)))
        self.assertIn("Ese cuadrante ya está hecho", t)
        self.toca("Sí, guárdalo")
        self.assertTrue(self.de(self.eva)[0].tardia)

    def test_al_que_si_viene_hay_que_hacerle_hueco(self):
        self.falta(self.luis)
        self.preguntar()
        self.ahora = momento(MIE, 20, 15)
        self.escribe("Luis sí viene", lee("cambios", cambio(self.luis, "viene", hasta="")))
        self.toca("Sí, guárdalo")
        self.assertIn("Ya no falta tras el corte: Luis Gil", Aviso.objects.filter(usuario=self.u_dir).first().titulo)

    def test_otro_motivo_no_avisa_de_que_viene(self):
        self.falta(self.luis)
        self.preguntar()
        self.ahora = momento(MIE, 20, 15)
        self.escribe("Luis está malo", lee("cambios", cambio(self.luis, motivo="ENFERMEDAD")))
        self.toca("Sí, guárdalo")
        self.assertFalse(Aviso.objects.exists())
        self.assertEqual([f.subtipo for f in self.de(self.luis)], ["ENFERMEDAD"])

    def test_un_boton_del_dia_pasado(self):
        self.preguntar()
        m = self.ultimo()
        self.ahora = momento(VIE, 9, 0)
        self.assertIn("un día que ya ha pasado", self.toca("Vienen todos", m))


class PorSuCuentaTests(Base):
    def test_escribe_sin_que_le_pregunten(self):
        self.ahora = momento(MIE, 13, 0)
        self.escribe("mañana no viene Eva", lee("cambios", cambio(self.eva)))
        self.assertEqual((self.parte().fecha, self.parte().preguntado_en), (JUE, None))
        self.toca("Sí, guárdalo")
        self.toca("Vienen todos")
        self.ahora = momento(MIE, 17, 30)
        self.assertEqual(self.preguntar(), 0)  # ya lo ha contado todo

    def test_por_la_manana_habla_de_hoy(self):
        self.ahora = momento(MIE, 8, 0)
        self.escribe("Eva no viene", lee("cambios", cambio(self.eva, desde="2026-12-16")))
        self.assertEqual(self.parte().fecha, MIE)
        self.assertIn("Eva Ruiz falta hoy, miércoles 16.", self.ultimo().texto)

    def test_esta_tarde_es_hoy_aunque_se_hable_de_manana(self):
        """18/12: Sergio dijo «esta tarde» a las 12:43 y se apuntó para el día siguiente."""
        self.ahora = momento(JUE, 12, 43)
        t = self.escribe("Eva no viene esta tarde", lee("cambios", cambio(self.eva, rato="TARDE")))
        self.assertEqual(self.parte().fecha, VIE)
        self.assertIn("• Eva Ruiz falta hoy, jueves 17, solo por la tarde", t)
        self.assertIn("Ese cuadrante ya está hecho", t)
        self.toca("Sí, guárdalo")
        (f,) = self.de(self.eva)
        self.assertEqual((f.fecha_inicio, f.fecha_fin, f.ambito), (JUE, JUE, "TARDE"))
        # Y si al final viene: Claude ve la falta de hoy, y se quita.
        t = self.escribe("Eva al final sí viene esta tarde", lee("cambios", cambio(self.eva, "viene", rato="TARDE")))
        estado = next(e for pk, _, e in self.leidos[-1][1]["jugadores"] if pk == self.eva.pk)
        self.assertIn("falta del 2026-12-17 al 2026-12-17, TARDE", estado)
        self.assertIn("• Eva Ruiz sí viene hoy, jueves 17, por la tarde: le quito la falta.", t)
        self.toca("Sí, guárdalo")
        self.assertEqual(self.de(self.eva), [])

    def test_si_dice_hoy_la_fecha_la_pone_la_aplicacion(self):
        """Aunque Claude devuelva la del día por el que se pregunta."""
        self.ahora = momento(JUE, 12, 43)
        for desde, hasta, queda in (("2026-12-18", "2026-12-18", "hoy, jueves 17, solo por la tarde"),
                                    ("2026-12-18", "2026-12-21", "desde hoy, jueves 17, hasta el lunes 21, solo por la")):
            c = {**cambio(self.eva, desde=desde, hasta=hasta, rato="TARDE"), "dia": "HOY"}
            self.assertIn(f"• Eva Ruiz falta {queda}", self.escribe("Eva no viene esta tarde", lee("cambios", c)))
        for dia in ("OTRO", "NO_DICE"):
            c = {**cambio(self.eva, desde="2026-12-18"), "dia": dia}
            self.assertIn("falta mañana, viernes 18", self.escribe("Eva no viene", lee("cambios", c)))

    def test_el_sabado_hablando_del_lunes_se_ven_las_faltas_de_hoy(self):
        sabado = date(2026, 12, 19)
        self.falta(self.eva, sabado)
        self.ahora = momento(sabado, 12, 30)
        t = self.escribe("Eva al final sí viene hoy", lee("cambios", cambio(self.eva, "viene", desde="2026-12-19")))
        self.assertEqual(self.parte().fecha, date(2026, 12, 21))
        self.assertIn("• Eva Ruiz sí viene hoy, sábado 19: le quito la falta.", t)

    def test_un_si_suelto_no_cierra_nada(self):
        self.ahora = momento(MIE, 13, 0)
        self.escribe("sí", lee("si"))
        self.assertEqual(self.parte().paso, P.DIME)

    def test_baja_y_alta(self):
        self.preguntar()
        self.assertIn("no te preguntaré más", self.escribe("BAJA"))
        self.movil.refresh_from_db()
        self.assertFalse(self.movil.recibe)
        self.escribe("ALTA")
        self.movil.refresh_from_db()
        self.assertTrue(self.movil.recibe)
        self.assertFalse(Recibido.objects.filter(reenviar=True).exists())

    def test_un_movil_de_entrenador_y_de_familia(self):
        """Manda a qué contesta; si no, lo último que se le escribió."""
        self.contacto(telefono=SANTI, quien="Padre")
        self.enviar_informe()
        informe = Mensaje.objects.get(tipo="INFORME")
        self.assertIn("solo manda los informes", self.escribe("Gracias por el informe"))
        self.preguntar()
        self.escribe("Eva no viene", lee("cambios", cambio(self.eva)))
        self.assertIn("Apunto:", self.ultimo().texto)
        self.llega({"type": "text", "text": {"body": "Muy buen informe"}}, a=informe)
        r = Recibido.objects.order_by("-pk").first()
        self.assertEqual((r.entrenador, r.jugador, r.reenviar), (None, self.ana, True))

    def test_lo_de_una_familia_no_entra_en_la_conversacion(self):
        self.contacto()
        self.llega({"type": "text", "text": {"body": "Mañana no va Ana"}}, telefono=MADRE)
        self.assertFalse(Parte.objects.exists())


class DireccionTests(Base):
    """17/12: quien gestiona a todos (Sergio, Iván) habla de cualquier jugador
    de la academia, como en la aplicación, y no se le pregunta por «los demás»."""

    def setUp(self):
        super().setUp()
        self.ent.gestiona_todos_jugadores = True
        self.ent.save()
        self.rosa = Jugador.objects.create(nombre="Rosa Mir", entrenador_responsable=Entrenador.objects.create(nombre="Otro"))

    def test_apunta_la_falta_de_cualquiera(self):
        self.ahora = momento(MIE, 13, 0)
        t = self.escribe("Rosa no viene mañana", lee("cambios", cambio(self.rosa)))
        self.assertIn("Rosa Mir", [n for _, n, _ in self.leidos[0][1]["jugadores"]])
        self.assertIn("• Rosa Mir falta mañana, jueves 17", t)
        self.assertEqual(self.de(self.rosa), [])  # hasta que no dice que sí, nada
        t = self.toca("Sí, guárdalo")
        self.assertEqual(t, "Guardado. Perfecto, Patricio. Si hay algo más, escríbemelo por aquí.")
        (f,) = self.de(self.rosa)
        self.assertEqual((f.declarada_por, f.creada_por), (self.ent, self.u_ent))
        self.assertEqual(self.parte().paso, P.HECHO)

    def test_no_recibe_la_pregunta_de_la_tarde(self):
        self.assertEqual(self.preguntar(), 0)

    def test_si_escribe_algo_suelto_no_le_saca_la_lista(self):
        self.ahora = momento(MIE, 13, 0)
        t = self.escribe("hola", lee("otro"))
        self.assertIn("Dime qué hay que apuntar, de quien sea", t)
        self.assertFalse(self.ultimo().opciones)

    def test_ensayo(self):
        p = partes.ensayar(self.ent, self.u_ent)
        (linea,) = partes.conversacion(p)
        self.assertTrue(linea["texto"].startswith("Hola, Patricio. Dime qué hay que apuntar"))
        self.assertEqual(self.enviados(), [])


class FallosTests(Base):
    def test_si_se_corta_lo_repesca_el_programador(self):
        self.preguntar()
        with mock.patch.object(partes, "en_segundo_plano"):
            self.llega({"type": "text", "text": {"body": "vienen todos"}})
        self.assertEqual(partes.atender_pendientes(), 0)  # acaba de llegar: puede estar en ello
        self.ahora = momento(MIE, 17, 32)
        self.assertEqual(partes.atender_pendientes(), 1)
        self.assertEqual(self.parte().paso, P.HECHO)
        self.assertEqual(partes.atender_pendientes(), 0)

    def test_a_la_tercera_se_le_dice(self):
        self.preguntar()
        with mock.patch.object(partes.Charla, "atender", side_effect=RuntimeError("x")), self.assertLogs("whatsapp", "ERROR"):
            self.llega({"type": "text", "text": {"body": "Eva no viene"}})
            self.ahora = momento(MIE, 17, 40)
            partes.atender_pendientes()
            self.assertTrue(Recibido.objects.filter(atender=True).exists())
            partes.atender_pendientes()
        self.assertFalse(Recibido.objects.filter(atender=True).exists())
        self.assertIn("No he podido apuntar", self.ultimo().texto)

    def test_si_al_guardar_falla_algo_no_queda_a_medias(self):
        self.preguntar()
        self.escribe("Eva y Hugo no vienen", lee("cambios", cambio(self.eva), cambio(self.hugo)))
        bueno = partes._apuntar
        with mock.patch.object(partes, "_apuntar", side_effect=[None, RuntimeError("x")]) as m, self.assertLogs("whatsapp", "ERROR"):
            m.side_effect = lambda c, e, j: bueno(c, e, j) if j == self.eva else (_ for _ in ()).throw(RuntimeError("x"))
            self.toca("Sí, guárdalo")
        self.assertFalse(AusenciaJugador.objects.exists())
        self.assertEqual(self.parte().paso, P.GUARDAR)

    def test_la_pregunta_no_sale_con_el_dia_ya_cerrado(self):
        """Si Meta falla y el reintento cae tras el cierre, ya no se pregunta."""
        self.assertEqual(partes.preguntar(), 1)
        self.ahora = momento(MIE, 19, 5)
        servicio.despachar_pendientes()
        self.assertEqual((self.enviados(), self.ultimo().estado), ([], "ANULADO"))

    def test_en_simulacion_no_sale_nada(self):
        Ajustes.objects.update(modo="SIMULACION")
        self.preguntar()
        self.assertEqual((self.enviados(), self.ultimo().estado), ([], "SIMULADO"))


class NotasDeVozTests(Base):
    """17/12: un audio se pasa a texto en el servidor y sigue como si lo
    hubiera escrito: se le repite lo entendido y no se guarda hasta que dice que sí."""

    def setUp(self):
        super().setUp()
        self.oidos, self.dice = [], ""
        for p in (mock.patch.object(meta, "bajar", return_value=b"ogg"),
                  mock.patch.object(voz, "escuchar", side_effect=self._escuchar)):
            p.start()
            self.addCleanup(p.stop)

    def _escuchar(self, contenido, idioma="es", nombres=()):
        self.oidos.append((contenido, idioma, list(nombres)))
        if isinstance(self.dice, Exception):
            raise self.dice
        return self.dice

    def habla(self, dice, *lecturas):
        self.dice, self.lecturas = dice, list(lecturas)
        self.llega({"type": "audio", "audio": {"id": "audio1", "mime_type": "audio/ogg; codecs=opus", "voice": True}})
        return self.ultimo().texto

    def test_se_escucha_y_se_le_repite_antes_de_guardar(self):
        self.preguntar()
        t = self.habla("Eva no viene mañana", lee("cambios", cambio(self.eva)))
        self.assertEqual(self.leidos[0][0], "Eva no viene mañana")
        ((contenido, idioma, nombres),) = self.oidos
        self.assertEqual((contenido, idioma), (b"ogg", "es"))
        self.assertIn("Eva Ruiz", nombres)  # para que escriba bien los nombres de los suyos
        self.assertIn("• Eva Ruiz falta mañana, jueves 17", t)
        self.assertEqual(self.de(self.eva), [])
        self.toca("Sí, guárdalo")
        self.assertEqual(len(self.de(self.eva)), 1)
        r = Recibido.objects.get(tipo="audio")
        self.assertEqual((r.adjunto, r.transcrito, r.texto), ("audio1", True, "Eva no viene mañana"))
        self.assertIn("🎤 Eva no viene mañana", [x["texto"] for x in partes.conversacion(self.parte())])

    def test_si_no_dice_nada(self):
        self.preguntar()
        self.assertIn("No he entendido el audio", self.habla(""))
        self.assertEqual(self.leidos, [])

    def test_si_es_muy_largo_se_le_dice_enseguida(self):
        self.preguntar()
        t = self.habla(voz.NoSeHaPodido("Tu audio dura más de 3 minutos y no lo puedo escuchar.", definitivo=True))
        self.assertIn("dura más de 3 minutos", t)
        self.assertFalse(Recibido.objects.filter(atender=True).exists())

    def test_si_no_se_puede_escuchar_se_repesca_y_a_la_tercera_se_le_dice(self):
        self.preguntar()
        with self.assertLogs("whatsapp", "ERROR"):
            self.habla(voz.NoSeHaPodido("x"))
        self.ahora = momento(MIE, 17, 34)
        self.assertEqual(partes.atender_pendientes(), 0)  # puede seguir escuchándolo
        self.ahora = momento(MIE, 17, 45)
        with self.assertLogs("whatsapp", "ERROR"):
            self.assertEqual(partes.atender_pendientes(), 1)
            self.assertTrue(Recibido.objects.filter(atender=True).exists())
            partes.atender_pendientes()
        self.assertFalse(Recibido.objects.filter(atender=True).exists())
        self.assertIn("No he podido escuchar tu audio", self.ultimo().texto)
        self.assertEqual(len(self.oidos), 3)

    def test_a_la_segunda_sale_bien(self):
        self.preguntar()
        with self.assertLogs("whatsapp", "ERROR"):
            self.habla(voz.NoSeHaPodido("x"))
        self.dice, self.lecturas = "Vienen todos", [lee("vienen_todos")]
        self.ahora = momento(MIE, 17, 45)
        partes.atender_pendientes()
        self.assertEqual(self.parte().paso, P.HECHO)


class FormaTests(Base):
    """Lo que admite WhatsApp en cada mensaje."""

    def test_botones_y_listas(self):
        for i in range(12):
            Jugador.objects.create(nombre=f"Jugador De Nombre Larguísimo {i}", entrenador_responsable=self.ent)
        self.preguntar()
        self.toca("Falta alguno")
        i = self.enviados()[-1]["interactive"]
        filas = i["action"]["sections"][0]["rows"]
        self.assertEqual((i["type"], len(filas)), ("list", 10))
        self.assertTrue(all(len(f["title"]) <= 24 and len(f["id"]) <= 200 for f in filas))
        self.assertLessEqual(len(i["action"]["button"]), 20)
        self.toca("Ana Pérez")
        i = self.enviados()[-1]["interactive"]
        self.assertEqual((i["type"], [b["reply"]["title"] for b in i["action"]["buttons"]]),
                         ("button", ["Todo el día", "Solo la mañana", "Solo la tarde"]))

    def test_un_grupo_enorme_cabe(self):
        for i in range(60):
            Jugador.objects.create(nombre=f"Jugador De Nombre Larguísimo {i}", entrenador_responsable=self.ent)
        self.preguntar()
        self.assertLess(len(self.ultimo().texto), 1024)
        self.assertRegex(self.ultimo().texto, r"y \d+ más")

    def test_los_titulos_caben(self):
        for paso in ("confirmar", "resto", "rato", "guardar"):
            parte = Parte.objects.create(entrenador=self.ent, fecha=JUE, ensayo=True, propuesta={
                "jugador": self.eva.pk, "cambios": [cambio(self.eva)]})
            for b in getattr(partes.Charla(parte), f"_p_{paso}")()[1]["botones"]:
                self.assertLessEqual(len(b["titulo"]), 20)

    def test_la_definicion_para_meta(self):
        c = plantillas.componentes(plantillas.PARTE, "ES")
        self.assertEqual([x["type"] for x in c], ["BODY", "FOOTER", "BUTTONS"])
        self.assertEqual(c[2]["buttons"][0], {"type": "QUICK_REPLY", "text": "Sí, es correcto"})


class ClaudeTests(Base):
    """Lo que se le manda a Claude y cómo se lee lo que devuelve."""

    @override_settings(ANTHROPIC_API_KEY="clave", ANTHROPIC_MODEL="modelo")
    def test_la_peticion(self):
        leer = self._original()
        crear = mock.Mock(return_value=mock.Mock(stop_reason="end_turn", content=[
            mock.Mock(type="text", text=json.dumps(lee("cambios", cambio(self.eva))))]))
        cliente = mock.Mock()
        cliente.with_options.return_value.messages.create = crear
        with mock.patch.object(interprete, "_cliente", return_value=cliente):
            d = leer("Eva no viene", hoy=MIE, fecha=JUE, charla="", pendientes=[],
                     jugadores=[(self.eva.pk, "Eva Ruiz", "entrena ese día")])
        self.assertEqual(d["cambios"][0]["jugador"], self.eva.pk)
        kw = crear.call_args.kwargs
        texto = kw["messages"][0]["content"]
        self.assertIn("Hoy es miércoles 2026-12-16. Se le pregunta por el jueves 2026-12-17.", texto)
        self.assertIn(f"{self.eva.pk} · Eva Ruiz · entrena ese día", texto)
        self.assertEqual(kw["output_config"]["format"]["type"], "json_schema")

    @override_settings(ANTHROPIC_API_KEY="")
    def test_sin_clave(self):
        with self.assertRaises(IANoDisponible):
            self._original()("x", hoy=MIE, fecha=JUE, charla="", pendientes=[], jugadores=[])

    def _original(self):
        mock.patch.stopall()
        return interprete.leer


class PantallaTests(Base):
    def test_moviles_y_permiso(self):
        api = self.api(self.u_adm)
        url = f"/api/whatsapp/entrenadores/{self.ent.pk}/"
        r = api.put(url, {"telefono": "655 44 33 22", "acepta": True}, format="json")
        self.assertEqual((r.status_code, r.data["telefono"], r.data["recibe"]), (200, "+34 655 44 33 22", True))
        r = api.put(url, {"telefono": "666 11 22 33", "acepta": False}, format="json")
        self.assertFalse(r.data["recibe"])
        otro = Entrenador.objects.create(nombre="Otro")
        r = api.put(f"/api/whatsapp/entrenadores/{otro.pk}/", {"telefono": "666112233"}, format="json")
        self.assertEqual((r.status_code, r.json()["detail"]), (400, "Ese móvil ya es el de Patricio."))
        self.assertEqual(api.put(url, {"telefono": "961 11 22 33"}, format="json").status_code, 400)
        api.put(url, {"telefono": ""}, format="json")
        self.assertFalse(ContactoEntrenador.objects.exists())

    def test_solo_direccion_y_administracion(self):
        for u, codigo in ((self.u_dir, 200), (self.u_adm, 200), (self.u_santi, 403), (self.u_ent, 403)):
            self.assertEqual(self.api(u).get("/api/whatsapp/entrenadores/").status_code, codigo, u)

    def test_la_lista(self):
        self.preguntar()
        d = self.api(self.u_dir).get("/api/whatsapp/entrenadores/").json()
        (e,) = d["entrenadores"]
        self.assertEqual((e["nombre"], e["jugadores"], e["parte"]["paso"], e["parte"]["estado"]),
                         ("Patricio", 6, "RESTO", "ENVIADO"))
        c = self.api(self.u_dir).get(f"/api/whatsapp/partes/{e['parte']['id']}/").json()
        self.assertEqual([x["de"] for x in c["lineas"]], ["app"])
        self.assertEqual(self.api(self.u_dir).get("/api/whatsapp/mensajes/").json()["mensajes"], [])

    def test_cuando_se_pregunta(self):
        api = self.api(self.u_dir)
        self.assertEqual(api.put("/api/whatsapp/ajustes/", {"parte_antelacion": 7}, format="json").status_code, 400)
        r = api.put("/api/whatsapp/ajustes/", {"parte_antelacion": 120, "parte_activo": False}, format="json")
        self.assertEqual((r.data["parte_antelacion"], r.data["parte_activo"]), (120, False))
        self.assertEqual(self.api(self.u_adm).put("/api/whatsapp/ajustes/", {"parte_activo": True}, format="json").status_code, 403)

    def test_un_ensayo_ni_sale_ni_apunta(self):
        self.falta(self.ana)
        api = self.api(self.u_dir)
        c = api.post(f"/api/whatsapp/entrenadores/{self.ent.pk}/ensayo/").json()
        self.assertIn("tienes apuntadas estas faltas: Ana Pérez.", c["lineas"][0]["texto"])
        url = f"/api/whatsapp/partes/{c['id']}/decir/"

        def dice(**kw):
            r = api.post(url, kw, format="json")
            self.assertEqual(r.status_code, 200, r.content)
            return r.json()["lineas"]

        def boton(lineas, titulo):
            return next(o["id"] for o in lineas[-1]["opciones"]["botones"] if o["titulo"] == titulo)

        lineas = dice(boton=boton(c["lineas"], "Sí, es correcto"))
        self.assertEqual([x["de"] for x in lineas], ["app", "entrenador", "app"])
        self.assertEqual(lineas[1]["texto"], "Sí, es correcto")
        self.lecturas = [lee("cambios", cambio(self.eva), cambio(self.ana, "viene"))]
        lineas = dice(texto="Eva no viene y Ana al final sí")
        lineas = dice(boton=boton(lineas, "Sí, guárdalo"))
        self.assertIn("¿Y los demás: Hugo Lara", lineas[-1]["texto"])  # lo recuerda
        self.assertIn("falta Eva Ruiz", dice(texto="sí")[-1]["texto"])
        self.assertEqual((self.enviados(), self.de(self.eva), len(self.de(self.ana))), ([], [], 1))
        self.assertEqual(api.get("/api/whatsapp/mensajes/").json()["mensajes"], [])
        self.assertIsNone(api.get("/api/whatsapp/entrenadores/").json()["entrenadores"][0]["parte"])
        self.assertEqual(api.post(url, {"boton": "999:1:si"}, format="json").status_code, 400)
        self.assertEqual(self.api(self.u_adm).post(url, {"texto": "sí"}, format="json").status_code, 404)
        api.post(f"/api/whatsapp/entrenadores/{self.ent.pk}/ensayo/")
        self.assertEqual(Parte.objects.count(), 1)  # el anterior se borra

    def test_un_ensayo_la_vispera_del_domingo(self):
        self.ahora = momento(date(2026, 12, 19), 10, 0)
        c = self.api(self.u_dir).post(f"/api/whatsapp/entrenadores/{self.ent.pk}/ensayo/").json()
        self.assertIn("Para el lunes 21, no tienes", c["lineas"][0]["texto"])

    def test_en_una_de_verdad_no_se_contesta_por_el(self):
        self.preguntar()
        r = self.api(self.u_dir).post(f"/api/whatsapp/partes/{self.parte().pk}/decir/", {"texto": "sí"}, format="json")
        self.assertEqual(r.status_code, 404)
