"""Los chats, para seguirlos y contestar desde la pantalla (23/12/2026).

El número está en la API de Meta y no se puede tener a la vez en la aplicación
de WhatsApp de un móvil: esta es la bandeja de entrada. Junta por teléfono lo
que sale (`Mensaje`) y lo que llega (`Recibido`), sea de una familia, de un
entrenador o de alguien que no está en la lista. Todo sale desde ese número.

Se puede escribir a mano en las 24 horas siguientes a lo último que haya
escrito esa persona: es el límite de WhatsApp para el texto libre. Fuera de
ellas se le manda antes un texto aprobado (`abrir`) y, cuando contesta, ya se
puede. Al escribir a mano,
el asistente se calla en ese chat (`Conversacion.persona_hasta`) hasta que se
le devuelve, pasa un día o le toca hacer la pregunta de la tarde."""
from datetime import timedelta

from django.db import transaction
from django.db.models import BigIntegerField, Case, Count, F, Max, OuterRef, Subquery, Value, When
from django.db.models.functions import Coalesce
from django.utils import timezone

from . import plantillas, servicio, voz
from .models import Contacto, ContactoEntrenador, Conversacion, InscritoUTR, Mensaje, Recibido
from .telefonos import bonito

E, T = Mensaje.Estado, Mensaje.Tipo
MAXIMO = 4096  # caracteres: lo que admite WhatsApp en un texto
ULTIMOS = 200  # los que se enseñan de un chat
# Ni son un mensaje ni abren las 24 horas.
NO_SON_MENSAJES = ("system", "unsupported")
NO_CUENTAN = (*NO_SON_MENSAJES, "reaction")
REPETIDO = timedelta(seconds=20)


def _de(qs):
    """Con `clave`: el teléfono o, si no lo enseña, su identificador en Meta."""
    return qs.annotate(clave=Case(When(telefono="", then=F("usuario_meta")), default=F("telefono"))).exclude(clave="")


def _enviados():
    return Mensaje.objects.exclude(telefono="").exclude(estado=E.ANULADO)


def _recibidos():
    return _de(Recibido.objects.exclude(tipo__in=NO_SON_MENSAJES))


def _sin_leer():
    """Lo que espera a que lo lea una persona: no lo que ya ha atendido el
    asistente (`parte`, `atendido`) ni lo que está atendiendo ahora."""
    leido = Conversacion.objects.filter(clave=OuterRef("clave")).values("leido_hasta")[:1]
    return (_de(Recibido.objects.filter(parte__isnull=True, atender=False, atendido=False).exclude(tipo__in=NO_CUENTAN))
            .annotate(leido=Coalesce(Subquery(leido, output_field=BigIntegerField()), Value(0)))
            .filter(pk__gt=F("leido")))


def cuantas_sin_leer():
    return _sin_leer().values("clave").distinct().count()


def asegurar(claves):
    """La fila de cada chat; las que falten se crean."""
    hay = set(Conversacion.objects.filter(clave__in=claves).values_list("clave", flat=True))
    faltan = [Conversacion(clave=c) for c in claves if c not in hay]
    if faltan:
        Conversacion.objects.bulk_create(faltan, ignore_conflicts=True)
    return {c.clave: c for c in Conversacion.objects.filter(clave__in=claves).select_related("persona")}


# ---------------------------------------------------------------- quién es

