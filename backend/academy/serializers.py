from django.db import transaction
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

from .models import (
    Aviso,
    Coach,
    Contrato,
    Division,
    Entrenador,
    Escuela,
    Feedback,
    Invitado,
    VisitaInvitado,
    HorarioEntrenador,
    HorarioJugador,
    Jugador,
    Pista,
    PreferenciaSuperficie,
    Rencilla,
    ResponsableJugador,
    Sede,
    TareaMantenimiento,
    Turno,
    VacacionesEntrenador,
)
from .permissions import es_administracion, es_coach, es_direccion


class PistaSerializer(serializers.ModelSerializer):
    sede_nombre = serializers.CharField(source="sede.nombre", read_only=True)

    class Meta:
        model = Pista
        fields = ["id", "sede", "sede_nombre", "numero", "superficie", "activa"]


class SedeSerializer(serializers.ModelSerializer):
    pistas = PistaSerializer(many=True, read_only=True)

    class Meta:
        model = Sede
        fields = [
            "id", "nombre", "es_satelite", "densidad_default", "densidad_max",
            "orden_desbordamiento", "activa", "pistas",
        ]


class TurnoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Turno
        fields = [
            "id", "codigo", "nombre", "bloque", "hora_inicio", "hora_fin",
            "hora_inicio_verano", "hora_fin_verano", "orden", "activo",
        ]


class DivisionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Division
        fields = ["id", "nivel", "nombre"]


class EntrenadorSerializer(serializers.ModelSerializer):
    turnos_display = serializers.SerializerMethodField()
    # Su correo y su móvil (18/12/2026). No son datos nuevos: el correo es el de
    # su usuario (Club › Personas) y el móvil, el de WhatsApp › Entrenadores.
    email = serializers.EmailField(required=False, allow_blank=True, write_only=True)
    telefono = serializers.CharField(required=False, allow_blank=True, max_length=30, write_only=True)

    def to_representation(self, obj):
        data = super().to_representation(obj)
        # Un entrenador ve la lista de sus compañeros, pero no sus contactos.
        u = getattr(self.context.get("request"), "user", None)
        if u is not None and u.is_authenticated and (
                es_direccion(u) or es_administracion(u) or es_coach(u) or obj.user_id == u.pk):
            from whatsapp.telefonos import bonito

            movil = getattr(obj, "whatsapp", None)
            data["email"] = obj.user.email if obj.user_id else ""
            data["telefono"] = bonito(movil.telefono) if movil else ""
        return data

    def _guardar_contacto(self, ent, email, telefono):
        from whatsapp.telefonos import TelefonoMalo, normalizar
        from whatsapp.views import guardar_entrenador

        user = self.context["request"].user
        movil = getattr(ent, "whatsapp", None)
        if email is not None and email != (ent.user.email if ent.user_id else ""):
            if not es_direccion(user):
                raise PermissionDenied("El correo de un entrenador lo cambia dirección.")
            if not ent.user_id:
                raise serializers.ValidationError(
                    {"email": "No tiene usuario en la app: créaselo antes de ponerle el correo."})
            ent.user.email = email
            ent.user.save(update_fields=["email"])
        if telefono is None:
            return
        try:
            nuevo = normalizar(telefono) if telefono.strip() else ""
        except TelefonoMalo as e:
            raise serializers.ValidationError({"telefono": str(e)})
        if nuevo == (movil.telefono if movil else ""):
            return
        # Desde ese móvil se declaran faltas por WhatsApp.
        if not es_direccion(user):
            raise PermissionDenied("El móvil de un entrenador lo cambia dirección.")
        # Con otro número hay que volver a pedirle permiso para escribirle.
        guardar_entrenador(ent, {"telefono": nuevo, "acepta": False}, user)

    @transaction.atomic
    def create(self, validated_data):
        email, telefono = validated_data.pop("email", None), validated_data.pop("telefono", None)
        ent = super().create(validated_data)
        self._guardar_contacto(ent, email, telefono)
        return Entrenador.objects.get(pk=ent.pk)

    @transaction.atomic
    def update(self, instance, validated_data):
        email, telefono = validated_data.pop("email", None), validated_data.pop("telefono", None)
        ent = super().update(instance, validated_data)
        self._guardar_contacto(ent, email, telefono)
        return Entrenador.objects.get(pk=ent.pk)

    class Meta:
        model = Entrenador
        fields = [
            "id", "nombre", "activo", "disponibilidad_notas", "disponible_semana",
            "foto_url", "gestiona_todos_jugadores", "turno_manana", "turno_tarde",
            "turnos_display", "reserva", "orden_banquillo", "solo_manual",
            "siempre_con_pista", "division_desde",
            "division_hasta", "solo_con", "email", "telefono",
        ]
        # «Disponible esta semana» ya no se cambia aquí (10/11/2026): lo que no
        # puede va en su calendario. Se deja de solo lectura.
        read_only_fields = ["disponible_semana"]

    def get_turnos_display(self, obj):
        codigos = [t.codigo for t in (obj.turno_manana, obj.turno_tarde) if t]
        return " + ".join(codigos) if codigos else "Cualquiera"


