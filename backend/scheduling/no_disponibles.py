"""Pistas no disponibles (21/12/2026).

Una pista que un día, en una franja o el día entero, no se puede usar: las
rápidas del Resort, que el club ocupa algunos lunes de 10:30 a 12:30, o una
pista que no se usa porque llueve un poco. Las ponen dirección, Administración
y los head coaches (`academy.permissions.cierra_pistas`).

El motor no mete a nadie en ellas (`engine.service.generate`). Si al cerrarla
ya había gente puesta, se puede recolocar: cada pista se muda entera, con sus
jugadores y su entrenador, a otra libre de la misma franja; lo demás del
cuadrante no se toca.
"""
from datetime import date, timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import SAFE_METHODS, BasePermission
from rest_framework.response import Response

from academy.models import Jugador, Pista, PistaNoDisponible, Turno
from academy.permissions import cierra_pistas

from .models import Asignacion, Semana

DIAS_TXT = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


class CierraPistas(BasePermission):
    message = "Solo dirección, Administración y los head coaches marcan pistas no disponibles."

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        if request.method in SAFE_METHODS:
            return True
        return cierra_pistas(request.user)


def _semana_y_dia(fecha):
    """(Semana o None, día 0-5) de una fecha; el domingo no tiene cuadrante."""
    dia = fecha.weekday()
    if dia > 5:
        return None, dia
    return Semana.objects.filter(fecha_inicio=fecha - timedelta(days=dia)).first(), dia


def _nombre(j):
    return (j.nombre or str(j)).strip()


def afectados(cierres):
    """Quién está puesto en estas pistas a la hora en que no se pueden usar:
    [{cierre, semana, dia, fecha, turno, turno_codigo, pista, pista_numero,
    sede, jugadores, entrenador}], una entrada por pista y franja."""
    out = []
    for c in cierres:
        semana, dia = _semana_y_dia(c.fecha)
        if semana is None:
            continue
        filas = Asignacion.objects.filter(semana=semana, dia=dia, pista_id=c.pista_id)
        if c.turno_id:
            filas = filas.filter(turno_id=c.turno_id)
        por_turno = {}
        for a in filas.select_related("jugador", "entrenador", "turno", "pista__sede").order_by(
                "turno__orden", "pk"):
            por_turno.setdefault(a.turno_id, []).append(a)
        for filas_t in por_turno.values():
            a0 = filas_t[0]
            out.append({
                "cierre": c.id, "semana": semana.id, "dia": dia,
                "fecha": c.fecha.isoformat(), "turno": a0.turno_id,
                "turno_codigo": a0.turno.codigo, "pista": a0.pista_id,
                "pista_numero": a0.pista.numero, "sede": a0.pista.sede.nombre,
                "jugadores": [_nombre(a.jugador) for a in filas_t],
                "entrenador": next((str(a.entrenador) for a in filas_t if a.entrenador_id), None),
            })
    return out


def _destino(semana, dia, turno, pista, filas, superficies, nivel_solo_tierra):
    """La pista libre a la que se muda la de `filas`, o (None, motivo)."""
    from engine.service import pista_cerrada, superficie_del_dia

    fecha = semana.fecha_inicio + timedelta(days=dia)
    necesitan = {s for s in (superficie_del_dia(a.jugador, fecha, superficies, nivel_solo_tierra)
                             for a in filas) if s}
    if len(necesitan) > 1:
        return None, "en esa pista hay quien necesita tierra y quien necesita resina"
    necesita = next(iter(necesitan), None)
    # Los invitados y quien no va a Satélites, solo en el Resort (como el motor).
    ids = [a.jugador_id for a in filas]
    solo_resort = Jugador.objects.filter(id__in=ids).filter(
        Q(invitaciones__isnull=False) | Q(solo_resort=True)).exists()
    usadas = set(Asignacion.objects.filter(semana=semana, dia=dia, turno=turno)
                 .values_list("pista_id", flat=True))
    cerradas = {p for _t, p in PistaNoDisponible.del_dia(fecha, [turno.id])}
    candidatas = []
    for p in Pista.objects.filter(activa=True, sede__activa=True).select_related("sede"):
        if p.id == pista.id or p.id in usadas or p.id in cerradas:
            continue
        # Ni a una que a esa hora no hay (el sábado en M2, solo la 1-4 del Resort).
        if pista_cerrada(dia, turno.codigo, p):
            continue
        if necesita and p.superficie != necesita:
            continue
        if p.sede.es_satelite and (solo_resort or turno.bloque == Turno.Bloque.TARDE):
            continue
        if len(filas) > (p.sede.densidad_max or p.sede.densidad_default):
            continue
        candidatas.append(p)
    if not candidatas:
        motivo = "no queda ninguna pista libre"
        if necesita:
            motivo += f" de {necesita.lower()}"
        return None, motivo + " en esa franja"
    # Primero en la misma sede; luego tierra, como el motor, salvo quien
    # necesita otra (la resina, solo para quien la necesita); luego por orden.
    candidatas.sort(key=lambda p: (p.sede_id != pista.sede_id,
                                   p.superficie != (necesita or "TIERRA"),
                                   p.sede.es_satelite, p.sede.orden_desbordamiento, p.numero))
    return candidatas[0], None


