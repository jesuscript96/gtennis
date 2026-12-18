"""Cómo una falta por lesión se convierte en una lesión (17/12/2026).

- Un entrenador apunta una falta con motivo «Lesión» a un jugador de Alto
  rendimiento. Si el jugador ya tiene una lesión que cubre ese día (o una
  abierta), la falta se suma a ella sin avisar a nadie: los entrenadores
  apuntan día a día y una lesión son muchas faltas. Si no, se abre una lesión
  «por especificar» y se avisa al fisio. Una abierta cuya última falta acabó
  hace más de una semana ya no cuenta: el jugador volvió y nadie lo marcó.
- Si la falta deja de ser por lesión o se borra, y la lesión aún no estaba
  especificada y se queda sin faltas, la lesión desaparece (era un error).
  Una lesión ya especificada no se toca.
- La lesión acaba cuando el jugador vuelve a entrenar: lo dice el entrenador
  o el fisio desde la lesión, o «Ha vuelto» en su falta.
"""
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from scheduling.models import AusenciaJugador, SubtipoAusencia

from .models import Lesion

DIAS_RECAIDA = 60
# Días sin falta por lesión a partir de los que se entiende que volvió.
HUECO = 7


def es_alto_rendimiento(jugador):
    from evaluaciones.models import circuito_de
    return circuito_de(jugador) == "alto_rendimiento"


def lesion_que_cubre(jugador_id, desde, hasta):
    """La lesión del jugador en esas fechas, o su lesión abierta."""
    qs = Lesion.objects.filter(jugador_id=jugador_id)
    cubre = (qs.filter(fecha_inicio__lte=hasta)
             .filter(Q(fecha_alta__isnull=True) | Q(fecha_alta__gt=desde))
             .order_by("-fecha_inicio", "-id").first())
    return cubre or qs.filter(fecha_alta__isnull=True).order_by("-fecha_inicio", "-id").first()


def cerrar_si_ya_volvio(lesion, falta):
    """Si la lesión sigue abierta pero su última falta acabó más de `HUECO`
    días antes de esta, el jugador ya había vuelto: se cierra el día después.
    Devuelve True si la ha cerrado. Las que no tienen faltas (abiertas a mano)
    no se tocan."""
    if not lesion.abierta:
        return False
    fin = (lesion.faltas.exclude(pk=falta.pk).order_by("-fecha_fin")
           .values_list("fecha_fin", flat=True).first())
    if fin is None or (falta.fecha_inicio - fin).days <= HUECO:
        return False
    lesion.fecha_alta = fin + timedelta(days=1)
    lesion.save(update_fields=["fecha_alta", "actualizada"])
    return True


def _quien(falta):
    if falta.creada_por_id:
        return falta.creada_por.get_full_name() or falta.creada_por.username
    if falta.declarada_por_id:
        return falta.declarada_por.nombre
    return "Alguien"


def avisar_fisio(lesion, falta=None):
    from academy.models import Aviso
    from academy.permissions import usuarios_fisio

    quien = _quien(falta) if falta is not None else "El equipo físico"
    titulo = f"Lesión por especificar: {lesion.jugador.nombre}"
    mensaje = (f"{quien} ha apuntado una falta por lesión de {lesion.jugador.nombre} desde el "
               f"{lesion.fecha_inicio:%d/%m/%Y}. Especifícala en Físico › Lesiones.")
    for u in usuarios_fisio():
        Aviso.objects.create(usuario=u, tipo=Aviso.Tipo.GENERAL, titulo=titulo[:160], mensaje=mensaje)


