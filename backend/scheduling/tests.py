"""Retoques a mano del cuadrante. Run: python manage.py test scheduling"""
from datetime import date, time, timedelta

from django.test import TestCase
from rest_framework.test import APIClient

from academy.models import Entrenador, Jugador, Pista, Sede, Turno
from scheduling.models import Asignacion, DisponibilidadEntrenador, Semana
from users.models import User

LUNES = date(2026, 9, 14)


class AbrirPistaVaciaTests(TestCase):
    """Una pista vacía se abre trayendo gente del banquillo o de otra pista, y
    después se le pone entrenador."""

    def setUp(self):
        self.api = APIClient()
        self.api.force_authenticate(User.objects.create_user(
            username="direccion", password="x", role=User.Role.SUPERADMIN))
        Sede.objects.update(activa=False)
        self.sede = Sede.objects.create(
            nombre="Prueba", densidad_default=2, densidad_max=2, activa=True)
        self.p1, self.p2 = [
            Pista.objects.create(sede=self.sede, numero=n, superficie="TIERRA")
            for n in (1, 2)
        ]
        self.m1, _ = Turno.objects.get_or_create(
            codigo="M1", defaults={"nombre": "M1", "bloque": Turno.Bloque.MANANA,
                                   "hora_inicio": time(8, 30), "hora_fin": time(10, 0), "orden": 1})
        self.t1, _ = Turno.objects.get_or_create(
            codigo="T1", defaults={"nombre": "T1", "bloque": Turno.Bloque.TARDE,
                                   "hora_inicio": time(14, 15), "hora_fin": time(15, 30), "orden": 4})
        self.semana, _ = Semana.objects.get_or_create(fecha_inicio=LUNES)
        self.coach = Entrenador.objects.create(nombre="Blas")
        self.otro_coach = Entrenador.objects.create(nombre="Nacho")
        self.a, self.b = [Jugador.objects.create(nombre=n) for n in ("Ana", "Bruno")]
        self.asig = Asignacion.objects.create(
            semana=self.semana, dia=0, turno=self.m1, pista=self.p1,
            jugador=self.a, entrenador=self.coach)

    def _mover(self, **extra):
        cuerpo = {"asignacion": self.asig.id, "dia": 0, "turno": self.m1.id,
                  "pista": self.p2.id, **extra}
        return self.api.post("/api/asignaciones/mover/", cuerpo, format="json")

    def test_abre_la_pista_vacia_y_la_deja_sin_entrenador(self):
        r = self._mover()
        self.assertEqual(r.status_code, 200)
        self.asig.refresh_from_db()
        self.assertEqual(self.asig.pista, self.p2)
        self.assertIsNone(self.asig.entrenador)
        self.assertTrue(self.asig.manual)

    def test_quien_llega_entrena_con_el_entrenador_de_esa_pista(self):
        Asignacion.objects.create(
            semana=self.semana, dia=0, turno=self.m1, pista=self.p2,
            jugador=self.b, entrenador=self.otro_coach)
        self._mover()
        self.asig.refresh_from_db()
        self.assertEqual(self.asig.entrenador, self.otro_coach)

    def test_no_entra_en_una_pista_llena(self):
        for j in (self.b, Jugador.objects.create(nombre="Cira")):
            Asignacion.objects.create(semana=self.semana, dia=0, turno=self.m1,
                                      pista=self.p2, jugador=j)
        r = self._mover()
        self.assertEqual(r.status_code, 409)
        self.assertIn("llena", r.json()["error"])

    def test_no_se_puede_llevar_al_miercoles_por_la_tarde(self):
        r = self._mover(dia=2, turno=self.t1.id)
        self.assertEqual(r.status_code, 400)

    def test_no_se_duplica_en_la_misma_franja(self):
        otra = Asignacion.objects.create(
            semana=self.semana, dia=0, turno=self.t1, pista=self.p1, jugador=self.a)
        r = self.api.post("/api/asignaciones/mover/", {
            "asignacion": otra.id, "dia": 0, "turno": self.m1.id, "pista": self.p2.id,
        }, format="json")
        self.assertEqual(r.status_code, 409)

    def test_el_entrenador_necesita_jugadores_en_la_pista(self):
        r = self.api.post("/api/asignaciones/set_coach/", {
            "semana": self.semana.id, "dia": 0, "turno": self.m1.id,
            "pista": self.p2.id, "entrenador_id": self.coach.id,
        }, format="json")
        self.assertEqual(r.status_code, 409)
        self.assertIn("vacía", r.json()["error"])

    def test_del_banquillo_a_una_pista_con_gente_hereda_el_entrenador(self):
        r = self.api.post("/api/asignaciones/manual_assign/", {
            "jugador_id": self.b.id, "semana": self.semana.id, "dia": 0,
            "turno": self.m1.id, "pista": self.p1.id,
        }, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(Asignacion.objects.get(pk=r.json()["id"]).entrenador, self.coach)


class EntrenadoresPorFranjaTests(AbrirPistaVaciaTests):
    """A la derecha del cuadrante salen todos los entrenadores con su estado en
    cada franja, para poder forzar a quien haga falta."""

    def _panel(self):
        r = self.api.get(f"/api/semanas/{self.semana.id}/panel/?dia=0")
        self.assertEqual(r.status_code, 200)
        return {e["nombre"]: e for e in r.json()["entrenadores"]}

    def test_dice_donde_esta_y_donde_queda_libre(self):
        blas = self._panel()["Blas"]
        self.assertEqual(blas["franjas"][str(self.m1.id)]["pistas"], ["Prueba 1"])
        self.assertFalse(blas["franjas"][str(self.m1.id)]["libre"])
        self.assertTrue(blas["franjas"][str(self.t1.id)]["libre"])

    def test_el_ocupado_sigue_saliendo_para_poder_forzarlo(self):
        self.assertIn("Blas", self._panel())

    def test_el_declarado_no_disponible_sale_con_su_motivo(self):
        # 10/11/2026: lo que un entrenador no puede está en su calendario
        # (VacacionesEntrenador); el parte semanal antiguo ya no cuenta.
        from academy.models import VacacionesEntrenador

        DisponibilidadEntrenador.objects.create(
            semana=self.semana, entrenador=self.coach, dia=0, estado="AUSENTE")
        VacacionesEntrenador.objects.create(
            entrenador=self.otro_coach, fecha_inicio=LUNES, fecha_fin=LUNES, motivo="Torneo")
        panel = self._panel()
        nacho = panel["Nacho"]
        self.assertFalse(nacho["franjas"][str(self.m1.id)]["libre"])
        self.assertEqual(nacho["franjas"][str(self.m1.id)]["motivo"], "no está: torneo")
        # Blas solo tiene el parte antiguo: sigue libre donde no tiene pista.
        self.assertTrue(panel["Blas"]["franjas"][str(self.t1.id)]["libre"])

    def _poner(self, pista, coach, **extra):
        return self.api.post("/api/asignaciones/set_coach/", {
            "semana": self.semana.id, "dia": 0, "turno": self.m1.id,
            "pista": pista.id, "entrenador_id": coach.id, **extra,
        }, format="json")

    def _entrenador_en(self, pista, turno=None):
        return Asignacion.objects.filter(
            semana=self.semana, dia=0, turno=turno or self.m1, pista=pista,
        ).first().entrenador

    def _cambios(self):
        from scheduling.models import CambioSemana
        return list(CambioSemana.objects.filter(
            semana=self.semana).values_list("descripcion", flat=True))

    def test_al_que_ya_esta_en_otra_pista_no_se_le_pone_en_las_dos(self):
        # 18/12/2026: Víctor se quedó en la P1 y la P8 de M2.
        Asignacion.objects.create(semana=self.semana, dia=0, turno=self.m1,
                                  pista=self.p2, jugador=self.b, entrenador=self.otro_coach)
        r = self._poner(self.p2, self.coach)
        self.assertEqual(r.status_code, 409)
        self.assertTrue(r.json()["pregunta_traslado"])
        self.assertEqual(r.json()["error"], "Blas ya está en la pista 1 (Prueba) en M1.")
        self.assertEqual(r.json()["consecuencia"],
                         "la pista 1 (Prueba) se queda sin entrenador en M1.")
        # No se ha tocado nada, ni queda un paso vacío en Deshacer.
        self.assertEqual(self._entrenador_en(self.p1), self.coach)
        self.assertEqual(self._entrenador_en(self.p2), self.otro_coach)
        self.assertEqual(self._cambios(), [])

    def test_si_se_acepta_se_le_traslada_y_se_puede_deshacer(self):
        Asignacion.objects.create(semana=self.semana, dia=0, turno=self.m1,
                                  pista=self.p2, jugador=self.b, entrenador=self.otro_coach)
        r = self._poner(self.p2, self.coach, trasladar=True)
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(self._entrenador_en(self.p1))
        self.assertEqual(self._entrenador_en(self.p2), self.coach)
        self.assertEqual(self._cambios(), ["Pasar a Blas de la pista 1 a la 2 (M1, lunes)"])
        self.api.post(f"/api/semanas/{self.semana.id}/deshacer/")
        self.assertEqual(self._entrenador_en(self.p1), self.coach)
        self.assertEqual(self._entrenador_en(self.p2), self.otro_coach)

    def test_si_estaba_en_dos_al_trasladarle_deja_las_dos(self):
        p3 = Pista.objects.create(sede=self.sede, numero=3, superficie="TIERRA")
        c = Jugador.objects.create(nombre="Carla")
        Asignacion.objects.create(semana=self.semana, dia=0, turno=self.m1,
                                  pista=self.p2, jugador=self.b, entrenador=self.coach)
        Asignacion.objects.create(semana=self.semana, dia=0, turno=self.m1, pista=p3, jugador=c)
        r = self._poner(p3, self.coach)
        self.assertEqual(r.json()["error"],
                         "Blas ya está en la pista 1 (Prueba) y la pista 2 (Prueba) en M1.")
        self.assertEqual(self._poner(p3, self.coach, trasladar=True).status_code, 200)
        self.assertEqual(
            [self._entrenador_en(p) for p in (self.p1, self.p2, p3)], [None, None, self.coach])

    def test_a_otra_hora_se_le_pone_sin_preguntar(self):
        Asignacion.objects.create(semana=self.semana, dia=0, turno=self.t1,
                                  pista=self.p2, jugador=self.b)
        r = self._poner(self.p2, self.coach, turno=self.t1.id)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self._entrenador_en(self.p1), self.coach)
        self.assertEqual(self._entrenador_en(self.p2, self.t1), self.coach)

    def test_volver_a_ponerle_en_su_pista_no_pregunta(self):
        self.assertEqual(self._poner(self.p1, self.coach).status_code, 200)

    def test_arrastrarle_desde_otra_franja_tambien_lo_mira(self):
        # Blas en M1 P1 y en T1 P1; se le arrastra de M1 a la P2 de T1.
        for pista, jugador, coach in ((self.p1, self.a, self.coach), (self.p2, self.b, None)):
            Asignacion.objects.create(semana=self.semana, dia=0, turno=self.t1,
                                      pista=pista, jugador=jugador, entrenador=coach)
        desde = {"turno": self.t1.id, "desde_pista": self.p1.id, "desde_turno": self.m1.id}
        self.assertEqual(self._poner(self.p2, self.coach, **desde).status_code, 409)
        self.assertEqual(self._entrenador_en(self.p1), self.coach)
        self.assertEqual(
            self._poner(self.p2, self.coach, trasladar=True, **desde).status_code, 200)
        self.assertIsNone(self._entrenador_en(self.p1))
        self.assertIsNone(self._entrenador_en(self.p1, self.t1))
        self.assertEqual(self._entrenador_en(self.p2, self.t1), self.coach)

    def _franjas_cruzadas(self):
        """Blas en M1 P1 y T1 P2; Nacho en T1 P1. Cambiar a Blas (M1) por
        Nacho (T1) dejaría a Blas con dos pistas en T1."""
        nacho = Asignacion.objects.create(semana=self.semana, dia=0, turno=self.t1,
                                          pista=self.p1, jugador=self.b, entrenador=self.otro_coach)
        Asignacion.objects.create(semana=self.semana, dia=0, turno=self.t1,
                                  pista=self.p2, jugador=self.a, entrenador=self.coach)
        return {"a": self.asig.id, "b": nacho.id, "campo": "entrenador"}

    def test_intercambiar_entre_franjas_no_le_deja_en_dos_pistas(self):
        cuerpo = self._franjas_cruzadas()
        r = self.api.post("/api/asignaciones/swap/", cuerpo, format="json")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["error"], "Blas ya está en la pista 2 (Prueba) en T1.")
        self.assertEqual(r.json()["consecuencia"],
                         "la pista 2 (Prueba) se queda sin entrenador en T1.")
        self.assertEqual(self._entrenador_en(self.p1), self.coach)
        self.assertEqual(self._cambios(), [])
        r = self.api.post("/api/asignaciones/swap/", {**cuerpo, "trasladar": True}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self._entrenador_en(self.p1), self.otro_coach)
        self.assertEqual(self._entrenador_en(self.p1, self.t1), self.coach)
        self.assertIsNone(self._entrenador_en(self.p2, self.t1))

    def test_intercambiar_dos_pistas_de_la_misma_franja_no_pregunta(self):
        otra = Asignacion.objects.create(semana=self.semana, dia=0, turno=self.m1,
                                         pista=self.p2, jugador=self.b, entrenador=self.otro_coach)
        r = self.api.post("/api/asignaciones/swap/", {
            "a": self.asig.id, "b": otra.id, "campo": "entrenador"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self._entrenador_en(self.p1), self.otro_coach)
        self.assertEqual(self._entrenador_en(self.p2), self.coach)

    def test_arrastrarlo_de_una_pista_a_otra_lo_traslada(self):
        Asignacion.objects.create(semana=self.semana, dia=0, turno=self.m1,
                                  pista=self.p2, jugador=self.b)
        r = self.api.post("/api/asignaciones/set_coach/", {
            "semana": self.semana.id, "dia": 0, "turno": self.m1.id,
            "pista": self.p2.id, "entrenador_id": self.coach.id,
            "desde_pista": self.p1.id,
        }, format="json")
        self.assertEqual(r.status_code, 200)
        self.asig.refresh_from_db()
        self.assertIsNone(self.asig.entrenador)
        self.assertEqual(Asignacion.objects.get(
            semana=self.semana, dia=0, turno=self.m1, pista=self.p2).entrenador, self.coach)

    def test_se_puede_dejar_una_pista_sin_entrenador(self):
        r = self.api.post("/api/asignaciones/set_coach/", {
            "semana": self.semana.id, "dia": 0, "turno": self.m1.id,
            "pista": self.p1.id, "entrenador_id": None,
        }, format="json")
        self.assertEqual(r.status_code, 200)
        self.asig.refresh_from_db()
        self.assertIsNone(self.asig.entrenador)


class MoverPistaEnteraTests(AbrirPistaVaciaTests):
    """Una pista entera se lleva a otra: si está vacía se muda, y si tiene
    gente se intercambian."""

    def _mover_pista(self, **extra):
        cuerpo = {"semana": self.semana.id, "dia": 0, "turno": self.m1.id,
                  "desde_pista": self.p1.id, "pista": self.p2.id, **extra}
        return self.api.post("/api/asignaciones/mover_pista/", cuerpo, format="json")

    def test_se_muda_a_una_pista_vacia_con_su_entrenador(self):
        r = self._mover_pista()
        self.assertEqual(r.status_code, 200)
        self.asig.refresh_from_db()
        self.assertEqual(self.asig.pista, self.p2)
        self.assertEqual(self.asig.entrenador, self.coach)
        self.assertFalse(Asignacion.objects.filter(
            semana=self.semana, dia=0, turno=self.m1, pista=self.p1).exists())

    def test_con_gente_en_las_dos_se_intercambian(self):
        otra = Asignacion.objects.create(
            semana=self.semana, dia=0, turno=self.m1, pista=self.p2,
            jugador=self.b, entrenador=self.otro_coach)
        r = self._mover_pista()
        self.assertEqual(r.status_code, 200)
        self.asig.refresh_from_db(); otra.refresh_from_db()
        self.assertEqual(self.asig.pista, self.p2)
        self.assertEqual(otra.pista, self.p1)
        self.assertEqual(self.asig.entrenador, self.coach)
        self.assertEqual(otra.entrenador, self.otro_coach)

    def test_la_pista_vacia_no_se_puede_mover(self):
        r = self._mover_pista(desde_pista=self.p2.id, pista=self.p1.id)
        self.assertEqual(r.status_code, 409)

    def test_no_se_lleva_al_miercoles_por_la_tarde(self):
        r = self._mover_pista(dia=2, turno=self.t1.id)
        self.assertEqual(r.status_code, 400)

    def test_cambiar_de_franja_avisa_si_el_jugador_ya_esta_alli(self):
        # Ana ya entrena en T1, así que su pista de la mañana no puede mudarse
        # a esa franja.
        Asignacion.objects.create(semana=self.semana, dia=0, turno=self.t1,
                                  pista=self.p2, jugador=self.a)
        r = self._mover_pista(desde_turno=self.m1.id, turno=self.t1.id, pista=self.p1.id)
        self.assertEqual(r.status_code, 409)

    def test_se_puede_mudar_a_otra_franja(self):
        r = self._mover_pista(desde_turno=self.m1.id, turno=self.t1.id, pista=self.p1.id)
        self.assertEqual(r.status_code, 200)
        self.asig.refresh_from_db()
        self.assertEqual((self.asig.turno, self.asig.pista), (self.t1, self.p1))


class DeshacerTests(TestCase):
    """Cada cambio a mano deja una foto; deshacer vuelve a ella."""

    def setUp(self):
        self.api = APIClient()
        self.api.force_authenticate(User.objects.create_user(
            username="dir2", password="x", role=User.Role.SUPERADMIN))
        Sede.objects.update(activa=False)
        self.sede = Sede.objects.create(
            nombre="Prueba", densidad_default=2, densidad_max=2, activa=True)
        self.p1, self.p2 = [
            Pista.objects.create(sede=self.sede, numero=n, superficie="TIERRA")
            for n in (1, 2)
        ]
        self.m1, _ = Turno.objects.get_or_create(
            codigo="M1", defaults={"nombre": "M1", "bloque": Turno.Bloque.MANANA,
                                   "hora_inicio": time(8, 30),
                                   "hora_fin": time(10, 0), "orden": 1})
        self.semana, _ = Semana.objects.get_or_create(fecha_inicio=LUNES)
        self.coach = Entrenador.objects.create(nombre="Blas")
        self.ana = Jugador.objects.create(nombre="Ana")
        self.asig = Asignacion.objects.create(
            semana=self.semana, dia=0, turno=self.m1, pista=self.p1,
            jugador=self.ana, entrenador=self.coach)

    def test_deshacer_devuelve_al_jugador_a_su_pista(self):
        r = self.api.post("/api/asignaciones/mover/", {
            "asignacion": self.asig.id, "pista": self.p2.id}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(Asignacion.objects.get().pista_id, self.p2.id)

        r = self.api.post(f"/api/semanas/{self.semana.id}/deshacer/", {},
                          format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(Asignacion.objects.get().pista_id, self.p1.id)

    def test_sin_cambios_no_hay_nada_que_deshacer(self):
        r = self.api.post(f"/api/semanas/{self.semana.id}/deshacer/", {},
                          format="json")
        self.assertEqual(r.status_code, 409)

    def test_deshace_de_uno_en_uno_y_en_orden(self):
        # Mover a una pista vacía la deja sin entrenador; después se le pone.
        self.api.post("/api/asignaciones/mover/", {
            "asignacion": self.asig.id, "pista": self.p2.id}, format="json")
        self.assertIsNone(Asignacion.objects.get().entrenador_id)
        self.api.post("/api/asignaciones/set_coach/", {
            "semana": self.semana.id, "dia": 0, "turno": self.m1.id,
            "pista": self.p2.id, "entrenador_id": self.coach.id}, format="json")
        self.assertEqual(Asignacion.objects.get().entrenador_id, self.coach.id)

        self.api.post(f"/api/semanas/{self.semana.id}/deshacer/", {}, format="json")
        a = Asignacion.objects.get()
        self.assertEqual((a.pista_id, a.entrenador_id), (self.p2.id, None))

        self.api.post(f"/api/semanas/{self.semana.id}/deshacer/", {}, format="json")
        a = Asignacion.objects.get()
        self.assertEqual((a.pista_id, a.entrenador_id), (self.p1.id, self.coach.id))


class MoverPistaSinDuplicarEntrenadorTests(TestCase):
    """Llevar una pista a otra franja no puede dejar al entrenador dando dos
    pistas a la vez."""

    def setUp(self):
        self.api = APIClient()
        self.api.force_authenticate(User.objects.create_user(
            username="dir3", password="x", role=User.Role.SUPERADMIN))
        Sede.objects.update(activa=False)
        self.sede = Sede.objects.create(
            nombre="Prueba", densidad_default=2, densidad_max=2, activa=True)
        self.p1, self.p2, self.p3 = [
            Pista.objects.create(sede=self.sede, numero=n, superficie="TIERRA")
            for n in (1, 2, 3)
        ]
        self.m1, _ = Turno.objects.get_or_create(
            codigo="M1", defaults={"nombre": "M1", "bloque": Turno.Bloque.MANANA,
                                   "hora_inicio": time(8, 30),
                                   "hora_fin": time(10, 0), "orden": 1})
        self.m2, _ = Turno.objects.get_or_create(
            codigo="M2", defaults={"nombre": "M2", "bloque": Turno.Bloque.MANANA,
                                   "hora_inicio": time(10, 30),
                                   "hora_fin": time(12, 30), "orden": 2})
        self.semana, _ = Semana.objects.get_or_create(fecha_inicio=LUNES)
        self.coach = Entrenador.objects.create(nombre="Blas")
        a, b = [Jugador.objects.create(nombre=n) for n in ("Ana", "Bruno")]
        # El mismo entrenador ya da la pista 3 en M2.
        Asignacion.objects.create(
            semana=self.semana, dia=0, turno=self.m1, pista=self.p1,
            jugador=a, entrenador=self.coach)
        Asignacion.objects.create(
            semana=self.semana, dia=0, turno=self.m2, pista=self.p3,
            jugador=b, entrenador=self.coach)

    def test_no_deja_al_entrenador_en_dos_pistas(self):
        r = self.api.post("/api/asignaciones/mover_pista/", {
            "semana": self.semana.id, "dia": 0, "turno": self.m2.id,
            "pista": self.p2.id, "desde_pista": self.p1.id,
            "desde_dia": 0, "desde_turno": self.m1.id}, format="json")
        self.assertEqual(r.status_code, 409, r.data)
        self.assertIn("otra pista", r.data["error"])
        self.assertEqual(
            Asignacion.objects.filter(turno=self.m1, pista=self.p1).count(), 1)


class CoachDeclaraPorSuEquipoTests(TestCase):
    """El coach apunta en el calendario de los entrenadores que tiene a su
    cargo cuándo no están; fuera de su equipo, no.

    Desde el 10/11/2026 es el calendario del entrenador (`/api/vacaciones/`,
    `VacacionesEntrenador`): el parte semanal `DisponibilidadEntrenador` es
    solo de lectura."""

    def setUp(self):
        from academy.models import Coach
        self.api = APIClient()
        self.blas = Entrenador.objects.create(nombre="Blas")
        self.ajeno = Entrenador.objects.create(nombre="Ajeno")
        self.sergio_ent = Entrenador.objects.create(nombre="Sergio")
        self.user = User.objects.create_user(
            username="sergio.g", password="x", role=User.Role.COACH)
        self.coach = Coach.objects.create(nombre="Sergio", user=self.user)
        self.coach.entrenadores.set([self.blas, self.sergio_ent])
        self.semana, _ = Semana.objects.get_or_create(fecha_inicio=LUNES)
        self.api.force_authenticate(self.user)

    def _crear(self, entrenador):
        return self.api.post("/api/vacaciones/", {
            "entrenador": entrenador.id, "fecha_inicio": "2026-09-14",
            "fecha_fin": "2026-09-14", "motivo": "Torneo"}, format="json")

    def test_declara_por_un_entrenador_de_su_equipo(self):
        from academy.models import VacacionesEntrenador

        r = self._crear(self.blas)
        self.assertEqual(r.status_code, 201, r.data)
        fila = VacacionesEntrenador.objects.get(pk=r.data["id"])
        self.assertEqual((fila.entrenador_id, fila.creada_por_id), (self.blas.id, self.user.id))

    def test_no_declara_por_uno_de_fuera(self):
        from academy.models import VacacionesEntrenador

        r = self._crear(self.ajeno)
        self.assertEqual(r.status_code, 403, r.data)
        self.assertFalse(VacacionesEntrenador.objects.filter(entrenador=self.ajeno).exists())

    def test_no_edita_la_de_uno_de_fuera(self):
        from academy.models import VacacionesEntrenador

        fila = VacacionesEntrenador.objects.create(
            entrenador=self.ajeno, fecha_inicio=LUNES, fecha_fin=LUNES, motivo="Torneo")
        r = self.api.patch(f"/api/vacaciones/{fila.id}/", {"motivo": "Nada"}, format="json")
        self.assertIn(r.status_code, (403, 404), r.data)
        fila.refresh_from_db()
        self.assertEqual(fila.motivo, "Torneo")

    def test_el_parte_semanal_antiguo_es_de_solo_lectura(self):
        r = self.api.post("/api/disponibilidades-entrenador/", {
            "semana": self.semana.id, "entrenador": self.blas.id,
            "dia": 0, "estado": "AUSENTE"}, format="json")
        self.assertEqual(r.status_code, 405)
        self.assertEqual(DisponibilidadEntrenador.objects.count(), 0)
        self.assertEqual(self.api.get("/api/disponibilidades-entrenador/").status_code, 200)

    def test_el_entrenador_suelto_sigue_solo_con_lo_suyo(self):
        from academy.models import VacacionesEntrenador

        otro = User.objects.create_user(
            username="blas", password="x", role=User.Role.ENTRENADOR)
        self.blas.user = otro
        self.blas.save(update_fields=["user"])
        api = APIClient()
        api.force_authenticate(otro)
        # Por el calendario del club, nada: eso es de dirección y head coaches.
        r = api.post("/api/vacaciones/", {
            "entrenador": self.ajeno.id, "fecha_inicio": "2026-09-15",
            "fecha_fin": "2026-09-15"}, format="json")
        self.assertEqual(r.status_code, 403, r.data)
        # En su agenda apunta lo suyo, y no puede apuntar por otro.
        r = api.post("/api/mi-agenda/ausencias/", {
            "entrenador": self.ajeno.id, "fecha_inicio": "2026-09-15",
            "fecha_fin": "2026-09-15"}, format="json")
        self.assertEqual(r.status_code, 403, r.data)
        r = api.post("/api/mi-agenda/ausencias/", {
            "fecha_inicio": "2026-09-15", "fecha_fin": "2026-09-15", "motivo": "Médico"},
            format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertFalse(VacacionesEntrenador.objects.filter(entrenador=self.ajeno).exists())
        fila = VacacionesEntrenador.objects.get(entrenador=self.blas)
        self.assertEqual((fila.motivo, fila.creada_por_id), ("Médico", otro.id))


class RehacerConCambiosAManoTests(DeshacerTests):
    """15/10/2026: al rehacer, si hay cambios a mano se pregunta si mantenerlos
    o rehacer todo; rehacer se puede deshacer, y un fijado se puede soltar."""

    def setUp(self):
        super().setUp()
        # Una semana por venir: lo ya entrenado no se deja rehacer (18/12/2026).
        self.semana.fecha_inicio = date.today() + timedelta(days=14 - date.today().weekday())
        self.semana.save()
        self.asig.manual = True
        self.asig.save()
        # Ana no tiene semana habitual ese día: sin lo manual, no entrena.
        from academy.models import HorarioJugador
        for d in range(6):
            HorarioJugador.objects.create(jugador=self.ana, dia=d,
                                          entrena_manana=False, entrena_tarde=False)

    def _rehacer(self, **extra):
        return self.api.post(f"/api/semanas/{self.semana.id}/generar/",
                             {"solo_dia": 0, "bloques": ["MANANA"], **extra}, format="json")

    def test_pregunta_si_hay_cambios_a_mano(self):
        r = self._rehacer()
        self.assertEqual(r.status_code, 409)
        self.assertTrue(r.json()["pregunta_manual"])
        self.assertEqual(r.json()["manuales"], 1)
        self.assertIn("Ana", r.json()["detalle"][0])

    def test_mantener_deja_lo_manual(self):
        self.assertEqual(self._rehacer(manual="mantener").status_code, 200)
        self.assertTrue(Asignacion.objects.filter(jugador=self.ana, manual=True).exists())

    def test_rehacer_todo_lo_quita_y_se_puede_deshacer(self):
        self.assertEqual(self._rehacer(manual="rehacer").status_code, 200)
        self.assertFalse(Asignacion.objects.filter(jugador=self.ana).exists())
        r = self.api.post(f"/api/semanas/{self.semana.id}/deshacer/", {}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(Asignacion.objects.filter(jugador=self.ana, manual=True).exists())

    def test_soltar_quita_el_fijado(self):
        r = self.api.post(f"/api/asignaciones/{self.asig.id}/soltar/", {}, format="json")
        self.assertEqual(r.status_code, 200)
        self.asig.refresh_from_db()
        self.assertFalse(self.asig.manual)
        self.assertEqual(self._rehacer().status_code, 200)  # ya no pregunta
