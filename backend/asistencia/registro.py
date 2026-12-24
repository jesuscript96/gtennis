"""Guarda cómo quedó cada día de entreno y lo pone al día si se corrige.

Cada noche, a las 21:00, el programador guarda el día (`guardar_pendientes`):
quién entrenó y en qué pista, quién faltó y por qué, quién se quedó sin pista
y qué hizo cada entrenador. A quién le tocaba venir se decide en ese momento,
con los horarios de ese día, y no se vuelve a calcular: cambiar mañana el
horario de un jugador no cambia lo que pasó hoy.

Lo que sí se pone al día (`refrescar`) es lo que se corrige de verdad: una
falta apuntada tarde, una quitada, o una pista tocada a mano. En el club pasa
hasta dos semanas después. Cada corrección deja su línea en `CambioDia`.

Los avisos de que algo ha cambiado llegan por señales (`asistencia.apps`) y
por `scheduling.historial`. Dentro de una petición se juntan y se resuelven al
acabar (`asistencia.middleware`), para que partir una falta en dos no parezca
quitarla y volverla a poner, y para saber quién lo hizo.
"""
import logging
from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, time, timedelta

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from academy.models import Entrenador, HorarioEntrenador, Jugador, Turno, VacacionesEntrenador
from scheduling.corte import corte, lunes_y_dia
from scheduling.models import (
    ESTADOS_EXCLUYENTES, Asignacion, AvisoBanquillo, ConfiguracionMotor, Estado,
    QuitadoAMano, Semana,
)
from scheduling.satelites import Usados

from .models import CambioDia, DiaGuardado, SesionEntrenador, SesionJugador

log = logging.getLogger(__name__)

# La primera semana que se llevó entera en la app. Las de antes eran pruebas.
INICIO = date(2026, 9, 28)
# La última clase acaba a las 17:30; a esta hora ya se ha apuntado casi todo.
HORA = time(21, 0)
# Días que se repasan cada noche, por si algo cambió sin pasar por la app.
REPASO = 14

J, E = SesionJugador.Estado, SesionEntrenador.Estado
BLOQUE = {"MANANA": "mañana", "TARDE": "tarde"}

_lote = ContextVar("asistencia_lote", default=None)


# --- Cuándo ---------------------------------------------------------------

def terminado(fecha, ahora=None):
    ahora = timezone.localtime(ahora)
    return fecha < ahora.date() or (fecha == ahora.date() and ahora.time() >= HORA)


def guardar_pendientes(ahora=None):
    """Guarda los días ya terminados que faltan. Si el programador estuvo
    parado, los recupera. Devuelve las fechas guardadas."""
    ahora = timezone.localtime(ahora)
    con_cuadrante = {
        lunes + timedelta(days=dia)
        for lunes, dia in Asignacion.objects.filter(
            semana__fecha_inicio__gte=INICIO - timedelta(days=6),
        ).values_list("semana__fecha_inicio", "dia").distinct()
    }
    hechos = set(DiaGuardado.objects.values_list("fecha", flat=True))
    out = []
    for fecha in sorted(con_cuadrante - hechos):
        if fecha < INICIO or not terminado(fecha, ahora):
            continue
        # Más de una semana tarde ya no es ponerse al día: los horarios han
        # podido cambiar desde entonces.
        if guardar(fecha, reconstruido=fecha < ahora.date() - timedelta(days=7)):
            out.append(fecha)
    return out


def repasar(ahora=None):
    """El repaso de cada noche de los últimos días. Devuelve cuántos cambian."""
    desde = timezone.localtime(ahora).date() - timedelta(days=REPASO)
    return sum(refrescar(d) for d in DiaGuardado.objects.filter(fecha__gte=desde))


# --- Guardar y poner al día ------------------------------------------------

