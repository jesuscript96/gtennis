from copy import copy
from datetime import date
from collections import defaultdict

from django.db import transaction
from django.db.models import Case, IntegerField, Q, Value, When
from rest_framework import filters, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from scheduling.falta_entrenador import al_declarar, al_quitar

from . import pesos
from .models import (
    Aviso,
    Coach,
    Contrato,
    Division,
    Entrenador,
    Escuela,
    Feedback,
    Invitado,
    HorarioEntrenador,
    HorarioJugador,
    Jugador,
    Pista,
    PreferenciaPareja,
    PreferenciaSuperficie,
    Rencilla,
    ResponsableJugador,
    Sede,
    TareaMantenimiento,
    Turno,
    VacacionesEntrenador,
    VetoEntrenador,
    VisitaInvitado,
    q_sin_baja,
)
from . import envios, grupos
from .faltas_repetidas import texto_repetidas, tramos_nuevos
from .permissions import (
    DireccionOrCoachWrite, ReadOnlyOrDireccion, ReglasJugador, aprueba_invitados, es_administracion,
    es_coach, es_direccion, mueve_divisiones, toca_cuadrante, ve_reglas_jugador,
)
from .scope import (
    coaches_del_entrenador,
    coaches_visibles,
    entrenadores_visibles,
    jugadores_visibles,
)
from .serializers import (
    AvisoSerializer,
    CoachSerializer,
    ContratoSerializer,
    DivisionSerializer,
    EntrenadorSerializer,
    EscuelaSerializer,
    FeedbackSerializer,
    InvitadoSerializer,
    VisitaInvitadoSerializer,
    JugadorSerializer,
    JugadorTurnosSerializer,
    PistaSerializer,
    PreferenciaSuperficieSerializer,
    RencillaSerializer,
    ResponsableJugadorSerializer,
    SedeSerializer,
    TareaMantenimientoSerializer,
    TurnoSerializer,
    VacacionesEntrenadorSerializer,
)


class SedeViewSet(viewsets.ModelViewSet):
    queryset = Sede.objects.prefetch_related("pistas").all()
    serializer_class = SedeSerializer
    permission_classes = [ReadOnlyOrDireccion]


class PistaViewSet(viewsets.ModelViewSet):
    queryset = Pista.objects.select_related("sede").all()
    serializer_class = PistaSerializer
    permission_classes = [ReadOnlyOrDireccion]


class TurnoViewSet(viewsets.ModelViewSet):
    queryset = Turno.objects.all()
    serializer_class = TurnoSerializer
    permission_classes = [ReadOnlyOrDireccion]

    def get_queryset(self):
        """Por defecto solo los turnos en uso.

        Las franjas de escuela de noche existen en la base pero están fuera
        del reparto; si la API las devuelve, acaban en los desplegables y
        alguien acaba eligiendo un turno que no se monta. Dirección puede
        verlas todas con `?todos=1`.
        """
        qs = Turno.objects.all()
        if self.request.query_params.get("todos"):
            return qs
        return qs.filter(activo=True)


class DivisionViewSet(viewsets.ModelViewSet):
    queryset = Division.objects.all()
    serializer_class = DivisionSerializer
    permission_classes = [ReadOnlyOrDireccion]

    @action(detail=False, methods=["get"])
    def permisos(self, request):
        """¿Puede quien pregunta mover alumnos de división en la vista?"""
        return Response({"puede_mover": mueve_divisiones(request.user)})

    @action(detail=False, methods=["post"], permission_classes=[IsAuthenticated])
    def mover(self, request):
        """`{jugador, division}` → cambia la división del alumno (`division`
        vacío = sin división). Solo dirección, desde Grupos (decisión 5)."""
        if not mueve_divisiones(request.user):
            raise PermissionDenied("La división la cambia dirección.")
        jugador = Jugador.objects.filter(pk=request.data.get("jugador"), activo=True).select_related("division").first()
        if jugador is None:
            raise NotFound("Ese alumno no existe o no está activo.")
        destino = request.data.get("division")
        division = None
        if destino not in (None, ""):
            division = Division.objects.filter(pk=destino).first()
            if division is None:
                raise ValidationError({"division": "Esa división no existe."})
        anterior = jugador.division
        if (anterior.pk if anterior else None) != (division.pk if division else None):
            jugador.division = division
            jugador.save(update_fields=["division"])
        return Response({
            "jugador": jugador.id,
            "division": division.nivel if division else None,
            "anterior": anterior.nivel if anterior else None,
            "anterior_id": anterior.pk if anterior else None,
            "orden_division": jugador.orden_division,
        })

    @action(detail=False, methods=["post"], permission_classes=[IsAuthenticated])
    def ordenar(self, request):
        """`{division, orden: [jugadores]}` → el ranking de la división, del
        mejor al último (27/10/2026). Quien no venga en la lista y esté en la
        división se queda detrás, en el orden que tenía. Mismos permisos que
        mover de división."""
        if not mueve_divisiones(request.user):
            raise PermissionDenied("El ranking de las divisiones lo ordena dirección.")
        division = Division.objects.filter(pk=request.data.get("division")).first()
        if division is None:
            raise ValidationError({"division": "Esa división no existe."})
        try:
            orden = [int(x) for x in request.data.get("orden") or []]
        except (TypeError, ValueError):
            raise ValidationError({"orden": "Lista de alumnos no válida."})
        de_la_division = {
            j.id: j for j in Jugador.objects.filter(division=division, activo=True)}
        ajenos = [x for x in orden if x not in de_la_division]
        if ajenos:
            raise ValidationError({"orden": "Hay alumnos que no son de esta división."})
        resto = sorted(
            (j for jid, j in de_la_division.items() if jid not in set(orden)),
            key=lambda j: (j.orden_division is None, j.orden_division or 0, j.nombre))
        filas = [de_la_division[x] for x in dict.fromkeys(orden)] + resto
        with transaction.atomic():
            for n, j in enumerate(filas, start=1):
                if j.orden_division != n:
                    j.orden_division = n
                    Jugador.objects.filter(pk=j.pk).update(orden_division=n)
        return Response({"division": division.id,
                         "orden": [{"id": j.id, "orden_division": j.orden_division} for j in filas]})


class EntrenadorViewSet(viewsets.ModelViewSet):
    queryset = Entrenador.objects.all()
    serializer_class = EntrenadorSerializer
    permission_classes = [DireccionOrCoachWrite]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["nombre"]
    ordering_fields = ["nombre", "activo"]

    def get_queryset(self):
        user = self.request.user
        if not user.is_authenticated:
            return super().get_queryset()
        return entrenadores_visibles(user).select_related("user", "whatsapp")

    def perform_create(self, serializer):
        if not es_direccion(self.request.user) and (
                serializer.validated_data.get("gestiona_todos_jugadores")
                or serializer.validated_data.get("activo") is False):
            raise PermissionDenied("Eso solo lo cambia dirección.")
        # Un coach que da de alta un entrenador lo añade a su propio equipo.
        ent = serializer.save()
        coach = getattr(self.request.user, "coach", None)
        if coach is not None and not self.request.user.is_superadmin:
            coach.entrenadores.add(ent)

    # Lo que solo cambia dirección en la ficha de un entrenador (10/11/2026):
    # quién ve a todos los jugadores. Las altas y bajas («Activo»), dirección
    # y el head coach para los de su grupo, como antes (11/11/2026).
    SOLO_DIRECCION = ("gestiona_todos_jugadores",)

    def perform_update(self, serializer):
        user = self.request.user
        if not es_direccion(user):
            datos, inst = serializer.validated_data, serializer.instance
            for campo in self.SOLO_DIRECCION:
                if campo in datos and datos[campo] != getattr(inst, campo):
                    raise PermissionDenied("Eso solo lo cambia dirección.")
            if "activo" in datos and datos["activo"] != inst.activo:
                coach = getattr(user, "coach", None)
                if coach is None or not coach.entrenadores.filter(pk=inst.pk).exists():
                    raise PermissionDenied("Solo das de alta o de baja a los entrenadores de tu grupo.")
        serializer.save()

    def perform_destroy(self, instance):
        if not es_direccion(self.request.user):
            raise PermissionDenied("Solo dirección borra entrenadores.")
        instance.delete()


class CoachViewSet(viewsets.ModelViewSet):
    """Gestión de coaches (#16). Solo la dirección deportiva los administra;
    un coach puede consultar su propia ficha."""

    queryset = Coach.objects.prefetch_related("entrenadores").all()
    serializer_class = CoachSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        u = self.request.user
        qs = Coach.objects.prefetch_related("entrenadores")
        if u.is_superadmin:
            return qs
        coach = getattr(u, "coach", None)
        return qs.filter(pk=coach.pk) if coach else qs.none()

    def _assert_direccion(self):
        if not self.request.user.is_superadmin:
            raise PermissionDenied("Solo la dirección deportiva gestiona coaches.")

    def perform_create(self, serializer):
        self._assert_direccion()
        serializer.save()

    def perform_update(self, serializer):
        # Un head coach no se amplía su propio bloque (10/11/2026): qué
        # entrenadores lleva cada uno lo decide dirección.
        self._assert_direccion()
        serializer.save()

    def perform_destroy(self, instance):
        self._assert_direccion()
        instance.delete()


