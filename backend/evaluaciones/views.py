from datetime import timedelta

from django.conf import settings
from django.db.models import Q
from django.http import HttpResponse
from django.utils.dateparse import parse_datetime
from django.utils.http import content_disposition_header
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from academy.models import Jugador
from academy.permissions import (
    coordina_fisico, coordina_informes, envia_informes, es_coach, es_coordinador_tardes, es_direccion,
    evalua_fisico, evalua_tenis_solo_informes, valida_alto_rendimiento, valida_informes, ve_informes, ve_tardes,
)
from academy.scope import jugadores_alto_rendimiento, jugadores_que_evalua

from . import anteriores, catalogo, drive, fichero, ia, informes, pdf, traduccion
from .models import (
    AsignacionFisica, AsignacionInforme, DatosInforme, Evaluacion, EvaluacionFisica, FotoJugador, Formato, Informe,
    MiembroTardes,
)
from .serializers import EvaluacionFisicaSerializer, EvaluacionSerializer, InformeSerializer, JugadorTardesSerializer


def _sin_duplicar(jugador, campo):
    """Un jugador de Competición de tardes tiene una sola evaluación de cada
    parte por informe: si ya hay una en marcha, se sigue con esa."""
    existente = informes.parte_existente(jugador, campo)
    if existente is not None:
        que = "de tenis" if campo == "tenis" else "física"
        raise ValidationError({"detail": f"Ya hay una evaluación {que} de este jugador en el informe en "
                                         f"curso: sigue con esa.", "existente": existente.pk})


# --- Informe de texto (03/12/2026) -----------------------------------------

# Lo pasado a limpio puede tener títulos y alguna palabra más, pero si crece
# mucho más que lo que escribió el evaluador, algo se ha añadido.
CRECE_TEXTO = 1.2
CRECE_TEXTO_MARGEN = 15


def _cambiar_formato(ev, formato):
    """Notas o texto, a elegir en el grupo amarillo mientras está a medias
    (22/12/2026). Lo escrito en el otro formato se conserva, por si se vuelve,
    pero el informe solo lleva lo del elegido."""
    if formato not in Formato.values:
        raise ValidationError({"formato": "Elige notas o texto."})
    if ev.estado != "BORRADOR":
        raise ValidationError({"formato": "La evaluación ya está terminada: el tipo de informe se elige antes de terminarla."})
    if not catalogo.elige_formato(ev):
        raise ValidationError({"formato": "En el grupo de este jugador el informe es de notas."})
    ev.formato = formato
    ev.save(update_fields=["formato", "actualizada"])


def _formatear(ev, texto, parte, idioma):
    """Guarda `texto` como lo que escribió el evaluador y lo pasa a limpio en
    apartados. Devuelve el aviso, si lo hay: Claude no está (queda tal cual) o
    el resultado es bastante más largo que el original."""
    if ev.formato != Formato.TEXTO:
        raise ValidationError({"detail": "Esta evaluación es de notas, no de texto."})
    texto = str(texto or "").strip()
    if not texto:
        raise ValidationError({"texto_original": "Escribe primero tu valoración."})
    if len(texto) > 20000:
        raise ValidationError({"texto_original": "El texto es demasiado largo."})
    aviso = None
    try:
        secciones = ia.formatear(texto, parte, idioma)
        antes, despues = ia.palabras(texto), ia.palabras_secciones(secciones)
        if despues > antes * CRECE_TEXTO + CRECE_TEXTO_MARGEN:
            aviso = (f"El texto pasado a limpio ha salido bastante más largo que el tuyo ({despues} palabras "
                     f"frente a {antes}): revisa que no diga nada que no hayas dicho.")
    except ia.IANoDisponible as e:
        motivo = str(e).replace(" Se guarda el texto tal cual.", "")
        secciones, aviso = ia.sin_formato(texto), f"{motivo} Queda tal como lo escribiste: retócalo si hace falta."
    ev.texto_original, ev.texto, ev.texto_base = texto, secciones, texto
    ev.save(update_fields=["texto_original", "texto", "texto_base", "actualizada"])
    return aviso


def _listo_texto(ev):
    """Antes de terminar un informe de texto: hay texto, está pasado a limpio y
    lo pasado a limpio sale del texto de ahora."""
    if not ev.texto_original.strip():
        raise ValidationError({"texto_original": "Escribe tu valoración."})
    if not any((a.get("texto") or "").strip() for a in ev.texto or []):
        raise ValidationError({"texto": "Pásala a limpio y revísala antes de terminar."})
    if ev.texto_base != ev.texto_original:
        raise ValidationError({"texto": "Has cambiado tu texto después de pasarlo a limpio: vuelve a pasarlo "
                                        "a limpio antes de terminar."})


def _nombre_evaluador(user):
    ent = getattr(user, "entrenador", None)
    if ent is not None:
        return ent.nombre
    return user.get_full_name() or user.username