def recolocar(cierres, usuario=None):
    """Muda cada pista con gente de `cierres` a una libre de la misma franja.
    Devuelve {movidas: [...], sin_sitio: [...]}."""
    from engine.service import cargar_superficies

    from .historial import registrar
    from .models import ConfiguracionMotor

    cfg = ConfiguracionMotor.objects.first()
    nivel_solo_tierra = getattr(cfg, "nivel_solo_tierra", 0) if cfg else 0
    superficies = cargar_superficies()
    movidas, sin_sitio, fotos = [], [], set()
    todos = afectados(cierres)

    def descripcion(semana_id):
        """«Recolocar las pistas 7 y 8 (M2, lunes)», para Deshacer."""
        suyos = [af for af in todos if af["semana"] == semana_id]
        pistas = sorted({af["pista_numero"] for af in suyos})
        cuando = sorted({(af["dia"], af["turno_codigo"]) for af in suyos})
        dias = sorted({d for d, _t in cuando})
        texto = (f"la pista {pistas[0]}" if len(pistas) == 1 else
                 "las pistas " + ", ".join(map(str, pistas[:-1])) + f" y {pistas[-1]}")
        franjas = ", ".join(dict.fromkeys(t for _d, t in cuando))
        return (f"Recolocar {texto} ({franjas}, "
                f"{', '.join(DIAS_TXT[d] for d in dias)}): no disponible")

    for af in todos:
        semana = Semana.objects.get(pk=af["semana"])
        turno = Turno.objects.get(pk=af["turno"])
        pista = Pista.objects.select_related("sede").get(pk=af["pista"])
        filas = list(Asignacion.objects.filter(
            semana=semana, dia=af["dia"], turno=turno, pista=pista).select_related("jugador__division"))
        if not filas:
            continue
        nueva, motivo = _destino(semana, af["dia"], turno, pista, filas, superficies,
                                 nivel_solo_tierra)
        if nueva is None:
            sin_sitio.append({**af, "motivo": motivo})
            continue
        if semana.id not in fotos:
            registrar(semana.id, descripcion(semana.id), usuario)
            fotos.add(semana.id)
        Asignacion.objects.filter(pk__in=[a.pk for a in filas]).update(pista=nueva)
        movidas.append({**af, "a_pista": nueva.id, "a_pista_numero": nueva.numero,
                        "a_sede": nueva.sede.nombre, "a_superficie": nueva.superficie})
    return {"movidas": movidas, "sin_sitio": sin_sitio}


class PistaNoDisponibleSerializer(serializers.ModelSerializer):
    pista_numero = serializers.IntegerField(source="pista.numero", read_only=True)
    pista_superficie = serializers.CharField(source="pista.superficie", read_only=True)
    sede = serializers.CharField(source="pista.sede.nombre", read_only=True)
    turno_codigo = serializers.SerializerMethodField()
    motivo_txt = serializers.CharField(source="get_motivo_display", read_only=True)
    creada_por_nombre = serializers.SerializerMethodField()

    class Meta:
        model = PistaNoDisponible
        fields = ["id", "pista", "pista_numero", "pista_superficie", "sede", "fecha", "turno",
                  "turno_codigo", "motivo", "motivo_txt", "nota", "creada_por_nombre",
                  "created_at"]
        read_only_fields = ["creada_por_nombre", "created_at"]

    def get_turno_codigo(self, obj):
        return obj.turno.codigo if obj.turno_id else None

    def get_creada_por_nombre(self, obj):
        u = obj.creada_por
        if u is None:
            return None
        return (u.get_full_name() or u.username).strip()