class JugadorViewSet(viewsets.ModelViewSet):
    queryset = Jugador.objects.filter(activo=True).select_related("division", "entrenador_responsable").all()
    serializer_class = JugadorSerializer

    def get_serializer_class(self):
        """El entrenador no gestiona la ficha del alumno.

        Solo ve cuándo entrena: su franja de mañana, la de tarde y los cambios
        por día — y desde el 30/10/2026 ni eso lo cambia (`perform_update`).
        Datos personales, división, escuela, contactos y notas quedan fuera de
        su serializer. Dirección y coaches siguen con la ficha completa.
        """
        user = self.request.user
        if (user.is_authenticated and not user.is_superadmin
                and not getattr(user, "is_coach", False)
                and getattr(user, "entrenador", None) is not None):
            return JugadorTurnosSerializer
        return JugadorSerializer
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["nombre"]
    ordering_fields = ["nombre", "edad"]

    def get_queryset(self):
        base = Jugador.objects.select_related(
            "division", "entrenador_responsable", "escuela", "datos_informe"
        ).prefetch_related("cogestores")
        # La lista enseña solo a los que están en activo, pero una ficha
        # concreta se abre siempre: si no, al alumno que se dio de baja no hay
        # manera de volver a darle de alta ni de corregirle nada — desaparece.
        pide_todos = self.request.query_params.get("todos") in (
            "1", "true", "si", "sí",
        )
        escuela = self.request.query_params.get("escuela")
        if self.action == "list" and not pide_todos:
            # Los de Competición de tardes tienen la ficha inactiva (no entran
            # al cuadrante) sin estar de baja: al elegir su escuela, salen.
            ver = Q(activo=True)
            if escuela:
                ver |= Q(escuela__solo_informes=True)
            base = base.filter(ver)
        # El invitado es un Jugador para que el motor lo coloque, pero no un
        # alumno del club: se lleva en «Invitados». Es opcional porque los
        # desplegables (faltas, rencillas…) sí tienen que seguir viéndolo.
        if self.action == "list" and self.request.query_params.get("sin_invitados"):
            base = base.filter(invitaciones__isnull=True)
        if escuela == "sin":
            base = base.filter(escuela__isnull=True)
        elif escuela and escuela.isdigit():
            base = base.filter(escuela_id=escuela)
        user = self.request.user
        if not user.is_authenticated:
            return base
        return jugadores_visibles(user, base=base)

    DIAS_SEMANA = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]

    @action(detail=True, methods=["get"])
    def agenda(self, request, pk=None):
        """La agenda del propio alumno: lo que tiene hoy y lo que tiene esta
        semana.

        El entrenador abre a un jugador suyo y quiere saber cuándo entrena y
        con quién, no solo qué franjas tiene declaradas. Si la semana ya está
        generada se devuelve el cuadrante real (pista, hora, entrenador y
        compañeros); si todavía no lo está, se devuelve lo previsto según su
        horario, marcado como tal para no confundir una cosa con la otra.
        """
        from collections import defaultdict
        from datetime import date, timedelta

        from scheduling.models import (
            Asignacion, AusenciaJugador, Disponibilidad, Estado, Festivo, Semana,
        )

        jugador = self.get_object()
        try:
            fecha = date.fromisoformat(request.query_params["fecha"])
        except (KeyError, ValueError):
            fecha = date.today()
        lunes = fecha - timedelta(days=fecha.weekday())
        semana = Semana.objects.filter(fecha_inicio=lunes).first()

        sesiones = defaultdict(list)
        if semana is not None:
            mias = list(
                Asignacion.objects.filter(semana=semana, jugador=jugador)
                .select_related("turno", "pista", "pista__sede", "entrenador")
                .order_by("dia", "turno__orden")
            )
            companeros = defaultdict(list)
            if mias:
                filtro = Q()
                for a in mias:
                    filtro |= Q(dia=a.dia, turno_id=a.turno_id, pista_id=a.pista_id)
                for otro in (
                    Asignacion.objects.filter(semana=semana).filter(filtro)
                    .exclude(jugador=jugador).select_related("jugador")
                ):
                    companeros[(otro.dia, otro.turno_id, otro.pista_id)].append(
                        otro.jugador.nombre
                    )
            from scheduling.satelites import satelite_de
            from scheduling.serializers import falta_de

            faltas, satelites = {}, {}
            for a in mias:
                inicio, fin = a.turno.horas(lunes + timedelta(days=a.dia))
                sesiones[a.dia].append({
                    "falta": falta_de(a, faltas),
                    "turno": a.turno.codigo,
                    "hora_inicio": inicio.strftime("%H:%M"),
                    "hora_fin": fin.strftime("%H:%M"),
                    "pista": a.pista.numero,
                    "sede": satelite_de(a, satelites) or a.pista.sede.nombre,
                    "es_satelite": a.pista.sede.es_satelite,
                    "entrenador": a.entrenador.nombre if a.entrenador_id else None,
                    "estado": a.estado,
                    "companeros": sorted(
                        companeros.get((a.dia, a.turno_id, a.pista_id), [])
                    ),
                    "previsto": False,
                })

        # Lo previsto: su horario declarado, para los días que el cuadrante aún
        # no cubre. Sin esto la pantalla sale vacía hasta que dirección genera
        # la semana, que es justo cuando el entrenador la mira.
        turnos = {t.id: t for t in Turno.objects.all()}
        horario = {h.dia: h for h in jugador.horario.all()}
        festivos = {(f.fecha - lunes).days: f for f in Festivo.objects.filter(
            fecha__gte=lunes, fecha__lte=lunes + timedelta(days=5))}
        # Los cambios de horario por fechas mandan sobre el habitual.
        from .cambio_horario import cambios_de_la_semana, resumen_dia
        cambiados = cambios_de_la_semana(jugador, lunes)
        horario.update(cambiados)
        for d in range(6):
            if sesiones[d]:
                continue
            fila = horario.get(d)
            if fila is not None:
                ids = [fila.turno_manana_id, fila.turno_tarde_id]
            else:
                ids = [jugador.turno_manana_id, jugador.turno_tarde_id]
            dia_fecha = lunes + timedelta(days=d)
            for tid in ids:
                t = turnos.get(tid)
                if t is None or (d in festivos and t.bloque in festivos[d].bloques):
                    continue
                inicio, fin = t.horas(dia_fecha)
                sesiones[d].append({
                    "turno": t.codigo,
                    "hora_inicio": inicio.strftime("%H:%M"),
                    "hora_fin": fin.strftime("%H:%M"),
                    "pista": None, "sede": None, "es_satelite": False,
                    "entrenador": None, "estado": None, "companeros": [],
                    "previsto": True,
                })

        # Lo que su entrenador ha apuntado de más: «el jueves viene también a
        # M2». Si ya está colocado sale además como sesión; si no, sale aquí.
        extras = defaultdict(list)
        if semana is not None:
            for dsp in Disponibilidad.objects.filter(
                semana=semana, jugador=jugador, estado=Estado.EXTRA
            ):
                extras[dsp.dia].append(dsp.ambito)

        bajas = list(
            AusenciaJugador.objects.filter(
                jugador=jugador,
                fecha_inicio__lte=lunes + timedelta(days=6),
                fecha_fin__gte=lunes,
            )
        )
        hoy = date.today()
        dias = []
        for d in range(7):
            # El domingo solo sale si se le ha puesto a mano (30/12/2026).
            if d == 6 and not sesiones[d]:
                continue
            dia_fecha = lunes + timedelta(days=d)
            baja = next(
                (b for b in bajas if b.fecha_inicio <= dia_fecha <= b.fecha_fin), None
            )
            dias.append({
                "dia": d,
                "nombre": self.DIAS_SEMANA[d],
                "fecha": dia_fecha,
                "es_hoy": dia_fecha == hoy,
                "sesiones": sesiones[d],
                "alta": jugador.en_alta(dia_fecha),
                # Ya empezó, pero ese día está de baja (30/12/2026).
                "de_baja": bool(jugador.fecha_baja and dia_fecha > jugador.fecha_baja
                                and not jugador.en_alta(dia_fecha)),
                "extras": sorted(extras[d]),
                "festivo": None if d not in festivos else {
                    "ambito": festivos[d].ambito, "nombre": festivos[d].nombre},
                "cambio_horario": resumen_dia(cambiados[d]) if d in cambiados else None,
                "ausencia": None if baja is None else {
                    "estado": baja.get_estado_display(),
                    "ambito": baja.get_ambito_display(),
                    "nota": baja.nota,
                },
            })
        return Response({
            "jugador": {
                "id": jugador.id,
                "nombre": jugador.nombre,
                "division": jugador.division.nivel if jugador.division_id else None,
                "escuela": jugador.escuela.nombre if jugador.escuela_id else None,
                "fecha_alta": jugador.fecha_alta,
            },
            "fecha": fecha,
            "hay_semana": semana is not None,
            "semana": None if semana is None else {
                "fecha_inicio": semana.fecha_inicio,
                "estado": semana.estado,
            },
            "hoy": next((d for d in dias if d["es_hoy"]), None),
            "dias": dias,
        })

    @action(detail=True, methods=["post", "delete"])
    def extra(self, request, pk=None):
        """Excepción puntual: ese día, en esa franja, el alumno viene aunque su
        horario no lo diga.

        La apunta su entrenador (o dirección). Queda como un parte de la semana
        con estado «viene además», que el motor lee como «entra sí o sí» cada
        vez que genera. Si la semana ya está generada, además se le busca sitio
        ahora mismo: una pista de esa franja con hueco, sin vetos y con
        compañeros a ±1 división. Si no cabe, se dice; no se le cuela.

        POST {fecha, turno, nota?}  ·  DELETE ?fecha=…&turno=…
        """
        from collections import defaultdict
        from datetime import date, timedelta

        from engine.service import hay_entrenamiento
        from scheduling.models import Asignacion, Disponibilidad, Estado, Semana

        jugador = self.get_object()
        datos = request.data if request.method == "POST" else request.query_params
        try:
            fecha = date.fromisoformat(str(datos.get("fecha")))
        except ValueError:
            return Response({"error": "Falta la fecha."}, status=400)
        turno = Turno.objects.filter(codigo=datos.get("turno"), activo=True).first()
        if turno is None:
            return Response({"error": "Esa franja no existe."}, status=400)
        dia = fecha.weekday()
        if dia > 5 or not hay_entrenamiento(dia, turno.bloque):
            return Response({"error": "Ese día no se entrena en esa franja."}, status=400)
        from scheduling.models import Festivo

        if request.method == "POST" and turno.bloque in Festivo.bloques_de(fecha):
            return Response({"error": "Ese día es festivo en esa franja: si alguien "
                                      "viene, se le pone a mano en el cuadrante."},
                            status=400)
        lunes = fecha - timedelta(days=dia)

        from scheduling.avisos_corte import avisar
        from scheduling.corte import cerrado

        # Pasado el corte de ese día (01/10/2026) el cuadrante no se toca solo:
        # se apunta, se avisa y se cambia a mano.
        cerrada = cerrado(fecha)
        if request.method == "DELETE":
            semana = Semana.objects.filter(fecha_inicio=lunes).first()
            if semana is not None:
                Disponibilidad.objects.filter(
                    semana=semana, jugador=jugador, dia=dia,
                    ambito=turno.codigo, estado=Estado.EXTRA,
                ).delete()
                if cerrada:
                    avisar(jugador, fecha, fecha, turno.codigo, "falta",
                           request.user, "ya no viene además")
                else:
                    extra = Asignacion.objects.filter(
                        semana=semana, jugador=jugador, dia=dia, turno=turno,
                        estado=Estado.EXTRA,
                    )
                    if extra.exists():
                        from scheduling.historial import registrar
                        registrar(semana.id, f"Quitar «viene además» de {jugador} ({turno.codigo})",
                                  request.user)
                        extra.delete()
            return Response(status=204)

        semana, _ = Semana.objects.get_or_create(fecha_inicio=lunes)
        Disponibilidad.objects.update_or_create(
            semana=semana, jugador=jugador, dia=dia, ambito=turno.codigo,
            defaults={"estado": Estado.EXTRA, "tardia": cerrada,
                      "nota": str(datos.get("nota", ""))[:200]},
        )
        if Asignacion.objects.filter(
            semana=semana, jugador=jugador, dia=dia, turno=turno
        ).exists():
            return Response({"ok": True, "colocado": True,
                             "mensaje": "Ya tenía sesión en esa franja."})
        if cerrada:
            avisar(jugador, fecha, fecha, turno.codigo, "viene", request.user,
                   str(datos.get("nota", ""))[:200])
            return Response({"ok": True, "colocado": False,
                             "mensaje": "Apuntado. El cuadrante de ese día ya está "
                                        "cerrado: se ha avisado para que le hagan "
                                        "hueco a mano."})
        if not semana.generado_at:
            return Response({"ok": True, "colocado": False,
                             "mensaje": "Apuntado. Entrará cuando se genere la semana."})

        # La semana ya está hecha: se le busca hueco ahora.
        vetos = set()
        for r in Rencilla.objects.filter(activa=True).filter(
            Q(jugador_a=jugador) | Q(jugador_b=jugador)
        ):
            vetos.add(r.jugador_b_id if r.jugador_a_id == jugador.id else r.jugador_a_id)
        mi_div = jugador.division.nivel if jugador.division_id else None
        por_pista = defaultdict(list)
        for a in (Asignacion.objects.filter(semana=semana, dia=dia, turno=turno)
                  .select_related("pista__sede", "jugador__division")):
            por_pista[a.pista].append(a)
        opciones = []
        for pista, filas in por_pista.items():
            tope = pista.sede.densidad_max or pista.sede.densidad_default
            if len(filas) >= tope or any(f.jugador_id in vetos for f in filas):
                continue
            divs = [f.jugador.division.nivel for f in filas if f.jugador.division_id]
            if mi_div is not None and any(abs(mi_div - d) > 1 for d in divs):
                continue
            opciones.append(((len(filas), pista.sede.es_satelite, pista.numero),
                             pista, filas))
        if not opciones:
            return Response({"ok": True, "colocado": False,
                             "mensaje": "Apuntado, pero ahora mismo no cabe en ninguna "
                                        "pista de esa franja: dirección tendrá que "
                                        "hacerle hueco."})
        _clave, pista, filas = min(opciones, key=lambda o: o[0])
        entrenador_id = next((f.entrenador_id for f in filas if f.entrenador_id), None)
        # Se puede deshacer como cualquier otro cambio del cuadrante (10/11/2026).
        from scheduling.historial import registrar
        registrar(semana.id, f"Viene además: {jugador} ({turno.codigo})", request.user)
        # Sin 📌 (15/12/2026): la pista la ha elegido la app, no una persona, y
        # un 📌 la fijaría entera. Al rehacer, el motor le coloca igual porque
        # está apuntado que viene.
        Asignacion.objects.create(
            semana=semana, dia=dia, turno=turno, pista=pista, jugador=jugador,
            entrenador_id=entrenador_id, estado=Estado.EXTRA,
        )
        return Response({"ok": True, "colocado": True,
                         "mensaje": f"Colocado en {pista.sede.nombre} · pista {pista.numero}."})

    def perform_destroy(self, instance):
        self._assert_direccion()
        instance.delete()

    @action(detail=True, methods=["get", "post"])
    def entrenadores(self, request, pk=None):
        """Quién gestiona al alumno (responsable) y con quién entrena (porcentajes).

        GET  → {jugador, responsable, entrenadores, minimo_secundario, propuesta}
        POST → {responsable, entrenadores: [{entrenador, prioridad, porcentaje}]}
        """
        from .models import ResponsableJugador
        from .pesos import MINIMO_SECUNDARIO, errores, guardar, propuesta

        jugador = self.get_object()
        if request.method == "POST":
            if not (es_direccion(request.user) or es_coach(request.user)):
                raise PermissionDenied(
                    "Los porcentajes los ponen dirección y los head coaches."
                )
            if not es_direccion(request.user):
                suyos = set(request.user.coach.entrenadores.values_list("pk", flat=True))
                if jugador.entrenador_responsable_id not in suyos | {None}:
                    raise PermissionDenied("Ese jugador es de otro grupo.")
            try:
                # Quién gestiona no se cambia aquí (decisión 4): se mantiene.
                responsable_id = jugador.entrenador_responsable_id
                filas = [
                    (int(f["entrenador"]), int(f["prioridad"]),
                     int(f.get("porcentaje") or 0))
                    for f in request.data.get("entrenadores") or []
                ]
            except (KeyError, TypeError, ValueError):
                return Response(
                    {"detail": "Cada entrenador necesita papel y porcentaje."},
                    status=400,
                )
            fallos = errores(filas)
            ids = {e for e, _p, _c in filas} | ({responsable_id} if responsable_id else set())
            if Entrenador.objects.filter(pk__in=ids).count() != len(ids):
                fallos.append("Algún entrenador no existe.")
            if fallos:
                return Response({"detail": " ".join(fallos)}, status=400)
            with transaction.atomic():
                guardar(jugador, filas)

        filas_db = list(
            ResponsableJugador.objects.filter(jugador=jugador, activo=True)
            .select_related("entrenador")
            .order_by("prioridad", "-porcentaje_objetivo", "id")
        )
        resp_param = request.query_params.get("responsable")
        if resp_param and str(resp_param).isdigit():
            ent_resp = Entrenador.objects.filter(pk=int(resp_param)).first()
            prop = propuesta(ent_resp)
        else:
            prop = propuesta(jugador.entrenador_responsable)

        ent_ids = [e for e, _p, _c in prop]
        ent_nombres = dict(
            Entrenador.objects.filter(pk__in=ent_ids).values_list("id", "nombre")
        )

        return Response({
            "jugador": {"id": jugador.id, "nombre": jugador.nombre},
            "responsable": jugador.entrenador_responsable_id,
            "entrenadores": [
                {
                    "entrenador": r.entrenador_id,
                    "nombre": r.entrenador.nombre,
                    "prioridad": r.prioridad,
                    "porcentaje": r.porcentaje_objetivo,
                }
                for r in filas_db
            ],
            "minimo_secundario": MINIMO_SECUNDARIO,
            "propuesta": [
                {
                    "entrenador": e,
                    "nombre": ent_nombres.get(e, ""),
                    "prioridad": p,
                    "porcentaje": c,
                }
                for e, p, c in prop
            ],
        })

    def perform_create(self, serializer):
        # Altas: dirección y Administración (decisión 10). El grupo, al darle de
        # alta solo dirección (Administración no toca lo deportivo).
        if not (es_direccion(self.request.user) or es_administracion(self.request.user)):
            raise PermissionDenied("Las altas de jugadores las dan dirección y Administración.")
        if serializer.validated_data.get("entrenador_responsable") and not es_direccion(self.request.user):
            raise PermissionDenied("El grupo lo pone dirección, o su head coach desde su ficha o Grupos.")
        serializer.save()

    def update(self, request, *args, **kwargs):
        # Si la ficha cambió el grupo, la respuesta dice si conviene revisar los
        # porcentajes (lo mismo que contesta mover en Grupos).
        self._revisar_porcentajes = None
        r = super().update(request, *args, **kwargs)
        if self._revisar_porcentajes is not None:
            r.data["revisar_porcentajes"] = self._revisar_porcentajes
        return r

    def _assert_direccion(self):
        user = self.request.user
        if not (user.is_authenticated and user.is_superadmin):
            raise PermissionDenied(
                "Solo la dirección deportiva da de alta o de baja jugadores."
            )

    def perform_update(self, serializer):
        """Una sola regla para la ficha, se entre por donde se entre
        (10/11/2026):

          * Quién gestiona: el grupo (responsable) también desde la ficha, con
            la misma regla y el mismo efecto que en Grupos (`academy.grupos`,
            13/11/2026); compartir la gestión, solo en Grupos.
          * División y ranking, solo dirección (decisión 5).
          * Altas y bajas, dirección y Administración.
          * Administración no toca lo deportivo: horario, vecindad, pareja.
          * El entrenador no cambia la ficha: declara faltas y «viene además».
        """
        user = self.request.user
        direccion = es_direccion(user)
        admin = es_administracion(user)
        if not (direccion or admin or es_coach(user)):
            raise PermissionDenied(
                "El horario habitual del jugador lo cambian su head coach o "
                "dirección. Tú puedes declarar sus faltas y los días que viene además."
            )
        inst = serializer.instance
        datos = serializer.validated_data

        def cambia(campo):
            if campo not in datos:
                return False
            nuevo = datos[campo]
            if campo == "cogestores":
                return {e.pk for e in nuevo} != set(inst.cogestores.values_list("pk", flat=True))
            return nuevo != getattr(inst, campo)

        if cambia("cogestores"):
            raise PermissionDenied("Compartir la gestión se hace en Grupos.")
        nuevo_grupo = cambia("entrenador_responsable")
        if nuevo_grupo:
            grupos.assert_puede_mover(user, inst, datos["entrenador_responsable"])
        if cambia("division") and not mueve_divisiones(user):
            raise PermissionDenied("La división la cambia dirección, en Grupos.")
        if cambia("activo") and not (direccion or admin):
            # El head coach da de baja (o vuelve a dar de alta) a los de su
            # grupo, como antes (11/11/2026); dirección recibe el aviso.
            suyos = set(user.coach.entrenadores.values_list("pk", flat=True)) if es_coach(user) else set()
            if inst.entrenador_responsable_id not in suyos | ({None} if suyos else set()):
                raise PermissionDenied(
                    "Las altas y bajas las dan dirección, Administración y el head coach de su grupo.")
        if admin:
            for campo in ("turno_manana", "turno_tarde", "horario", "vecindad", "pareja_division"):
                if campo in datos and (campo == "horario" or cambia(campo)):
                    raise PermissionDenied("Lo deportivo lo cambian dirección y el head coach.")
        # «No va a Satélites» es una regla del jugador: la misma gente que en
        # su apartado Reglas (dirección y el head coach de su grupo).
        if cambia("solo_resort") and not direccion:
            suyos = set(user.coach.entrenadores.values_list("pk", flat=True)) if es_coach(user) else set()
            if not suyos or inst.entrenador_responsable_id not in suyos | {None}:
                raise PermissionDenied(
                    "Quién no va a Satélites lo deciden dirección y el head coach de su grupo.")
        # #18: al dar de baja (activo True->False) se avisa a dirección in-app.
        antes_activo = inst.activo
        jugador = serializer.save()
        if nuevo_grupo:
            # El mismo efecto que mover en Grupos: fuera quien compartía la
            # gestión, porcentajes intactos y aviso si conviene revisarlos.
            self._revisar_porcentajes = grupos.meter_en_grupo(jugador, jugador.entrenador_responsable)
        if antes_activo and not jugador.activo:
            Aviso.objects.create(
                para_direccion=True,
                tipo=Aviso.Tipo.GENERAL,
                titulo=f"Baja de jugador: {jugador.nombre}",
                mensaje=f"{jugador.nombre} se ha dado de baja (marcado como inactivo).",
            )

    @action(detail=True, methods=["get", "post", "delete"])
    def reglas(self, request, pk=None):
        """Todas las reglas del jugador en un sitio (10/11/2026): rencillas,
        contratos, veto de entrenador, pareja, entrenador por franja y
        superficie. Dirección y head coaches (decisión 7).

        POST {tipo, …} añade o cambia una; DELETE {tipo, id} la quita."""
        from . import reglas

        if not ve_reglas_jugador(request.user):
            raise PermissionDenied("Las reglas del jugador las llevan dirección y los head coaches.")
        jugador = self.get_object()
        if request.method != "GET":
            if not es_direccion(request.user):
                suyos = set(request.user.coach.entrenadores.values_list("pk", flat=True))
                if jugador.entrenador_responsable_id not in suyos | {None}:
                    raise PermissionDenied("Ese jugador es de otro grupo.")
            try:
                with transaction.atomic():
                    if request.method == "POST":
                        reglas.anadir(jugador, request.data)
                    else:
                        reglas.quitar(jugador, request.data.get("tipo"), request.data.get("id"))
            except (ValueError, Jugador.DoesNotExist, Entrenador.DoesNotExist) as e:
                return Response({"detail": str(e) or "No existe."}, status=400)
            except Exception as e:  # noqa: BLE001 - p. ej. un turno que no existe
                if e.__class__.__name__ == "DoesNotExist":
                    return Response({"detail": "No existe."}, status=400)
                raise
        return Response(reglas.leer(jugador))

    @action(detail=False, url_path="envios")
    def lista_envios(self, request):
        """La pestaña «Contactos y envíos» (18/12/2026): los jugadores de los que
        quien mira puede elegir a quién va cada cosa."""
        return Response(envios.lista(request.user))

    @action(detail=True, methods=["get", "put"])
    def envios(self, request, pk=None):
        """A quién van sus informes y sus calendarios: a los padres, al jugador
        o a los dos (18/12/2026). Lo elige también el entrenador que lo
        gestiona; las reglas, en `academy.envios`."""
        # Sin `get_object`: quien coordina tardes no tiene a los suyos en la lista.
        jugador = Jugador.objects.select_related("escuela", "datos_informe").filter(pk=pk).first()
        if jugador is None:
            raise NotFound("Ese jugador no existe.")
        if not envios.puede_elegir(request.user, jugador):
            raise PermissionDenied("A quién se le envían sus cosas lo eligen su entrenador, su head coach o dirección.")
        if request.method == "PUT":
            jugador = envios.guardar(jugador, request.data, request)
            jugador = Jugador.objects.select_related("escuela", "datos_informe").get(pk=jugador.pk)
        return Response({**envios.leer(jugador, envios.puede_contactos(request.user, jugador)),
                         # Para quien tenga abierta la pantalla de antes de la pestaña.
                         "opciones": [{"v": v, "nombre": n} for v, n in Jugador.Envio.choices]})

    @action(detail=True, methods=["post"])
    def reportar_movimiento(self, request, pk=None):
        """#4: un entrenador/coach avisa de que ve a un jugador (suyo o de otra
        escuela) que parece haber cambiado de escuela. Crea avisos a dirección,
        al entrenador responsable y a su coach. No cambia la escuela: es un aviso.
        El scope de get_object() ya restringe a jugadores visibles por el usuario.
        """
        jugador = self.get_object()
        escuela_obs = (request.data.get("escuela_observada") or "").strip()
        nota = (request.data.get("nota") or "").strip()
        titulo = f"Posible movimiento de escuela: {jugador.nombre}"
        partes = []
        if escuela_obs:
            partes.append(f"Escuela observada: {escuela_obs}.")
        if nota:
            partes.append(nota)
        actor = getattr(request.user, "entrenador", None) or getattr(request.user, "coach", None)
        if actor is not None:
            partes.append(f"Reportado por {actor.nombre}.")
        mensaje = " ".join(partes)

        Aviso.objects.create(
            para_direccion=True, tipo=Aviso.Tipo.MOVIMIENTO, titulo=titulo, mensaje=mensaje,
        )
        ent = jugador.entrenador_responsable
        destinatarios = []
        if ent is not None and ent.user_id:
            destinatarios.append(ent.user)
        destinatarios.extend(coaches_del_entrenador(ent))
        for user in destinatarios:
            Aviso.objects.create(
                usuario=user, tipo=Aviso.Tipo.MOVIMIENTO, titulo=titulo, mensaje=mensaje,
            )
        return Response({"ok": True, "avisos_creados": 1 + len(destinatarios)})