class CoachSerializer(serializers.ModelSerializer):
    entrenadores_display = serializers.SerializerMethodField()
    usuario_username = serializers.CharField(source="user.username", read_only=True, default=None)
    # El formulario manda null para «sin color»; en la base es "".
    color = serializers.ChoiceField(choices=Coach.Color.choices, allow_blank=True,
                                    allow_null=True, required=False)

    def validate_color(self, valor):
        return valor or ""

    class Meta:
        model = Coach
        fields = [
            "id", "nombre", "activo", "user", "usuario_username",
            "entrenadores", "entrenadores_display", "color", "informe_texto",
        ]

    def get_entrenadores_display(self, obj):
        nombres = list(obj.entrenadores.values_list("nombre", flat=True))
        return ", ".join(nombres) if nombres else "—"


class VacacionesEntrenadorSerializer(serializers.ModelSerializer):
    entrenador_nombre = serializers.CharField(
        source="entrenador.nombre", read_only=True
    )
    # Quién la apuntó (28/12/2026): se guardaba, pero no se veía en ningún sitio.
    apuntada_por = serializers.SerializerMethodField()

    def get_apuntada_por(self, v):
        if v.creada_por_id is None:
            return None
        ent = getattr(v.creada_por, "entrenador", None)
        return ent.nombre if ent else v.creada_por.get_full_name() or v.creada_por.username

    class Meta:
        model = VacacionesEntrenador
        fields = [
            "id", "entrenador", "entrenador_nombre", "fecha_inicio", "fecha_fin",
            "motivo", "ambito", "hora_desde", "hora_hasta", "creada_por", "created_at",
            "apuntada_por",
        ]
        read_only_fields = ["creada_por", "created_at"]


class GuardaHorarioJugador:
    """Guarda el horario semanal del alumno reemplazándolo entero.

    Lo comparten la ficha completa (dirección) y la vista de turnos (el
    entrenador): el horario es el mismo dato y tiene que guardarse igual lo
    escriba quien lo escriba. Lo que no venga en la petición es que ese día ya
    no entrena; sin la clave `horario`, el horario no se toca.
    """

    def _guardar_horario(self, instance, filas):
        if filas is None:
            return
        instance.horario.all().delete()
        for f in filas:
            HorarioJugador.objects.create(jugador=instance, **f)

    def update(self, instance, validated_data):
        filas = validated_data.pop("horario", None)
        instance = super().update(instance, validated_data)
        self._guardar_horario(instance, filas)
        return instance


