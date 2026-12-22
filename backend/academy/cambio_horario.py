"""Cambio de horario por fechas (22/12/2026): del día X al día Y el alumno
entrena con otro horario, y al acabar vuelve solo al habitual."""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated

from .models import CambioHorario, CambioHorarioDia, Jugador, Turno
from .permissions import es_administracion, es_coach, es_direccion
from .scope import jugadores_visibles

MAX_DIAS = 366
DOMINGO = 6


def horarios_cambiados(fecha):
    """{jugador: (turno mañana, turno tarde, entrena mañana, entrena tarde)} de
    quien ese día tiene otro horario. Es la forma que usa el motor."""
    return {
        f.cambio.jugador_id: (f.turno_manana_id, f.turno_tarde_id,
                              f.entrena_manana, f.entrena_tarde)
        for f in CambioHorarioDia.objects.filter(
            dia=fecha.weekday(), cambio__fecha_inicio__lte=fecha,
            cambio__fecha_fin__gte=fecha,
        ).select_related("cambio")
    }


def cambios_de_la_semana(jugador, lunes):
    """{día: fila del cambio} de un alumno en la semana que empieza `lunes`."""
    out = {}
    for f in CambioHorarioDia.objects.filter(
        cambio__jugador=jugador, cambio__fecha_inicio__lte=lunes + timedelta(days=5),
        cambio__fecha_fin__gte=lunes,
    ).select_related("cambio", "turno_manana", "turno_tarde"):
        fecha = lunes + timedelta(days=f.dia)
        if f.cambio.fecha_inicio <= fecha <= f.cambio.fecha_fin:
            out[f.dia] = f
    return out


def _bloque(entrena, turno):
    if not entrena:
        return "no entrena"
    return turno.codigo if turno else "la que salga"


def resumen_dia(f):
    from engine.service import hay_entrenamiento

    texto = f"mañana: {_bloque(f.entrena_manana, f.turno_manana)}"
    if hay_entrenamiento(f.dia, Turno.Bloque.TARDE):
        texto += f" · tarde: {_bloque(f.entrena_tarde, f.turno_tarde)}"
    return texto


class CambioHorarioDiaSerializer(serializers.ModelSerializer):
    class Meta:
        model = CambioHorarioDia
        fields = ["dia", "entrena_manana", "turno_manana", "entrena_tarde", "turno_tarde"]

    def validate(self, d):
        for bloque, codigos, nombre in (("manana", ("M1", "M2"), "mañana"),
                                        ("tarde", ("T1", "T2"), "tarde")):
            turno = d.get(f"turno_{bloque}")
            if turno and turno.codigo not in codigos:
                raise ValidationError({"error": f"{turno.codigo} no es una franja de {nombre}."})
            # «No entrena» y una franja a la vez no se entiende.
            if not d.get(f"entrena_{bloque}", True):
                d[f"turno_{bloque}"] = None
        return d


