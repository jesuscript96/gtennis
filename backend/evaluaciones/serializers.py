from rest_framework import serializers

from academy.models import Escuela, Jugador

from . import catalogo
from .models import DatosInforme, Evaluacion, EvaluacionFisica, FotoJugador, Informe, circuito_de


class _ConInforme:
    """El informe de Competición de tardes del que cuelga la evaluación, si lo hay."""

    def get_informe(self, ev):
        inf = getattr(ev, "informe", None)
        if inf is None:
            return None
        from . import informes

        req = self.context.get("request")
        return {"id": inf.id, "estado": inf.estado, "estado_display": inf.get_estado_display(),
                "circuito": inf.circuito, "fisica_opcional": inf.fisica_opcional,
                "devuelto_partes": inf.devuelto_partes,
                "nota_devolucion": inf.nota_devolucion if inf.estado == Informe.Estado.DEVUELTO else "",
                # La reunión con el jugador (02/12/2026): el entrenador la lleva desde Evaluaciones.
                "enviado_en": inf.enviado_en,
                "reunion": informes.datos_reunion(inf, req.user if req else None)}


class _ConCircuito:
    """Alto rendimiento, Competición de tardes o invitado (10/12/2026): para
    separarlos en las listas. El del informe si lo hay; si no, el del jugador."""

    def get_circuito(self, ev):
        inf = getattr(ev, "informe", None)
        return inf.circuito if inf is not None else circuito_de(ev.jugador)


class _ConTexto:
    """El informe de texto (03/12/2026): el comentario libre del evaluador
    (`texto_original`) y lo que va al PDF (`texto`: apartados {titulo, texto}).
    `texto_al_dia`: lo pasado a limpio sale del texto que hay ahora."""

    MAX_APARTADOS = 20

    def get_elige_formato(self, ev):
        return catalogo.elige_formato(ev)

    def get_texto_al_dia(self, ev):
        return bool(ev.texto) and ev.texto_base == ev.texto_original

    def validate_texto_original(self, valor):
        if len(valor) > 20000:
            raise serializers.ValidationError("El texto es demasiado largo.")
        return valor.strip()

    def validate_texto(self, valor):
        if not isinstance(valor, list) or len(valor) > self.MAX_APARTADOS:
            raise serializers.ValidationError("Formato no válido.")
        limpio = []
        for a in valor:
            if not isinstance(a, dict) or not isinstance(a.get("titulo", ""), str) \
                    or not isinstance(a.get("texto", ""), str):
                raise serializers.ValidationError("Formato no válido.")
            titulo, texto = a.get("titulo", "").strip()[:120], a.get("texto", "").strip()
            if titulo or texto:
                limpio.append({"titulo": titulo, "texto": texto})
        return limpio


    def update(self, instance, data):
        """Solo escribe lo que llega (y `texto_base` si se ha tocado): un guardado
        que llega tarde no pisa lo que otra petición acaba de pasar a limpio."""
        for campo, valor in data.items():
            setattr(instance, campo, valor)
        campos = {*data, "actualizada"}
        if getattr(instance, "_texto_base_tocado", False):
            campos.add("texto_base")
        instance.save(update_fields=sorted(campos))
        return instance


CAMPOS_TEXTO = ["formato", "texto_original", "texto", "texto_base", "texto_al_dia", "elige_formato"]
SOLO_LECTURA_TEXTO = ["formato", "texto_base"]


