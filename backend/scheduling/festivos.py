"""Festivos (22/12/2026).

Dirección declara un día, una mañana o una tarde como festivo y no entrena
nadie: el motor no coloca a nadie en esas franjas (`engine.service.generate`),
los entrenadores no reciben la pregunta de las faltas y lo que ya estuviera
puesto se quita del cuadrante, avisando antes. Lo que después se ponga a mano
desde el cuadrante se queda, también al rehacer y a las 19:00.
"""
from datetime import date, timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from academy.permissions import ReadOnlyOrDireccion

from .corte import corte
from .models import DOMINGO, Asignacion, Festivo, Semana

DIAS_TXT = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MAX_DIAS = 60


class FestivoSerializer(serializers.ModelSerializer):
    ambito_txt = serializers.CharField(source="get_ambito_display", read_only=True)
    bloques = serializers.SerializerMethodField()
    creado_por_nombre = serializers.SerializerMethodField()

    class Meta:
        model = Festivo
        fields = ["id", "fecha", "ambito", "ambito_txt", "bloques", "nombre",
                  "creado_por_nombre", "created_at"]

    def get_bloques(self, obj):
        return sorted(obj.bloques)

    def get_creado_por_nombre(self, obj):
        u = obj.creado_por
        return (u.get_full_name() or u.username).strip() if u else None


def festivo_del_dia(fecha):
    f = Festivo.objects.filter(fecha=fecha).select_related("creado_por").first()
    return FestivoSerializer(f).data if f else None


def texto_festivo(f):
    """«Festivo por la mañana (Reyes)»."""
    cuando = {"DIA": "todo el día", "MANANA": "por la mañana", "TARDE": "por la tarde"}[f.ambito]
    return f"Festivo {cuando}" + (f" ({f.nombre})" if f.nombre else "")


def bloques_abiertos(fecha):
    """Mañana y tarde, menos lo que el club cierra ese día de la semana y lo
    que dirección ha declarado festivo (22/12/2026). El domingo no le toca a
    nadie: solo cuenta quien se pone a mano (30/12/2026)."""
    from engine.service import hay_entrenamiento

    if fecha.weekday() == DOMINGO:
        return set()

    return {b for b in ("MANANA", "TARDE")
            if hay_entrenamiento(fecha.weekday(), b)} - Festivo.bloques_de(fecha)


def hay_reparto(semana):
    """¿Tiene la semana algo puesto fuera de los festivos y del domingo, que
    solo se llena a mano?"""
    festivos = {(f.fecha - semana.fecha_inicio).days: f.bloques
                for f in Festivo.objects.filter(
                    fecha__gte=semana.fecha_inicio,
                    fecha__lte=semana.fecha_inicio + timedelta(days=5))}
    return any(bloque not in festivos.get(dia, ())
               for dia, bloque in Asignacion.objects.filter(semana=semana, dia__lt=DOMINGO)
               .values_list("dia", "turno__bloque").distinct())


def dias_vacios(semana, desde=0):
    """Días de la semana, desde `desde`, sin nadie puesto y en los que se
    entrena (30/12/2026)."""
    con_gente = set(Asignacion.objects.filter(semana=semana)
                    .values_list("dia", flat=True).distinct())
    return [d for d in range(desde, 6) if d not in con_gente
            and bloques_abiertos(semana.fecha_inicio + timedelta(days=d))]


def sin_generar(semana):
    """{día: cuándo se genera solo} de los días que aún están vacíos porque no
    ha llegado su corte (30/12/2026): en el cuadrante salía toda la academia
    en el banquillo, como si algo hubiera fallado."""
    ahora = timezone.now()
    return {d: timezone.localtime(corte(semana.fecha_inicio + timedelta(days=d))).isoformat()
            for d in dias_vacios(semana)
            if ahora < corte(semana.fecha_inicio + timedelta(days=d))}


def _fecha(valor, falta):
    try:
        return date.fromisoformat(str(valor))
    except ValueError:
        raise ValidationError({"error": falta})


