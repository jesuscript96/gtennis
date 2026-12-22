"""A qué satélite se fue (22/12/2026).

El cuadrante solo dice «Satélites». Quien toca el cuadrante indica cuál se usó,
de una vez para toda la mañana (o la tarde) y, si hubo dos, pista a pista. La
app lo pide con una ventana el mismo día; los días pasados sin indicar quedan
marcados en el cuadrante y en el listado.
"""
import io
import re
from collections import defaultdict
from datetime import date, timedelta

from django.db import transaction
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from academy.models import Pista, Turno
from academy.permissions import TocaCuadrante, toca_cuadrante, ve_cuadrante

from .models import Asignacion, SateliteUsado

HABITUALES = ["Sta. Bárbara", "Poli Bétera", "Mas Camarena"]
# Desde aquí todo va a «Satélites» sin distinguir; antes cada uno era su sede.
INICIO = date(2026, 11, 23)
MAX_DIAS = 400
SIN_INDICAR = "sin"


def generica(sede):
    """¿Es la sede «Satélites», la que no dice cuál?"""
    return sede.es_satelite and bool(re.search(r"sat[eé]lite", sede.nombre, re.I))


class Usados:
    """Lo indicado entre dos fechas, leído de una vez."""

    def __init__(self, desde, hasta):
        self.filas = {
            (u.fecha, u.bloque, u.pista_id): u
            for u in SateliteUsado.objects.filter(
                fecha__gte=desde, fecha__lte=hasta).select_related("puesto_por")}

    def nombre(self, fecha, bloque, pista):
        """El satélite de esa pista, o None si no es satélite o no se sabe."""
        if not pista.sede.es_satelite:
            return None
        if not generica(pista.sede):
            return pista.sede.nombre
        u = (self.filas.get((fecha, bloque, pista.id))
             or self.filas.get((fecha, bloque, None)))
        return u.nombre if u else None


def satelite_de(asignacion, cache):
    """El satélite de una asignación. `cache` guarda lo indicado por semana."""
    if not asignacion.pista.sede.es_satelite:
        return None
    if asignacion.semana_id not in cache:
        lunes = asignacion.semana.fecha_inicio
        cache[asignacion.semana_id] = (lunes, Usados(lunes, lunes + timedelta(days=5)))
    lunes, usados = cache[asignacion.semana_id]
    return usados.nombre(lunes + timedelta(days=asignacion.dia),
                         asignacion.turno.bloque, asignacion.pista)


def van_a_satelites(desde, hasta):
    """[(fecha, asignación, satélite o None)] de quien fue a «Satélites» entre
    esas fechas. Quien tiene falta en esa franja no cuenta: no fue."""
    from .serializers import falta_de

    desde = max(desde, INICIO)
    filas = (Asignacion.objects
             .filter(pista__sede__es_satelite=True,
                     semana__fecha_inicio__gte=desde - timedelta(days=6),
                     semana__fecha_inicio__lte=hasta)
             .select_related("semana", "turno", "pista__sede", "jugador", "entrenador")
             .order_by("semana__fecha_inicio", "dia", "turno__orden", "pista__numero",
                       "jugador__nombre"))
    usados, faltas, out = Usados(desde, hasta), {}, []
    for a in filas:
        fecha = a.semana.fecha_inicio + timedelta(days=a.dia)
        if not (desde <= fecha <= hasta) or falta_de(a, faltas) is not None:
            continue
        out.append((fecha, a, usados.nombre(fecha, a.turno.bloque, a.pista)))
    return out


def opciones():
    """Los tres de siempre y los que se hayan escrito alguna vez."""
    otros = (SateliteUsado.objects.exclude(nombre__in=HABITUALES)
             .order_by("nombre").values_list("nombre", flat=True).distinct())
    return HABITUALES + list(otros)


