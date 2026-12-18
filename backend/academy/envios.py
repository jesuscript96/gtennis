"""A quién se le manda cada cosa: a los padres, al jugador o a los dos
(18/12/2026).

En la ficha están los contactos de los padres (`email`, el segundo correo de
`DatosInforme`, `telefono` y `telefono_2`) y los del jugador (`email_jugador` y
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
CONTACTOS = ("email", "email_2", "telefono", "telefono_2", "email_jugador", "telefono_jugador")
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


def con_contactos(user, base):
    """De `base`, los jugadores cuyos correos y teléfonos ve y cambia: los
    mismos que su ficha."""
    if es_direccion(user) or es_administracion(user):
        return base
    suyos = Q(pk__in=[])
    if es_coordinador_tardes(user):
        suyos |= Q(escuela__solo_informes=True)
    if es_coach(user):
        # Las altas sin entrenador las ven todos los head coaches; los de tardes
        # nunca tienen entrenador en Grupos y no por eso son de todos.
        de_grupos = Jugador.objects.exclude(escuela__solo_informes=True, entrenador_responsable=None)
        suyos |= Q(pk__in=jugadores_visibles(user, base=de_grupos).values("pk"))
    return base.filter(suyos)


def elegibles(user, base):
    """De `base`, aquellos de los que decide a quién va cada cosa: además, los
    que gestiona como entrenador y los de tardes a los que hace el informe."""
    suyos = Q(pk__in=con_contactos(user, Jugador.objects.all()).values("pk"))
    suyos |= Q(pk__in=Jugador.objects.filter(asignacion_informe__evaluador=user).values("pk"))
    ent = getattr(user, "entrenador", None)
    if ent is not None:
        suyos |= Q(pk__in=Jugador.objects.filter(Q(entrenador_responsable=ent) | Q(cogestores=ent)).values("pk"))
    return base.filter(suyos)


def puede_contactos(user, jugador):
    return con_contactos(user, Jugador.objects.filter(pk=jugador.pk)).exists()


def puede_elegir(user, jugador):
    return elegibles(user, Jugador.objects.filter(pk=jugador.pk)).exists()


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


def leer(jugador, ve_contactos):
    datos = getattr(jugador, "datos_informe", None)
    valores = {c: getattr(jugador, c) for c in CONTACTOS if c != "email_2"}
    valores["email_2"] = datos.email_2 if datos else ""
    return {
        "jugador": jugador.pk, "nombre": jugador.nombre,
        **{c: getattr(jugador, c) for c in ELECCION},
        "hay": {
            "padres": {"correo": bool(valores["email"] or valores["email_2"]),
                       "telefono": bool(valores["telefono"] or valores["telefono_2"])},
            "jugador": {"correo": bool(valores["email_jugador"]), "telefono": bool(valores["telefono_jugador"])},
        },
        "contactos": valores if ve_contactos else None,
    }


def lista(user):
    """La pestaña «Contactos y envíos» de Jugadores: los que reciben informes o
    calendarios y de los que `user` puede elegir."""
    from evaluaciones.informes import circuito_de
    from whatsapp.views import jugadores_con_familia

    todos = list(elegibles(user, jugadores_con_familia()))
    ve = set(con_contactos(user, Jugador.objects.filter(pk__in=[j.pk for j in todos])).values_list("pk", flat=True))
    return [{
        **leer(j, j.pk in ve), "circuito": circuito_de(j),
        "entrenador": j.entrenador_responsable.nombre if j.entrenador_responsable_id else "",
    } for j in todos]