class FestivoViewSet(viewsets.ModelViewSet):
    """GET ?desde=&hasta= (por defecto, de hoy en adelante): cualquiera.
    POST {desde, hasta?, ambito, nombre?} y DELETE: solo dirección.

    Si en lo que se declara ya hay gente puesta, contesta 409 con quién es y
    no hace nada; con `confirmar` se quita (y se puede deshacer)."""

    serializer_class = FestivoSerializer
    permission_classes = [ReadOnlyOrDireccion]
    http_method_names = ["get", "post", "delete", "head", "options"]
    pagination_class = None

    def get_queryset(self):
        qs = Festivo.objects.select_related("creado_por")
        if self.action != "list":
            return qs
        p = self.request.query_params
        desde = _fecha(p["desde"], "Fecha no válida.") if p.get("desde") else timezone.localdate()
        qs = qs.filter(fecha__gte=desde)
        if p.get("hasta"):
            qs = qs.filter(fecha__lte=_fecha(p["hasta"], "Fecha no válida."))
        return qs

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        from engine.service import hay_entrenamiento

        from .historial import registrar

        d = request.data
        desde = _fecha(d.get("desde"), "Elige el día.")
        hasta = _fecha(d["hasta"], "La fecha final no es válida.") if d.get("hasta") else desde
        ambito = d.get("ambito") or Festivo.Ambito.DIA
        nombre = str(d.get("nombre") or "").strip()[:80]
        if ambito not in Festivo.Ambito.values:
            raise ValidationError({"error": "Elige mañana, tarde o todo el día."})
        if hasta < desde:
            raise ValidationError({"error": "La fecha final es anterior a la primera."})
        if desde < timezone.localdate():
            raise ValidationError({"error": "Ese día ya ha pasado."})
        if (hasta - desde).days >= MAX_DIAS:
            raise ValidationError({"error": f"Como mucho {MAX_DIAS} días de una vez."})

        # Los días del rango en los que hay algo que cerrar: ni los domingos ni
        # una tarde en la que el club ya no abre (miércoles y sábado).
        pedidos = Festivo.BLOQUES[ambito]
        fechas = [f for f in (desde + timedelta(days=i) for i in range((hasta - desde).days + 1))
                  if f.weekday() < 6 and any(hay_entrenamiento(f.weekday(), b) for b in pedidos)]
        if not fechas:
            raise ValidationError({"error": "Ese día ya no hay entrenamiento a esa hora."})

        ya = {f.fecha: f for f in Festivo.objects.select_for_update().filter(fecha__in=fechas)}
        # Solo lo que pasa a ser festivo ahora: en lo que ya lo era, lo puesto
        # a mano se queda.
        nuevos = {f: pedidos - (ya[f].bloques if f in ya else frozenset()) for f in fechas}
        lunes = {f - timedelta(days=f.weekday()) for f in fechas}
        semanas = {s.fecha_inicio: s for s in Semana.objects.select_for_update(no_key=True)
                   .filter(fecha_inicio__in=lunes).order_by("pk")}
        por_dia = {}
        for f, bloques in nuevos.items():
            semana = semanas.get(f - timedelta(days=f.weekday()))
            if semana is None or not bloques:
                continue
            filas = Asignacion.objects.filter(
                semana=semana, dia=f.weekday(), turno__bloque__in=bloques)
            n = filas.values("jugador_id").distinct().count()
            if n:
                por_dia[f] = (semana, filas, n)
        if por_dia and not d.get("confirmar"):
            return Response({
                "error": "Ya hay gente puesta en el cuadrante.",
                "pregunta_festivo": True,
                "detalle": [f"{DIAS_TXT[f.weekday()].capitalize()} {f.day}/{f.month}: "
                            f"{n} jugador{'' if n == 1 else 'es'}"
                            for f, (_s, _q, n) in por_dia.items()],
            }, status=409)

        # Una sola foto por semana, para deshacer de una vez.
        por_semana = {}
        for f, (semana, filas, _n) in por_dia.items():
            por_semana.setdefault(semana.id, []).append((f, filas))
        for semana_id, dias in por_semana.items():
            registrar(semana_id, "Vaciar por festivo: "
                      + ", ".join(DIAS_TXT[f.weekday()] for f, _ in dias), request.user)
            for _f, filas in dias:
                filas.delete()

        hechos = []
        for f in fechas:
            fila = ya.get(f) or Festivo(fecha=f, creado_por=request.user)
            bloques = pedidos | (fila.bloques if fila.pk else frozenset())
            fila.ambito = (Festivo.Ambito.DIA if len(bloques) == 2
                           else Festivo.Ambito(next(iter(bloques))))
            if nombre or not fila.pk:
                fila.nombre = nombre
            fila.save()
            hechos.append(fila)
        return Response({"festivos": FestivoSerializer(hechos, many=True).data,
                         "vaciados": sum(n for *_x, n in por_dia.values())}, status=201)