class EvaluacionSerializer(_ConTexto, _ConInforme, _ConCircuito, serializers.ModelSerializer):
    jugador_nombre = serializers.CharField(source="jugador.nombre", read_only=True)
    puntuados = serializers.SerializerMethodField()
    puede_editar = serializers.SerializerMethodField()
    puede_borrar = serializers.SerializerMethodField()
    informe = serializers.SerializerMethodField()
    idioma_familia = serializers.SerializerMethodField()
    de_tardes = serializers.SerializerMethodField()
    circuito = serializers.SerializerMethodField()
    texto_al_dia = serializers.SerializerMethodField()
    elige_formato = serializers.SerializerMethodField()

    class Meta:
        model = Evaluacion
        fields = ["id", "jugador", "jugador_nombre", "evaluador", "nombre_evaluador", "fecha", "idioma",
                  "estado", "puntuaciones", "comentarios", "fortalezas", "mejoras", "fortalezas_original",
                  "mejoras_original", "idioma_familia", "puntuados",
                  "puede_editar", "puede_borrar", "drive_url", "informe", "de_tardes", "circuito", "escala", "creada",
                  "actualizada", "terminada_en", *CAMPOS_TEXTO]
        read_only_fields = ["evaluador", "nombre_evaluador", "estado", "drive_url", "escala", "creada",
                            "actualizada", "terminada_en", *SOLO_LECTURA_TEXTO]

    def get_puntuados(self, ev):
        return sum(1 for k in catalogo.CRITERIOS if k in ev.puntuaciones)

    def get_de_tardes(self, ev):
        """Competición de tardes (informe con física, se lleva en Informes) o Alto rendimiento."""
        return bool(ev.jugador.escuela_id and ev.jugador.escuela.solo_informes)

    def get_idioma_familia(self, ev):
        """En qué idioma sale el PDF que se le envía a la familia."""
        from . import informes

        return informes.idioma_familia(ev.jugador, ev.idioma)

    def get_puede_editar(self, ev):
        req = self.context.get("request")
        return bool(req and ev.puede_editar(req.user))

    def get_puede_borrar(self, ev):
        req = self.context.get("request")
        return bool(req and ev.puede_borrar(req.user))

    def validate_jugador(self, jugador):
        if self.instance and self.instance.jugador_id != jugador.id:
            raise serializers.ValidationError("Una evaluación no se cambia de jugador.")
        return jugador

    def validate_puntuaciones(self, valor):
        if not isinstance(valor, dict):
            raise serializers.ValidationError("Formato no válido.")
        if self.instance is not None:
            maximo = self.instance.escala
        else:
            jugador = self.initial_data.get("jugador") if hasattr(self, "initial_data") else None
            j = Jugador.objects.select_related("escuela").filter(pk=jugador).first() if jugador else None
            maximo = catalogo.escala_de(j) if j else catalogo.ESCALA_TARDES
        for clave, nota in valor.items():
            if clave not in catalogo.CRITERIOS:
                raise serializers.ValidationError(f"Criterio desconocido: {clave}.")
            if not isinstance(nota, int) or isinstance(nota, bool) or not 1 <= nota <= maximo:
                raise serializers.ValidationError(f"{clave}: la nota va del 1 al {maximo}.")
        return valor

    def validate_comentarios(self, valor):
        if not isinstance(valor, dict):
            raise serializers.ValidationError("Formato no válido.")
        for clave, com in valor.items():
            if clave not in catalogo.POR_CLAVE and clave != catalogo.COMPETICION:
                raise serializers.ValidationError(f"Bloque desconocido: {clave}.")
            if not isinstance(com, dict) or not all(isinstance(com.get(k, ""), str) for k in ("original", "pulido")):
                raise serializers.ValidationError(f"{clave}: formato no válido.")
        return valor

    def _tres_frases(self, valor):
        if not isinstance(valor, list) or len(valor) > 3 or not all(isinstance(f, str) for f in valor):
            raise serializers.ValidationError("Van hasta tres frases.")
        return [f.strip() for f in valor]

    validate_fortalezas = _tres_frases
    validate_mejoras = _tres_frases
    validate_fortalezas_original = _tres_frases
    validate_mejoras_original = _tres_frases

    def update(self, instance, data):
        # Informe de texto en otro idioma: lo pasado a limpio ya no vale.
        if "idioma" in data and data["idioma"] != instance.idioma and instance.formato == "TEXTO":
            instance.texto_base = ""
            instance._texto_base_tocado = True
        # Cada paso del asistente manda solo su bloque: se mezcla con lo que ya había.
        if "puntuaciones" in data:
            data["puntuaciones"] = {**instance.puntuaciones, **data["puntuaciones"]}
        if "comentarios" in data:
            nuevos = {k: {**(instance.comentarios.get(k) or {}), **v} for k, v in data["comentarios"].items()}
            data["comentarios"] = {**instance.comentarios, **nuevos}
        return super().update(instance, data)