class EvaluacionViewSet(viewsets.ModelViewSet):
    """Informes de rendimiento (la parte de tenis).

    Alto rendimiento (12/11/2026): el entrenador evalúa a su grupo y el head
    coach a todo su color (`academy.scope.jugadores_que_evalua`), sin reparto.
    Cada uno ve las de esos jugadores (también de alumnos ya de baja, para no
    perder el historial) y las que ha hecho él. Competición de tardes, su
    equipo. La cambia quien la hizo o quien valida ese informe.
    Filtros: `?jugador=`, `?estado=`.
    """

    serializer_class = EvaluacionSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None

    def _jugadores(self):
        """A quién puede evaluar de tenis: en Alto rendimiento, su grupo (el
        head coach, su color; dirección, todos) y, si es del equipo de
        Competición de tardes o valida, también los alumnos de las escuelas
        «solo informes» (que están inactivos)."""
        user = self.request.user
        filtro = Q(pk__in=jugadores_que_evalua(user).values("pk"))
        if evalua_tenis_solo_informes(user):
            filtro |= Q(pk__in=jugadores_evaluables_fisico().values("pk"))
        # Invitados (01/12/2026): el entrenador que le asigna dirección.
        filtro |= Q(pk__in=informes.invitados_tenis_de(user).values("pk"))
        return Jugador.objects.filter(filtro)

    def get_queryset(self):
        user = self.request.user
        if es_direccion(user):
            filtro = Q()
        else:
            filtro = Q(jugador__in=jugadores_que_evalua(user, base=Jugador.objects.all())) | Q(evaluador=user)
            if evalua_tenis_solo_informes(user):
                filtro |= Q(jugador__escuela__solo_informes=True)
            # Quien valida los de tardes abre cualquier evaluación de su informe.
            if valida_informes(user):
                filtro |= Q(informe__isnull=False, jugador__escuela__solo_informes=True)
            # Invitados: su entrenador y el head coach que valida su informe.
            filtro |= Q(jugador__in=informes.invitados_tenis_de(user))
            filtro |= Q(jugador__in=informes.invitados_que_valida(user))
        qs = Evaluacion.objects.filter(filtro).select_related("jugador__escuela", "informe").distinct()
        p = self.request.query_params
        if p.get("jugador"):
            qs = qs.filter(jugador_id=p["jugador"])
        if p.get("estado"):
            qs = qs.filter(estado=p["estado"])
        return qs

    def perform_create(self, serializer):
        user = self.request.user
        jugador = serializer.validated_data["jugador"]
        if not self._jugadores().filter(pk=jugador.pk).exists():
            raise PermissionDenied("Ese jugador no está entre los tuyos.")
        _sin_duplicar(jugador, "tenis")
        ev = serializer.save(evaluador=user, nombre_evaluador=_nombre_evaluador(user),
                             escala=catalogo.escala_de(jugador), formato=catalogo.formato_de(jugador))
        informes.vincular(ev)

    @action(detail=False)
    def jugadores(self, request):
        """Los jugadores que puede evaluar de tenis, con su escuela y la fecha
        de su última evaluación de tenis."""
        ultimas = dict(Evaluacion.objects.order_by("fecha").values_list("jugador_id", "fecha"))
        invitados = set(informes.jugadores_invitados().values_list("pk", flat=True))
        return Response([{
            "id": j.id, "nombre": j.nombre,
            "escuela": j.escuela.nombre if j.escuela_id else "",
            "solo_informes": bool(j.escuela_id and j.escuela.solo_informes),
            "invitado": j.id in invitados,
            "ultima": str(ultimas[j.id]) if j.id in ultimas else None,
        } for j in self._jugadores().select_related("escuela").order_by("nombre")])

    @action(detail=False)
    def anterior(self, request):
        """`?jugador=`: lo que se evaluó de tenis de ese jugador antes de «empezar
        de cero» (19/11/2026), para consultarlo al rehacer: notas, comentarios,
        fortalezas y mejoras. Solo lo ve quien puede evaluarlo ahora."""
        try:
            jugador_id = int(request.query_params.get("jugador"))
        except (TypeError, ValueError):
            raise ValidationError({"jugador": "Falta el jugador."})
        if not self._jugadores().filter(pk=jugador_id).exists():
            raise PermissionDenied("Ese jugador no está entre los tuyos.")
        return Response({"anterior": anteriores.tenis(jugador_id)})

    def _editable(self, ev):
        if not ev.puede_editar(self.request.user):
            if ev._informe_cerrado():
                raise PermissionDenied("El informe ya está aprobado: para corregirlo, primero se reabre en Informes.")
            raise PermissionDenied("La cambian quien la hizo, quien coordina y quien valida.")
        return ev

    def perform_update(self, serializer):
        self._editable(serializer.instance)
        serializer.save()

    def perform_destroy(self, instance):
        if not instance.puede_borrar(self.request.user):
            raise PermissionDenied("La borran quien la hizo y quien coordina; un informe aprobado no se borra.")
        inf = getattr(instance, "informe", None)
        instance.delete()
        informes.tras_borrar_parte(inf)

    @action(detail=False)
    def catalogo(self, request):
        return Response({"bloques": catalogo.para_api(), "ia": bool(settings.ANTHROPIC_API_KEY),
                         "drive": drive.configurado()})

    def _pulir(self, ev, bloque, texto):
        """Guarda el comentario de `bloque` pulido por Claude. Devuelve el aviso si
        no se pudo pulir (entonces se queda el texto del entrenador tal cual)."""
        if catalogo.es_nada(texto):
            ev.comentarios[bloque] = {"original": texto.strip(), "pulido": "", "idioma": ev.idioma}
            return None
        habilidad = catalogo.POR_CLAVE[bloque]["habilidad"] if bloque in catalogo.POR_CLAVE \
            else "los resultados recientes en torneos"
        aviso = None
        try:
            pulido = ia.pulir(texto, ev.idioma, habilidad)
        except ia.IANoDisponible as e:
            pulido, aviso = fichero.limpiar(texto), str(e)
        ev.comentarios[bloque] = {"original": texto.strip(), "pulido": pulido,
                                  "idioma": ev.idioma if aviso is None else ""}
        return aviso

    @action(detail=True, methods=["post"])
    def pulir(self, request, pk=None):
        """`{bloque, texto}` → guarda el comentario del bloque ya redactado."""
        ev = self._editable(self.get_object())
        bloque = request.data.get("bloque")
        if bloque not in catalogo.POR_CLAVE and bloque != catalogo.COMPETICION:
            raise ValidationError({"bloque": "Bloque desconocido."})
        aviso = self._pulir(ev, bloque, str(request.data.get("texto") or ""))
        ev.save(update_fields=["comentarios", "actualizada"])
        return Response({"comentario": ev.comentarios[bloque], "aviso": aviso})

    @action(detail=True, methods=["post"])
    def formato(self, request, pk=None):
        """`{formato: NOTAS | TEXTO}`: el grupo amarillo elige cómo evalúa."""
        ev = self._editable(self.get_object())
        _cambiar_formato(ev, request.data.get("formato"))
        return Response(self.get_serializer(ev).data)

    @action(detail=True, methods=["post"])
    def formatear(self, request, pk=None):
        """Informe de texto: `{texto}` → lo guarda y lo pasa a limpio en apartados."""
        ev = self._editable(self.get_object())
        aviso = _formatear(ev, request.data.get("texto"), "tenis", ev.idioma)
        return Response({**self.get_serializer(ev).data, "aviso": aviso})

    @action(detail=True, methods=["post"])
    def terminar(self, request, pk=None):
        """Comprueba que estén las 34 notas, pasa los comentarios al idioma del
        informe si hace falta y pasa a limpio las fortalezas y mejoras que ha
        escrito el entrenador (`fortalezas_original`, `mejoras_original`;
        desde el 02/11/2026 ya no las propone Claude). Un informe de texto
        solo necesita el texto pasado a limpio."""
        ev = self._editable(self.get_object())
        if ev.formato == Formato.TEXTO:
            _listo_texto(ev)
            ev.estado = Evaluacion.Estado.TERMINADA
            ev.terminada_en = ev.terminada_en or timezone.now()
            ev.save()
            informes.parte_terminada(ev)
            return Response({**self.get_serializer(ev).data, "avisos": []})
        faltan = [b["titulo"] for b in catalogo.BLOQUES
                  if any(k not in ev.puntuaciones for k, _, _ in b["criterios"])]
        if faltan:
            raise ValidationError({"puntuaciones": f"Faltan notas en: {', '.join(faltan)}."})
        cambian = False
        for campo in ("fortalezas_original", "mejoras_original"):
            if campo in request.data:
                frases = request.data.get(campo)
                if not isinstance(frases, list) or len(frases) > 3 or not all(isinstance(f, str) for f in frases):
                    raise ValidationError({campo: "Van hasta tres frases."})
                frases = [f.strip() for f in frases if f.strip()]
                cambian = cambian or frases != getattr(ev, campo)
                setattr(ev, campo, frases)
        if not ev.fortalezas_original or not ev.mejoras_original:
            raise ValidationError({"detail": "Escribe al menos una fortaleza y un área de mejora."})
        avisos = []
        # Un comentario pulido en otro idioma (se cambió el idioma después) se vuelve a pasar.
        for bloque, com in list(ev.comentarios.items()):
            if com.get("pulido") and com.get("idioma") and com["idioma"] != ev.idioma:
                aviso = self._pulir(ev, bloque, com.get("original") or com["pulido"])
                if aviso:
                    avisos.append(aviso)
        if cambian or not (ev.fortalezas and ev.mejoras):
            try:
                ev.fortalezas, ev.mejoras = ia.pulir_frases(ev.fortalezas_original, ev.mejoras_original, ev.idioma)
            except ia.IANoDisponible as e:
                ev.fortalezas, ev.mejoras = list(ev.fortalezas_original), list(ev.mejoras_original)
                avisos.append(f"{e} Quedan tal como las escribiste.")
        ev.estado = Evaluacion.Estado.TERMINADA
        ev.terminada_en = ev.terminada_en or timezone.now()
        ev.save()
        informes.parte_terminada(ev)
        datos = self.get_serializer(ev).data
        return Response({**datos, "avisos": list(dict.fromkeys(avisos))})

    @action(detail=True, methods=["post"])
    def drive(self, request, pk=None):
        """Guarda (o reescribe) el informe terminado en la carpeta del jugador en Drive."""
        ev = self._editable(self.get_object())
        if ev.estado != Evaluacion.Estado.TERMINADA:
            raise ValidationError({"estado": "Solo se guardan en Drive los informes terminados."})
        if getattr(ev, "informe", None) is not None:
            # Competición de tardes: lo que va a Drive es el informe conjunto
            # (con el resumen ya retocado), cuando tenis y físico están listos.
            informes.parte_terminada(ev)
            return Response({**self.get_serializer(ev).data, "aviso": None})
        aviso = None
        idioma = informes.idioma_familia(ev.jugador, ev.idioma)
        try:
            traduccion.tenis(ev, idioma)
        except ia.IANoDisponible as e:
            idioma, aviso = ev.idioma, f"No se ha podido traducir el PDF ({e}); se guarda sin traducir."
        try:
            ev.drive_file_id, ev.drive_url = drive.subir(ev, idioma)
            ev.save(update_fields=["drive_file_id", "drive_url", "actualizada"])
        except drive.DriveNoDisponible as e:
            aviso = f"{e} El informe está guardado en la app; puedes reintentarlo desde su ficha."
        return Response({**self.get_serializer(ev).data, "aviso": aviso})

    @action(detail=True, url_path="pdf")
    def informe_pdf(self, request, pk=None):
        """El informe maquetado, para descargarlo. Si la evaluación va en un
        informe de Alto rendimiento, el PDF de ese informe (con la foto y la
        evolución): en español hasta que se valida y después en el de la
        familia. Si no, la evaluación sola en el idioma de la familia.
        `?idioma=ES|EN` pide uno de los dos (17/11/2026: si la familia lo
        recibe en inglés, quien lo hace puede tenerlo también en español)."""
        ev = self.get_object()
        inf = getattr(ev, "informe", None)
        pedido = request.query_params.get("idioma")
        pedido = pedido if pedido in ("ES", "EN") else None
        try:
            if inf is not None and inf.circuito in ("alto_rendimiento", "invitado"):
                nombre, contenido = informes.pdf_de(inf, pedido or informes.idioma_pdf(inf))
            else:
                idioma = pedido or informes.idioma_familia(ev.jugador, ev.idioma)
                nombre, contenido = pdf.nombre(ev, idioma), pdf.generar(ev, idioma)
        except ia.IANoDisponible as e:
            raise ValidationError({"detail": f"No se ha podido traducir el PDF: {e}"})
        respuesta = HttpResponse(contenido, content_type="application/pdf")
        respuesta["Content-Disposition"] = content_disposition_header(True, nombre)
        return respuesta

    @action(detail=True, methods=["post"], url_path="idioma-familia")
    def idioma_familia(self, request, pk=None):
        """`{idioma}`: en qué idioma se le manda el PDF a la familia del jugador."""
        ev = self._editable(self.get_object())
        idioma = request.data.get("idioma")
        if idioma not in DatosInforme.Idioma.values:
            raise ValidationError({"detail": "Elige español o inglés."})
        DatosInforme.objects.update_or_create(jugador=ev.jugador, defaults={"idioma": idioma})
        ev.jugador.refresh_from_db()
        return Response(self.get_serializer(ev).data)

    @action(detail=True)
    def fichero(self, request, pk=None):
        """El `.txt` `clave=valor` del informe, para descargarlo."""
        ev = self.get_object()
        return Response({"nombre": fichero.nombre(ev), "contenido": fichero.contenido(ev)})


