"""Lesiones, tests físicos y movilidad (17/12/2026). Run: python manage.py test fisico"""
from datetime import date, datetime, time
from unittest import mock

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from academy.models import Aviso, Entrenador, Escuela, Jugador
from scheduling.models import AusenciaJugador, Estado, SubtipoAusencia
from users.models import User

from . import calculo
from .models import EstructuraLesion, Lesion, PruebaFisica, ZonaLesion

LUNES = date(2026, 12, 14)


def reloj(fecha, hora=12):
    return mock.patch("django.utils.timezone.now", return_value=timezone.make_aware(
        datetime.combine(fecha, time(hora))))


class CalculoTests(TestCase):
    ITEMS = [{"codigo": "paralelo", "peso": 3, "por_lado": False},
             {"codigo": "valgo", "peso": 3, "por_lado": True},
             {"codigo": "talones", "peso": 2, "por_lado": True},
             {"codigo": "tronco", "peso": 2, "por_lado": False},
             {"codigo": "brazos", "peso": 1, "por_lado": False}]

    def test_sin_marcas_es_un_diez(self):
        self.assertEqual(calculo.nota_test(self.ITEMS, {})["nota"], 10.0)

    def test_marcado_pierde_el_peso_y_leve_la_mitad(self):
        self.assertEqual(calculo.nota_test(self.ITEMS, {"paralelo": 2})["nota"], 7.3)   # 10·(1−3/11)
        self.assertEqual(calculo.nota_test(self.ITEMS, {"paralelo": 1})["nota"], 8.6)   # 10·(1−1,5/11)
        self.assertEqual(calculo.nota_test(self.ITEMS, {"brazos": 2})["nota"], 9.1)

    def test_por_lado_cuenta_el_peor(self):
        r = calculo.nota_test(self.ITEMS, {"valgo": {"D": 2}, "tronco": 1})
        self.assertEqual(r["I"], 9.1)   # solo el tronco leve: 1/11
        self.assertEqual(r["D"], 6.4)   # tronco leve + valgo derecho: 4/11
        self.assertEqual(r["nota"], 6.4)

    def test_global_pesada_y_sin_los_tests_no_hechos(self):
        cat = [{"codigo": "a", "peso": 1, "items": [{"codigo": "x", "peso": 1, "por_lado": False}]},
               {"codigo": "b", "peso": 3, "items": [{"codigo": "x", "peso": 1, "por_lado": False}]},
               {"codigo": "c", "peso": 1, "items": [{"codigo": "x", "peso": 1, "por_lado": False}]}]
        r = calculo.notas_valoracion(cat, {"a": {}, "b": {"x": 1}})
        self.assertEqual(r["global"], 6.3)   # (10·1 + 5·3) / 4
        self.assertNotIn("c", r["tests"])

    def test_vam(self):
        # Sale a 8 y aguanta 10:31 → 10 etapas (8…17) y 31 s de la de 18.
        self.assertEqual(calculo.vam(8, 631), 17.5)
        self.assertEqual(calculo.vam(8, 540), 16.0)
        self.assertEqual(calculo.tiempo_a_segundos("10,31"), 631)
        self.assertEqual(calculo.tiempo_a_segundos("9:00"), 540)
        with self.assertRaises(ValueError):
            calculo.tiempo_a_segundos("9:75")

    def test_imc(self):
        self.assertEqual(calculo.imc(73.2, 185), 21.4)