def quienes(claves):
    """{clave: {tipo, nombre, detalle, jugadores, baja}} de esos chats."""
    entrenadores = {c.telefono: c for c in ContactoEntrenador.objects.filter(telefono__in=claves)
                    .select_related("entrenador")}
    familias = {}
    for c in Contacto.objects.filter(telefono__in=claves).select_related("jugador"):
        familias.setdefault(c.telefono, []).append(c)
    inscritos = {}
    for i in InscritoUTR.objects.filter(telefono__in=claves).select_related("torneo").order_by("-torneo__fecha", "pk"):
        if i.telefono not in inscritos or inscritos[i.telefono][0].torneo_id == i.torneo_id:
            inscritos.setdefault(i.telefono, []).append(i)
    # Quien ya no está en la lista: con quién se habló la última vez y su nombre en WhatsApp.
    antes, perfiles = {}, {}
    for t, nombre in (Mensaje.objects.filter(telefono__in=claves, jugador__isnull=False).order_by("pk")
                      .values_list("telefono", "jugador__nombre")):
        antes[t] = nombre
    for clave, nombre in (_de(Recibido.objects.exclude(nombre_perfil="")).filter(clave__in=claves).order_by("pk")
                          .values_list("clave", "nombre_perfil")):
        perfiles[clave] = nombre
    salida = {}
    for clave in claves:
        ent, fam = entrenadores.get(clave), familias.get(clave, [])
        jugadores = list(dict.fromkeys(c.jugador.nombre for c in fam)) or ([antes[clave]] if clave in antes else [])
        perfil, telefono = perfiles.get(clave, ""), bonito(clave) if clave.isdigit() else ""
        if ent is not None:
            tipo, nombre = "entrenador", ent.entrenador.nombre
            detalle = f"Entrenador y familia de {', '.join(jugadores)}" if jugadores else "Entrenador"
        elif jugadores:
            tipo = "familia"
            if fam and all(c.de == Contacto.De.JUGADOR for c in fam):
                nombre, detalle = jugadores[0], "Jugador"
            else:
                quien = next((c.quien for c in fam if c.quien), "") or perfil
                if quien and _es_un_nombre(quien.split()[0]):
                    nombre, detalle = quien, f"Familia de {', '.join(jugadores)}"
                else:  # «Madre» a secas, en una lista de familias, no dice quién es
                    nombre, detalle = f"{quien or 'Familia'} de {', '.join(jugadores)}", "Familia"
        elif clave in inscritos:
            tipo, nombre, detalle = "utr", " y ".join(i.nombre for i in inscritos[clave]), ""
        else:
            tipo, nombre, detalle = "otro", perfil or telefono or "Sin nombre", "No está en la lista"
        utr = inscritos.get(clave, [])
        if utr:
            detalle = " · ".join(x for x in (detalle, f"Torneo UTR del {utr[0].torneo.fecha:%d/%m}") if x)
        baja = (ent.baja_en if ent else None) or next((c.baja_en for c in [*fam, *utr] if c.baja_en), None)
        salida[clave] = {"tipo": tipo, "nombre": nombre, "detalle": detalle, "telefono": telefono, "baja_en": baja}
    return salida


# ---------------------------------------------------------------- la lista

def _de_la_lista():
    """Los móviles con permiso, aunque aún no se haya hablado con ellos."""
    return {t for modelo in (Contacto, ContactoEntrenador)
            for t in modelo.objects.filter(acepta=True, baja_en__isnull=True).values_list("telefono", flat=True)}


def _resumen(texto):
    return " ".join((texto or "").split())[:140]


def lista():
    """Todos los chats, el de lo último primero, y detrás los móviles con los
    que aún no se ha hablado."""
    ultimo_enviado = dict(_enviados().values_list("telefono").annotate(u=Max("pk")))
    ultimo_recibido = dict(_recibidos().values_list("clave").annotate(u=Max("pk")))
    claves = list({*ultimo_enviado, *ultimo_recibido, *_de_la_lista()})
    enviados = {m.pk: m for m in Mensaje.objects.filter(pk__in=ultimo_enviado.values())}
    recibidos = {r.pk: r for r in Recibido.objects.filter(pk__in=ultimo_recibido.values())}
    sin_leer = dict(_sin_leer().values_list("clave").annotate(n=Count("pk")))
    filas, quien = asegurar(claves), quienes(claves)
    salida = []
    for clave in claves:
        m, r = enviados.get(ultimo_enviado.get(clave)), recibidos.get(ultimo_recibido.get(clave))
        suyo = r is not None and (m is None or r.recibido_en >= _cuando(m))
        c = filas[clave]
        salida.append({
            "id": c.pk, **quien[clave], "ha_escrito": r is not None, "sin_leer": sin_leer.get(clave, 0),
            "ultimo": _resumen(voz.a_la_vista(r) if suyo else m.texto if m else ""), "ultimo_suyo": suyo,
            "ultimo_en": r.recibido_en if suyo else _cuando(m) if m else None,
            "ultimo_estado": m.estado if m and not suyo else "",
            "persona": _persona(c),
        })
    con = sorted((x for x in salida if x["ultimo_en"]), key=lambda x: x["ultimo_en"], reverse=True)
    return con + sorted((x for x in salida if not x["ultimo_en"]), key=lambda x: x["nombre"].casefold())


def _cuando(m):
    return m.enviado_en or m.creado_en


def _persona(c):
    if not c.la_lleva_una_persona:
        return None
    u = c.persona
    return {"hasta": c.persona_hasta, "nombre": (u.get_full_name() or u.username) if u else ""}


# ---------------------------------------------------------------- un chat

def _suyos(c):
    return _recibidos().filter(clave=c.clave)


def se_puede_hasta(c):
    """Hasta cuándo deja WhatsApp escribirle texto libre, o None."""
    if not c.telefono:
        return None
    ultimo = _suyos(c).exclude(tipo__in=NO_CUENTAN).order_by("-recibido_en").values_list("recibido_en", flat=True).first()
    hasta = ultimo + servicio.VENTANA if ultimo else None
    return hasta if hasta and hasta > timezone.now() else None