def _assert_alguno_mio(user, jugadores):
    """Fuera de dirección, una regla tiene que tocar a algún jugador propio."""
    if es_direccion(user):
        return
    vis = jugadores_visibles(user)
    if not any(j is not None and vis.filter(pk=j.pk).exists() for j in jugadores):
        raise PermissionDenied("Ese jugador no es de tu grupo.")


class RencillaViewSet(viewsets.ModelViewSet):
    """Rencillas: solo dirección y head coaches, ni para leer (decisión 7)."""

    queryset = Rencilla.objects.all()
    serializer_class = RencillaSerializer
    permission_classes = [ReglasJugador, DireccionOrCoachWrite]

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if not es_direccion(user):
            vis = jugadores_visibles(user)
            qs = qs.filter(Q(jugador_a__in=vis) | Q(jugador_b__in=vis))
        jugador = self.request.query_params.get("jugador")
        if jugador and str(jugador).isdigit():
            qs = qs.filter(Q(jugador_a_id=jugador) | Q(jugador_b_id=jugador))
        return qs

    def perform_create(self, serializer):
        _assert_alguno_mio(self.request.user, [serializer.validated_data.get("jugador_a"),
                                               serializer.validated_data.get("jugador_b")])
        serializer.save()


class ContratoViewSet(viewsets.ModelViewSet):
    """Contratos de patrocinio: solo dirección y head coaches (decisión 7)."""

    queryset = Contrato.objects.all()
    serializer_class = ContratoSerializer
    permission_classes = [ReglasJugador, DireccionOrCoachWrite]

    def get_queryset(self):
        qs = super().get_queryset()
        if not es_direccion(self.request.user):
            qs = qs.filter(jugador__in=jugadores_visibles(self.request.user))
        jugador = self.request.query_params.get("jugador")
        return qs.filter(jugador_id=jugador) if jugador and str(jugador).isdigit() else qs

    def perform_create(self, serializer):
        _assert_alguno_mio(self.request.user, [serializer.validated_data.get("jugador")])
        serializer.save()


class ResponsableJugadorViewSet(viewsets.ModelViewSet):
    """Los porcentajes, fila a fila. Se cambian en la ficha del jugador
    (`/jugadores/{id}/entrenadores/`); aquí solo lee cada uno lo suyo y
    escribe dirección (10/11/2026)."""

    serializer_class = ResponsableJugadorSerializer
    permission_classes = [ReadOnlyOrDireccion]
    queryset = ResponsableJugador.objects.select_related(
        "jugador", "entrenador"
    ).all()

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        # Fuera de dirección, solo responsables de jugadores dentro del alcance.
        if user.is_authenticated and not user.is_superadmin:
            qs = qs.filter(jugador__in=jugadores_visibles(user))
        jugador = self.request.query_params.get("jugador")
        return qs.filter(jugador=jugador) if jugador else qs

    def perform_create(self, serializer):
        # Al añadir un responsable se re-reparte el % (#12: 70/15/15 auto).
        rj = serializer.save()
        rj.jugador.repartir_porcentajes()

    def perform_destroy(self, instance):
        jugador = instance.jugador
        instance.delete()
        jugador.repartir_porcentajes()


