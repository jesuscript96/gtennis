"""API de Físico: lesiones, tests físicos y movilidad (17/12/2026).

Quién:
- El equipo físico (fisio, preparadores y dirección) ve todo, especifica las
  lesiones y mete tests y valoraciones de movilidad.
- Head coaches y entrenadores ven las lesiones de sus jugadores y pueden
  decir que ya entrenan.
Solo jugadores de Alto rendimiento.
"""
from datetime import date

from django.db import transaction
from django.db.models import Prefetch, Q
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from academy.models import Jugador
from academy.permissions import equipo_fisico, ve_lesiones
from academy.scope import jugadores_alto_rendimiento, jugadores_visibles
from scheduling.models import AusenciaJugador

from . import lesiones as L
from . import serializers as S
from .models import Lesion, Medicion, SesionTests, ValoracionMovilidad


def _nombre(user):
    return user.get_full_name() or user.username


def _fecha(valor, campo="fecha"):
    try:
        return date.fromisoformat(str(valor))
    except (TypeError, ValueError):
        raise ValidationError({campo: "Fecha no válida (AAAA-MM-DD)."})


def jugadores_ar():
    """Los de Alto rendimiento de ahora: activos, sin baja, ni de tardes ni invitados."""
    hoy = timezone.localdate()
    return (jugadores_alto_rendimiento()
            .filter(Q(fecha_baja__isnull=True) | Q(fecha_baja__gte=hoy)))


def jugadores_de(user):
    """Los jugadores cuyas lesiones ve `user` (de antes también)."""
    base = jugadores_alto_rendimiento(Jugador.objects.all())
    if equipo_fisico(user):
        return base
    return jugadores_visibles(user, base)


def _solo_equipo(user):
    if not equipo_fisico(user):
        raise PermissionDenied("Esto lo hace el equipo físico (fisio y preparadores).")


class CatalogoView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not ve_lesiones(request.user):
            raise PermissionDenied()
        return Response(S.catalogo())


class LesionViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated]
    serializer_class = S.LesionSerializer
    http_method_names = ["get", "post", "patch", "delete"]

    def get_queryset(self):
        user = self.request.user
        if not ve_lesiones(user):
            raise PermissionDenied()
        qs = (Lesion.objects.filter(jugador__in=jugadores_de(user))
              .select_related("jugador", "zona", "estructura", "tipo", "creada_por", "especificada_por",
                              "alta_por")
              .prefetch_related(Prefetch("faltas", queryset=AusenciaJugador.objects.only(
                  "id", "fecha_inicio", "fecha_fin", "lesion_id"))))
        p = self.request.query_params
        if p.get("jugador"):
            qs = qs.filter(jugador_id=p["jugador"])
        estado = p.get("estado")
        if estado == "por_especificar":
            qs = qs.filter(estado=Lesion.Estado.POR_ESPECIFICAR)
        elif estado == "abiertas":
            qs = qs.filter(fecha_alta__isnull=True)
        elif estado == "cerradas":
            qs = qs.filter(fecha_alta__isnull=False)
        return qs

    def list(self, request, *args, **kwargs):
        hoy = timezone.localdate()
        datos = [S.resumen_lesion(l, hoy) for l in self.get_queryset()]
        user = request.user
        base = Lesion.objects.filter(jugador__in=jugadores_de(user))
        return Response({
            "results": datos,
            "por_especificar": base.filter(estado=Lesion.Estado.POR_ESPECIFICAR).count(),
            "abiertas": base.filter(fecha_alta__isnull=True).count(),
            "total": base.count(),
            "equipo_fisico": equipo_fisico(user),
        })

    def retrieve(self, request, *args, **kwargs):
        return Response(S.detalle_lesion(self.get_object(), request.user))

    def create(self, request, *args, **kwargs):
        """El equipo físico abre una lesión a mano (sin falta: le duele pero entrena)."""
        _solo_equipo(request.user)
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        if not jugadores_de(request.user).filter(pk=ser.validated_data["jugador"].pk).exists():
            raise ValidationError({"jugador": "Solo jugadores de Alto rendimiento."})
        lesion = ser.save(origen=Lesion.Origen.A_MANO, creada_por=request.user)
        return Response(S.detalle_lesion(lesion, request.user), status=status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        _solo_equipo(request.user)
        lesion = self.get_object()
        ser = self.get_serializer(lesion, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        lesion = ser.save()
        return Response(S.detalle_lesion(lesion, request.user))

    def destroy(self, request, *args, **kwargs):
        _solo_equipo(request.user)
        lesion = self.get_object()
        if lesion.faltas.exists():
            raise ValidationError({"error": "Tiene faltas por lesión: cambia el motivo de las faltas o júntala "
                                            "con otra en vez de borrarla."})
        lesion.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"])
    def alta(self, request, pk=None):
        """«Ya entrena»: la lesión acaba el día que vuelve. Con `quitar_faltas`
        (por defecto sí), sus faltas por lesión desde ese día se quitan como con
        «Ha vuelto», para que vuelva a salir en el cuadrante."""
        from scheduling.faltas import quitar

        lesion = self.get_object()
        fecha = _fecha(request.data.get("fecha") or timezone.localdate())
        if fecha < lesion.fecha_inicio:
            raise ValidationError({"fecha": "No puede volver antes de lesionarse."})
        quitar_faltas = request.data.get("quitar_faltas", True) not in (False, "false", "0", 0)
        quitadas = 0
        with transaction.atomic():
            if quitar_faltas:
                for f in list(lesion.faltas.filter(fecha_fin__gte=fecha)):
                    quitar(f, max(fecha, f.fecha_inicio), f.fecha_fin, request.user)
                    quitadas += 1
            lesion = Lesion.objects.get(pk=lesion.pk)
            lesion.fecha_alta, lesion.alta_por = fecha, request.user
            lesion.save(update_fields=["fecha_alta", "alta_por", "actualizada"])
        d = S.detalle_lesion(lesion, request.user)
        d["faltas_quitadas"] = quitadas
        return Response(d)

    @action(detail=True, methods=["post"])
    def reabrir(self, request, pk=None):
        """Se dio el alta por error o sigue sin poder entrenar."""
        lesion = self.get_object()
        lesion.fecha_alta, lesion.alta_por = None, None
        lesion.save(update_fields=["fecha_alta", "alta_por", "actualizada"])
        return Response(S.detalle_lesion(lesion, request.user))

    @action(detail=True, methods=["post"])
    def separar(self, request, pk=None):
        """«Esto es otra lesión»: las faltas elegidas pasan a una lesión nueva por
        especificar (sin avisar: lo está haciendo el equipo físico)."""
        _solo_equipo(request.user)
        lesion = self.get_object()
        ids = request.data.get("faltas") or []
        faltas = list(lesion.faltas.filter(pk__in=ids))
        if not faltas:
            raise ValidationError({"faltas": "Elige las faltas que son de la otra lesión."})
        if len(faltas) == lesion.faltas.count():
            raise ValidationError({"faltas": "Si son todas, no hace falta separarla: cámbiala."})
        with transaction.atomic():
            nueva = Lesion.objects.create(jugador=lesion.jugador, origen=Lesion.Origen.FALTA,
                                          fecha_inicio=min(f.fecha_inicio for f in faltas),
                                          creada_por=request.user)
            AusenciaJugador.objects.filter(pk__in=[f.pk for f in faltas]).update(lesion=nueva)
            # La de antes empieza en su primera falta que le queda.
            primera = lesion.faltas.order_by("fecha_inicio").values_list("fecha_inicio", flat=True).first()
            if primera and primera > lesion.fecha_inicio and lesion.origen != Lesion.Origen.A_MANO:
                Lesion.objects.filter(pk=lesion.pk).update(fecha_inicio=primera)
        return Response(S.detalle_lesion(nueva, request.user), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def juntar(self, request, pk=None):
        """«Es la misma lesión que…»: las faltas de esta pasan a `con` y esta se
        borra. Para cuando el entrenador apuntó dos veces la misma lesión."""
        _solo_equipo(request.user)
        lesion = self.get_object()
        otra = self.get_queryset().filter(pk=request.data.get("con"), jugador_id=lesion.jugador_id).first()
        if otra is None or otra.pk == lesion.pk:
            raise ValidationError({"con": "Elige otra lesión del mismo jugador."})
        with transaction.atomic():
            lesion.faltas.update(lesion=otra)
            otra.fecha_inicio = min(otra.fecha_inicio, lesion.fecha_inicio)
            if otra.fecha_alta and (lesion.fecha_alta is None or lesion.fecha_alta > otra.fecha_alta):
                otra.fecha_alta = lesion.fecha_alta
            otra.save(update_fields=["fecha_inicio", "fecha_alta", "actualizada"])
            lesion.delete()
        return Response(S.detalle_lesion(otra, request.user))


# --- Jugadores: la ficha física ------------------------------------------

class JugadorFisicoViewSet(viewsets.ViewSet):
    """La lista de jugadores de Alto rendimiento con lo último de cada uno y
    la ficha física de uno (tests, movilidad y lesiones): el informe interno."""

    permission_classes = [IsAuthenticated]

    def list(self, request):
        _solo_equipo(request.user)
        from evaluaciones.informes import externos as fisico_externos

        hoy = timezone.localdate()
        externos = fisico_externos()
        jugadores = list(jugadores_ar().select_related("escuela").order_by("nombre"))
        ids = [j.id for j in jugadores]
        ultimos_tests = {}
        for jid, fecha in SesionTests.objects.filter(jugador_id__in=ids).order_by("jugador_id", "fecha") \
                .values_list("jugador_id", "fecha"):
            ultimos_tests[jid] = fecha
        cat = S.catalogo_movilidad()
        from .calculo import notas_valoracion
        ultima_mov = {}
        for v in ValoracionMovilidad.objects.filter(jugador_id__in=ids).order_by("jugador_id", "fecha", "id"):
            ultima_mov[v.jugador_id] = v
        lesiones = {}
        for l in Lesion.objects.filter(jugador_id__in=ids).prefetch_related("faltas").select_related(
                "zona", "estructura", "tipo"):
            lesiones.setdefault(l.jugador_id, []).append(l)
        out = []
        for j in jugadores:
            mov = ultima_mov.get(j.id)
            suyas = lesiones.get(j.id, [])
            abierta = next((l for l in sorted(suyas, key=lambda x: x.fecha_inicio, reverse=True) if l.abierta), None)
            out.append({
                "id": j.id, "nombre": j.nombre, "externo": j.id in externos,
                "ultimos_tests": ultimos_tests.get(j.id),
                "ultima_movilidad": mov.fecha if mov else None,
                "nota_movilidad": notas_valoracion(cat, mov.marcas)["global"] if mov else None,
                "lesiones": len(suyas),
                "dias_sin_entrenar": sum(L.dias_sin_entrenar(l, hoy) for l in suyas),
                "lesion_abierta": ({"id": abierta.id, "descripcion": abierta.descripcion() or "Por especificar",
                                    "desde": abierta.fecha_inicio} if abierta else None),
            })
        return Response(out)

    def retrieve(self, request, pk=None):
        _solo_equipo(request.user)
        jugador = jugadores_alto_rendimiento(Jugador.objects.all()).filter(pk=pk).first()
        if jugador is None:
            raise ValidationError({"error": "No es un jugador de Alto rendimiento."})
        hoy = timezone.localdate()
        cat = S.catalogo_movilidad()
        sesiones = (SesionTests.objects.filter(jugador=jugador).order_by("fecha")
                    .prefetch_related(Prefetch("mediciones", queryset=Medicion.objects.select_related("prueba"))))
        valoraciones = ValoracionMovilidad.objects.filter(jugador=jugador).order_by("fecha", "id")
        lesiones = (Lesion.objects.filter(jugador=jugador)
                    .select_related("jugador", "zona", "estructura", "tipo", "creada_por", "especificada_por")
                    .prefetch_related("faltas"))
        # Las pruebas que se usan ahora y las de antes que tienen datos.
        usadas = set(Medicion.objects.filter(sesion__jugador=jugador).values_list("prueba__codigo", flat=True))
        pruebas = [p for p in S.pruebas(solo_activas=False) if p["activa"] or p["codigo"] in usadas]
        return Response({
            "jugador": {"id": jugador.id, "nombre": jugador.nombre,
                        "externo": hasattr(jugador, "fisico_externo"),
                        "fecha_nacimiento": getattr(jugador, "fecha_nacimiento", None),
                        "escuela": jugador.escuela.nombre if jugador.escuela_id else None},
            "pruebas": pruebas,
            "sesiones": S.sesiones_a_dicts(sesiones),
            "movilidad": cat,
            "valoraciones": [S.valoracion_a_dict(v, cat) for v in valoraciones],
            "lesiones": [S.resumen_lesion(l, hoy) for l in lesiones],
        })


class _DelEquipo(mixins.CreateModelMixin, mixins.UpdateModelMixin, mixins.DestroyModelMixin,
                 mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [IsAuthenticated]
    http_method_names = ["get", "post", "patch", "delete"]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        _solo_equipo(request.user)

    def _comprobar_jugador(self, ser):
        jugador = ser.validated_data.get("jugador")
        if jugador is not None and not jugadores_alto_rendimiento(Jugador.objects.all()).filter(
                pk=jugador.pk).exists():
            raise ValidationError({"jugador": "Solo jugadores de Alto rendimiento."})


class SesionTestsViewSet(_DelEquipo):
    serializer_class = S.SesionSerializer
    queryset = SesionTests.objects.all()

    def retrieve(self, request, *args, **kwargs):
        return Response(S.sesion_a_dict(self.get_object()))

    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        self._comprobar_jugador(ser)
        sesion = ser.save(hecha_por=request.user, nombre_autor=_nombre(request.user))
        return Response(S.sesion_a_dict(sesion), status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        ser = self.get_serializer(self.get_object(), data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        self._comprobar_jugador(ser)
        return Response(S.sesion_a_dict(ser.save()))


class ValoracionViewSet(_DelEquipo):
    serializer_class = S.ValoracionSerializer
    queryset = ValoracionMovilidad.objects.all()

    def retrieve(self, request, *args, **kwargs):
        return Response(S.valoracion_a_dict(self.get_object()))

    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        self._comprobar_jugador(ser)
        v = ser.save(evaluador=request.user, nombre_evaluador=_nombre(request.user))
        return Response(S.valoracion_a_dict(v), status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        ser = self.get_serializer(self.get_object(), data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        self._comprobar_jugador(ser)
        return Response(S.valoracion_a_dict(ser.save()))