def hilo(c):
    lineas = []
    for m in _enviados().filter(telefono=c.clave).select_related("creado_por", "jugador").order_by("-pk")[:ULTIMOS]:
        u = m.creado_por if m.tipo == T.MANUAL else None
        lineas.append({
            "id": f"m{m.pk}", "de": "persona" if m.tipo == T.MANUAL else "app", "texto": m.texto, "cuando": _cuando(m),
            "quien": (u.get_full_name() or u.username) if u else "", "que": m.get_tipo_display(),
            "lleva_pdf": bool(m.plantilla in plantillas.TODAS and plantillas.TODAS[m.plantilla].documento), "opciones": m.opciones or None,
            "estado": m.estado, "estado_display": m.get_estado_display(), "error": m.error,
            "sale_en": m.salir_desde if m.estado == E.PENDIENTE and m.salir_desde > timezone.now() else None,
            "orden": (_cuando(m), 1, m.pk)})
    recibidos = list(_suyos(c).order_by("-pk")[:ULTIMOS])
    lineas += [{"id": f"r{r.pk}", "de": "ellos", "texto": voz.a_la_vista(r), "cuando": r.recibido_en,
                "nota": r.nota, "orden": (r.recibido_en, 0, r.pk)} for r in recibidos]
    lineas.sort(key=lambda x: x["orden"])
    lineas = lineas[-ULTIMOS:]
    for x in lineas:
        del x["orden"]
    hasta = se_puede_hasta(c)
    return {
        "id": c.pk, **quienes([c.clave])[c.clave], "lineas": lineas, "persona": _persona(c),
        "se_puede_hasta": hasta, "ultimo_recibido": max((r.pk for r in recibidos), default=0),
        "abrir": None if hasta else apertura(c),
    }


def leida(c, hasta, usuario):
    """Se ha visto hasta ese mensaje: solo avanza, y no pasa del último que hay."""
    tope = _suyos(c).filter(pk__lte=hasta).aggregate(u=Max("pk"))["u"] or 0
    Conversacion.objects.filter(pk=c.pk, leido_hasta__lt=tope).update(leido_hasta=tope, leido_por=usuario)


def llevar(c, usuario):
    """Desde ahora la lleva una persona: el asistente se calla en este chat."""
    c.persona, c.persona_hasta = usuario, timezone.now() + Conversacion.PARADA
    c.save(update_fields=["persona", "persona_hasta"])


def devolver(c):
    c.persona, c.persona_hasta = None, None
    c.save(update_fields=["persona", "persona_hasta"])


def responder(c, texto, usuario):
    """Le escribe una persona, ya mismo y desde el número de la escuela."""
    texto = str(texto or "").strip()
    if not texto:
        raise servicio.WhatsAppError("Escribe el mensaje.")
    if len(texto) > MAXIMO:
        raise servicio.WhatsAppError(f"Es demasiado largo: WhatsApp admite {MAXIMO} caracteres.")
    if not c.telefono:
        raise servicio.WhatsAppError("Esta persona no enseña su teléfono y desde aquí no se le puede escribir.")
    with transaction.atomic():
        c = Conversacion.objects.select_for_update().get(pk=c.pk)
        if se_puede_hasta(c) is None:
            raise servicio.WhatsAppError("Han pasado más de 24 horas desde su último mensaje y WhatsApp no deja "
                                         "escribirle hasta que vuelva a escribir.")
        if Mensaje.objects.filter(telefono=c.telefono, tipo=T.MANUAL, texto=texto, creado_en__gte=timezone.now() - REPETIDO
                                  ).exclude(estado=E.FALLIDO).exists():
            raise servicio.WhatsAppError("Ese mensaje acaba de salir.")
        ultimo = _suyos(c).order_by("-pk").select_related("jugador").first()
        m = Mensaje.objects.create(
            tipo=T.MANUAL, telefono=c.telefono, texto=texto, creado_por=usuario,
            # Con su jugador, para que lo que conteste siga siendo de su familia.
            jugador=ultimo.jugador if ultimo else None, quien=quienes([c.clave])[c.clave]["nombre"][:40])
        llevar(c, usuario)
    return servicio.despachar(m)


# ---------------------------------------------------------------- escribirle primero

# Lo que se apunta en «quién es» y no es un nombre.
PARENTESCOS = {"madre", "padre", "mama", "papa", "padres", "familia", "tutor", "tutora", "abuelo", "abuela", "hermano",
               "hermana", "mother", "father", "mum", "mom", "dad", "parents", "jugador", "jugadora"}


def _es_un_nombre(palabra):
    return palabra.isalpha() and servicio._clave(palabra).lower() not in PARENTESCOS