class VacacionesEntrenadorViewSet(viewsets.ModelViewSet):
    queryset = VacacionesEntrenador.objects.select_related("entrenador").all()
    serializer_class = VacacionesEntrenadorSerializer
    permission_classes = [DireccionOrCoachWrite]
    filter_backends = [filters.OrderingFilter]
    ordering_fields = ["fecha_inicio", "fecha_fin"]

    def get_queryset(self):
        qs = VacacionesEntrenador.objects.select_related("entrenador", "creada_por__entrenador")
        user = self.request.user
        if user.is_authenticated and not user.is_superadmin:
            coach = getattr(user, "coach", None)
            if coach is not None:
                return qs.filter(entrenador__in=coach.entrenadores.all())
            ent = getattr(user, "entrenador", None)
            return qs.filter(entrenador=ent) if ent else qs.none()
        return qs

    def _assert_de_mi_grupo(self, ent):
        # El head coach, solo para los de su bloque (10/11/2026).
        if es_direccion(self.request.user):
            return
        coach = getattr(self.request.user, "coach", None)
        if coach is None or not coach.entrenadores.filter(pk=ent.pk).exists():
            raise PermissionDenied("Ese entrenador no es de tu grupo.")

    def perform_create(self, serializer):
        d = serializer.validated_data
        self._assert_de_mi_grupo(d["entrenador"])
        with transaction.atomic():
            Entrenador.objects.select_for_update().get(pk=d["entrenador"].pk)
            nuevos, ya = tramos_nuevos(
                d["entrenador"], d["fecha_inicio"], d["fecha_fin"], d.get("ambito", "DIA"),
                d.get("hora_desde"), d.get("hora_hasta"))
            if ya and not nuevos:
                raise ValidationError({"error": f"Ya estaba apuntada: {texto_repetidas(ya)}."})
            al_declarar(serializer.save(creada_por=self.request.user), self.request.user)

    def perform_update(self, serializer):
        self._assert_de_mi_grupo(serializer.instance.entrenador)
        self._assert_de_mi_grupo(serializer.validated_data.get("entrenador", serializer.instance.entrenador))
        antes = copy(serializer.instance)
        with transaction.atomic():
            v = serializer.save()
            al_declarar(v, self.request.user,
                        antes=antes if antes.entrenador_id == v.entrenador_id else None)
            al_quitar(antes, self.request.user)

    def perform_destroy(self, instance):
        self._assert_de_mi_grupo(instance.entrenador)
        with transaction.atomic():
            instance.delete()
            al_quitar(instance, self.request.user)


class EscuelaViewSet(viewsets.ModelViewSet):
    queryset = Escuela.objects.all()
    serializer_class = EscuelaSerializer
    permission_classes = [ReadOnlyOrDireccion]


class PreferenciaSuperficieViewSet(viewsets.ModelViewSet):
    """Preferencias de superficie por jugador (#1).

    Se declaran también desde el calendario de faltas («del 5 al 9, resina»),
    así que llevan el mismo alcance que una falta: cada entrenador solo ve y
    toca las de sus alumnos.
    """

    serializer_class = PreferenciaSuperficieSerializer
    queryset = PreferenciaSuperficie.objects.select_related("jugador").all()

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if not user.is_superadmin:
            from .scope import jugadores_visibles

            qs = qs.filter(jugador__in=jugadores_visibles(user))
        jugador = self.request.query_params.get("jugador")
        return qs.filter(jugador=jugador) if jugador else qs

    def _assert_puede(self, jugador):
        user = self.request.user
        if user.is_superadmin:
            return
        from .scope import puede_ver_jugador

        # Desde el 06/10/2026 la declara también el entrenador, para los
        # alumnos que ve, con aviso a su head coach (`_avisar_head_coach`).
        if not puede_ver_jugador(user, jugador):
            raise PermissionDenied("Ese jugador no es de los tuyos.")

    def _avisar_head_coach(self, pref, accion):
        """Si la toca un entrenador, se entera su head coach."""
        user = self.request.user
        ent = getattr(user, "entrenador", None)
        if user.is_superadmin or user.is_coach or ent is None:
            return
        sup = pref.get_superficie_display().lower()
        cuando = ""
        if pref.fecha_desde and pref.fecha_hasta:
            cuando = (f" el {pref.fecha_desde:%d/%m}" if pref.fecha_desde == pref.fecha_hasta
                      else f" del {pref.fecha_desde:%d/%m} al {pref.fecha_hasta:%d/%m}")
        titulo = (f"Superficie: {pref.jugador.nombre} entrena en {sup}{cuando}"
                  if accion == "pone" else
                  f"Superficie quitada: {pref.jugador.nombre} ({sup}{cuando})")
        mensaje = f"{'Declarado' if accion == 'pone' else 'Quitado'} por {ent.nombre}."
        for u in coaches_del_entrenador(ent):
            Aviso.objects.create(
                usuario=u, tipo=Aviso.Tipo.GENERAL, titulo=titulo[:160], mensaje=mensaje,
            )

    def perform_create(self, serializer):
        self._assert_puede(serializer.validated_data["jugador"])
        self._avisar_head_coach(serializer.save(), "pone")

    def perform_update(self, serializer):
        self._assert_puede(serializer.instance.jugador)
        self._assert_puede(serializer.validated_data.get("jugador", serializer.instance.jugador))
        self._avisar_head_coach(serializer.save(), "pone")

    def perform_destroy(self, instance):
        self._assert_puede(instance.jugador)
        self._avisar_head_coach(instance, "quita")
        instance.delete()

    @action(detail=True, methods=["post"])
    def quitar_dias(self, request, pk=None):
        """Quitar solo unos días de una superficie por fechas; el resto se
        queda. Sin `hasta`, desde `desde` hasta el final."""
        from scheduling.recorte import fechas_a_quitar, quitar_dias

        pref = self.get_object()
        self._assert_puede(pref.jugador)
        if not (pref.fecha_desde and pref.fecha_hasta):
            return Response(
                {"error": "Es la superficie de su ficha, sin fechas: se cambia en la ficha."},
                status=400)
        desde, hasta = fechas_a_quitar(request.data, pref.fecha_hasta)
        quitada = PreferenciaSuperficie(
            jugador=pref.jugador, superficie=pref.superficie,
            fecha_desde=max(desde, pref.fecha_desde), fecha_hasta=min(hasta, pref.fecha_hasta))
        try:
            quedan = quitar_dias(pref, desde, hasta, "fecha_desde", "fecha_hasta")
        except ValueError as e:
            return Response({"error": str(e)}, status=400)
        self._avisar_head_coach(quitada, "quita")
        return Response({"quedan": self.get_serializer(quedan, many=True).data})


class AvisoViewSet(viewsets.ModelViewSet):
    """Avisos in-app mostrados en el perfil. Cada usuario ve los suyos; el Super
    Admin ve además los dirigidos a dirección.

    Los avisos los crea la aplicación: por la API solo se leen y se marcan
    leídos (10/11/2026: antes cualquiera podía crear avisos para otros)."""

    serializer_class = AvisoSerializer
    permission_classes = [IsAuthenticated]
    http_method_names = ["get", "post", "head", "options"]

    def create(self, request, *args, **kwargs):
        raise PermissionDenied("Los avisos los crea la aplicación.")

    def get_queryset(self):
        u = self.request.user
        qs = Aviso.objects.all()
        if u.is_superadmin:
            return qs.filter(Q(usuario=u) | Q(para_direccion=True))
        return qs.filter(usuario=u)

    @action(detail=True, methods=["post"])
    def leer(self, request, pk=None):
        aviso = self.get_object()
        aviso.leido = True
        aviso.save(update_fields=["leido"])
        return Response({"ok": True})


def _escuela_por_defecto(solicitante):
    """La escuela de los alumnos del entrenador que lo propone; si no tiene,
    Alto Rendimiento."""
    escuela = (
        Jugador.objects.filter(entrenador_responsable=solicitante, activo=True)
        .values_list("escuela_id", flat=True).first()
    )
    if escuela is None:
        escuela = (Escuela.objects.filter(nombre__icontains="alto rendimiento")
                   .values_list("id", flat=True).first())
    return escuela


def _aplicar_ficha(inv):
    """El jugador del invitado con su ficha: lo crea la primera vez y después
    le pone lo que diga la ficha (14/10/2026). Es siempre el mismo jugador, con
    su historial. Lo que mira el motor (superficie, parejas, rencillas,
    entrenadores) queda exactamente como dice la ficha; los días que viene son
    sus visitas aprobadas (ver engine.service._dias_de_invitados)."""
    solicitante = inv.entrenador_solicitante
    # Un invitado entra al cuadrante los días que se le aprueban: su ficha no
    # puede ser de una escuela «solo informes», que no entra nunca.
    propia = inv.escuela if inv.escuela_id and not inv.escuela.solo_informes else None
    campos = dict(
        activo=True,
        escuela_id=propia.id if propia else _escuela_por_defecto(solicitante),
        entrenador_responsable=solicitante,
        division=inv.division,
        edad=inv.edad,
        sexo=inv.sexo,
        vecindad=inv.vecindad or Jugador.Vecindad.CLUB,
        pareja_division=inv.pareja_division or None,
        sin_prioridad=inv.sin_prioridad,
        notas=(f"Invitado de {solicitante.nombre}"
               + (f": {inv.nota}" if inv.nota else ""))[:200],
        **({"sesiones_dia_max": inv.sesiones_dia_max}
           if inv.sesiones_dia_max else {}),
    )
    jugador = inv.jugador_creado
    if jugador is None:
        jugador = Jugador.objects.create(nombre=f"{inv.nombre} (invitado)", **campos)
        inv.jugador_creado = jugador
        inv.save(update_fields=["jugador_creado"])
    else:
        for k, v in campos.items():
            setattr(jugador, k, v)
        jugador.save()
        jugador.cogestores.clear()
        HorarioJugador.objects.filter(jugador=jugador).delete()
        PreferenciaSuperficie.objects.filter(
            jugador=jugador, fecha_desde__isnull=True, fecha_hasta__isnull=True).delete()
        PreferenciaPareja.objects.filter(jugador=jugador).delete()
        Rencilla.objects.filter(Q(jugador_a=jugador) | Q(jugador_b=jugador)).delete()
        Contrato.objects.filter(jugador=jugador).delete()
        VetoEntrenador.objects.filter(jugador=jugador).delete()
    pesos.guardar(jugador, pesos.propuesta(solicitante))
    # Semana habitual vacía: no viene ningún día salvo sus visitas, que el
    # motor mira aparte. Sin filas, el motor le daría por venir todos.
    for dia in range(6):
        HorarioJugador.objects.create(
            jugador=jugador, dia=dia, entrena_manana=False, entrena_tarde=False)
    if inv.superficie_pref:
        PreferenciaSuperficie.objects.create(
            jugador=jugador, superficie=inv.superficie_pref,
            estricta=inv.superficie_estricta,
        )
    if inv.jugar_con_id:
        PreferenciaPareja.objects.create(
            jugador=jugador, jugador_objetivo=inv.jugar_con,
            tipo=(PreferenciaPareja.Tipo.HARD if inv.pareja_estricta
                  else PreferenciaPareja.Tipo.SOFT),
        )
    for otro in inv.no_coincidir_con.all():
        Rencilla.objects.get_or_create(
            jugador_a=jugador, jugador_b=otro,
            defaults={"motivo": "Invitado: no coincidir"})
    if inv.entrena_con_id:
        Contrato.objects.create(
            jugador=jugador, entrenador=inv.entrena_con,
            tipo=(Contrato.Tipo.DURO if inv.entrena_con_estricto
                  else Contrato.Tipo.BLANDO),
        )
    for ent in inv.no_entrena_con.all():
        VetoEntrenador.objects.create(jugador=jugador, entrenador=ent)
    _fechas_de_alta(inv)
    return jugador


def _fechas_de_alta(inv):
    """De alta del primer al último día de sus visitas aprobadas."""
    jugador = inv.jugador_creado
    if jugador is None:
        return
    fechas = list(inv.visitas.filter(estado=VisitaInvitado.Estado.APROBADA)
                  .values_list("fecha", flat=True))
    jugador.fecha_alta = min(fechas) if fechas else None
    jugador.fecha_baja = max(fechas) if fechas else None
    # Sin ninguna visita aprobada no entra en el cuadrante: de alta y baja el
    # mismo día de su creación sería engañoso, así que se le da de baja ayer.
    if not fechas:
        from datetime import date, timedelta
        jugador.fecha_baja = date.today() - timedelta(days=1)
    jugador.save(update_fields=["fecha_alta", "fecha_baja"])


def _avisar(usuario, titulo, mensaje=""):
    if usuario:
        Aviso.objects.create(usuario=usuario, tipo=Aviso.Tipo.INVITADO,
                             titulo=titulo, mensaje=mensaje)


def _avisar_direccion(titulo, mensaje=""):
    Aviso.objects.create(para_direccion=True, tipo=Aviso.Tipo.INVITADO,
                         titulo=titulo, mensaje=mensaje)


def _dias_texto(fechas):
    return ", ".join(f"{f:%d/%m}" for f in sorted(fechas))