class HorarioJugadorSerializer(serializers.ModelSerializer):
    """Una fila del horario semanal: qué franja de mañana y cuál de tarde."""

    class Meta:
        model = HorarioJugador
        fields = ["dia", "turno_manana", "turno_tarde",
                  "entrena_manana", "entrena_tarde"]


class RelacionConElJugador:
    """«Mis jugadores» significa lo mismo en toda la aplicación (decisión 6,
    10/11/2026): los de su columna de Grupos (es su responsable o comparte la
    gestión). Con los que entrena por porcentaje salen aparte.

    `relacion` para quien pregunta:
      * "mio": lo gestiona él (su columna de Grupos).
      * "grupo": lo gestiona alguien de su grupo de color (head coach: su
        bloque).
      * "entrena": no lo gestiona, pero le entrena por porcentaje.
      * "sin_grupo": nadie lo gestiona todavía.
      * "otro": el resto que pueda ver (dirección).
    """

    def _conjuntos(self):
        cache = self.context.setdefault("_relacion", {})
        if "listo" in cache:
            return cache
        from .models import ResponsableJugador

        req = self.context.get("request")
        user = getattr(req, "user", None)
        ent = getattr(user, "entrenador", None) if user and user.is_authenticated else None
        coach = getattr(user, "coach", None) if user and user.is_authenticated else None
        grupo = set()
        if coach is not None and coach.activo and not user.is_superadmin:
            grupo |= set(coach.entrenadores.values_list("pk", flat=True))
        if ent is not None:
            grupo |= set(ent.companeros_de_grupo().values_list("pk", flat=True))
        cache.update(
            ent=ent.pk if ent else None,
            grupo=grupo,
            entrena=set(ResponsableJugador.objects.filter(entrenador=ent, activo=True)
                        .values_list("jugador_id", flat=True)) if ent else set(),
            listo=True,
        )
        return cache

    def get_relacion(self, obj):
        c = self._conjuntos()
        gestores = {obj.entrenador_responsable_id, *[e.pk for e in obj.cogestores.all()]} - {None}
        if c["ent"] and c["ent"] in gestores:
            return "mio"
        if gestores & c["grupo"]:
            return "grupo"
        if obj.pk in c["entrena"]:
            return "entrena"
        if not gestores:
            return "sin_grupo"
        return "otro"


