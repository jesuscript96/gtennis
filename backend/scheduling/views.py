from datetime import date, datetime, timedelta, timezone

from django.utils import timezone as djtz
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from academy.models import Entrenador, Jugador, PistaNoDisponible, Sede, Turno
from academy.permissions import ReadOnlyOrDireccion, TocaCuadrante, toca_cuadrante
from engine.service import (
    _effective_state, _overrides, generate, hay_entrenamiento, regenerate_afternoon,
)

from .models import (
    AusenciaJugador,
    DIAS,
    DIAS_MOTOR,
    DOMINGO,
    Asignacion,
    ConfiguracionMotor,
    Disponibilidad,
    DisponibilidadEntrenador,
    ESTADOS_EXCLUYENTES,
    Estado,
    Festivo,
    Semana,
)
from .festivos import FestivoSerializer, festivo_del_dia, sin_generar
from .no_disponibles import PistaNoDisponibleSerializer, payload_del_dia
from .satelites import dias_sin_indicar, payload_del_dia as satelites_del_dia
from .serializers import (
    AusenciaJugadorSerializer,
    AsignacionSerializer,
    ConfiguracionMotorSerializer,
    DisponibilidadEntrenadorSerializer,
    DisponibilidadSerializer,
    SemanaSerializer,
)


def _sedes_payload(asignaciones=None):
    """Las sedes activas con sus pistas activas. Una pista apagada (o de una
    sede apagada, como Poli Bétera desde el 23/11/2026) sale igual si tiene
    algo en `asignaciones`: lo que ya estaba puesto no desaparece."""
    usadas = (set(asignaciones.values_list("pista_id", flat=True))
              if asignaciones is not None else set())
    out = []
    for s in Sede.objects.prefetch_related("pistas"):
        pistas = [p for p in s.pistas.all()
                  if (s.activa and p.activa) or p.id in usadas]
        if not s.activa and not pistas:
            continue
        out.append({
            "id": s.id,
            "nombre": s.nombre,
            "es_satelite": s.es_satelite,
            "densidad_default": s.densidad_default,
            "orden": s.orden_desbordamiento,
            "pistas": [
                {"id": p.id, "numero": p.numero, "superficie": p.superficie}
                for p in pistas
            ],
        })
    return out


def _cerradas_payload(dia):
    """Las casillas («pista_franja») que ese día no existen: el sábado de
    10:00 a 11:30 (M2) solo hay la 1-4 del Resort (21/12/2026, ver
    `engine.service.SOLO_PISTAS`). El cuadrante las pinta en gris y no deja
    soltar a nadie ahí."""
    from academy.models import Pista
    from engine.service import SOLO_PISTAS, pista_cerrada

    turnos = [t for t in Turno.objects.all() if (dia, t.codigo) in SOLO_PISTAS]
    if not turnos:
        return []
    pistas = list(Pista.objects.select_related("sede"))
    return [f"{p.id}_{t.id}" for t in turnos for p in pistas
            if pista_cerrada(dia, t.codigo, p)]


def _turnos_payload(dia=None):
    """Las franjas del cuadrante. Con `dia`, solo las que ese día se entrenan:
    el club cierra medias jornadas (los miércoles por la tarde) y ahí no debe
    poder colocarse a nadie, tampoco a mano."""
    from engine.service import hay_entrenamiento

    return [
        {"id": t.id, "codigo": t.codigo, "bloque": t.bloque,
         "hora_inicio": t.hora_inicio, "hora_fin": t.hora_fin,
         "hora_inicio_verano": t.hora_inicio_verano, "hora_fin_verano": t.hora_fin_verano}
        for t in Turno.objects.all()
        if dia is None or hay_entrenamiento(dia, t.bloque)
    ]


def _jugadores_por_dia(semana):
    """Cuánta gente se espera que entrene cada día de la semana (17/12/2026):
    los jugadores con pista, contados una vez aunque estén en varias franjas.
    Quien tiene falta en todas sus franjas del día (sale tachado) no cuenta;
    quien solo falta a una, sí, porque viene a la otra. Invitados incluidos."""
    from .serializers import falta_de

    cache = {}
    por_dia = {i: set() for i, _ in DIAS}
    for a in Asignacion.objects.filter(semana=semana).select_related("turno"):
        a.semana = semana
        if a.dia in por_dia and falta_de(a, cache) is None:
            por_dia[a.dia].add(a.jugador_id)
    return [len(por_dia[i]) for i, _ in DIAS]


DIAS_TXT = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


