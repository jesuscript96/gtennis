"""Convierte las faltas por lesión de antes (sin lesión) en lesiones por
especificar, para que el fisio las clasifique y haya historial desde el
principio. Junta las faltas de un mismo jugador separadas por `--hueco` días
o menos. No avisa a nadie. Sin --aplicar solo cuenta."""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from fisico.lesiones import HUECO, es_alto_rendimiento
from fisico.models import Lesion
from scheduling.models import AusenciaJugador, SubtipoAusencia


class Command(BaseCommand):
    help = "Agrupa las faltas por lesión sin lesión en lesiones por especificar."

    def add_arguments(self, parser):
        parser.add_argument("--hueco", type=int, default=HUECO)
        parser.add_argument("--aplicar", action="store_true")

    def handle(self, hueco=HUECO, aplicar=False, **opts):
        hoy = timezone.localdate()
        faltas = (AusenciaJugador.objects.filter(subtipo=SubtipoAusencia.LESION, lesion__isnull=True)
                  .select_related("jugador__escuela").order_by("jugador_id", "fecha_inicio"))
        grupos, actual = [], None
        for f in faltas:
            if not es_alto_rendimiento(f.jugador):
                continue
            if actual and actual["jugador"] == f.jugador_id and (f.fecha_inicio - actual["fin"]).days <= hueco:
                actual["faltas"].append(f)
                actual["fin"] = max(actual["fin"], f.fecha_fin)
            else:
                actual = {"jugador": f.jugador_id, "ini": f.fecha_inicio, "fin": f.fecha_fin, "faltas": [f]}
                grupos.append(actual)
        with transaction.atomic():
            for g in grupos:
                # Si la última falta acabó hace más de `hueco` días, ya volvió.
                alta = g["fin"] + timedelta(days=1) if (hoy - g["fin"]).days > hueco else None
                lesion = Lesion.objects.create(jugador_id=g["jugador"], fecha_inicio=g["ini"], fecha_alta=alta,
                                               origen=Lesion.Origen.HISTORICO)
                AusenciaJugador.objects.filter(pk__in=[f.pk for f in g["faltas"]]).update(lesion=lesion)
            abiertas = sum(1 for g in grupos if (hoy - g["fin"]).days <= hueco)
            self.stdout.write(f"{sum(len(g['faltas']) for g in grupos)} faltas → {len(grupos)} lesiones "
                              f"({abiertas} siguen abiertas).")
            if not aplicar:
                transaction.set_rollback(True)
                self.stdout.write("Prueba: no se ha guardado nada (añade --aplicar).")