class JugadorSerializer(RelacionConElJugador, GuardaHorarioJugador, serializers.ModelSerializer):
    relacion = serializers.SerializerMethodField()
    division_nivel = serializers.IntegerField(
        source="division.nivel", read_only=True, default=None
    )
    entrenador_nombre = serializers.CharField(
        source="entrenador_responsable.nombre", read_only=True, default=None
    )
    escuela_nombre = serializers.CharField(
        source="escuela.nombre", read_only=True, default=None
    )
    cogestores_nombres = serializers.SerializerMethodField()
    horario = HorarioJugadorSerializer(many=True, required=False)
    # Correos de los padres (14/12/2026): `email` es el primero y este, el
    # segundo, que se guarda con los datos del informe. El del jugador es
    # `email_jugador`; a quién va cada cosa, en `academy.envios`.
    email_2 = serializers.EmailField(required=False, allow_blank=True)

    def get_cogestores_nombres(self, obj):
        return [e.nombre for e in obj.cogestores.all()]

    def to_representation(self, obj):
        data = super().to_representation(obj)
        datos = getattr(obj, "datos_informe", None)
        data["email_2"] = datos.email_2 if datos else ""
        return data

    def validate(self, attrs):
        attrs = super().validate(attrs)
        self._fechas(attrs)
        return attrs

    def _fechas(self, attrs):
        """Alta, baja y vuelta tienen que ir en orden (30/12/2026)."""
        campos = ("fecha_alta", "fecha_baja", "fecha_vuelta")
        antes = {c: getattr(self.instance, c, None) for c in campos}
        alta, baja, vuelta = (attrs.get(c, antes[c]) for c in campos)
        if (alta, baja, vuelta) == tuple(antes.values()):
            return
        # Otra baja posterior, o la baja borrada: la vuelta que había era de la
        # baja anterior y ya no dice nada.
        if vuelta and vuelta == antes["fecha_vuelta"] and baja != antes["fecha_baja"] \
                and (baja is None or vuelta <= baja):
            vuelta = attrs["fecha_vuelta"] = None
        if vuelta and baja is None:
            raise serializers.ValidationError({
                "fecha_vuelta": "Para poner la vuelta hace falta la fecha de baja (el último día que entrena)."})
        if vuelta and vuelta <= baja:
            raise serializers.ValidationError({
                "fecha_vuelta": "La vuelta tiene que ser después de la fecha de baja."})
        if alta and baja and alta > baja:
            raise serializers.ValidationError({
                "fecha_alta": "El alta no puede ser después de la baja. Si se fue y vuelve, "
                              "deja el alta como estaba y pon el día en «Fecha de vuelta»."})

    def _correos(self, j, antes, email_2):
        from evaluaciones import informes

        if email_2 is not None:
            informes.guardar_email_2(j, email_2)
        if (j.email, antes[1] if email_2 is None else email_2, j.email_jugador, j.informes_a) != antes:
            # Los informes aprobados y sin enviar van a los correos nuevos.
            informes.ficha_a_informes(j)

    def create(self, validated_data):
        email_2 = validated_data.pop("email_2", None)
        j = super().create(validated_data)
        self._correos(j, ("", "", "", j.informes_a), email_2)
        return j

    def update(self, instance, validated_data):
        email_2 = validated_data.pop("email_2", None)
        datos = getattr(instance, "datos_informe", None)
        antes = (instance.email, datos.email_2 if datos else "", instance.email_jugador, instance.informes_a)
        j = super().update(instance, validated_data)
        self._correos(j, antes, email_2)
        return j

    class Meta:
        model = Jugador
        fields = [
            "id", "nombre", "codigo_cliente", "categoria", "edad",
            "fecha_nacimiento", "es_menor", "email", "email_2", "telefono",
            "telefono_2", "email_jugador", "telefono_jugador", "informes_a", "calendarios_a",
            "consentimiento_rgpd", "division", "division_nivel",
            "entrenador_responsable", "entrenador_nombre", "cogestores",
            "cogestores_nombres", "escuela", "escuela_nombre", "foto_url",
            "activo", "notas",
            "fecha_alta", "fecha_baja", "fecha_vuelta", "turno_manana", "turno_tarde", "horario",
            "pareja_division", "vecindad", "sexo", "relacion", "solo_resort",
        ]
        # `edad` sigue siendo escribible por los alumnos antiguos de los que
        # solo consta el número, pero en cuanto hay `fecha_nacimiento` manda la
        # fecha: `Jugador.save` recalcula la edad en cada guardado.


class JugadorTurnosSerializer(RelacionConElJugador, GuardaHorarioJugador, serializers.ModelSerializer):
    relacion = serializers.SerializerMethodField()
    """Vista del jugador para un ENTRENADOR.

    El entrenador no gestiona la ficha del alumno — ni datos personales, ni
    división, ni escuela, ni contactos. Solo ve CUÁNDO entrena: su franja de
    mañana, la de tarde, y si algún día cambia; cambiarlo es cosa de su head
    coach o de dirección. Por eso aquí solo viaja el nombre (para saber de
    quién se habla) y el horario.

    Las ausencias van por su propio endpoint (`/api/disponibilidades/`).
    """

    horario = HorarioJugadorSerializer(many=True, required=False)
    # Quién lo gestiona, solo para leer: el entrenador ve primero a los suyos
    # (los que tiene de responsable) y marcados.
    entrenador_nombre = serializers.CharField(
        source="entrenador_responsable.nombre", read_only=True, default=None
    )
    cogestores_nombres = serializers.SerializerMethodField()

    def get_cogestores_nombres(self, obj):
        return [e.nombre for e in obj.cogestores.all()]

    class Meta:
        model = Jugador
        fields = [
            "id", "nombre", "turno_manana", "turno_tarde", "horario",
            "entrenador_responsable", "entrenador_nombre", "cogestores",
            "cogestores_nombres", "fecha_baja", "fecha_vuelta", "relacion",
        ]
        read_only_fields = ["id", "nombre", "entrenador_responsable", "cogestores",
                            "fecha_baja", "fecha_vuelta"]


