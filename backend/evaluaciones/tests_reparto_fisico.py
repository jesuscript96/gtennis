"""Reparto de la parte física (19/11/2026): Josep Mari decide quién hace la
física de cada jugador — en Alto rendimiento, él o Alex Ante; en Competición
de tardes, él o Santiago Pico."""
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from academy.models import Aviso, Escuela, Jugador
from users.models import Funcion, User

from . import recordatorios
from .models import AsignacionFisica, Evaluacion, FisicoExterno, Informe, MiembroTardes


class Base(TestCase):
    def setUp(self):
        self.ct = Escuela.objects.create(nombre="Competición de tardes", solo_informes=True)
        self.ar = Escuela.objects.create(nombre="Alto Rendimiento X")
        self.hoy = timezone.localdate()
        self.nino = Jugador.objects.create(nombre="Asier", escuela=self.ct, activo=False,
                                           fecha_alta=self.hoy - timedelta(days=3))
        self.ana = Jugador.objects.create(nombre="Ana", escuela=self.ar)
        mk = lambda n, r=User.Role.PREPARADOR: User.objects.create_user(username=n, password="x", role=r)  # noqa: E731
        self.josep, self.alex, self.santi, self.diego = (
            mk("josep.mari"), mk("alex.ante"), mk("santiago.pico"), mk("diego.dominguez"))
        self.ivan = mk("ivan", User.Role.SUPERADMIN)
        self.alberto = mk("alberto.sanz", User.Role.ENTRENADOR)
        Funcion.objects.create(usuario=self.alberto, codigo="COORDINA_TARDES")
        Funcion.objects.create(usuario=self.josep, codigo="COORDINA_FISICO")
        for u in (self.josep, self.alex):
            Funcion.objects.create(usuario=u, codigo="FISICO_AR")
        for u in (self.josep, self.santi):
            MiembroTardes.objects.create(usuario=u, funcion="FISICO")

    def api(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def asignar(self, quien, jugadores, evaluador):
        return self.api(quien).post("/api/evaluaciones-fisicas/asignar/",
                                    {"jugadores": [j.id for j in jugadores],
                                     "evaluador": evaluador.id if evaluador else None}, format="json")


class RepartoFisicoTests(Base):
    def test_reparto_por_escuela(self):
        r = self.api(self.josep).get("/api/evaluaciones-fisicas/reparto/")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.data["puede_asignar"])
        nombres = lambda c: sorted(u["nombre"] for u in r.data["evaluadores"][c])  # noqa: E731
        self.assertEqual(nombres("tardes"), ["josep.mari", "santiago.pico"])
        self.assertEqual(nombres("alto_rendimiento"), ["alex.ante", "josep.mari"])
        circuito = {j["nombre"]: j["circuito"] for j in r.data["jugadores"]}
        self.assertEqual((circuito["Asier"], circuito["Ana"]), ("tardes", "alto_rendimiento"))
        self.assertTrue(all(j["evaluador"] is None for j in r.data["jugadores"]))

    def test_josep_asigna_y_avisa(self):
        r = self.asignar(self.josep, [self.ana], self.alex)
        self.assertEqual(r.status_code, 200, r.data)
        fila = next(j for j in r.data["jugadores"] if j["id"] == self.ana.id)
        self.assertEqual(fila["evaluador"]["id"], self.alex.id)
        a = Aviso.objects.get(usuario=self.alex)
        self.assertIn("evaluación física", a.titulo)
        self.assertIn("Ana", a.mensaje)
        # Tardes, a Santiago; quitarlo lo deja sin asignar; uno mismo no se avisa.
        self.assertEqual(self.asignar(self.josep, [self.nino], self.santi).status_code, 200)
        self.assertEqual(AsignacionFisica.objects.get(jugador=self.nino).evaluador, self.santi)
        self.asignar(self.josep, [self.nino], None)
        self.assertFalse(AsignacionFisica.objects.filter(jugador=self.nino).exists())
        self.asignar(self.josep, [self.nino, self.ana], self.josep)
        self.assertEqual(AsignacionFisica.objects.filter(evaluador=self.josep).count(), 2)
        self.assertFalse(Aviso.objects.filter(usuario=self.josep).exists())

    def test_cada_escuela_con_su_equipo(self):
        r = self.asignar(self.josep, [self.ana], self.santi)
        self.assertEqual(r.status_code, 400)
        self.assertIn("Alto rendimiento", r.data["detail"])
        r = self.asignar(self.josep, [self.nino], self.alex)
        self.assertEqual(r.status_code, 400)
        self.assertIn("Competición de tardes", r.data["detail"])
        # Mezclando escuelas, solo vale quien está en las dos.
        self.assertEqual(self.asignar(self.josep, [self.nino, self.ana], self.alex).status_code, 400)
        self.assertFalse(AsignacionFisica.objects.exists())
        # Diego no está ya en el equipo de tardes de este ejemplo.
        self.assertEqual(self.asignar(self.josep, [self.nino], self.diego).status_code, 400)

    def test_quien_reparte(self):
        for u in (self.alex, self.santi, self.alberto):
            self.assertEqual(self.asignar(u, [self.ana], self.alex).status_code, 403, u.username)
        self.assertFalse(self.api(self.alex).get("/api/evaluaciones-fisicas/reparto/").data["puede_asignar"])
        # Dirección también reparte.
        self.assertEqual(self.asignar(self.ivan, [self.ana], self.alex).status_code, 200)
        # Los nuevos hacen física (y entran a verla); un entrenador, no.
        for u in (self.alex, self.santi):
            self.assertEqual(self.api(u).get("/api/evaluaciones-fisicas/reparto/").status_code, 200)
            self.assertTrue(self.api(u).get("/api/auth/me/").data["evalua_fisico"])
        self.assertEqual(self.api(self.alberto).get("/api/evaluaciones-fisicas/reparto/").status_code, 403)
        self.assertTrue(self.api(self.josep).get("/api/auth/me/").data["coordina_fisico"])
        self.assertFalse(self.api(self.alex).get("/api/auth/me/").data["coordina_fisico"])

    def test_alto_rendimiento_sin_nadie_marcado(self):
        """Sin nadie con «Evalúa física de Alto rendimiento», se elige entre los preparadores."""
        Funcion.objects.filter(codigo="FISICO_AR").delete()
        r = self.api(self.josep).get("/api/evaluaciones-fisicas/reparto/")
        self.assertEqual(len(r.data["evaluadores"]["alto_rendimiento"]), 4)

    def test_en_el_panel_de_informes(self):
        self.asignar(self.josep, [self.nino], self.santi)
        p = self.api(self.alberto).get("/api/informes/panel/").data
        self.assertEqual(p["jugadores"][0]["preparador"]["id"], self.santi.id)
        self.assertFalse(p["puede_asignar_fisico"])
        self.assertTrue(self.api(self.josep).get("/api/informes/panel/").data["puede_asignar_fisico"])
        self.assertEqual(sorted(u["id"] for u in p["preparadores"]), sorted([self.josep.id, self.santi.id]))

    def test_recordatorio_de_tardes_al_asignado(self):
        self.asignar(self.josep, [self.nino], self.santi)
        Aviso.objects.all().delete()
        self.assertEqual(recordatorios.revisar(self.hoy + timedelta(days=7)), 1)
        self.assertTrue(Aviso.objects.filter(usuario=self.santi, titulo__contains="primer informe").exists())
        self.assertFalse(Aviso.objects.filter(usuario=self.josep).exists())

    def test_recordatorio_de_alto_rendimiento_al_asignado(self):
        validado = timezone.now() - timedelta(days=76)
        ev = Evaluacion.objects.create(jugador=self.ana, evaluador=self.ivan, estado="TERMINADA")
        Informe.objects.create(jugador=self.ana, tenis=ev, estado="VALIDADO", validado_en=validado)
        self.asignar(self.josep, [self.ana], self.alex)
        Aviso.objects.all().delete()
        self.assertEqual(recordatorios.revisar(self.hoy), 1)
        a = Aviso.objects.get(usuario=self.alex, titulo__contains="pronto")
        self.assertIn("Evaluaciones físicas", a.mensaje)
        self.assertFalse(Aviso.objects.filter(usuario=self.josep).exists())

    def test_funciones_en_personas(self):
        datos = self.api(self.ivan).get("/api/auth/personal/").data
        por_codigo = {f["codigo"]: f for f in datos["funciones"]}
        self.assertFalse(por_codigo["COORDINA_FISICO"]["equipo"])
        self.assertTrue(por_codigo["FISICO_AR"]["equipo"])
        self.assertTrue(por_codigo["TARDES_FISICO"]["equipo"])
        # Dirección no está en el equipo de Alto rendimiento sin marcarla.
        r = self.api(self.ivan).get("/api/evaluaciones-fisicas/reparto/")
        self.assertNotIn(self.ivan.id, [u["id"] for u in r.data["evaluadores"]["alto_rendimiento"]])


