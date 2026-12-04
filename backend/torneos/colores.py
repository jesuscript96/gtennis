"""El grupo de color de cada jugador en los torneos (04/12/2026): el del head
coach que lleva a su entrenador en Grupos (Dani amarillo, Pablo turquesa,
Santi naranja). Los bloques sin color (los que abarcan a todos) no cuentan."""


def mapa_colores():
    """{id de entrenador: color} de los grupos de gestión."""
    from academy.models import Coach

    mapa = {}
    for c in Coach.objects.filter(activo=True).exclude(color="").prefetch_related("entrenadores"):
        for e in c.entrenadores.all():
            mapa.setdefault(e.id, c.color)
    return mapa


def color_de(jugador, mapa):
    """El color del grupo del jugador (por su responsable o quien comparte su
    gestión), o None."""
    if jugador is None:
        return None
    ids = [jugador.entrenador_responsable_id, *(e.id for e in jugador.cogestores.all())]
    return next((mapa[i] for i in ids if i in mapa), None)


def color_de_usuario(user, mapa=None):
    """El grupo de quien mira: el suyo si es head coach con color; el de su
    head coach si es entrenador; None si no tiene (dirección)."""
    coach = getattr(user, "coach", None)
    if coach is not None and coach.activo and coach.color:
        return coach.color
    ent = getattr(user, "entrenador", None)
    if ent is None:
        return None
    return (mapa if mapa is not None else mapa_colores()).get(ent.id)


def grupos():
    """Los grupos de color que hay, con el nombre de su head coach."""
    from academy.models import Coach

    vistos, out = set(), []
    for c in Coach.objects.filter(activo=True).exclude(color="").order_by("nombre"):
        if c.color not in vistos:
            vistos.add(c.color)
            out.append({"color": c.color, "head_coach": c.nombre})
    return out
