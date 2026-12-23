"""Un solo 📌 fija la pista entera (15/12/2026): al rehacer se quedan sus
jugadores y su entrenador, y no entra nadie más. Antes solo se quedaba el
jugador del 📌 y a su compañero se le mandaba a otra pista."""
from datetime import date, timedelta

from django.test import TestCase
from rest_framework.test import APIClient

from academy.models import Division, Entrenador, HorarioJugador, Jugador, Pista, Sede, Turno
from engine.service import _dias_juntos, generate
from scheduling.models import (
    Asignacion, AusenciaJugador, AvisoBanquillo, ConfiguracionMotor, Disponibilidad, Estado,
    Semana,
)
from users.models import User

# Una semana por venir: lo ya entrenado no se deja rehacer (18/12/2026).
LUNES = date.today() + timedelta(days=14 - date.today().weekday())


class PistaFijadaTests(TestCase):
    def setUp(self):
        cfg = ConfiguracionMotor.objects.first() or ConfiguracionMotor.objects.create()
        cfg.time_limit_s = 2
        cfg.modo_satelites = ConfiguracionMotor.ModoSatelites.NUNCA
        cfg.save()
        for modelo, campo in ((Jugador, "activo"), (Entrenador, "activo"),
                              (Pista, "activa"), (Sede, "activa")):
            modelo.objects.update(**{campo: False})
        self.m1, self.m2 = Turno.objects.get(codigo="M1"), Turno.objects.get(codigo="M2")
        sede = Sede.objects.create(nombre="Resort prueba", densidad_default=2, densidad_max=2)
        self.p = {n: Pista.objects.create(sede=sede, numero=n, superficie="TIERRA")
                  for n in (1, 2, 3, 4)}
        self.pablo, self.ivan, self.luis = [
            Entrenador.objects.create(nombre=n) for n in ("Pablo", "Iván", "Luis")]
        self.semana, _ = Semana.objects.get_or_create(fecha_inicio=LUNES)
        self.ana, self.bea, self.carla, self.dora, self.eva = [
            self.jugador(n) for n in ("Ana", "Bea", "Carla", "Dora", "Eva")]
        self.pon(1, self.pablo, self.ana, self.bea)
        self.pon(2, self.ivan, self.carla)
        self.pon(3, self.luis, self.dora, self.eva)
        self.api = APIClient()
        self.api.force_authenticate(User.objects.create_user(
            username="dir", password="x", role=User.Role.SUPERADMIN))

    def jugador(self, nombre, nivel=5):
        d, _ = Division.objects.get_or_create(nivel=nivel)
        j = Jugador.objects.create(nombre=nombre, activo=True, division=d, sexo="CHICO", edad=20)
        HorarioJugador.objects.create(jugador=j, dia=0, entrena_manana=True,
                                      entrena_tarde=False, turno_manana=self.m1)
        return j

    def pon(self, n, coach, *jugadores, turno=None, dia=0, manual=False):
        for j in jugadores:
            Asignacion.objects.create(
                semana=self.semana, dia=dia, turno=turno or self.m1, pista=self.p[n],
                jugador=j, entrenador=coach, manual=manual)

    def de(self, j, turno=None):
        return Asignacion.objects.filter(
            semana=self.semana, dia=0, jugador=j, turno=turno or self.m1).first()

    def en(self, n, turno=None):
        """({nombres}, {entrenadores}) de la pista `n`."""
        filas = Asignacion.objects.filter(
            semana=self.semana, dia=0, turno=turno or self.m1, pista=self.p[n])
        return ({a.jugador.nombre for a in filas},
                {a.entrenador.nombre if a.entrenador else None for a in filas})

    def post(self, ruta, **datos):
        r = self.api.post(f"/api/asignaciones/{ruta}/", datos, format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def mover_a_dora(self):
        """Dora, a la pista de Carla: es el caso que contó el usuario."""
        self.post("mover", asignacion=self.de(self.dora).id, pista=self.p[2].id)

    def rehacer(self, **extra):
        return self.api.post(f"/api/semanas/{self.semana.id}/generar/",
                             {"solo_dia": 0, "bloques": ["MANANA"], **extra}, format="json")

    def falta(self, j):
        AusenciaJugador.objects.create(jugador=j, fecha_inicio=LUNES, fecha_fin=LUNES,
                                       ambito="DIA", estado="AUSENCIA_JUGADOR")

    # --- la pista se queda entera ---------------------------------------------
    def test_mover_a_uno_fija_la_pista_de_destino_entera(self):
        self.mover_a_dora()
        for _vez in range(2):  # rehacer otra vez tampoco la mueve
            self.assertEqual(self.rehacer(manual="mantener").status_code, 200)
            self.assertEqual(self.en(2), ({"Carla", "Dora"}, {"Iván"}))
        # El 📌 sigue siendo uno, y el resto del día se ha rehecho.
        self.assertFalse(self.de(self.carla).manual)
        self.assertTrue(self.de(self.dora).manual)
        self.assertTrue(all(self.de(j) for j in (self.ana, self.bea, self.eva)))

    def test_intercambiar_fija_las_dos_pistas(self):
        self.post("swap", a=self.de(self.dora).id, b=self.de(self.ana).id)
        self.rehacer(manual="mantener")
        self.assertEqual(self.en(1), ({"Dora", "Bea"}, {"Pablo"}))
        self.assertEqual(self.en(3), ({"Ana", "Eva"}, {"Luis"}))

    def test_la_pista_de_origen_queda_libre(self):
        self.mover_a_dora()
        self.rehacer(manual="mantener")
        # Eva estaba sola en la 3 y Ana y Bea en la 1: ninguna lleva 📌, así
        # que el motor las reparte y ninguna se queda fuera.
        self.assertFalse(Asignacion.objects.filter(
            semana=self.semana, dia=0, manual=True).exclude(jugador=self.dora).exists())

    def test_la_generacion_de_las_siete_tambien_la_respeta(self):
        self.mover_a_dora()
        generate(self.semana, dias=[0])
        self.assertEqual(self.en(2), ({"Carla", "Dora"}, {"Iván"}))

    def test_desde_cero_no_respeta_nada(self):
        self.mover_a_dora()
        self.assertEqual(self.rehacer(manual="rehacer").status_code, 200)
        self.assertFalse(Asignacion.objects.filter(semana=self.semana, manual=True).exists())

    # --- y cerrada ------------------------------------------------------------
    def test_en_el_hueco_de_una_pista_fijada_no_entra_nadie(self):
        Pista.objects.exclude(pk=self.p[2].pk).update(activa=False)
        Asignacion.objects.exclude(jugador=self.carla).delete()
        Asignacion.objects.update(manual=True)
        Jugador.objects.exclude(pk__in=[self.carla.pk, self.ana.pk]).update(activo=False)
        generate(self.semana, dias=[0], bloques=["MANANA"])
        self.assertEqual(self.en(2), ({"Carla"}, {"Iván"}))
        self.assertEqual(AvisoBanquillo.objects.get(jugador=self.ana).motivo,
                         "Había sitio, pero la pista con hueco está fijada a mano.")

    # --- quien ya no viene ------------------------------------------------------
    def test_el_companero_con_falta_sale_y_los_demas_se_quedan(self):
        self.mover_a_dora()
        self.falta(self.carla)
        self.rehacer(manual="mantener")
        self.assertEqual(self.en(2), ({"Dora"}, {"Iván"}))
        self.assertIsNone(self.de(self.carla))

    def test_si_falta_el_unico_con_pin_la_pista_se_suelta(self):
        self.mover_a_dora()
        self.falta(self.dora)
        self.rehacer(manual="mantener")
        self.assertIsNone(self.de(self.dora))
        # Carla vuelve al reparto: son cuatro, de dos en dos.
        filas = Asignacion.objects.filter(semana=self.semana, dia=0)
        self.assertEqual(filas.count(), 4)
        self.assertEqual(filas.values("pista").distinct().count(), 2)

    def test_el_companero_que_ya_no_entrena_ese_dia_sale(self):
        self.mover_a_dora()
        HorarioJugador.objects.filter(jugador=self.carla).update(entrena_manana=False)
        self.rehacer(manual="mantener")
        self.assertEqual(self.en(2), ({"Dora"}, {"Iván"}))

    def test_a_quien_se_puso_a_mano_no_se_le_mira_el_horario(self):
        self.mover_a_dora()
        HorarioJugador.objects.filter(jugador=self.dora).update(entrena_manana=False)
        self.rehacer(manual="mantener")
        self.assertEqual(self.en(2), ({"Carla", "Dora"}, {"Iván"}))

    # --- quien viene además a las dos franjas ------------------------------------
    def test_el_companero_que_viene_a_las_dos_franjas_no_pierde_la_otra(self):
        for codigo in ("M1", "M2"):
            Disponibilidad.objects.create(semana=self.semana, jugador=self.carla, dia=0,
                                          ambito=codigo, estado=Estado.EXTRA)
        self.pon(2, self.ivan, self.carla, turno=self.m2)
        self.mover_a_dora()
        self.rehacer(manual="mantener")
        self.assertEqual(self.en(2), ({"Carla", "Dora"}, {"Iván"}))
        self.assertIsNotNone(self.de(self.carla, self.m2))

    def test_a_quien_se_cambia_de_franja_a_mano_no_se_le_duplica(self):
        # Venía además a M2 y dirección la pasa a M1: no vuelve a salir en M2.
        Disponibilidad.objects.create(semana=self.semana, jugador=self.dora, dia=0,
                                      ambito="M2", estado=Estado.EXTRA)
        self.mover_a_dora()
        self.rehacer(manual="mantener")
        self.assertEqual(Asignacion.objects.filter(jugador=self.dora, dia=0).count(), 1)

    # --- soltar y preguntar --------------------------------------------------------
    def test_soltar_suelta_la_pista_entera(self):
        self.post("swap", a=self.de(self.dora).id, b=self.de(self.ana).id)
        Asignacion.objects.filter(pista=self.p[1]).update(manual=True)  # dos 📌 en la 1
        self.post(f"{self.de(self.bea).id}/soltar")
        self.assertFalse(Asignacion.objects.filter(pista=self.p[1], manual=True).exists())
        # La otra sigue fijada.
        self.assertTrue(Asignacion.objects.filter(pista=self.p[3], manual=True).exists())

    def test_la_pregunta_cuenta_pistas_con_todos_los_suyos(self):
        self.mover_a_dora()
        r = self.rehacer()
        self.assertEqual(r.status_code, 409)
        self.assertEqual((r.json()["manuales"], r.json()["pistas_fijadas"]), (1, 1))
        self.assertEqual(r.json()["detalle"], ["Lun M1 P2: Carla, Dora · con Iván"])

    # --- «viene además» no es un cambio a mano ------------------------------------------
    def test_viene_ademas_no_fija_la_pista_donde_le_coloca_la_app(self):
        from datetime import date
        from unittest import mock

        self.semana.generado_at = "2026-09-13T10:00:00Z"
        self.semana.save()
        fran = self.jugador("Fran")
        HorarioJugador.objects.filter(jugador=fran).update(entrena_manana=False)
        with mock.patch("scheduling.corte.cerrado", return_value=False):
            r = self.api.post(f"/api/jugadores/{fran.id}/extra/",
                              {"fecha": date.isoformat(LUNES), "turno": "M1"}, format="json")
        self.assertTrue(r.json()["colocado"], r.content)
        self.assertFalse(Asignacion.objects.filter(manual=True).exists())
        # Sin 📌 no se pregunta nada y, al rehacer, entra igual.
        self.assertEqual(self.rehacer().status_code, 200)
        self.assertIsNotNone(self.de(fran))

    # --- el tope de días juntos -------------------------------------------------------
    def test_los_de_una_pista_fijada_por_venir_cuentan_como_dia_juntos(self):
        self.pon(1, self.pablo, self.ana, dia=4, manual=True)
        self.pon(1, self.pablo, self.bea, dia=4)
        self.pon(2, self.ivan, self.carla, self.dora, dia=4)
        juntos = _dias_juntos(self.semana, 3, hoy=LUNES + timedelta(days=3))
        self.assertEqual(juntos[tuple(sorted((self.ana.id, self.bea.id)))], {0, 4})
        self.assertNotIn(tuple(sorted((self.carla.id, self.dora.id))), juntos)
