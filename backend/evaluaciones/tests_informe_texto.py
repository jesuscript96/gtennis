"""Informe de texto del grupo amarillo (03/12/2026).

Los jugadores de un bloque con `Coach.informe_texto` (el amarillo, de Dani) no
se evalúan con notas: el entrenador y el preparador físico escriben un texto
libre que Claude pasa a limpio en apartados sin añadir nada, lo revisan y
terminan. Lo empezado con notas sigue con notas; un informe puede mezclar
tenis en texto y física con notas. El circuito (validar, reunión, enviar) no
cambia.
"""
import json
from types import SimpleNamespace
from unittest import mock

from django.test import override_settings
from django.utils import timezone

from academy.models import Coach

from . import catalogo, fichero, ia, pdf, traduccion
from .models import Evaluacion, EvaluacionFisica, Formato, Informe
from .tests import SIN_CAPTURA_DE_PLANTILLAS
from .tests_alto_rendimiento import FISICA, TENIS
from .tests_huecos_informes import SIN_DRIVE, ConPreparador

LIMPIO = [{"titulo": "Juego de fondo", "texto": "Ana ha mejorado el revés.\n\nLe falta profundidad."},
          {"titulo": "Saque", "texto": "Saca con más seguridad."}]
DICTADO = "eh pues ana ha mejorado el revés pero le falta profundidad, y el saque lo tiene más seguro"


def respuesta(datos):
    """Lo que devolvería la API de Claude con `datos` en JSON."""
    return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps(datos))])