def jugadores_evaluables_fisico():
    """Los alumnos de las escuelas «solo informes» (hoy, Competición de tardes)."""
    from django.db.models import Q

    hoy = timezone.localdate()
    return (Jugador.objects.filter(escuela__solo_informes=True)
            .filter(Q(fecha_baja__isnull=True) | Q(fecha_baja__gte=hoy))
            .select_related("escuela").order_by("nombre"))


def _jugadores_ar_de(user, hoy):
    """Los de Alto rendimiento que salen en Informes › Jugadores (10/12/2026):
    los activos y sin baja, como en los recordatorios; a dirección y a quien
    envía, todos; al head coach, los de su color."""
    base = jugadores_alto_rendimiento() if (es_direccion(user) or envia_informes(user)) else jugadores_que_evalua(user)
    return (Jugador.objects.filter(pk__in=base.values("pk"))
            .filter(Q(fecha_baja__isnull=True) | Q(fecha_baja__gte=hoy))
            .select_related("escuela", "entrenador_responsable").prefetch_related("cogestores")
            .order_by("nombre"))


def _resumen_informes(user, hoy):
    """Resumen de informes para dirección (14/12/2026): cada jugador de Alto
    rendimiento y de Competición de tardes en una fila, con lo que lleva hecho
    (tenis, física, validación, reunión, correo a la familia).

    Qué informe cuenta: el último validado mientras el jugador está al día
    (menos de 75 días); si ya le toca el siguiente y hay uno abierto, el
    abierto. Un informe abierto de más (p. ej. una física repetida) se enseña
    aparte en `otro`. Al final, `fuera`: informes sin enviar de jugadores que
    ya no están en ninguna de las dos listas (bajas, cambios de escuela)."""
    ar = list(_jugadores_ar_de(user, hoy))  # dirección: todos
    tardes = list(jugadores_evaluables_fisico().prefetch_related("cogestores"))
    ids = [j.id for j in ar + tardes]
    por_jugador = {}
    for inf in (Informe.objects.filter(jugador__in=ids)
                .select_related("tenis", "fisica", "validado_por", "jugador__datos_informe")
                .order_by("-creado")):
        por_jugador.setdefault(inf.jugador_id, []).append(inf)
    asignados = {a.jugador_id: a.evaluador for a in AsignacionInforme.objects.select_related("evaluador__entrenador")}
    externos = informes.externos()

    def parte(ev, terminada):
        if ev is None:
            return None
        return "hecho" if ev.estado == terminada else "a_medias"

    def fila(j, previsto):
        lista = por_jugador.get(j.id, [])
        validados = sorted((i for i in lista if i.estado == Informe.Estado.VALIDADO and i.validado_en),
                           key=lambda i: i.validado_en, reverse=True)
        val = validados[0] if validados else None
        abierto = next((i for i in lista if i.estado != Informe.Estado.VALIDADO), None)
        if val is None:
            alta = j.fecha_alta
            ciclo = "nuevo" if alta and hoy < alta + timedelta(days=informes.PRIMERA_TRAS_ALTA) else "primera"
        else:
            dias = (hoy - timezone.localtime(val.validado_en).date()).days
            ciclo = ("al_dia" if dias < informes.CICLO_PRONTO
                     else "pronto" if dias < informes.CICLO_VENCIDO else "vencido")
        if val is not None and (abierto is None or ciclo == "al_dia"):
            inf, otro = val, abierto
        else:
            inf, otro = abierto, None
        hecho = inf.tenis.nombre_evaluador if inf is not None and inf.tenis_id else ""
        out = {
            "id": j.id, "nombre": j.nombre, "ciclo": ciclo,
            "entrenador": hecho or previsto or None,
            "previsto": previsto or None,
            "externo": j.id in externos,  # hace la física por su cuenta
            "informe": None, "estado": None, "tenis": None, "fisica": None,
            "validado_en": None, "validado_por": None, "reunion": None,
            "enviado_en": None, "envio_programado": None, "sin_email": False, "lista": False,
            "otro": None if otro is None else {
                "id": otro.id, "creado": str(timezone.localtime(otro.creado).date()),
                "tenis": parte(otro.tenis, Evaluacion.Estado.TERMINADA),
                "fisica": parte(otro.fisica, EvaluacionFisica.Estado.TERMINADA),
            },
        }
        if inf is None:
            return out
        out.update({
            "informe": inf.id, "estado": inf.estado,
            "tenis": parte(inf.tenis, Evaluacion.Estado.TERMINADA),
            "fisica": parte(inf.fisica, EvaluacionFisica.Estado.TERMINADA),
        })
        if inf.estado != Informe.Estado.VALIDADO:
            return out
        local = lambda dt: timezone.localtime(dt).isoformat() if dt else None  # noqa: E731
        # Como Informe.reunion_necesaria, sin volver a mirar el circuito
        # (estas dos listas nunca son de invitados).
        necesaria = not (inf.enviado_en and not inf.enviado_sin_reunion and not inf.reunion_hecha_en)
        if not necesaria:
            reunion = {"estado": "no_hace_falta", "fecha": None}
        elif inf.reunion_hecha_en:
            reunion = {"estado": "hecha", "fecha": local(inf.reunion_hecha_en)}
        elif inf.reunion_prevista:
            reunion = {"estado": "prevista", "fecha": local(inf.reunion_prevista)}
        else:
            reunion = {"estado": "sin_fecha", "fecha": None}
        sin_enviar = inf.enviado_en is None
        out.update({
            "validado_en": local(inf.validado_en),
            "validado_por": _nombre_evaluador(inf.validado_por) if inf.validado_por_id else None,
            "reunion": reunion,
            "enviado_en": local(inf.enviado_en),
            "envio_programado": local(inf.envio_programado) if sin_enviar else None,
            "sin_email": sin_enviar and not informes.para_familia(inf),
            "lista": (sin_enviar and not inf.envio_programado and bool(informes.para_familia(inf))
                      and reunion["estado"] in ("hecha", "no_hace_falta")),
        })
        return out

    def gestores(j):
        nombres = [e.nombre for e in [j.entrenador_responsable, *j.cogestores.all()] if e is not None]
        return " y ".join(dict.fromkeys(nombres))

    filas_ar = [fila(j, gestores(j)) for j in ar]
    filas_tardes = [fila(j, _nombre_evaluador(asignados[j.id]) if j.id in asignados else "") for j in tardes]

    fuera = []
    for inf in (Informe.objects.exclude(jugador__in=ids).filter(enviado_en__isnull=True)
                .select_related("jugador__escuela", "tenis", "fisica").order_by("jugador__nombre", "-creado")):
        circuito = informes.circuito_de(inf.jugador)
        if circuito == "invitado":
            continue
        fuera.append({
            "id": inf.id, "jugador": inf.jugador.nombre, "circuito": circuito, "estado": inf.estado,
            "tenis": parte(inf.tenis, Evaluacion.Estado.TERMINADA),
            "fisica": parte(inf.fisica, EvaluacionFisica.Estado.TERMINADA),
            "validado_en": str(timezone.localtime(inf.validado_en).date()) if inf.validado_en else None,
            "reunion_hecha": bool(inf.reunion_hecha_en),
        })
    return {
        "fecha": str(hoy),
        "circuitos": [
            {"clave": "alto_rendimiento", "nombre": "Alto rendimiento", "jugadores": filas_ar},
            {"clave": "tardes", "nombre": "Competición de tardes", "jugadores": filas_tardes},
        ],
        "fuera": fuera,
    }


