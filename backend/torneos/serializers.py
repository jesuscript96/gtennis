from datetime import date

from django.db.models import Q
from rest_framework import serializers

from academy.models import Entrenador

from . import categorias as cats
from .models import Participante, Torneo
from .nivel import nivel_del_nombre, superficie_del_nombre
from .nombres import nombre_visible
from .orden import en_amarillo, orden_creador


def _puede_quitar(contexto, participante):
    """Si quien pregunta puede quitarlo del torneo, esté validado o no
    (10/12/2026). A quién puede quitar se calcula una vez por petición."""
    req = contexto.get("request")
    if req is None or not req.user.is_authenticated:
        return False
    from .views import puede_quitar, quitables

    if not hasattr(req, "_torneos_quitables"):
        req._torneos_quitables = quitables(req.user)
    return puede_quitar(req.user, participante, req._torneos_quitables)


class ParticipanteSerializer(serializers.ModelSerializer):
    certeza_display = serializers.CharField(source="get_certeza_display", read_only=True)
    # Opcional: si viene un jugador de la academia, el nombre es el de su ficha
    # (siempre, aunque se mande otro: 10/12/2026).
    nombre = serializers.CharField(required=False, allow_blank=True, max_length=120)
    apuntado_por_nombre = serializers.SerializerMethodField()
    # Lo apuntó quien pregunta («apuntado por ti»).
    apuntado_por_mi = serializers.SerializerMethodField()
    # Su entrenador hoy, según Grupos (03/11/2026). `entrenador_ref` es el
    # nombre que traía el Excel y ya no se enseña.
    entrenador = serializers.SerializerMethodField()
    # Su categoría el año del torneo y si se sale de las del torneo (pasa si
    # se cambian las categorías después de apuntarle).
    categoria = serializers.SerializerMethodField()
    fuera_de_categoria = serializers.SerializerMethodField()
    # Ya no entrena en el club (10/11/2026: salían en las listas de torneos).
    de_baja = serializers.SerializerMethodField()
    # Circuito de validación (25/11/2026): a quién espera y quién validó.
    espera = serializers.SerializerMethodField()
    validado_coach_por_nombre = serializers.SerializerMethodField()
    confirmado_por_nombre = serializers.SerializerMethodField()
    # Quien pregunta puede quitarlo del torneo, validado o no (10/12/2026).
    puede_quitar = serializers.SerializerMethodField()

    class Meta:
        model = Participante
        fields = ["id", "torneo", "jugador", "nombre", "certeza", "certeza_display",
                  "entrenador_ref", "entrenador", "detalle", "apuntado_por", "apuntado_por_nombre",
                  "apuntado_por_mi", "categoria", "fuera_de_categoria", "de_baja",
                  "espera", "validado_coach_por_nombre", "validado_coach_en",
                  "confirmado_por_nombre", "confirmado_en", "aunque_de_baja", "puede_quitar"]
        read_only_fields = ["apuntado_por", "validado_coach_en", "confirmado_en", "aunque_de_baja"]
        # La restricción (torneo, nombre) se comprueba abajo, una vez resuelto el
        # nombre a partir de la ficha; el validador automático obligaría a mandarlo.
        validators = []

    def validate(self, data):
        # Con un jugador de la academia, el nombre es el de su ficha.
        jugador = data["jugador"] if "jugador" in data else (self.instance and self.instance.jugador)
        if jugador is not None:
            data["nombre"] = jugador.nombre
        if not data.get("nombre") and not (self.instance and self.instance.nombre):
            raise serializers.ValidationError({"nombre": "Indica el jugador o escribe su nombre."})
        torneo = data.get("torneo") or (self.instance and self.instance.torneo)
        nombre = data.get("nombre") or (self.instance and self.instance.nombre)
        # Repetido: mismo nombre o la misma ficha (aunque se apuntara con otro nombre).
        mismo = Q(nombre=nombre) | Q(jugador=jugador) if jugador is not None else Q(nombre=nombre)
        repetido = Participante.objects.filter(mismo, torneo=torneo)
        if self.instance:
            repetido = repetido.exclude(pk=self.instance.pk)
        if repetido.exists():
            raise serializers.ValidationError({"nombre": f"{nombre} ya está apuntado a este torneo."})
        return data

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["nombre"] = nombre_visible(instance)
        return data

    def get_puede_quitar(self, obj):
        return _puede_quitar(self.context, obj)

    def get_categoria(self, obj):
        if obj.jugador is None:
            return None
        c = cats.categoria_de(obj.jugador, obj.torneo.fecha_inicio.year)
        return cats.NOMBRE[c] if c else None

    def get_fuera_de_categoria(self, obj):
        return obj.jugador is not None and not cats.puede_jugar(obj.jugador, obj.torneo)

    def get_de_baja(self, obj):
        return de_baja(obj.jugador)

    def get_espera(self, obj):
        from .circuito import espera_a
        return espera_a(obj.certeza)

    def get_validado_coach_por_nombre(self, obj):
        return nombre_de(obj.validado_coach_por)

    def get_confirmado_por_nombre(self, obj):
        return nombre_de(obj.confirmado_por)

    def get_entrenador(self, obj):
        return entrenador_de(obj.jugador) if obj.jugador_id else ""

    def get_apuntado_por_nombre(self, obj):
        return nombre_de(obj.apuntado_por)

    def get_apuntado_por_mi(self, obj):
        request = self.context.get("request")
        return bool(request and obj.apuntado_por_id and obj.apuntado_por_id == request.user.id)


