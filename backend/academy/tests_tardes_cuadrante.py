"""Competición de tardes no sale en el cuadrante (15/12/2026).
Run: python manage.py test academy.tests_tardes_cuadrante"""
from datetime import date, time
from importlib import import_module

from django.apps import apps
from django.test import TestCase
from rest_framework.test import APIClient

from academy.models import Division, Entrenador, Escuela, Jugador, Pista, Sede, Turno
from engine.service import generate
from scheduling.models import Asignacion, Semana
from users.models import User

LUNES = date(2026, 9, 14)


class TardesFueraDelCuadranteTests(TestCase):
    def setUp(self):
        self.api = APIClient()
        self.dir = User.objects.create_user(username="direccion", password="x", role=User.Role.SUPERADMIN)
        self.api.force_authenticate(self.dir)
        self.tardes = Escuela.objects.create(nombre="Tardes (prueba)", solo_informes=True)
        self.ar = Escuela.objects.create(nombre="AR (prueba)")
        Jugador.objects.update(activo=False)  # los que siembran las migraciones
        Sede.objects.update(activa=False)
        sede = Sede.objects.create(nombre="Prueba", densidad_default=2, densidad_max=2, activa=True)
        for n in (1, 2):
            Pista.objects.create(sede=sede, numero=n, superficie="TIERRA")
        Turno.objects.exclude(codigo="M1").update(activo=False)
        Turno.objects.get_or_create(codigo="M1", defaults={
            "nombre": "M1", "bloque": Turno.Bloque.MANANA, "hora_inicio": time(8, 30),
            "hora_fin": time(10, 0), "orden": 1})
        self.semana, _ = Semana.objects.get_or_create(fecha_inicio=LUNES)

    def nuevo(self, nombre, escuela):
        r = self.api.post("/api/jugadores/", {"nombre": nombre, "escuela": escuela.id, "activo": True},
                          format="json")
        self.assertEqual(r.status_code, 201, r.content)
        return Jugador.objects.get(pk=r.json()["id"])

    def en_banquillo(self):
        d = self.api.get(f"/api/semanas/{self.semana.id}/panel/?dia=0").json()
        return {j["nombre"] for g in d["por_entrenador"] + d["sin_entrenador"] for j in g["jugadores"]}

    def test_alta_desde_jugadores_no_entra_al_cuadrante(self):
        mateo = self.nuevo("Mateo Tardes", self.tardes)
        ana, bea = self.nuevo("Ana AR", self.ar), self.nuevo("Bea AR", self.ar)
        self.assertEqual((mateo.activo, ana.activo, bea.activo), (False, True, True))
        nivel = Division.objects.order_by("nivel").first() or Division.objects.create(nivel=1)
        Jugador.objects.filter(pk__in=[mateo.pk, ana.pk, bea.pk]).update(division=nivel)
        Entrenador.objects.create(nombre="Blas")
        generate(self.semana, dias=[0])
        self.assertEqual(set(Asignacion.objects.values_list("jugador__nombre", flat=True)), {"Ana AR", "Bea AR"})
        self.assertEqual(self.en_banquillo(), {"Ana AR", "Bea AR"})

    def test_pasar_a_tardes_le_saca_y_volver_le_mete(self):
        ana = self.nuevo("Ana", self.ar)
        url = f"/api/jugadores/{ana.id}/"
        self.api.patch(url, {"escuela": self.tardes.id}, format="json")
        ana.refresh_from_db()
        self.assertFalse(ana.activo)
        # Marcarle «Activo» sin cambiarle de escuela no le mete.
        self.api.patch(url, {"activo": True}, format="json")
        ana.refresh_from_db()
        self.assertFalse(ana.activo)
        self.api.patch(url, {"escuela": self.ar.id, "activo": True}, format="json")
        ana.refresh_from_db()
        self.assertTrue(ana.activo)

    def test_guardar_solo_un_campo_tambien_lo_aplica(self):
        j = self.nuevo("Lía", self.tardes)
        Jugador.objects.filter(pk=j.pk).update(activo=True)
        j.refresh_from_db()
        j.notas = "x"
        j.save(update_fields=["notas"])
        j.refresh_from_db()
        self.assertEqual((j.notas, j.activo), ("x", False))

    def test_en_jugadores_salen_al_elegir_su_escuela(self):
        self.nuevo("Mateo Tardes", self.tardes)
        self.nuevo("Ana AR", self.ar)
        baja = self.nuevo("Baja AR", self.ar)
        Jugador.objects.filter(pk=baja.pk).update(activo=False)

        def lista(q=""):
            d = self.api.get(f"/api/jugadores/{q}").json()
            return {j["nombre"] for j in (d["results"] if isinstance(d, dict) else d)}

        self.assertEqual(lista(), {"Ana AR"})
        self.assertEqual(lista(f"?escuela={self.tardes.id}"), {"Mateo Tardes"})
        self.assertEqual(lista(f"?escuela={self.ar.id}"), {"Ana AR"})

    def test_un_invitado_de_tardes_entra_los_dias_aprobados(self):
        from academy.models import Invitado
        from academy.views import _aplicar_ficha

        ent = Entrenador.objects.create(nombre="Blas")
        Jugador.objects.create(nombre="Ana", escuela=self.ar, entrenador_responsable=ent)
        inv = Invitado.objects.create(nombre="Leo", entrenador_solicitante=ent, escuela=self.tardes)
        _aplicar_ficha(inv)
        j = Invitado.objects.get(pk=inv.pk).jugador_creado
        self.assertEqual((j.activo, j.escuela), (True, self.ar))

    def test_migracion_desactiva_solo_a_los_de_tardes(self):
        a, b = self.nuevo("Mateo", self.tardes), self.nuevo("Ana", self.ar)
        Jugador.objects.filter(pk=a.pk).update(activo=True)
        import_module("academy.migrations.0072_tardes_sin_cuadrante").desactivar(apps, None)
        a.refresh_from_db(), b.refresh_from_db()
        self.assertEqual((a.activo, b.activo), (False, True))