def payload_del_dia(fecha):
    """Quién va a satélites ese día y a cuál, por bloque. Solo salen los
    bloques en los que va alguien. `falta_indicar`: alguna pista no se sabe y
    el día ya ha llegado."""
    bloques = {}
    for _f, a, nombre in van_a_satelites(fecha, fecha):
        if not generica(a.pista.sede):
            continue
        b = bloques.setdefault(a.turno.bloque, {"pistas": {}, "jugadores": {}, "sin": False})
        p = b["pistas"].setdefault(a.pista_id, {
            "id": a.pista_id, "numero": a.pista.numero, "nombre": None, "jugadores": []})
        if a.jugador.nombre not in p["jugadores"]:
            p["jugadores"].append(a.jugador.nombre)
        b["jugadores"][a.jugador_id] = a.jugador.nombre
        b["sin"] = b["sin"] or nombre is None
    if not bloques:
        return {"fecha": fecha, "opciones": [], "bloques": []}
    usados, llegado, salida = Usados(fecha, fecha).filas, fecha <= timezone.localdate(), []
    for bloque in Turno.Bloque.values:
        b = bloques.get(bloque)
        if b is None:
            continue
        general = usados.get((fecha, bloque, None))
        for p in b["pistas"].values():
            suya = usados.get((fecha, bloque, p["id"]))
            p["nombre"] = suya.nombre if suya else None
        u = general.puesto_por if general else None
        salida.append({
            "bloque": bloque,
            "nombre": general.nombre if general else None,
            "puesto_por": (u.get_full_name() or u.username).strip() if u else None,
            "pistas": sorted(b["pistas"].values(), key=lambda p: p["numero"]),
            "jugadores": sorted(b["jugadores"].values()),
            "sin_indicar": b["sin"],
            "falta_indicar": b["sin"] and llegado,
        })
    return {"fecha": fecha, "opciones": opciones(), "bloques": salida}


def dias_sin_indicar(semana):
    """Los días de la semana (0 = lunes), hasta hoy, con algún satélite sin
    indicar."""
    lunes = semana.fecha_inicio
    hasta = min(lunes + timedelta(days=5), timezone.localdate())
    if hasta < lunes:
        return []
    return sorted({(f - lunes).days for f, _a, nombre in van_a_satelites(lunes, hasta)
                   if nombre is None})


def _fecha(valor):
    try:
        return date.fromisoformat(str(valor))
    except ValueError:
        raise ValidationError({"error": "Fecha no válida."})


def _limpio(valor):
    """El nombre escrito, igualado a uno que ya exista («mas camarena»)."""
    nombre = " ".join(str(valor or "").split())
    if len(nombre) > 80:
        raise ValidationError({"error": "El nombre del satélite es demasiado largo."})
    return next((o for o in opciones() if o.casefold() == nombre.casefold()), nombre)