class ExternosTests(Base):
    """Los que hacen la física por su cuenta (18/12/2026): los marca Josep y
    dejan de salir como pendientes."""

    def externo(self, quien, *jugadores):
        return self.api(quien).post("/api/evaluaciones-fisicas/asignar/",
                                    {"jugadores": [j.id for j in jugadores], "externo": True}, format="json")

    def test_josep_lo_marca_y_lo_quita(self):
        self.asignar(self.josep, [self.ana], self.alex)
        r = self.externo(self.josep, self.ana)
        self.assertEqual(r.status_code, 200, r.data)
        fila = next(j for j in r.data["jugadores"] if j["id"] == self.ana.id)
        self.assertEqual((fila["externo"], fila["evaluador"]), (True, None))
        self.assertEqual(FisicoExterno.objects.get().puesto_por, self.josep)
        # Al darle preparador (o dejarlo sin asignar) deja de ser externo.
        self.asignar(self.josep, [self.ana], self.alex)
        self.assertFalse(FisicoExterno.objects.exists())

    def test_solo_quien_reparte(self):
        self.assertEqual(self.externo(self.alex, self.ana).status_code, 403)
        self.assertEqual(self.externo(self.ivan, self.ana).status_code, 200)

    def test_no_sale_donde_se_pide_la_fisica(self):
        self.externo(self.josep, self.ana, self.nino)
        ids = [j["id"] for j in self.api(self.josep).get("/api/evaluaciones-fisicas/jugadores/").data]
        self.assertNotIn(self.ana.id, ids)
        p = self.api(self.ivan).get("/api/informes/panel/").data
        self.assertEqual({j["id"] for j in p["jugadores"] + p["jugadores_ar"] if j["externo"]},
                         {self.ana.id, self.nino.id})
        resumen = str(self.api(self.ivan).get("/api/informes/resumen/").data)
        self.assertEqual(resumen.count("'externo': True"), 2)
        lista = self.api(self.josep).get("/api/fisico/jugadores/").json()
        self.assertEqual([j["externo"] for j in lista if j["id"] == self.ana.id], [True])

    def test_sin_recordatorio_a_los_preparadores(self):
        self.externo(self.josep, self.nino)
        Aviso.objects.all().delete()
        recordatorios.revisar(self.hoy + timedelta(days=7))
        self.assertFalse(Aviso.objects.filter(usuario__in=[self.josep, self.santi]).exists())
        self.assertTrue(Aviso.objects.filter(usuario=self.alberto).exists())   # el tenis sigue