def jugadores_con_fisico():
    """A quién se le puede hacer la parte física (17/11/2026): los de
    Competición de tardes (en su informe conjunto, obligatoria) y, ahora
    también, los de Alto rendimiento (se suma a su informe de tenis, opcional)."""
    return (Jugador.objects.filter(Q(pk__in=jugadores_evaluables_fisico().values("pk"))
                                   | Q(pk__in=jugadores_alto_rendimiento().values("pk")))
            .select_related("escuela").order_by("nombre"))


class EvaluacionFisicaViewSet(viewsets.ModelViewSet):
    """Parte física de los informes, de Competición de tardes y de Alto
    rendimiento. Solo para el preparador físico y gestión deportiva (dirección
    y Dani Gimeno); ven todas, y cambia o borra cada una quien la hizo o
    gestión deportiva. Filtro: `?jugador=`."""

    serializer_class = EvaluacionFisicaSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not evalua_fisico(request.user):
            raise PermissionDenied("La parte física es del preparador físico y de gestión deportiva.")

    def get_queryset(self):
        qs = EvaluacionFisica.objects.select_related("jugador")
        if self.request.query_params.get("jugador"):
            qs = qs.filter(jugador_id=self.request.query_params["jugador"])
        return qs

    def _jugadores(self):
        """A quién se le puede hacer la física: tardes, Alto rendimiento y,
        desde el 01/12/2026, los invitados que dirección te ha asignado."""
        return Jugador.objects.filter(Q(pk__in=jugadores_con_fisico().values("pk"))
                                      | Q(pk__in=informes.invitados_fisica_de(self.request.user).values("pk")))

    def perform_create(self, serializer):
        jugador = serializer.validated_data["jugador"]
        if not self._jugadores().filter(pk=jugador.pk).exists():
            if informes.circuito_de(jugador) == "invitado":
                raise PermissionDenied("La física de este invitado la hace el preparador que ha elegido dirección.")
            raise PermissionDenied("A ese jugador no se le hace la parte física (solo Competición de tardes y Alto rendimiento).")
        _sin_duplicar(jugador, "fisica")
        ev = serializer.save(evaluador=self.request.user, nombre_evaluador=_nombre_evaluador(self.request.user),
                             escala=catalogo.escala_de(jugador), formato=catalogo.formato_de(jugador))
        informes.vincular(ev)

    def _editable(self, ev):
        if not ev.puede_editar(self.request.user):
            if ev._informe_cerrado():
                raise PermissionDenied("El informe ya está aprobado: para corregirlo, primero se reabre en Informes.")
            raise PermissionDenied("La cambian quien la hizo y quien valida.")
        return ev

    def perform_update(self, serializer):
        self._editable(serializer.instance)
        serializer.save()

    def perform_destroy(self, instance):
        if not instance.puede_borrar(self.request.user):
            raise PermissionDenied("La borran quien la hizo y quien coordina; un informe aprobado no se borra.")
        inf = getattr(instance, "informe", None)
        instance.delete()
        informes.tras_borrar_parte(inf, fisica=True)

    @action(detail=False)
    def anterior(self, request):
        """`?jugador=`: la evaluación física de ese jugador de antes de «empezar
        de cero» (19/11/2026), para consultarla al rehacer."""
        try:
            jugador_id = int(request.query_params.get("jugador"))
        except (TypeError, ValueError):
            raise ValidationError({"jugador": "Falta el jugador."})
        if not self._jugadores().filter(pk=jugador_id).exists():
            raise PermissionDenied("A ese jugador no se le hace la parte física.")
        return Response({"anterior": anteriores.fisica(jugador_id)})

    @action(detail=False)
    def catalogo(self, request):
        return Response({**catalogo.fisico_para_api(), "ia": bool(settings.ANTHROPIC_API_KEY)})

    @action(detail=False)
    def jugadores(self, request):
        """Los jugadores a los que se les puede hacer la parte física, con la
        fecha de su última evaluación física."""
        ultimas = {}
        for ev in EvaluacionFisica.objects.order_by("fecha").values("jugador_id", "fecha", "estado"):
            ultimas[ev["jugador_id"]] = ev
        invitados = set(informes.jugadores_invitados().values_list("pk", flat=True))
        # Los que la hacen por su cuenta no se ofrecen (18/12/2026).
        externos = informes.externos()
        return Response([{
            "id": j.id, "nombre": j.nombre, "edad": j.edad, "foto": j.foto_url or "",
            "escuela": j.escuela.nombre if j.escuela_id else "",
            "solo_informes": bool(j.escuela_id and j.escuela.solo_informes),
            "invitado": j.id in invitados,
            "ultima": str(ultimas[j.id]["fecha"]) if j.id in ultimas else None,
        } for j in self._jugadores().select_related("escuela").order_by("nombre") if j.id not in externos])

    @action(detail=False)
    def reparto(self, request):
        """Quién hace la parte física de cada jugador (19/11/2026): los de
        Competición de tardes y Alto rendimiento, cada uno con su preparador
        asignado y su última evaluación física, y entre quiénes se puede elegir
        en cada escuela. Lo ve todo quien hace física; reparte quien coordina."""
        asignados = {a.jugador_id: a.evaluador
                     for a in AsignacionFisica.objects.select_related("evaluador__entrenador")}
        ultimas = {}
        for ev in EvaluacionFisica.objects.order_by("fecha", "id").values("id", "jugador_id", "fecha", "estado"):
            ultimas[ev["jugador_id"]] = ev
        persona = lambda u: {"id": u.id, "nombre": _nombre_evaluador(u)}  # noqa: E731
        externos = informes.externos()
        # Los invitados con preparador asignado (01/12/2026) salen aparte y en
        # solo lectura: los asigna dirección en Informes › Invitados.
        invitados = (informes.jugadores_invitados().filter(asignacion_fisica__isnull=False)
                     .select_related("escuela").order_by("nombre"))
        fila = lambda j, c: {  # noqa: E731
            "id": j.id, "nombre": j.nombre, "edad": j.edad, "circuito": c,
            "evaluador": persona(asignados[j.id]) if j.id in asignados else None,
            "externo": j.id in externos,
            "ultima": None if j.id not in ultimas else {
                "id": ultimas[j.id]["id"], "fecha": str(ultimas[j.id]["fecha"]),
                "estado": ultimas[j.id]["estado"]},
        }
        return Response({
            "jugadores": ([fila(j, informes.circuito_de(j)) for j in jugadores_con_fisico()]
                          + [fila(j, "invitado") for j in invitados]),
            "evaluadores": {c: [persona(u) for u in informes.evaluadores_fisico(c)]
                            for c in ("tardes", "alto_rendimiento", "invitado")},
            "puede_asignar": coordina_fisico(request.user),
            "yo": request.user.id,
        })

    @action(detail=False, methods=["post"])
    def asignar(self, request):
        """`{jugadores: [ids], evaluador: id | null}`: quien coordina la
        preparación física reparte. Cada jugador, a alguien del equipo de
        física de su escuela. Con `externo: true`, la hacen por su cuenta
        (18/12/2026). Devuelve el reparto actualizado."""
        if not coordina_fisico(request.user):
            raise PermissionDenied("Reparte la parte física quien coordina la preparación física.")
        try:
            ids = [int(x) for x in request.data.get("jugadores") or []]
            ev_id = request.data.get("evaluador")
            ev_id = int(ev_id) if ev_id not in (None, "") else None
        except (TypeError, ValueError):
            raise ValidationError({"detail": "Datos no válidos."})
        jugadores = list(jugadores_con_fisico().filter(pk__in=ids))
        if not jugadores:
            raise ValidationError({"detail": "Elige algún jugador de Competición de tardes o de Alto rendimiento."})
        if request.data.get("externo") is True:
            informes.poner_externos(jugadores, request.user)
            return self.reparto(request)
        evaluador = None
        if ev_id is not None:
            for c in {informes.circuito_de(j) for j in jugadores}:
                evaluador = next((u for u in informes.evaluadores_fisico(c) if u.pk == ev_id), None)
                if evaluador is None:
                    escuela = "Competición de tardes" if c == "tardes" else "Alto rendimiento"
                    raise ValidationError({"detail": f"Esa persona no hace la física de {escuela}."})
        informes.asignar_fisico(jugadores, evaluador, request.user)
        return self.reparto(request)

    @action(detail=True, methods=["post"])
    def formato(self, request, pk=None):
        """`{formato: NOTAS | TEXTO}`: el grupo amarillo elige cómo evalúa."""
        ev = self._editable(self.get_object())
        _cambiar_formato(ev, request.data.get("formato"))
        return Response(self.get_serializer(ev).data)

    @action(detail=True, methods=["post"])
    def formatear(self, request, pk=None):
        """Informe de texto: `{texto}` → lo guarda y lo pasa a limpio en apartados
        (la física se escribe en español)."""
        ev = self._editable(self.get_object())
        aviso = _formatear(ev, request.data.get("texto"), "fisica", "ES")
        return Response({**self.get_serializer(ev).data, "aviso": aviso})

    @action(detail=True, methods=["post"])
    def terminar(self, request, pk=None):
        ev = self._editable(self.get_object())
        if ev.formato == Formato.TEXTO:
            _listo_texto(ev)
        else:
            faltan = [b["titulo"] for b in catalogo.BLOQUES_FISICO
                      if any(k not in ev.puntuaciones for k, _, _ in b["criterios"])]
            if faltan:
                raise ValidationError({"puntuaciones": f"Faltan notas en: {', '.join(faltan)}."})
        ev.estado = EvaluacionFisica.Estado.TERMINADA
        ev.terminada_en = ev.terminada_en or timezone.now()
        ev.save(update_fields=["estado", "terminada_en", "actualizada"])
        informes.parte_terminada(ev)
        return Response(self.get_serializer(ev).data)