def _saludo(c):
    """(idioma, cómo se le llama) en el texto con el que se le escribe primero."""
    from evaluaciones.informes import idioma_familia

    ent = ContactoEntrenador.objects.filter(telefono=c.telefono).select_related("entrenador").first()
    if ent is not None:
        return "ES", ent.entrenador.nombre.split()[0]
    suyos = list(Contacto.objects.filter(telefono=c.telefono).select_related("jugador").order_by("pk"))
    if suyos:
        idioma = "EN" if idioma_familia(suyos[0].jugador) == "EN" else "ES"
        if all(x.de == Contacto.De.JUGADOR for x in suyos):
            return idioma, suyos[0].jugador.nombre.split()[0]
        for x in suyos:
            if x.quien.split() and _es_un_nombre(x.quien.split()[0]):
                return idioma, x.quien.split()[0]
        nombres = (" and " if idioma == "EN" else " y ").join(dict.fromkeys(x.jugador.nombre for x in suyos))
        return idioma, f"{nombres}'s family" if idioma == "EN" else f"familia de {nombres}"
    inscrito = InscritoUTR.objects.filter(telefono=c.telefono).order_by("-torneo__fecha", "pk").first()
    if inscrito is not None:
        return inscrito.idioma, inscrito.nombre.split()[0]
    ultimo = Mensaje.objects.filter(telefono=c.telefono).order_by("-pk").first()
    idioma = "EN" if ultimo is not None and ultimo.idioma == "EN" else "ES"
    r = _suyos(c).exclude(nombre_perfil="").order_by("-pk").first()
    perfil = (r.nombre_perfil.split() or [""])[0] if r else ""
    return idioma, perfil if _es_un_nombre(perfil) else ("there" if idioma == "EN" else "qué tal")


def _por_que_no(c, idioma):
    """Por qué no se le puede escribir primero, o «»."""
    contactos = [*Contacto.objects.filter(telefono=c.telefono), *ContactoEntrenador.objects.filter(telefono=c.telefono)]
    if any(x.baja_en for x in [*contactos, *InscritoUTR.objects.filter(telefono=c.telefono)]):
        return "Pidió no recibir más mensajes: solo se le puede contestar cuando escriba."
    if contactos and not any(x.acepta for x in contactos) and not _suyos(c).exists():
        return "Aún no ha dado permiso para recibir WhatsApp. Se apunta en Familias o en Entrenadores."
    ya = (Mensaje.objects.filter(telefono=c.telefono, plantilla=plantillas.ABRIR_CHAT.nombre,
                                 creado_en__gte=timezone.now() - servicio.VENTANA)
          .exclude(estado__in=[E.FALLIDO, E.ANULADO]))
    if ya.exists():
        return "Ya se le ha escrito. En cuanto conteste, podrás seguir por aquí."
    if servicio.sale_de_verdad(c.telefono) and not servicio.aprobada(plantillas.ABRIR_CHAT, idioma):
        return "Meta aún está revisando el texto para escribir primero. Mientras, solo se puede contestar cuando escriba."
    return ""


def apertura(c):
    """Lo que se le mandaría para abrir el chat y si se puede ahora."""
    if not c.telefono:
        return {"texto": "", "motivo": "Esta persona no enseña su teléfono y desde aquí no se le puede escribir."}
    idioma, nombre = _saludo(c)
    return {"texto": plantillas.ABRIR_CHAT.texto(idioma, [nombre]), "motivo": _por_que_no(c, idioma)}


def abrir(c, usuario):
    """Le manda el texto aprobado, desde el número de la escuela. De noche,
    espera a las 8:00, como todo lo que escribe primero la aplicación."""
    if not c.telefono:
        raise servicio.WhatsAppError(apertura(c)["motivo"])
    with transaction.atomic():
        c = Conversacion.objects.select_for_update().get(pk=c.pk)
        if se_puede_hasta(c):
            raise servicio.WhatsAppError("Acaba de escribir: ya puedes contestarle directamente.")
        idioma, nombre = _saludo(c)
        motivo = _por_que_no(c, idioma)
        if motivo:
            raise servicio.WhatsAppError(motivo)
        contacto = Contacto.objects.filter(telefono=c.telefono).select_related("jugador").order_by("pk").first()
        es_entrenador = ContactoEntrenador.objects.filter(telefono=c.telefono).exists()
        m = Mensaje.objects.create(
            tipo=T.MANUAL, telefono=c.telefono, plantilla=plantillas.ABRIR_CHAT.nombre, idioma=idioma, variables=[nombre],
            texto=plantillas.ABRIR_CHAT.texto(idioma, [nombre]), creado_por=usuario, salir_desde=servicio.cuando_toca(),
            jugador=contacto.jugador if contacto and not es_entrenador else None,
            quien=quienes([c.clave])[c.clave]["nombre"][:40])
    return servicio.despachar(m) if m.salir_desde <= timezone.now() else m
