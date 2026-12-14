"""El correo de la familia de un informe ya aprobado (14/12/2026): antes, si se
aprobaba sin correo, no había manera de enviarlo. Ahora se pone en el informe
(quien puede enviarlo) o en la ficha del jugador, y la ficha manda: al
cambiarla, los informes aprobados y sin enviar van a los correos nuevos."""
from django.core import mail
from django.utils import timezone

from .models import DatosInforme, Informe
from .tests_head_coach_envia import Base


class CorreoFamiliaTests(Base):
    def sin_correo(self, jugador):
        inf = self.informe(jugador)
        Informe.objects.filter(pk=inf.pk).update(destinatarios=[])
        inf.refresh_from_db()
        return inf

    def poner(self, user, inf, destinatarios):
        return self.api(user).post(f"/api/informes/{inf.id}/correo-familia/", {"destinatarios": destinatarios},
                                   format="json")

    def test_sin_correo_no_se_puede_enviar(self):
        inf = self.sin_correo(self.ana)
        r = self.api(self.dir).get(f"/api/informes/{inf.id}/")
        self.assertEqual(r.json()["para_familia"], [])
        r = self.api(self.dir).post(f"/api/informes/{inf.id}/enviar/", {}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("correo de la familia", r.json()["detail"])

    def test_poner_el_correo_en_el_informe_y_enviar(self):
        inf = self.sin_correo(self.ana)
        r = self.poner(self.dir, inf, [{"email": " madre@example.com ", "quien": "Madre"},
                                       {"email": "padre@example.com", "quien": ""}])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual([d["email"] for d in r.json()["para_familia"]], ["madre@example.com", "padre@example.com"])
        # Queda también en la ficha.
        self.ana.refresh_from_db()
        self.assertEqual(self.ana.email, "madre@example.com")
        datos = DatosInforme.objects.get(jugador=self.ana)
        self.assertEqual((datos.quien_1, datos.email_2), ("Madre", "padre@example.com"))
        r = self.api(self.dir).post(f"/api/informes/{inf.id}/enviar/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(mail.outbox[-1].to, ["madre@example.com", "padre@example.com"])

    def test_correo_no_valido(self):
        inf = self.sin_correo(self.ana)
        r = self.poner(self.dir, inf, [{"email": "madre@", "quien": ""}])
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.poner(self.dir, inf, []).status_code, 400)

    def test_solo_quien_puede_enviarlo(self):
        inf = self.sin_correo(self.ana)
        nuevo = [{"email": "madre@example.com", "quien": ""}]
        # Su entrenador y el head coach de otro color, no (o ni lo ven: 404).
        self.assertIn(self.poner(self.u_patricio, inf, nuevo).status_code, (403, 404))
        self.assertIn(self.poner(self.pablo, inf, nuevo).status_code, (403, 404))
        self.assertEqual(self.poner(self.santi, inf, nuevo).status_code, 200)  # el de su color

    def test_solo_informes_aprobados(self):
        inf = self.informe(self.ana, estado="PENDIENTE")
        r = self.poner(self.dir, inf, [{"email": "madre@example.com", "quien": ""}])
        self.assertEqual(r.status_code, 400)

    def test_sin_correo_en_el_informe_sale_con_el_de_la_ficha(self):
        inf = self.sin_correo(self.ana)
        self.ana.email = "ficha@example.com"
        self.ana.save()
        r = self.api(self.dir).get(f"/api/informes/{inf.id}/")
        self.assertEqual([d["email"] for d in r.json()["para_familia"]], ["ficha@example.com"])
        r = self.api(self.dir).post(f"/api/informes/{inf.id}/enviar/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(mail.outbox[-1].to, ["ficha@example.com"])
        inf.refresh_from_db()
        self.assertEqual([d["email"] for d in inf.destinatarios], ["ficha@example.com"])

    def test_cambiar_la_ficha_cambia_los_informes_sin_enviar(self):
        pendiente = self.informe(self.ana)
        enviado = self.informe(self.ana)
        Informe.objects.filter(pk=enviado.pk).update(enviado_en=timezone.now())
        r = self.api(self.dir).patch(f"/api/jugadores/{self.ana.id}/",
                                     {"email": "nueva@example.com", "email_2": "otra@example.com"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["email"], r.json()["email_2"]), ("nueva@example.com", "otra@example.com"))
        pendiente.refresh_from_db()
        enviado.refresh_from_db()
        self.assertEqual([d["email"] for d in pendiente.destinatarios], ["nueva@example.com", "otra@example.com"])
        self.assertEqual(enviado.destinatarios, [{"email": "familia@example.com", "quien": "Madre"}])
        # Quitar el segundo de la ficha lo quita del informe.
        self.api(self.dir).patch(f"/api/jugadores/{self.ana.id}/", {"email_2": ""}, format="json")
        pendiente.refresh_from_db()
        self.assertEqual([d["email"] for d in pendiente.destinatarios], ["nueva@example.com"])

    def test_tocar_otra_cosa_de_la_ficha_no_cambia_el_informe(self):
        inf = self.informe(self.ana)
        self.api(self.dir).patch(f"/api/jugadores/{self.ana.id}/", {"notas": "zurda"}, format="json")
        inf.refresh_from_db()
        self.assertEqual(inf.destinatarios, [{"email": "familia@example.com", "quien": "Madre"}])

    def test_ficha_de_tardes_tambien(self):
        inf = self.informe(self.nino)
        r = self.api(self.dir).patch(f"/api/tardes/jugadores/{self.nino.id}/", {"email": "nino@example.com"},
                                     format="json")
        self.assertEqual(r.status_code, 200, r.content)
        inf.refresh_from_db()
        self.assertEqual([d["email"] for d in inf.destinatarios], ["nino@example.com"])

    def test_resumen_cuenta_el_de_la_ficha(self):
        inf = self.sin_correo(self.ana)
        Informe.objects.filter(pk=inf.pk).update(reunion_hecha_en=timezone.now())
        fila = lambda: next(j for c in self.api(self.dir).get("/api/informes/resumen/").json()["circuitos"]  # noqa: E731
                            for j in c["jugadores"] if j["id"] == self.ana.id)
        self.assertTrue(fila()["sin_email"])
        self.ana.email = "ficha@example.com"
        self.ana.save()
        self.assertFalse(fila()["sin_email"])
        self.assertTrue(fila()["lista"])
