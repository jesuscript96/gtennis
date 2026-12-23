"""Pantalla de WhatsApp (15/12/2026): los móviles de las familias y su permiso,
lo que ha salido, lo que contestan y los ajustes. Dirección y Administración;
activar el envío de verdad, solo dirección."""
from collections import Counter
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from academy.models import Entrenador, Jugador
from academy.permissions import es_administracion, es_direccion

from scheduling.corte import DOMINGO, corte

from . import conversaciones, meta, partes, plantillas, servicio, voz
from .models import Ajustes, Contacto, ContactoEntrenador, Conversacion, Mensaje, Parte, Recibido
from .telefonos import TelefonoMalo, bonito, normalizar, sugerido


ANTELACIONES = (45, 60, 90, 120, 180)  # minutos antes del cierre del día


class DireccionOAdministracion(BasePermission):
    message = "WhatsApp lo llevan dirección y Administración."

    def has_permission(self, request, view):
        return es_direccion(request.user) or es_administracion(request.user)


def _nombre(u):
    return (u.get_full_name() or u.username) if u else None


def jugadores_con_familia():
    """Los que reciben informes o calendarios: Alto rendimiento, Competición de
    tardes y los invitados que se están evaluando."""
    from evaluaciones.informes import invitados_en_evaluacion
    from evaluaciones.views import jugadores_con_fisico

    return (Jugador.objects.filter(Q(pk__in=jugadores_con_fisico().values("pk"))
                                   | Q(pk__in=invitados_en_evaluacion().values("pk")))
            .select_related("escuela", "datos_informe", "entrenador_responsable")
            .prefetch_related("contactos_whatsapp").order_by("nombre"))


def _contacto(c):
    return {"telefono": bonito(c.telefono), "de": c.de, "quien": c.quien, "acepta": c.acepta, "acepta_en": c.acepta_en,
            "baja_en": c.baja_en, "recibe": c.recibe}


def _familia(j):
    from evaluaciones.informes import circuito_de, idioma_familia

    ya = list(j.contactos_whatsapp.all())

    def de_la_ficha(texto):
        # Se propone, no se usa solo: falta pedirle permiso.
        t = sugerido(texto)
        return bonito(t) if t and t not in {c.telefono for c in ya} else ""

    return {
        "jugador": j.id, "nombre": j.nombre, "circuito": circuito_de(j), "idioma": idioma_familia(j),
        "entrenador": j.entrenador_responsable.nombre if j.entrenador_responsable_id else "",
        "menor": j.edad is None or j.edad < 18,
        "contactos": [_contacto(c) for c in ya],
        "telefono_ficha": " · ".join(t for t in (j.telefono, j.telefono_2) if t),
        "sugeridos": list(dict.fromkeys(t for t in map(de_la_ficha, (j.telefono, j.telefono_2)) if t)),
        "telefono_jugador": j.telefono_jugador, "sugerido_jugador": de_la_ficha(j.telefono_jugador),
        "informes_a": j.informes_a, "calendarios_a": j.calendarios_a,
    }


def guardar_contactos(jugador, filas, usuario):
    """Deja los móviles de la familia y el del jugador tal cual vienen. Cambiar el número obliga
    a marcar otra vez el permiso; volver a marcarlo quita la baja."""
    if not isinstance(filas, list):
        raise ValidationError({"detail": "Faltan los móviles."})
    limpios, errores = [], []
    for f in filas:
        if not isinstance(f, dict) or not str(f.get("telefono") or "").strip():
            continue
        try:
            telefono = normalizar(f["telefono"])
        except TelefonoMalo as e:
            errores.append(str(e))
            continue
        if telefono in {x["telefono"] for x in limpios}:
            continue
        de = f.get("de") or Contacto.De.PADRES
        if de not in Contacto.De.values:
            raise ValidationError({"detail": "Di si el móvil es de los padres o del jugador."})
        limpios.append({"telefono": telefono, "de": de, "quien": str(f.get("quien") or "").strip()[:40],
                        "acepta": bool(f.get("acepta"))})
    if errores:
        raise ValidationError({"detail": " ".join(errores)})
    cuantos = Counter(f["de"] for f in limpios)
    if any(cuantos[de] > tope for de, tope in Contacto.MAXIMO.items()):
        raise ValidationError({"detail": "Como mucho dos móviles de los padres y uno del jugador."})
    ahora = timezone.now()
    with transaction.atomic():
        antes = {c.telefono: c for c in Contacto.objects.select_for_update().filter(jugador=jugador)}
        Contacto.objects.filter(jugador=jugador).exclude(telefono__in=[f["telefono"] for f in limpios]).delete()
        for f in limpios:
            c = antes.get(f["telefono"]) or Contacto(jugador=jugador, telefono=f["telefono"])
            if f["acepta"] and not c.acepta:
                c.acepta_en, c.baja_en, c.anotado_por = ahora, None, usuario
            elif not f["acepta"]:
                c.acepta_en, c.baja_en = None, None
            c.de, c.quien, c.acepta = f["de"], f["quien"], f["acepta"]
            c.save()