def entrenador_de(jugador):
    """Su entrenador según Grupos: el responsable y quien comparte con él la
    gestión («Mario Muniesa y Jorge Ibañez»)."""
    nombres = [e.nombre for e in [jugador.entrenador_responsable, *jugador.cogestores.all()] if e is not None]
    return " y ".join(dict.fromkeys(nombres))


def es_de_tardes(jugador):
    """Alumno de Competición de tardes (escuela «solo informes»)."""
    return bool(jugador is not None and jugador.escuela_id and jugador.escuela.solo_informes)


def de_baja(jugador, dia=None):
    """Dado de baja: ficha desactivada o su último día de entrenamiento ya
    pasó (o es anterior a `dia`). Un nombre sin ficha no está de baja.

    Los de Competición de tardes tienen la ficha desactivada siempre (no
    entran en el cuadrante): para ellos solo cuenta la fecha de baja."""
    if jugador is None:
        return False
    dia = dia or date.today()
    pasada = (jugador.fecha_baja is not None and jugador.fecha_baja < dia
              and not (jugador.vuelve and jugador.fecha_vuelta <= dia))
    if not jugador.activo and not es_de_tardes(jugador):
        return True
    return pasada


def nombre_de(user):
    """Cómo se llama un usuario en pantalla: su ficha de entrenador si la
    tiene (los usuarios no siempre llevan nombre y apellidos)."""
    if user is None:
        return ""
    ent = getattr(user, "entrenador", None)
    return ent.nombre if ent is not None else (user.get_full_name() or user.username)


class EntrenadorMiniSerializer(serializers.ModelSerializer):
    class Meta:
        model = Entrenador
        fields = ["id", "nombre"]


