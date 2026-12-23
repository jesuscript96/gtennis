"""Los inscritos en los torneos UTR que organiza G Tennis (23/12/2026). Son gente
de fuera —o no—: se les reconoce por su móvil, que sale de la lista de UTR, y
solo se les habla del torneo. No tienen que ver con `torneos/`, que son los del
calendario de los jugadores de la escuela.

La lista se carga con `manage.py utr`; no hay pantalla. Si alguien dice que no
va a un partido, se le pide que lo confirme y se avisa al rival, que gana por
W.O., y a los responsables del torneo."""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from . import plantillas, servicio
from .fechas import dia, dia_corto
from .models import InscritoUTR, Mensaje, NoPresentado, Recibido
from .telefonos import bonito

E, T = Mensaje.Estado, Mensaje.Tipo
SI = {"SI", "SI NO VOY", "CONFIRMO", "LO CONFIRMO", "YES", "CONFIRM", "YES IM NOT PLAYING"}
NO = {"NO", "NO SI QUE VOY", "SI QUE VOY", "NO I WILL PLAY"}
CERCA = timedelta(days=3)  # desde el cierre del viernes, el responsable recibe las dudas por WhatsApp

TEXTOS = {
    "ES": {
        "pregunta": ("¿Confirmas que {ausente} no va a jugar contra {rivales}? {perderas} por W.O. y avisaremos ahora al "
                     "rival y al responsable del torneo."),
        "si": "Sí, no voy", "no": "No, sí que voy", "y": "y",
        "hecho": "Hecho: avisamos a {rivales} y al responsable del torneo.",
        "quedan": " ¿Vas a jugar contra {quedan}? Si tampoco puedes, dímelo cuanto antes.",
        "ninguno": " Con esto no juegas ningún partido del torneo.",
        "sigue": "De acuerdo, no cambiamos nada. Si el que no vas a jugar es otro partido, dime contra quién.",
        "ya": "Ya estaba apuntado y avisado, no hace falta nada más.",
        "tarde": "Eso ya no lo puedo cambiar por aquí. Se lo paso al equipo de G Tennis.",
    },
    "EN": {
        "pregunta": ("Can you confirm that {ausente} will not play against {rivales}? {perderas} by walkover and we will let "
                     "the opponent and the tournament manager know now."),
        "si": "Yes, I'm not playing", "no": "No, I will play", "y": "and",
        "hecho": "Done: we are letting {rivales} and the tournament manager know.",
        "quedan": " Will you play against {quedan}? If you can't, please tell me as soon as possible.",
        "ninguno": " This means you are not playing any matches in the tournament.",
        "sigue": "All right, nothing changes. If it is another match you will not play, tell me against whom.",
        "ya": "That was already noted and everyone has been told. Nothing else is needed.",
        "tarde": "I can't change that here any more. I am passing it on to the G Tennis team.",
    },
}
PERDERAS = {"ES": ("Ese partido se pierde", "Esos partidos se pierden"), "EN": ("That match is lost", "Those matches are lost")}


def _lista(nombres, idioma="ES"):
    nombres = list(nombres)
    return nombres[0] if len(nombres) == 1 else f"{', '.join(nombres[:-1])} {TEXTOS[idioma]['y']} {nombres[-1]}"


# ---------------------------------------------------------------- quién es

def inscripciones(telefono):
    """Las de ese móvil, la del torneo más próximo primero. Puede haber varias:
    dos hermanos con el móvil de su madre."""
    if not telefono:
        return []
    hoy = timezone.localdate()
    suyas = list(InscritoUTR.objects.filter(telefono=telefono).select_related("torneo").order_by("torneo__fecha", "pk"))
    return [i for i in suyas if i.torneo.fecha >= hoy] + [i for i in reversed(suyas) if i.torneo.fecha < hoy]


def vigentes(telefono):
    return [i for i in inscripciones(telefono) if i.torneo.fecha >= timezone.localdate()]


def rivales(i):
    """Los de su grupo: juegan todos contra todos."""
    if not i.grupo:
        return InscritoUTR.objects.none()
    return InscritoUTR.objects.filter(torneo=i.torneo, grupo=i.grupo).exclude(pk=i.pk).order_by("pk")


def es_responsable(telefono):
    from .models import TorneoUTR

    return any(telefono == x["telefono"] for t in TorneoUTR.objects.filter(
        fecha__gte=timezone.localdate() - timedelta(days=1)) for x in t.responsables)


