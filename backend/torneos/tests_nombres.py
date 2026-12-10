"""En torneos manda el nombre de la ficha (10/12/2026): corregirlo en la ficha
lo corrige en el calendario, y lo que se apuntó con otro nombre se enseña con
el de la ficha."""
from importlib import import_module

from django.apps import apps as django_apps
from django.test import TestCase
from rest_framework.test import APIClient

from academy.models import Coach, Entrenador, Jugador, ResponsableJugador
from users.models import ArchivoMigracion, User

from .models import Participante, Torneo

migracion = import_module("torneos.migrations.0017_nombre_de_la_ficha")


class NombreDeLaFichaTests(TestCase):
    def setUp(self):
        self.blas = Entrenador.objects.create(nombre="Blas")
        self.silvia = Jugador.objects.create(nombre="Shiying Xia 14 Silvia", entrenador_responsable=self.blas)
        ResponsableJugador.objects.create(jugador=self.silvia, entrenador=self.blas, prioridad=1)
        self.u_dir = User.objects.create_user(username="dir", password="x", role=User.Role.SUPERADMIN)
        self.u_pablo = User.objects.create_user(username="pablo", password="x", role=User.Role.COACH)
        Coach.objects.create(nombre="Pablo", user=self.u_pablo).entrenadores.set([self.blas])
        self.navidad = Torneo.objects.create(nombre="Gran Premio Navidad", fecha_inicio="2026-12-23",
                                             fecha_fin="2026-12-30")
        self.warriors = Torneo.objects.create(nombre="Warriors Tour", fecha_inicio="2027-01-05",
                                              fecha_fin="2027-01-10")
        self.p1 = Participante.objects.create(torneo=self.navidad, jugador=self.silvia, nombre=self.silvia.nombre)
        self.p2 = Participante.objects.create(torneo=self.warriors, jugador=self.silvia, nombre=self.silvia.nombre)

    def api(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def nombres_en_calendario(self):
        r = self.api(self.u_dir).get("/api/torneos/", {"desde": "2026-12-01"})
        self.assertEqual(r.status_code, 200)
        return {t["nombre"]: [j["nombre"] for j in t["jugadores"]] for t in r.data}

    def test_corregir_la_ficha_corrige_el_calendario(self):
        r = self.api(self.u_dir).patch(f"/api/jugadores/{self.silvia.id}/", {"nombre": "Shiying Xia Silvia"},
                                       format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(set(Participante.objects.values_list("nombre", flat=True)), {"Shiying Xia Silvia"})
        self.assertEqual(self.nombres_en_calendario(),
                         {"Gran Premio Navidad": ["Shiying Xia Silvia"], "Warriors Tour": ["Shiying Xia Silvia"]})

    def test_guardar_otra_cosa_de_la_ficha_no_toca_los_torneos(self):
        Participante.objects.filter(pk=self.p1.pk).update(nombre="Como estaba")
        self.silvia.save(update_fields=["entrenador_responsable"])
        self.assertEqual(Participante.objects.get(pk=self.p1.pk).nombre, "Como estaba")

    def test_lo_guardado_con_otro_nombre_se_ensena_con_el_de_la_ficha(self):
        # Un nombre viejo que se quedó sin poner al día (cambio masivo, sin señal).
        Jugador.objects.filter(pk=self.silvia.pk).update(nombre="Shiying Xia Silvia")
        calendario = self.nombres_en_calendario()
        self.assertEqual(calendario["Gran Premio Navidad"], ["Shiying Xia Silvia"])
        r = self.api(self.u_dir).get(f"/api/torneos/{self.navidad.id}/")
        self.assertEqual([p["nombre"] for p in r.data["participantes"]], ["Shiying Xia Silvia"])

    def test_si_el_nombre_nuevo_ya_esta_en_ese_torneo_esa_fila_se_queda(self):
        Participante.objects.create(torneo=self.navidad, nombre="Shiying Xia Silvia")  # apuntada a mano, sin ficha
        self.silvia.nombre = "Shiying Xia Silvia"
        self.silvia.save()
        self.assertEqual(Participante.objects.get(pk=self.p1.pk).nombre, "Shiying Xia 14 Silvia")
        self.assertEqual(Participante.objects.get(pk=self.p2.pk).nombre, "Shiying Xia Silvia")

    def test_al_apuntar_con_ficha_manda_su_nombre_y_no_se_repite(self):
        Participante.objects.filter(pk=self.p1.pk).update(nombre="Silvia (vieja)")
        c = self.api(self.u_pablo)
        r = c.post("/api/torneos-participantes/", {"torneo": self.navidad.id, "jugador": self.silvia.id},
                   format="json")
        self.assertEqual(r.status_code, 400, r.data)
        self.assertIn("ya está apuntado", str(r.data))
        otro = Torneo.objects.create(nombre="Champions Cup", fecha_inicio="2027-01-16", fecha_fin="2027-01-18")
        r = c.post("/api/torneos-participantes/", {"torneo": otro.id, "jugador": self.silvia.id,
                                                    "nombre": "Otro nombre"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(Participante.objects.get(pk=r.data["id"]).nombre, "Shiying Xia 14 Silvia")

    def test_apuntar_varios_salta_a_quien_estaba_con_otro_nombre(self):
        Participante.objects.filter(pk=self.p1.pk).update(nombre="Silvia (vieja)")
        r = self.api(self.u_pablo).post("/api/torneos-participantes/apuntar/",
                                        {"torneo": self.navidad.id, "jugadores": [self.silvia.id]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["apuntados"], 0)
        self.assertEqual(self.navidad.participantes.count(), 1)

    def test_fusionar_no_duplica_a_quien_estaba_con_otro_nombre(self):
        Participante.objects.filter(pk=self.p2.pk).update(nombre="Silvia (vieja)")
        r = self.api(self.u_dir).post(f"/api/torneos/{self.navidad.id}/fusionar/", {"con": self.warriors.id},
                                      format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(list(self.navidad.participantes.values_list("jugador_id", flat=True)), [self.silvia.id])

    def test_deshacer_no_devuelve_el_nombre_viejo(self):
        c = self.api(self.u_pablo)
        r = c.patch(f"/api/torneos-participantes/{self.p1.id}/", {"detalle": "va en coche"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.silvia.nombre = "Shiying Xia Silvia"
        self.silvia.save()
        r = c.post("/api/torneos-cambios/deshacer/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        p = Participante.objects.get(pk=self.p1.pk)
        self.assertEqual((p.nombre, p.detalle), ("Shiying Xia Silvia", ""))

    def test_la_migracion_los_pone_al_dia_y_se_puede_deshacer(self):
        Jugador.objects.filter(pk=self.silvia.pk).update(nombre="Shiying Xia Silvia")
        sin_ficha = Participante.objects.create(torneo=self.navidad, nombre="Ximo Mínguez")
        migracion.poner_al_dia(django_apps, None)
        self.assertEqual(Participante.objects.get(pk=self.p1.pk).nombre, "Shiying Xia Silvia")
        self.assertEqual(Participante.objects.get(pk=self.p2.pk).nombre, "Shiying Xia Silvia")
        self.assertEqual(Participante.objects.get(pk=sin_ficha.pk).nombre, "Ximo Mínguez")
        self.assertEqual(ArchivoMigracion.objects.filter(migracion=migracion.NOMBRE).count(), 2)
        migracion.deshacer(django_apps, None)
        self.assertEqual(set(Participante.objects.filter(jugador=self.silvia).values_list("nombre", flat=True)),
                         {"Shiying Xia 14 Silvia"})
        self.assertFalse(ArchivoMigracion.objects.filter(migracion=migracion.NOMBRE).exists())
