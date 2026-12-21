"""El sábado (21/12/2026).

- De 10:00 a 11:30 (M2) solo hay cuatro pistas, la 1-4 del Resort, de tierra:
  ni las demás del Resort ni Satélites (`SOLO_PISTAS`).
- Alberto Sanz y Jorge Milla, de Competición de tardes, entrenan el sábado en
  M1 y en M2: «Siempre con pista» les da pista antes que a nadie.
"""
import importlib
from datetime import date

from django.apps import apps
from django.test import TestCase
from rest_framework.test import APIClient

from academy.models import (
    Division, Entrenador, HorarioEntrenador, HorarioJugador, Jugador, Pista, Sede, Turno,
    VetoEntrenador,
)
from engine.service import generate, pista_cerrada
from scheduling.models import Asignacion, ConfiguracionMotor, Semana
from users.models import User

LUNES = date(2026, 12, 21)
SABADO = 5


class Base(TestCase):
    def setUp(self):
        self.cfg = ConfiguracionMotor.objects.first() or ConfiguracionMotor.objects.create()
        self.cfg.time_limit_s = 2
        self.cfg.modo_satelites = ConfiguracionMotor.ModoSatelites.RESCATE
        self.cfg.save()
        Jugador.objects.update(activo=False)
        Entrenador.objects.update(activo=False)
        Pista.objects.update(activa=False)
        Sede.objects.update(activa=False)
        self.m1 = Turno.objects.get(codigo="M1")
        self.m2 = Turno.objects.get(codigo="M2")
        resort = Sede.objects.create(nombre="Resort prueba", densidad_default=2, densidad_max=2)
        self.resort = {
            n: Pista.objects.create(sede=resort, numero=n,
                                    superficie="RESINA" if n > 6 else "TIERRA")
            for n in range(1, 9)}
        self.sede_sat, _ = Sede.objects.update_or_create(nombre="Satélites", defaults=dict(
            es_satelite=True, orden_desbordamiento=1, activa=True,
            densidad_default=2, densidad_max=4))
        self.sat = Pista.objects.update_or_create(
            sede=self.sede_sat, numero=1, defaults=dict(superficie="TIERRA", activa=True))[0]
        self.semana, _ = Semana.objects.get_or_create(fecha_inicio=LUNES)

    def entrenador(self, nombre, **kw):
        return Entrenador.objects.create(nombre=nombre, **kw)

    def jugador(self, nombre, nivel, turno, dia=SABADO, responsable=None, **kw):
        d, _ = Division.objects.get_or_create(nivel=nivel)
        j = Jugador.objects.create(nombre=nombre, activo=True, division=d, sexo="CHICO",
                                   edad=20, entrenador_responsable=responsable, **kw)
        # Solo ese día: los demás, fila sin entrenar.
        for d in range(6):
            HorarioJugador.objects.create(jugador=j, dia=d, entrena_manana=d == dia,
                                          entrena_tarde=False,
                                          turno_manana=turno if d == dia else None)
        return j

    def filas(self, dia=SABADO, turno=None):
        qs = Asignacion.objects.filter(semana=self.semana, dia=dia).select_related("pista__sede")
        return qs.filter(turno=turno) if turno else qs