def payload_del_dia(fecha):
    """Lo que necesita el cuadrante de un día: las pistas cerradas."""
    return PistaNoDisponibleSerializer(
        PistaNoDisponible.objects.filter(fecha=fecha).select_related(
            "pista__sede", "turno", "creada_por"), many=True).data


class PistaNoDisponibleViewSet(viewsets.ModelViewSet):
    """GET ?desde=&hasta= (por defecto, de hoy en adelante) o ?fecha=.
    POST con varias pistas, días y franjas de una vez. DELETE una."""

    serializer_class = PistaNoDisponibleSerializer
    permission_classes = [CierraPistas]
    http_method_names = ["get", "post", "delete", "head", "options"]

    def get_queryset(self):
        qs = PistaNoDisponible.objects.select_related("pista__sede", "turno", "creada_por")
        p = self.request.query_params
        if p.get("fecha"):
            return qs.filter(fecha=p["fecha"])
        qs = qs.filter(fecha__gte=p.get("desde") or timezone.localdate())
        if p.get("hasta"):
            qs = qs.filter(fecha__lte=p["hasta"])
        return qs

    def list(self, request, *args, **kwargs):
        cierres = list(self.get_queryset())
        datos = PistaNoDisponibleSerializer(cierres, many=True).data
        gente = {}
        for af in afectados(cierres):
            gente.setdefault(af["cierre"], []).append(af)
        for d in datos:
            d["afectados"] = gente.get(d["id"], [])
        return Response(datos)

    def create(self, request, *args, **kwargs):
        d = request.data
        pistas = list(Pista.objects.filter(id__in=d.get("pistas") or []).select_related("sede"))
        if not pistas:
            raise ValidationError({"error": "Elige al menos una pista."})
        try:
            fechas = sorted({date.fromisoformat(f) for f in d.get("fechas") or []})
        except (TypeError, ValueError):
            raise ValidationError({"error": "Alguna fecha no es válida."})
        if not fechas:
            raise ValidationError({"error": "Elige al menos un día."})
        hoy = timezone.localdate()
        if fechas[0] < hoy:
            raise ValidationError({"error": "No se puede cerrar una pista en un día que ya ha pasado."})
        if any(f.weekday() == 6 for f in fechas):
            raise ValidationError({"error": "Los domingos no hay entrenamiento."})
        turnos = list(Turno.objects.filter(id__in=d.get("turnos") or []))
        motivo = d.get("motivo") or PistaNoDisponible.Motivo.OCUPADA
        if motivo not in PistaNoDisponible.Motivo.values:
            raise ValidationError({"error": "Ese motivo no existe."})
        nota = (d.get("nota") or "").strip()[:200]
        creados = []
        with transaction.atomic():
            for f in fechas:
                for p in pistas:
                    ya = PistaNoDisponible.objects.filter(fecha=f, pista=p)
                    if not turnos:
                        # El día entero sustituye a las franjas sueltas.
                        if ya.filter(turno__isnull=True).exists():
                            continue
                        ya.delete()
                        creados.append(PistaNoDisponible.objects.create(
                            pista=p, fecha=f, motivo=motivo, nota=nota, creada_por=request.user))
                        continue
                    if ya.filter(turno__isnull=True).exists():
                        continue
                    for t in turnos:
                        if ya.filter(turno=t).exists():
                            continue
                        creados.append(PistaNoDisponible.objects.create(
                            pista=p, fecha=f, turno=t, motivo=motivo, nota=nota,
                            creada_por=request.user))
        return Response({
            "creados": PistaNoDisponibleSerializer(creados, many=True).data,
            "afectados": afectados(creados),
        }, status=201)

    @action(detail=False, methods=["post"])
    def recolocar(self, request):
        """{ids: [...]}: muda a otra pista libre a quien está en esas."""
        cierres = list(PistaNoDisponible.objects.filter(id__in=request.data.get("ids") or []))
        if not cierres:
            raise ValidationError({"error": "No hay ninguna pista que recolocar."})
        with transaction.atomic():
            return Response(recolocar(cierres, request.user))