class InformeViewSet(viewsets.ReadOnlyModelViewSet):
    """Informes de Competición de tardes: tenis + físico en un PDF que valida
    gestión deportiva. Lo ven quienes evalúan esos alumnos y quienes validan.
    Filtros: `?estado=`, `?jugador=`."""

    serializer_class = InformeSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        # La foto la sube también el entrenador de Alto rendimiento, que no
        # entra en Informes: esa acción mira el permiso jugador a jugador. Lo
        # mismo la reunión con el jugador (02/12/2026), que la fija y confirma
        # el entrenador que hizo el tenis.
        if self.action not in ("foto", "reunion") and not ve_informes(request.user):
            raise PermissionDenied("Los informes son de quien evalúa, quien valida y quien los envía.")

    def get_queryset(self):
        """Tardes y, desde el 10/11/2026, Alto rendimiento (decisión 12). Los de
        Alto rendimiento los ven dirección, quien envía, su evaluador y el head
        coach de su color (que los valida, 12/11/2026). Los de tardes, quien
        está en tardes (`ve_tardes`)."""
        u = self.request.user
        qs = Informe.objects.select_related("jugador", "jugador__escuela", "jugador__datos_informe", "tenis",
                                            "fisica", "validado_por", "devuelto_por", "enviado_por"
                                            ).prefetch_related("mensajes_whatsapp", "jugador__contactos_whatsapp")
        if not (es_direccion(u) or envia_informes(u)):
            # Quien hizo la parte física de un informe de Alto rendimiento (Josep)
            # también lo ve, para saber dónde está su parte.
            q = Q(tenis__evaluador=u) | Q(fisica__evaluador=u)
            if ve_tardes(u):
                q |= Q(jugador__escuela__solo_informes=True)
            if es_coach(u):
                q |= Q(jugador__in=jugadores_que_evalua(u, base=Jugador.objects.all()))
                # Invitados (01/12/2026): los que evalúa un entrenador de su bloque.
                q |= Q(jugador__in=informes.invitados_que_valida(u))
            if self.action == "reunion":
                # La reunión la fija también el entrenador que lleva hoy al
                # jugador, aunque no hiciera el tenis (21/12/2026).
                ent = getattr(u, "entrenador", None)
                if ent is not None:
                    q |= Q(jugador__entrenador_responsable=ent) | Q(jugador__cogestores=ent)
            qs = qs.filter(q).distinct()
        p = self.request.query_params
        if p.get("estado"):
            qs = qs.filter(estado=p["estado"])
        if p.get("jugador"):
            qs = qs.filter(jugador_id=p["jugador"])
        return qs

    def _validador(self, inf):
        if not informes.puede_validar(self.request.user, inf):
            if inf.circuito == "invitado":
                raise PermissionDenied("Los informes de invitados los validan dirección y el head coach del "
                                       "entrenador que lo evalúa.")
            if inf.circuito == "alto_rendimiento":
                raise PermissionDenied("Los informes de Alto rendimiento los validan dirección y el head coach de su color.")
            raise PermissionDenied("Validan quienes tienen la función «Valida informes» (Club → Personas y funciones).")
        return inf

    @action(detail=False)
    def panel(self, request):
        """Cada jugador de Competición de tardes con su ciclo y su informe en
        curso y, desde el 10/12/2026, los de Alto rendimiento (`jugadores_ar`):
        así se ve a quién le falta el informe («Por hacer»). Los de Alto
        rendimiento, a dirección y a quien envía, todos; al head coach, los de
        su color."""
        hoy = timezone.localdate()
        u = request.user
        ve_ct = ve_tardes(u)
        ve_ar = es_direccion(u) or envia_informes(u) or es_coach(u)
        tardes = list(jugadores_evaluables_fisico()) if ve_ct else []
        ar = list(_jugadores_ar_de(u, hoy)) if ve_ar else []
        abiertos = {}
        for inf in (Informe.objects.exclude(estado=Informe.Estado.VALIDADO)
                    .filter(jugador__in=[j.id for j in tardes + ar]).select_related("tenis", "fisica")
                    .order_by("creado")):
            abiertos[inf.jugador_id] = inf
        fotos = set(FotoJugador.objects.values_list("jugador_id", flat=True))
        asignados = {a.jugador_id: a.evaluador for a in AsignacionInforme.objects.select_related("evaluador__entrenador")}
        fisicos = {a.jugador_id: a.evaluador for a in AsignacionFisica.objects.select_related("evaluador__entrenador")}
        externos = informes.externos()
        persona = lambda x: {"id": x.id, "nombre": _nombre_evaluador(x)}  # noqa: E731

        def fila(j):
            inf = abiertos.get(j.id)
            c = informes.ciclo(j, hoy)
            ult = informes.ultimo_validado(j)
            return {
                "id": j.id, "nombre": j.nombre, "edad": j.edad, "foto": j.id in fotos,
                "evaluador": persona(asignados[j.id]) if j.id in asignados else None,
                "preparador": persona(fisicos[j.id]) if j.id in fisicos else None,
                "externo": j.id in externos,
                "ciclo": {"estado": c["estado"], "proxima": str(c["proxima"]) if c["proxima"] else None},
                "informe": None if inf is None else {
                    "id": inf.id, "estado": inf.estado,
                    "tenis": {"id": inf.tenis_id, "estado": inf.tenis.estado} if inf.tenis else None,
                    "fisica": {"id": inf.fisica_id, "estado": inf.fisica.estado} if inf.fisica else None,
                    "devuelto_partes": inf.devuelto_partes,
                },
                "ultimo": None if ult is None else {"id": ult.id, "fecha": str(timezone.localtime(ult.validado_en).date())},
            }

        out = [fila(j) for j in tardes]
        # En Alto rendimiento no se reparte el tenis: lo hace quien le gestiona
        # (su columna de Grupos) o el head coach de su color.
        mios = set(jugadores_que_evalua(u).values_list("pk", flat=True)) if ar else set()
        out_ar = []
        for j in ar:
            gestores = [e for e in [j.entrenador_responsable, *j.cogestores.all()] if e is not None]
            out_ar.append({
                **fila(j),
                "evaluador": None if not gestores else {
                    "id": next((e.user_id for e in gestores if e.user_id), None),
                    "ids": [e.user_id for e in gestores if e.user_id],
                    "nombre": " y ".join(dict.fromkeys(e.nombre for e in gestores)),
                },
                "puede_tenis": j.id in mios,
            })
        return Response({"jugadores": out, "ve_tardes": ve_ct, "jugadores_ar": out_ar,
                         # Alto rendimiento y Competición de tardes por separado
                         # (10/12/2026): quién ve la parte de Alto rendimiento y
                         # dónde acaba cada informe validado.
                         "ve_alto_rendimiento": ve_ar,
                         "drive": drive.carpetas(),
                         "puede_validar": valida_informes(request.user) or valida_alto_rendimiento(request.user),
                         # El head coach envía los de Alto rendimiento de su color (25/11/2026).
                         # Y quien coordina tardes, los de tardes (21/12/2026).
                         "puede_enviar": (envia_informes(request.user) or es_coach(request.user)
                                          or es_coordinador_tardes(request.user)),
                         "evalua_tenis": evalua_tenis_solo_informes(request.user),
                         "evalua_fisico": evalua_fisico(request.user),
                         "puede_asignar": coordina_informes(request.user), "yo": request.user.id,
                         "evaluadores": [{"id": u.id, "nombre": _nombre_evaluador(u)}
                                         for u in informes.evaluadores_tenis_por_defecto()],
                         # La física la reparte quien coordina la preparación física (19/11/2026).
                         "puede_asignar_fisico": coordina_fisico(request.user),
                         # Invitados (01/12/2026): dirección elige quién los evalúa.
                         "ve_invitados": es_direccion(request.user),
                         "preparadores": [{"id": u.id, "nombre": _nombre_evaluador(u)}
                                          for u in informes.evaluadores_fisico("tardes")],
                         "preparadores_ar": [persona(x) for x in informes.evaluadores_fisico("alto_rendimiento")]})

    @action(detail=False)
    def resumen(self, request):
        """Resumen de informes por jugador, solo para dirección (14/12/2026):
        Rendimiento › Resumen. Ver `_resumen_informes`."""
        if not es_direccion(request.user):
            raise PermissionDenied("El resumen de informes es de dirección.")
        return Response(_resumen_informes(request.user, timezone.localdate()))

    @action(detail=False, methods=["post"])
    def asignar(self, request):
        """`{jugadores: [ids], evaluador: id | null}`: el coordinador reparte los
        informes de tenis. Devuelve el panel actualizado."""
        if not coordina_informes(request.user):
            raise PermissionDenied("Reparte los jugadores el coordinador de Competición de tardes.")
        try:
            ids = [int(x) for x in request.data.get("jugadores") or []]
            ev_id = request.data.get("evaluador")
            ev_id = int(ev_id) if ev_id not in (None, "") else None
        except (TypeError, ValueError):
            raise ValidationError({"detail": "Datos no válidos."})
        jugadores = list(jugadores_evaluables_fisico().filter(pk__in=ids))
        if not jugadores:
            raise ValidationError({"detail": "Elige algún jugador de Competición de tardes."})
        evaluador = None
        if ev_id is not None:
            evaluador = next((u for u in informes.evaluadores_tenis_por_defecto() if u.pk == ev_id), None)
            if evaluador is None:
                raise ValidationError({"detail": "Ese entrenador no hace informes de Competición de tardes."})
        informes.asignar(jugadores, evaluador, request.user)
        return self.panel(request)

    # --- Invitados (01/12/2026) --------------------------------------------
    # Dirección decide a qué invitado se evalúa: le da el tenis a un entrenador
    # (cualquiera) y la física a un preparador. Lo validan dirección y el head
    # coach de ese entrenador.

    def _solo_direccion(self):
        if not es_direccion(self.request.user):
            raise PermissionDenied("A qué invitados se evalúa, y quién, lo decide dirección.")

    @action(detail=False)
    def invitados(self, request):
        """Cada invitado con sus visitas, quién le evalúa (tenis y física), su
        informe en marcha y el último validado, y entre quiénes se elige."""
        from academy.models import VisitaInvitado

        self._solo_direccion()
        hoy = timezone.localdate()
        jugadores = list(informes.jugadores_invitados().select_related("escuela").order_by("nombre"))
        ids = [j.id for j in jugadores]
        fechas = {}
        for jid, f in (VisitaInvitado.objects
                       .filter(invitado__jugador_creado_id__in=ids, estado=VisitaInvitado.Estado.APROBADA)
                       .values_list("invitado__jugador_creado_id", "fecha")):
            fechas.setdefault(jid, set()).add(f)
        abiertos, ultimos = {}, {}
        for inf in (Informe.objects.filter(jugador_id__in=ids).select_related("tenis", "fisica")
                    .order_by("creado")):
            if inf.estado == Informe.Estado.VALIDADO:
                if inf.validado_en and (inf.jugador_id not in ultimos
                                        or inf.validado_en > ultimos[inf.jugador_id].validado_en):
                    ultimos[inf.jugador_id] = inf
            else:
                abiertos[inf.jugador_id] = inf
        fotos = set(FotoJugador.objects.filter(jugador_id__in=ids).values_list("jugador_id", flat=True))
        tenis = {a.jugador_id: a.evaluador for a in AsignacionInforme.objects.filter(jugador_id__in=ids)
                 .select_related("evaluador__entrenador")}
        fisica = {a.jugador_id: a.evaluador for a in AsignacionFisica.objects.filter(jugador_id__in=ids)
                  .select_related("evaluador__entrenador")}
        persona = lambda u: None if u is None else {"id": u.id, "nombre": _nombre_evaluador(u)}  # noqa: E731

        def visitas(jid):
            dias = sorted(fechas.get(jid, ()))
            antes = [d for d in dias if d < hoy]
            despues = [d for d in dias if d >= hoy]
            return {"dias": len(dias), "hoy": hoy in dias,
                    "ultima": str(antes[-1]) if antes else None,
                    "proxima": str(despues[0]) if despues else None}

        out = []
        for j in jugadores:
            inf, ult = abiertos.get(j.id), ultimos.get(j.id)
            out.append({
                "id": j.id, "nombre": j.nombre, "edad": j.edad, "foto": j.id in fotos,
                "escuela": j.escuela.nombre if j.escuela_id else "",
                "visitas": visitas(j.id),
                "evaluador": persona(tenis.get(j.id)),
                "preparador": persona(fisica.get(j.id)),
                "informe": None if inf is None else {
                    "id": inf.id, "estado": inf.estado,
                    "tenis": {"id": inf.tenis_id, "estado": inf.tenis.estado} if inf.tenis else None,
                    "fisica": {"id": inf.fisica_id, "estado": inf.fisica.estado} if inf.fisica else None,
                    "devuelto_partes": inf.devuelto_partes,
                },
                "ultimo": None if ult is None else {
                    "id": ult.id, "fecha": str(timezone.localtime(ult.validado_en).date())},
            })
        return Response({
            "jugadores": out, "yo": request.user.id,
            "entrenadores": [persona(u) for u in informes.entrenadores_invitados()],
            "preparadores": [persona(u) for u in informes.preparadores_invitados()],
        })

    @action(detail=False, methods=["post"], url_path="invitados/asignar")
    def asignar_invitado(self, request):
        """`{jugador, entrenador?: id | null, preparador?: id | null}`: dirección
        da (o quita) el tenis y/o la física de un invitado. Solo cambia lo que
        se manda. Devuelve la lista de invitados actualizada."""
        self._solo_direccion()
        try:
            jugador_id = int(request.data.get("jugador"))
        except (TypeError, ValueError):
            raise ValidationError({"detail": "Falta el invitado."})
        jugador = informes.jugadores_invitados().filter(pk=jugador_id).first()
        if jugador is None:
            raise ValidationError({"detail": "Ese jugador no es un invitado."})
        partes = {}
        for campo, opciones, que in (("entrenador", informes.entrenadores_invitados, "un entrenador"),
                                     ("preparador", informes.preparadores_invitados, "un preparador físico")):
            if campo not in request.data:
                continue
            valor = request.data.get(campo)
            if valor in (None, ""):
                partes[campo] = None
                continue
            try:
                uid = int(valor)
            except (TypeError, ValueError):
                raise ValidationError({"detail": "Datos no válidos."})
            elegido = next((u for u in opciones() if u.pk == uid), None)
            if elegido is None:
                raise ValidationError({"detail": f"Esa persona no es {que} en activo."})
            partes[campo] = elegido
        if not partes:
            raise ValidationError({"detail": "Elige el entrenador o el preparador."})
        informes.asignar_invitado(jugador, request.user, **partes)
        return self.invitados(request)

    @action(detail=True)
    def pdf(self, request, pk=None):
        inf = self.get_object()
        if not inf.tenis:
            raise ValidationError({"detail": "Este informe aún no tiene la parte de tenis."})
        # En español para revisarlo; `?idioma=EN`, el que se envía a la familia.
        idioma = request.query_params.get("idioma") if request.query_params.get("idioma") in ("ES", "EN") else "ES"
        try:
            nombre, contenido = informes.pdf_de(inf, idioma)
        except ia.IANoDisponible as e:
            raise ValidationError({"detail": f"No se ha podido traducir el PDF: {e}"})
        respuesta = HttpResponse(contenido, content_type="application/pdf")
        respuesta["Content-Disposition"] = content_disposition_header(True, nombre)
        return respuesta

    @action(detail=True, methods=["post"])
    def aprobar(self, request, pk=None):
        """`{destinatarios: [{email, quien}]}`: se guardan para cuando haya envío por correo."""
        inf = self._validador(self.get_object())
        destinatarios = [
            {"email": str(d.get("email", "")).strip(), "quien": str(d.get("quien", "")).strip()}
            for d in (request.data.get("destinatarios") or []) if isinstance(d, dict) and str(d.get("email", "")).strip()
        ]
        try:
            aviso = informes.aprobar(inf, request.user, destinatarios)
        except informes.InformeError as e:
            raise ValidationError({"detail": str(e)})
        # «Aprobar y enviar» (decisión 13): si quien aprueba también envía.
        # `enviar`: «ahora» (o true) o «manana» = mañana a las 8:30 (19/11/2026).
        cuando = request.data.get("enviar")
        if cuando and informes.puede_enviar(request.user, inf):
            try:
                if cuando == "manana":
                    informes.programar(inf, request.user)
                else:
                    informes.enviar(inf, request.user)
            except informes.InformeError as e:
                aviso = " ".join(filter(None, [aviso, f"Aprobado, pero no enviado: {e}"]))
        # Quien aprueba sin poder enviar: se avisa a quien envía (24/11/2026).
        informes.avisar_para_enviar(inf, request.user)
        return Response({**self.get_serializer(inf).data, "aviso": aviso})

    def _remitente(self):
        u, no = self.request.user, ("Envían los informes dirección, Administración, quien tenga la función; "
                                    "los de Alto rendimiento y los de invitados, el head coach que los valida, "
                                    "y los de Competición de tardes, quien la coordina.")
        if not (envia_informes(u) or es_coach(u) or es_coordinador_tardes(u)):
            raise PermissionDenied(no)
        inf = self.get_object()
        if not informes.puede_enviar(u, inf):
            raise PermissionDenied(no)
        return inf

    @action(detail=True, methods=["post"])
    def enviar(self, request, pk=None):
        """Envía a la familia un informe aprobado (dirección, Administración,
        quien tenga la función y, desde el 25/11/2026, el head coach los de Alto
        rendimiento de su color). `{cuando: "manana"}` lo deja para mañana a
        las 8:30 (19/11/2026); sin él, sale ya."""
        inf = self._remitente()
        try:
            if request.data.get("cuando") == "manana":
                informes.programar(inf, request.user)
            else:
                informes.enviar(inf, request.user)
        except informes.InformeError as e:
            raise ValidationError({"detail": str(e)})
        return Response(self.get_serializer(inf).data)

    @action(detail=True, methods=["post"], url_path="enviar-whatsapp")
    def enviar_whatsapp(self, request, pk=None):
        """«Enviar por WhatsApp» (21/12/2026): sale ya (de noche, a las 8:00)
        desde el número de G Tennis a los móviles con permiso, sin correo.
        Lo hace quien puede enviar el informe."""
        inf = self._remitente()
        try:
            informes.enviar_por_whatsapp(inf, request.user)
        except informes.InformeError as e:
            raise ValidationError({"detail": str(e)})
        return Response(self.get_serializer(inf).data)

    @action(detail=True, methods=["post"], url_path="correo-familia")
    def correo_familia(self, request, pk=None):
        """`{destinatarios: [{email, quien}]}`: pone o cambia el correo de la
        familia de un informe ya aprobado (14/12/2026). Antes, si se aprobaba
        sin correo, no había manera de enviarlo. Lo hace quien puede enviarlo
        y queda también en la ficha del jugador."""
        inf = self._remitente()
        try:
            informes.cambiar_correo_familia(inf, request.user, request.data.get("destinatarios"))
        except informes.InformeError as e:
            raise ValidationError({"detail": str(e)})
        return Response(self.get_serializer(inf).data)

    @action(detail=True, methods=["post"])
    def prueba(self, request, pk=None):
        """`{email}`: manda a ese correo, y a nadie más, el mismo correo que le
        llegaría a la familia, para verlo antes (25/11/2026). Quien puede
        enviar el informe; no cuenta como enviado."""
        inf = self._remitente()
        try:
            email = informes.enviar_prueba(inf, request.data.get("email"))
        except informes.InformeError as e:
            raise ValidationError({"detail": str(e)})
        return Response({"enviado_a": email, "informe": inf.id})

    @action(detail=True, methods=["post"])
    def reunion(self, request, pk=None):
        """La reunión del entrenador con el jugador (02/12/2026), con el informe
        validado. `{cuando: "2026-12-12T18:00"}` pone el día y la hora (`null`
        la quita); `{hecha: true, nota}` confirma que se ha hecho, y desde ese
        momento se puede enviar; `{hecha: false}` lo deshace. Lo hacen el
        entrenador que hizo el tenis, el que lleva hoy al jugador (21/12/2026)
        y quien valida el informe."""
        inf = self.get_object()
        if not informes.puede_reunirse(request.user, inf):
            raise PermissionDenied("La reunión la fija y la confirma el entrenador que hizo el tenis, el que lleva "
                                   "hoy al jugador o quien valida el informe.")
        datos = request.data
        try:
            if "hecha" in datos:
                if datos.get("hecha") in (True, "true", 1, "1"):
                    informes.confirmar_reunion(inf, request.user, str(datos.get("nota") or ""))
                else:
                    informes.deshacer_reunion(inf, request.user)
            elif "cuando" in datos:
                cuando = None
                if datos.get("cuando"):
                    cuando = parse_datetime(str(datos["cuando"]))
                    if cuando is None:
                        raise ValidationError({"detail": "Esa fecha y hora no es válida."})
                    if timezone.is_naive(cuando):
                        cuando = timezone.make_aware(cuando)
                informes.fijar_reunion(inf, request.user, cuando)
            else:
                raise ValidationError({"detail": "Indica la fecha de la reunión o si ya está hecha."})
        except informes.InformeError as e:
            raise ValidationError({"detail": str(e)})
        return Response(self.get_serializer(inf).data)

    @action(detail=True, methods=["post"])
    def cancelar_envio(self, request, pk=None):
        """Quita el envío programado: no sale."""
        inf = informes.cancelar_envio(self._remitente())
        return Response(self.get_serializer(inf).data)

    @action(detail=False, methods=["get", "post"], url_path="datos-familias")
    def datos_familias(self, request):
        """Dirección (19/11/2026): los correos e idioma de las familias de todos
        los que llevan informe (tardes y Alto rendimiento), para sacarlos a un
        Excel y volver a cargarlos. POST `{filas: [{jugador, email, quien_1,
        email_2, quien_2, idioma, telefono, telefono_2, email_jugador, telefono_jugador}]}`:
        cada campo que venga se guarda tal cual («» lo vacía); los que no vienen
        no se tocan. `email`, `email_2`, `telefono` y `telefono_2` son de los padres."""
        if not es_direccion(request.user):
            raise PermissionDenied("Solo dirección.")
        jugadores = {j.id: j for j in jugadores_con_fisico().select_related(
            "datos_informe", "entrenador_responsable")}
        if request.method == "POST":
            return Response(self._guardar_familias(jugadores, request.data.get("filas") or []))
        out = []
        for j in jugadores.values():
            d = getattr(j, "datos_informe", None)
            out.append({
                "jugador": j.id, "nombre": j.nombre, "edad": j.edad, "circuito": informes.circuito_de(j),
                "entrenador": j.entrenador_responsable.nombre if j.entrenador_responsable_id else "",
                "email": j.email or "", "quien_1": d.quien_1 if d else "", "email_2": d.email_2 if d else "",
                "quien_2": d.quien_2 if d else "", "idioma": d.idioma if d else "ES",
                **{k: getattr(j, k) for k in (*self.EN_LA_FICHA[1:], "informes_a", "calendarios_a")},
            })
        return Response(out)

    EN_LA_FICHA = ("email", "telefono", "telefono_2", "email_jugador", "telefono_jugador")

    def _guardar_familias(self, jugadores, filas):
        from django.core.exceptions import ValidationError as ErrorDjango
        from django.core.validators import validate_email

        errores, cambiados = [], 0
        for fila in filas:
            j = jugadores.get(fila.get("jugador")) if isinstance(fila, dict) else None
            if j is None:
                errores.append({"jugador": fila.get("jugador") if isinstance(fila, dict) else None,
                                "error": "No es de Competición de tardes ni de Alto rendimiento."})
                continue
            datos = {k: str(fila[k]).strip() for k in (*self.EN_LA_FICHA, "quien_1", "email_2", "quien_2", "idioma")
                     if k in fila}
            malos = [datos[k] for k in ("telefono", "telefono_2", "telefono_jugador") if len(datos.get(k, "")) > 60]
            for k in ("email", "email_2", "email_jugador"):
                if datos.get(k):
                    try:
                        validate_email(datos[k])
                    except ErrorDjango:
                        malos.append(datos[k])
            if "idioma" in datos and datos["idioma"] not in DatosInforme.Idioma.values:
                malos.append(f"idioma {datos['idioma'] or 'vacío'}")
            if malos:
                errores.append({"jugador": j.id, "nombre": j.nombre, "error": f"No válido: {', '.join(malos)}."})
                continue
            nuevos = [k for k in self.EN_LA_FICHA if k in datos and datos[k] != (getattr(j, k) or "")]
            for k in nuevos:
                setattr(j, k, datos[k])
            if nuevos:
                j.save(update_fields=nuevos)
            resto = {k: v for k, v in datos.items() if k not in self.EN_LA_FICHA}
            if resto:
                DatosInforme.objects.update_or_create(jugador=j, defaults=resto)
            cambiados += 1
        return {"guardados": cambiados, "errores": errores}

    @action(detail=False, url_path="drive")
    def rutas_drive(self, request):
        """Dirección: dónde encuentra la app las carpetas de informes en Drive
        (solo lectura, 19/11/2026)."""
        if not es_direccion(request.user):
            raise PermissionDenied("Solo dirección.")
        try:
            return Response(drive.comprobar_rutas())
        except drive.DriveNoDisponible as e:
            return Response({"error": str(e)})

    @action(detail=False)
    def correo(self, request):
        """Dirección: ¿está conectado el correo? Pide permiso a Google sin
        enviar nada (19/11/2026)."""
        if not es_direccion(request.user):
            raise PermissionDenied("Solo dirección.")
        from django.conf import settings

        from . import gmail

        if gmail.configurado():
            ok, detalle = gmail.comprobar()
            via = "gmail"
        else:
            ok, detalle = informes.correo_configurado(), ""
            via = "smtp" if getattr(settings, "EMAIL_HOST", "") else "ninguno"
        return Response({"via": via, "ok": ok, "detalle": detalle, "remitente": settings.DEFAULT_FROM_EMAIL})

    @action(detail=True, methods=["post"])
    def reabrir(self, request, pk=None):
        """Reabre un informe aprobado para corregirlo; después vuelve a validar."""
        inf = self._validador(self.get_object())
        try:
            informes.reabrir(inf, request.user)
        except informes.InformeError as e:
            raise ValidationError({"detail": str(e)})
        return Response(self.get_serializer(inf).data)

    @action(detail=True, methods=["post"])
    def devolver(self, request, pk=None):
        """`{partes: ["tenis", "fisico"], nota}`."""
        inf = self._validador(self.get_object())
        try:
            informes.devolver(inf, request.user, request.data.get("partes") or [], str(request.data.get("nota") or ""))
        except informes.InformeError as e:
            raise ValidationError({"detail": str(e)})
        return Response(self.get_serializer(inf).data)

    @action(detail=True, methods=["post"], url_path="guardar-drive")
    def guardar_drive(self, request, pk=None):
        inf = self.get_object()
        if not inf.completo:
            raise ValidationError({"detail": "Faltan partes por terminar."})
        if not (drive.configurado() or drive.ct_configurado()):
            return Response({**self.get_serializer(inf).data, "aviso": "Drive no está conectado."})
        aviso = informes.guardar_en_drive(inf)
        return Response({**self.get_serializer(inf).data, "aviso": aviso})

    @action(detail=False, methods=["get", "post"], url_path=r"foto/(?P<jugador_id>\d+)")
    def foto(self, request, jugador_id=None):
        """La foto del jugador para el informe. POST con el fichero en `foto`.
        De Competición de tardes, quien entra en Informes; de Alto rendimiento
        (12/11/2026), quien le evalúa: su entrenador, el head coach de su color
        y dirección."""
        u = request.user
        jugador = None
        if ve_informes(u):
            jugador = jugadores_evaluables_fisico().filter(pk=jugador_id).first()
        if jugador is None:
            jugador = jugadores_que_evalua(u, base=Jugador.objects.all()).filter(pk=jugador_id).first()
        if jugador is None:
            # Invitados (01/12/2026): quien le evalúa (tenis o física) y quien valida.
            jugador = Jugador.objects.filter(
                Q(pk__in=informes.invitados_tenis_de(u).values("pk"))
                | Q(pk__in=informes.invitados_fisica_de(u).values("pk"))
                | Q(pk__in=informes.invitados_que_valida(u).values("pk"))).filter(pk=jugador_id).first()
        if jugador is None:
            raise PermissionDenied("Ese jugador no es de los que evalúas.")
        if request.method == "GET":
            f = FotoJugador.objects.filter(jugador=jugador).first()
            if f is None:
                return Response(status=404)
            return HttpResponse(bytes(f.imagen), content_type=f.tipo)
        subida = request.FILES.get("foto")
        if subida is None:
            raise ValidationError({"foto": "Falta la imagen."})
        if subida.size > 15_000_000:
            raise ValidationError({"foto": "La imagen es demasiado grande (máximo 15 MB)."})
        try:
            from io import BytesIO

            from PIL import Image, ImageOps
            img = ImageOps.exif_transpose(Image.open(subida)).convert("RGB")
            img.thumbnail((900, 900))
            buf = BytesIO()
            img.save(buf, "JPEG", quality=85)
        except Exception:  # noqa: BLE001
            raise ValidationError({"foto": "No se reconoce la imagen. Prueba con una foto JPG o PNG."})
        FotoJugador.objects.update_or_create(jugador=jugador, defaults={
            "imagen": buf.getvalue(), "tipo": "image/jpeg", "subida_por": request.user})
        return Response({"ok": True})