def _ambito_visita(v):
    """La franja de una visita en el idioma de las faltas: DIA, MANANA, TARDE
    o el código (M1…). None si no viene en ningún bloque."""
    if v.manana is not None and v.tarde is not None:
        return "DIA"
    if v.manana is not None:
        return v.manana or "MANANA"
    if v.tarde is not None:
        return v.tarde or "TARDE"
    return None


def _avisar_si_ya_cerrado(inv, visitas, usuario):
    """Un día ya cerrado (pasado el corte de las 19:00) no se vuelve a generar:
    el invitado no entra solo. Se avisa, como con lo demás que llega tarde,
    para que alguien le haga hueco (04/12/2026: Administración mete invitados
    y no toca el cuadrante)."""
    from scheduling.avisos_corte import avisar

    if inv.jugador_creado_id is None:
        return
    for v in visitas:
        ambito = _ambito_visita(v)
        if ambito:
            avisar(inv.jugador_creado, v.fecha, v.fecha, ambito, "invitado", usuario)


def _aprobar_visitas(visitas, usuario):
    """Aprueba estas visitas (y la ficha del invitado, si aún no lo estaba)."""
    por_invitado = defaultdict(list)
    for v in visitas:
        por_invitado[v.invitado].append(v)
    for inv, suyas in por_invitado.items():
        if inv.estado != Invitado.Estado.APROBADO:
            inv.estado = Invitado.Estado.APROBADO
            inv.aprobado_por = usuario
            inv.save(update_fields=["estado", "aprobado_por"])
            _aplicar_ficha(inv)
        for v in suyas:
            v.estado = VisitaInvitado.Estado.APROBADA
            v.aprobado_por = usuario
            v.save(update_fields=["estado", "aprobado_por"])
        _fechas_de_alta(inv)
        _avisar_si_ya_cerrado(inv, suyas, usuario)
        quien = suyas[0].solicitante or inv.entrenador_solicitante
        destinatario = getattr(quien, "user", None)
        if destinatario == usuario:
            continue
        _avisar(destinatario, f"Invitado aprobado: {inv.nombre}",
                f"Viene el {_dias_texto(v.fecha for v in suyas)}.")


class InvitadoViewSet(viewsets.ModelViewSet):
    """Los invitados (las personas) con su ficha (#5; 14/10/2026). Los ven
    todos, para poder volver a invitar a uno conocido; dirección aprueba la
    ficha y cada día que viene."""

    serializer_class = InvitadoSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return Invitado.objects.select_related(
            "entrenador_solicitante", "jugar_con",
        ).prefetch_related("visitas")

    def _entrenador(self):
        return getattr(self.request.user, "entrenador", None)

    def _crear_visitas(self, inv, fechas, solicitante):
        """Añade estos días al invitado. Los pone dirección (o quien aprueba
        invitados): aprobados, y su ficha también. Los pone un entrenador:
        pendientes de dirección."""
        from datetime import date

        direccion = aprueba_invitados(self.request.user)
        nuevas = []
        for clave, fila in fechas.items():
            dia = date.fromisoformat(clave)
            v = inv.visitas.filter(fecha=dia).first()
            if v is not None and v.estado == VisitaInvitado.Estado.APROBADA and not direccion:
                continue
            if v is None:
                v = VisitaInvitado(invitado=inv, fecha=dia)
            v.manana, v.tarde = fila.get("manana"), fila.get("tarde")
            v.superficie = fila.get("superficie", "")
            v.solicitante = solicitante
            if v.estado != VisitaInvitado.Estado.APROBADA:
                v.estado = VisitaInvitado.Estado.PENDIENTE
            v.save()
            nuevas.append(v)
        if direccion:
            # Lo pone dirección (o Dani, Iván): aprobado en el acto, ficha
            # incluida si era nuevo. Ya aprobadas solo cambian de franja.
            pendientes = [v for v in nuevas if v.estado == VisitaInvitado.Estado.PENDIENTE]
            if pendientes:
                _aprobar_visitas(pendientes, self.request.user)
            else:
                _fechas_de_alta(inv)
        elif nuevas:
            _avisar_direccion(
                f"Invitado pendiente: {inv.nombre}",
                f"{solicitante.nombre if solicitante else 'Dirección'} propone que venga el "
                f"{_dias_texto(v.fecha for v in nuevas)}. Requiere tu aprobación.")
        return nuevas

    def perform_create(self, serializer):
        # Solo dirección (y quien tenga «Aprueba invitados») mete invitados
        # (decisión 8, 10/11/2026).
        if not aprueba_invitados(self.request.user):
            raise PermissionDenied("Los invitados los mete dirección.")
        ent = self._entrenador()
        solicitante = serializer.validated_data.get("entrenador_solicitante") or ent
        if solicitante is None:
            raise PermissionDenied("Elige el entrenador que trae al invitado.")
        fechas = serializer.validated_data.get("fechas") or {}
        with transaction.atomic():
            inv = serializer.save(entrenador_solicitante=solicitante)
            self._crear_visitas(inv, fechas, solicitante)
        if inv.estado == Invitado.Estado.APROBADO:
            return
        from .scope import coaches_del_entrenador
        for coach_user in coaches_del_entrenador(solicitante):
            _avisar(coach_user, f"Invitado propuesto por {solicitante.nombre}",
                    f"«{inv.nombre}» — pendiente de aprobación por dirección.")

    def _puede_tocar(self, inv):
        """Dirección siempre; quien lo propuso, mientras la ficha está
        pendiente."""
        if aprueba_invitados(self.request.user):
            return True
        ent = self._entrenador()
        return (inv.estado == Invitado.Estado.PENDIENTE and ent is not None
                and inv.entrenador_solicitante_id == ent.id)

    def perform_update(self, serializer):
        if not self._puede_tocar(serializer.instance):
            raise PermissionDenied(
                "La ficha de un invitado aprobado la cambia dirección.")
        with transaction.atomic():
            inv = serializer.save()
            # Aprobado, la ficha manda sobre su jugador.
            if inv.estado == Invitado.Estado.APROBADO:
                _aplicar_ficha(inv)

    def perform_destroy(self, instance):
        if not aprueba_invitados(self.request.user):
            raise PermissionDenied("Solo la dirección deportiva borra invitados.")
        if instance.jugador_creado_id:
            raise PermissionDenied(
                "Ya ha entrenado como jugador: no se borra, se queda en el historial.")
        instance.delete()

    @action(detail=True, methods=["post"])
    def dias(self, request, pk=None):
        """Volver a invitarle: añade días, sin tocar su ficha."""
        from .serializers import fechas_validas

        inv = self.get_object()
        if not aprueba_invitados(request.user):
            raise PermissionDenied("Los invitados los mete dirección.")
        fechas = fechas_validas(request.data.get("fechas") or {})
        if not fechas:
            raise ValidationError("Marca al menos un día.")
        solicitante = self._entrenador() or inv.entrenador_solicitante
        with transaction.atomic():
            if inv.estado == Invitado.Estado.RECHAZADO:
                inv.estado = Invitado.Estado.PENDIENTE
                inv.save(update_fields=["estado"])
            nuevas = self._crear_visitas(inv, fechas, solicitante)
        return Response(VisitaInvitadoSerializer(nuevas, many=True).data)

    @action(detail=True, methods=["post"])
    def aprobar(self, request, pk=None):
        """La ficha y todos sus días pendientes."""
        if not aprueba_invitados(request.user):
            raise PermissionDenied("Solo la dirección deportiva aprueba invitados.")
        inv = self.get_object()
        pendientes = list(inv.visitas.filter(estado=VisitaInvitado.Estado.PENDIENTE))
        if inv.estado == Invitado.Estado.APROBADO and not pendientes:
            return Response({"error": "No tiene nada pendiente."}, status=409)
        if not pendientes and not inv.visitas.filter(
                estado=VisitaInvitado.Estado.APROBADA).exists():
            raise ValidationError("Antes de aprobarlo, marca los días que viene.")
        with transaction.atomic():
            if pendientes:
                _aprobar_visitas(pendientes, request.user)
            else:
                inv.estado = Invitado.Estado.APROBADO
                inv.aprobado_por = request.user
                inv.save(update_fields=["estado", "aprobado_por"])
                _aplicar_ficha(inv)
        inv.refresh_from_db()
        return Response(InvitadoSerializer(inv).data)

    @action(detail=True, methods=["post"])
    def rechazar(self, request, pk=None):
        """Sin aprobar aún: rechaza la ficha. Aprobado: rechaza sus días
        pendientes."""
        if not aprueba_invitados(request.user):
            raise PermissionDenied("Solo la dirección deportiva rechaza invitados.")
        inv = self.get_object()
        with transaction.atomic():
            inv.visitas.filter(estado=VisitaInvitado.Estado.PENDIENTE).update(
                estado=VisitaInvitado.Estado.RECHAZADA, aprobado_por=request.user)
            if inv.estado == Invitado.Estado.PENDIENTE:
                inv.estado = Invitado.Estado.RECHAZADO
                inv.aprobado_por = request.user
                inv.save(update_fields=["estado", "aprobado_por"])
        _avisar(getattr(inv.entrenador_solicitante, "user", None),
                f"Invitado rechazado: {inv.nombre}", request.data.get("motivo", ""))
        return Response(InvitadoSerializer(inv).data)


class VisitaInvitadoViewSet(viewsets.ModelViewSet):
    """Los días que viene cada invitado: el calendario de invitados. Se crean
    desde el invitado (/invitados/{id}/dias/); aquí se ven, se cambia la
    franja, se quitan y dirección los aprueba."""

    serializer_class = VisitaInvitadoSerializer
    permission_classes = [IsAuthenticated]
    http_method_names = ["get", "patch", "delete", "post"]

    def get_queryset(self):
        qs = VisitaInvitado.objects.select_related(
            "invitado__division", "solicitante")
        p = self.request.query_params
        if p.get("desde"):
            qs = qs.filter(fecha__gte=p["desde"])
        if p.get("hasta"):
            qs = qs.filter(fecha__lte=p["hasta"])
        if p.get("invitado"):
            qs = qs.filter(invitado_id=p["invitado"])
        return qs

    def create(self, request, *args, **kwargs):
        raise PermissionDenied("Los días se añaden desde el invitado.")

    def _puede_tocar(self, v):
        if aprueba_invitados(self.request.user):
            return True
        ent = getattr(self.request.user, "entrenador", None)
        return (v.estado == VisitaInvitado.Estado.PENDIENTE and ent is not None
                and v.solicitante_id == ent.id)

    def perform_update(self, serializer):
        if not self._puede_tocar(serializer.instance):
            raise PermissionDenied("Solo dirección cambia un día ya aprobado.")
        v = serializer.save()
        if v.estado == VisitaInvitado.Estado.APROBADA:
            _fechas_de_alta(v.invitado)

    def perform_destroy(self, instance):
        if not self._puede_tocar(instance):
            raise PermissionDenied("Solo dirección quita un día ya aprobado.")
        inv, aprobada = instance.invitado, instance.estado == VisitaInvitado.Estado.APROBADA
        instance.delete()
        if aprobada:
            _fechas_de_alta(inv)

    @action(detail=True, methods=["post"])
    def aprobar(self, request, pk=None):
        if not aprueba_invitados(request.user):
            raise PermissionDenied("Solo la dirección deportiva aprueba invitados.")
        v = self.get_object()
        with transaction.atomic():
            _aprobar_visitas([v], request.user)
        v.refresh_from_db()
        return Response(VisitaInvitadoSerializer(v).data)

    @action(detail=True, methods=["post"])
    def rechazar(self, request, pk=None):
        if not aprueba_invitados(request.user):
            raise PermissionDenied("Solo la dirección deportiva rechaza invitados.")
        v = self.get_object()
        aprobada = v.estado == VisitaInvitado.Estado.APROBADA
        v.estado = VisitaInvitado.Estado.RECHAZADA
        v.aprobado_por = request.user
        v.save(update_fields=["estado", "aprobado_por"])
        if aprobada:
            _fechas_de_alta(v.invitado)
        _avisar(getattr(v.solicitante, "user", None),
                f"Día rechazado: {v.invitado.nombre} el {v.fecha:%d/%m}",
                request.data.get("motivo", ""))
        return Response(VisitaInvitadoSerializer(v).data)


class TareaMantenimientoViewSet(viewsets.ModelViewSet):
    queryset = TareaMantenimiento.objects.all()
    serializer_class = TareaMantenimientoSerializer
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["titulo", "descripcion", "responsable"]
    ordering_fields = ["fecha_limite", "estado", "created_at"]

    # Mantenimiento e incidencias (decisión 8): cualquiera del club crea y
    # consulta; cambiar el estado o borrar, dirección.
    def perform_update(self, serializer):
        if not es_direccion(self.request.user):
            raise PermissionDenied("El estado de una incidencia lo cambia dirección.")
        serializer.save()

    def perform_destroy(self, instance):
        if not es_direccion(self.request.user):
            raise PermissionDenied("Las incidencias las borra dirección.")
        instance.delete()

    def perform_create(self, serializer):
        tarea = serializer.save()
        # Aviso in-app a dirección (sin notificación externa por ahora).
        Aviso.objects.create(
            para_direccion=True,
            tipo=Aviso.Tipo.MANTENIMIENTO,
            titulo=f"Nueva tarea de mantenimiento: {tarea.titulo}",
            mensaje=(f"Responsable: {tarea.responsable}. " if tarea.responsable else "")
            + (f"Límite: {tarea.fecha_limite}." if tarea.fecha_limite else ""),
        )


