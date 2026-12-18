"""18/12/2026: en la ficha, los contactos de los padres y los del jugador por
separado, y a quién va cada cosa. Lo que había es de los padres y a ellos va
todo mientras nadie elija otra cosa."""
from django.core import mail

from academy.models import Entrenador, Jugador
from users.models import Funcion
from whatsapp.models import ContactoEntrenador

from . import informes
from .models import DatosInforme, Informe
from .tests_head_coach_envia import Base as _Base


class Base(_Base):
    def setUp(self):
        super().setUp()
        Jugador.objects.filter(pk=self.ana.pk).update(
            email="madre@x.es", telefono="600112233", email_jugador="ana@x.es", telefono_jugador="611223344")
        DatosInforme.objects.create(jugador=self.ana, email_2="padre@x.es")

    def url(self, j):
        return f"/api/jugadores/{j.id}/envios/"

    def elegir(self, u, j, **datos):
        return self.api(u).put(self.url(j), datos, format="json")

    def correos(self, que="informes", j=None):
        j = Jugador.objects.select_related("datos_informe").get(pk=(j or self.ana).pk)
        return [d["email"] for d in informes.destinatarios_propuestos(j, que)]


class AQuienTests(Base):
    def test_si_nadie_elige_va_a_los_padres(self):
        self.assertEqual((self.ana.informes_a, self.ana.calendarios_a), ("PADRES", "PADRES"))
        for que in ("informes", "calendarios"):
            self.assertEqual(self.correos(que), ["madre@x.es", "padre@x.es"])

    def test_informes_y_calendarios_por_separado(self):
        self.assertEqual(self.elegir(self.dir, self.ana, calendarios_a="JUGADOR").status_code, 200)
        self.assertEqual(self.correos("calendarios"), ["ana@x.es"])
        self.assertEqual(self.correos("informes"), ["madre@x.es", "padre@x.es"])
        self.elegir(self.dir, self.ana, informes_a="AMBOS")
        self.assertEqual(self.correos("informes"), ["madre@x.es", "padre@x.es", "ana@x.es"])

    def test_el_mismo_correo_no_se_repite(self):
        Jugador.objects.filter(pk=self.ana.pk).update(email_jugador="Madre@x.es", informes_a="AMBOS")
        self.assertEqual(self.correos(), ["madre@x.es", "padre@x.es"])

    def test_al_jugador_sin_correo_no_va_a_los_padres(self):
        Jugador.objects.filter(pk=self.ana.pk).update(email_jugador="", informes_a="JUGADOR")
        self.assertEqual(self.correos(), [])
        inf = self.informe(self.ana)
        Informe.objects.filter(pk=inf.pk).update(destinatarios=[])
        r = self.api(self.dir).post(f"/api/informes/{inf.id}/enviar/", {}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("correo del jugador", r.json()["detail"])
        self.assertEqual(mail.outbox, [])

    def test_lo_aprobado_y_sin_enviar_cambia_de_destinatario(self):
        inf = self.informe(self.ana)
        self.elegir(self.u_patricio, self.ana, informes_a="JUGADOR")
        r = self.api(self.dir).post(f"/api/informes/{inf.id}/enviar/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(mail.outbox[0].to, ["ana@x.es"])

    def test_corregir_el_correo_del_jugador_no_toca_el_de_los_padres(self):
        Jugador.objects.filter(pk=self.ana.pk).update(informes_a="JUGADOR")
        inf = self.informe(self.ana)
        r = self.api(self.dir).post(f"/api/informes/{inf.id}/correo-familia/",
                                    {"destinatarios": [{"email": "ana2@x.es", "quien": "Jugador"}]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.ana = Jugador.objects.get(pk=self.ana.pk)
        self.assertEqual((self.ana.email_jugador, self.ana.email, self.ana.datos_informe.email_2),
                         ("ana2@x.es", "madre@x.es", "padre@x.es"))
        # Y al revés: corregir el de los padres no toca el suyo.
        Jugador.objects.filter(pk=self.ana.pk).update(informes_a="PADRES")
        self.api(self.dir).post(f"/api/informes/{inf.id}/correo-familia/",
                                {"destinatarios": [{"email": "madre2@x.es", "quien": "Familia"}]}, format="json")
        self.ana = Jugador.objects.get(pk=self.ana.pk)
        self.assertEqual((self.ana.email_jugador, self.ana.email), ("ana2@x.es", "madre2@x.es"))

    def test_el_que_se_escribe_al_aprobar_se_guarda_donde_toca(self):
        Jugador.objects.filter(pk=self.leo.pk).update(informes_a="JUGADOR")
        leo = Jugador.objects.get(pk=self.leo.pk)
        self.assertEqual(informes.guardar_correos_en_ficha(leo, [{"email": ""}, {"email": "leo@x.es", "quien": ""}]), 1)
        leo.refresh_from_db()
        self.assertEqual((leo.email, leo.email_jugador), ("", "leo@x.es"))
        informes.guardar_correos_en_ficha(self.sin, [{"email": "casa@x.es", "quien": "Familia"},
                                                     {"email": "sin@x.es", "quien": "Jugador"}])
        self.sin.refresh_from_db()
        self.assertEqual((self.sin.email, self.sin.email_jugador), ("casa@x.es", "sin@x.es"))


class QuienEligeTests(Base):
    def test_su_entrenador_elige_sin_ver_los_contactos(self):
        r = self.api(self.u_patricio).get(self.url(self.ana))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.data["contactos"])
        self.assertEqual(r.data["hay"], {"padres": {"correo": True, "telefono": True},
                                         "jugador": {"correo": True, "telefono": True}})
        self.assertNotIn("x.es", r.content.decode())
        self.assertEqual(self.elegir(self.u_patricio, self.ana, informes_a="AMBOS").data["informes_a"], "AMBOS")
        self.assertEqual(self.elegir(self.u_patricio, self.ana, email="otro@x.es").status_code, 403)
        self.assertEqual(Jugador.objects.get(pk=self.ana.pk).email, "madre@x.es")

    def test_el_de_otro_grupo_no(self):
        self.assertEqual(self.api(self.u_patricio).get(self.url(self.leo)).status_code, 403)
        self.assertEqual(self.elegir(self.u_patricio, self.leo, informes_a="JUGADOR").status_code, 403)
        self.assertEqual(self.elegir(self.pablo, self.ana, informes_a="JUGADOR").status_code, 403)

    def test_el_head_coach_cambia_tambien_los_contactos(self):
        r = self.elegir(self.santi, self.ana, telefono_jugador="622334455", email_2="")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.data["contactos"]["telefono_jugador"], r.data["contactos"]["email_2"]), ("622334455", ""))
        self.assertEqual(self.elegir(self.santi, self.ana, email_jugador="ana@").status_code, 400)
        self.assertEqual(self.elegir(self.santi, self.ana, informes_a="ABUELA").status_code, 400)

    def test_tardes_quien_coordina_y_quien_le_evalua(self):
        from .models import AsignacionInforme

        Jugador.objects.filter(pk=self.nino.pk).update(entrenador_responsable=None)
        self.assertEqual(self.api(self.alberto).get(self.url(self.nino)).status_code, 403)
        a = AsignacionInforme.objects.create(jugador=self.nino, evaluador=self.alberto)
        r = self.elegir(self.alberto, self.nino, informes_a="AMBOS")
        self.assertEqual((r.status_code, r.data["contactos"]), (200, None))
        a.delete()
        Funcion.objects.create(usuario=self.alberto, codigo="COORDINA_TARDES")
        u = type(self.alberto).objects.get(pk=self.alberto.pk)
        self.assertEqual(self.elegir(u, self.nino, email_jugador="nino@x.es").status_code, 200)
        self.assertEqual(self.api(u).get(self.url(self.ana)).status_code, 403)  # solo los de tardes

    def test_la_ficha_lleva_los_dos(self):
        r = self.api(self.dir).patch(f"/api/jugadores/{self.ana.id}/", {"email_jugador": "", "calendarios_a": "AMBOS"},
                                     format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.data["telefono"], r.data["telefono_jugador"], r.data["email"], r.data["email_jugador"],
                          r.data["calendarios_a"]), ("600112233", "611223344", "madre@x.es", "", "AMBOS"))
        # El entrenador sigue sin recibir los contactos en su lista.
        self.assertNotIn("x.es", self.api(self.u_patricio).get("/api/jugadores/").content.decode())