class SabadoM2SoloCuatroPistasTests(Base):
    def setUp(self):
        super().setUp()
        for i in range(4):
            self.entrenador(f"Entrenador {i}")

    def test_la_regla(self):
        self.assertTrue(pista_cerrada(SABADO, "M2", self.resort[5]))
        self.assertTrue(pista_cerrada(SABADO, "M2", self.resort[7]))
        self.assertTrue(pista_cerrada(SABADO, "M2", self.sat))
        self.assertFalse(pista_cerrada(SABADO, "M2", self.resort[4]))
        self.assertFalse(pista_cerrada(SABADO, "M1", self.resort[5]))
        self.assertFalse(pista_cerrada(0, "M2", self.resort[5]))

    def test_en_m2_solo_la_1_a_la_4_del_resort(self):
        # Doce que solo pueden en M2: caben ocho (cuatro pistas de dos); los
        # demás, ni a la 5-8 ni a Satélites.
        for i in range(12):
            self.jugador(f"M2 {i}", 5, self.m2)
        generate(self.semana, dias=[SABADO], bloques=["MANANA"])
        usadas = {(a.pista.sede_id, a.pista.numero) for a in self.filas(turno=self.m2)}
        self.assertTrue(usadas)
        self.assertLessEqual(usadas, {(self.resort[1].sede_id, n) for n in (1, 2, 3, 4)})
        self.assertFalse(self.filas(turno=self.m2).filter(pista__sede__es_satelite=True).exists())

    def test_quien_necesita_resina_no_entra_en_m2(self):
        from academy.models import PreferenciaSuperficie

        j = self.jugador("Resina", 5, self.m2)
        PreferenciaSuperficie.objects.create(jugador=j, superficie="RESINA")
        generate(self.semana, dias=[SABADO], bloques=["MANANA"])
        self.assertFalse(self.filas(turno=self.m2).filter(jugador=j).exists())

    def test_m1_y_el_resto_de_dias_siguen_con_todas(self):
        # En M1 del sábado y en M2 del lunes la 5-8 siguen existiendo.
        for i in range(12):
            self.jugador(f"M1 {i}", 5, self.m1)
            self.jugador(f"Lunes {i}", 5, self.m2, dia=0)
        generate(self.semana, dias=[0, SABADO], bloques=["MANANA"])
        sabado_m1 = {a.pista.numero for a in self.filas(turno=self.m1)
                     if not a.pista.sede.es_satelite}
        lunes_m2 = {a.pista.numero for a in self.filas(dia=0, turno=self.m2)
                    if not a.pista.sede.es_satelite}
        self.assertTrue(sabado_m1 - {1, 2, 3, 4})
        self.assertTrue(lunes_m2 - {1, 2, 3, 4})

    def test_el_cuadrante_marca_las_casillas_que_no_hay(self):
        admin = User.objects.create_user("dir", password="x", role="SUPERADMIN")
        cli = APIClient()
        cli.force_authenticate(admin)
        sab = cli.get(f"/api/semanas/{self.semana.id}/cuadrante/?dia=5").json()["cerradas"]
        self.assertIn(f"{self.resort[5].id}_{self.m2.id}", sab)
        self.assertIn(f"{self.sat.id}_{self.m2.id}", sab)
        self.assertNotIn(f"{self.resort[4].id}_{self.m2.id}", sab)
        self.assertNotIn(f"{self.resort[5].id}_{self.m1.id}", sab)
        lunes = cli.get(f"/api/semanas/{self.semana.id}/cuadrante/?dia=0").json()["cerradas"]
        self.assertEqual(lunes, [])


class SiempreConPistaTests(Base):
    def setUp(self):
        super().setUp()
        self.pablo = self.entrenador("Pablo")
        self.alberto = self.entrenador("Alberto", siempre_con_pista=True)
        # Dos alumnos de Pablo en M1 y dos en M2: una pista en cada franja.
        self.m1s = [self.jugador(f"M1 {i}", 5, self.m1, responsable=self.pablo) for i in range(2)]
        self.m2s = [self.jugador(f"M2 {i}", 5, self.m2, responsable=self.pablo) for i in range(2)]

    def entrenadores(self, turno):
        return set(self.filas(turno=turno).values_list("entrenador_id", flat=True))

    def test_lleva_la_pista_en_m1_y_en_m2(self):
        generate(self.semana, dias=[SABADO], bloques=["MANANA"])
        self.assertEqual(self.entrenadores(self.m1), {self.alberto.id})
        self.assertEqual(self.entrenadores(self.m2), {self.alberto.id})

    def test_sin_la_casilla_va_el_suyo(self):
        Entrenador.objects.filter(pk=self.alberto.pk).update(siempre_con_pista=False)
        generate(self.semana, dias=[SABADO], bloques=["MANANA"])
        self.assertEqual(self.entrenadores(self.m1), {self.pablo.id})

    def test_un_veto_manda(self):
        for j in self.m1s:
            VetoEntrenador.objects.create(jugador=j, entrenador=self.alberto)
        generate(self.semana, dias=[SABADO], bloques=["MANANA"])
        self.assertEqual(self.entrenadores(self.m1), {self.pablo.id})
        self.assertEqual(self.entrenadores(self.m2), {self.alberto.id})

    def test_su_jornada_manda(self):
        # Solo el sábado: el lunes no se le pone aunque tenga la casilla.
        for dia in range(6):
            HorarioEntrenador.objects.create(entrenador=self.alberto, dia=dia,
                                             manana=dia == SABADO, tarde=False)
        lunes = [self.jugador(f"Lunes {i}", 5, self.m1, dia=0, responsable=self.pablo)
                 for i in range(2)]
        generate(self.semana, dias=[0, SABADO], bloques=["MANANA"])
        self.assertEqual(
            set(self.filas(dia=0).filter(jugador__in=lunes).values_list("entrenador_id", flat=True)),
            {self.pablo.id})
        self.assertEqual(self.entrenadores(self.m1), {self.alberto.id})


