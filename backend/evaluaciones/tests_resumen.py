"""Rendimiento › Resumen (14/12/2026): dirección ve de un vistazo, jugador a
jugador y separado por Alto rendimiento y Competición de tardes, qué lleva
hecho cada informe: tenis, física, validación, reunión y correo a la familia."""
from datetime import timedelta

from django.utils import timezone

from .models import AsignacionInforme, Evaluacion, EvaluacionFisica, Informe
from .tests_head_coach_envia import Base


class ResumenInformesTests(Base):
    def resumen(self, user=None):
        r = self.api(user or self.dir).get("/api/informes/resumen/")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def fila(self, jugador):
        for c in self.resumen()["circuitos"]:
            for j in c["jugadores"]:
                if j["id"] == jugador.id:
                    return c["clave"], j
        return None, None

    def test_solo_direccion(self):
        for user in (self.santi, self.alberto, self.u_patricio):
            self.assertEqual(self.api(user).get("/api/informes/resumen/").status_code, 403, user.username)

    def test_separado_por_circuito_y_sin_informe(self):
        circuito, ana = self.fila(self.ana)
        self.assertEqual(circuito, "alto_rendimiento")
        self.assertIsNone(ana["informe"])
        self.assertEqual(ana["entrenador"], "Patricio")
        self.assertEqual(ana["ciclo"], "primera")
        self.assertIsNone(self.fila(self.sin)[1]["entrenador"])
        self.assertEqual(self.fila(self.nino)[0], "tardes")

    def test_tardes_con_su_entrenador_asignado(self):
        AsignacionInforme.objects.create(jugador=self.nino, evaluador=self.u_patricio)
        _, nino = self.fila(self.nino)
        self.assertEqual((nino["entrenador"], nino["previsto"]), ("Patricio", "Patricio"))

    def test_en_marcha(self):
        t = Evaluacion.objects.create(jugador=self.leo, evaluador=self.u_patricio, nombre_evaluador="Patricio")
        f = EvaluacionFisica.objects.create(jugador=self.leo, estado="TERMINADA")
        Informe.objects.create(jugador=self.leo, tenis=t, fisica=f)
        _, leo = self.fila(self.leo)
        self.assertEqual((leo["estado"], leo["tenis"], leo["fisica"]), ("EN_CURSO", "a_medias", "hecho"))
        # Lo hace Patricio aunque en Grupos sea de Mario.
        self.assertEqual((leo["entrenador"], leo["previsto"]), ("Patricio", "Mario"))
        self.assertIsNone(leo["reunion"])

    def test_validado_sin_fecha_de_reunion(self):
        self.informe(self.ana)
        _, ana = self.fila(self.ana)
        self.assertEqual(ana["estado"], "VALIDADO")
        self.assertEqual(ana["reunion"], {"estado": "sin_fecha", "fecha": None})
        self.assertFalse(ana["lista"])
        self.assertFalse(ana["sin_email"])
        self.assertIsNone(ana["enviado_en"])

    def test_reunion_prevista_y_hecha(self):
        inf = self.informe(self.ana)
        Informe.objects.filter(pk=inf.pk).update(reunion_prevista=timezone.now() + timedelta(days=1))
        self.assertEqual(self.fila(self.ana)[1]["reunion"]["estado"], "prevista")
        Informe.objects.filter(pk=inf.pk).update(reunion_hecha_en=timezone.now())
        _, ana = self.fila(self.ana)
        self.assertEqual(ana["reunion"]["estado"], "hecha")
        self.assertTrue(ana["lista"])

    def test_enviado(self):
        inf = self.informe(self.ana)
        Informe.objects.filter(pk=inf.pk).update(reunion_hecha_en=timezone.now(), enviado_en=timezone.now())
        _, ana = self.fila(self.ana)
        self.assertIsNotNone(ana["enviado_en"])
        self.assertFalse(ana["lista"])

    def test_enviado_antes_de_existir_la_reunion(self):
        inf = self.informe(self.ana)
        Informe.objects.filter(pk=inf.pk).update(enviado_en=timezone.now())
        self.assertEqual(self.fila(self.ana)[1]["reunion"]["estado"], "no_hace_falta")

    def test_sin_correo_de_la_familia(self):
        inf = self.informe(self.ana)
        Informe.objects.filter(pk=inf.pk).update(destinatarios=[], reunion_hecha_en=timezone.now())
        _, ana = self.fila(self.ana)
        self.assertTrue(ana["sin_email"])
        self.assertFalse(ana["lista"])

    def test_otro_informe_abierto_al_dia(self):
        """Una física repetida abre otro informe: cuenta el validado y el otro sale aparte."""
        val = self.informe(self.ana)
        f = EvaluacionFisica.objects.create(jugador=self.ana, estado="TERMINADA")
        otro = Informe.objects.create(jugador=self.ana, fisica=f)
        _, ana = self.fila(self.ana)
        self.assertEqual(ana["informe"], val.id)
        self.assertEqual(ana["otro"]["id"], otro.id)
        self.assertEqual((ana["otro"]["tenis"], ana["otro"]["fisica"]), (None, "hecho"))

    def test_cuando_toca_el_siguiente_cuenta_el_abierto(self):
        val = self.informe(self.ana)
        Informe.objects.filter(pk=val.pk).update(validado_en=timezone.now() - timedelta(days=80))
        nuevo = Informe.objects.create(jugador=self.ana)
        _, ana = self.fila(self.ana)
        self.assertEqual(ana["ciclo"], "pronto")
        self.assertEqual((ana["informe"], ana["otro"]), (nuevo.id, None))

    def test_fuera_de_las_listas(self):
        """Los de baja con un informe sin enviar salen aparte; los enviados, no."""
        sin_enviar = self.informe(self.leo)
        self.leo.fecha_baja = timezone.localdate() - timedelta(days=1)
        self.leo.save()
        r = self.resumen()
        self.assertIsNone(self.fila(self.leo)[1])
        fuera = [x for x in r["fuera"] if x["jugador"] == "Leo Turquesa"]
        self.assertEqual([x["id"] for x in fuera], [sin_enviar.id])
        self.assertEqual(fuera[0]["circuito"], "alto_rendimiento")
        Informe.objects.filter(pk=sin_enviar.pk).update(enviado_en=timezone.now())
        self.assertEqual([x for x in self.resumen()["fuera"] if x["jugador"] == "Leo Turquesa"], [])