class ConfiguracionView(APIView):
    """Singleton config of the engine criteria. Lectura para cualquier
    autenticado; PATCH (criterios del motor) solo dirección."""

    permission_classes = [ReadOnlyOrDireccion]

    def get(self, request):
        return Response(
            ConfiguracionMotorSerializer(ConfiguracionMotor.get_solo()).data
        )

    def patch(self, request):
        cfg = ConfiguracionMotor.get_solo()
        s = ConfiguracionMotorSerializer(cfg, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        s.save()
        return Response(s.data)


class AhoraView(APIView):
    """Live 'NOW' view: resolves the current day/shift in Europe/Madrid and
    returns the courts to render for that moment."""

    def get(self, request):
        now = djtz.localtime()
        hoy = now.weekday()  # 0=Mon .. 6=Sun
        t = now.time()
        turnos = list(Turno.objects.all().order_by("orden"))
        empty = {
            "ahora": now.strftime("%H:%M"), "dia": hoy,
            "dia_nombre": dict(DIAS).get(hoy, "Domingo"),
            "turno_actual": None, "proximo": None, "turno_mostrado": None,
            "sedes": _sedes_payload(), "turnos": _turnos_payload(hoy), "asignaciones": [],
        }

        # Semana de referencia: la de esta semana (si está generada) o la última generada.
        monday = now.date() - timedelta(days=hoy)
        semana = Semana.objects.filter(
            fecha_inicio=monday, generado_at__isnull=False
        ).first() or (
            Semana.objects.filter(generado_at__isnull=False)
            .order_by("-fecha_inicio").first()
        )
        if not semana:
            return Response({"status": "sin_semana", "semana": None, **empty})

        dias_con_datos = set(
            Asignacion.objects.filter(semana=semana).values_list("dia", flat=True)
        )
        es_semana_actual = semana.fecha_inicio == monday
        # En una franja festiva solo hay turno si se ha puesto a alguien a mano.
        festivos = {(f.fecha - semana.fecha_inicio).days: f.bloques
                    for f in Festivo.objects.filter(
                        fecha__gte=semana.fecha_inicio,
                        fecha__lte=semana.fecha_inicio + timedelta(days=5))}
        con_gente = set(Asignacion.objects.filter(semana=semana)
                        .values_list("dia", "turno_id")) if festivos else set()

        def se_entrena(d, tr):
            return tr.bloque not in festivos.get(d, ()) or (d, tr.id) in con_gente

        # 1) ¿Hay un turno EN CURSO ahora mismo? (horario según temporada)
        actual = None
        if es_semana_actual and hoy in dias_con_datos:
            for tr in turnos:
                ini, fin = tr.horas(now.date())
                if ini <= t <= fin and se_entrena(hoy, tr):
                    actual = tr
                    break

        mins = None
        if actual:
            dia_sel, turno_sel, status = hoy, actual, "en_curso"
        else:
            # 2) El PRÓXIMO (día, turno) con datos, empezando desde "ahora".
            slots = [(d, tr) for d in range(7) for tr in turnos]
            start = 0
            if es_semana_actual:
                for i, (d, tr) in enumerate(slots):
                    if d > hoy or (d == hoy and tr.horas(now.date())[0] > t):
                        start = i
                        break
            dia_sel = turno_sel = None
            for k in range(len(slots)):
                d, tr = slots[(start + k) % len(slots)]
                if d in dias_con_datos and se_entrena(d, tr):
                    dia_sel, turno_sel = d, tr
                    break
            if dia_sel is None:
                dia_sel, turno_sel = hoy, turnos[0]
            status = "proximo"
            ini_sel = turno_sel.horas(now.date())[0]
            if es_semana_actual and dia_sel == hoy and ini_sel > t:
                delta = (datetime.combine(now.date(), ini_sel)
                         - datetime.combine(now.date(), t))
                mins = int(delta.total_seconds() // 60)

        qs = (
            Asignacion.objects.filter(semana=semana, dia=dia_sel, turno=turno_sel)
            .select_related("jugador", "jugador__division", "entrenador",
                            "turno", "pista", "pista__sede")
        )
        return Response({
            "status": status,
            "ahora": now.strftime("%H:%M"),
            "dia": dia_sel,
            "dia_nombre": dict(DIAS).get(dia_sel, "Domingo"),
            "turno_actual": {"codigo": turno_sel.codigo} if status == "en_curso" else None,
            "proximo": ({"codigo": turno_sel.codigo, "en_minutos": mins}
                        if status == "proximo" else None),
            "turno_mostrado": turno_sel.codigo,
            "semana": SemanaSerializer(semana).data,
            "sedes": _sedes_payload(qs),
            "turnos": _turnos_payload(hoy),
            "asignaciones": AsignacionSerializer(qs, many=True).data,
            "no_disponibles": [
                c for c in payload_del_dia(semana.fecha_inicio + timedelta(days=dia_sel))
                if c["turno"] in (None, turno_sel.id)],
        })


def _pide_confirmar(semana, dias, request, bloques=None, ya=frozenset()):
    """Antes de rehacer se pregunta (15/10/2026):

    - si hay pistas fijadas a mano en lo que se rehace: mantenerlas o rehacer
      todo desde cero (`manual` = "mantener" | "rehacer"). Van por pista, con
      todos los que se quedan en ella (15/12/2026);
    - si el día ya está cerrado (pasado su corte): que se confirme.

    `ya`: los (día, bloque) que no se van a tocar; de esos no se pregunta.

    Devuelve la respuesta 409 con lo que hay que preguntar, o None si se puede
    seguir."""
    from .corte import cerrado
    from .models import QuitadoAMano

    dias = dias if dias is not None else DIAS_MOTOR
    nombres_dia = dict(DIAS)
    hoy = djtz.localdate()
    cerrados = [d for d in dias
                if (semana.fecha_inicio + timedelta(days=d)) >= hoy
                and cerrado(semana.fecha_inicio + timedelta(days=d))]
    en_pista = Asignacion.objects.filter(semana=semana, dia__in=dias)
    quitados = QuitadoAMano.objects.filter(semana=semana, dia__in=dias)
    if bloques:
        en_pista = en_pista.filter(turno__bloque__in=bloques)
        quitados = quitados.filter(turno__bloque__in=bloques)
    por_pista = {}
    for a in en_pista.select_related(
            "turno", "pista__sede", "jugador", "entrenador").order_by(
            "dia", "turno__orden", "pista__sede__es_satelite", "pista__numero", "pk"):
        if (a.dia, a.turno.bloque) in ya:
            continue
        por_pista.setdefault((a.dia, a.turno_id, a.pista_id), []).append(a)
    fijadas = [filas for filas in por_pista.values() if any(a.manual for a in filas)]
    quitados = [q for q in quitados.select_related("turno", "jugador")
                if (q.dia, q.turno.bloque) not in ya]
    # `confirmar` sin más es la app de antes: mantener lo manual, como era.
    decidido = (request.data.get("manual") in ("mantener", "rehacer")
                or bool(request.data.get("confirmar")))
    pide_manual = (fijadas or quitados) and not decidido
    pide_cierre = cerrados and not decidido
    if not (pide_manual or pide_cierre):
        return None

    def linea(filas):
        a = filas[0]
        coach = next((f.entrenador.nombre for f in filas if f.entrenador_id), None)
        return (f"{nombres_dia[a.dia][:3]} {a.turno.codigo} "
                + (f"{a.pista.sede.nombre} " if a.pista.sede.es_satelite else "")
                + f"P{a.pista.numero}: " + ", ".join(f.jugador.nombre for f in filas)
                + (f" · con {coach}" if coach else ""))

    detalle = [linea(filas) for filas in fijadas[:8]] + [
        f"{nombres_dia[q.dia][:3]} {q.turno.codigo}: {q.jugador.nombre} (al banquillo)"
        for q in quitados[:4]
    ]
    nombres = " y ".join(nombres_dia[d].lower() for d in cerrados)
    return Response({
        "cerrado": bool(cerrados), "dias": cerrados,
        "pregunta_manual": bool(fijadas or quitados),
        "manuales": len(fijadas) + len(quitados),
        "pistas_fijadas": len(fijadas),
        "detalle": detalle,
        "error": (f"El cuadrante del {nombres} ya está cerrado." if cerrados
                  else "Hay cambios hechos a mano."),
    }, status=409)


def _para_el_domingo(semana, jugadores, overrides):
    """{jugador: (estado, falta)} de quien se puede poner a mano el domingo:
    los que están de alta ese día y los invitados de esa semana."""
    from engine.service import _dias_de_invitados

    fecha = semana.fecha_inicio + timedelta(days=DOMINGO)
    semana_iso = {(semana.fecha_inicio + timedelta(days=d)).isoformat() for d in range(7)}
    invitados = {j for j, fechas in _dias_de_invitados().items() if semana_iso & set(fechas)}
    turnos = list(Turno.objects.filter(activo=True))
    out = {}
    for j in jugadores:
        if not (j.en_alta(fecha) or j.id in invitados):
            continue
        estados = [_effective_state(overrides, j.id, t, fecha) for t in turnos]
        falta = bool(estados) and all(e in ESTADOS_EXCLUYENTES for e in estados)
        out[j.id] = (estados[0] if falta else Estado.DISPONIBLE, falta)
    return out


def _por_entrenar(semana, dias, bloques=None):
    """Lo que de verdad se puede rehacer: `(dias, ya)`, con `ya` los
    {(día, bloque)} de hoy que ya han empezado a entrenarse (18/12/2026).

    Rehacer un día que ya pasó cambiaba lo que se había entrenado por lo que
    el motor haría hoy, con las faltas y los horarios de hoy: lo hecho se
    queda. Si algo no fue así, se corrige a mano en el cuadrante. Un bloque
    de hoy se da por entrenado cuando acaba su primera franja."""
    ahora = djtz.localtime()
    hoy = (ahora.date() - semana.fecha_inicio).days
    pedidos = list(dias) if dias is not None else list(DIAS_MOTOR)
    ya = set()
    if hoy in pedidos:
        for bloque in Turno.Bloque.values:
            finales = [t.horas(ahora.date())[1]
                       for t in Turno.objects.filter(activo=True, bloque=bloque)]
            if finales and min(finales) <= ahora.time():
                ya.add((hoy, bloque))
    quedan = [d for d in pedidos if d >= hoy and not all(
        (d, b) in ya or not hay_entrenamiento(d, b)
        for b in bloques or Turno.Bloque.values)]
    return quedan, ya


def _ya_entrenado(pedidos, quedan, ya, bloques=None):
    """Qué se ha dejado como estaba, para decírselo a quien rehace."""
    partes = [dict(DIAS)[d].lower() for d in pedidos if d not in quedan]
    if any(d in quedan and (bloques is None or b in bloques) for d, b in ya):
        partes.append("la mañana de hoy")
    return ("Lo que ya ha pasado se queda como estaba: "
            f"{' y '.join([', '.join(partes[:-1]), partes[-1]] if len(partes) > 1 else partes)}."
            if partes else "")


def _rehacer(semana, request, dias=None, bloques=None):
    """Rehace con lo que se haya decidido sobre los cambios a mano, guardando
    antes una foto para poder deshacerlo. Lo ya entrenado no se toca."""
    from .historial import que_dias, registrar

    if dias is not None:
        dias = [d for d in dias if d != DOMINGO]
        if not dias:
            return Response({"error": "El domingo solo se llena a mano: no se rehace."},
                            status=400)
    pedidos = list(dias) if dias is not None else list(DIAS_MOTOR)
    quedan, ya = _por_entrenar(semana, dias, bloques)
    if not quedan:
        return Response({"error": "Eso ya ha pasado: el cuadrante se queda como fue. "
                                  "Si algo no pasó así, cámbialo a mano en el cuadrante."},
                        status=400)
    aviso = _pide_confirmar(semana, quedan, request, bloques, ya)
    if aviso is not None:
        return aviso
    mantener = request.data.get("manual", "mantener") != "rehacer"
    registrar(semana.id, f"Rehacer {que_dias(None if quedan == DIAS_MOTOR else quedan, bloques)}"
              + ("" if mantener else " desde cero"), request.user, request)
    informe = generate(semana, dias=quedan, bloques=bloques, mantener_manual=mantener, hechos=ya)
    return Response({**informe, "ya_entrenado": _ya_entrenado(pedidos, quedan, ya, bloques)})


class SemanaViewSet(viewsets.ModelViewSet):
    queryset = Semana.objects.all()
    serializer_class = SemanaSerializer
    # Todos consultan el cuadrante. Crear semanas, generar, rehacer, deshacer y
    # publicar es de quien toca el cuadrante: dirección y quien tenga la
    # función (decisión 1, 10/11/2026: quien rehace también mueve y deshace).
    permission_classes = [TocaCuadrante]

    def finalize_response(self, request, response, *args, **kwargs):
        from .historial import descartar_si_fallo
        descartar_si_fallo(request, response)
        return super().finalize_response(request, response, *args, **kwargs)

    def handle_exception(self, exc):
        from .historial import descartar_pendiente
        descartar_pendiente(self.request)
        return super().handle_exception(exc)

    def perform_destroy(self, instance):
        """Borrar una semana se lleva su cuadrante: solo si aún no ha empezado."""
        if instance.fecha_inicio <= djtz.localdate() and instance.asignaciones.exists():
            raise PermissionDenied("Esa semana ya se ha entrenado: no se puede borrar.")
        instance.delete()

    @action(detail=True, methods=["get"])
    def tabla(self, request, pk=None):
        """All assignments of the week, for the structured weekly tables."""
        semana = self.get_object()
        qs = (
            Asignacion.objects.filter(semana=semana)
            .select_related("jugador", "jugador__division", "entrenador",
                            "turno", "pista", "pista__sede")
        )
        return Response({
            "semana": SemanaSerializer(semana).data,
            "dias": [{"idx": i, "nombre": n} for i, n in DIAS],
            "turnos": _turnos_payload(),
            "sedes": _sedes_payload(qs),
            "asignaciones": AsignacionSerializer(qs, many=True).data,
            # Pistas que algún día de la semana no se pueden usar (21/12/2026).
            "no_disponibles": [
                {**c, "dia": (date.fromisoformat(c["fecha"]) - semana.fecha_inicio).days}
                for c in PistaNoDisponibleSerializer(
                    PistaNoDisponible.objects.filter(
                        fecha__gte=semana.fecha_inicio,
                        fecha__lte=semana.fecha_inicio + timedelta(days=6),
                    ).select_related("pista__sede", "turno", "creada_por"),
                    many=True).data
            ],
            # Festivos de la semana (22/12/2026).
            "festivos": [
                {**f, "dia": (date.fromisoformat(f["fecha"]) - semana.fecha_inicio).days}
                for f in FestivoSerializer(Festivo.objects.filter(
                    fecha__gte=semana.fecha_inicio,
                    fecha__lte=semana.fecha_inicio + timedelta(days=5),
                ).select_related("creado_por"), many=True).data
            ],
            "satelites_sin_indicar": dias_sin_indicar(semana),
            # Días que aún no se han generado y cuándo se generan solos.
            "sin_generar": sin_generar(semana),
        })

    @action(detail=True, methods=["post"])
    def generar(self, request, pk=None):
        """Run the pairing engine for the whole week or a subset of days (PRD §02).
        Admite:
          - dias: lista de días [0, 1, 2, ...]
          - desde_dia: entero (ej. 2 = miércoles a viernes)
          - solo_dia: entero (ej. 2 = solo miércoles)
          - bloques: lista de bloques ["MANANA", "TARDE"]
        """
        semana = self.get_object()
        dias = request.data.get("dias")
        desde_dia = request.data.get("desde_dia")
        solo_dia = request.data.get("solo_dia")
        bloques = request.data.get("bloques")

        if solo_dia is not None:
            dias = [int(solo_dia)]
        elif desde_dia is not None:
            dias = [d for d in DIAS_MOTOR if int(desde_dia) <= d]
        elif dias is not None:
            dias = [int(d) for d in dias]

        return _rehacer(semana, request, dias=dias, bloques=bloques)

    @action(detail=True, methods=["post"])
    def regenerar_tarde(self, request, pk=None):
        """Regenerate only the afternoon block of one day (PRD §02)."""
        semana = self.get_object()
        dia = int(request.data.get("dia"))
        return _rehacer(semana, request, dias=[dia], bloques=[Turno.Bloque.TARDE])

    @action(detail=True, methods=["post"])
    def deshacer(self, request, pk=None):
        """Volver atrás el último cambio hecho a mano en el cuadrante."""
        from .historial import deshacer, quedan

        semana = self.get_object()
        descripcion = deshacer(semana.id)
        if descripcion is None:
            return Response(
                {"error": "No hay ningún cambio que deshacer."}, status=409)
        return Response({"ok": True, "deshecho": descripcion,
                         "quedan": quedan(semana.id)})

    @action(detail=True, methods=["get"])
    def cambios(self, request, pk=None):
        """Los cambios a mano que se pueden deshacer, del último al primero."""
        from .models import CambioSemana

        semana = self.get_object()
        return Response([
            {"id": c.id, "descripcion": c.descripcion,
             "creado_at": c.creado_at,
             "por": c.creado_por.get_full_name() if c.creado_por else None}
            for c in CambioSemana.objects.filter(semana=semana)
        ])

    @action(detail=True, methods=["post"])
    def publicar(self, request, pk=None):
        semana = self.get_object()
        semana.estado = Semana.EstadoSemana.PUBLICADO
        semana.publicado_at = datetime.now(timezone.utc)
        semana.save(update_fields=["estado", "publicado_at"])
        return Response(SemanaSerializer(semana).data)

    @action(detail=True, methods=["post"])
    def despublicar(self, request, pk=None):
        """Cambiar la semana de PUBLICADO a BORRADOR para revisión o ajustes."""
        semana = self.get_object()
        semana.estado = Semana.EstadoSemana.BORRADOR
        semana.save(update_fields=["estado"])
        return Response(SemanaSerializer(semana).data)

    @action(detail=True, methods=["get"])
    def cuadrante(self, request, pk=None):
        """Grid payload for the frontend, for one day (?dia=0)."""
        semana = self.get_object()
        dia = int(request.query_params.get("dia", 0))
        asignaciones = (
            Asignacion.objects.filter(semana=semana, dia=dia)
            .select_related("jugador", "jugador__division", "entrenador",
                            "turno", "pista", "pista__sede")
        )
        return Response(
            {
                "semana": SemanaSerializer(semana).data,
                "dia": dia,
                "turnos": _turnos_payload(dia),
                "sedes": _sedes_payload(asignaciones),
                "cerradas": _cerradas_payload(dia),
                "asignaciones": AsignacionSerializer(asignaciones, many=True).data,
                # Pistas que ese día no se pueden usar (21/12/2026).
                "no_disponibles": payload_del_dia(
                    semana.fecha_inicio + timedelta(days=dia)),
                # Festivo ese día, o null (22/12/2026).
                "festivo": festivo_del_dia(semana.fecha_inicio + timedelta(days=dia)),
                # Para las pestañas de los días: jugadores distintos que entrenan.
                "jugadores_por_dia": _jugadores_por_dia(semana),
                # A qué satélite se va ese día y qué días faltan (22/12/2026).
                "satelites": satelites_del_dia(semana.fecha_inicio + timedelta(days=dia)),
                "satelites_sin_indicar": dias_sin_indicar(semana),
                # Cuándo se genera solo este día, si aún no se ha generado.
                "sin_generar": sin_generar(semana).get(dia),
            }
        )

    @action(detail=True, methods=["get"])
    def panel(self, request, pk=None):
        """Panel lateral para la vista de semana: jugadores agrupados por
        entrenador para un día dado (?dia=0).

        Solo quien ese día debería entrenar (`engine.service.quien_viene`) o
        ya tiene pista; los que tienen falta llevan `falta: true`.

        Devuelve dos secciones:
        - por_entrenador: entrenadores disponibles con sus jugadores
        - sin_entrenador: entrenadores no disponibles cuyos jugadores sí lo están
        """
        semana = self.get_object()
        dia = int(request.query_params.get("dia", 0))

        overrides = _overrides(semana, dia)
        assigned_ids = set(
            Asignacion.objects.filter(semana=semana, dia=dia).values_list(
                "jugador_id", flat=True
            )
        )

        # Un turno "ficticio" para resolver el estado a nivel de día.
        # _effective_state prueba turno > bloque > DIA; sin turno concreto,
        # cae al ámbito DIA.
        class _DiaOnly:
            codigo = None
            bloque = None

            def horas(self, fecha=None):
                return None, None
        dia_state = _DiaOnly()

        coaches = list(Entrenador.objects.filter(activo=True).order_by("nombre"))
        coach_map = {c.id: c for c in coaches}

        players = (
            Jugador.objects.filter(activo=True)
            .select_related("division", "entrenador_responsable")
            .order_by("nombre")
        )

        por_entrenador = []
        sin_entrenador = []
        # Por qué se ha quedado alguien sin pista habiendo hueco (rencilla,
        # superficie, veto): lo deja el motor al generar.
        from .models import AvisoBanquillo

        avisos_banquillo = {}
        for jid, motivo in AvisoBanquillo.objects.filter(
            semana=semana, dia=dia).values_list("jugador_id", "motivo"):
            avisos_banquillo[jid] = (avisos_banquillo.get(jid, "") + " " + motivo).strip()

        # Quién debería entrenar hoy (19/11/2026), con la regla del motor. El
        # banquillo era todo el que no tenía pista: también invitados de otro
        # día, altas que aún no han empezado y quien no entrena ese día.
        from engine.service import quien_viene

        # Los de un bloque festivo no están en el banquillo —nadie les ha
        # dejado sin pista—: salen aparte, para ponerles a mano si se quiere,
        # aunque tengan pista en el otro bloque (22/12/2026).
        festivos = Festivo.bloques_de(semana.fecha_inicio + timedelta(days=dia))
        viene = (quien_viene(semana, dia, {"MANANA", "TARDE"} - festivos)
                 if festivos else quien_viene(semana, dia))
        en_festivo = quien_viene(semana, dia, festivos) if festivos else {}
        ya_en_festivo = set(Asignacion.objects.filter(
            semana=semana, dia=dia, turno__bloque__in=festivos,
        ).values_list("jugador_id", flat=True))
        if dia == DOMINGO:
            # No le toca a nadie, pero se puede poner a cualquiera a mano
            # (30/12/2026): salen todos, como los de un festivo.
            en_festivo, ya_en_festivo = _para_el_domingo(semana, players, overrides), assigned_ids

        # Agrupar jugadores por entrenador_responsable
        by_coach = {}
        no_coach = []
        for j in players:
            if (j.id not in viene and j.id not in en_festivo
                    and j.id not in assigned_ids):
                continue
            # Los que tienen falta siguen saliendo, aparte («No vienen hoy»),
            # para poder forzarles pista a mano si se quiere.
            state, falta = viene.get(j.id) or en_festivo.get(j.id) or (
                _effective_state(overrides, j.id, dia_state), False)
            entry = {
                "id": j.id,
                "nombre": j.nombre,
                "foto_url": j.foto_url or "",
                "division_nivel": j.division.nivel if j.division else None,
                "estado": state,
                "falta": falta,
                "tiene_asignacion": j.id in assigned_ids,
                "aviso": avisos_banquillo.get(j.id, ""),
                # Le tocaba en el bloque festivo y no está puesto en él.
                "festivo": (j.id in en_festivo and not en_festivo[j.id][1]
                            and j.id not in ya_en_festivo),
                # Le toca (también) en un bloque que sí se entrena.
                "viene": j.id in viene,
            }
            cid = j.entrenador_responsable_id
            if cid and cid in coach_map:
                by_coach.setdefault(cid, []).append(entry)
            else:
                no_coach.append(entry)

        for c in coaches:
            jugador_list = by_coach.get(c.id, [])
            if not jugador_list:
                continue
            coach_data = {
                "entrenador": {
                    "id": c.id,
                    "nombre": c.nombre,
                    "foto_url": c.foto_url or "",
                    "disponible": c.disponible_semana,
                },
                "jugadores": jugador_list,
            }
            if c.disponible_semana:
                por_entrenador.append(coach_data)
            else:
                sin_entrenador.append(coach_data)

        # Jugadores sin entrenador responsable asignado
        if no_coach:
            sin_entrenador.append({
                "entrenador": {
                    "id": None,
                    "nombre": "Sin entrenador",
                    "foto_url": "",
                    "disponible": False,
                },
                "jugadores": no_coach,
            })

        # Entrenadores franja a franja: dónde está cada uno y quién queda
        # libre. Se enseñan todos los que trabajan ese día, también los que ya
        # tienen pista a otra hora, porque desde el cuadrante se puede forzar a
        # cualquiera.
        from academy.models import HorarioEntrenador, VacacionesEntrenador
        from engine.service import motivo_no_disponible

        fecha = semana.fecha_inicio + timedelta(days=dia)
        vacaciones = {}
        for v in VacacionesEntrenador.objects.filter(
            fecha_inicio__lte=fecha, fecha_fin__gte=fecha
        ):
            vacaciones.setdefault(v.entrenador_id, []).append(v)
        jornada = {
            (h.entrenador_id, h.dia): (h.manana, h.tarde)
            for h in HorarioEntrenador.objects.filter(dia=dia)
        }
        partes = {}  # todo está en el calendario del entrenador (10/11/2026)
        donde = {}
        for a in Asignacion.objects.filter(semana=semana, dia=dia).exclude(
            entrenador=None
        ).select_related("pista", "pista__sede"):
            donde.setdefault((a.entrenador_id, a.turno_id), set()).add(
                f"{a.pista.sede.nombre} {a.pista.numero}"
            )
        turnos = [
            t for t in Turno.objects.filter(activo=True)
            if hay_entrenamiento(dia, t.bloque)
        ]
        entrenadores = []
        for c in coaches:
            franjas = {}
            for t in turnos:
                pistas = sorted(donde.get((c.id, t.id), ()))
                motivo = motivo_no_disponible(c, dia, t, fecha, vacaciones, jornada, partes)
                franjas[t.id] = {
                    "pistas": pistas,
                    "libre": not pistas and motivo is None,
                    "motivo": motivo or "",
                }
            # Quien por su jornada no trabaja ese día y no tiene pista no sale
            # (19/11/2026): Jorge Milla y Salva solo aparecen los sábados. Los
            # de vacaciones o torneo siguen saliendo, con su motivo.
            if franjas and all(
                not f["pistas"] and f["motivo"].startswith("ese día no trabaja")
                for f in franjas.values()
            ):
                continue
            entrenadores.append({
                "id": c.id, "nombre": c.nombre, "foto_url": c.foto_url or "",
                "reserva": c.reserva or c.solo_manual, "franjas": franjas,
            })

        return Response({
            "dia": dia,
            "por_entrenador": por_entrenador,
            "sin_entrenador": sin_entrenador,
            "entrenadores": entrenadores,
            # Compatibilidad con la pantalla anterior.
            "entrenadores_libres": [
                {"id": e["id"], "nombre": e["nombre"], "foto_url": e["foto_url"]}
                for e in entrenadores
                if all(f["libre"] for f in e["franjas"].values())
            ],
        })


class DisponibilidadViewSet(viewsets.ModelViewSet):
    """Declarar ausencias/estados de jugadores.

    Acceso (PRD: solo Super Admin y entrenadores inician sesión):
      * Super Admin → cualquier jugador.
      * Entrenador  → solo los jugadores que puede gestionar
                      (todos, si `gestiona_todos_jugadores`, o su subconjunto).
    """

    serializer_class = DisponibilidadSerializer
    permission_classes = [IsAuthenticated]

    def _entrenador(self):
        return getattr(self.request.user, "entrenador", None)

    def _solo_viene_ademas(self, datos):
        """Desde el 10/11/2026 las faltas van todas al registro por fechas
        (`/ausencias-fechas/`); el parte semanal solo guarda «viene además»."""
        if type(self) is DisponibilidadViewSet and datos.get("estado", Estado.EXTRA) != Estado.EXTRA:
            raise ValidationError(
                {"estado": "Las faltas se apuntan en el calendario del jugador (Faltas)."})

    def create(self, request, *args, **kwargs):
        """Un parte puede cubrir varias franjas de una vez.

        «Ese día no viene ni a M1 ni a M2» es una sola decisión del entrenador,
        pero el motor consulta franja a franja, así que se guarda una fila por
        franja. Si llega `ambitos` (lista) se abanica; con `ambito` a secas se
        comporta como siempre.
        """
        ambitos = request.data.get("ambitos")
        if isinstance(ambitos, str):
            ambitos = [ambitos]
        if not ambitos:
            return super().create(request, *args, **kwargs)

        base = {k: v for k, v in request.data.items() if k != "ambitos"}
        creadas = []
        for ambito in ambitos:
            serializer = self.get_serializer(data={**base, "ambito": ambito})
            serializer.is_valid(raise_exception=True)
            self.perform_create(serializer)
            creadas.append(serializer.data)
        cabeceras = self.get_success_headers(creadas[0]) if creadas else {}
        return Response(creadas, status=status.HTTP_201_CREATED, headers=cabeceras)

    def _assert_puede(self, jugador):
        user = self.request.user
        if user.is_superadmin:
            return
        if getattr(user, "coach", None) is not None:
            from academy.scope import puede_ver_jugador
            if puede_ver_jugador(user, jugador):
                return
            raise PermissionDenied("No tienes acceso para gestionar a este jugador.")
        entrenador = self._entrenador()
        if entrenador is None:
            raise PermissionDenied("Tu usuario no está enlazado a un entrenador.")
        if not entrenador.puede_gestionar(jugador):
            raise PermissionDenied(
                "No tienes acceso para gestionar a este jugador."
            )

    def get_queryset(self):
        qs = Disponibilidad.objects.select_related("jugador", "semana")
        user = self.request.user
        # Fuente única de alcance para coach y entrenador (academy.scope).
        if not user.is_superadmin:
            from academy.scope import jugadores_visibles

            if getattr(user, "coach", None) is None and self._entrenador() is None:
                return qs.none()
            qs = qs.filter(jugador__in=jugadores_visibles(user))
        semana = self.request.query_params.get("semana")
        return qs.filter(semana=semana) if semana else qs

    def _tras_guardar(self, fila):
        """Ver `scheduling.faltas`: lo mismo que cuando se apunta por WhatsApp."""
        from .faltas import tras_guardar

        tras_guardar(fila, self.request.user)

    def _tras_quitar(self, fila):
        from .avisos_corte import avisar, rango_de

        desde, hasta = rango_de(fila)
        if fila.estado in ESTADOS_EXCLUYENTES:
            avisar(fila.jugador, desde, hasta, fila.ambito, "quita_falta",
                   self.request.user)
        elif fila.estado == Estado.EXTRA:
            avisar(fila.jugador, desde, hasta, fila.ambito, "falta",
                   self.request.user, "ya no viene además")

    def perform_create(self, serializer):
        self._solo_viene_ademas(serializer.validated_data)
        self._assert_puede(serializer.validated_data["jugador"])
        self._tras_guardar(serializer.save())

    def perform_update(self, serializer):
        self._solo_viene_ademas({"estado": serializer.validated_data.get(
            "estado", serializer.instance.estado)})
        jugador = serializer.validated_data.get(
            "jugador", serializer.instance.jugador
        )
        self._assert_puede(jugador)
        self._tras_guardar(serializer.save())

    def perform_destroy(self, instance):
        self._assert_puede(instance.jugador)
        instance.delete()
        self._tras_quitar(instance)


class DisponibilidadEntrenadorViewSet(viewsets.ModelViewSet):
    """Disponibilidad del entrenador (torneo / franjas horarias, #10).

    Solo lectura desde el 10/11/2026: lo que un entrenador no puede se apunta
    en su calendario (`VacacionesEntrenador`, «Mi agenda»).

    Un entrenador solo ve y edita SUS filas. Un coach, las de los entrenadores
    que tiene a su cargo: es quien recoge el parte del equipo y lo mete por
    ellos. El Super Admin, todas. Un entrenador suelto que mande otro
    `entrenador` se lo ignoramos y se guarda el suyo.
    """

    serializer_class = DisponibilidadEntrenadorSerializer
    http_method_names = ["get", "head", "options"]
    permission_classes = [IsAuthenticated]

    def _entrenador(self):
        return getattr(self.request.user, "entrenador", None)

    def _a_cargo(self):
        """Entrenadores por los que este usuario puede declarar, o None si
        puede por todos (dirección)."""
        user = self.request.user
        if user.is_superadmin:
            return None
        coach = getattr(user, "coach", None)
        if coach is not None and coach.activo:
            return set(coach.entrenadores.values_list("id", flat=True))
        ent = self._entrenador()
        return {ent.id} if ent else set()

    def _comprobar(self, entrenador):
        permitidos = self._a_cargo()
        if permitidos is None:
            return
        if entrenador is None or entrenador.id not in permitidos:
            raise PermissionDenied(
                "Solo puedes declarar la disponibilidad de los entrenadores "
                "que tienes a tu cargo.")

    def get_queryset(self):
        qs = DisponibilidadEntrenador.objects.select_related("entrenador", "semana")
        user = self.request.user
        if not user.is_superadmin:
            coach = getattr(user, "coach", None)
            if coach is not None:
                qs = qs.filter(entrenador__in=coach.entrenadores.all())
            else:
                ent = self._entrenador()
                qs = qs.filter(entrenador=ent) if ent else qs.none()
        semana = self.request.query_params.get("semana")
        return qs.filter(semana=semana) if semana else qs

    def perform_create(self, serializer):
        user = self.request.user
        if user.is_superadmin:
            serializer.save()
            return
        coach = getattr(user, "coach", None)
        if coach is not None and coach.activo:
            # El coach declara por su equipo, así que respeta el entrenador que
            # venga (y si no viene ninguno, el suyo).
            ent = serializer.validated_data.get("entrenador") or self._entrenador()
            self._comprobar(ent)
            serializer.save(entrenador=ent)
            return
        ent = self._entrenador()
        if ent is None:
            raise PermissionDenied("Tu usuario no está enlazado a un entrenador.")
        serializer.save(entrenador=ent)

    def perform_update(self, serializer):
        self._comprobar(serializer.instance.entrenador)
        nuevo = serializer.validated_data.get("entrenador")
        if nuevo is not None:
            self._comprobar(nuevo)
        serializer.save()

    def perform_destroy(self, instance):
        self._comprobar(instance.entrenador)
        instance.delete()


def _pistas_del_entrenador(semana_id, dia, turno_id, entrenador_id, salvo=()):
    """Las pistas en las que ya está ese entrenador en esa franja, sin contar
    las de `salvo`."""
    if not entrenador_id:
        return []
    vistas = {}
    for a in Asignacion.objects.filter(
        semana_id=semana_id, dia=dia, turno_id=turno_id, entrenador_id=entrenador_id,
    ).exclude(pista_id__in=list(salvo)).select_related("pista__sede").order_by(
        "pista__sede__nombre", "pista__numero"
    ):
        vistas.setdefault(a.pista_id, a.pista)
    return list(vistas.values())


def _bloquear_semana(semana_id):
    """Dirección toca el cuadrante a la vez desde varios ordenadores: quien
    pone entrenadores espera a que acabe el otro. Dentro de una transacción."""
    Semana.objects.select_for_update(no_key=True).filter(pk=semana_id).first()


def _preguntar_traslado(choques):
    """Un entrenador, una sola pista por franja (18/12/2026), aunque luego
    atienda también la de al lado. Si ya tiene otra a esa hora no se le pone en
    las dos: se contesta 409 y la pantalla pregunta si se le traslada (la misma
    petición con `trasladar`). `choques`: [(entrenador, turno, pistas)]."""
    def lista(pistas):
        return " y ".join(f"la pista {p.numero} ({p.sede.nombre})" for p in pistas)

    def quedan(turno, pistas):
        return (f"{lista(pistas)} {'se queda' if len(pistas) == 1 else 'se quedan'}"
                f" sin entrenador en {turno.codigo}")

    return Response({
        "error": " ".join(f"{quien.nombre} ya está en {lista(pistas)} en {turno.codigo}."
                          for quien, turno, pistas in choques),
        "pregunta_traslado": True,
        "consecuencia": " y ".join(quedan(t, pistas) for _, t, pistas in choques) + ".",
    }, status=409)


def _preguntar_no_disponible(request, semana_id, dia, turno_id, pista_id):
    """Poner a alguien a mano en una pista que esa franja no se puede usar
    (21/12/2026): se contesta 409 y la pantalla pregunta; si sigue, la misma
    petición con `aun_asi`. None = adelante."""
    from academy.models import PistaNoDisponible

    if request.data.get("aun_asi"):
        return None
    semana = Semana.objects.filter(pk=semana_id).first()
    if semana is None:
        return None
    fecha = semana.fecha_inicio + timedelta(days=int(dia))
    c = PistaNoDisponible.de(fecha, turno_id, pista_id)
    if c is None:
        return None
    cuando = f"en {c.turno.codigo}" if c.turno_id else "en todo el día"
    nota = f" ({c.nota})" if c.nota else ""
    return Response({
        "error": (f"La pista {c.pista.numero} ({c.pista.sede.nombre}) no está disponible "
                  f"{cuando} ese día: {c.get_motivo_display().lower()}{nota}."),
        "pregunta_no_disponible": True,
    }, status=409)


class AsignacionViewSet(viewsets.ModelViewSet):
    """Lectura para cualquier autenticado; los cambios a mano del cuadrante
    (swap, mover, manual_assign, set_coach, quitar, soltar) para quien toca el
    cuadrante (decisión 1)."""

    serializer_class = AsignacionSerializer
    permission_classes = [TocaCuadrante]
    queryset = Asignacion.objects.select_related(
        "jugador", "jugador__division", "entrenador", "turno", "pista", "pista__sede"
    ).all()

    def finalize_response(self, request, response, *args, **kwargs):
        from .historial import descartar_si_fallo
        descartar_si_fallo(request, response)
        return super().finalize_response(request, response, *args, **kwargs)

    def handle_exception(self, exc):
        from .historial import descartar_pendiente
        descartar_pendiente(self.request)
        return super().handle_exception(exc)

    def perform_update(self, serializer):
        from .historial import avisar_al_registro

        avisar_al_registro(serializer.save(manual=True).semana_id)

    @action(detail=True, methods=["post"])
    def soltar(self, request, pk=None):
        """Suelta la pista entera en la que está: la próxima vez que se rehaga,
        el motor vuelve a decidir sobre ella (15/10/2026). Un solo 📌 fija toda
        la pista, así que se quitan todos a la vez (15/12/2026)."""
        from .historial import registrar

        a = self.get_object()
        registrar(a.semana_id, f"Soltar la pista {a.pista.numero} "
                  f"({a.turno.codigo}, {DIAS_TXT[a.dia]})", request.user, request)
        Asignacion.objects.filter(
            semana_id=a.semana_id, dia=a.dia, turno_id=a.turno_id, pista_id=a.pista_id,
        ).update(manual=False)
        a.refresh_from_db()
        return Response(AsignacionSerializer(a).data)

    def perform_destroy(self, instance):
        """Mandar al banquillo desde el cuadrante. Se apunta para que rehacer
        el día no le vuelva a poner en ese bloque, y se guarda la foto para
        poder deshacerlo."""
        from .historial import registrar
        from .models import QuitadoAMano

        registrar(instance.semana_id,
                  f"Quitar a {instance.jugador} ({instance.turno.codigo}, {DIAS_TXT[instance.dia]})",
                  self.request.user, self.request)
        # En festivo el motor no pone a nadie: no hay nada que recordar, y si
        # luego deja de serlo, tiene que poder volver a entrar.
        fecha = instance.semana.fecha_inicio + timedelta(days=instance.dia)
        if instance.turno.bloque not in Festivo.bloques_de(fecha):
            QuitadoAMano.objects.get_or_create(
                semana_id=instance.semana_id, dia=instance.dia,
                turno_id=instance.turno_id, jugador_id=instance.jugador_id,
            )
        instance.delete()

    @action(detail=False, methods=["post"])
    def swap(self, request):
        """Drag & drop swap between two cells. campo='jugador' swaps the two
        players (row-level); campo='entrenador' swaps the coach of the two
        courts (all rows of each pista/turno)."""
        from django.db import transaction
        from academy.models import Jugador

        from .historial import registrar

        a_id = request.data.get("a")
        b_id = request.data.get("b")
        campo = request.data.get("campo", "jugador")
        with transaction.atomic():
            _bloquear_semana(Asignacion.objects.filter(
                pk=a_id).values_list("semana_id", flat=True).first())
            A = Asignacion.objects.select_for_update().get(pk=a_id)
            B = Asignacion.objects.select_for_update().get(pk=b_id)
            sobran = []
            if campo == "entrenador" and A.entrenador_id != B.entrenador_id:
                # Cada uno llega a la franja del otro: si allí ya tiene otra
                # pista, acabaría en dos a la vez.
                choques = []
                for viene, va in ((A, B), (B, A)):
                    salvo = {va.pista_id}
                    if (A.dia, A.turno_id) == (B.dia, B.turno_id):
                        salvo.add(viene.pista_id)
                    pistas = _pistas_del_entrenador(
                        va.semana_id, va.dia, va.turno_id, viene.entrenador_id, salvo)
                    if pistas:
                        choques.append((viene.entrenador, va.turno, pistas))
                        sobran.append((va, [p.id for p in pistas]))
                if choques and not request.data.get("trasladar"):
                    return _preguntar_traslado(choques)
            registrar(A.semana_id,
                      f"Intercambiar {A.jugador if campo == 'jugador' else A.entrenador or 'entrenador'}"
                      f" y {B.jugador if campo == 'jugador' else B.entrenador or 'entrenador'}"
                      f" ({DIAS_TXT[A.dia]})", request.user, request)

            if campo == "entrenador":
                ca, cb = A.entrenador_id, B.entrenador_id
                for va, pistas in sobran:
                    Asignacion.objects.filter(
                        semana=va.semana, dia=va.dia, turno=va.turno, pista_id__in=pistas
                    ).update(entrenador=None, manual=True)
                Asignacion.objects.filter(
                    semana=A.semana, dia=A.dia, turno=A.turno, pista=A.pista
                ).update(entrenador=cb, manual=True)
                Asignacion.objects.filter(
                    semana=B.semana, dia=B.dia, turno=B.turno, pista=B.pista
                ).update(entrenador=ca, manual=True)
            else:
                ja, jb = A.jugador_id, B.jugador_id
                if ja != jb:
                    # Park A on a free player so the unique (semana,dia,turno,
                    # jugador) constraint never clashes mid-swap.
                    used = set(
                        Asignacion.objects.filter(
                            semana=A.semana, dia=A.dia, turno=A.turno
                        ).values_list("jugador_id", flat=True)
                    )
                    temp = (
                        Jugador.objects.exclude(id__in=used | {ja, jb})
                        .values_list("id", flat=True).first()
                    ) or jb
                    A.jugador_id = temp; A.manual = True; A.save()
                    B.jugador_id = ja; B.manual = True; B.save()
                    A.jugador_id = jb; A.save()
        return Response({"ok": True})

    @action(detail=False, methods=["post"])
    def mover(self, request):
        """Llevar a un jugador que ya está en el cuadrante a otra pista, aunque
        esté vacía —o a otra franja del mismo día—.

        El swap solo sirve cuando hay alguien enfrente con quien cambiarse; esto
        es lo que permite abrir una pista vacía con gente que ya está colocada.
        En la pista de destino manda su entrenador: si ya tiene uno, el que
        llega entrena con él; si está vacía, la pista se queda sin entrenador
        hasta que se le ponga uno.
        """
        from academy.models import Pista

        from engine.service import hay_entrenamiento

        asignacion_id = request.data.get("asignacion")
        pista_id = request.data.get("pista")
        if not asignacion_id or not pista_id:
            return Response({"error": "Faltan parámetros."}, status=400)
        a = Asignacion.objects.filter(pk=asignacion_id).first()
        if a is None:
            return Response({"error": "Esa asignación ya no existe."}, status=404)
        from .historial import registrar
        registrar(a.semana_id, f"Mover a {a.jugador} ({a.turno.codigo}, {DIAS_TXT[a.dia]})",
                  request.user, request)

        turno = (Turno.objects.filter(pk=request.data.get("turno")).first()
                 if request.data.get("turno") else a.turno)
        dia = int(request.data.get("dia", a.dia))
        if turno is None:
            return Response({"error": "Esa franja no existe."}, status=400)
        if not hay_entrenamiento(dia, turno.bloque):
            return Response(
                {"error": "Ese día no se entrena en ese bloque (el club cierra "
                          "los miércoles por la tarde)."},
                status=400,
            )
        if (a.pista_id == int(pista_id) and a.turno_id == turno.id and a.dia == dia):
            return Response({"ok": True, "sin_cambios": True})

        vecinas = Asignacion.objects.filter(
            semana=a.semana, dia=dia, turno=turno, pista_id=pista_id
        ).exclude(pk=a.pk)
        if Asignacion.objects.filter(
            semana=a.semana, dia=dia, turno=turno, jugador=a.jugador
        ).exclude(pk=a.pk).exists():
            return Response(
                {"error": "El jugador ya tiene asignación en esa franja."},
                status=409,
            )
        pista = Pista.objects.select_related("sede").filter(pk=pista_id).first()
        if pista is None:
            return Response({"error": "Esa pista no existe."}, status=404)
        tope = pista.sede.densidad_max or pista.sede.densidad_default
        if vecinas.count() >= tope:
            return Response(
                {"error": f"La pista está llena ({vecinas.count()}/{tope})."},
                status=409,
            )
        pregunta = _preguntar_no_disponible(request, a.semana_id, dia, turno.id, pista.id)
        if pregunta is not None:
            return pregunta

        a.pista = pista
        a.turno = turno
        a.dia = dia
        # Una pista, un entrenador: el que llega se pone con el de la pista, y
        # si la pista estaba vacía se queda sin entrenador.
        primera = vecinas.first()
        a.entrenador_id = primera.entrenador_id if primera else None
        a.manual = True
        a.save()
        return Response(AsignacionSerializer(a).data)

    @action(detail=False, methods=["post"])
    def mover_pista(self, request):
        """Llevar una pista entera —jugadores y entrenador— a otra.

        Si la de destino está vacía se muda; si tiene gente, se intercambian
        las dos. Sirve para reordenar el cuadrante sin tener que arrastrar de
        uno en uno.
        """
        from django.db import transaction

        from academy.models import Pista
        from engine.service import hay_entrenamiento

        semana_id = request.data.get("semana")
        dia = request.data.get("dia")
        turno_id = request.data.get("turno")
        desde_pista = request.data.get("desde_pista")
        pista_id = request.data.get("pista")
        desde_dia = int(request.data.get("desde_dia", dia if dia is not None else 0))
        desde_turno = request.data.get("desde_turno") or turno_id
        if not all([semana_id, dia is not None, turno_id, desde_pista, pista_id]):
            return Response({"error": "Faltan parámetros."}, status=400)
        dia = int(dia)
        if (str(desde_pista), str(desde_turno), desde_dia) == (str(pista_id), str(turno_id), dia):
            return Response({"ok": True, "sin_cambios": True})

        turno = Turno.objects.filter(pk=turno_id).first()
        if turno is None:
            return Response({"error": "Esa franja no existe."}, status=400)
        if not hay_entrenamiento(dia, turno.bloque):
            return Response(
                {"error": "Ese día no se entrena en ese bloque (el club cierra "
                          "los miércoles por la tarde)."},
                status=400,
            )

        origen = list(Asignacion.objects.filter(
            semana_id=semana_id, dia=desde_dia, turno_id=desde_turno, pista_id=desde_pista))
        destino = list(Asignacion.objects.filter(
            semana_id=semana_id, dia=dia, turno_id=turno_id, pista_id=pista_id))
        if not origen:
            return Response({"error": "La pista de origen está vacía."}, status=409)

        def caben(filas, pista_pk):
            pista = Pista.objects.select_related("sede").get(pk=pista_pk)
            return len(filas) <= (pista.sede.densidad_max or pista.sede.densidad_default)

        if not caben(origen, pista_id) or (destino and not caben(destino, desde_pista)):
            return Response(
                {"error": "No caben: las pistas tienen capacidades distintas."},
                status=409,
            )
        # Cambiar de franja puede chocar con el jugador que ya esté en ella.
        if (str(desde_turno), desde_dia) != (str(turno_id), dia):
            jug_origen = {a.jugador_id for a in origen}
            jug_destino = {a.jugador_id for a in destino}
            choca = Asignacion.objects.filter(
                semana_id=semana_id, dia=dia, turno_id=turno_id, jugador_id__in=jug_origen
            ).exclude(pista_id=pista_id).exists() or Asignacion.objects.filter(
                semana_id=semana_id, dia=desde_dia, turno_id=desde_turno,
                jugador_id__in=jug_destino,
            ).exclude(pista_id=desde_pista).exists()
            if choca:
                return Response(
                    {"error": "Alguno de esos jugadores ya entrena en la otra franja."},
                    status=409,
                )
            # El entrenador viaja con la pista: si en la franja de destino ya
            # está dando otra, acabaría en dos a la vez.
            def ocupado(filas, d, t, pista):
                ids = {a.entrenador_id for a in filas if a.entrenador_id}
                return ids and Asignacion.objects.filter(
                    semana_id=semana_id, dia=d, turno_id=t,
                    entrenador_id__in=ids,
                ).exclude(pista_id=pista).exists()

            if (ocupado(origen, dia, turno_id, pista_id)
                    or ocupado(destino, desde_dia, desde_turno, desde_pista)):
                return Response(
                    {"error": "Ese entrenador ya está en otra pista de esa "
                              "franja. Quítalo antes de mover la pista."},
                    status=409,
                )

        pregunta = _preguntar_no_disponible(request, semana_id, dia, turno_id, pista_id)
        if pregunta is not None:
            return pregunta

        with transaction.atomic():
            from .historial import registrar
            registrar(semana_id, f"Mover una pista entera ({DIAS_TXT[int(desde_dia)]})",
                      request.user, request)
            # El destino se aparta primero: las dos pistas pueden cruzarse.
            for a in destino:
                a.pista_id = desde_pista
                a.dia = desde_dia
                a.turno_id = desde_turno
                a.manual = True
                a.save()
            for a in origen:
                a.pista_id = pista_id
                a.dia = dia
                a.turno_id = turno_id
                a.manual = True
                a.save()
        return Response({"ok": True, "movidas": len(origen), "intercambiadas": len(destino)})

    @action(detail=False, methods=["post"])
    def manual_assign(self, request):
        """Asignar manualmente un jugador a una pista/turno desde el panel.
        Crea una Asignacion con manual=True. Respeta capacidad de la pista
        y evita duplicados (semana, dia, turno, jugador)."""
        from academy.models import Pista

        jugador_id = request.data.get("jugador_id")
        semana_id = request.data.get("semana")
        dia = request.data.get("dia")
        turno_id = request.data.get("turno")
        pista_id = request.data.get("pista")

        if not all([jugador_id, semana_id, dia is not None, turno_id, pista_id]):
            return Response({"error": "Faltan parámetros."}, status=400)

        from engine.service import hay_entrenamiento

        turno = Turno.objects.filter(pk=turno_id).first()
        if turno is not None and not hay_entrenamiento(int(dia), turno.bloque):
            return Response(
                {"error": "Ese día no se entrena en ese bloque (el club cierra "
                          "los miércoles por la tarde)."},
                status=400,
            )

        # ¿Ya asignado a este turno ese día?
        existing = Asignacion.objects.filter(
            semana_id=semana_id, dia=dia, turno_id=turno_id, jugador_id=jugador_id
        ).first()
        if existing:
            return Response(
                {"error": "El jugador ya tiene asignación en este turno."},
                status=409,
            )

        # ¿Capacidad de la pista? El auto-emparejamiento llena hasta
        # `densidad_default` (2), pero manualmente se puede forzar hasta
        # `densidad_max` (4) — p. ej. para colocar a un "no disponible".
        pista = Pista.objects.select_related("sede").get(pk=pista_id)
        tope = pista.sede.densidad_max or pista.sede.densidad_default
        count = Asignacion.objects.filter(
            semana_id=semana_id, dia=dia, turno_id=turno_id, pista_id=pista_id
        ).count()
        if count >= tope:
            return Response(
                {"error": f"La pista está llena ({count}/{tope})."},
                status=409,
            )
        pregunta = _preguntar_no_disponible(request, semana_id, dia, turno_id, pista_id)
        if pregunta is not None:
            return pregunta

        # Estado efectivo del jugador ese día/turno: si está "no disponible",
        # la celda forzada conserva su color/estado en el cuadrante.
        turno = Turno.objects.get(pk=turno_id)
        estado = _effective_state(
            _overrides(Semana.objects.get(pk=semana_id), int(dia)),
            int(jugador_id),
            turno,
        )
        from .historial import registrar
        registrar(semana_id, f"Colocar a {Jugador.objects.filter(pk=jugador_id).first() or 'un jugador'}"
                  f" ({turno.codigo}, {DIAS_TXT[int(dia)]})", request.user, request)
        # Una pista, un entrenador: quien entra en una pista que ya tiene
        # gente entrena con el suyo.
        vecina = Asignacion.objects.filter(
            semana_id=semana_id, dia=dia, turno_id=turno_id, pista_id=pista_id
        ).first()
        asig = Asignacion.objects.create(
            semana_id=semana_id,
            dia=dia,
            turno_id=turno_id,
            pista_id=pista_id,
            jugador_id=jugador_id,
            entrenador_id=vecina.entrenador_id if vecina else None,
            estado=estado,
            manual=True,
        )
        return Response(AsignacionSerializer(asig).data, status=201)

    @action(detail=False, methods=["post"])
    def set_coach(self, request):
        """Poner (o quitar) el entrenador de una pista y turno, en todas sus
        filas.

        `entrenador_id` vacío deja la pista sin entrenador. Con `desde_pista`
        se le quita además de la pista de la que viene, que es lo que convierte
        el arrastre de una pista a otra en un traslado y no en un duplicado.

        Se puede poner a cualquiera, también a quien tiene el día declarado
        libre: desde el cuadrante manda la dirección. Pero en una sola pista por
        franja: si ya está en otra, se pregunta y con `trasladar` deja la otra.
        """
        from django.db import transaction

        from academy.models import Pista

        semana_id = request.data.get("semana")
        dia = request.data.get("dia")
        turno_id = request.data.get("turno")
        pista_id = request.data.get("pista")
        entrenador_id = request.data.get("entrenador_id") or None
        desde_pista = request.data.get("desde_pista")
        if not all([semana_id, dia is not None, turno_id, pista_id]):
            return Response({"error": "Faltan parámetros."}, status=400)
        from .historial import registrar

        dia, turno_id, pista_id = int(dia), int(turno_id), int(pista_id)
        origen = None   # (día, franja, pista) de la que se le arrastra
        if desde_pista and int(desde_pista) != pista_id:
            origen = (int(request.data.get("desde_dia", dia)),
                      int(request.data.get("desde_turno", turno_id)), int(desde_pista))
        with transaction.atomic():
            _bloquear_semana(semana_id)
            destino = Asignacion.objects.filter(
                semana_id=semana_id, dia=dia, turno_id=turno_id, pista_id=pista_id)
            if not destino.exists():
                return Response(
                    {"error": "La pista está vacía: coloca primero a los jugadores "
                              "y después al entrenador."},
                    status=409,
                )
            quien = (Entrenador.objects.filter(pk=entrenador_id).first()
                     if entrenador_id else None)
            turno = Turno.objects.get(pk=turno_id)
            pista = Pista.objects.get(pk=pista_id)
            otras = _pistas_del_entrenador(
                semana_id, dia, turno_id, entrenador_id, [pista_id])
            # La pista de la que se arrastra ya se queda sin él: no se pregunta.
            sobran = [p for p in otras if (dia, turno_id, p.id) != origen]
            if sobran and not request.data.get("trasladar"):
                return _preguntar_traslado([(quien, turno, sobran)])

            cuando = f"({turno.codigo}, {DIAS_TXT[dia]})"
            if quien is None:
                que = f"Quitar el entrenador de la pista {pista.numero} {cuando}"
            elif otras:
                de = " y ".join(
                    f"{p.numero}" + ("" if p.sede_id == pista.sede_id else f" de {p.sede.nombre}")
                    for p in otras)
                que = f"Pasar a {quien.nombre} de la pista {de} a la {pista.numero} {cuando}"
            else:
                que = f"Poner a {quien.nombre} en la pista {pista.numero} {cuando}"
            registrar(semana_id, que, request.user, request)
            if origen:
                Asignacion.objects.filter(
                    semana_id=semana_id, dia=origen[0], turno_id=origen[1],
                    pista_id=origen[2],
                ).update(entrenador=None, manual=True)
            if sobran:
                Asignacion.objects.filter(
                    semana_id=semana_id, dia=dia, turno_id=turno_id, pista__in=sobran,
                ).update(entrenador=None, manual=True)
            n = destino.update(entrenador_id=entrenador_id, manual=True)
        return Response({"ok": True, "actualizadas": n})


class AusenciaJugadorViewSet(DisponibilidadViewSet):
    """Ausencias declaradas por RANGO DE FECHAS.

    Hereda el control de alcance de `DisponibilidadViewSet` — cada entrenador
    solo toca a sus jugadores — y cambia únicamente el modelo: aquí una lesión
    de tres semanas es una fila con ida y vuelta, no quince partes diarios.
    """

    serializer_class = AusenciaJugadorSerializer

    def get_queryset(self):
        from datetime import date as _date

        qs = AusenciaJugador.objects.select_related("jugador", "declarada_por", "creada_por")
        user = self.request.user
        if not user.is_superadmin:
            from academy.scope import jugadores_visibles

            if getattr(user, "coach", None) is None and self._entrenador() is None:
                return qs.none()
            qs = qs.filter(jugador__in=jugadores_visibles(user))
        p = self.request.query_params
        if p.get("jugador"):
            qs = qs.filter(jugador=p["jugador"])
        # Las faltas que pisan un periodo (la lista de Faltas de una semana).
        try:
            desde = _date.fromisoformat(p["desde"]) if p.get("desde") else None
            hasta = _date.fromisoformat(p["hasta"]) if p.get("hasta") else None
        except ValueError:
            desde = hasta = None
        if desde:
            qs = qs.filter(fecha_fin__gte=desde)
        if hasta:
            qs = qs.filter(fecha_inicio__lte=hasta)
        return qs.order_by("fecha_inicio", "jugador__nombre", "id")

    def perform_create(self, serializer):
        self._assert_puede(serializer.validated_data["jugador"])
        # Siempre queda quién la apuntó y cuándo, sea entrenador o no.
        self._tras_guardar(serializer.save(
            declarada_por=self._entrenador(), creada_por=self.request.user))

    @action(detail=True, methods=["post"])
    def quitar_dias(self, request, pk=None):
        """Quitar solo unos días de la falta: «ha vuelto del torneo el
        miércoles». Sin `hasta`, desde `desde` hasta el final."""
        from .faltas import quitar
        from .recorte import fechas_a_quitar

        fila = self.get_object()
        self._assert_puede(fila.jugador)
        desde, hasta = fechas_a_quitar(request.data, fila.fecha_fin)
        try:
            quedan = quitar(fila, desde, hasta, request.user)
        except ValueError as e:
            return Response({"error": str(e)}, status=400)
        return Response({"quedan": self.get_serializer(quedan, many=True).data})