class TorneoSerializer(serializers.ModelSerializer):
    estado_display = serializers.CharField(source="get_estado_display", read_only=True)
    participantes = ParticipanteSerializer(many=True, read_only=True)
    acompanantes_detalle = EntrenadorMiniSerializer(source="acompanantes", many=True, read_only=True)
    n_jugadores = serializers.SerializerMethodField()
    creado_por_nombre = serializers.SerializerMethodField()
    puede_borrar = serializers.SerializerMethodField()
    # Quién validó el torneo (14/12/2026).
    validado_por_nombre = serializers.SerializerMethodField()

    def get_validado_por_nombre(self, t):
        return nombre_de(t.validado_por)

    def get_puede_borrar(self, t):
        """Con jugadores de otro grupo, solo dirección (10/11/2026)."""
        from academy.permissions import es_direccion
        from .views import es_de_mi_grupo, manda

        req = self.context.get("request")
        if req is None or not manda(req.user):
            return False
        if es_direccion(req.user):
            return True
        return not any(p.jugador is not None and not es_de_mi_grupo(req.user, p.jugador)
                       for p in t.participantes.all())

    class Meta:
        model = Torneo
        fields = [
            "id", "nombre", "circuito", "nivel", "superficie", "lugar", "fecha_inicio", "fecha_fin",
            "cierre_inscripcion", "fecha_borrado", "qualy_inicio", "qualy_fin", "solo_fines_semana", "categorias",
            "estado", "estado_display", "validado_por_nombre", "validado_en", "acompanantes",
            "acompanantes_detalle", "acompanante_nota", "notas", "fuente", "alias",
            "participantes", "n_jugadores", "creado_por", "creado_por_nombre",
            "puede_borrar", "created_at", "updated_at",
        ]
        read_only_fields = ["creado_por", "created_at", "updated_at", "validado_en"]

    def get_n_jugadores(self, obj):
        return obj.participantes.count() if not hasattr(obj, "_n_jug") else obj._n_jug

    def get_creado_por_nombre(self, obj):
        u = obj.creado_por
        if u is None:
            return ""
        return u.get_full_name() or u.username

    def validate_categorias(self, value):
        if not isinstance(value, list) or any(c not in cats.CODIGOS for c in value):
            raise serializers.ValidationError(f"Categorías válidas: {', '.join(cats.CODIGOS)}.")
        return cats.ordenar(value)

    def validate(self, data):
        ini = data.get("fecha_inicio") or getattr(self.instance, "fecha_inicio", None)
        fin = data.get("fecha_fin") or getattr(self.instance, "fecha_fin", None)
        if ini and fin and fin < ini:
            raise serializers.ValidationError({"fecha_fin": "El torneo no puede acabar antes de empezar."})
        def campo(k):
            return data[k] if k in data else getattr(self.instance, k, None)
        q_ini, q_fin = campo("qualy_inicio"), campo("qualy_fin")
        if q_ini and not q_fin:
            q_fin = data["qualy_fin"] = ini
        if q_fin and not q_ini:
            raise serializers.ValidationError({"qualy_inicio": "Indica también cuándo empieza la previa."})
        if q_ini and q_fin and q_fin < q_ini:
            raise serializers.ValidationError({"qualy_fin": "La previa no puede acabar antes de empezar."})
        if q_fin and ini and q_fin > ini:
            raise serializers.ValidationError({"qualy_fin": "La previa tiene que acabar antes de que empiece el cuadro final (o ese mismo día)."})
        cierre = data.get("cierre_inscripcion")
        if cierre and ini and cierre > fin:
            raise serializers.ValidationError(
                {"cierre_inscripcion": "El cierre de inscripción no puede ser posterior al torneo."})
        borrado = data.get("fecha_borrado")
        if borrado and fin and borrado > fin:
            raise serializers.ValidationError(
                {"fecha_borrado": "La fecha límite de borrado no puede ser posterior al torneo."})
        # Nivel y superficie del nombre si no se dicen (04/12/2026): el nivel
        # siempre que esté vacío; la superficie, solo al darlo de alta (vacía
        # puede ser a propósito).
        nombre = campo("nombre") or ""
        if not campo("nivel") and nivel_del_nombre(nombre):
            data["nivel"] = nivel_del_nombre(nombre)
        if self.instance is None and not data.get("superficie") and superficie_del_nombre(nombre):
            data["superficie"] = superficie_del_nombre(nombre)
        return data


class TorneoListaSerializer(TorneoSerializer):
    """Lista: sin la lista completa de participantes, solo los nombres."""
    jugadores = serializers.SerializerMethodField()
    # Orden dentro de la semana y amarillo, según el tipo de torneo y quién lo
    # dio de alta (`orden.py`, 04 y 15/12/2026).
    orden_creador = serializers.SerializerMethodField()
    amarillo = serializers.SerializerMethodField()

    class Meta(TorneoSerializer.Meta):
        fields = [f for f in TorneoSerializer.Meta.fields if f not in ("participantes", "puede_borrar")] + [
            "jugadores", "orden_creador", "amarillo"]

    def get_orden_creador(self, obj):
        return orden_creador(obj)

    def get_amarillo(self, obj):
        return en_amarillo(obj)

    def get_jugadores(self, obj):
        from .circuito import espera_a
        return [{"id": p.id, "nombre": nombre_visible(p), "jugador": p.jugador_id, "certeza": p.certeza,
                 "espera": espera_a(p.certeza),
                 "apuntado_por_nombre": nombre_de(p.apuntado_por), "de_baja": de_baja(p.jugador),
                 "puede_quitar": _puede_quitar(self.context, p)}
                for p in obj.participantes.all()]