class HorarioEntrenadorSerializer(serializers.ModelSerializer):
    class Meta:
        model = HorarioEntrenador
        fields = ["id", "dia", "manana", "tarde"]


class MiJornadaSerializer(serializers.Serializer):
    """La semana del entrenador tal y como la ve él: siete filas, una por día,
    con dos casillas. Se devuelven SIEMPRE los cinco días laborables aunque no
    haya fila guardada, para que la pantalla sea una rejilla y no una lista a
    la que hay que ir añadiendo cosas."""

    dia = serializers.IntegerField()
    nombre = serializers.CharField()
    manana = serializers.BooleanField()
    tarde = serializers.BooleanField()


class RencillaSerializer(serializers.ModelSerializer):
    jugador_a_nombre = serializers.CharField(source="jugador_a.nombre", read_only=True)
    jugador_b_nombre = serializers.CharField(source="jugador_b.nombre", read_only=True)

    class Meta:
        model = Rencilla
        fields = [
            "id", "jugador_a", "jugador_a_nombre", "jugador_b",
            "jugador_b_nombre", "activa", "motivo",
        ]


class ResponsableJugadorSerializer(serializers.ModelSerializer):
    jugador_nombre = serializers.CharField(source="jugador.nombre", read_only=True)
    entrenador_nombre = serializers.CharField(
        source="entrenador.nombre", read_only=True
    )

    class Meta:
        model = ResponsableJugador
        fields = [
            "id", "jugador", "jugador_nombre", "entrenador", "entrenador_nombre",
            "prioridad", "porcentaje_objetivo", "activo",
        ]


class EscuelaSerializer(serializers.ModelSerializer):
    turno_unico_codigo = serializers.CharField(
        source="turno_unico.codigo", read_only=True, default=None
    )

    class Meta:
        model = Escuela
        fields = [
            "id", "nombre", "activa", "orden",
            "turno_unico", "turno_unico_codigo", "solo_central",
        ]


class PreferenciaSuperficieSerializer(serializers.ModelSerializer):
    jugador_nombre = serializers.CharField(source="jugador.nombre", read_only=True)
    superficie_display = serializers.CharField(
        source="get_superficie_display", read_only=True
    )

    class Meta:
        model = PreferenciaSuperficie
        fields = [
            "id", "jugador", "jugador_nombre", "superficie", "superficie_display",
            "fecha_desde", "fecha_hasta", "estricta",
        ]

    def validate(self, data):
        inst = self.instance
        jugador = data.get("jugador", getattr(inst, "jugador", None))
        superficie = data.get("superficie", getattr(inst, "superficie", None))
        desde = data.get("fecha_desde", getattr(inst, "fecha_desde", None))
        hasta = data.get("fecha_hasta", getattr(inst, "fecha_hasta", None))
        if desde and hasta and hasta < desde:
            raise serializers.ValidationError(
                "La preferencia no puede acabar antes de empezar."
            )
        # Dos preferencias con fechas que se pisan y dicen superficies
        # distintas: el motor tendría que elegir a ciegas. Se corta aquí.
        if jugador and (desde or hasta):
            otras = PreferenciaSuperficie.objects.filter(jugador=jugador).exclude(
                superficie=superficie
            ).exclude(fecha_desde__isnull=True, fecha_hasta__isnull=True)
            if inst is not None:
                otras = otras.exclude(pk=inst.pk)
            for o in otras:
                if ((o.fecha_hasta is None or desde is None or desde <= o.fecha_hasta)
                        and (o.fecha_desde is None or hasta is None or o.fecha_desde <= hasta)):
                    raise serializers.ValidationError(
                        f"Ya tiene {o.get_superficie_display().lower()} declarada "
                        f"en esas fechas. Quítala antes de poner otra."
                    )
        return data