def ficha(telefono):
    """Lo que sabe el asistente de quien está inscrito, y nada de la escuela."""
    lineas, hoy = [], timezone.localdate()
    for i in vigentes(telefono) or inscripciones(telefono)[:1]:
        t = i.torneo
        lineas.append(f"Inscrito en el torneo UTR de G Tennis del {dia(t.fecha)}: {i.nombre}.")
        if t.fecha < hoy:
            lineas.append("Ese torneo ya ha pasado y no consta en ninguno de los próximos.")
            continue
        suyos = list(rivales(i))
        if suyos:
            lineas.append(f"Grupo {i.grupo}. Rivales, un partido contra cada uno: {', '.join(r.nombre for r in suyos)}.")
        else:
            lineas.append("Grupo y rivales: aún no se han publicado.")
        lineas.append(f"Primer partido: a las {i.hora:%H:%M}{f', pista {i.pista}' if i.pista else ''}." if i.hora
                      else "Horario: aún no se ha publicado.")
        for x in NoPresentado.objects.filter(ausente=i).select_related("rival"):
            lineas.append(f"Ya confirmó que no juega contra {x.rival.nombre} (W.O.); rival y responsable, avisados.")
        for x in NoPresentado.objects.filter(rival=i).select_related("ausente"):
            lineas.append(f"{x.ausente.nombre} no se presenta contra {i.nombre}: gana ese partido por W.O.")
        for x in t.responsables:
            lineas.append(f"Responsable del torneo: {x['nombre']}, {bonito(x['telefono'])}.")
    return "\n".join(lineas)


# ---------------------------------------------------------------- «no voy a jugar ese partido»

def _aprobadas(torneo, idiomas=("ES",)):
    """Con todo activo, si Meta ya deja mandar los dos avisos."""
    if servicio.modo() == "SIMULACION":
        return True
    return (all(servicio.aprobada(plantillas.UTR_RIVAL, i) for i in idiomas)
            and servicio.aprobada(plantillas.UTR_RESPONSABLE, "ES"))


def puede_avisar(telefono):
    """Si el asistente puede encargarse de un «no me presento»: hay grupos, hay
    a quién avisar y Meta ha aprobado los textos. Si no, lo lleva el equipo."""
    for i in vigentes(telefono):
        idiomas = {r.idioma for r in rivales(i)}
        if idiomas and i.torneo.responsables and _aprobadas(i.torneo, idiomas):
            return True
    return False


def emparejar(telefono, dichos):
    """(inscrito, [rivales]) de lo que ha entendido Claude, o None. Solo valen
    los nombres de su propio grupo y los partidos que no estén ya avisados."""
    ausentes, contra = {}, {}
    for x in dichos or []:
        for i in vigentes(telefono):
            if servicio._clave(x["jugador"]) != servicio._clave(i.nombre):
                continue
            for r in rivales(i):
                if (servicio._clave(r.nombre) == servicio._clave(x["rival"])
                        and not NoPresentado.objects.filter(ausente=i, rival=r).exists()):
                    ausentes[i.pk], contra[r.pk] = i, r
    return (next(iter(ausentes.values())), list(contra.values())) if len(ausentes) == 1 else None


def pregunta(ausente, contra, idioma=None):
    """El texto y los botones con los que se le pide que lo confirme."""
    idioma = idioma or ausente.idioma
    t, ids = TEXTOS[idioma], f"{ausente.pk}:{','.join(str(r.pk) for r in contra)}"
    texto = t["pregunta"].format(ausente=ausente.nombre, rivales=_lista([r.nombre for r in contra], idioma),
                                 perderas=PERDERAS[idioma][len(contra) > 1])
    return texto, {"botones": [{"id": f"wo:si:{ids}", "titulo": t["si"]}, {"id": f"wo:no:{ids}", "titulo": t["no"]}]}


def respuesta(r):
    """Qué ha contestado a esa pregunta, tocando el botón o escribiéndolo, como
    «wo:si:…», o «»."""
    if r.boton.startswith("wo:"):
        return r.boton
    clave = servicio._clave(r.texto) if r.tipo == "text" else ""
    if clave not in SI | NO:
        return ""
    ultimo = (Mensaje.objects.filter(telefono=r.telefono, creado_en__gte=timezone.now() - servicio.VENTANA)
              .exclude(estado__in=[E.ANULADO, E.FALLIDO]).order_by("-pk").first())
    botones = ultimo.opciones.get("botones", []) if ultimo else []
    if len(botones) != 2 or not botones[0]["id"].startswith("wo:si:"):
        return ""
    return botones[0 if clave in SI else 1]["id"]


def _avisar(plantilla, telefono, quien, idioma, variables, torneo):
    ya = torneo.fecha == timezone.localdate()  # ese día no se espera a las 8:00: a las 9:00 se juega
    return Mensaje.objects.create(
        tipo=T.UTR, telefono=telefono, quien=quien[:40], plantilla=plantilla.nombre, idioma=idioma, variables=variables,
        texto=plantilla.texto(idioma, variables), salir_desde=timezone.now() if ya else servicio.cuando_toca())


def al_responsable(i, que):
    """Algo que tiene que contestar o resolver un responsable del torneo."""
    p = plantillas.UTR_CONSULTA
    if servicio.modo() != "SIMULACION" and not servicio.aprobada(p, "ES"):
        return []
    return [_avisar(p, x["telefono"], x["nombre"], "ES", [dia_corto(i.torneo.fecha), i.nombre, que[:300], bonito(i.telefono)],
                    i.torneo) for x in i.torneo.responsables]