def _parte(p):
    if p is None:
        return None
    ultimo = max(p.mensajes.all(), key=lambda m: m.pk, default=None)
    return {
        "id": p.id, "fecha": p.fecha, "paso": p.paso, "paso_display": p.get_paso_display(),
        "preguntado_en": p.preguntado_en, "contestado_en": p.contestado_en, "cerrado_en": p.cerrado_en,
        "guardados": len(p.guardado), "estado": ultimo.estado if ultimo else "",
        "estado_display": ultimo.get_estado_display() if ultimo else "", "error": ultimo.error if ultimo else "",
    }


def _conversacion(p):
    return {**_parte(p), "entrenador": p.entrenador_id, "entrenador_nombre": p.entrenador.nombre, "ensayo": p.ensayo,
            "lineas": partes.conversacion(p)}


def guardar_entrenador(ent, datos, usuario):
    """Su móvil y si ha dado permiso. Sin móvil, se borra. Cambiar de número o
    quitar la marca obliga a pedirle el permiso otra vez."""
    c = ContactoEntrenador.objects.filter(entrenador=ent).first()
    if not str(datos.get("telefono") or "").strip():
        if c:
            c.delete()
        return
    try:
        telefono = normalizar(datos["telefono"])
    except TelefonoMalo as e:
        raise ValidationError({"detail": str(e)})
    otro = ContactoEntrenador.objects.filter(telefono=telefono).exclude(entrenador=ent).select_related("entrenador").first()
    if otro:
        raise ValidationError({"detail": f"Ese móvil ya es el de {otro.entrenador.nombre}."})
    c = c or ContactoEntrenador(entrenador=ent)
    if c.telefono != telefono:
        c.telefono, c.acepta = telefono, False
    acepta = bool(datos.get("acepta"))
    if acepta and not c.acepta:
        c.acepta_en, c.baja_en, c.anotado_por = timezone.now(), None, usuario
    elif not acepta:
        c.acepta_en, c.baja_en = None, None
    c.acepta = acepta
    c.save()


def _fila(m):
    return {
        "id": m.id, "tipo": m.tipo, "tipo_display": m.get_tipo_display(), "estado": m.estado,
        "estado_display": m.get_estado_display(), "jugador": m.jugador_id,
        "jugador_nombre": m.jugador.nombre if m.jugador else None, "telefono": bonito(m.telefono),
        "quien": m.quien, "idioma": m.idioma, "texto": m.texto, "error": m.error,
        "lleva_pdf": bool(m.plantilla) and plantillas.TODAS[m.plantilla].documento,
        "salir_desde": m.salir_desde, "creado_en": m.creado_en, "enviado_en": m.enviado_en,
        "entregado_en": m.entregado_en, "leido_en": m.leido_en, "creado_por_nombre": _nombre(m.creado_por),
    }


