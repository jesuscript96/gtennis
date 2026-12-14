"""Validar el torneo, aparte de confirmar a cada jugador (14/12/2026): el que
da de alta un head coach queda por validar y lo valida cualquier head coach o
dirección; a la familia le sale confirmado solo con el jugador confirmado y el
torneo validado."""
from datetime import date, timedelta
from importlib import import_module

from django.apps import apps as django_apps
from django.test import TestCase
from rest_framework.test import APIClient

from academy.models import Coach, Entrenador, Jugador
from users.models import ArchivoMigracion, User

from . import por_jugador
from .models import CambioTorneo, Participante, Torneo

E = Torneo.Estado


class ValidarTorneoTests(TestCase):
    def setUp(self):
        self.blas = Entrenador.objects.create(nombre="Blas")
        self.mario = Entrenador.objects.create(nombre="Mario")
        self.ana = Jugador.objects.create(nombre="Ana", entrenador_responsable=self.blas)
        self.u_blas = User.objects.create_user(username="blas", password="x", role=User.Role.ENTRENADOR)
        self.blas.user = self.u_blas
        self.blas.save(update_fields=["user"])
        self.u_pablo = User.objects.create_user(username="pablo", password="x", role=User.Role.COACH)
        Coach.objects.create(nombre="Pablo", user=self.u_pablo, color="turquesa").entrenadores.set([self.blas])
        self.u_santi = User.objects.create_user(username="santi", password="x", role=User.Role.COACH)
        Coach.objects.create(nombre="Santi", user=self.u_santi, color="naranja").entrenadores.set([self.mario])
        self.u_dir = User.objects.create_user(username="dir", password="x", role=User.Role.SUPERADMIN)
        self.hoy = date.today()

    def api(self, u):
        c = APIClient()
        c.force_authenticate(u)
        return c

    def alta(self, u, nombre="ITF J30 Silla", **extra):
        return self.api(u).post("/api/torneos/", {
            "nombre": nombre, "fecha_inicio": str(self.hoy + timedelta(days=14)),
            "fecha_fin": str(self.hoy + timedelta(days=20)), **extra}, format="json")

    def test_el_del_head_coach_queda_por_validar_y_el_de_direccion_validado(self):
        r = self.alta(self.u_pablo, estado="VALIDADO")
        self.assertEqual(r.status_code, 201, r.data)
        t = Torneo.objects.get(pk=r.data["id"])
        self.assertEqual((t.estado, t.validado_por), (E.POR_VALIDAR, None))
        r = self.alta(self.u_dir, "W15 Villena")
        t = Torneo.objects.get(pk=r.data["id"])
        self.assertEqual((t.estado, t.validado_por), (E.VALIDADO, self.u_dir))

    def test_lo_valida_cualquier_head_coach_aunque_no_lo_creara(self):
        tid = self.alta(self.u_pablo).data["id"]
        r = self.api(self.u_blas).post("/api/torneos/validar/", {"ids": [tid]}, format="json")
        self.assertEqual(r.status_code, 403)
        r = self.api(self.u_santi).post("/api/torneos/validar/", {"ids": [tid]}, format="json")
        self.assertEqual((r.status_code, r.data["validados"], r.data["saltados"]), (200, 1, []))
        t = Torneo.objects.get(pk=tid)
        self.assertEqual((t.estado, t.validado_por), (E.VALIDADO, self.u_santi))
        detalle = self.api(self.u_blas).get(f"/api/torneos/{tid}/").data
        self.assertEqual((detalle["estado"], detalle["validado_por_nombre"]), ("VALIDADO", "santi"))
        r = self.api(self.u_pablo).post("/api/torneos/validar/", {"ids": [tid]}, format="json")
        self.assertEqual((r.data["validados"], r.data["saltados"]), (0, ["ITF J30 Silla: ya estaba validado"]))
        # Se deshace.
        self.assertEqual(self.api(self.u_santi).post("/api/torneos-cambios/deshacer/", {}, format="json")
                         .status_code, 200)
        t.refresh_from_db()
        self.assertEqual((t.estado, t.validado_por), (E.POR_VALIDAR, None))

    def test_validar_varios_de_una_vez_y_desde_el_formulario(self):
        a = self.alta(self.u_pablo).data["id"]
        b = self.alta(self.u_pablo, "ITF J30 Valencia").data["id"]
        r = self.api(self.u_dir).post("/api/torneos/validar/", {"ids": [a, b]}, format="json")
        self.assertEqual(r.data["validados"], 2)
        self.assertEqual(CambioTorneo.objects.filter(creado_por=self.u_dir).first().descripcion, "Validar 2 torneos")
        c = self.alta(self.u_santi, "Copa").data["id"]
        r = self.api(self.u_pablo).patch(f"/api/torneos/{c}/", {"estado": "VALIDADO"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        t = Torneo.objects.get(pk=c)
        self.assertEqual((t.estado, t.validado_por), (E.VALIDADO, self.u_pablo))
        self.api(self.u_pablo).patch(f"/api/torneos/{c}/", {"estado": "POR_VALIDAR"}, format="json")
        t.refresh_from_db()
        self.assertEqual((t.estado, t.validado_por), (E.POR_VALIDAR, None))

    def test_validar_el_torneo_no_toca_a_los_jugadores_y_al_reves(self):
        tid = self.alta(self.u_pablo).data["id"]
        pid = self.api(self.u_pablo).post("/api/torneos-participantes/",
                                          {"torneo": tid, "jugador": self.ana.id}, format="json").data["id"]
        self.assertEqual(Participante.objects.get(pk=pid).certeza, "VALIDADO_COACH")
        self.api(self.u_santi).post("/api/torneos/validar/", {"ids": [tid]}, format="json")
        self.assertEqual(Participante.objects.get(pk=pid).certeza, "VALIDADO_COACH")
        [f] = por_jugador.torneos_de(self.ana)
        self.assertEqual((f["confirmado"], f["espera"], f["torneo_por_validar"]), (False, "confirmar", False))
        # Y confirmar al jugador no valida el torneo.
        otro = self.alta(self.u_pablo, "ITF J30 Valencia").data["id"]
        p2 = self.api(self.u_pablo).post("/api/torneos-participantes/",
                                         {"torneo": otro, "jugador": self.ana.id}, format="json").data["id"]
        self.api(self.u_pablo).post("/api/torneos-participantes/validar/", {"ids": [p2]}, format="json")
        self.assertEqual((Participante.objects.get(pk=p2).certeza, Torneo.objects.get(pk=otro).estado),
                         ("CONFIRMADO", E.POR_VALIDAR))

    def test_para_la_familia_confirmado_solo_con_las_dos_cosas(self):
        tid = self.alta(self.u_pablo).data["id"]
        pid = self.api(self.u_pablo).post("/api/torneos-participantes/",
                                          {"torneo": tid, "jugador": self.ana.id}, format="json").data["id"]
        self.api(self.u_pablo).post("/api/torneos-participantes/validar/", {"ids": [pid]}, format="json")
        [f] = por_jugador.torneos_de(self.ana)
        self.assertEqual((f["confirmado"], f["espera"], f["torneo_por_validar"]), (False, "torneo", True))
        self.assertEqual(por_jugador.resumen([f])["por_confirmar"], 1)
        res = self.api(self.u_santi).get("/api/torneos/resumen/").data
        self.assertEqual([(x["id"], x["n_jugadores"]) for x in res["por_validar"]], [(tid, 1)])
        self.api(self.u_santi).post("/api/torneos/validar/", {"ids": [tid]}, format="json")
        [f] = por_jugador.torneos_de(self.ana)
        self.assertEqual((f["confirmado"], f["espera"]), (True, None))
        self.assertEqual(self.api(self.u_santi).get("/api/torneos/resumen/").data["por_validar"], [])


class MigracionValidarTorneoTests(TestCase):
    """0019: los que no han empezado pasan a «por validar»; los jugadores no se
    tocan. Deshacerla lo deja como estaba."""

    def test_aplica_y_deshace(self):
        hoy = date.today()
        futuro = Torneo.objects.create(nombre="Futuro", fecha_inicio=hoy + timedelta(days=5),
                                       fecha_fin=hoy + timedelta(days=9))
        Torneo.objects.create(nombre="Previa ya", fecha_inicio=hoy + timedelta(days=2),
                              fecha_fin=hoy + timedelta(days=6), qualy_inicio=hoy, qualy_fin=hoy + timedelta(days=1))
        Torneo.objects.create(nombre="En juego", fecha_inicio=hoy - timedelta(days=1), fecha_fin=hoy + timedelta(days=3))
        Torneo.objects.create(nombre="Cancelado", fecha_inicio=hoy + timedelta(days=5),
                              fecha_fin=hoy + timedelta(days=9), estado=E.CANCELADO)
        p = Participante.objects.create(torneo=futuro, nombre="Ana", certeza="VALIDADO_COACH")
        m = import_module("torneos.migrations.0019_validar_el_torneo")
        m.aplicar(django_apps, None)
        self.assertEqual(dict(Torneo.objects.values_list("nombre", "estado")),
                         {"Futuro": "POR_VALIDAR", "Previa ya": "VALIDADO", "En juego": "VALIDADO",
                          "Cancelado": "CANCELADO"})
        self.assertEqual(Participante.objects.get(pk=p.pk).certeza, "VALIDADO_COACH")
        m.deshacer(django_apps, None)
        self.assertEqual(Torneo.objects.get(pk=futuro.pk).estado, "VALIDADO")
        self.assertFalse(ArchivoMigracion.objects.filter(migracion=m.NOMBRE).exists())