class VeCuadranteTests(Base):
    """Josep Mari y Alex Ante miran el cuadrante sin tocarlo (18/12/2026)."""

    def migracion(self):
        from importlib import import_module
        return import_module("users.migrations.0011_vista_del_cuadrante_y_fisio")

    def test_solo_mirar(self):
        from django.apps import apps
        self.migracion().aplicar(apps, None)
        for u, ve in ((self.josep, True), (self.alex, True), (self.santi, False), (self.ivan, True)):
            u = User.objects.get(pk=u.pk)
            yo = self.api(u).get("/api/auth/me/").data
            self.assertEqual(yo["ve_cuadrante"], ve, u.username)
            self.assertEqual(yo["toca_cuadrante"], u.username == "ivan")
        self.assertEqual(self.api(self.josep).get("/api/semanas/").status_code, 200)
        self.assertEqual(self.api(self.josep).post("/api/semanas/", {"fecha_inicio": "2026-12-21"}).status_code, 403)

    def test_crea_al_fisio_una_vez_y_se_deshace(self):
        from django.apps import apps
        m = self.migracion()
        m.aplicar(apps, None)
        m.aplicar(apps, None)
        fisio = User.objects.get(username="jose.morera")
        self.assertEqual((fisio.role, fisio.perfil), ("FISIO", "fisio"))
        m.deshacer(apps, None)
        self.assertFalse(User.objects.filter(username="jose.morera").exists())
        self.assertFalse(Funcion.objects.filter(codigo="VE_CUADRANTE").exists())