class MigracionAlbertoYMillaTests(TestCase):
    """La migración 0075 deja a los dos listos para el sábado y se deshace."""

    def setUp(self):
        self.mig = importlib.import_module("academy.migrations.0075_siempre_con_pista_sabados")
        # La carga inicial de la base de pruebas trae un «JORGE MILLA»: con dos
        # del mismo nombre la migración no toca a ninguno.
        Entrenador.objects.filter(nombre__iregex=r"^(alberto sanz|jorge milla)$").delete()
        self.alberto = Entrenador.objects.create(nombre="Alberto Sanz", activo=False,
                                                 solo_manual=True)
        self.milla = Entrenador.objects.create(nombre="Jorge Milla", solo_manual=True)
        HorarioEntrenador.objects.create(entrenador=self.milla, dia=0, manana=True, tarde=True)

    def test_aplicar_y_deshacer(self):
        self.mig.aplicar(apps, None)
        for e in (self.alberto, self.milla):
            e.refresh_from_db()
            self.assertEqual((e.activo, e.solo_manual, e.siempre_con_pista), (True, False, True))
            jornada = {h.dia: (h.manana, h.tarde) for h in e.horario.all()}
            self.assertEqual(jornada, {d: (d == SABADO, False) for d in range(6)})

        self.mig.deshacer(apps, None)
        self.alberto.refresh_from_db()
        self.milla.refresh_from_db()
        self.assertEqual((self.alberto.activo, self.alberto.solo_manual), (False, True))
        self.assertFalse(self.alberto.horario.exists())
        self.assertEqual((self.milla.solo_manual, self.milla.siempre_con_pista), (True, False))
        self.assertEqual({h.dia: (h.manana, h.tarde) for h in self.milla.horario.all()},
                         {0: (True, True)})


class RepartoConVetoTests(TestCase):
    """21/12/2026, al rehacer el sábado 26 en prod: con 8 pistas, 14
    entrenadores y un solo veto, OR-Tools desbordaba con el coste de lo
    prohibido (10^16) y el reparto salía vacío: 6 pistas de M1 sin entrenador
    con todos libres."""

    def test_un_veto_no_deja_la_franja_sin_entrenadores(self):
        from engine.service import VALOR_PROHIBIDO, _mejor_asignacion

        pistas = list(range(1, 9))
        entrenadores = list(range(100, 114))

        def valor(pista, cid):
            if (pista, cid) == (1, 100):
                return -VALOR_PROHIBIDO
            return -(pista * cid) % 997

        with self.assertNoLogs("engine.service", level="WARNING"):
            reparto = _mejor_asignacion(pistas, entrenadores, valor)
        self.assertEqual(sorted(reparto), pistas)
        self.assertEqual(len(set(reparto.values())), 8)
        self.assertNotEqual(reparto[1], 100)

    def test_vetado_en_todas_queda_sin_pista(self):
        from engine.service import VALOR_PROHIBIDO, _mejor_asignacion

        reparto = _mejor_asignacion(
            [1, 2], [100, 101, 102],
            lambda p, c: -VALOR_PROHIBIDO if c == 100 else 0)
        self.assertEqual(sorted(reparto), [1, 2])
        self.assertNotIn(100, reparto.values())

    def test_un_club_grande_resuelve_sin_atajo(self):
        """Los costes que quedan (cubrir, banquillo, directiva…) caben de
        sobra incluso con 30 pistas y 40 entrenadores."""
        from engine.service import (
            COSTE_BANQUILLO, COSTE_DIRECTIVA_FUERA, VALOR_PROHIBIDO, _mejor_asignacion)

        peor = -(COSTE_BANQUILLO + COSTE_DIRECTIVA_FUERA + 10**12)

        def valor(pista, cid):
            if (pista + cid) % 7 == 0:
                return -VALOR_PROHIBIDO
            return peor if (pista * cid) % 3 == 0 else 10**12

        with self.assertNoLogs("engine.service", level="WARNING"):
            reparto = _mejor_asignacion(list(range(30)), list(range(40)), valor)
        self.assertEqual(len(reparto), 30)
        self.assertTrue(all((p + c) % 7 for p, c in reparto.items()))