def consulta(telefono, que):
    """Desde el viernes del cierre, lo que el asistente no sabe le llega también
    al responsable: el correo de la academia no se mira en la pista."""
    for i in vigentes(telefono):
        if i.torneo.fecha - timezone.localdate() <= CERCA:
            return al_responsable(i, que)
    return []


def contestar(r, boton):
    """Ha dicho que sí o que no a la pregunta. Con el sí queda apuntado y salen
    los avisos: uno a cada rival y uno a cada responsable."""
    _, si, ausente_id, contra = (boton.split(":") + ["", "", ""])[:4]
    with transaction.atomic():
        # Por su móvil: el botón de otro no vale.
        i = (InscritoUTR.objects.select_for_update(of=("self",)).select_related("torneo")
             .filter(pk=ausente_id if ausente_id.isdigit() else 0, telefono=r.telefono).first())
        t = TEXTOS[i.idioma if i else "ES"]
        if i is None or i.torneo.fecha < timezone.localdate():
            return _cierra(r, t["tarde"], "Ha contestado a la pregunta de si juega un partido UTR, pero ya no se puede apuntar.")
        if si != "si":
            return _cierra(r, t["sigue"])
        suyos = list(rivales(i))
        nuevos = [x for x in suyos if str(x.pk) in contra.split(",")
                  and NoPresentado.objects.get_or_create(ausente=i, rival=x)[1]]
        if not nuevos:
            return _cierra(r, t["ya"])
        sin_avisar = []
        for x in nuevos:
            if NoPresentado.objects.filter(ausente=x, rival=i).exists():
                continue  # tampoco iba: no gana nadie
            if x.baja_en:
                sin_avisar.append(x.nombre)
                continue
            _avisar(plantillas.UTR_RIVAL, x.telefono, x.nombre, x.idioma,
                    [x.nombre.split()[0], dia_corto(i.torneo.fecha, x.idioma), i.nombre], i.torneo)
        nombres = _lista([x.nombre for x in nuevos])
        for x in i.torneo.responsables:
            _avisar(plantillas.UTR_RESPONSABLE, x["telefono"], x["nombre"], "ES",
                    [dia_corto(i.torneo.fecha), i.nombre, i.grupo, nombres, bonito(i.telefono)], i.torneo)
        nota = f"Torneo UTR del {i.torneo.fecha:%d/%m}: {i.nombre} no juega contra {nombres}. Confirmado y avisado."
        if sin_avisar:
            falta = f"{_lista(sin_avisar)} no quiere WhatsApp: hay que decirle de otra forma que gana por W.O."
            al_responsable(i, falta)
            nota += f" OJO: {falta}"
        faltan = set(NoPresentado.objects.filter(ausente=i).values_list("rival_id", flat=True))
        quedan = [x.nombre for x in suyos if x.pk not in faltan]
        fin = t["quedan"].format(quedan=_lista(quedan, i.idioma)) if quedan else t["ninguno"]
        return _cierra(r, t["hecho"].format(rivales=_lista([x.nombre for x in nuevos], i.idioma)) + fin, nota)


def _cierra(r, texto, nota=""):
    Recibido.objects.filter(pk=r.pk).update(atendido=not nota, reenviar=bool(nota), nota=nota[:300])
    return Mensaje.objects.create(tipo=T.ASISTENTE, telefono=r.telefono, jugador=r.jugador, texto=texto,
                                  quien=r.nombre_perfil[:40])


# ---------------------------------------------------------------- lo que se manda a todos los inscritos

def a_los_inscritos(torneo, que):
    """La bienvenida o el horario, una vez a cada uno. Devuelve lo que saldría,
    sin guardar: [(inscrito, Mensaje o None, por qué no)]."""
    p = {"bienvenida": plantillas.UTR_BIENVENIDA, "horario": plantillas.UTR_HORARIO}[que]
    filas = []
    for i in torneo.inscritos.order_by("pk"):
        variables, motivo = [i.nombre.split()[0], dia_corto(torneo.fecha, i.idioma)], ""
        if que == "horario":
            suyos = [r.nombre for r in rivales(i)]
            if not (i.hora and i.pista and suyos):
                motivo = "le falta la hora, la pista o el grupo"
            else:
                variables += [f"{i.hora:%H:%M}", i.pista, _lista(suyos, i.idioma)]
        if i.baja_en:
            motivo = "pidió no recibir más mensajes"
        elif not motivo and Mensaje.objects.filter(
                tipo=T.UTR, plantilla=p.nombre, telefono=i.telefono, variables=variables).exclude(
                estado__in=[E.FALLIDO, E.ANULADO, E.SIMULADO]).exists():
            motivo = "ya se le ha mandado"
        m = None if motivo else Mensaje(
            tipo=T.UTR, telefono=i.telefono, quien=i.nombre[:40], plantilla=p.nombre, idioma=i.idioma, variables=variables,
            texto=p.texto(i.idioma, variables), salir_desde=servicio.cuando_toca())
        filas.append((i, m, motivo))
    return filas