def guardar(fecha, reconstruido=False):
    """La primera foto del día, o None si ya estaba o no hubo cuadrante."""
    lunes, n = lunes_y_dia(fecha)
    semana = Semana.objects.filter(fecha_inicio=lunes).first()
    if semana is None or not Asignacion.objects.filter(semana=semana, dia=n).exists():
        return None
    try:
        with transaction.atomic():
            dia = DiaGuardado.objects.create(fecha=fecha, reconstruido=reconstruido)
            jugadores, entrenadores = _calcular(dia, semana)
            SesionJugador.objects.bulk_create(jugadores)
            SesionEntrenador.objects.bulk_create(entrenadores)
    except IntegrityError:
        return None
    return dia


@transaction.atomic
def refrescar(dia, usuario=None):
    """Pone al día lo corregido. Devuelve True si algo ha cambiado."""
    dia = DiaGuardado.objects.select_for_update().get(pk=dia.pk)
    lunes, n = lunes_y_dia(dia.fecha)
    semana = Semana.objects.filter(fecha_inicio=lunes).first()
    antes_j, antes_e = list(dia.jugadores.all()), list(dia.entrenadores.all())
    # El cuadrante de ese día ha desaparecido entero: no es una corrección, y
    # lo guardado es lo único que queda.
    if semana is None or not Asignacion.objects.filter(semana=semana, dia=n).exists():
        return False
    ahora_j, ahora_e = _calcular(dia, semana, antes_j, antes_e)
    # Las filas de fichas borradas se quedan como están.
    vivas_j = [r for r in antes_j if r.jugador_id]
    vivas_e = [r for r in antes_e if r.entrenador_id]
    if _igual(vivas_j, ahora_j) and _igual(vivas_e, ahora_e):
        return False
    textos = _satelite_indicado(vivas_j, ahora_j, vivas_e, ahora_e)
    textos += (_diferencias(vivas_j, ahora_j, "jugador_id", _txt_jugador)
              + _diferencias(vivas_e, ahora_e, "entrenador_id", _txt_entrenador))
    dia.jugadores.filter(jugador__isnull=False).delete()
    dia.entrenadores.filter(entrenador__isnull=False).delete()
    SesionJugador.objects.bulk_create(ahora_j)
    SesionEntrenador.objects.bulk_create(ahora_e)
    apuntar(dia, textos, usuario)
    return True


def apuntar(dia, textos, usuario=None):
    usuario = usuario if getattr(usuario, "is_authenticated", False) else None
    CambioDia.objects.bulk_create([
        CambioDia(dia=dia, usuario=usuario, texto=t[:400],
                  quien=(usuario.get_full_name() or usuario.username) if usuario else "")
        for t in textos])


# --- Qué ha cambiado -------------------------------------------------------

@contextmanager
def agrupar(usuario=lambda: None):
    """Junta lo que se toque dentro y lo resuelve al salir, una vez.
    `usuario` se pregunta al final: es cuando ya se sabe quién ha entrado."""
    pendientes = []
    marca = _lote.set(pendientes)
    try:
        yield
    finally:
        _lote.reset(marca)
        _resolver(pendientes, usuario)


def tocado(desde, hasta, jugador_id=None, entrenador_id=None):
    """Algo que afecta a esos días ha cambiado. De hoy en adelante no hay nada
    guardado, así que solo importa lo pasado."""
    if desde > timezone.localdate():
        return
    pendientes = _lote.get()
    if pendientes is None:
        _resolver([(desde, hasta, jugador_id, entrenador_id)], lambda: None)
    else:
        pendientes.append((desde, hasta, jugador_id, entrenador_id))


def tocada_semana(semana_id):
    """Se ha movido algo del cuadrante de esa semana."""
    lunes = Semana.objects.filter(pk=semana_id).values_list("fecha_inicio", flat=True).first()
    if lunes:
        tocado(lunes, lunes + timedelta(days=5))