class AvisoSerializer(serializers.ModelSerializer):
    tipo_display = serializers.CharField(source="get_tipo_display", read_only=True)

    class Meta:
        model = Aviso
        fields = [
            "id", "usuario", "para_direccion", "tipo", "tipo_display", "titulo",
            "mensaje", "leido", "created_at",
        ]
        read_only_fields = ["created_at"]


FRANJAS_BLOQUE = {"manana": ("M1", "M2"), "tarde": ("T1", "T2")}


def bloques_del_dia(dia, bloques):
    """Lo que vale de {"manana": …, "tarde": …} ese día: por bloque, la franja
    o "" (la que encaje); se cae lo que no abre (domingo; miércoles y sábado
    por la tarde). None si no queda nada."""
    if not isinstance(bloques, dict) or dia.weekday() == 6:
        return None
    fila = {}
    for bloque, franjas in FRANJAS_BLOQUE.items():
        valor = bloques.get(bloque)
        if valor is None or (bloque == "tarde" and dia.weekday() in (2, 5)):
            continue
        if valor not in ("",) + franjas:
            raise serializers.ValidationError(f"Franja no válida: {valor}.")
        fila[bloque] = valor
    return fila or None


def fechas_validas(fechas):
    """{"2026-10-14": {"manana": "M2"}} limpio y ordenado."""
    from datetime import date

    if not isinstance(fechas, dict):
        raise serializers.ValidationError("Formato de fechas no válido.")
    limpio = {}
    for clave, bloques in fechas.items():
        try:
            dia = date.fromisoformat(str(clave))
        except ValueError:
            raise serializers.ValidationError(f"Fecha no válida: {clave}.")
        fila = bloques_del_dia(dia, bloques)
        if fila:
            superficie = superficie_valida(bloques.get("superficie"))
            if superficie:
                fila["superficie"] = superficie
            limpio[dia.isoformat()] = fila
    return dict(sorted(limpio.items()))


def superficie_valida(valor):
    """El tipo de pista de un día de invitado: "" = la de su ficha."""
    valor = valor or ""
    if valor and valor not in Pista.Superficie.values:
        raise serializers.ValidationError(f"Tipo de pista no válido: {valor}.")
    return valor


class VisitaInvitadoSerializer(serializers.ModelSerializer):
    invitado_nombre = serializers.CharField(source="invitado.nombre", read_only=True)
    invitado_estado = serializers.CharField(source="invitado.estado", read_only=True)
    division = serializers.IntegerField(source="invitado.division.nivel", read_only=True, default=None)
    solicitante_nombre = serializers.CharField(source="solicitante.nombre", read_only=True, default=None)
    estado_display = serializers.CharField(source="get_estado_display", read_only=True)

    class Meta:
        model = VisitaInvitado
        fields = [
            "id", "invitado", "invitado_nombre", "invitado_estado", "division",
            "fecha", "manana", "tarde", "superficie", "solicitante", "solicitante_nombre",
            "estado", "estado_display", "created_at",
        ]
        read_only_fields = ["invitado", "fecha", "solicitante", "estado", "created_at"]

    def validate(self, attrs):
        dia = self.instance.fecha
        fila = bloques_del_dia(dia, {
            "manana": attrs.get("manana", self.instance.manana),
            "tarde": attrs.get("tarde", self.instance.tarde),
        })
        if not fila:
            raise serializers.ValidationError("Tiene que venir por la mañana o por la tarde.")
        limpio = {"manana": fila.get("manana"), "tarde": fila.get("tarde")}
        if "superficie" in attrs:
            limpio["superficie"] = superficie_valida(attrs["superficie"])
        return limpio