class EvaluacionFisicaSerializer(_ConTexto, _ConInforme, _ConCircuito, serializers.ModelSerializer):
    jugador_nombre = serializers.CharField(source="jugador.nombre", read_only=True)
    puntuados = serializers.SerializerMethodField()
    puede_editar = serializers.SerializerMethodField()
    puede_borrar = serializers.SerializerMethodField()
    informe = serializers.SerializerMethodField()
    circuito = serializers.SerializerMethodField()
    texto_al_dia = serializers.SerializerMethodField()
    elige_formato = serializers.SerializerMethodField()

    class Meta:
        model = EvaluacionFisica
        fields = ["id", "jugador", "jugador_nombre", "evaluador", "nombre_evaluador", "fecha", "estado",
                  "puntuaciones", "escala", "textos", "puntuados", "puede_editar", "puede_borrar", "informe", "circuito",
                  "creada",
                  "actualizada", "terminada_en", *CAMPOS_TEXTO]
        read_only_fields = ["evaluador", "nombre_evaluador", "estado", "escala", "creada", "actualizada", "terminada_en",
                            *SOLO_LECTURA_TEXTO]

    def get_puntuados(self, ev):
        return sum(1 for k in catalogo.CRITERIOS_FISICO if k in ev.puntuaciones)

    def get_puede_editar(self, ev):
        req = self.context.get("request")
        return bool(req and ev.puede_editar(req.user))

    def get_puede_borrar(self, ev):
        req = self.context.get("request")
        return bool(req and ev.puede_borrar(req.user))

    def validate_jugador(self, jugador):
        if self.instance and self.instance.jugador_id != jugador.id:
            raise serializers.ValidationError("Una evaluación no se cambia de jugador.")
        return jugador

    def validate_puntuaciones(self, valor):
        if not isinstance(valor, dict):
            raise serializers.ValidationError("Formato no válido.")
        if self.instance is not None:
            maximo = self.instance.escala
        else:
            jugador = self.initial_data.get("jugador") if hasattr(self, "initial_data") else None
            j = Jugador.objects.select_related("escuela").filter(pk=jugador).first() if jugador else None
            maximo = catalogo.escala_de(j) if j else catalogo.ESCALA_TARDES
        for clave, nota in valor.items():
            if clave not in catalogo.CRITERIOS_FISICO:
                raise serializers.ValidationError(f"Criterio desconocido: {clave}.")
            if not isinstance(nota, int) or isinstance(nota, bool) or not 1 <= nota <= maximo:
                raise serializers.ValidationError(f"{clave}: la nota va del 1 al {maximo}.")
        return valor

    def validate_textos(self, valor):
        claves = {k for k, _ in catalogo.TEXTOS_FISICO}
        if not isinstance(valor, dict) or any(k not in claves or not isinstance(v, str) for k, v in valor.items()):
            raise serializers.ValidationError("Formato no válido.")
        return {k: v.strip() for k, v in valor.items()}

    def update(self, instance, data):
        # Cada paso manda solo lo suyo: se mezcla con lo que ya había.
        if "puntuaciones" in data:
            data["puntuaciones"] = {**instance.puntuaciones, **data["puntuaciones"]}
        if "textos" in data:
            data["textos"] = {**instance.textos, **data["textos"]}
        return super().update(instance, data)


def _parte(ev, total):
    if ev is None:
        return None
    hechos = len([k for k in ev.puntuaciones if k in total])
    return {"id": ev.id, "estado": ev.estado, "estado_display": ev.get_estado_display(),
            "evaluador": ev.nombre_evaluador, "puntuados": hechos, "total": len(total),
            "terminada_en": ev.terminada_en, "formato": ev.formato}


