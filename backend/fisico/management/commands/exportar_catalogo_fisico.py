"""Escribe los dos Excel que se le pasan al fisio con lo que hay ahora en la
base de datos: la lista de lesiones y los tests de movilidad."""
from pathlib import Path

from django.core.management.base import BaseCommand

from fisico.catalogo import exportar_lesiones, exportar_movilidad


class Command(BaseCommand):
    help = "Exporta la lista de lesiones y la plantilla de movilidad a Excel."

    def add_arguments(self, parser):
        parser.add_argument("carpeta", help="Dónde dejar los dos .xlsx")

    def handle(self, carpeta, **opts):
        d = Path(carpeta)
        d.mkdir(parents=True, exist_ok=True)
        lesiones = d / "Lista de lesiones - borrador para el fisio.xlsx"
        movilidad = d / "Tests de movilidad - plantilla para el fisio.xlsx"
        exportar_lesiones(lesiones)
        exportar_movilidad(movilidad)
        self.stdout.write(f"{lesiones}\n{movilidad}")