class SateliteUsadoViewSet(viewsets.ViewSet):
    """GET ?desde=&hasta=&satelite=&q=: el listado (`excel/`, en Excel).
    GET dia/?fecha= y pendientes/ (hoy). POST {fecha, bloque, nombre, pistas}
    lo indica entero: lo que no venga en `pistas` va al satélite general, y sin
    nombre se borra lo indicado."""

    permission_classes = [TocaCuadrante]

    def _filas(self, request):
        if not ve_cuadrante(request.user):
            raise PermissionDenied("No ves el cuadrante.")
        p, hoy = request.query_params, timezone.localdate()
        hasta = min(_fecha(p["hasta"]) if p.get("hasta") else hoy, hoy)
        desde = max(_fecha(p["desde"]) if p.get("desde") else hoy.replace(day=1), INICIO)
        if (hasta - desde).days > MAX_DIAS:
            raise ValidationError({"error": "Como mucho un año de una vez."})
        satelite, q = p.get("satelite") or "", (p.get("q") or "").strip().casefold()
        filas = []
        for fecha, a, nombre in van_a_satelites(desde, hasta):
            if satelite and (nombre or SIN_INDICAR) != satelite:
                continue
            if q and q not in a.jugador.nombre.casefold():
                continue
            filas.append({
                "id": a.id, "fecha": fecha, "turno": a.turno.codigo, "bloque": a.turno.bloque,
                "jugador": a.jugador_id, "jugador_nombre": a.jugador.nombre,
                "entrenador": a.entrenador.nombre if a.entrenador_id else None,
                "pista": a.pista.numero, "satelite": nombre,
            })
        filas.sort(key=lambda f: f["fecha"], reverse=True)
        return desde, hasta, filas

    def list(self, request):
        desde, hasta, filas = self._filas(request)
        # Días de entreno por jugador y satélite: quien va a M1 y M2 cuenta una vez.
        dias = defaultdict(set)
        for f in filas:
            dias[f["satelite"]].add((f["fecha"], f["jugador"]))
        return Response({
            "desde": desde, "hasta": hasta, "opciones": opciones(), "filas": filas,
            "totales": [{"satelite": s, "jugadores_dia": len(v),
                         "dias": len({fecha for fecha, _j in v})}
                        for s, v in sorted(dias.items(), key=lambda x: (x[0] is None, x[0] or ""))],
        })

    @action(detail=False, methods=["get"])
    def excel(self, request):
        from openpyxl import Workbook
        from openpyxl.styles import Font

        desde, hasta, filas = self._filas(request)
        libro = Workbook()
        hoja = libro.active
        hoja.title = "Satélites"
        hoja.append(["Fecha", "Franja", "Jugador", "Satélite", "Pista", "Entrenador"])
        for f in filas:
            hoja.append([f["fecha"], f["turno"], f["jugador_nombre"],
                         f["satelite"] or "Sin indicar", f["pista"], f["entrenador"] or ""])
            hoja.cell(hoja.max_row, 1).number_format = "DD/MM/YYYY"
            # Un nombre escrito a mano que empiece por «=» no es una fórmula.
            for celda in hoja[hoja.max_row]:
                if celda.data_type == "f":
                    celda.data_type = "s"
        for celda in hoja[1]:
            celda.font = Font(bold=True)
        for col, ancho in zip("ABCDEF", (12, 8, 32, 22, 8, 24)):
            hoja.column_dimensions[col].width = ancho
        hoja.freeze_panes = "A2"
        hoja.auto_filter.ref = hoja.dimensions
        salida = io.BytesIO()
        libro.save(salida)
        r = HttpResponse(salida.getvalue(), content_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))
        r["Content-Disposition"] = f'attachment; filename="satelites-{desde}-a-{hasta}.xlsx"'
        return r

    @action(detail=False, methods=["get"])
    def dia(self, request):
        return Response(payload_del_dia(_fecha(request.query_params.get("fecha"))))

    @action(detail=False, methods=["get"])
    def pendientes(self, request):
        """Lo que falta por indicar HOY, para la ventana. Solo a quien puede
        contestarla."""
        hoy = timezone.localdate()
        if not toca_cuadrante(request.user):
            return Response({"fecha": hoy, "opciones": [], "bloques": []})
        d = payload_del_dia(hoy)
        return Response({**d, "bloques": [b for b in d["bloques"] if b["falta_indicar"]]})

    @transaction.atomic
    def create(self, request):
        d = request.data
        fecha, bloque = _fecha(d.get("fecha")), d.get("bloque")
        if bloque not in Turno.Bloque.values:
            raise ValidationError({"error": "Elige mañana o tarde."})
        if fecha < INICIO:
            raise ValidationError({"error": "Antes del 23/11/2026 el satélite ya sale en la sede."})
        nombre = _limpio(d.get("nombre"))
        propias = d.get("pistas") or {}
        if not isinstance(propias, dict):
            raise ValidationError({"error": "Las pistas no son válidas."})
        try:
            propias = {int(k): _limpio(v) for k, v in propias.items() if _limpio(v)}
        except (TypeError, ValueError):
            raise ValidationError({"error": "Las pistas no son válidas."})
        if propias and not nombre:
            raise ValidationError({"error": "Elige el satélite."})
        validas = {p.id for p in Pista.objects.filter(id__in=propias).select_related("sede")
                   if generica(p.sede)}
        if validas != set(propias):
            raise ValidationError({"error": "Esa pista no es de Satélites."})

        quedan = {None: nombre} if nombre else {}
        quedan.update({p: n for p, n in propias.items() if n != nombre})
        suyas = SateliteUsado.objects.filter(fecha=fecha, bloque=bloque)
        for u in suyas:
            if u.pista_id not in quedan:
                u.delete()
        for pista_id, n in quedan.items():
            SateliteUsado.objects.update_or_create(
                fecha=fecha, bloque=bloque, pista_id=pista_id,
                defaults={"nombre": n, "puesto_por": request.user})
        return Response(payload_del_dia(fecha))
