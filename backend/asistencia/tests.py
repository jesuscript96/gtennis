"""El registro de asistencia. Run: python manage.py test asistencia"""
from datetime import date, datetime, time, timedelta
from io import BytesIO
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from openpyxl import load_workbook
from rest_framework.test import APIClient

from academy.models import Entrenador, HorarioJugador, Jugador, Pista, Sede, Turno, VacacionesEntrenador
from scheduling.models import Asignacion, AusenciaJugador, Festivo, SateliteUsado, Semana
from torneos.models import Participante, Torneo
from users.models import User

from . import informe, registro
from .models import CambioDia, DiaGuardado, SesionEntrenador, SesionJugador

# Una semana pasada, posterior a `registro.INICIO`.
LUNES = date(2026, 11, 9)


def a_las(fecha, hora=22, minuto=0):
    return timezone.make_aware(datetime.combine(fecha, time(hora, minuto)))


class Base(TestCase):
    """Lunes 9 por la mañana: Ana y Berta en la pista 1 con Blas; Carlos, de
    viaje, no está en el cuadrante; Dario tampoco, y nadie sabe por qué."""

    def setUp(self):
        self.dir = User.objects.create_user(
            username="dire", password="x", role=User.Role.SUPERADMIN, first_name="Sergio")
        self.api = APIClient()
        self.api.force_authenticate(self.dir)
        # Fuera lo que traen puesto las migraciones.
        Sede.objects.update(activa=False)
        Jugador.objects.update(activo=False)
        Entrenador.objects.update(activo=False)
        self.sede = Sede.objects.create(nombre="Club", densidad_default=2, densidad_max=2, activa=True)
        self.p1, self.p2 = [
            Pista.objects.create(sede=self.sede, numero=n, superficie="TIERRA") for n in (1, 2)]
        self.m1, _ = Turno.objects.get_or_create(codigo="M1", defaults={
            "nombre": "M1", "bloque": Turno.Bloque.MANANA, "hora_inicio": time(8, 30),
            "hora_fin": time(10, 0), "orden": 1})
        self.semana, _ = Semana.objects.get_or_create(fecha_inicio=LUNES)
        self.blas = Entrenador.objects.create(nombre="Blas")
        self.nacho = Entrenador.objects.create(nombre="Nacho")
        self.ana, self.berta, self.carlos, self.dario = [
            Jugador.objects.create(nombre=n) for n in ("Ana", "Berta", "Carlos", "Dario")]
        for j in (self.ana, self.berta, self.carlos, self.dario):
            for d in range(6):
                HorarioJugador.objects.create(jugador=j, dia=d, entrena_manana=True, entrena_tarde=False)
        for j in (self.ana, self.berta):
            self.poner(j)
        self.torneo = self.falta(self.carlos, subtipo="TORNEO")

    def poner(self, jugador, dia=0, pista=None, entrenador="blas"):
        return Asignacion.objects.create(
            semana=self.semana, dia=dia, turno=self.m1, pista=pista or self.p1, jugador=jugador,
            entrenador=self.blas if entrenador == "blas" else entrenador)

    def falta(self, jugador, desde=LUNES, hasta=None, **kw):
        return AusenciaJugador.objects.create(
            jugador=jugador, fecha_inicio=desde, fecha_fin=hasta or desde, **kw)

    def guardar(self, fecha=LUNES):
        return registro.guardar_pendientes(a_las(fecha))

    def filas(self, fecha=LUNES):
        return {r.nombre: (r.estado, r.motivo)
                for r in SesionJugador.objects.filter(dia__fecha=fecha)}