class Base(TestCase):
    def setUp(self):
        self.u_ent = User.objects.create_user(username="victor", password="x", first_name="Víctor")
        self.ent = Entrenador.objects.create(nombre="Víctor", user=self.u_ent)
        self.u_fisio = User.objects.create_user(username="jose.morera", password="x", role=User.Role.FISIO)
        self.carlos = Jugador.objects.create(nombre="Carlos", entrenador_responsable=self.ent)
        tardes = Escuela.objects.create(nombre="Competición tardes", solo_informes=True)
        self.tarde = Jugador.objects.create(nombre="Tardío", escuela=tardes, entrenador_responsable=self.ent)
        self.api = APIClient()
        self.api.force_authenticate(self.u_ent)

    def como(self, user):
        self.api.force_authenticate(user)

    def falta(self, jugador, ini, fin, subtipo=SubtipoAusencia.LESION):
        with reloj(date(2026, 12, 10)):
            r = self.api.post("/api/ausencias-fechas/", {
                "jugador": jugador.id, "fecha_inicio": ini.isoformat(), "fecha_fin": fin.isoformat(),
                "ambito": "DIA", "estado": Estado.AUSENCIA_JUGADOR, "subtipo": subtipo,
            }, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        return AusenciaJugador.objects.get(pk=r.json()["id"])


class FaltaALesionTests(Base):
    def test_primera_falta_abre_lesion_y_avisa_al_fisio(self):
        f = self.falta(self.carlos, LUNES, LUNES)
        lesion = Lesion.objects.get()
        self.assertEqual(f.lesion_id, lesion.id)
        self.assertEqual(lesion.estado, Lesion.Estado.POR_ESPECIFICAR)
        self.assertEqual(lesion.fecha_inicio, LUNES)
        aviso = Aviso.objects.get(usuario=self.u_fisio)
        self.assertIn("Carlos", aviso.titulo)
        self.assertIn("Víctor", aviso.mensaje)

    def test_las_siguientes_faltas_se_suman_sin_avisar(self):
        self.falta(self.carlos, LUNES, LUNES)
        self.falta(self.carlos, date(2026, 12, 15), date(2026, 12, 16))
        self.assertEqual(Lesion.objects.count(), 1)
        self.assertEqual(Lesion.objects.get().faltas.count(), 2)
        self.assertEqual(Aviso.objects.filter(usuario=self.u_fisio).count(), 1)

    def test_otros_motivos_y_los_de_tardes_no(self):
        self.falta(self.carlos, LUNES, LUNES, SubtipoAusencia.ENFERMEDAD)
        AusenciaJugador.objects.create(jugador=self.tarde, fecha_inicio=LUNES, fecha_fin=LUNES,
                                       estado=Estado.AUSENCIA_JUGADOR, subtipo=SubtipoAusencia.LESION)
        self.assertFalse(Lesion.objects.exists())

    def test_cambiar_el_motivo_quita_la_lesion_por_especificar(self):
        f = self.falta(self.carlos, LUNES, LUNES)
        r = self.api.patch(f"/api/ausencias-fechas/{f.id}/", {"subtipo": SubtipoAusencia.ENFERMEDAD},
                           format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(Lesion.objects.exists())

    def test_borrar_la_falta_no_toca_una_lesion_especificada(self):
        f = self.falta(self.carlos, LUNES, LUNES)
        Lesion.objects.update(estado=Lesion.Estado.ESPECIFICADA)
        with reloj(LUNES):
            self.api.delete(f"/api/ausencias-fechas/{f.id}/")
        self.assertTrue(Lesion.objects.exists())

    def test_ha_vuelto_cierra_la_lesion(self):
        f = self.falta(self.carlos, LUNES, date(2026, 12, 19))
        with reloj(LUNES):
            r = self.api.post(f"/api/ausencias-fechas/{f.id}/quitar_dias/", {"desde": "2026-12-17"},
                              format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Lesion.objects.get().fecha_alta, date(2026, 12, 17))

    def test_quitar_dias_en_medio_no_la_cierra_y_los_dos_trozos_siguen_en_ella(self):
        f = self.falta(self.carlos, LUNES, date(2026, 12, 19))
        with reloj(LUNES):
            self.api.post(f"/api/ausencias-fechas/{f.id}/quitar_dias/",
                          {"desde": "2026-12-16", "hasta": "2026-12-16"}, format="json")
        lesion = Lesion.objects.get()
        self.assertIsNone(lesion.fecha_alta)
        self.assertEqual(lesion.faltas.count(), 2)

    def test_tras_el_alta_una_falta_nueva_es_otra_lesion(self):
        self.falta(self.carlos, LUNES, LUNES)
        Lesion.objects.update(fecha_alta=date(2026, 12, 15))
        self.falta(self.carlos, date(2026, 12, 18), date(2026, 12, 18))
        self.assertEqual(Lesion.objects.count(), 2)
        self.assertEqual(Aviso.objects.filter(usuario=self.u_fisio).count(), 2)


class ApiLesionTests(Base):
    def setUp(self):
        super().setUp()
        self.falta(self.carlos, LUNES, date(2026, 12, 16))
        self.lesion = Lesion.objects.get()
        self.rodilla = ZonaLesion.objects.get(codigo="rodilla")
        self.rotuliano = EstructuraLesion.objects.get(zona=self.rodilla, nombre="Rotuliano")

    def test_el_fisio_la_especifica(self):
        self.como(self.u_fisio)
        r = self.api.patch(f"/api/fisico/lesiones/{self.lesion.id}/", {
            "zona": self.rodilla.id, "lado": "D", "tejido": "TENDON", "estructura": self.rotuliano.id,
            "mecanismo": "POCO_A_POCO"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["estado"], "ESPECIFICADA")
        self.assertEqual(r.json()["descripcion"], "Rodilla derecha · Rotuliano")
        self.lesion.refresh_from_db()
        self.assertEqual(self.lesion.especificada_por, self.u_fisio)

    def test_estructura_de_otra_zona_no(self):
        self.como(self.u_fisio)
        r = self.api.patch(f"/api/fisico/lesiones/{self.lesion.id}/", {
            "zona": ZonaLesion.objects.get(codigo="muneca").id, "tejido": "TENDON",
            "estructura": self.rotuliano.id}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_el_entrenador_la_ve_pero_no_la_especifica(self):
        r = self.api.get("/api/fisico/lesiones/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()["results"]), 1)
        r = self.api.patch(f"/api/fisico/lesiones/{self.lesion.id}/", {"nota": "x"}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_otro_entrenador_no_la_ve(self):
        otro = User.objects.create_user(username="otro", password="x")
        Entrenador.objects.create(nombre="Otro", user=otro)
        self.como(otro)
        self.assertEqual(self.api.get("/api/fisico/lesiones/").json()["results"], [])

    def test_ya_entrena_cierra_y_quita_las_faltas_que_quedan(self):
        with reloj(date(2026, 12, 15)):
            r = self.api.post(f"/api/fisico/lesiones/{self.lesion.id}/alta/", {"fecha": "2026-12-15"},
                              format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["fecha_alta"], "2026-12-15")
        self.assertEqual(list(AusenciaJugador.objects.values_list("fecha_inicio", "fecha_fin")),
                         [(LUNES, LUNES)])
        self.assertEqual(r.json()["dias_sin_entrenar"], 1)

    def test_separar_en_otra_lesion(self):
        self.falta(self.carlos, date(2026, 12, 17), date(2026, 12, 17))
        nueva_falta = AusenciaJugador.objects.order_by("-fecha_inicio").first()
        self.como(self.u_fisio)
        r = self.api.post(f"/api/fisico/lesiones/{self.lesion.id}/separar/", {"faltas": [nueva_falta.id]},
                          format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(Lesion.objects.count(), 2)
        self.assertEqual(self.lesion.faltas.count(), 1)

    def test_abrir_una_a_mano(self):
        self.como(self.u_fisio)
        r = self.api.post("/api/fisico/lesiones/", {"jugador": self.carlos.id, "fecha_inicio": "2026-12-01"},
                          format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(Lesion.objects.get(pk=r.json()["id"]).origen, Lesion.Origen.A_MANO)
        r = self.api.post("/api/fisico/lesiones/", {"jugador": self.tarde.id}, format="json")
        self.assertEqual(r.status_code, 400)


class LesionSinCerrarTests(Base):
    """Nadie marcó la vuelta: la siguiente lesión no se esconde en la vieja."""

    def falta(self, desde, hasta):
        return AusenciaJugador.objects.create(jugador=self.carlos, subtipo=SubtipoAusencia.LESION,
                                              fecha_inicio=desde, fecha_fin=hasta, creada_por=self.u_ent)

    def test_a_las_semanas_es_otra_y_se_avisa(self):
        primera = self.falta(date(2026, 12, 1), date(2026, 12, 2)).lesion
        otra = self.falta(date(2026, 12, 14), date(2026, 12, 14)).lesion
        self.assertNotEqual(primera.pk, otra.pk)
        primera.refresh_from_db()
        self.assertEqual(primera.fecha_alta, date(2026, 12, 3))
        self.assertEqual(Aviso.objects.filter(usuario=self.u_fisio).count(), 2)

    def test_a_los_pocos_dias_es_la_misma(self):
        primera = self.falta(date(2026, 12, 1), date(2026, 12, 2)).lesion
        self.assertEqual(self.falta(date(2026, 12, 9), date(2026, 12, 9)).lesion, primera)
        self.assertEqual(Aviso.objects.filter(usuario=self.u_fisio).count(), 1)

    def test_la_abierta_a_mano_no_se_cierra(self):
        a_mano = Lesion.objects.create(jugador=self.carlos, origen=Lesion.Origen.A_MANO,
                                       fecha_inicio=date(2026, 11, 1))
        self.assertEqual(self.falta(date(2026, 12, 9), date(2026, 12, 9)).lesion, a_mano)


class TestsYMovilidadTests(Base):
    def setUp(self):
        super().setUp()
        self.como(self.u_fisio)

    def test_sesion_de_tests_con_vam(self):
        r = self.api.post("/api/fisico/sesiones/", {
            "jugador": self.carlos.id, "fecha": "2026-12-12", "mediciones": [
                {"prueba": "peso_muerto_hexagonal", "valor": 105},
                {"prueba": "agarre", "lado": "I", "valor": 41}, {"prueba": "agarre", "lado": "D", "valor": 48.5},
                {"prueba": "t_test", "valor": 9.84},
                {"prueba": "vam", "velocidad_inicial": 10, "tiempo": "10:31"},
                {"prueba": "peso", "valor": 73.2}, {"prueba": "altura", "valor": 185}]}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        d = r.json()
        self.assertEqual(d["valores"]["vam"]["-"]["valor"], 19.5)
        self.assertEqual(d["valores"]["agarre"]["D"]["valor"], 48.5)
        self.assertEqual(d["imc"], 21.4)
        r = self.api.post("/api/fisico/sesiones/", {"jugador": self.carlos.id, "fecha": "2026-12-12",
                                                    "mediciones": []}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_las_pruebas_de_la_hoja(self):
        """La hoja de Josep del 18/12/2026."""
        p = {x.codigo: x for x in PruebaFisica.objects.filter(activa=True)}
        self.assertEqual([c for c in p if p[c].bloque == "FUERZA"],
                         ["peso_muerto_hexagonal", "sentadilla_bulgara", "hip_thrust", "press_banca", "dominadas",
                          "lanzamiento_rotacional", "agarre", "rotacion_externa_hombro", "gemelo_una_pierna"])
        self.assertEqual((p["t_test"].bloque, p["t_test"].mejor), ("AGILIDAD", "MENOS"))
        self.assertEqual(p["vam"].ajustes["inicio"], 10)

    def test_ronda_en_varios_dias(self):
        """Día 1 peso y altura, día 2 fuerza: la fuerza usa el peso del día 1 y
        el IMC, la última altura. Un peso de hace más de 30 días ya no vale."""
        def sesion(fecha, *mediciones):
            r = self.api.post("/api/fisico/sesiones/", {"jugador": self.carlos.id, "fecha": fecha, "mediciones": [
                {"prueba": c, "valor": v} for c, v in mediciones]}, format="json")
            self.assertEqual(r.status_code, 201, r.content)

        sesion("2026-12-01", ("peso", 74.4), ("altura", 185))
        sesion("2026-12-02", ("hip_thrust", 100))
        sesion("2026-12-20", ("peso", 72.2))
        sesion("2027-02-15", ("hip_thrust", 110))
        s = self.api.get(f"/api/fisico/jugadores/{self.carlos.id}/").json()["sesiones"]
        self.assertEqual([x["peso_ref"] for x in s], [74.4, 74.4, 72.2, None])
        self.assertEqual([x["imc"] for x in s], [21.7, None, 21.1, None])

    def test_el_entrenador_no_mete_tests(self):
        self.como(self.u_ent)
        r = self.api.post("/api/fisico/sesiones/", {"jugador": self.carlos.id, "mediciones": []}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_valoracion_de_movilidad(self):
        r = self.api.post("/api/fisico/valoraciones/", {
            "jugador": self.carlos.id, "fecha": "2026-12-12",
            "marcas": {"sentadilla": {"no_paralelo": 2}, "zancada": {"valgo": {"I": 0, "D": 1}}}},
            format="json")
        self.assertEqual(r.status_code, 201, r.content)
        res = r.json()["resultado"]
        self.assertEqual(res["tests"]["sentadilla"]["nota"], 8.1)   # 3 de 16
        self.assertEqual(res["tests"]["zancada"]["D"], 8.8)        # 1,5 de 13 por la derecha
        r = self.api.post("/api/fisico/valoraciones/", {"jugador": self.carlos.id,
                                                        "marcas": {"sentadilla": {"inventado": 1}}},
                          format="json")
        self.assertEqual(r.status_code, 400)

    def test_la_ficha_del_jugador(self):
        self.api.post("/api/fisico/sesiones/", {"jugador": self.carlos.id, "fecha": "2026-12-12",
                                                "mediciones": [{"prueba": "cmj", "valor": 43.27}]}, format="json")
        r = self.api.get(f"/api/fisico/jugadores/{self.carlos.id}/")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["sesiones"][0]["valores"]["cmj"]["-"]["valor"], 43.27)
        lista = self.api.get("/api/fisico/jugadores/").json()
        self.assertIn("Carlos", [j["nombre"] for j in lista])
        self.assertNotIn("Tardío", [j["nombre"] for j in lista])


class CatalogoExcelTests(TestCase):
    def test_ida_y_vuelta_no_cambia_nada(self):
        import tempfile
        from pathlib import Path

        from .catalogo import (cargar, exportar_lesiones, exportar_movilidad, leer_lesiones, leer_movilidad,
                               modelos_actuales)
        antes = (ZonaLesion.objects.count(), EstructuraLesion.objects.filter(activa=True).count(),
                 PruebaFisica.objects.count())
        with tempfile.TemporaryDirectory() as d:
            exportar_lesiones(Path(d) / "l.xlsx")
            exportar_movilidad(Path(d) / "m.xlsx")
            datos = {**leer_lesiones(Path(d) / "l.xlsx"), **leer_movilidad(Path(d) / "m.xlsx")}
        r = cargar(modelos_actuales(), **datos)
        self.assertEqual((ZonaLesion.objects.count(), r["estructuras"], PruebaFisica.objects.count()), antes)