class FeedbackViewSet(viewsets.ModelViewSet):
    # Orden por severidad (Alta > Media > Baja) y luego por más reciente.
    queryset = Feedback.objects.annotate(
        _sev=Case(
            When(prioridad="ALTA", then=Value(0)),
            When(prioridad="MEDIA", then=Value(1)),
            default=Value(2),
            output_field=IntegerField(),
        )
    ).order_by("_sev", "-created_at")
    serializer_class = FeedbackSerializer
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["autor", "titulo", "descripcion"]
    ordering_fields = ["created_at", "prioridad", "estado"]

    def get_queryset(self):
        qs = super().get_queryset()
        # Filtrado por estado: acepta lista separada por comas
        # (?estado=NUEVO,EN_PROGRESO) para que el frontend pueda agrupar
        # varios estados bajo una misma pestaña.
        estados = self.request.query_params.get("estado")
        if estados:
            qs = qs.filter(estado__in=[e.strip() for e in estados.split(",") if e.strip()])
        return qs

    def perform_create(self, serializer):
        if not (es_direccion(self.request.user) or es_coach(self.request.user)):
            raise PermissionDenied("Las peticiones de la app las apuntan dirección y los head coaches.")
        user = self.request.user if self.request.user.is_authenticated else None
        serializer.save(creado_por=user)

    def perform_update(self, serializer):
        if not es_direccion(self.request.user):
            raise PermissionDenied("El estado de una petición lo cambia dirección.")
        serializer.save()

    def perform_destroy(self, instance):
        if not es_direccion(self.request.user):
            raise PermissionDenied("Las peticiones las borra dirección.")
        instance.delete()


def _coach_activo(user):
    """El Coach del usuario, si lo tiene y está activo."""
    coach = getattr(user, "coach", None)
    return coach if (coach is not None and coach.activo) else None


class MiAgendaViewSet(viewsets.ViewSet):
    """Lo que el entrenador ve de SÍ MISMO: su jornada semanal y sus ausencias
    largas. Nada del resto de la app.

    Tres vistas, que son las tres cosas que necesita:
      * `dia`      — hoy, si trabaja de mañana, de tarde o ambas;
      * `semana`   — los cinco días de un vistazo; solo dirección la cambia;
      * `ausencias`— periodos con fecha de ida y de vuelta, a meses vista.
    """

    DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado"]

    def _puede_mirar_a_otros(self):
        """Dirección, y el coach sobre su propio bloque. Nadie más."""
        user = self.request.user
        return bool(user.is_superadmin or _coach_activo(user))

    def _agendas_visibles(self):
        """Entrenadores cuya agenda puede abrir este usuario."""
        user = self.request.user
        if user.is_superadmin:
            qs = Entrenador.objects.all()
        else:
            coach = _coach_activo(user)
            qs = coach.entrenadores.all() if coach else Entrenador.objects.none()
        return qs.filter(activo=True).order_by("nombre")

    def _entrenador(self):
        """El entrenador cuya agenda se está viendo.

        Normalmente el del propio usuario. Dirección puede mirar la de
        cualquiera, y un coach la de los de su bloque, pasando
        `?entrenador=<id>`; dirección, además, le rellena ahí la jornada
        habitual. Sin elegir a nadie se abre el primero de la
        lista, para que la pantalla cargue en vez de dar un error.
        """
        user = self.request.user
        pedido = self.request.query_params.get("entrenador") or \
            self.request.data.get("entrenador")
        propio = getattr(user, "entrenador", None)

        if pedido:
            if propio is not None and str(propio.pk) == str(pedido):
                return propio
            if not self._puede_mirar_a_otros():
                raise PermissionDenied(
                    "Solo dirección, o el coach de su bloque, puede ver la "
                    "agenda de otro."
                )
            ent = self._agendas_visibles().filter(pk=pedido).first()
            if ent is None:
                raise NotFound("Ese entrenador no está en tu equipo.")
            return ent

        if propio is not None:
            return propio
        ent = self._agendas_visibles().first()
        if ent is None:
            raise PermissionDenied(
                "Tu usuario no tiene ficha de entrenador ni entrenadores a "
                "cargo."
            )
        return ent

    @action(detail=False, methods=["get"])
    def entrenadores(self, request):
        """Para el selector: a quién se le puede mirar la agenda."""
        if not self._puede_mirar_a_otros():
            raise PermissionDenied("Solo dirección o coach.")
        return Response([
            {"id": e.id, "nombre": e.nombre} for e in self._agendas_visibles()
        ])

    def _semana(self, ent):
        filas = {h.dia: h for h in ent.horario.all()}
        out = []
        for d in range(6):
            h = filas.get(d)
            out.append({
                "dia": d, "nombre": self.DIAS[d],
                # Sin fila guardada, jornada completa: es el caso normal y no
                # obliga a nadie a rellenar nada para empezar.
                "manana": h.manana if h else True,
                "tarde": h.tarde if h else True,
            })
        return out

    def list(self, request):
        ent = self._entrenador()
        return Response({
            "entrenador": ent.nombre,
            "semana": self._semana(ent),
            "puede_editar_semana": bool(request.user.is_superadmin),
        })

    @action(detail=False, methods=["get"])
    def sesiones(self, request):
        """Sus pistas de un día: turno, hora, número de pista y quién le toca.

        Es lo primero que quiere ver un entrenador al entrar — no su jornada
        en abstracto, sino dónde tiene que estar y con quién.
        """
        from datetime import date, timedelta

        from scheduling.models import Asignacion, Semana

        ent = self._entrenador()
        try:
            fecha = date.fromisoformat(request.query_params["fecha"])
        except (KeyError, ValueError):
            fecha = date.today()
        lunes = fecha - timedelta(days=fecha.weekday())
        semana = Semana.objects.filter(fecha_inicio=lunes).first()
        if semana is None:
            return Response({"fecha": fecha, "hay_semana": False, "pistas": []})

        filas = (
            Asignacion.objects
            .filter(semana=semana, dia=fecha.weekday(), entrenador=ent)
            .select_related("turno", "pista", "pista__sede", "jugador",
                            "jugador__division")
            .order_by("turno__orden", "pista__numero", "jugador__nombre")
        )
        # Se devuelve lo mismo que pinta el cuadrante de dirección —foto,
        # división y estado— para que la pista se dibuje igual aquí.
        from scheduling.satelites import satelite_de
        from scheduling.serializers import falta_de

        pistas = {}
        faltas, satelites = {}, {}
        for a in filas:
            clave = (a.turno_id, a.pista_id)
            ficha = pistas.get(clave)
            if ficha is None:
                inicio, fin = a.turno.horas(fecha)
                ficha = pistas[clave] = {
                    "turno": a.turno.codigo,
                    "turno_orden": a.turno.orden,
                    "hora_inicio": inicio.strftime("%H:%M"),
                    "hora_fin": fin.strftime("%H:%M"),
                    "pista": a.pista.numero,
                    "sede": satelite_de(a, satelites) or a.pista.sede.nombre,
                    "es_satelite": a.pista.sede.es_satelite,
                    "superficie": a.pista.superficie,
                    "superficie_nombre": a.pista.get_superficie_display(),
                    "jugadores": [],
                }
            ficha["jugadores"].append({
                "id": a.jugador_id,
                "nombre": a.jugador.nombre,
                "foto": a.jugador.foto_url or "",
                "division": a.jugador.division.nivel if a.jugador.division_id else None,
                "estado": a.estado,
                "falta": falta_de(a, faltas),
            })
        return Response({
            "fecha": fecha,
            "hay_semana": True,
            "semana": semana.fecha_inicio,
            "estado_semana": semana.estado,
            "entrenador": {"nombre": ent.nombre, "foto": ent.foto_url or ""},
            "pistas": list(pistas.values()),
        })

    @action(detail=False, methods=["get"])
    def dia(self, request):
        """Hoy: si trabaja de mañana, de tarde, o está fuera."""
        from datetime import date

        ent = self._entrenador()
        hoy = date.today()
        fila = next((d for d in self._semana(ent) if d["dia"] == hoy.weekday()), None)
        vacs = list(VacacionesEntrenador.objects.filter(
            entrenador=ent, fecha_inicio__lte=hoy, fecha_fin__gte=hoy
        ))
        # Una ausencia de una franja (solo M1) no le quita la mañana entera.
        # Una de unas horas («hasta las 10:00») tampoco el día: cuenta solo en
        # las franjas que tapa (11/11/2026, antes la ventana de «Disp.
        # entrenadores» no le marcaba fuera).
        completas = [v for v in vacs if not (v.hora_desde or v.hora_hasta)]
        fuera = {v.ambito for v in completas}
        for v in vacs:
            if v.hora_desde or v.hora_hasta:
                fuera |= {t.codigo for t in Turno.objects.all() if v.afecta_turno(t, hoy)}
        vac = next((v for v in completas if v.ambito == "DIA"), vacs[0] if vacs else None)
        return Response({
            "fecha": hoy,
            "dia": fila["nombre"] if fila else None,
            "manana": bool(fila and fila["manana"]) and not (fuera & {"DIA", "MANANA"}),
            "tarde": bool(fila and fila["tarde"]) and not (fuera & {"DIA", "TARDE"}),
            "ausente": "DIA" in fuera,
            "motivo": vac.motivo if vac else "",
            "franjas_fuera": sorted(fuera - {"DIA", "MANANA", "TARDE"}),
        })

    @action(detail=False, methods=["put", "patch"])
    def semana(self, request):
        """Guarda la jornada de la semana entera de una vez.

        Su horario habitual lo fija dirección (30/10/2026): el entrenador y su
        head coach lo ven, pero no lo cambian. Las faltas sueltas siguen
        siendo suyas, en `ausencias`.
        """
        if not request.user.is_superadmin:
            raise PermissionDenied(
                "El horario habitual del entrenador lo fija dirección."
            )
        ent = self._entrenador()
        for fila in request.data.get("semana", []):
            d = int(fila["dia"])
            manana, tarde = bool(fila.get("manana")), bool(fila.get("tarde"))
            if manana and tarde:
                # Jornada completa es el valor por defecto: no se guarda fila,
                # así la tabla solo contiene excepciones.
                HorarioEntrenador.objects.filter(entrenador=ent, dia=d).delete()
            else:
                HorarioEntrenador.objects.update_or_create(
                    entrenador=ent, dia=d,
                    defaults={"manana": manana, "tarde": tarde},
                )
        return Response({"semana": self._semana(ent)})

    @action(detail=False, methods=["get", "post"])
    def ausencias(self, request):
        """Periodos largos con fecha de ida y de vuelta (el calendario anual)."""
        ent = self._entrenador()
        if request.method == "POST":
            ambito = request.data.get("ambito") or VacacionesEntrenador.Ambito.DIA
            if ambito not in VacacionesEntrenador.Ambito.values:
                return Response({"error": "Esa franja no existe."}, status=400)
            try:
                ini = date.fromisoformat(str(request.data["fecha_inicio"]))
                fin = date.fromisoformat(str(request.data["fecha_fin"]))
            except (KeyError, ValueError):
                return Response({"error": "Faltan las fechas."}, status=400)
            if fin < ini:
                return Response({"error": "La vuelta no puede ser anterior a la ida."}, status=400)
            from datetime import time as _time

            def _hora(campo):
                v = request.data.get(campo)
                try:
                    return _time.fromisoformat(str(v)) if v else None
                except ValueError:
                    return None
            desde, hasta = _hora("hora_desde"), _hora("hora_hasta")
            if (desde or hasta) and ini != fin:
                return Response({"error": "Las horas solo valen para un día suelto."}, status=400)
            if desde and hasta and hasta <= desde:
                return Response({"error": "La hora de fin debe ser posterior a la de inicio."}, status=400)
            with transaction.atomic():
                # Con la ficha bloqueada: dos toques seguidos no la apuntan dos veces.
                Entrenador.objects.select_for_update().get(pk=ent.pk)
                # Solo los días que no la tenían ya (28/12/2026).
                nuevos, ya = tramos_nuevos(ent, ini, fin, ambito, desde, hasta)
                if not nuevos:
                    return Response({"error": f"Ya estaba apuntada: {texto_repetidas(ya)}. "
                                              "Para cambiarla, quita antes la que hay."}, status=409)
                for a, b in nuevos:
                    # Si ya estaba en el cuadrante, se le quita y se avisa (24/12/2026).
                    al_declarar(VacacionesEntrenador.objects.create(
                        entrenador=ent, fecha_inicio=a, fecha_fin=b,
                        motivo=request.data.get("motivo", ""), ambito=ambito,
                        hora_desde=desde, hora_hasta=hasta, creada_por=request.user,
                    ), request.user)
        return Response(VacacionesEntrenadorSerializer(
            ent.vacaciones.select_related("entrenador", "creada_por__entrenador")
            .order_by("fecha_inicio"), many=True).data)

    @action(detail=False, methods=["delete"], url_path=r"ausencias/(?P<pk>\d+)")
    def borrar_ausencia(self, request, pk=None):
        ent = self._entrenador()
        v = ent.vacaciones.filter(pk=pk).first()
        if v is not None:
            with transaction.atomic():
                v.delete()
                al_quitar(v, request.user)
        return Response(status=204)