class GuardarTests(Base):
    def test_no_se_guarda_hasta_las_nueve(self):
        self.assertEqual(registro.guardar_pendientes(a_las(LUNES, 20, 59)), [])
        self.assertEqual(registro.guardar_pendientes(a_las(LUNES, 21)), [LUNES])
        self.assertEqual(registro.guardar_pendientes(a_las(LUNES, 23)), [])  # una sola vez

    def test_queda_quien_entreno_quien_falto_y_quien_no_tuvo_pista(self):
        self.guardar()
        motivo = self.torneo.get_subtipo_display()
        self.assertEqual(self.filas(), {
            "Ana": ("ENTRENA", ""), "Berta": ("ENTRENA", ""),
            "Carlos": ("FALTA", motivo), "Dario": ("SIN_PISTA", "")})
        ana = SesionJugador.objects.get(nombre="Ana")
        self.assertEqual((ana.sede, ana.pista, ana.turno, ana.entrenador_nombre),
                         ("Club", 1, "M1", "Blas"))

    def test_la_falta_de_quien_esta_en_el_cuadrante_manda(self):
        self.falta(self.ana, subtipo="LESION", creada_por=self.dir, nota="tobillo")
        self.guardar()
        ana = SesionJugador.objects.get(nombre="Ana")
        self.assertEqual((ana.estado, ana.motivo, ana.nota, ana.apuntada_por, ana.pista),
                         ("FALTA", "Lesión", "tobillo", "Sergio", 1))

    def test_entrenadores(self):
        VacacionesEntrenador.objects.create(
            entrenador=self.nacho, fecha_inicio=LUNES, fecha_fin=LUNES, motivo="Torneo · Madrid")
        self.guardar()
        filas = {r.nombre: r for r in SesionEntrenador.objects.all()}
        self.assertEqual((filas["Blas"].estado, filas["Blas"].minutos, filas["Blas"].jugadores,
                          filas["Blas"].pistas), ("DA_CLASE", 90, 2, "1"))
        self.assertEqual((filas["Nacho"].estado, filas["Nacho"].motivo), ("NO_ESTA", "Torneo"))

    def test_entrenador_que_avisa_despues_del_corte_no_dio_clase(self):
        v = VacacionesEntrenador.objects.create(
            entrenador=self.blas, fecha_inicio=LUNES, fecha_fin=LUNES, motivo="Enfermo")
        VacacionesEntrenador.objects.filter(pk=v.pk).update(created_at=a_las(LUNES, 8))
        self.guardar()
        self.assertEqual(SesionEntrenador.objects.get(nombre="Blas").estado, "NO_ESTA")

    def test_entrenador_puesto_a_mano_pese_a_su_ausencia_si_dio_clase(self):
        v = VacacionesEntrenador.objects.create(
            entrenador=self.blas, fecha_inicio=LUNES, fecha_fin=LUNES, motivo="Torneo")
        VacacionesEntrenador.objects.filter(pk=v.pk).update(created_at=a_las(LUNES - timedelta(days=5)))
        self.guardar()
        blas = SesionEntrenador.objects.get(nombre="Blas")
        self.assertEqual((blas.estado, blas.motivo), ("DA_CLASE", "Tenía apuntado: Torneo"))

    def test_lo_atrasado_se_recupera_y_no_se_inventa_quien_no_tuvo_pista(self):
        self.poner(self.ana, dia=1)
        hechos = registro.guardar_pendientes(a_las(LUNES + timedelta(days=30)))
        self.assertEqual(hechos, [LUNES, LUNES + timedelta(days=1)])
        dia = DiaGuardado.objects.get(fecha=LUNES)
        self.assertTrue(dia.reconstruido)
        self.assertNotIn("Dario", self.filas())
        self.assertEqual(self.filas()["Carlos"][0], "FALTA")

    def test_antes_de_la_primera_semana_no_hay_nada(self):
        vieja, _ = Semana.objects.get_or_create(fecha_inicio=date(2026, 9, 21))
        Asignacion.objects.create(semana=vieja, dia=0, turno=self.m1, pista=self.p1, jugador=self.ana)
        self.assertEqual(self.guardar(), [LUNES])

    def test_el_programador_lo_guarda(self):
        from django.core.management import call_command

        with patch("scheduling.management.commands.programador.dia_a_generar", return_value=None):
            call_command("programador", una_vez=True, verbosity=0)
        self.assertTrue(DiaGuardado.objects.filter(fecha=LUNES).exists())


