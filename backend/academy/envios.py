"""A quién se le manda cada cosa: a los padres, al jugador o a los dos
(18/12/2026).

En la ficha están los contactos de los padres (`email`, el segundo correo de
`DatosInforme` y `telefono`) y los del jugador (`email_jugador` y
`telefono_jugador`). Lo que había antes de esa fecha se da por hecho que es de
los padres. Los informes y los calendarios se eligen por separado y, si nadie
dice nada, van a los padres.

Lo elige el entrenador del jugador, su head coach, quien coordina tardes,
dirección y Administración. Los correos y teléfonos no se los enseña al
entrenador, que no gestiona la ficha: solo si están puestos o no."""
from django.db.models import Q

from rest_framework.exceptions import PermissionDenied

from .models import Jugador
from .permissions import es_administracion, es_coach, es_coordinador_tardes, es_direccion
from .scope import jugadores_visibles

E = Jugador.Envio
INFORMES, CALENDARIOS = "informes", "calendarios"
CONTACTOS = ("email", "email_2", "telefono", "email_jugador", "telefono_jugador")
ELECCION = ("informes_a", "calendarios_a")


def quienes(jugador, que):
    """{"PADRES"}, {"JUGADOR"} o los dos: a quién va `que` (informes o calendarios)."""
    elegido = getattr(jugador, f"{que}_a")
    return {E.PADRES, E.JUGADOR} if elegido == E.AMBOS else {elegido}


def a_padres(jugador, que):
    return E.PADRES in quienes(jugador, que)


def al_jugador(jugador, que):
    return E.JUGADOR in quienes(jugador, que)


def falta_correo(jugador, que):
    """Qué correo falta, para decirlo en un aviso."""
    return "correo de la familia" if a_padres(jugador, que) else "correo del jugador (se le envía a él)"


def puede_contactos(user, jugador):
    """Ve y cambia sus correos y teléfonos: los mismos que su ficha."""
    from torneos.serializers import es_de_tardes

    if es_direccion(user) or es_administracion(user):
        return True
    if es_coordinador_tardes(user) and es_de_tardes(jugador):
        return True
    return es_coach(user) and jugadores_visibles(user, base=Jugador.objects.all()).filter(pk=jugador.pk).exists()


def puede_elegir(user, jugador):
    """Decide a quién va cada cosa: además, el entrenador que lo gestiona y el
    que le hace el informe de tardes."""
    if puede_contactos(user, jugador):
        return True
    ent = getattr(user, "entrenador", None)
    suyo = Q(asignacion_informe__evaluador=user)
    if ent is not None:
        suyo |= Q(entrenador_responsable=ent) | Q(cogestores=ent)
    return Jugador.objects.filter(suyo, pk=jugador.pk).exists()


def guardar(jugador, cambios, request):
    """`cambios`: a quién va cada cosa y, quien puede verlos, también los
    correos y teléfonos. Lo guarda la misma ficha, así que los informes
    aprobados y sin enviar cambian de destinatario a la vez."""
    from .serializers import JugadorSerializer

    if any(c in cambios for c in CONTACTOS) and not puede_contactos(request.user, jugador):
        raise PermissionDenied("Los correos y teléfonos los cambian su head coach, dirección y Administración.")
    ficha = JugadorSerializer(jugador, partial=True, context={"request": request},
                              data={c: cambios[c] for c in (*ELECCION, *CONTACTOS) if c in cambios})
    ficha.is_valid(raise_exception=True)
    return ficha.save()


def leer(jugador, user):
    datos = getattr(jugador, "datos_informe", None)
    valores = {c: getattr(jugador, c) for c in CONTACTOS if c != "email_2"}
    valores["email_2"] = datos.email_2 if datos else ""
    ve = puede_contactos(user, jugador)
    return {
        "jugador": jugador.pk, "nombre": jugador.nombre,
        **{c: getattr(jugador, c) for c in ELECCION},
        "opciones": [{"v": v, "nombre": n} for v, n in Jugador.Envio.choices],
        "hay": {
            "padres": {"correo": bool(valores["email"] or valores["email_2"]), "telefono": bool(valores["telefono"])},
            "jugador": {"correo": bool(valores["email_jugador"]), "telefono": bool(valores["telefono_jugador"])},
        },
        "contactos": valores if ve else None,
    }