class PestanaTests(Base):
    """La pestaña «Contactos y envíos» de Jugadores."""

    def lista(self, u):
        r = self.api(u).get("/api/jugadores/envios/")
        self.assertEqual(r.status_code, 200, r.content)
        return {x["jugador"]: x for x in r.json()}

    def test_cada_uno_los_que_puede_elegir(self):
        from .models import AsignacionInforme

        todos = self.lista(self.dir)
        self.assertLessEqual({self.ana.id, self.leo.id, self.nino.id}, set(todos))
        for u in (self.dir, self.santi, self.pablo, self.u_patricio, self.alberto):
            suyos = self.lista(u)
            for pk in todos:
                # La lista y la ficha de uno dicen lo mismo: si sale, se puede, y con los mismos datos.
                r = self.api(u).get(f"/api/jugadores/{pk}/envios/")
                self.assertEqual(r.status_code, 200 if pk in suyos else 403, (u.username, pk))
                if pk in suyos:
                    self.assertEqual(r.json()["contactos"], suyos[pk]["contactos"])
        self.assertIn(self.ana.id, self.lista(self.u_patricio))
        self.assertNotIn(self.leo.id, self.lista(self.u_patricio))
        Jugador.objects.filter(pk=self.nino.pk).update(entrenador_responsable=None)
        self.assertNotIn(self.nino.id, self.lista(self.alberto))
        self.assertNotIn(self.nino.id, self.lista(self.santi))  # sin entrenador, pero de tardes
        AsignacionInforme.objects.create(jugador=self.nino, evaluador=self.alberto)
        self.assertIn(self.nino.id, self.lista(self.alberto))

    def test_el_entrenador_no_recibe_los_contactos(self):
        r = self.api(self.u_patricio).get("/api/jugadores/envios/")
        self.assertNotIn("x.es", r.content.decode())
        self.assertNotIn("600112233", r.content.decode())
        fila = self.lista(self.santi)[self.ana.id]
        self.assertEqual((fila["contactos"]["email"], fila["circuito"], fila["entrenador"]),
                         ("madre@x.es", "alto_rendimiento", self.patricio.nombre))

    def test_el_segundo_telefono_de_los_padres(self):
        r = self.elegir(self.santi, self.ana, telefono="", telefono_2="633 44 55 66")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.data["contactos"]["telefono_2"], r.data["hay"]["padres"]["telefono"]), ("633 44 55 66", True))
        # Se propone también en WhatsApp, sin usarlo solo.
        fila = next(f for f in self.api(self.dir).get("/api/whatsapp/familias/").data if f["jugador"] == self.ana.id)
        self.assertEqual((fila["sugeridos"], fila["contactos"]), (["+34 633 44 55 66"], []))

    def test_un_preparador_no_tiene_a_nadie(self):
        u = type(self.alberto).objects.create_user("prepa", password="x", role="PREPARADOR")
        self.assertEqual(self.lista(u), {})