class CambioHorarioSerializer(serializers.ModelSerializer):
    dias = CambioHorarioDiaSerializer(many=True)
    creado_por_nombre = serializers.SerializerMethodField()
    dias_cerrados = serializers.SerializerMethodField()

    class Meta:
        model = CambioHorario
        fields = ["id", "jugador", "fecha_inicio", "fecha_fin", "nota", "dias",
                  "creado_por_nombre", "created_at", "dias_cerrados"]
        read_only_fields = ["created_at"]

    def get_creado_por_nombre(self, obj):
        u = obj.creado_por
        return (u.get_full_name() or u.username).strip() if u else None

    def get_dias_cerrados(self, obj):
        """Días del cambio cuyo cuadrante ya está cerrado: esos no se mueven
        solos, hay que tocarlos a mano."""
        from scheduling.corte import dias_cerrados

        return dias_cerrados(obj.fecha_inicio, obj.fecha_fin)

    def validate(self, d):
        inst = self.instance
        jugador = d.get("jugador") or inst.jugador
        ini = d.get("fecha_inicio") or inst.fecha_inicio
        fin = d.get("fecha_fin") or inst.fecha_fin
        if inst is not None and jugador != inst.jugador:
            raise ValidationError({"error": "El cambio es de otro jugador."})
        if fin < ini:
            raise ValidationError({"error": "La fecha final no puede ser anterior a la inicial."})
        if fin < timezone.localdate():
            raise ValidationError({"error": "Esas fechas ya han pasado."})
        if (fin - ini).days >= MAX_DIAS:
            raise ValidationError({"error": "Como mucho un año. Si es para siempre, cambia su horario habitual."})
        if jugador.invitaciones.exists():
            raise ValidationError({"error": "Los días de un invitado se cambian en Invitados."})
        otro = CambioHorario.objects.filter(
            jugador=jugador, fecha_inicio__lte=fin, fecha_fin__gte=ini,
        ).exclude(pk=inst.pk if inst else None).first()
        if otro:
            raise ValidationError({"error": (
                f"Ya tiene otro cambio de horario del {otro.fecha_inicio:%d/%m} al "
                f"{otro.fecha_fin:%d/%m}. Cámbialo o quítalo antes.")})
        filas = d.get("dias")
        if filas is not None or inst is None:
            dentro = {(ini + timedelta(days=i)).weekday() for i in range(min(7, (fin - ini).days + 1))}
            por_dia = {f["dia"]: f for f in filas or [] if f["dia"] in dentro}
            if not por_dia:
                raise ValidationError({"error": "En esas fechas no hay ningún día de entrenamiento."})
            d["dias"] = list(por_dia.values())
        return d

    def _guardar_dias(self, cambio, filas):
        cambio.dias.all().delete()
        CambioHorarioDia.objects.bulk_create(
            CambioHorarioDia(cambio=cambio, **f) for f in filas)

    @transaction.atomic
    def create(self, d):
        filas = d.pop("dias")
        cambio = super().create(d)
        self._guardar_dias(cambio, filas)
        return cambio

    @transaction.atomic
    def update(self, inst, d):
        filas = d.pop("dias", None)
        inst = super().update(inst, d)
        if filas is not None:
            self._guardar_dias(inst, filas)
        return CambioHorario.objects.get(pk=inst.pk)


class CambioHorarioViewSet(viewsets.ModelViewSet):
    """GET ?jugador=<id> (de hoy en adelante; ?todos=1, también los pasados).
    Los ve quien ve al jugador; los pone quien cambia su horario habitual:
    dirección y los head coaches."""

    serializer_class = CambioHorarioSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        qs = CambioHorario.objects.filter(
            jugador__in=jugadores_visibles(self.request.user, base=Jugador.objects.all()),
        ).select_related("creado_por").prefetch_related("dias")
        p = self.request.query_params
        if p.get("jugador", "").isdigit():
            qs = qs.filter(jugador_id=p["jugador"])
        if self.action == "list" and not p.get("todos"):
            qs = qs.filter(fecha_fin__gte=timezone.localdate())
        return qs

    def _assert_puede(self, jugador):
        user = self.request.user
        if es_administracion(user) or not (es_direccion(user) or es_coach(user)):
            raise PermissionDenied(
                "El horario del jugador lo cambian su head coach o dirección.")
        if not jugadores_visibles(user, base=Jugador.objects.all()).filter(pk=jugador.pk).exists():
            raise PermissionDenied("No tienes acceso a este jugador.")

    def perform_create(self, serializer):
        self._assert_puede(serializer.validated_data["jugador"])
        serializer.save(creado_por=self.request.user)

    def perform_update(self, serializer):
        self._assert_puede(serializer.instance.jugador)
        serializer.save()

    def perform_destroy(self, inst):
        """Si ya ha empezado se corta ayer, para que quede lo que pasó."""
        self._assert_puede(inst.jugador)
        hoy = timezone.localdate()
        if inst.fecha_fin < hoy:
            raise ValidationError({"error": "Ese cambio de horario ya ha pasado."})
        if inst.fecha_inicio < hoy:
            inst.fecha_fin = hoy - timedelta(days=1)
            inst.save(update_fields=["fecha_fin"])
        else:
            inst.delete()