class InformeSerializer(serializers.ModelSerializer):
    jugador_nombre = serializers.CharField(source="jugador.nombre", read_only=True)
    estado_display = serializers.CharField(source="get_estado_display", read_only=True)
    tenis = serializers.SerializerMethodField()
    fisica = serializers.SerializerMethodField()
    idioma = serializers.SerializerMethodField()
    devuelto_por_nombre = serializers.SerializerMethodField()
    validado_por_nombre = serializers.SerializerMethodField()
    email_familia = serializers.CharField(source="jugador.email", read_only=True)
    # A los padres, al jugador o a los dos: se elige en su ficha (18/12/2026).
    informes_a = serializers.CharField(source="jugador.informes_a", read_only=True)
    destinatarios_propuestos = serializers.SerializerMethodField()
    # A quién saldrá: los del informe o, si no tiene, los de la ficha (14/12/2026).
    para_familia = serializers.SerializerMethodField()
    edad = serializers.IntegerField(source="jugador.edad", read_only=True)
    tiene_foto = serializers.SerializerMethodField()
    puede_validar = serializers.SerializerMethodField()
    puede_enviar = serializers.SerializerMethodField()
    enviado_por_nombre = serializers.SerializerMethodField()
    circuito = serializers.CharField(read_only=True)
    # Se valida y se envía con el tenis; la física se suma si está (03/12/2026: también tardes).
    fisica_opcional = serializers.BooleanField(read_only=True)
    # Hace la física por su cuenta (18/12/2026): no se espera a nadie.
    fisico_externo = serializers.SerializerMethodField()
    correo_activo = serializers.SerializerMethodField()
    responder_a = serializers.SerializerMethodField()
    sin_correo_head_coach = serializers.SerializerMethodField()
    envio_programado_por_nombre = serializers.SerializerMethodField()
    reunion = serializers.SerializerMethodField()
    falta_reunion = serializers.BooleanField(read_only=True)
    # A quién le llega además por WhatsApp y cómo ha ido (15/12/2026).
    whatsapp = serializers.SerializerMethodField()

    class Meta:
        model = Informe
        fields = ["id", "jugador", "jugador_nombre", "edad", "estado", "estado_display", "version", "completo",
                  "circuito", "fisica_opcional", "fisico_externo", "tenis", "fisica", "idioma", "devuelto_partes", "nota_devolucion", "devuelto_por_nombre",
                  "devuelto_en", "validado_por_nombre", "validado_en", "destinatarios", "email_familia", "informes_a",
                  "destinatarios_propuestos", "para_familia", "drive_url", "drive_url_es", "drive_carpeta", "tiene_foto", "puede_validar",
                  "puede_enviar", "enviado_en", "enviado_por_nombre", "enviado_canal", "envio_error", "correo_activo",
                  "responder_a", "sin_correo_head_coach", "envio_programado", "envio_programado_por_nombre",
                  "reunion", "falta_reunion", "enviado_sin_reunion", "whatsapp", "creado", "actualizado"]

    def get_whatsapp(self, inf):
        from whatsapp.models import Ajustes
        from whatsapp.servicio import a_moviles, no_sale_por_whatsapp, resumen

        if "wa_ajustes" not in self.context:
            self.context["wa_ajustes"] = Ajustes.actuales()  # una vez por petición
        ajustes = self.context["wa_ajustes"]
        puede = self.get_puede_enviar(inf)
        # El móvil de la familia solo lo ve quien se lo puede enviar.
        w = resumen(inf.mensajes_whatsapp.all(), a_moviles(inf.jugador, "INFORME"),
                    con_telefono=puede, encendido=ajustes.envia_informes)
        # «Enviar por WhatsApp» (21/12/2026): si se puede y, si no, por qué.
        w["no_sale"] = (no_sale_por_whatsapp(inf.jugador, "INFORME", ajustes)
                        if puede and inf.estado == Informe.Estado.VALIDADO else None)
        return w

    def get_fisico_externo(self, inf):
        if "externos" not in self.context:
            from . import informes
            self.context["externos"] = informes.externos()  # una vez por petición
        return inf.jugador_id in self.context["externos"]

    def get_reunion(self, inf):
        """La reunión con el jugador (02/12/2026); None en los que no la llevan."""
        from . import informes
        req = self.context.get("request")
        return informes.datos_reunion(inf, req.user if req else None)

    def get_puede_enviar(self, inf):
        from .informes import puede_enviar
        req = self.context.get("request")
        return bool(req and puede_enviar(req.user, inf))

    def get_enviado_por_nombre(self, inf):
        return self._nombre(inf.enviado_por)

    def get_responder_a(self, inf):
        """Adónde llegan las respuestas de la familia (gestion@ y su head coach)."""
        from . import informes
        return informes.responder_a(inf)

    def get_sin_correo_head_coach(self, inf):
        """Head coaches sin correo en Personas y funciones: no recibirán las respuestas."""
        from . import informes
        return [self._nombre(u) for u in informes.head_coaches(inf) if not u.email]

    def get_envio_programado_por_nombre(self, inf):
        return self._nombre(inf.envio_programado_por)

    def get_correo_activo(self, inf):
        from . import informes
        return informes.correo_configurado()

    def get_tenis(self, inf):
        return _parte(inf.tenis, catalogo.CRITERIOS)

    def get_fisica(self, inf):
        return _parte(inf.fisica, catalogo.CRITERIOS_FISICO)

    def get_idioma(self, inf):
        """El del PDF para la familia; en la app todo va en español."""
        from . import informes

        return informes.idioma_familia(inf.jugador)

    def get_destinatarios_propuestos(self, inf):
        from . import informes

        return informes.destinatarios_propuestos(inf.jugador)

    def get_para_familia(self, inf):
        from . import informes

        return informes.para_familia(inf)

    def _nombre(self, u):
        return (u.get_full_name() or u.username) if u else None

    def get_devuelto_por_nombre(self, inf):
        return self._nombre(inf.devuelto_por)

    def get_validado_por_nombre(self, inf):
        return self._nombre(inf.validado_por)

    def get_tiene_foto(self, inf):
        return FotoJugador.objects.filter(jugador_id=inf.jugador_id).exists()

    def get_puede_validar(self, inf):
        """Este informe en concreto: los de Alto rendimiento, solo dirección."""
        from .informes import puede_validar

        req = self.context.get("request")
        return bool(req and puede_validar(req.user, inf))