class FichaEntrenadorTests(Base):
    """Su correo es el de su usuario y su móvil, el de WhatsApp."""

    def url_e(self, e):
        return f"/api/entrenadores/{e.id}/"

    def test_direccion_los_pone_en_la_ficha(self):
        r = self.api(self.dir).patch(self.url_e(self.patricio), {"email": "pat@x.es", "telefono": "600 11 22 33"},
                                     format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.data["email"], r.data["telefono"]), ("pat@x.es", "+34 600 11 22 33"))
        self.u_patricio.refresh_from_db()
        self.assertEqual(self.u_patricio.email, "pat@x.es")
        c = ContactoEntrenador.objects.get(entrenador=self.patricio)
        self.assertEqual((c.telefono, c.acepta), ("34600112233", False))
        # Guardar la ficha sin tocarlo no le quita el permiso.
        ContactoEntrenador.objects.update(acepta=True)
        self.api(self.dir).patch(self.url_e(self.patricio), {"telefono": "+34 600 11 22 33"}, format="json")
        self.assertTrue(ContactoEntrenador.objects.get().acepta)
        self.assertEqual(self.api(self.dir).patch(self.url_e(self.patricio), {"telefono": ""}, format="json").data["telefono"], "")
        self.assertFalse(ContactoEntrenador.objects.exists())

    def test_lo_que_no_vale(self):
        r = self.api(self.dir).patch(self.url_e(self.patricio), {"telefono": "961814655"}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.api(self.dir).patch(self.url_e(self.mario), {"email": "m@x.es"}, format="json")
        self.assertEqual(r.status_code, 400)  # Mario no tiene usuario
        self.assertIn("usuario", str(r.data))

    def test_quien_los_ve_y_quien_los_cambia(self):
        self.api(self.dir).patch(self.url_e(self.patricio), {"email": "pat@x.es"}, format="json")
        # Su head coach los ve y guarda lo demás, pero no los cambia.
        r = self.api(self.santi).patch(self.url_e(self.patricio), {"email": "pat@x.es", "telefono": "",
                                                                   "disponibilidad_notas": "x"}, format="json")
        self.assertEqual((r.status_code, r.data["email"]), (200, "pat@x.es"))
        self.assertEqual(self.api(self.santi).patch(self.url_e(self.patricio), {"email": "z@x.es"},
                                                    format="json").status_code, 403)
        self.assertEqual(self.api(self.santi).patch(self.url_e(self.patricio), {"telefono": "600112233"},
                                                    format="json").status_code, 403)
        # Él ve los suyos, y no los de un compañero.
        otro = Entrenador.objects.create(nombre="Otro", user=self.alberto)
        self.santi.coach.entrenadores.add(otro)
        lista = {e["id"]: e for e in self.api(self.u_patricio).get("/api/entrenadores/").data["results"]}
        self.assertEqual(lista[self.patricio.id]["email"], "pat@x.es")
        self.assertTrue(all("email" not in e for i, e in lista.items() if i != self.patricio.id))