class GrupoViewSet(viewsets.ViewSet):
    """Los grupos de entrenamiento: cada entrenador con los alumnos que lleva.

    El grupo de alguien son los alumnos de los que es RESPONSABLE
    (`Jugador.entrenador_responsable`): su sub-columna del organigrama, la
    gente por la que responde. Eso es lo que dirección reparte y lo que se
    edita aquí.

    Sus porcentajes (`ResponsableJugador`: con quién más entrena) no salen
    aquí: el club no quiere el «también entrena a N» (13/10/2026).

    Los bloques (Dani Gimeno, Pablo Gil, Santi Panzarasa…) son los `Coach`.
    Los que tienen color son los grupos de gestión de la tabla del club
    (13/10/2026): salen primero, pintados de su color, y cada entrenador está
    en el suyo aunque figure además en los bloques de Sergio e Iván, que
    abarcan a todos. Quien comparte la gestión (`cogestores`) tiene a esos
    alumnos en su columna igual que el responsable.

    El head coach de un color (Dani, Pablo, Santi) gestiona a todos los
    alumnos de su color: los cambia de columna, los deja sin grupo y coloca a
    las altas nuevas. Cambiar a un entrenador de bloque sigue siendo cosa de
    dirección.

    17/11/2026: el head coach tiene siempre su columna en su bloque, lleve o
    no alumnos (sin ella, Santi no tenía dónde recibir a nadie); y dos
    entrenadores que llevan el mismo grupo (`Entrenador.columna_con`: Mario
    Muniesa y Jorge Ibáñez) salen como una sola columna, «Mario / Jorge».

    19/11/2026: solo salen los grupos de color. Fuera los invitados (no son
    de ningún grupo) y quien ya se ha ido; los entrenadores sin grupo de color
    van en una línea aparte para dirección, desde donde se les da grupo.

    19/11/2026 (tarde): el head coach de un color veía solo su grupo (y «Sin
    grupo», para colocar las altas), en las dos pestañas.

    03/12/2026: vuelve a verlo todo, en las dos pestañas, con su grupo el
    primero; editar, solo lo suyo (`editar_en`, la misma regla que
    `academy.grupos.puede_mover`). Las Faltas del día siguen por su color.
    """

    # El organigrama lo ven entero dirección, los head coaches (03/12/2026) y
    # los entrenadores. Reorganizarlo es cosa de dirección y del head coach de
    # cada color, dentro del suyo; el entrenador solo mira.
    permission_classes = [DireccionOrCoachWrite]

    def _ficha(self, j, con=None):
        return {
            "id": j.id,
            "nombre": j.nombre,
            "division": j.division.nivel if j.division_id else None,
            "orden_division": j.orden_division,
            "escuela": j.escuela.nombre if j.escuela_id else None,
            "foto": j.foto_url or "",
            # Gestión compartida: con quién lleva esta columna al alumno.
            "con": con or [],
            # Altas que aún no han empezado (19/11/2026): en «Sin grupo» se dice
            # desde cuándo vienen, que si no nadie sabe quiénes son.
            "fecha_alta": j.fecha_alta.isoformat() if j.fecha_alta else None,
            "fecha_baja": j.fecha_baja.isoformat() if j.fecha_baja else None,
            "fecha_vuelta": j.fecha_vuelta.isoformat() if j.vuelve else None,
            # En «Sin grupo» se enseña la edad, para saber dónde encaja.
            "edad": j.edad,
        }

    def _assert_direccion(self):
        if not self.request.user.is_superadmin:
            raise PermissionDenied(
                "Solo la dirección deportiva reorganiza los grupos."
            )

    def _color_propio(self):
        """Los entrenadores del grupo de color del usuario, si es su head
        coach; si no, None."""
        coach = _coach_activo(self.request.user)
        if coach is None or not coach.color:
            return None
        return set(coach.entrenadores.values_list("pk", flat=True))

    def _puede_ordenar(self, coach_id):
        """Ordenar las columnas de un bloque: dirección, o su head coach."""
        if self.request.user.is_superadmin:
            return True
        coach = _coach_activo(self.request.user)
        return coach is not None and bool(coach.color) and coach.pk == coach_id

    def _assert_gestiona(self, jugador, entrenador):
        """Dirección mueve a cualquiera; el head coach, dentro de su color
        (la regla está en `academy.grupos`, la misma que usa la ficha)."""
        grupos.assert_puede_mover(self.request.user, jugador, entrenador)

    def _su_color(self):
        """El grupo de color del usuario si es su head coach y no es
        dirección; si no, None.

        Del 19/11 al 03/12/2026 recortaba Grupos a ese color; ahora solo sirve
        para sacarlo el primero."""
        if self.request.user.is_superadmin:
            return None
        coach = _coach_activo(self.request.user)
        return coach if (coach is not None and coach.color) else None

    def _organigrama(self, request):
        """Todos los grupos de color, como los ve dirección. Lo que ve cada
        uno se recorta después (`list`, `divisiones`)."""
        from collections import defaultdict

        entrenadores = list(
            Entrenador.objects.filter(activo=True)
            .prefetch_related("coaches")
            .order_by("orden_grupo", "nombre")
        )
        ids = {e.id for e in entrenadores}
        nombres = {e.id: e.nombre for e in entrenadores}
        # Quién da la cara en cada columna: el que comparte columna con otro
        # no tiene la suya, va en la del principal (una cadena o un ciclo, que
        # solo salen de editar a mano, dejan a cada uno en la suya).
        por_id = {e.id: e for e in entrenadores}

        def principal_de(e):
            visto = {e.id}
            actual = e
            while actual.columna_con_id in por_id and actual.columna_con_id != actual.id:
                if actual.columna_con_id in visto:
                    return e
                actual = por_id[actual.columna_con_id]
                visto.add(actual.id)
            return actual

        principal = {e.id: principal_de(e).id for e in entrenadores}
        en_columna = defaultdict(list)  # principal -> [entrenadores de la columna]
        for e in entrenadores:
            en_columna[principal[e.id]].append(e)
        # 19/11/2026: los invitados no son de ningún grupo (se llevan en
        # Invitados) y quien ya se ha ido (baja pasada) tampoco sale. Las altas
        # que empiezan más adelante sí: hay que darles grupo antes de que lleguen.
        hoy = date.today()
        jugadores = {
            j.id: j
            for j in Jugador.objects.filter(activo=True, invitaciones__isnull=True)
            .filter(q_sin_baja(hoy, volveran=True))
            .select_related("division", "escuela", "entrenador_responsable")
            .prefetch_related("cogestores")
        }

        propios = defaultdict(list)
        gestores = {}
        for j in sorted(jugadores.values(), key=lambda x: x.nombre):
            if j.entrenador_responsable_id not in ids:
                continue
            gestores[j.id] = [j.entrenador_responsable_id] + [
                c.id for c in j.cogestores.all() if c.id in ids]
            for g in gestores[j.id]:
                propios[g].append(self._ficha(j, con=[
                    nombres[o] for o in gestores[j.id] if o != g]))

        def bloque_de(e):
            """Su grupo de gestión (el bloque con color) y, si no tiene, el
            primero de los suyos."""
            suyos = sorted((c for c in e.coaches.all() if c.activo),
                           key=lambda c: (not c.color, c.nombre))
            return suyos[0] if suyos else None

        por_bloque = defaultdict(list)
        for e in entrenadores:
            # Quien comparte columna va en la del principal.
            if principal[e.id] != e.id:
                continue
            coach = bloque_de(e)
            # Una sola columna con los alumnos de todos los que la llevan,
            # cada uno una vez.
            miembros = [e] + [m for m in en_columna[e.id] if m.id != e.id]
            unicos = {}
            for m in miembros:
                for f in propios[m.id]:
                    unicos.setdefault(f["id"], f)
            alumnos = sorted(unicos.values(), key=lambda f: f["nombre"])
            # Los niveles de sus alumnos, para situarse: la división ya no dice
            # a quién puede entrenar.
            niveles = sorted({f["division"] for f in alumnos if f["division"]})
            por_bloque[coach.id if coach else None].append({
                "entrenador": {
                    "id": e.id,
                    # Todos los que la llevan, el principal primero: «Mario
                    # Muniesa / Jorge Ibáñez».
                    "ids": [m.id for m in miembros],
                    "nombre": " / ".join(m.nombre for m in miembros),
                    "foto": e.foto_url or "",
                    "divisiones": " · ".join(f"D{n}" for n in niveles) or "—",
                },
                "jugadores": alumnos,
            })

        # Solo los grupos de color (19/11/2026): los bloques grises del final
        # (el «ALVARO MANTOAN» suelto y «Sin bloque», con Iván, Sergio…) no son
        # grupos y el club no sabía a qué venían. Se devuelven todos los de
        # color, también los vacíos: si no, no habría dónde soltar una columna.
        orden = {v: i for i, v in enumerate(Coach.Color.values)}
        direccion = bool(request.user.is_superadmin)
        coaches = sorted(Coach.objects.filter(activo=True).exclude(color=""),
                         key=lambda c: (orden.get(c.color, len(orden)), c.nombre))
        bloques = [
            {
                "coach": {"id": c.id, "nombre": c.nombre, "color": c.color,
                          "color_nombre": c.get_color_display()},
                "grupos": por_bloque.get(c.id, []),
            }
            for c in coaches
        ]
        con_color = {c.id for c in coaches}
        # Los entrenadores que no están en ningún grupo de color: una línea
        # para dirección, desde la que se arrastran a un grupo (Marc Giner,
        # recién llegado, o quien salga de uno). No se pintan como columnas.
        sin_grupo_entrenadores = [
            {"id": g["entrenador"]["id"], "ids": g["entrenador"]["ids"],
             "nombre": g["entrenador"]["nombre"]}
            for clave, columnas in por_bloque.items() if clave not in con_color
            for g in columnas
        ] if direccion else []
        sin_grupo_entrenadores.sort(key=lambda e: e["nombre"])

        # Sin grupo es quien no sale en ninguna columna de color: no tiene
        # responsable, lo tiene de baja o le lleva alguien sin grupo de color.
        en_columnas = {
            f["id"] for c in coaches for g in por_bloque.get(c.id, [])
            for f in g["jugadores"]
        }
        sin_grupo = [
            self._ficha(j) for j in sorted(jugadores.values(), key=lambda x: x.nombre)
            if j.id not in en_columnas
        ]
        return {
            "bloques": bloques,
            "sin_grupo": sin_grupo,
            "sin_grupo_entrenadores": sin_grupo_entrenadores,
            # Las columnas de quien no está en ningún grupo de color: no se
            # pintan en Grupos, pero el entrenador sigue teniendo las suyas
            # (Faltas del día, 25/11/2026).
            "otras_columnas": [g for clave, columnas in por_bloque.items()
                               if clave not in con_color for g in columnas],
            "entrenadores": entrenadores,
            "direccion": direccion,
        }

    def list(self, request):
        org = self._organigrama(request)
        bloques = org["bloques"]
        # 03/12/2026: el head coach ve todos los bloques (antes, solo el suyo),
        # con el suyo el primero, que es con el que trabaja.
        suyo = self._su_color()
        if suyo is not None:
            bloques = sorted(bloques, key=lambda b: b["coach"]["id"] != suyo.id)
        direccion = org["direccion"]
        color_propio = None if direccion else self._color_propio()
        return Response({
            "bloques": bloques,
            "sin_grupo": org["sin_grupo"],
            "sin_grupo_entrenadores": org["sin_grupo_entrenadores"],
            "entrenadores": [{"id": e.id, "nombre": e.nombre} for e in org["entrenadores"]],
            # Alumnos: dirección y el head coach de un color. Columnas
            # (entrenadores de un bloque a otro): solo dirección.
            "puede_editar": direccion or color_propio is not None,
            # Las columnas en las que mueve alumnos: None = todas (dirección);
            # el head coach, las de su color; los otros grupos solo los mira.
            "editar_en": None if direccion else sorted(color_propio or []),
            "puede_mover_entrenadores": direccion,
            # Bloques cuyas columnas puede ordenar (todos, para dirección).
            "puede_ordenar": [b["coach"]["id"] for b in bloques
                              if self._puede_ordenar(b["coach"]["id"])],
        })

    @action(detail=False, methods=["get"])
    def divisiones(self, request):
        """Los alumnos por división (21/10/2026): solo jugadores, sin
        entrenadores. Todas las divisiones, también las vacías, y al final
        quien no tiene división. Fuera quien ya no entrena (baja pasada,
        «No entrena») y los invitados, también el día que vienen: se llevan
        en Invitados, como en «Por entrenador» (23/11/2026, salía Yulan).

        Las divisiones salen completas para todos: el head coach ya no ve solo
        las de su grupo (03/12/2026). Mover de división sigue siendo cosa de
        dirección (`DivisionViewSet.mover`)."""
        from datetime import date

        hoy = date.today()
        jugadores = (
            Jugador.objects.filter(activo=True, invitaciones__isnull=True)
            .filter(q_sin_baja(hoy, volveran=True))
            .select_related("division", "escuela", "entrenador_responsable")
            .order_by("nombre")
        )
        por_division = defaultdict(list)
        for j in jugadores:
            resp = j.entrenador_responsable
            por_division[j.division_id].append({
                "id": j.id,
                "nombre": j.nombre,
                "division": j.division_id,
                "orden_division": j.orden_division,
                "edad": j.edad,
                "sexo": j.sexo,
                "escuela": j.escuela.nombre if j.escuela_id else None,
                "responsable": resp.nombre if resp and resp.activo else None,
            })
        divisiones = [
            {"id": d.id, "nivel": d.nivel, "nombre": d.nombre,
             "jugadores": por_division.get(d.id, [])}
            for d in Division.objects.order_by("nivel")
        ]
        if por_division.get(None):
            divisiones.append({"id": None, "nivel": None, "nombre": "Sin división",
                               "jugadores": por_division[None]})
        return Response({"divisiones": divisiones})

    @staticmethod
    def _falta_del_dia(a, cierre):
        """Una falta tal como sale en Faltas del día."""
        if a.estado == "EN_TORNEO":
            motivo = "Torneo"
        elif a.subtipo:
            motivo = a.get_subtipo_display()
        elif a.estado == "AUSENCIA_JUGADOR":
            motivo = "Falta"
        else:
            motivo = a.get_estado_display()
        if a.creada_por_id:
            apuntada = a.creada_por.get_full_name() or a.creada_por.username
        else:
            apuntada = a.declarada_por.nombre if a.declarada_por_id else None
        return {
            "id": a.id,
            "motivo": motivo,
            "estado": a.estado,
            "subtipo": a.subtipo,
            "ambito": a.ambito,
            "hora_desde": a.hora_desde.strftime("%H:%M") if a.hora_desde else None,
            "hora_hasta": a.hora_hasta.strftime("%H:%M") if a.hora_hasta else None,
            "fecha_inicio": a.fecha_inicio.isoformat(),
            "fecha_fin": a.fecha_fin.isoformat(),
            "nota": a.nota,
            # Apuntada después del corte de ESE día (no solo del primero):
            # no entró en el cuadrante y hubo que moverle a mano.
            "tras_corte": bool(a.created_at and a.created_at >= cierre),
            "apuntada_por": apuntada,
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }

    @action(detail=False, methods=["get"])
    def faltas(self, request):
        """Las faltas de un día, por grupos (25/11/2026): `?fecha=AAAA-MM-DD`,
        y sin fecha, hoy. Pensado para mirarlo en el móvil.

        Cada uno ve los grupos que lleva, los mismos que en Grupos:
          * Dirección → todos los grupos de color y, al final, quien no está
            en ninguno.
          * Head coach de un color (Dani Gimeno, Pablo, Santi) → todas las
            columnas de su color.
          * Entrenador → su columna (la compartida, si la lleva con otro).

        En cada columna sale también si el entrenador que la lleva no está ese
        día (su calendario), que es la otra mitad de «quién falta hoy».
        """
        from django.utils import timezone

        from scheduling.corte import corte
        from scheduling.festivos import festivo_del_dia
        from scheduling.models import AusenciaJugador

        valor = request.query_params.get("fecha")
        try:
            fecha = date.fromisoformat(valor) if valor else timezone.localdate()
        except ValueError:
            raise ValidationError({"fecha": "Fecha no válida (AAAA-MM-DD)."})

        user = request.user
        org = self._organigrama(request)
        coach = _coach_activo(user)
        ent = getattr(user, "entrenador", None)
        sin_grupo = []
        if user.is_superadmin:
            alcance, bloques, sin_grupo = "club", org["bloques"], org["sin_grupo"]
        elif coach is not None and coach.color:
            alcance = "color"
            bloques = [b for b in org["bloques"] if b["coach"]["id"] == coach.id]
        elif ent is not None:
            alcance = "grupo"
            bloques = []
            for b in org["bloques"]:
                suyas = [g for g in b["grupos"] if ent.id in g["entrenador"]["ids"]]
                if suyas:
                    bloques.append({**b, "grupos": suyas})
            if not bloques:
                suyas = [g for g in org["otras_columnas"] if ent.id in g["entrenador"]["ids"]]
                if suyas:
                    bloques.append({"coach": None, "grupos": suyas})
        else:
            raise PermissionDenied(
                "Las faltas por grupo las ven dirección, los head coaches y los entrenadores.")

        def viene_ese_dia(f):
            # Las altas que aún no han empezado y quien ya se ha ido no cuentan.
            dia = fecha.isoformat()
            return ((not f["fecha_alta"] or f["fecha_alta"] <= dia)
                    and (not f["fecha_baja"] or f["fecha_baja"] >= dia
                         or bool(f["fecha_vuelta"] and f["fecha_vuelta"] <= dia)))

        alumnos = {f["id"] for b in bloques for g in b["grupos"] for f in g["jugadores"]
                   if viene_ese_dia(f)} | {f["id"] for f in sin_grupo if viene_ese_dia(f)}
        cierre = corte(fecha)
        faltas = defaultdict(list)
        for a in (AusenciaJugador.objects
                  .filter(jugador_id__in=alumnos, fecha_inicio__lte=fecha, fecha_fin__gte=fecha)
                  .select_related("creada_por", "declarada_por")
                  .order_by("created_at", "id")):
            faltas[a.jugador_id].append(self._falta_del_dia(a, cierre))

        ents = {i for b in bloques for g in b["grupos"] for i in g["entrenador"]["ids"]}
        fuera = defaultdict(list)
        for v in (VacacionesEntrenador.objects
                  .filter(entrenador_id__in=ents, fecha_inicio__lte=fecha, fecha_fin__gte=fecha)
                  .select_related("entrenador").order_by("id")):
            fuera[v.entrenador_id].append({
                "id": v.id,
                "entrenador": v.entrenador.nombre,
                "motivo": v.motivo,
                "ambito": v.ambito,
                "hora_desde": v.hora_desde.strftime("%H:%M") if v.hora_desde else None,
                "hora_hasta": v.hora_hasta.strftime("%H:%M") if v.hora_hasta else None,
                "fecha_inicio": v.fecha_inicio.isoformat(),
                "fecha_fin": v.fecha_fin.isoformat(),
            })

        def falta_de(f):
            return {
                "jugador": {"id": f["id"], "nombre": f["nombre"], "foto": f["foto"],
                            "division": f["division"]},
                # Gestión compartida: con quién más lo lleva esta columna.
                "con": f.get("con") or [],
                "faltas": faltas[f["id"]],
            }

        def columna(g):
            suyos = [f for f in g["jugadores"] if f["id"] in alumnos]
            return {
                "entrenador": {k: g["entrenador"][k] for k in ("id", "ids", "nombre", "foto")},
                "alumnos": len(suyos),
                "faltan": [falta_de(f) for f in suyos if faltas.get(f["id"])],
                "entrenador_fuera": [x for i in g["entrenador"]["ids"] for x in fuera.get(i, [])],
            }

        return Response({
            "fecha": fecha.isoformat(),
            "festivo": festivo_del_dia(fecha),
            "alcance": alcance,
            "bloques": [{"coach": b["coach"], "grupos": [columna(g) for g in b["grupos"]]}
                        for b in bloques],
            "sin_grupo": [falta_de(f) for f in sin_grupo
                          if f["id"] in alumnos and faltas.get(f["id"])],
            "total_alumnos": len(alumnos),
            "total_faltan": len(faltas),
        })

    def _jugador(self, request):
        jugador = Jugador.objects.filter(pk=request.data.get("jugador")).first()
        if jugador is None:
            raise NotFound("Ese jugador no existe.")
        return jugador

    def _entrenador(self, request, obligatorio=True):
        valor = request.data.get("entrenador")
        if valor in (None, "", "null"):
            if obligatorio:
                raise NotFound("Falta el entrenador.")
            return None
        ent = Entrenador.objects.filter(pk=valor).first()
        if ent is None:
            raise NotFound("Ese entrenador no existe.")
        return ent

    @action(detail=False, methods=["post"])
    def mover(self, request):
        """Mete al alumno en el grupo de este entrenador: pasa a gestionarlo.

        Desde el 10/11/2026 mover solo cambia quién gestiona (decisión 4). Los
        porcentajes —con quién entrena— no se tocan aquí: se cambian aparte y a
        la vista, en la ficha del jugador. Antes, mover repartía además un 10 %
        con todo el bloque."""
        jugador, entrenador = self._jugador(request), self._entrenador(request)
        self._assert_gestiona(jugador, entrenador)
        # La interfaz avisa de que revise sus porcentajes si el nuevo gestor no
        # está entre los que le entrenan.
        return Response({"ok": True, "revisar_porcentajes": grupos.meter_en_grupo(jugador, entrenador)})

    @action(detail=False, methods=["post"])
    def compartir(self, request):
        """Otro entrenador comparte la gestión del alumno (sale también en su
        columna). Misma regla que mover."""
        jugador, entrenador = self._jugador(request), self._entrenador(request)
        self._assert_gestiona(jugador, entrenador)
        if jugador.entrenador_responsable_id is None:
            raise ValidationError("Primero ponle en un grupo; luego se comparte.")
        # Si la columna la llevan dos (Mario y Jorge), la gestión pasa a los dos.
        principal, companeros = grupos.columna(entrenador)
        en_la_columna = [principal, *companeros]
        if jugador.entrenador_responsable_id not in {e.id for e in en_la_columna}:
            jugador.cogestores.add(*en_la_columna)
        return Response({"ok": True})

    @action(detail=False, methods=["post"])
    def ordenar(self, request):
        """Las columnas de un bloque, de izquierda a derecha: `orden` es la
        lista de entrenadores en el orden en que se quieren ver."""
        try:
            coach_id = int(request.data.get("coach"))
            orden = [int(i) for i in request.data.get("orden") or []]
        except (TypeError, ValueError):
            raise ValidationError("Falta el bloque o el orden.")
        if not self._puede_ordenar(coach_id):
            raise PermissionDenied("Solo puedes ordenar las columnas de tu grupo.")
        with transaction.atomic():
            for i, eid in enumerate(orden):
                Entrenador.objects.filter(pk=eid).update(orden_grupo=i + 1)
        return Response({"ok": True})

    @action(detail=False, methods=["post"])
    def anadir(self, request):
        """Añade al alumno como "también le entrena", sin sacarlo de su grupo."""
        self._assert_direccion()
        jugador, entrenador = self._jugador(request), self._entrenador(request)
        ResponsableJugador.objects.get_or_create(
            jugador=jugador, entrenador=entrenador,
            defaults={"prioridad": 1, "activo": True},
        )
        return Response({"ok": True})

    @action(detail=False, methods=["post"])
    def mover_entrenador(self, request):
        """Cambia a un entrenador de bloque: pasa al equipo de ese coach.

        Sus alumnos van con él —siguen siendo suyos— así que la columna entera
        se muda de sitio. Los porcentajes de sus alumnos no cambian: se
        retocan en la ficha de cada uno.

        Sin `coach`, se queda fuera de todos los bloques (independiente).

        Sale del bloque en el que se veía (`desde`) y de cualquier grupo de
        gestión, pero no de los bloques de Sergio e Iván, que abarcan a todos.
        Sin `desde`, sale de todos.
        """
        self._assert_direccion()
        ent = self._entrenador(request)
        destino = request.data.get("coach")
        coach = None
        if destino not in (None, "", "null"):
            coach = Coach.objects.filter(pk=destino).first()
            if coach is None:
                raise NotFound("Ese coach no existe.")
        desde = request.data.get("desde")
        # La columna se muda entera: con quien la comparte (Mario y Jorge).
        principal, companeros = grupos.columna(ent)
        for quien in [principal, *companeros]:
            salen = quien.coaches.all()
            if desde not in (None, "", "null"):
                salen = salen.filter(Q(pk=desde) | ~Q(color=""))
            for c in salen:
                c.entrenadores.remove(quien)
            if coach is not None:
                coach.entrenadores.add(quien)
        return Response({"ok": True})

    @action(detail=False, methods=["post"])
    def quitar(self, request):
        """Este entrenador deja de gestionar a este alumno.

        Si era su responsable, el alumno pasa a «Sin grupo». Si compartía la
        gestión, deja de compartirla. Los porcentajes no se tocan aquí
        (10/11/2026): se cambian en la ficha."""
        jugador, entrenador = self._jugador(request), self._entrenador(request)
        self._assert_gestiona(jugador, entrenador)
        # La columna de Mario y Jorge es de los dos: quitarle de ella es quitarle
        # de los dos.
        principal, companeros = grupos.columna(entrenador)
        en_la_columna = {principal.pk, *(c.pk for c in companeros)}
        with transaction.atomic():
            if jugador.entrenador_responsable_id in en_la_columna:
                jugador.entrenador_responsable = None
                jugador.save(update_fields=["entrenador_responsable"])
                jugador.cogestores.clear()
            elif jugador.cogestores.filter(pk__in=en_la_columna).exists():
                jugador.cogestores.remove(*en_la_columna)
            else:
                raise ValidationError(
                    "Ese entrenador no gestiona a este jugador. Con quién entrena se cambia en su ficha.")
        return Response({"ok": True})