class CorregirTests(Base):
    def setUp(self):
        super().setUp()
        self.guardar()
        self.dia = DiaGuardado.objects.get(fecha=LUNES)

    def test_una_falta_apuntada_dias_despues_entra_con_quien_la_puso(self):
        r = self.api.post("/api/ausencias-fechas/", {
            "jugador": self.ana.id, "fecha_inicio": "2026-11-09", "fecha_fin": "2026-11-09",
            "estado": "AUSENCIA_JUGADOR", "subtipo": "LESION"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(self.filas()["Ana"], ("FALTA", "Lesión"))
        self.assertTrue(SesionJugador.objects.get(nombre="Ana").tardia)
        cambio = CambioDia.objects.get(texto__startswith="Ana")
        self.assertEqual(cambio.texto, "Ana: entrena en M1, pista 1 (Club) → falta M1: Lesión")
        self.assertEqual((cambio.usuario, cambio.quien), (self.dir, "Sergio"))

    def test_una_ausencia_con_la_fecha_en_texto(self):
        VacacionesEntrenador.objects.create(
            entrenador=self.blas, fecha_inicio="2026-11-09", fecha_fin="2026-11-09", motivo="Baja")
        self.assertEqual(SesionEntrenador.objects.get(nombre="Blas").estado, "NO_ESTA")

    def test_quitar_la_falta_la_quita_del_registro(self):
        f = self.falta(self.ana)
        self.assertEqual(self.filas()["Ana"][0], "FALTA")
        self.assertEqual(self.api.delete(f"/api/ausencias-fechas/{f.id}/").status_code, 204)
        self.assertEqual(self.filas()["Ana"][0], "ENTRENA")

    def test_partir_una_falta_no_toca_los_dias_que_siguen_igual(self):
        """«Ha vuelto el miércoles»: se borra la falta y se crean los trozos,
        pero el lunes sigue faltando por lo mismo y no hay nada que apuntar."""
        for d in (1, 2):
            self.poner(self.ana, dia=d)
        larga = self.falta(self.berta, hasta=LUNES + timedelta(days=3), subtipo="LESION")
        registro.guardar_pendientes(a_las(LUNES + timedelta(days=2)))
        CambioDia.objects.all().delete()
        r = self.api.post(f"/api/ausencias-fechas/{larga.id}/quitar_dias/",
                          {"desde": "2026-11-11"}, format="json")
        self.assertIn(r.status_code, (200, 204), getattr(r, "data", ""))
        self.assertFalse(CambioDia.objects.filter(dia=self.dia).exists())
        self.assertEqual(self.filas()["Berta"][0], "FALTA")
        miercoles = self.filas(LUNES + timedelta(days=2))
        self.assertEqual(miercoles["Berta"], ("SIN_PISTA", ""))

    def test_cambiar_el_horario_de_un_jugador_no_cambia_lo_que_paso(self):
        HorarioJugador.objects.filter(jugador=self.carlos).update(entrena_manana=False)
        Jugador.objects.filter(pk=self.dario.pk).update(activo=False)
        self.assertFalse(registro.refrescar(self.dia))
        self.assertEqual(len(self.filas()), 4)

    def test_borrar_una_ficha_no_borra_su_asistencia(self):
        self.ana.delete()
        self.blas.delete()
        registro.refrescar(self.dia)
        self.assertEqual(self.filas()["Ana"], ("ENTRENA", ""))
        berta = SesionJugador.objects.get(nombre="Berta")
        self.assertEqual((berta.entrenador_id, berta.entrenador_nombre), (None, "Blas"))
        self.assertEqual(SesionEntrenador.objects.get(nombre="Blas").jugadores, 2)
        dias = informe.dias_guardados(LUNES, LUNES)
        self.assertEqual({j["nombre"]: j["entrena"] for j in informe.jugadores(dias)}["Ana"], 1)

    def test_si_desaparece_la_semana_lo_guardado_se_queda(self):
        self.semana.delete()
        self.assertFalse(registro.refrescar(self.dia))
        self.assertEqual(len(self.filas()), 4)

    def test_mover_de_pista_a_mano_un_dia_pasado(self):
        a = Asignacion.objects.get(jugador=self.ana)
        r = self.api.post("/api/asignaciones/mover/", {"asignacion": a.id, "pista": self.p2.id}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(SesionJugador.objects.get(nombre="Ana").pista, 2)
        self.assertTrue(CambioDia.objects.filter(texto__startswith="Ana", quien="Sergio").exists())
        # Y deshacerlo devuelve también lo guardado.
        self.assertEqual(self.api.post(f"/api/semanas/{self.semana.id}/deshacer/").status_code, 200)
        self.assertEqual(SesionJugador.objects.get(nombre="Ana").pista, 1)

    def test_un_fallo_del_registro_no_tumba_la_falta(self):
        with patch("asistencia.registro.refrescar", side_effect=RuntimeError), self.assertLogs("asistencia.registro"):
            r = self.api.post("/api/ausencias-fechas/", {
                "jugador": self.ana.id, "fecha_inicio": "2026-11-09", "fecha_fin": "2026-11-09",
                "estado": "AUSENCIA_JUGADOR"}, format="json")
        self.assertEqual(r.status_code, 201)
        registro.repasar(a_las(LUNES + timedelta(days=1)))
        self.assertEqual(self.filas()["Ana"][0], "FALTA")


class LoEntrenadoSeQuedaTests(Base):
    """Rehacer y deshacer no tocan lo que ya se ha entrenado."""

    def rehacer(self, semana=None, **datos):
        return self.api.post(f"/api/semanas/{(semana or self.semana).id}/generar/",
                             {"manual": "mantener", "confirmar": True, **datos}, format="json")

    def ahora(self, momento):
        return patch("scheduling.views.djtz.localtime", return_value=timezone.localtime(momento))

    def test_una_semana_pasada_no_se_rehace(self):
        r = self.rehacer()
        self.assertEqual(r.status_code, 400)
        self.assertIn("ya ha pasado", r.json()["error"])
        self.assertEqual(Asignacion.objects.count(), 2)

    def test_a_mitad_de_semana_solo_se_rehace_lo_que_queda(self):
        with self.ahora(a_las(LUNES + timedelta(days=2), 7)):
            r = self.rehacer()
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.json()["ya_entrenado"],
                         "Lo que ya ha pasado se queda como estaba: lunes y martes.")
        self.assertEqual(Asignacion.objects.filter(dia=0).count(), 2)
        self.assertTrue(Asignacion.objects.filter(dia=2).exists())

    def test_hoy_a_mediodia_se_rehace_la_tarde_y_no_la_manana(self):
        with self.ahora(a_las(LUNES, 12)):
            r = self.rehacer(solo_dia=0)
        self.assertEqual(r.status_code, 200, r.data)
        self.assertIn("la mañana de hoy", r.json()["ya_entrenado"])
        self.assertEqual(
            set(Asignacion.objects.filter(dia=0, turno__bloque="MANANA").values_list("jugador__nombre", flat=True)),
            {"Ana", "Berta"})
        with self.ahora(a_las(LUNES, 8)):
            self.assertEqual(self.rehacer(solo_dia=0).json()["ya_entrenado"], "")

    def test_deshacer_no_devuelve_un_dia_a_como_estaba_antes_de_entrenarse(self):
        from scheduling.historial import deshacer, registrar
        from scheduling.models import CambioSemana

        cambio = registrar(self.semana.id, "Generación de las 19:00")
        CambioSemana.objects.filter(pk=cambio.pk).update(creado_at=a_las(LUNES - timedelta(days=1), 19))
        Asignacion.objects.filter(jugador=self.ana).delete()
        deshacer(self.semana.id)
        self.assertEqual(Asignacion.objects.get(dia=0).jugador, self.berta)

    def test_una_semana_entrenada_no_se_borra(self):
        self.assertEqual(self.api.delete(f"/api/semanas/{self.semana.id}/").status_code, 403)


class ConsultaTests(Base):
    PERIODO = "desde=2026-11-01&hasta=2026-11-30"

    def setUp(self):
        super().setUp()
        self.guardar()

    def ver(self, ruta="", extra="", api=None):
        return (api or self.api).get(f"/api/asistencia/{ruta}?{self.PERIODO}{extra}")

    def test_solo_direccion_y_administracion(self):
        for rol, codigo in ((User.Role.ADMINISTRACION, 200), (User.Role.ENTRENADOR, 403)):
            api = APIClient()
            u = User.objects.create_user(username=str(rol), password="x", role=rol)
            api.force_authenticate(u)
            for ruta in ("", "excel/"):
                self.assertEqual(self.ver(ruta, api=api).status_code, codigo, (rol, ruta))

    def test_totales(self):
        d = self.ver().json()
        ana = next(j for j in d["jugadores"] if j["nombre"] == "Ana")
        carlos = next(j for j in d["jugadores"] if j["nombre"] == "Carlos")
        self.assertEqual((ana["dias"], ana["entrena"], ana["faltas"], ana["asistencia"]), (1, 1, 0, 100))
        self.assertEqual((carlos["entrena"], carlos["faltas"], carlos["asistencia"]), (0, 1, 0))
        blas = next(e for e in d["entrenadores"] if e["nombre"] == "Blas")
        self.assertEqual((blas["clases"], blas["minutos"]), (1, 90))

    def test_detalle_de_uno(self):
        d = self.ver("detalle/", f"&jugador={self.ana.id}").json()
        self.assertEqual([(s["fecha"], s["pista"], s["entrenador"]) for s in d], [("2026-11-09", 1, "Blas")])
        self.assertEqual(len(self.ver("detalle/", f"&entrenador={self.blas.id}").json()), 1)

    def test_un_dia_sin_entreno_no_cuenta_y_se_puede_devolver(self):
        def marcar(que, motivo=""):
            r = self.api.post("/api/asistencia/dia/", {
                "fecha": "2026-11-09", "que": que, "motivo": motivo}, format="json")
            self.assertEqual(r.status_code, 200, r.data)
        marcar("DIA", "Lluvia")
        self.assertEqual(self.ver().json()["jugadores"], [])
        dia = self.api.get("/api/asistencia/dia/?fecha=2026-11-09").json()
        self.assertEqual((dia["sin_entreno"], len(dia["jugadores"])), ("DIA", 4))
        self.assertIn("Lluvia", dia["cambios"][0]["texto"])
        marcar("TARDE")
        self.assertEqual(len(self.ver().json()["jugadores"]), 4)
        marcar("")
        self.assertEqual(len(self.ver().json()["jugadores"]), 4)

    def test_dia_que_aun_no_esta(self):
        d = self.api.get("/api/asistencia/dia/?fecha=2026-11-10").json()
        self.assertEqual((d["guardado"], d["anterior"]), (False, "2026-11-09"))

    def test_excel(self):
        r = self.ver("excel/")
        self.assertEqual(r.status_code, 200)
        wb = load_workbook(BytesIO(r.content))
        self.assertEqual(wb.sheetnames, [
            "Jugadores", "Entrenadores", "Parte jugadores", "Parte entrenadores (horas)",
            "Detalle jugadores", "Detalle entrenadores", "Días"])
        parte = {f[0]: f[1] for f in wb["Parte jugadores"].iter_rows(min_row=2, values_only=True)}
        self.assertEqual((parte["Ana"], parte["Dario"]), (1, "Sin pista"))
        horas = {f[0]: f[1] for f in wb["Parte entrenadores (horas)"].iter_rows(min_row=2, values_only=True)}
        self.assertEqual(horas["Blas"], 1.5)

    def test_periodos_que_no_valen(self):
        for q in ("", "desde=2026-11-30&hasta=2026-11-01", "desde=2025-01-01&hasta=2026-12-31"):
            self.assertEqual(self.api.get(f"/api/asistencia/?{q}").status_code, 400)


class FestivosYSatelitesTests(Base):
    def test_en_un_festivo_solo_cuenta_quien_se_puso_a_mano(self):
        Festivo.objects.create(fecha=LUNES, ambito="MANANA", nombre="Fiesta")
        self.guardar()
        self.assertEqual(self.filas(), {"Ana": ("ENTRENA", ""), "Berta": ("ENTRENA", "")})
        self.assertEqual(list(SesionEntrenador.objects.values_list("nombre", flat=True)), ["Blas"])

    def test_un_festivo_sin_cuadrante_no_sale_como_dia_que_falta(self):
        self.guardar()
        martes = LUNES + timedelta(days=1)
        self.assertIn(martes, informe.dias_sin_guardar(LUNES, martes))
        Festivo.objects.create(fecha=martes, ambito="DIA")
        self.assertEqual(informe.dias_sin_guardar(LUNES, martes), [])

    def test_indicar_el_satelite_despues_lo_pone_en_una_sola_linea(self):
        lunes = date(2026, 11, 30)
        self.semana = Semana.objects.get_or_create(fecha_inicio=lunes)[0]
        sats, _ = Sede.objects.get_or_create(nombre="Satélites", defaults={"es_satelite": True})
        pista, _ = Pista.objects.get_or_create(sede=sats, numero=3, defaults={"superficie": "TIERRA"})
        self.poner(self.ana, pista=pista)
        self.poner(self.berta, pista=pista)
        registro.guardar(lunes)
        self.assertEqual(SesionJugador.objects.get(nombre="Ana").sede, "Satélites")
        SateliteUsado.objects.create(fecha=lunes, bloque="MANANA", nombre="Mas Camarena")
        self.assertEqual(SesionJugador.objects.get(nombre="Ana").sede, "Mas Camarena")
        self.assertEqual(SesionEntrenador.objects.get(nombre="Blas").pistas, "Mas Camarena 3")
        self.assertEqual([c.texto for c in CambioDia.objects.all()],
                         ["Satélite por la mañana: Satélites → Mas Camarena"])


class PersonaTests(Base):
    PERIODO = "desde=2026-11-01&hasta=2026-11-30"

    def setUp(self):
        super().setUp()
        self.guardar()

    def ver(self, extra, ruta="persona/", periodo=None, api=None):
        return (api or self.api).get(f"/api/asistencia/{ruta}?{periodo or self.PERIODO}{extra}")

    def torneo_de(self, jugador, desde, hasta, certeza="CONFIRMADO", **kw):
        t = Torneo.objects.create(nombre=kw.pop("nombre", "Open"), fecha_inicio=desde, fecha_fin=hasta, **kw)
        Participante.objects.create(torneo=t, jugador=jugador, nombre=jugador.nombre, certeza=certeza)
        return t

    def test_solo_direccion_y_administracion(self):
        for rol, codigo in ((User.Role.ADMINISTRACION, 200), (User.Role.ENTRENADOR, 403)):
            api = APIClient()
            api.force_authenticate(User.objects.create_user(username=str(rol), password="x", role=rol))
            for ruta in ("personas/", "persona/", "persona/excel/"):
                r = self.ver(f"&jugador={self.ana.id}", ruta, api=api)
                self.assertEqual(r.status_code, codigo, (rol, ruta))

    def test_dias_entrenados_y_torneos(self):
        # Del jueves 12 al domingo 15.
        t = self.torneo_de(self.ana, date(2026, 11, 12), date(2026, 11, 15), lugar="Bétera")
        t.acompanantes.add(self.blas)
        d = self.ver(f"&jugador={self.ana.id}").json()
        r = d["resumen"]
        self.assertEqual((r["dias"], r["sesiones"], r["faltas"], r["torneos"], r["dias_torneo"]), (1, 1, 0, 1, 4))
        self.assertEqual((d["torneos"][0]["asistido"], d["torneos"][0]["acompanantes"]), (True, ["Blas"]))
        self.assertEqual(d["dias"][0], {"fecha": "2026-11-09", "que": "HECHO"})
        b = self.ver(f"&entrenador={self.blas.id}").json()
        self.assertEqual((b["resumen"]["minutos"], b["resumen"]["torneos"], b["resumen"]["dias_torneo"]), (90, 1, 4))

    def test_lo_que_no_cuenta_como_asistido(self):
        dia = date(2026, 11, 12)
        self.torneo_de(self.ana, dia, dia, certeza="PENDIENTE", nombre="Pendiente")
        self.torneo_de(self.ana, dia, dia, estado="POR_VALIDAR", nombre="Por validar")
        self.torneo_de(self.ana, dia, dia, estado="CANCELADO", nombre="Cancelado")
        self.torneo_de(self.ana, date(2026, 12, 2), date(2026, 12, 3), nombre="Fuera de fechas")
        d = self.ver(f"&jugador={self.ana.id}").json()
        self.assertEqual({(t["nombre"], t["asistido"]) for t in d["torneos"]},
                         {("Pendiente", False), ("Por validar", False)})
        self.assertEqual((d["resumen"]["torneos"], d["resumen"]["dias_torneo"]), (0, 0))

    def test_un_torneo_que_no_ha_empezado_no_sale(self):
        manana = timezone.localdate() + timedelta(days=1)
        self.torneo_de(self.ana, manana, manana)
        d = self.ver(f"&jugador={self.ana.id}",
                     periodo=f"desde={manana - timedelta(days=30)}&hasta={manana + timedelta(days=30)}").json()
        self.assertEqual(d["torneos"], [])

    def test_solo_fines_de_semana_y_previa(self):
        self.torneo_de(self.ana, date(2026, 11, 14), date(2026, 11, 22), solo_fines_semana=True)
        self.torneo_de(self.berta, date(2026, 11, 12), date(2026, 11, 13), qualy_inicio=date(2026, 11, 10))
        self.assertEqual(self.ver(f"&jugador={self.ana.id}").json()["resumen"]["dias_torneo"], 4)
        self.assertEqual(self.ver(f"&jugador={self.berta.id}").json()["resumen"]["dias_torneo"], 3)

    def test_faltar_por_un_torneo_no_es_falta(self):
        r = self.ver(f"&jugador={self.carlos.id}").json()["resumen"]
        self.assertEqual((r["faltas"], r["dias_torneo"], r["torneos"]), (0, 1, 0))

    def test_entrenar_en_fechas_de_torneo_cuenta_como_entreno(self):
        self.torneo_de(self.ana, LUNES, LUNES + timedelta(days=1))  # entrenó uno de los dos
        r = self.ver(f"&jugador={self.ana.id}").json()["resumen"]
        self.assertEqual((r["dias"], r["dias_torneo"], r["torneos"]), (1, 1, 1))
        t = self.ver(f"&jugador={self.ana.id}").json()["torneos"][0]
        self.assertEqual((t["dias"], t["en_el_club"]), (2, 1))

    def test_si_entreno_en_el_club_el_torneo_va_aparte_y_no_suma(self):
        for d in (1, 2):
            self.poner(self.ana, dia=d)
            self.guardar(LUNES + timedelta(days=d))
        t = self.torneo_de(self.ana, LUNES, LUNES + timedelta(days=6))
        t.acompanantes.add(self.blas)
        d = self.ver(f"&jugador={self.ana.id}").json()
        self.assertEqual((d["resumen"]["torneos"], d["resumen"]["dias_torneo"], d["resumen"]["dias"]), (0, 0, 3))
        self.assertEqual((d["torneos"][0]["dudoso"], d["torneos"][0]["asistido"]), (True, False))
        # Da igual qué trozo del torneo se mire.
        d = self.ver(f"&jugador={self.ana.id}", periodo="desde=2026-11-13&hasta=2026-11-30").json()
        self.assertTrue(d["torneos"][0]["dudoso"])
        self.assertEqual(d["resumen"]["dias_torneo"], 0)
        # Solo para jugadores: al entrenador que acompaña le sigue contando.
        self.assertEqual(self.ver(f"&entrenador={self.blas.id}").json()["resumen"]["torneos"], 1)

    def test_un_torneo_corto_es_dudoso_si_entreno_todos_sus_dias(self):
        self.torneo_de(self.ana, LUNES, LUNES)
        self.assertTrue(self.ver(f"&jugador={self.ana.id}").json()["torneos"][0]["dudoso"])

    def test_en_torneo_por_el_cuadrante_tampoco_es_falta(self):
        SesionJugador.objects.filter(nombre="Carlos").update(motivo="En torneo")
        self.assertEqual(self.ver(f"&jugador={self.carlos.id}").json()["resumen"]["faltas"], 0)

    def test_se_puede_elegir_a_quien_esta_de_baja_o_ya_no_tiene_ficha(self):
        self.torneo_de(self.ana, date(2026, 11, 12), date(2026, 11, 12))
        self.berta.activo = False
        self.berta.save()
        self.ana.delete()
        p = {(x["nombre"], x["tipo"]): x for x in self.ver("", "personas/").json()}
        self.assertTrue(p[("Berta", "jugador")]["baja"])
        self.assertIsNone(p[("Ana", "jugador")]["id"])
        d = self.ver("&jugador=&nombre=Ana").json()
        self.assertEqual((d["resumen"]["dias"], d["resumen"]["torneos"]), (1, 1))

    def test_errores(self):
        self.assertEqual(self.ver("").status_code, 400)
        self.assertEqual(self.ver("&jugador=999999").status_code, 404)

    def test_excel(self):
        self.torneo_de(self.ana, date(2026, 11, 12), date(2026, 11, 13), nombre="=Open")
        r = self.ver(f"&jugador={self.ana.id}", "persona/excel/")
        self.assertEqual(r.status_code, 200)
        wb = load_workbook(BytesIO(r.content))
        self.assertEqual(wb.sheetnames, ["Resumen", "Entrenamientos", "Torneos"])
        self.assertEqual((wb["Torneos"]["C2"].value, wb["Torneos"]["C2"].data_type), ("=Open", "s"))
        self.assertEqual(wb["Entrenamientos"]["K2"].value, "Blas")
        self.assertEqual(self.ver(f"&entrenador={self.blas.id}", "persona/excel/").status_code, 200)