class JugadorTardesSerializer(serializers.ModelSerializer):
    """Ficha de un jugador de Competición de tardes tal como la lleva el
    coordinador (02/11/2026): datos básicos, familia e idioma del informe."""
    idioma = serializers.ChoiceField(choices=DatosInforme.Idioma.choices, required=False)
    quien_1 = serializers.CharField(required=False, allow_blank=True, max_length=40)
    email_2 = serializers.EmailField(required=False, allow_blank=True)
    quien_2 = serializers.CharField(required=False, allow_blank=True, max_length=40)
    evaluador = serializers.SerializerMethodField()

    CAMPOS_DATOS = ("idioma", "quien_1", "email_2", "quien_2")

    class Meta:
        model = Jugador
        fields = ["id", "nombre", "sexo", "fecha_nacimiento", "edad", "fecha_alta", "fecha_baja",
                  "fecha_vuelta", "email",
                  "quien_1", "email_2", "quien_2", "telefono", "telefono_2", "email_jugador", "telefono_jugador",
                  "informes_a", "calendarios_a", "idioma", "evaluador"]
        read_only_fields = ["edad", "fecha_baja", "fecha_vuelta"]

    def to_representation(self, j):
        data = super().to_representation(j)
        datos = getattr(j, "datos_informe", None)
        for k in self.CAMPOS_DATOS:
            data[k] = getattr(datos, k) if datos else ("ES" if k == "idioma" else "")
        return data

    def get_evaluador(self, j):
        a = getattr(j, "asignacion_informe", None)
        if a is None:
            return None
        u = a.evaluador
        ent = getattr(u, "entrenador", None)
        return {"id": u.id, "nombre": ent.nombre if ent else (u.get_full_name() or u.username)}

    def validate_nombre(self, valor):
        valor = valor.strip()
        if not valor:
            raise serializers.ValidationError("Pon el nombre del jugador.")
        return valor

    def _guardar_datos(self, j, datos):
        if not datos:
            return
        j.datos_informe, _ = DatosInforme.objects.update_or_create(jugador=j, defaults=datos)

    def create(self, validated):
        datos = {k: validated.pop(k) for k in self.CAMPOS_DATOS if k in validated}
        escuela = Escuela.objects.filter(solo_informes=True).order_by("id").first()
        j = Jugador.objects.create(escuela=escuela, activo=False, **validated)
        self._guardar_datos(j, datos)
        return j

    def update(self, j, validated):
        datos = {k: validated.pop(k) for k in self.CAMPOS_DATOS if k in validated}
        antes = (j.email, getattr(getattr(j, "datos_informe", None), "email_2", ""), j.email_jugador, j.informes_a)
        j = super().update(j, validated)
        self._guardar_datos(j, datos)
        if (j.email, datos.get("email_2", antes[1]), j.email_jugador, j.informes_a) != antes:
            # Los informes aprobados y sin enviar van a los correos nuevos (14/12/2026).
            from . import informes
            informes.ficha_a_informes(j)
        return j