@SIN_CAPTURA_DE_PLANTILLAS
@SIN_DRIVE
class InformeTextoTests(ConPreparador):
    def setUp(self):
        super().setUp()
        Coach.objects.filter(color="amarillo").update(informe_texto=True)

    # --- Quién va en texto ---------------------------------------------------

    def test_formato_por_el_bloque_de_quien_le_gestiona(self):
        self.assertEqual(catalogo.formato_de(self.ana), Formato.TEXTO)    # Blas, amarillo
        self.assertEqual(catalogo.formato_de(self.leo), Formato.NOTAS)    # Mario, turquesa
        Coach.objects.filter(color="amarillo").update(activo=False)
        self.assertEqual(catalogo.formato_de(self.ana), Formato.NOTAS)

    def test_la_marca_no_cambia_lo_ya_creado(self):
        r = self.api(self.u_blas).post("/api/evaluaciones/", {"jugador": self.ana.id}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["formato"], "TEXTO")
        fis = self.api(self.josep).post("/api/evaluaciones-fisicas/", {"jugador": self.ana.id}, format="json")
        self.assertEqual(fis.json()["formato"], "TEXTO")
        # Lo empezado con notas sigue con notas aunque el bloque pase a texto.
        vieja = Evaluacion.objects.create(jugador=self.bea, nombre_evaluador="Javi")
        self.assertEqual(Evaluacion.objects.get(pk=vieja.pk).formato, "NOTAS")
        # Y quitar la marca no cambia lo ya creado.
        Coach.objects.filter(color="amarillo").update(informe_texto=False)
        r = self.api(self.u_blas).get(f"/api/evaluaciones/{r.json()['id']}/")
        self.assertEqual(r.json()["formato"], "TEXTO")

    def test_la_marca_la_pone_solo_direccion(self):
        dani = Coach.objects.get(color="amarillo")
        r = self.api(self.u_dani).patch(f"/api/coaches/{dani.id}/", {"informe_texto": False}, format="json")
        self.assertEqual(r.status_code, 403)
        r = self.api(self.dir).patch(f"/api/coaches/{dani.id}/", {"informe_texto": False}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.json()["informe_texto"])

    # --- Elegir notas o texto (22/12/2026) -----------------------------------

    def elegir(self, ev_id, formato, user=None, ruta="evaluaciones"):
        return self.api(user or self.u_blas).post(f"/api/{ruta}/{ev_id}/formato/", {"formato": formato},
                                                  format="json")

    def test_el_amarillo_elige_notas_y_vuelve_sin_perder_nada(self):
        ev_id = self.nueva()
        c = self.api(self.u_blas)
        self.assertTrue(c.get(f"/api/evaluaciones/{ev_id}/").json()["elige_formato"])
        c.patch(f"/api/evaluaciones/{ev_id}/", {"texto_original": DICTADO}, format="json")
        r = self.elegir(ev_id, "NOTAS")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["formato"], r.json()["elige_formato"]), ("NOTAS", True))
        c.patch(f"/api/evaluaciones/{ev_id}/", {"puntuaciones": {catalogo.CRITERIOS[0]: 7}}, format="json")
        r = self.elegir(ev_id, "TEXTO").json()
        self.assertEqual((r["formato"], r["texto_original"], r["puntuados"]), ("TEXTO", DICTADO, 1))

    def test_con_notas_se_termina_como_las_demas_y_ya_no_se_cambia(self):
        ev_id = self.nueva()
        self.elegir(ev_id, "NOTAS")
        c = self.api(self.u_blas)
        self.assertEqual(c.post(f"/api/evaluaciones/{ev_id}/terminar/", {}, format="json").status_code, 400)
        c.patch(f"/api/evaluaciones/{ev_id}/", {"puntuaciones": TENIS}, format="json")
        r = c.post(f"/api/evaluaciones/{ev_id}/terminar/",
                   {"fortalezas_original": ["Saque"], "mejoras_original": ["Revés"]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.json()["elige_formato"])
        self.assertEqual(self.elegir(ev_id, "TEXTO").status_code, 400)
        self.assertIn("Media global", pdf.html(Evaluacion.objects.get(pk=ev_id)))

    def test_la_fisica_tambien_elige(self):
        fis = self.api(self.josep).post("/api/evaluaciones-fisicas/", {"jugador": self.ana.id}, format="json").json()
        self.assertTrue(fis["elige_formato"])
        r = self.elegir(fis["id"], "NOTAS", self.josep, "evaluaciones-fisicas")
        self.assertEqual((r.status_code, r.json()["formato"]), (200, "NOTAS"))

    def test_los_demas_grupos_siguen_con_notas(self):
        leo = self.nueva(self.u_mario, self.leo)
        self.assertFalse(self.api(self.u_mario).get(f"/api/evaluaciones/{leo}/").json()["elige_formato"])
        self.assertEqual(self.elegir(leo, "TEXTO", self.u_mario).status_code, 400)

    def test_solo_elige_quien_la_edita_y_un_formato_que_exista(self):
        ev_id = self.nueva()
        self.assertEqual(self.elegir(ev_id, "NOTAS", self.u_mario).status_code, 404)
        self.assertEqual(self.elegir(ev_id, "OTRO").status_code, 400)
        # Por el guardado normal no se cambia.
        r = self.api(self.u_blas).patch(f"/api/evaluaciones/{ev_id}/", {"formato": "NOTAS"}, format="json")
        self.assertEqual(r.json()["formato"], "TEXTO")

    def test_las_notas_sueltas_de_uno_de_texto_no_cuentan_en_la_evolucion(self):
        previo = self.informe_texto()
        Evaluacion.objects.filter(pk=previo.tenis_id).update(puntuaciones={k: 1 for k in TENIS}, escala=10)
        EvaluacionFisica.objects.filter(pk=previo.fisica_id).update(puntuaciones={k: 1 for k in FISICA}, escala=10)
        Informe.objects.filter(pk=previo.pk).update(validado_en=timezone.now())
        t = Evaluacion.objects.create(jugador=self.ana, nombre_evaluador="Blas", estado="TERMINADA",
                                      puntuaciones=TENIS, escala=10)
        f = EvaluacionFisica.objects.create(jugador=self.ana, nombre_evaluador="Josep", estado="TERMINADA",
                                            puntuaciones=FISICA, escala=10)
        d = pdf.datos_informe(Informe.objects.create(jugador=self.ana, tenis=t, fisica=f))
        self.assertIsNone(d.get("evol_media"))
        self.assertTrue(all(b["evol"] is None for b in d["fisico"]["bloques"]))

    # --- Pasar a limpio ------------------------------------------------------

    def nueva(self, user=None, jugador=None):
        r = self.api(user or self.u_blas).post("/api/evaluaciones/", {"jugador": (jugador or self.ana).id},
                                               format="json")
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()["id"]

    def formatear(self, ev_id, texto=DICTADO, user=None, ruta="evaluaciones"):
        return self.api(user or self.u_blas).post(f"/api/{ruta}/{ev_id}/formatear/", {"texto": texto},
                                                  format="json")

    def test_pasa_a_limpio_y_guarda_original_y_apartados(self):
        ev_id = self.nueva()
        with mock.patch.object(ia, "formatear", return_value=LIMPIO) as f:
            r = self.formatear(ev_id)
        self.assertEqual(r.status_code, 200, r.content)
        f.assert_called_once_with(DICTADO, "tenis", "ES")
        d = r.json()
        self.assertEqual((d["texto_original"], d["texto"], d["texto_al_dia"], d["aviso"]),
                         (DICTADO, LIMPIO, True, None))

    def test_avisa_si_sale_bastante_mas_largo(self):
        ev_id = self.nueva()
        largo = [{"titulo": "", "texto": " ".join(["palabra"] * 60)}]
        with mock.patch.object(ia, "formatear", return_value=largo):
            r = self.formatear(ev_id, texto="Ha mejorado el revés.")
        self.assertIn("bastante más largo", r.json()["aviso"])

    def test_sin_ia_queda_tal_cual(self):
        ev_id = self.nueva()
        r = self.formatear(ev_id, texto="Primer párrafo.\n\n\nSegundo   párrafo.")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["texto"], [{"titulo": "", "texto": "Primer párrafo.\n\nSegundo párrafo."}])
        self.assertIn("tal como lo escribiste", r.json()["aviso"])

    def test_no_en_una_de_notas_ni_vacio(self):
        leo = self.api(self.u_mario).post("/api/evaluaciones/", {"jugador": self.leo.id}, format="json").json()
        self.assertEqual(self.formatear(leo["id"], user=self.u_mario).status_code, 400)
        self.assertEqual(self.formatear(self.nueva(), texto="   ").status_code, 400)

    def test_solo_quien_puede_editarla(self):
        ev_id = self.nueva()
        self.assertEqual(self.formatear(ev_id, user=self.u_mario).status_code, 404)

    # --- Terminar ------------------------------------------------------------

    def test_terminar_pide_el_texto_pasado_a_limpio_y_al_dia(self):
        c = self.api(self.u_blas)
        ev_id = self.nueva()
        self.assertEqual(c.post(f"/api/evaluaciones/{ev_id}/terminar/", {}, format="json").status_code, 400)
        c.patch(f"/api/evaluaciones/{ev_id}/", {"texto_original": DICTADO}, format="json")
        r = c.post(f"/api/evaluaciones/{ev_id}/terminar/", {}, format="json")
        self.assertIn("Pásala a limpio", json.dumps(r.json(), ensure_ascii=False))
        with mock.patch.object(ia, "formatear", return_value=LIMPIO):
            self.formatear(ev_id)
        # Cambia su texto después: lo pasado a limpio ya no vale.
        r = c.patch(f"/api/evaluaciones/{ev_id}/", {"texto_original": DICTADO + " y compite bien"}, format="json")
        self.assertFalse(r.json()["texto_al_dia"])
        r = c.post(f"/api/evaluaciones/{ev_id}/terminar/", {}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("vuelve a pasarlo", json.dumps(r.json(), ensure_ascii=False))
        # Lo deja como estaba, retoca un apartado y termina: sin notas.
        c.patch(f"/api/evaluaciones/{ev_id}/", {"texto_original": DICTADO}, format="json")
        retocado = [{**LIMPIO[0], "titulo": "Fondo de pista"}, LIMPIO[1], {"titulo": " ", "texto": ""}]
        r = c.patch(f"/api/evaluaciones/{ev_id}/", {"texto": retocado}, format="json")
        self.assertEqual(r.json()["texto"][0]["titulo"], "Fondo de pista")
        self.assertEqual(len(r.json()["texto"]), 2)  # el apartado vacío se quita
        r = c.post(f"/api/evaluaciones/{ev_id}/terminar/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["estado"], "TERMINADA")
        self.assertEqual(Evaluacion.objects.get(pk=ev_id).puntuaciones, {})

    def test_apartados_mal_formados(self):
        ev_id = self.nueva()
        r = self.api(self.u_blas).patch(f"/api/evaluaciones/{ev_id}/", {"texto": [{"titulo": 3}]}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.api(self.u_blas).patch(f"/api/evaluaciones/{ev_id}/", {"texto": "hola"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_otro_idioma_obliga_a_pasarlo_otra_vez(self):
        ev_id = self.nueva()
        with mock.patch.object(ia, "formatear", return_value=LIMPIO):
            self.formatear(ev_id)
        r = self.api(self.u_blas).patch(f"/api/evaluaciones/{ev_id}/", {"idioma": "EN"}, format="json")
        self.assertFalse(r.json()["texto_al_dia"])

    def texto_terminado(self, user, ruta, ev_id, parte):
        with mock.patch.object(ia, "formatear", return_value=LIMPIO) as f:
            self.assertEqual(self.formatear(ev_id, user=user, ruta=ruta).status_code, 200)
        self.assertEqual(f.call_args.args[1], parte)
        r = self.api(user).post(f"/api/{ruta}/{ev_id}/terminar/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def test_circuito_entero_en_texto(self):
        """Tenis y física en texto, se valida y queda pendiente de la reunión como siempre."""
        ev_id = self.nueva()
        self.texto_terminado(self.u_blas, "evaluaciones", ev_id, "tenis")
        fis = self.api(self.josep).post("/api/evaluaciones-fisicas/", {"jugador": self.ana.id}, format="json")
        self.texto_terminado(self.josep, "evaluaciones-fisicas", fis.json()["id"], "fisica")
        inf = Informe.objects.get(jugador=self.ana)
        self.assertEqual(inf.estado, "PENDIENTE")
        r = self.api(self.u_dani).get(f"/api/informes/{inf.id}/")
        self.assertEqual((r.json()["tenis"]["formato"], r.json()["fisica"]["formato"]), ("TEXTO", "TEXTO"))
        r = self.api(self.u_dani).post(f"/api/informes/{inf.id}/aprobar/", {"destinatarios": []}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["falta_reunion"])

    # --- PDF, traducción y fichero -------------------------------------------

    def informe_texto(self, fisica="TEXTO"):
        t = Evaluacion.objects.create(jugador=self.ana, nombre_evaluador="Blas", estado="TERMINADA",
                                      formato="TEXTO", texto=LIMPIO, texto_original=DICTADO, texto_base=DICTADO)
        datos = ({"formato": "TEXTO", "texto": [{"titulo": "", "texto": "Mejor resistencia."}]}
                 if fisica == "TEXTO" else {"puntuaciones": FISICA, "escala": 10})
        f = EvaluacionFisica.objects.create(jugador=self.ana, nombre_evaluador="Josep", estado="TERMINADA", **datos)
        return Informe.objects.create(jugador=self.ana, tenis=t, fisica=f, estado="VALIDADO")

    def test_pdf_con_apartados_y_sin_notas(self):
        html = pdf.html_informe(self.informe_texto()).split("<body>")[1]
        for trozo in ("Juego de fondo", "Le falta profundidad.", "Valoración del entrenador",
                      "Valoración del preparador físico.", "Mejor resistencia."):
            self.assertIn(trozo, html)
        for trozo in ("Media global", "Detalle por bloque", "Fortalezas"):
            self.assertNotIn(trozo, html)

    def test_pdf_mezcla_tenis_en_texto_y_fisica_con_notas(self):
        html = pdf.html_informe(self.informe_texto(fisica="NOTAS")).split("<body>")[1]
        self.assertIn("Juego de fondo", html)
        self.assertNotIn("Detalle por bloque", html)
        self.assertIn("Evaluación trimestral del preparador físico", html)

    def test_pdf_de_notas_no_cambia(self):
        ev_id = self.evaluar(self.u_mario, self.leo)
        html = pdf.html(Evaluacion.objects.get(pk=ev_id)).split("<body>")[1]
        self.assertIn("Media global", html)
        self.assertNotIn("Valoración del entrenador", html)

    @override_settings(ANTHROPIC_API_KEY="clave")
    def test_traduce_titulos_y_parrafos_por_separado(self):
        inf = self.informe_texto()
        hecho = lambda textos, *a: {k: f"EN {v}" for k, v in textos.items()}  # noqa: E731
        with mock.patch.object(ia, "traducir", side_effect=hecho) as tr:
            secciones = traduccion.tenis(inf.tenis, "EN")["secciones"]
            html = pdf.html_informe(inf, "EN")
        self.assertEqual(secciones[0], {"titulo": "EN Juego de fondo",
                                        "parrafos": ["EN Ana ha mejorado el revés.", "EN Le falta profundidad."]})
        self.assertEqual(set(tr.call_args_list[0].args[0]), {"s0_t", "s0_p0", "s0_p1", "s1_t", "s1_p0"})
        self.assertIn("Coach&#x27;s assessment", html)
        self.assertIn("EN Mejor resistencia.", html)

    def test_fichero_de_texto(self):
        contenido = fichero.contenido(self.informe_texto().tenis)
        self.assertIn("report_format=text", contenido)
        self.assertIn("section_1_title=Juego de fondo", contenido)
        self.assertIn("section_1_text=Ana ha mejorado el revés. | Le falta profundidad.", contenido)


class FormatearTests(ConPreparador):
    """`ia.formatear`: lee la salida estructurada de Claude."""

    @override_settings(ANTHROPIC_API_KEY="clave")
    def test_apartados_y_parrafos(self):
        datos = {"apartados": [{"titulo": "Revés.", "parrafos": ["Ha mejorado.", " ", "Le falta fondo."]},
                               {"titulo": "Saque", "parrafos": []}]}
        with mock.patch.object(ia, "_llamar", return_value=respuesta(datos)) as llamar:
            secciones = ia.formatear("texto", "fisica")
        self.assertIn("el preparador físico", llamar.call_args.kwargs["system"])
        # Un solo apartado con texto: sin título.
        self.assertEqual(secciones, [{"titulo": "", "texto": "Ha mejorado.\n\nLe falta fondo."}])

    @override_settings(ANTHROPIC_API_KEY="clave")
    def test_varios_apartados_conservan_titulo(self):
        datos = {"apartados": [{"titulo": "Revés.", "parrafos": ["Ha mejorado."]},
                               {"titulo": "Saque", "parrafos": ["Más seguro."]}]}
        with mock.patch.object(ia, "_llamar", return_value=respuesta(datos)):
            secciones = ia.formatear("texto", "tenis")
        self.assertEqual([s["titulo"] for s in secciones], ["Revés", "Saque"])

    @override_settings(ANTHROPIC_API_KEY="clave")
    def test_respuesta_vacia(self):
        with mock.patch.object(ia, "_llamar", return_value=respuesta({"apartados": []})):
            with self.assertRaises(ia.IANoDisponible):
                ia.formatear("texto", "tenis")
