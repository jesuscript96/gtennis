"""En torneos, el nombre de un jugador es el de su ficha (10/12/2026).

Al apuntarle se copiaba el nombre que tenía entonces, y si después se
corregía la ficha el calendario seguía enseñando el viejo (la página y el PDF
del jugador y el correo del día 1 ya iban con el de la ficha). Ahora, al
guardar la ficha se ponen al día sus inscripciones, y lo que se enseña sale
siempre de la ficha. Los que se apuntaron escribiendo el nombre, sin ficha,
siguen con lo que se escribió.
"""
from .models import Participante

LARGO = Participante._meta.get_field("nombre").max_length


def nombre_visible(participante):
    """El de la ficha si la tiene; si no, el que se escribió al apuntarle."""
    j = participante.jugador
    return j.nombre if j is not None else participante.nombre


def poner_al_dia(jugador):
    """Las inscripciones de `jugador` pasan a llevar el nombre de su ficha.
    Si en un torneo ya hay otra fila con ese nombre (alguien apuntado a mano
    con el mismo nombre), esa inscripción se queda como estaba: el nombre no
    puede repetirse dentro de un torneo. Devuelve cuántas ha cambiado."""
    nombre = jugador.nombre[:LARGO]
    pendientes = list(Participante.objects.filter(jugador=jugador).exclude(nombre=nombre)
                      .values_list("id", "torneo_id"))
    if not pendientes:
        return 0
    ocupados = set(Participante.objects.filter(torneo_id__in={t for _, t in pendientes}, nombre=nombre)
                   .values_list("torneo_id", flat=True))
    ids = []
    for pid, tid in pendientes:
        if tid not in ocupados:
            ocupados.add(tid)
            ids.append(pid)
    return Participante.objects.filter(id__in=ids).update(nombre=nombre)


def al_guardar_jugador(sender, instance, created=False, update_fields=None, raw=False, **kwargs):
    """`post_save` de la ficha: si ha podido cambiar el nombre, al día."""
    if created or raw:
        return
    if update_fields is not None and "nombre" not in update_fields:
        return
    poner_al_dia(instance)
