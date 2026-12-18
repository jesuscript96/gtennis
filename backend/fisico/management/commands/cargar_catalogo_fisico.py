"""Carga en la base de datos los Excel que devuelve el fisio corregidos.

    manage.py cargar_catalogo_fisico --lesiones lista.xlsx --movilidad tests.xlsx
Sin --aplicar solo dice lo que haría. Lo que ya no está en el Excel se
desactiva, no se borra."""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from fisico.catalogo import cargar, leer_lesiones, leer_movilidad, modelos_actuales


class Command(BaseCommand):
    help = "Carga la lista de lesiones y/o los tests de movilidad desde los Excel del fisio."

    def add_arguments(self, parser):
        parser.add_argument("--lesiones")
        parser.add_argument("--movilidad")
        parser.add_argument("--aplicar", action="store_true")

    def handle(self, lesiones=None, movilidad=None, aplicar=False, **opts):
        if not lesiones and not movilidad:
            raise CommandError("Pasa --lesiones, --movilidad o los dos.")
        datos = {}
        try:
            if lesiones:
                datos.update(leer_lesiones(lesiones))
            if movilidad:
                datos.update(leer_movilidad(movilidad))
        except (ValueError, KeyError) as e:
            raise CommandError(str(e))
        with transaction.atomic():
            resumen = cargar(modelos_actuales(), **datos)
            self.stdout.write(", ".join(f"{k}: {v}" for k, v in resumen.items()))
            if not aplicar:
                transaction.set_rollback(True)
                self.stdout.write("Prueba: no se ha guardado nada (añade --aplicar).")
