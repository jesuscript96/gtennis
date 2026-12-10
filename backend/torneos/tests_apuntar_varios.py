"""10/12/2026 (feedback de Sergio): apuntar a varios jugadores de una vez desde
el calendario, el desplegable por grupos y los jugadores de baja."""
from datetime import date, timedelta

from django.test import TestCase
from rest_framework.test import APIClient

from academy.models import Aviso, Coach, Entrenador, Escuela, Jugador
from users.models import User

from . import mensual
from .models import CambioTorneo, Participante, Torneo


class ApuntarVariosTests(TestCase):
    def setUp(self):
        self.blas = Entrenador.objects.create(nombre="Blas", orden_grupo=2)
        self.alba = Entrenador.objects.create(nombre="Alba", orden_grupo=1)
        self.mario = Entrenador.objects.create(nombre="Mario")
        self.u_blas = User.objects.create_user(username="blas", password="x", role=User.Role.ENTRENADOR)
        self.blas.user = self.u_blas
        self.blas.save(update_fields=["user"])
        # Pablo (turquesa) lleva a Blas y Alba; Dani (amarillo), a Mario.
        self.u_pablo = User.objects.create_user(username="pablo", password="x", role=User.Role.COACH)
        Coach.objects.create(nombre="Pablo", user=self.u_pablo, color="turquesa").entrenadores.set(
            [self.blas, self.alba])
        self.u_dani = User.objects.create_user(username="dani", password="x", role=User.Role.COACH)
        Coach.objects.create(nombre="Dani", user=self.u_dani, color="amarillo").entrenadores.set([self.mario])
        self.u_dir = User.objects.create_user(username="dir", password="x", role=User.Role.SUPERADMIN)
        self.ana = Jugador.objects.create(nombre="Ana", entrenador_responsable=self.blas)
        self.bea = Jugador.objects.create(nombre="Bea", entrenador_responsable=self.alba)
        self.zoe = Jugador.objects.create(nombre="Zoe", entrenador_responsable=self.alba)
        self.leo = Jugador.objects.create(nombre="Leo", entrenador_responsable=self.mario)
        self.sin = Jugador.objects.create(nombre="Sinpe")
        hoy = date.today()
        self.baja = Jugador.objects.create(nombre="Lesio", entrenador_responsable=self.blas,
                                           fecha_baja=hoy - timedelta(days=10))
        tardes = Escuela.objects.create(nombre="Competición de tardes", solo_informes=True)
        self.tito = Jugador.objects.create(nombre="Tito", escuela=tardes, activo=False)
        self.t = Torneo.objects.create(nombre="ITF J30 Silla", fecha_inicio=hoy + timedelta(days=14),
                                       fecha_fin=hoy + timedelta(days=20))

    def api(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def lista(self, user, extra=""):
        # La base de pruebas ya trae jugadores de las migraciones de datos:
        # solo cuentan los de este test.
        mios = {"Ana", "Bea", "Zoe", "Leo", "Sinpe", "Lesio", "Tito", "Cami"}
        filas = self.api(user).get(f"/api/torneos-participantes/jugadores/?torneo={self.t.id}{extra}").data
        return [f for f in filas if f["nombre"] in mios]

    # ---------------------------------------------------------------- lista

    def test_su_grupo_primero_por_columnas_y_luego_los_demas(self):
        filas = self.lista(self.u_pablo)
        self.assertEqual([j["nombre"] for j in filas], ["Bea", "Zoe", "Ana", "Leo", "Sinpe"])
        self.assertEqual(filas[0]["grupo_nombre"], "Grupo turquesa · Pablo")
        self.assertEqual(filas[0]["columna"], "Alba")
        self.assertTrue(filas[0]["suyo"])
        self.assertEqual((filas[3]["grupo_nombre"], filas[3]["suyo"]), ("Grupo amarillo · Dani", False))
        self.assertEqual(filas[4]["grupo"], "sin-grupo")
        # Dani ve el suyo primero.
        self.assertEqual([j["nombre"] for j in self.lista(self.u_dani)], ["Leo", "Bea", "Zoe", "Ana", "Sinpe"])

    def test_alto_rendimiento_y_despues_competicion_de_tardes(self):
        # Dirección ve las dos secciones: primero Alto rendimiento (por grupos)
        # y después Competición de tardes; los de baja, al final.
        filas = self.lista(self.u_dir, "&con_baja=1")
        self.assertEqual([j["nombre"] for j in filas], ["Leo", "Bea", "Zoe", "Ana", "Sinpe", "Tito", "Lesio"])
        self.assertEqual([j["seccion"] for j in filas], ["ar"] * 5 + ["tardes", "baja"])
        self.assertEqual(filas[5]["seccion_nombre"], "Competición de tardes")
        self.assertEqual(filas[0]["seccion_nombre"], "Alto rendimiento")

    def test_los_de_baja_solo_si_se_piden_y_al_final(self):
        self.assertNotIn("Lesio", [j["nombre"] for j in self.lista(self.u_pablo)])
        filas = self.lista(self.u_pablo, "&con_baja=1")
        self.assertEqual(filas[-1]["nombre"], "Lesio")
        self.assertEqual((filas[-1]["grupo"], filas[-1]["de_baja"]), ("baja", True))
        # El entrenador ve los de baja de su columna.
        nombres = [j["nombre"] for j in self.lista(self.u_blas, "&con_baja=1")]
        self.assertEqual(nombres, ["Ana", "Lesio"])

    # -------------------------------------------------------------- apuntar

    def apuntar(self, user, jugadores, **extra):
        return self.api(user).post("/api/torneos-participantes/apuntar/",
                                   {"torneo": self.t.id, "jugadores": [j.id for j in jugadores], **extra},
                                   format="json")

    def test_head_coach_apunta_a_varios_de_una_vez(self):
        Participante.objects.create(torneo=self.t, jugador=self.ana, nombre="Ana")
        r = self.apuntar(self.u_pablo, [self.ana, self.bea, self.leo, self.baja])
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["apuntados"], 2)
        self.assertEqual(r.data["saltados"][0], "Ana: ya está apuntado")
        self.assertTrue(r.data["saltados"][1].startswith("Lesio: Lesio está dado de baja"))
        ps = Participante.objects.filter(torneo=self.t, nombre__in=["Bea", "Leo"])
        self.assertEqual({p.certeza for p in ps}, {Participante.Certeza.VALIDADO_COACH})
        self.assertEqual({p.apuntado_por_id for p in ps}, {self.u_pablo.id})
        # Un solo paso de Deshacer para todos.
        self.assertEqual(CambioTorneo.objects.filter(creado_por=self.u_pablo).count(), 1)
        r = self.api(self.u_pablo).post("/api/torneos-cambios/deshacer/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(list(Participante.objects.filter(torneo=self.t).values_list("nombre", flat=True)), ["Ana"])

    def test_entrenador_apunta_varios_y_avisa_una_vez(self):
        r = self.apuntar(self.u_blas, [self.ana, self.leo], detalle="Solo la previa")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["apuntados"], 1)
        self.assertIn("no está en tu columna", r.data["saltados"][0])
        p = Participante.objects.get(torneo=self.t, jugador=self.ana)
        self.assertEqual((p.certeza, p.detalle), (Participante.Certeza.PENDIENTE, "Solo la previa"))
        self.assertEqual(Aviso.objects.filter(usuario=self.u_pablo).count(), 1)

    def test_entrenador_dos_de_una_vez_un_solo_aviso(self):
        cami = Jugador.objects.create(nombre="Cami", entrenador_responsable=self.blas)
        r = self.apuntar(self.u_blas, [self.ana, cami])
        self.assertEqual(r.data["apuntados"], 2)
        avisos = Aviso.objects.filter(usuario=self.u_pablo)
        self.assertEqual(avisos.count(), 1)
        self.assertIn("2 jugadores", avisos.get().titulo)

    def test_el_de_baja_se_apunta_si_se_pide_y_le_llega_el_correo(self):
        r = self.apuntar(self.u_pablo, [self.baja], con_baja=True)
        self.assertEqual(r.data["apuntados"], 1, r.data)
        p = Participante.objects.get(jugador=self.baja)
        self.assertTrue(p.aunque_de_baja)
        mes = date.today().replace(day=1)
        self.assertIn(self.baja, mensual.jugadores_con_torneos(mes))

    def test_el_de_baja_apuntado_sin_pedirlo_no_recibe_el_correo(self):
        # Apuntado de antes de irse: no le llega el correo del día 1.
        Participante.objects.create(torneo=self.t, jugador=self.baja, nombre="Lesio")
        mes = date.today().replace(day=1)
        self.assertNotIn(self.baja, mensual.jugadores_con_torneos(mes))

    def test_uno_a_uno_tambien_con_la_casilla_de_baja(self):
        c = self.api(self.u_dir)
        r = c.post("/api/torneos-participantes/", {"torneo": self.t.id, "jugador": self.baja.id}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Ver también los de baja", str(r.data))
        r = c.post("/api/torneos-participantes/", {"torneo": self.t.id, "jugador": self.baja.id, "con_baja": True},
                   format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertTrue(r.data["aunque_de_baja"])

    def test_el_coordinador_de_tardes_no_cambia(self):
        # Los de tardes no salen a los head coaches.
        self.assertNotIn("Tito", [j["nombre"] for j in self.lista(self.u_pablo)])
        r = self.apuntar(self.u_pablo, [self.tito])
        self.assertEqual(r.data["apuntados"], 0)


class QuitarTests(TestCase):
    """10/12/2026 (Sergio): «eliminarlos, estén o no validados», y que puedan
    los entrenadores, los head coaches y dirección. Desde el calendario, una ×
    en cada nombre."""

    # Los mismos datos que arriba, sin repetir sus tests.
    setUp = ApuntarVariosTests.setUp
    api = ApuntarVariosTests.api

    def quitar(self, user, p):
        return self.api(user).delete(f"/api/torneos-participantes/{p.id}/")

    def inscrito(self, jugador, certeza=Participante.Certeza.CONFIRMADO, por=None):
        return Participante.objects.create(torneo=self.t, jugador=jugador, nombre=jugador.nombre,
                                           certeza=certeza, apuntado_por=por)

    def test_validados_o_no_cada_uno_lo_suyo(self):
        for certeza in (Participante.Certeza.PENDIENTE, Participante.Certeza.VALIDADO_COACH,
                        Participante.Certeza.CONFIRMADO):
            # Entrenador: los de su columna.
            self.assertEqual(self.quitar(self.u_blas, self.inscrito(self.ana, certeza)).status_code, 204)
            # Head coach: cualquiera que pueda apuntar (también de otro grupo).
            self.assertEqual(self.quitar(self.u_pablo, self.inscrito(self.leo, certeza)).status_code, 204)
            # Dirección: todos, también los de tardes.
            self.assertEqual(self.quitar(self.u_dir, self.inscrito(self.tito, certeza)).status_code, 204)
        self.assertFalse(Participante.objects.filter(torneo=self.t).exists())

    def test_lo_que_no_le_toca_no(self):
        leo = self.inscrito(self.leo)
        self.assertEqual(self.quitar(self.u_blas, leo).status_code, 403)
        tito = self.inscrito(self.tito)
        self.assertEqual(self.quitar(self.u_pablo, tito).status_code, 403)
        # Un nombre sin ficha: head coaches y dirección.
        suelto = Participante.objects.create(torneo=self.t, nombre="Fulano")
        self.assertEqual(self.quitar(self.u_blas, suelto).status_code, 403)
        self.assertEqual(self.quitar(self.u_dani, suelto).status_code, 204)
        self.assertEqual(Participante.objects.filter(torneo=self.t).count(), 2)

    def test_de_baja_y_lo_que_apunto_el(self):
        self.assertEqual(self.quitar(self.u_blas, self.inscrito(self.baja)).status_code, 204)
        # Lo que apuntó él, aunque ya no sea de su columna.
        p = self.inscrito(self.leo, por=self.u_blas)
        self.assertEqual(self.quitar(self.u_blas, p).status_code, 204)

    def test_el_calendario_dice_a_quien_puede_quitar(self):
        self.inscrito(self.ana)
        self.inscrito(self.leo)
        self.inscrito(self.tito)
        lunes = self.t.fecha_inicio - timedelta(days=self.t.fecha_inicio.weekday())

        def puede(user):
            r = self.api(user).get(f"/api/torneos/?desde={lunes}&hasta={self.t.fecha_fin}")
            filas = r.data["results"] if isinstance(r.data, dict) else r.data
            t = next(x for x in filas if x["id"] == self.t.id)
            return {j["nombre"]: j["puede_quitar"] for j in t["jugadores"]}

        self.assertEqual(puede(self.u_blas), {"Ana": True, "Leo": False, "Tito": False})
        self.assertEqual(puede(self.u_pablo), {"Ana": True, "Leo": True, "Tito": False})
        self.assertEqual(puede(self.u_dir), {"Ana": True, "Leo": True, "Tito": True})
        # La ficha del torneo también.
        filas = self.api(self.u_blas).get(f"/api/torneos/{self.t.id}/").data["participantes"]
        self.assertEqual({p["nombre"]: p["puede_quitar"] for p in filas}, {"Ana": True, "Leo": False, "Tito": False})