def _resolver(pendientes, usuario):
    """Que el registro falle no puede tumbar lo que el usuario estaba haciendo:
    el repaso de la noche lo recoge."""
    if not pendientes:
        return
    try:
        dias = DiaGuardado.objects.none()
        for desde, hasta, jugador_id, entrenador_id in pendientes:
            q = DiaGuardado.objects.filter(fecha__range=(desde, hasta))
            if jugador_id:
                q = q.filter(jugadores__jugador_id=jugador_id)
            if entrenador_id:
                q = q.filter(entrenadores__entrenador_id=entrenador_id)
            dias = dias | DiaGuardado.objects.filter(pk__in=q.values("pk"))
        quien = usuario()
        for dia in dias.distinct():
            refrescar(dia, quien)
    except Exception:  # noqa: BLE001
        log.exception("No se ha podido poner al día el registro de asistencia")


# --- El cálculo -------------------------------------------------------------

def _calcular(dia, semana, antes_j=None, antes_e=None):
    """Las filas del día con el cuadrante y las faltas de ahora.

    Sin `antes`, a quién le tocaba venir sale de los horarios; con `antes`, de
    lo que se guardó aquella noche."""
    from engine.service import _overrides
    from scheduling.festivos import bloques_abiertos

    n = dia.fecha.weekday()
    asignadas = list(
        Asignacion.objects.filter(semana=semana, dia=n)
        .select_related("jugador__division", "jugador__escuela", "entrenador",
                        "turno", "pista__sede")
        .order_by("turno__orden", "pista__sede__es_satelite", "pista__numero", "id"))
    faltas = _Faltas(_overrides(semana, n), dia.fecha)
    # En un festivo no le toca a nadie: cuenta solo quien se puso a mano.
    abiertos = bloques_abiertos(dia.fecha)
    satelites = Usados(dia.fecha, dia.fecha)

    def sede(a):
        return satelites.nombre(dia.fecha, a.turno.bloque, a.pista) or a.pista.sede.nombre
    jugadores = _jugadores(dia, semana, asignadas, faltas, antes_j, abiertos, sede)
    entrenadores = _entrenadores(dia, asignadas, jugadores, antes_j, antes_e, abiertos, sede)
    return jugadores, entrenadores


class _Faltas:
    """La falta que manda para un jugador en una franja, si la hay."""

    def __init__(self, overrides, fecha):
        self.overrides, self.fecha = overrides, fecha

    def en(self, jugador_id, turno):
        from engine.service import override_efectivo

        d = override_efectivo(self.overrides, jugador_id, turno, self.fecha)
        return d if d is not None and d.estado in ESTADOS_EXCLUYENTES else None

    def en_todas(self, jugador_id, turnos):
        suyas = [self.en(jugador_id, t) for t in turnos]
        return suyas[0] if suyas and all(suyas) else None

    @staticmethod
    def campos(d):
        autor = getattr(d, "creada_por", None)
        declarada = getattr(d, "declarada_por", None)
        motivo = d.get_subtipo_display() if d.subtipo else (
            "Ausencia" if d.estado == Estado.AUSENCIA_JUGADOR else d.get_estado_display())
        # La marca `tardia` de una falta larga mira solo su primer día; aquí
        # importa si llegó tarde a ESTE día.
        return {
            "motivo": motivo, "nota": d.nota,
            "apuntada_por": (autor.get_full_name() or autor.username) if autor
            else declarada.nombre if declarada else "",
        }

    def tardia(self, d):
        creada = getattr(d, "created_at", None)
        return bool(creada and creada >= corte(self.fecha)) or (creada is None and d.tardia)