class _DeCoordinador:
    """Lo usa el coordinador de Competición de tardes (y gestión deportiva)."""

    permission_classes = [IsAuthenticated]
    pagination_class = None

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not coordina_informes(request.user):
            raise PermissionDenied("Esto lo lleva el coordinador de Competición de tardes.")


class JugadorTardesViewSet(_DeCoordinador, viewsets.ModelViewSet):
    """Altas, cambios y bajas de los jugadores de Competición de tardes
    (02/11/2026). Por defecto, los que siguen; `?bajas=1` también los de baja."""

    serializer_class = JugadorTardesSerializer
    http_method_names = ["get", "post", "patch"]

    def get_queryset(self):
        qs = (Jugador.objects.filter(escuela__solo_informes=True)
              .select_related("datos_informe", "asignacion_informe__evaluador__entrenador").order_by("nombre"))
        # La lista enseña los que siguen; una ficha concreta se abre siempre, para poder reactivarla.
        if self.action == "list" and self.request.query_params.get("bajas") not in ("1", "true", "si", "sí"):
            hoy = timezone.localdate()
            qs = qs.filter(Q(fecha_baja__isnull=True) | Q(fecha_baja__gte=hoy))
        return qs

    @action(detail=True, methods=["post"])
    def baja(self, request, pk=None):
        """`{fecha}`: desde ese día deja de salir en Informes y de tener recordatorios."""
        from datetime import date

        j = self.get_object()
        try:
            fecha = date.fromisoformat(str(request.data.get("fecha") or timezone.localdate()))
        except ValueError:
            raise ValidationError({"detail": "Fecha no válida."})
        j.fecha_baja = fecha
        j.save(update_fields=["fecha_baja"])
        return Response(self.get_serializer(j).data)

    @action(detail=True, methods=["post"])
    def reactivar(self, request, pk=None):
        j = self.get_object()
        j.fecha_baja = None
        j.save(update_fields=["fecha_baja"])
        return Response(self.get_serializer(j).data)