def al_guardar_falta(falta):
    """Lo llama la señal `post_save` de cada falta."""
    if falta.subtipo == SubtipoAusencia.LESION:
        if falta.lesion_id:
            lesion = falta.lesion
            # Una falta anterior al inicio lo adelanta mientras nadie la haya especificado.
            if falta.fecha_inicio < lesion.fecha_inicio and lesion.estado == Lesion.Estado.POR_ESPECIFICAR:
                Lesion.objects.filter(pk=lesion.pk).update(fecha_inicio=falta.fecha_inicio)
            return
        if not es_alto_rendimiento(falta.jugador):
            return
        lesion = lesion_que_cubre(falta.jugador_id, falta.fecha_inicio, falta.fecha_fin)
        if lesion is not None and cerrar_si_ya_volvio(lesion, falta):
            lesion = None
        nueva = lesion is None
        if nueva:
            lesion = Lesion.objects.create(jugador_id=falta.jugador_id, fecha_inicio=falta.fecha_inicio,
                                           origen=Lesion.Origen.FALTA, creada_por_id=falta.creada_por_id)
        elif falta.fecha_inicio < lesion.fecha_inicio:
            Lesion.objects.filter(pk=lesion.pk).update(fecha_inicio=falta.fecha_inicio)
        AusenciaJugador.objects.filter(pk=falta.pk).update(lesion=lesion)
        falta.lesion = lesion
        if nueva:
            avisar_fisio(lesion, falta)
    elif falta.lesion_id:
        lesion_id = falta.lesion_id
        AusenciaJugador.objects.filter(pk=falta.pk).update(lesion=None)
        falta.lesion = None
        limpiar(lesion_id)


def limpiar(lesion_id):
    """Quita una lesión que salió de una falta, sigue por especificar y ya no
    tiene faltas: la falta era un error o se cambió de motivo."""
    if lesion_id is None:
        return
    (Lesion.objects.filter(pk=lesion_id, estado=Lesion.Estado.POR_ESPECIFICAR)
     .exclude(origen=Lesion.Origen.A_MANO).filter(faltas__isnull=True).delete())


def al_volver(lesion_id, desde, usuario=None):
    """«Ha vuelto» en una falta de la lesión: si no le quedan faltas desde ese
    día, la lesión acaba ese día."""
    lesion = Lesion.objects.filter(pk=lesion_id, fecha_alta__isnull=True).first()
    if lesion is None or lesion.faltas.filter(fecha_fin__gte=desde).exists():
        return None
    lesion.fecha_alta = max(desde, lesion.fecha_inicio)
    lesion.alta_por = usuario
    lesion.save(update_fields=["fecha_alta", "alta_por", "actualizada"])
    return lesion


def dias_sin_entrenar(lesion, hasta=None):
    """Días (de lunes a sábado) con falta de esta lesión hasta `hasta` (hoy).
    Media jornada cuenta como un día."""
    hasta = hasta or timezone.localdate()
    dias = set()
    for f in lesion.faltas.all():
        d = f.fecha_inicio
        while d <= min(f.fecha_fin, hasta):
            if d.weekday() != 6:
                dias.add(d)
            d += timedelta(days=1)
    return len(dias)


def duracion(lesion, hoy=None):
    """Días desde que empezó hasta que volvió a entrenar (o hasta hoy)."""
    fin = lesion.fecha_alta or (hoy or timezone.localdate())
    return max((fin - lesion.fecha_inicio).days, 0)


def posible_recaida(lesion):
    """La lesión anterior en la misma zona y lado que acabó poco antes."""
    if not lesion.zona_id:
        return None
    qs = (Lesion.objects.filter(jugador_id=lesion.jugador_id, zona_id=lesion.zona_id,
                                fecha_alta__isnull=False, fecha_alta__lte=lesion.fecha_inicio,
                                fecha_alta__gte=lesion.fecha_inicio - timedelta(days=DIAS_RECAIDA))
          .exclude(pk=lesion.pk))
    if lesion.lado and lesion.lado != Lesion.Lado.AMBOS:
        qs = qs.filter(lado__in=[lesion.lado, Lesion.Lado.AMBOS, ""])
    return qs.order_by("-fecha_alta").first()