def _jugadores(dia, semana, asignadas, faltas, antes, abiertos, sede):
    fecha, n = dia.fecha, dia.fecha.weekday()
    turnos = {t.codigo: t for t in Turno.objects.all()}
    fichas = {}   # jugador_id -> los datos suyos que se copian en la fila
    toca = {}     # (jugador_id, bloque) -> franjas que le tocaban

    if antes is None:
        from engine.service import franjas_que_tocan

        # Los de baja desde entonces también estaban (al guardar atrasado).
        candidatos = Jugador.objects.filter(
            Q(activo=True) | Q(fecha_baja__gte=fecha, escuela__solo_informes=False)
            | Q(fecha_baja__gte=fecha, escuela__isnull=True),
        ).select_related("division", "escuela")
        for j, suyas in franjas_que_tocan(semana, n, candidatos, abiertos):
            fichas[j.id] = _ficha(j)
            for t, _estado, _falta in suyas:
                toca.setdefault((j.id, t.bloque), []).append(t)
        invitados = set(Jugador.objects.filter(invitaciones__isnull=False)
                        .values_list("id", flat=True))
        for jid in fichas:
            fichas[jid]["invitado"] = jid in invitados
    else:
        invitados = None
        for r in antes:
            if not r.jugador_id:
                continue
            fichas[r.jugador_id] = {"nombre": r.nombre, "division": r.division,
                                    "escuela": r.escuela, "invitado": r.invitado}
            if r.esperado and r.bloque in abiertos:
                suyas = [turnos[c] for c in r.turno.split("/") if c in turnos]
                toca.setdefault((r.jugador_id, r.bloque), []).extend(suyas)

    nombre_entrenador = {
        (r.jugador_id, r.turno): r.entrenador_nombre for r in antes or ()
        if not r.entrenador_id and r.entrenador_nombre}

    filas, hechas, cubiertos = [], defaultdict(int), set()
    for a in asignadas:
        ficha = fichas.get(a.jugador_id)
        if ficha is None:
            ficha = fichas[a.jugador_id] = _ficha(a.jugador)
            ficha["invitado"] = (a.jugador.invitaciones.exists() if invitados is None
                                 else a.jugador_id in invitados)
        falta = faltas.en(a.jugador_id, a.turno)
        ini, fin = a.turno.horas(fecha)
        filas.append(SesionJugador(
            dia=dia, jugador_id=a.jugador_id, **ficha,
            bloque=a.turno.bloque, turno=a.turno.codigo, hora_inicio=ini, hora_fin=fin,
            esperado=(a.jugador_id, a.turno.bloque) in toca,
            estado=J.FALTA if falta else J.ENTRENA,
            tardia=faltas.tardia(falta) if falta else False,
            sede=sede(a), pista=a.pista.numero, superficie=a.pista.superficie,
            entrenador_id=a.entrenador_id,
            entrenador_nombre=a.entrenador.nombre if a.entrenador
            else nombre_entrenador.get((a.jugador_id, a.turno.codigo), ""),
            **(faltas.campos(falta) if falta else {}),
        ))
        hechas[a.jugador_id] += 1
        cubiertos.add((a.jugador_id, a.turno.bloque))

    # Los que no están en el cuadrante y les tocaba: con falta, o sin pista.
    quitados = set(QuitadoAMano.objects.filter(semana=semana, dia=n)
                   .values_list("jugador_id", "turno__bloque"))
    avisos = {(a.jugador_id, a.bloque): a.motivo
              for a in AvisoBanquillo.objects.filter(semana=semana, dia=n)}
    tope_club = ConfiguracionMotor.get_solo().sesiones_dia_max_default
    topes = dict(Jugador.objects.filter(sesiones_dia_max__isnull=False)
                 .values_list("id", "sesiones_dia_max"))
    sueltas = defaultdict(list)
    for (jid, bloque), suyas in toca.items():
        if (jid, bloque) in cubiertos:
            continue
        suyas = sorted({t.id: t for t in suyas}.values(), key=lambda t: t.orden)
        falta = faltas.en_todas(jid, suyas)
        motivo = {} if falta is None else faltas.campos(falta)
        if falta is None:
            motivo["motivo"] = avisos.get((jid, bloque), "") or (
                "Quitado a mano del cuadrante" if (jid, bloque) in quitados else "")
        sueltas[jid].append(SesionJugador(
            dia=dia, jugador_id=jid, **fichas[jid], bloque=bloque,
            turno="/".join(t.codigo for t in suyas)[:30],
            estado=J.FALTA if falta else J.SIN_PISTA,
            tardia=faltas.tardia(falta) if falta else False, **motivo,
        ))
    for jid, suyas in sueltas.items():
        # Quien entrena una vez al día no se pierde dos sesiones por faltar.
        quedan = topes.get(jid, tope_club) - hechas[jid]
        suyas.sort(key=lambda r: (r.estado == J.FALTA, r.bloque != "MANANA"))
        for r in suyas[:max(0, quedan)]:
            # De un día reconstruido no se sabe quién se quedó sin pista: los
            # horarios de hoy no son los de entonces. Las faltas sí están.
            if dia.reconstruido and r.estado == J.SIN_PISTA and not r.motivo and antes is None:
                continue
            filas.append(r)
    return filas