class WhatsAppViewSet(viewsets.ViewSet):
    permission_classes = [DireccionOAdministracion]

    def _solo_direccion(self, que):
        if not es_direccion(self.request.user):
            raise PermissionDenied(f"{que} es cosa de dirección.")

    # ---------------------------------------------------------- ajustes

    def list(self, request):
        a = Ajustes.actuales()
        return Response({
            "modo": a.modo, "modo_display": a.get_modo_display(), "modo_efectivo": servicio.modo(),
            "modos": [{"v": v, "nombre": n} for v, n in Ajustes.Modo.choices],
            "telefonos_prueba": [bonito(t) for t in a.telefonos_prueba or []],
            "configurado": meta.configurado(), "faltan": meta.faltan(),
            "respuestas_configuradas": bool(settings.WHATSAPP_APP_SECRET and settings.WHATSAPP_VERIFY_TOKEN),
            "envia_calendarios": a.envia_calendarios, "envia_informes": a.envia_informes,
            "asistente_activo": a.asistente_activo,
            "puede_cambiar": es_direccion(request.user),
            "cambiado_por_nombre": _nombre(a.cambiado_por), "cambiado_en": a.cambiado_en if a.pk else None,
            "parte_activo": a.parte_activo, "parte_antelacion": a.parte_antelacion,
            "sin_leer": conversaciones.cuantas_sin_leer(),
            "plantillas": [{
                "nombre": p.nombre, "para_que": p.para_que, "idioma": i, "pie": p.pie[i],
                "texto": p.texto(i, p.ejemplo[i]), "lleva_pdf": p.documento, "botones": list(p.botones),
            } for p in plantillas.TODAS.values() for i in p.cuerpo],
        })

    @action(detail=False, methods=["put"])
    def ajustes(self, request):
        self._solo_direccion("Cambiar cómo sale WhatsApp")
        a = Ajustes.actuales()
        if "telefonos_prueba" in request.data:
            lista = request.data["telefonos_prueba"]
            if not isinstance(lista, list) or len(lista) > 10:
                raise ValidationError({"detail": "Como mucho diez teléfonos de prueba."})
            try:
                a.telefonos_prueba = list(dict.fromkeys(normalizar(t) for t in lista if str(t).strip()))
            except TelefonoMalo as e:
                raise ValidationError({"detail": str(e)})
        if "modo" in request.data:
            modo = request.data["modo"]
            if modo not in Ajustes.Modo.values:
                raise ValidationError({"detail": "Ese modo no existe."})
            if modo != Ajustes.Modo.SIMULACION and not meta.configurado():
                raise ValidationError({"detail": "Aún no está puesta la clave de WhatsApp en el servidor: de momento "
                                                 "solo puede ir en simulación."})
            a.modo = modo
        for campo in ("envia_calendarios", "envia_informes", "asistente_activo"):
            if campo in request.data:
                setattr(a, campo, bool(request.data[campo]))
        if "parte_activo" in request.data:
            a.parte_activo = bool(request.data["parte_activo"])
        if "parte_antelacion" in request.data:
            if request.data["parte_antelacion"] not in ANTELACIONES:
                raise ValidationError({"detail": "Elige con cuánta antelación se pregunta."})
            a.parte_antelacion = request.data["parte_antelacion"]
        a.cambiado_por = request.user
        a.save()
        return self.list(request)

    @action(detail=False)
    def plantillas(self, request):
        """Cómo lleva Meta la revisión de cada mensaje."""
        try:
            hay = meta.plantillas()
        except meta.MetaError as e:
            return Response({"error": str(e), "estados": {}})
        return Response({"error": "", "estados": {
            f"{p.nombre}:{i}": (hay.get((p.nombre, plantillas.IDIOMA_META[i])) or {}).get("status", "")
            for p in plantillas.TODAS.values() for i in p.cuerpo}})

    @action(detail=False, methods=["post"])
    def prueba(self, request):
        """Con `jugador`, su calendario de torneos de verdad; si no, un mensaje
        con datos de ejemplo."""
        self._solo_direccion("Mandar pruebas")
        jugador = request.data.get("jugador")
        if jugador:
            jugador = Jugador.objects.filter(pk=jugador).first() if str(jugador).isdigit() else None
            if jugador is None:
                raise ValidationError({"detail": "Ese jugador no existe."})
        try:
            telefono = normalizar(request.data.get("telefono"))
            if jugador:
                m = servicio.enviar_prueba_de(telefono, jugador, request.user)
            else:
                m = servicio.enviar_prueba(telefono, request.data.get("plantilla"),
                                           request.data.get("idioma") or "ES", request.user)
        except (TelefonoMalo, servicio.WhatsAppError) as e:
            raise ValidationError({"detail": str(e)})
        return Response(_fila(m))

    # ---------------------------------------------------------- familias

    @action(detail=False)
    def familias(self, request):
        return Response([_familia(j) for j in jugadores_con_familia()])

    @action(detail=False, methods=["put"], url_path=r"familias/(?P<jugador>\d+)")
    def familia(self, request, jugador=None):
        j = jugadores_con_familia().filter(pk=jugador).first()
        if j is None:
            raise NotFound("Ese jugador no recibe informes ni calendarios.")
        guardar_contactos(j, request.data.get("contactos"), request.user)
        return Response(_familia(jugadores_con_familia().get(pk=j.pk)))

    # ---------------------------------------------------------- entrenadores

    def _entrenadores(self):
        """Los que llevan a alguien en Grupos: sus móviles y cómo va la
        conversación sobre el próximo día de entreno."""
        hoy = timezone.localdate()
        # La de mañana si ya ha empezado; si no, la última que hubo.
        ultimos = {}
        for p in (Parte.objects.filter(ensayo=False, fecha__gte=hoy - timedelta(days=7))
                  .prefetch_related("mensajes").order_by("fecha")):
            ultimos[p.entrenador_id] = p
        out = []
        for e in Entrenador.objects.filter(activo=True).select_related("whatsapp").order_by("nombre"):
            suyos = partes.sus_jugadores(e).count()
            c = getattr(e, "whatsapp", None)
            # Dirección (gestiona a todos) sale solo si tiene el móvil puesto.
            if c is None and (not suyos or e.gestiona_todos_jugadores):
                continue
            out.append({
                "id": e.id, "nombre": e.nombre, "jugadores": suyos, "telefono": bonito(c.telefono) if c else "",
                "acepta": bool(c and c.acepta), "baja_en": c.baja_en if c else None, "recibe": bool(c and c.recibe),
                "parte": _parte(ultimos.get(e.id)),
            })
        return out

    @action(detail=False)
    def entrenadores(self, request):
        manana = timezone.localdate() + timedelta(days=1)
        fecha = manana if manana.weekday() != DOMINGO else manana + timedelta(days=1)
        return Response({
            "entrenadores": self._entrenadores(), "fecha": fecha, "sale_en": partes.hora_de_preguntar(fecha),
            "cierre": corte(fecha), "antelaciones": ANTELACIONES, "ia": bool(settings.ANTHROPIC_API_KEY),
        })

    def _entrenador(self, pk):
        ent = Entrenador.objects.filter(pk=pk, activo=True).first()
        if ent is None:
            raise NotFound("Ese entrenador no existe.")
        return ent

    @action(detail=False, methods=["put"], url_path=r"entrenadores/(?P<entrenador>\d+)")
    def entrenador(self, request, entrenador=None):
        ent = self._entrenador(entrenador)
        guardar_entrenador(ent, request.data, request.user)
        return Response(next((e for e in self._entrenadores() if e["id"] == ent.id), None))

    @action(detail=False, methods=["post"], url_path=r"entrenadores/(?P<entrenador>\d+)/ensayo")
    def ensayo(self, request, entrenador=None):
        """Haciendo de ese entrenador: ni sale nada ni se apunta ninguna falta."""
        return Response(_conversacion(partes.ensayar(self._entrenador(entrenador), request.user)))

    @action(detail=False, url_path=r"partes/(?P<parte>\d+)")
    def parte(self, request, parte=None):
        p = (Parte.objects.filter(pk=parte).filter(Q(ensayo=False) | Q(ensayado_por=request.user))
             .select_related("entrenador").prefetch_related("mensajes", "recibidos").first())
        if p is None:
            raise NotFound("Esa conversación no existe.")
        return Response(_conversacion(p))

    @action(detail=False, methods=["post"], url_path=r"partes/(?P<parte>\d+)/decir")
    def decir(self, request, parte=None):
        """Contestar en un ensayo. En una de verdad solo contesta el entrenador."""
        p = Parte.objects.filter(pk=parte, ensayo=True, ensayado_por=request.user).first()
        if p is None:
            raise NotFound("Ese ensayo ya no existe: empieza otro.")
        texto, boton = str(request.data.get("texto") or "").strip(), str(request.data.get("boton") or "")
        if not texto and not boton:
            raise ValidationError({"detail": "Escribe algo."})
        try:
            return Response(_conversacion(partes.decir_en_ensayo(p, texto, boton)))
        except ValueError as e:
            raise ValidationError({"detail": str(e)})

    # ---------------------------------------------------------- conversaciones

    def _conversacion_de(self, pk):
        c = Conversacion.objects.select_related("persona").filter(pk=pk).first()
        if c is None:
            raise NotFound("Esa conversación no existe.")
        return c

    @action(detail=False)
    def conversaciones(self, request):
        """Todos los chats: familias, entrenadores y quien no está en la lista."""
        return Response(conversaciones.lista())

    @action(detail=False, url_path=r"conversaciones/(?P<conversacion>\d+)")
    def conversacion(self, request, conversacion=None):
        return Response(conversaciones.hilo(self._conversacion_de(conversacion)))

    @action(detail=False, methods=["post"], url_path=r"conversaciones/(?P<conversacion>\d+)/leida")
    def conversacion_leida(self, request, conversacion=None):
        try:
            hasta = int(request.data.get("hasta"))
        except (TypeError, ValueError):
            raise ValidationError({"detail": "Falta hasta qué mensaje se ha leído."})
        conversaciones.leida(self._conversacion_de(conversacion), hasta, request.user)
        return Response({"sin_leer": conversaciones.cuantas_sin_leer()})

    @action(detail=False, methods=["post"], url_path=r"conversaciones/(?P<conversacion>\d+)/responder")
    def conversacion_responder(self, request, conversacion=None):
        """Escribirle a mano. El asistente se calla en ese chat."""
        c = self._conversacion_de(conversacion)
        try:
            conversaciones.responder(c, request.data.get("texto"), request.user)
        except servicio.WhatsAppError as e:
            raise ValidationError({"detail": str(e)})
        return Response(conversaciones.hilo(self._conversacion_de(c.pk)))

    @action(detail=False, methods=["post"], url_path=r"conversaciones/(?P<conversacion>\d+)/abrir")
    def conversacion_abrir(self, request, conversacion=None):
        """Escribirle primero, con el texto aprobado por Meta."""
        c = self._conversacion_de(conversacion)
        try:
            conversaciones.abrir(c, request.user)
        except servicio.WhatsAppError as e:
            raise ValidationError({"detail": str(e)})
        return Response(conversaciones.hilo(self._conversacion_de(c.pk)))

    @action(detail=False, methods=["post"], url_path=r"conversaciones/(?P<conversacion>\d+)/asistente")
    def conversacion_asistente(self, request, conversacion=None):
        """Parar al asistente en ese chat o devolvérselo."""
        c = self._conversacion_de(conversacion)
        if request.data.get("parado"):
            conversaciones.llevar(c, request.user)
        else:
            conversaciones.devolver(c)
        return Response(conversaciones.hilo(c))

    # ---------------------------------------------------------- mensajes

    @action(detail=False)
    def mensajes(self, request):
        """Los últimos 300 y lo que han contestado las familias. Lo de los
        entrenadores, varios por persona cada tarde, se lee en su conversación."""
        qs = Mensaje.objects.exclude(tipo=Mensaje.Tipo.PARTE).select_related("jugador", "creado_por")
        recibidos = (Recibido.objects.filter(entrenador__isnull=True).select_related("jugador")
                     .exclude(tipo__in=["system", "unsupported"]))
        return Response({
            "mensajes": [_fila(m) for m in qs[:300]],
            "recibidos": [{
                "id": r.id, "telefono": bonito(r.telefono),
                "jugador": r.jugador_id, "jugador_nombre": r.jugador.nombre if r.jugador else None,
                "perfil": r.nombre_perfil, "texto": voz.a_la_vista(r), "recibido_en": r.recibido_en,
                "reenviar": r.reenviar, "reenviado_en": r.reenviado_en,
            } for r in recibidos[:100]],
        })

    @action(detail=False, methods=["post"], url_path=r"mensajes/(?P<mensaje>\d+)/reintentar")
    def reintentar(self, request, mensaje=None):
        m = Mensaje.objects.filter(pk=mensaje).select_related("jugador", "creado_por").first()
        if m is None:
            raise NotFound("Ese mensaje no existe.")
        try:
            servicio.reintentar(m)
        except servicio.WhatsAppError as e:
            raise ValidationError({"detail": str(e)})
        return Response(_fila(m))