class EquipoTardesViewSet(_DeCoordinador, viewsets.ViewSet):
    """Quién hace los informes de Competición de tardes (02/11/2026). GET
    lista el equipo y los candidatos; POST `{usuario, funcion}` da de alta;
    DELETE da de baja."""

    def _fila(self, m):
        return {"id": m.id, "usuario": m.usuario_id, "nombre": _nombre_evaluador(m.usuario), "funcion": m.funcion}

    def list(self, request):
        from django.contrib.auth import get_user_model

        miembros = MiembroTardes.objects.select_related("usuario__entrenador").filter(usuario__is_active=True)
        candidatos = (get_user_model().objects.filter(is_active=True, role__in=["ENTRENADOR", "COACH", "PREPARADOR"])
                      .select_related("entrenador"))
        return Response({
            "miembros": sorted((self._fila(m) for m in miembros), key=lambda f: f["nombre"].lower()),
            "candidatos": sorted(({"id": u.id, "nombre": _nombre_evaluador(u)} for u in candidatos),
                                 key=lambda f: f["nombre"].lower()),
        })

    def create(self, request):
        from django.contrib.auth import get_user_model

        funcion = request.data.get("funcion")
        if funcion not in MiembroTardes.Funcion.values:
            raise ValidationError({"detail": "Elige tenis o preparación física."})
        u = get_user_model().objects.filter(pk=request.data.get("usuario"), is_active=True).first()
        if u is None:
            raise ValidationError({"detail": "Elige a una persona con usuario en la app."})
        m, _ = MiembroTardes.objects.get_or_create(usuario=u, funcion=funcion, defaults={"anadido_por": request.user})
        return Response(self._fila(m), status=201)

    def destroy(self, request, pk=None):
        MiembroTardes.objects.filter(pk=pk).delete()
        return Response(status=204)