class InvitadoSerializer(serializers.ModelSerializer):
    """El invitado (la persona) con su ficha. Al crearlo, `fechas` son sus
    primeros días; después se le añaden con /invitados/{id}/dias/."""

    entrenador_nombre = serializers.CharField(
        source="entrenador_solicitante.nombre", read_only=True
    )
    estado_display = serializers.CharField(source="get_estado_display", read_only=True)
    jugar_con_nombre = serializers.CharField(
        source="jugar_con.nombre", read_only=True, default=None
    )
    fechas = serializers.JSONField(write_only=True, required=False)
    visitas = serializers.SerializerMethodField()

    class Meta:
        model = Invitado
        fields = [
            "id", "nombre", "entrenador_solicitante", "entrenador_nombre",
            "estado", "estado_display", "aprobado_por", "jugador_creado", "nota",
            "division", "edad", "superficie_pref",
            "jugar_con", "jugar_con_nombre", "pareja_estricta", "created_at",
            "sexo", "vecindad", "pareja_division", "sin_prioridad",
            "sesiones_dia_max", "superficie_estricta", "escuela",
            "no_coincidir_con", "entrena_con", "entrena_con_estricto",
            "no_entrena_con", "fechas", "visitas",
        ]
        read_only_fields = ["estado", "aprobado_por", "jugador_creado", "created_at"]
        extra_kwargs = {"entrenador_solicitante": {"required": False}}

    def get_visitas(self, inv):
        return [
            {"id": v.id, "fecha": v.fecha.isoformat(), "manana": v.manana,
             "tarde": v.tarde, "superficie": v.superficie, "estado": v.estado,
             "solicitante": v.solicitante_id}
            for v in inv.visitas.all()
        ]

    def validate_fechas(self, fechas):
        return fechas_validas(fechas)

    def validate(self, attrs):
        if self.instance is None and not attrs.get("fechas"):
            raise serializers.ValidationError(
                "Marca en el calendario los días que viene.")
        return attrs

    def create(self, validated_data):
        validated_data.pop("fechas", None)
        return super().create(validated_data)

    def update(self, instance, validated_data):
        validated_data.pop("fechas", None)
        return super().update(instance, validated_data)


class TareaMantenimientoSerializer(serializers.ModelSerializer):
    estado_display = serializers.CharField(source="get_estado_display", read_only=True)

    class Meta:
        model = TareaMantenimiento
        fields = [
            "id", "titulo", "descripcion", "responsable", "fecha_limite",
            "estado", "estado_display", "created_at",
        ]
        read_only_fields = ["created_at"]


class FeedbackSerializer(serializers.ModelSerializer):
    prioridad_display = serializers.CharField(
        source="get_prioridad_display", read_only=True
    )
    estado_display = serializers.CharField(
        source="get_estado_display", read_only=True
    )
    creado_por_nombre = serializers.CharField(
        source="creado_por.username", read_only=True, default=None
    )

    class Meta:
        model = Feedback
        fields = [
            "id", "autor", "prioridad", "prioridad_display", "titulo",
            "descripcion", "estado", "estado_display", "creado_por",
            "creado_por_nombre", "created_at",
        ]
        read_only_fields = ["creado_por", "created_at"]


class ContratoSerializer(serializers.ModelSerializer):
    jugador_nombre = serializers.CharField(source="jugador.nombre", read_only=True)
    entrenador_nombre = serializers.CharField(
        source="entrenador.nombre", read_only=True
    )

    class Meta:
        model = Contrato
        fields = [
            "id", "jugador", "jugador_nombre", "entrenador",
            "entrenador_nombre", "activo", "tipo",
        ]
