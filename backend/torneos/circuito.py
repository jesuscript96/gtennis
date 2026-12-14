"""Quién da el visto bueno a cada jugador apuntado a un torneo (25/11/2026).

El circuito que pidió el club:

1. Head coaches (y dirección) dan de alta los torneos.
2. Los entrenadores apuntan a sus jugadores → PENDIENTE (del head coach).
3. Lo que apunta o mueve un head coach queda «por confirmar» → VALIDADO_COACH.
4. Lo confirman el head coach del grupo, cuando quiera, o dirección → CONFIRMADO.

Hasta el 14/12/2026 el visto bueno final era solo de dirección. Desde entonces
el head coach también confirma a los de su grupo: con su ✓ («Validar») pasan
a confirmados, vengan de un entrenador o los haya apuntado él. Apuntar o
mover sigue dejándolos por confirmar: confirmar es un paso aparte. Lo que
apunta o mueve dirección queda confirmado. Lo «deducido» del Excel viejo
cuenta como pendiente del head coach.

Aparte (14/12/2026), el TORNEO se valida, porque a muchos al final no se va: el
que da de alta un head coach queda «por validar» hasta que lo valida cualquier
head coach o dirección (`validar_torneo`). Son cosas independientes: se puede
confirmar a un jugador en un torneo por validar y al revés. A la familia le
sale confirmado solo con las dos (`confirmado`).
"""
from django.utils import timezone

from academy.permissions import es_coach, es_coordinador_tardes, es_direccion

from .models import Participante, Torneo

C = Participante.Certeza
# Orden del circuito: cuanto más alto, más vistos buenos lleva.
ALTURA = {C.DEDUCIDO: 0, C.PENDIENTE: 0, C.VALIDADO_COACH: 1, C.CONFIRMADO: 2}


def hace_de_head_coach(user):
    """Los head coaches y quien coordina Competición de tardes, que hace de
    head coach de esos jugadores (25/11/2026). Dirección no: va por encima."""
    return not es_direccion(user) and (es_coach(user) or es_coordinador_tardes(user))


def certeza_de(user):
    """Dónde queda lo que apunta o mueve `user`: dirección lo deja confirmado,
    el head coach (o quien coordina tardes), por confirmar, y el entrenador,
    pendiente."""
    if es_direccion(user):
        return C.CONFIRMADO
    if hace_de_head_coach(user):
        return C.VALIDADO_COACH
    return C.PENDIENTE


def tope_de(user):
    """Hasta dónde sube lo que valida `user` (14/12/2026): dirección y el head
    coach confirman; el entrenador no valida."""
    if es_direccion(user) or hace_de_head_coach(user):
        return C.CONFIRMADO
    return C.PENDIENTE


def espera_a(certeza):
    """A qué espera: «head_coach» (apuntado por un entrenador), «confirmar»
    (por confirmar: lo confirma su head coach o dirección) o None (ya
    confirmado)."""
    altura = ALTURA.get(certeza, 0)
    return None if altura >= 2 else "confirmar" if altura == 1 else "head_coach"


def marcar(p, user, certeza=None):
    """Pone a `p` en la altura de `user` (o en `certeza`) y apunta quién y
    cuándo. No guarda. Devuelve los campos tocados."""
    certeza = certeza or certeza_de(user)
    ahora = timezone.now()
    p.certeza = certeza
    campos = ["certeza"]
    if certeza == C.VALIDADO_COACH:
        p.validado_coach_por, p.validado_coach_en = user, ahora
        p.confirmado_por, p.confirmado_en = None, None
        campos += ["validado_coach_por", "validado_coach_en", "confirmado_por", "confirmado_en"]
    elif certeza == C.CONFIRMADO:
        p.confirmado_por, p.confirmado_en = user, ahora
        campos += ["confirmado_por", "confirmado_en"]
    return campos


def puede_subir(p, user):
    """¿Puede `user` confirmar a `p`? Si aún no está confirmado y `user` es
    head coach o dirección (el grupo lo mira quien llama)."""
    tope = tope_de(user)
    return tope != C.PENDIENTE and ALTURA.get(p.certeza, 0) < ALTURA[tope]


def confirmar(p, user):
    """El visto bueno final de `user` a `p`. No guarda. Devuelve los campos
    tocados."""
    return marcar(p, user, tope_de(user))


# --- El torneo (14/12/2026) -------------------------------------------------

def estado_al_crear(user, pedido=None):
    """Con qué estado nace un torneo: cancelado si se pide; el de dirección,
    validado (o por validar, si lo elige); el de un head coach, por validar."""
    E = Torneo.Estado
    if pedido == E.CANCELADO:
        return E.CANCELADO
    if es_direccion(user):
        return pedido or E.VALIDADO
    return E.POR_VALIDAR


def validar_torneo(t, user):
    """Deja `t` validado por `user`. No guarda. Devuelve los campos tocados."""
    t.estado = Torneo.Estado.VALIDADO
    t.validado_por, t.validado_en = user, timezone.now()
    return ["estado", "validado_por", "validado_en", "updated_at"]


def confirmado(p):
    """Para la familia: el jugador confirmado y el torneo validado."""
    return p.certeza == C.CONFIRMADO and p.torneo.estado == Torneo.Estado.VALIDADO
