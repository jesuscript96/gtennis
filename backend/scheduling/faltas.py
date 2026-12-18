"""Lo que pasa al apuntar o quitar una falta, venga de donde venga: la pantalla
de Faltas o la conversación de WhatsApp con el entrenador (15/12/2026)."""
from .avisos_corte import avisar, rango_de
from .corte import cerrado, corte
from .models import ESTADOS_EXCLUYENTES, Estado
from .recorte import quitar_dias


def tras_guardar(fila, usuario):
    """Pasado el corte de su día, la falta no entra en la generación: queda
    marcada como tardía y se avisa si había que mover a alguien."""
    desde, hasta = rango_de(fila)
    tardia = cerrado(desde)
    if fila.tardia != tardia:
        fila.tardia = tardia
        fila.save(update_fields=["tardia"])
    if fila.estado in ESTADOS_EXCLUYENTES:
        accion = "falta"
    elif fila.estado == Estado.EXTRA:
        accion = "viene"
    else:
        return
    avisar(fila.jugador, desde, hasta, fila.ambito, accion, usuario, fila.nota)


def quitar(fila, desde, hasta, usuario, avisando=True):
    """Quita de la falta los días de `desde` a `hasta` y devuelve lo que queda.
    ValueError si esos días no están dentro."""
    jugador, ambito, estado = fila.jugador, fila.ambito, fila.estado
    lesion_id, fin = fila.lesion_id, fila.fecha_fin
    quedan = quitar_dias(fila, desde, hasta)
    # «Ha vuelto» (quitar hasta el final) en una falta por lesión: si no le
    # quedan más faltas de esa lesión, la lesión acaba ese día (17/12/2026).
    if lesion_id and hasta >= fin:
        from fisico.lesiones import al_volver
        al_volver(lesion_id, desde, usuario)
    # Tardía es «llegó después del corte de su primer día»: al moverse el
    # primer día puede dejar de serlo.
    for f in quedan:
        tardia = f.created_at >= corte(f.fecha_inicio)
        if f.tardia != tardia:
            f.tardia = tardia
            f.save(update_fields=["tardia"])
    if avisando and estado in ESTADOS_EXCLUYENTES:
        avisar(jugador, desde, hasta, ambito, "quita_falta", usuario)
    return quedan