def _ficha(j):
    return {"nombre": j.nombre, "division": j.division.nivel if j.division else None,
            "escuela": j.escuela.nombre if j.escuela else "", "invitado": False}


def _entrenadores(dia, asignadas, sesiones, antes_j, antes, abiertos, sede):
    from engine.service import entrenador_en_franja

    fecha, n = dia.fecha, dia.fecha.weekday()
    # Una franja en la que no entrenó nadie no le toca a ningún entrenador.
    turnos = {a.turno.codigo: a.turno for a in asignadas}
    nombres, toca = {}, set()
    if antes is None:
        jornada = {h.entrenador_id: (h.manana, h.tarde)
                   for h in HorarioEntrenador.objects.filter(dia=n)}
        # Los de banquillo y los que solo entran a mano no tienen una jornada
        # en pista que cumplir: cuentan el día que se les pone.
        for c in Entrenador.objects.filter(activo=True, reserva=False, solo_manual=False,
                                           disponible_semana=True):
            manana, tarde = jornada.get(c.id, (True, True))
            for t in turnos.values():
                if t.bloque in abiertos and (manana if t.bloque == Turno.Bloque.MANANA else tarde) and entrenador_en_franja(c, t):
                    nombres[c.id] = c.nombre
                    toca.add((c.id, t.codigo))
    else:
        for r in antes:
            if r.entrenador_id:
                nombres[r.entrenador_id] = r.nombre
                if r.esperado and r.bloque in abiertos:
                    toca.add((r.entrenador_id, r.turno))
                    turnos.setdefault(r.turno, None)
        for t in Turno.objects.filter(codigo__in=[c for c, t in turnos.items() if t is None]):
            turnos[t.codigo] = t

    en_pista = defaultdict(list)
    for a in asignadas:
        if a.entrenador_id:
            en_pista[(a.entrenador_id, a.turno.codigo)].append((a.pista, sede(a)))
            nombres.setdefault(a.entrenador_id, a.entrenador.nombre)
    vinieron = defaultdict(int)
    # Los de fichas borradas no están en el cuadrante, pero entrenaron.
    for r in [*sesiones, *(r for r in antes_j or () if not r.jugador_id)]:
        if r.estado == J.ENTRENA and r.entrenador_id:
            vinieron[(r.entrenador_id, r.turno)] += 1

    fuera = defaultdict(list)
    for v in VacacionesEntrenador.objects.filter(fecha_inicio__lte=fecha, fecha_fin__gte=fecha):
        fuera[v.entrenador_id].append(v)

    filas = []
    for cid, codigo in sorted(toca | set(en_pista), key=lambda k: (turnos[k[1]].orden, nombres[k[0]])):
        t = turnos[codigo]
        pistas = list(dict.fromkeys(en_pista.get((cid, codigo), ())))
        ausencia = next((v for v in fuera[cid] if v.afecta_turno(t, fecha)), None)
        motivo = ((ausencia.motivo or "").split(" · ")[0].strip() or "No está") if ausencia else ""
        ini, fin = t.horas(fecha)
        # En pista y con una ausencia apuntada: si llegó después del corte, el
        # cuadrante no se tocó y no estuvo; si ya estaba, dirección le puso a
        # mano sabiéndolo. Desde el 24/12/2026 la falta le quita de lo que no
        # ha empezado: si está, es que dirección le volvió a poner.
        limite = corte(fecha)
        if ausencia and ausencia.quita_pistas:
            limite = timezone.make_aware(datetime.combine(fecha, ini))
        tarde = ausencia and ausencia.created_at and ausencia.created_at >= limite
        if pistas and not tarde:
            estado = E.DA_CLASE
            motivo = f"Tenía apuntado: {motivo}" if motivo else ""
        else:
            estado = E.NO_ESTA if ausencia else E.SIN_PISTA
        filas.append(SesionEntrenador(
            dia=dia, entrenador_id=cid, nombre=nombres[cid], bloque=t.bloque, turno=codigo,
            hora_inicio=ini, hora_fin=fin,
            minutos=int((datetime.combine(fecha, fin) - datetime.combine(fecha, ini)).total_seconds() // 60),
            esperado=(cid, codigo) in toca, estado=estado, motivo=motivo[:200],
            pistas=", ".join(f"{donde} {p.numero}" if p.sede.es_satelite else f"{p.numero}"
                             for p, donde in pistas)[:120],
            jugadores=vinieron[(cid, codigo)] if estado == E.DA_CLASE else 0,
        ))
    return filas


# --- Antes y después --------------------------------------------------------

def _valores(r):
    return tuple(getattr(r, f.attname) for f in r._meta.concrete_fields if f.attname != "id")


def _igual(antes, ahora):
    return sorted(map(_valores, antes), key=repr) == sorted(map(_valores, ahora), key=repr)


def _txt_jugador(r):
    if r.estado == J.ENTRENA:
        sede = "" if not r.sede else f" ({r.sede})"
        return f"entrena en {r.turno}, pista {r.pista}{sede}"
    cuando = r.turno if r.pista else f"por la {BLOQUE.get(r.bloque, r.bloque)}"
    if r.estado == J.FALTA:
        return f"falta {cuando}: {r.motivo}"
    return f"sin pista {cuando}"


def _txt_entrenador(r):
    if r.estado == E.DA_CLASE:
        return f"da clase en {r.turno}, pista {r.pistas}"
    return f"no está en {r.turno}: {r.motivo}" if r.estado == E.NO_ESTA else f"sin pista en {r.turno}"


def _satelite_indicado(antes_j, ahora_j, antes_e, ahora_e):
    """Decir a qué satélite se fue no cambia lo que hizo nadie: una línea para
    todos y no una por cabeza. Iguala la sede de las filas de antes."""
    ahora, puestos = {(r.jugador_id, r.turno, r.pista): r for r in ahora_j}, set()
    for r in antes_j:
        n = ahora.get((r.jugador_id, r.turno, r.pista))
        if n and r.pista and n.sede != r.sede:
            puestos.add((r.sede, n.sede, BLOQUE.get(r.bloque, r.bloque)))
            r.sede = n.sede
    ahora = {(r.entrenador_id, r.turno): r for r in ahora_e}
    for r in antes_e:
        n = ahora.get((r.entrenador_id, r.turno))
        if n:
            for a, b, _bloque in puestos:
                if r.pistas.replace(a, b) == n.pistas:
                    r.pistas = n.pistas
    return [f"Satélite por la {bloque}: {a} → {b}" for a, b, bloque in sorted(puestos)]


def _diferencias(antes, ahora, clave, texto):
    """«Marcos Romero: entrena en M1, pista 3 → falta M1: Lesión»."""
    nombres, por = {}, (defaultdict(list), defaultdict(list))
    for lado, filas in zip(por, (antes, ahora)):
        for r in filas:
            lado[getattr(r, clave)].append(texto(r))
            nombres.setdefault(getattr(r, clave), r.nombre)
    out = []
    for pk, nombre in sorted(nombres.items(), key=lambda x: x[1]):
        a = [t for t in por[0][pk] if t not in por[1][pk]]
        b = [t for t in por[1][pk] if t not in por[0][pk]]
        if a or b:
            out.append(f"{nombre}: {'; '.join(a) or 'no contaba'} → {'; '.join(b) or 'no cuenta'}")
    return out
