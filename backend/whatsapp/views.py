"""Pantalla de WhatsApp (15/12/2026): los móviles de las familias y su permiso,
lo que ha salido, lo que contestan y los ajustes. Dirección y Administración;
activar el envío de verdad, solo dirección."""
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from academy.models import Jugador
from academy.permissions import es_administracion, es_direccion

from . import meta, plantillas, servicio
from .models import Ajustes, Contacto, Mensaje, Recibido
from .telefonos import TelefonoMalo, bonito, normalizar, sugerido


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
    return {"telefono": bonito(c.telefono), "quien": c.quien, "acepta": c.acepta, "acepta_en": c.acepta_en,
            "baja_en": c.baja_en, "recibe": c.recibe}


def _familia(j):
    from evaluaciones.informes import circuito_de, idioma_familia

    ya = list(j.contactos_whatsapp.all())
    de_la_ficha = sugerido(j.telefono)
    return {
        "jugador": j.id, "nombre": j.nombre, "circuito": circuito_de(j), "idioma": idioma_familia(j),
        "entrenador": j.entrenador_responsable.nombre if j.entrenador_responsable_id else "",
        "menor": j.edad is None or j.edad < 18,
        "contactos": [_contacto(c) for c in ya],
        # El de la ficha puede ser del jugador o de sus padres: se propone, no se usa solo.
        "telefono_ficha": j.telefono or "",
        "sugerido": bonito(de_la_ficha) if de_la_ficha and de_la_ficha not in {c.telefono for c in ya} else "",
    }


def guardar_contactos(jugador, filas, usuario):
    """Deja los móviles de la familia tal cual vienen. Cambiar el número obliga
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
        limpios.append({"telefono": telefono, "quien": str(f.get("quien") or "").strip()[:40],
                        "acepta": bool(f.get("acepta"))})
    if errores:
        raise ValidationError({"detail": " ".join(errores)})
    if len(limpios) > Contacto.MAXIMO:
        raise ValidationError({"detail": f"Como mucho {Contacto.MAXIMO} móviles por jugador."})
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
            c.quien, c.acepta = f["quien"], f["acepta"]
            c.save()


def _fila(m):
    return {
        "id": m.id, "tipo": m.tipo, "tipo_display": m.get_tipo_display(), "estado": m.estado,
        "estado_display": m.get_estado_display(), "jugador": m.jugador_id,
        "jugador_nombre": m.jugador.nombre if m.jugador else None, "telefono": bonito(m.telefono),
        "quien": m.quien, "idioma": m.idioma, "texto": m.texto, "lleva_pdf": bool(m.plantilla), "error": m.error,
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
            "puede_cambiar": es_direccion(request.user),
            "cambiado_por_nombre": _nombre(a.cambiado_por), "cambiado_en": a.cambiado_en if a.pk else None,
            "plantillas": [{
                "nombre": p.nombre, "para_que": p.para_que, "idioma": i, "pie": p.pie[i],
                "texto": p.texto(i, p.ejemplo[i]),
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
        self._solo_direccion("Mandar pruebas")
        try:
            telefono = normalizar(request.data.get("telefono"))
            m = servicio.enviar_prueba(telefono, request.data.get("plantilla"), request.data.get("idioma") or "ES",
                                       request.user)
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

    # ---------------------------------------------------------- mensajes

    @action(detail=False)
    def mensajes(self, request):
        """Los últimos 300 y lo que han contestado."""
        qs = Mensaje.objects.select_related("jugador", "creado_por")
        recibidos = Recibido.objects.select_related("jugador").exclude(tipo__in=["system", "unsupported"])
        return Response({
            "mensajes": [_fila(m) for m in qs[:300]],
            "recibidos": [{
                "id": r.id, "telefono": bonito(r.telefono), "enlace": f"https://wa.me/{r.telefono}" if r.telefono else "",
                "jugador": r.jugador_id, "jugador_nombre": r.jugador.nombre if r.jugador else None,
                "perfil": r.nombre_perfil, "texto": r.texto, "recibido_en": r.recibido_en,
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
