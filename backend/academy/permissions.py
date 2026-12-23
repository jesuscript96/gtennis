"""Permisos: perfiles y funciones (orden de la aplicación, 10/11/2026).

Cuatro perfiles más Administración (`users.User.Role`):

  * Dirección        → todo.
  * Head coach       → su grupo (su color): jugadores, entrenadores, faltas,
                       torneos y evaluaciones de su grupo.
  * Entrenador       → sus jugadores y su día.
  * Preparador físico→ la parte física de los informes.
  * Administración   → altas y datos de jugadores, envío de informes,
                       invitados y ver el cuadrante (sin tocarlo).

Lo demás son funciones que dirección marca a cada persona desde Club
(`users.Funcion`), en lugar de nombres escritos en el código:
Toca el cuadrante, Ve el cuadrante, Aprueba invitados, Coordina Competición de tardes, Valida
informes, Envía informes y Coordina preparación física. Evaluar tenis o física
de tardes es el equipo de tardes (`evaluaciones.MiembroTardes`); la física de
Alto rendimiento, la función «Evalúa física de Alto rendimiento». Dirección
tiene todas menos esas dos de equipo.

Una sola regla por permiso, se entre por donde se entre: las vistas preguntan
aquí y el usuario lleva estas mismas respuestas a la interfaz (/auth/me/), que
esconde lo que no puede usar.

El alcance por filas (qué jugadores/entrenadores ve cada uno) vive en
`academy.scope`.
"""
from rest_framework.permissions import BasePermission, SAFE_METHODS

TOCA_CUADRANTE = "TOCA_CUADRANTE"
VE_CUADRANTE = "VE_CUADRANTE"
APRUEBA_INVITADOS = "APRUEBA_INVITADOS"
COORDINA_TARDES = "COORDINA_TARDES"
VALIDA_INFORMES = "VALIDA_INFORMES"
ENVIA_INFORMES = "ENVIA_INFORMES"
COORDINA_FISICO = "COORDINA_FISICO"
FISICO_AR = "FISICO_AR"


def _autenticado(user):
    return bool(user and user.is_authenticated)


def es_direccion(user):
    return bool(_autenticado(user) and user.is_superadmin)


def es_administracion(user):
    return bool(_autenticado(user) and getattr(user, "is_administracion", False))


def es_coach(user):
    """Head coach activo (con su bloque de entrenadores)."""
    coach = getattr(user, "coach", None) if _autenticado(user) else None
    return bool(coach is not None and coach.activo and not user.is_superadmin)


def es_preparador(user):
    return bool(_autenticado(user) and getattr(user, "is_preparador", False))


def es_fisio(user):
    return bool(_autenticado(user) and getattr(user, "is_fisio", False))


def tiene_funcion(user, codigo):
    """Dirección las tiene todas; el resto, las que tenga marcadas en Club."""
    if not _autenticado(user):
        return False
    if es_direccion(user):
        return True
    return codigo in user.codigos_funcion()


def marcada(user, codigo):
    """La tiene marcada en Club, sin contar que dirección las tiene todas (para
    las que son pertenecer a un equipo, como «Evalúa física de Alto
    rendimiento»)."""
    return bool(_autenticado(user) and codigo in user.codigos_funcion())


def toca_cuadrante(user):
    """Mueve el cuadrante a mano, lo rehace, lo deshace y lo publica (decisión 1)."""
    return tiene_funcion(user, TOCA_CUADRANTE)


def ve_cuadrante(user):
    """Le sale el Cuadrante en el menú, para consultarlo: dirección, head
    coaches, Administración, quien lo toca y quien tenga la función «Ve el
    cuadrante» (18/12/2026, los preparadores Josep Mari y Alex Ante)."""
    return (es_coach(user) or es_administracion(user) or toca_cuadrante(user)
            or tiene_funcion(user, VE_CUADRANTE))


def cierra_pistas(user):
    """Marca una pista como no disponible un día o una franja (21/12/2026):
    dirección, Administración y los head coaches, que están en el club cuando
    llueve. Al cerrarla puede recolocar a quien ya estaba en ella."""
    return es_direccion(user) or es_administracion(user) or es_coach(user)


def aprueba_invitados(user):
    """Mete invitados ya aprobados y aprueba sus días. Solo dirección propone
    invitados (decisión 8); quien tiene la función cuenta como dirección para
    los invitados. Administración también (04/12/2026, Mireia: mete los
    invitados de un día), y lo suyo queda aprobado al momento."""
    return es_administracion(user) or tiene_funcion(user, APRUEBA_INVITADOS)


def ve_asistencia(user):
    """El registro de lo que pasó cada día (18/12/2026), para la contabilidad:
    dirección y Administración."""
    return es_direccion(user) or es_administracion(user)


def mueve_divisiones(user):
    """División y ranking: solo dirección (decisión 5)."""
    return es_direccion(user)


# Compatibilidad: «gestión deportiva» era dirección más Dani Gimeno. Desde el
# 10/11/2026 lo que hacía Dani por estar en esa lista son funciones suyas.
gestion_deportiva = es_direccion


def ve_reglas_jugador(user):
    """Rencillas y contratos: dirección y head coaches; el entrenador, nada
    (decisión 7)."""
    return es_direccion(user) or es_coach(user)


def ve_todos_los_jugadores(user):
    """Dirección y Administración ven a todos los jugadores."""
    return es_direccion(user) or es_administracion(user)


def _en_tardes(user, funcion):
    if not _autenticado(user):
        return False
    from evaluaciones.models import MiembroTardes

    return MiembroTardes.objects.filter(usuario=user, funcion=funcion).exists()


def coordina_informes(user):
    """Lleva Competición de tardes: reparte jugadores, da altas y bajas de
    jugadores y del equipo de informes, y recibe el aviso de validar."""
    return tiene_funcion(user, COORDINA_TARDES)


def es_coordinador_tardes(user):
    """Tiene marcada la función (sin contar a dirección)."""
    return bool(_autenticado(user) and COORDINA_TARDES in user.codigos_funcion())


def lleva_torneos(user):
    """En Torneos da de alta torneos y hace de head coach de su grupo: los head
    coaches y, para los jugadores de Competición de tardes, quien la coordina
    (25/11/2026, Alberto Sanz). Dirección, todo."""
    return es_direccion(user) or es_coach(user) or es_coordinador_tardes(user)


def valida_informes(user):
    """Aprueba, corrige o devuelve los informes de Competición de tardes. Abre y
    corrige las dos partes (decisión 11). Los de Alto rendimiento, solo
    dirección: `valida_alto_rendimiento`."""
    return tiene_funcion(user, VALIDA_INFORMES)


def envia_informes(user):
    """Envía a las familias todos los informes aprobados: dirección,
    Administración y quien tenga la función. El head coach envía además los de
    Alto rendimiento de su color (25/11/2026): eso se mira informe a informe en
    `evaluaciones.informes.puede_enviar`."""
    return es_administracion(user) or tiene_funcion(user, ENVIA_INFORMES)


def evalua_tenis_solo_informes(user):
    """Hace la evaluación de tenis de los alumnos de escuelas «solo informes»."""
    return coordina_informes(user) or _en_tardes(user, "TENIS") or valida_informes(user)


def coordina_fisico(user):
    """Reparte quién hace la parte física de cada jugador de Competición de
    tardes y de Alto rendimiento (Josep Mari, 19/11/2026) y dirección."""
    return tiene_funcion(user, COORDINA_FISICO)


def evalua_fisico(user):
    """Ve y hace evaluaciones físicas: el preparador físico, quien esté de
    físico en el equipo de tardes o en el de Alto rendimiento, quien reparte
    la física y quien valida (abre las dos partes)."""
    return (es_preparador(user) or _en_tardes(user, "FISICO") or marcada(user, FISICO_AR)
            or coordina_fisico(user) or valida_informes(user))


def equipo_fisico(user):
    """Lesiones, tests físicos y movilidad de Alto rendimiento (17/12/2026):
    el fisio, los preparadores (perfil de preparador, equipo de física de Alto
    rendimiento o quien reparte la física) y dirección. Ven todo, especifican
    lesiones y meten tests y valoraciones de movilidad."""
    return (es_direccion(user) or es_fisio(user) or es_preparador(user)
            or marcada(user, FISICO_AR) or coordina_fisico(user))


def ve_lesiones(user):
    """Ve las lesiones: el equipo físico, todas; head coaches y entrenadores,
    las de sus jugadores (y pueden decir que ya entrenan)."""
    return equipo_fisico(user) or es_coach(user) or bool(
        _autenticado(user) and getattr(user, "entrenador", None) is not None)


def usuarios_fisio():
    """A quién se avisa de una lesión por especificar: los fisioterapeutas."""
    from django.contrib.auth import get_user_model
    return list(get_user_model().objects.filter(is_active=True, role="FISIO"))


def ve_tardes(user):
    """Ve los informes de Competición de tardes: quien evalúa su tenis o su
    física, quien los valida y quien los envía."""
    return (evalua_tenis_solo_informes(user) or evalua_fisico(user)
            or valida_informes(user) or envia_informes(user))


def ve_informes(user):
    """Entra en Informes: lo de tardes (`ve_tardes`) y, desde el 12/11/2026,
    los head coaches, que validan los de Alto rendimiento de su color."""
    return ve_tardes(user) or es_coach(user)


def _usuarios_con(codigo, con_direccion=True):
    from django.contrib.auth import get_user_model
    from django.db.models import Q

    q = Q(funciones__codigo=codigo)
    if con_direccion:
        q |= Q(role="SUPERADMIN") | Q(is_superuser=True)
    return list(get_user_model().objects.filter(is_active=True).filter(q).distinct())


def valida_alto_rendimiento(user):
    """Valida informes de Alto rendimiento (12/11/2026): dirección, todos; cada
    head coach, los de su color (`evaluaciones.informes.puede_validar`).
    «Valida informes» es para los de Competición de tardes."""
    return es_direccion(user) or es_coach(user)


def usuarios_direccion():
    """Usuarios activos de dirección (para avisarles)."""
    from django.contrib.auth import get_user_model
    from django.db.models import Q

    return list(get_user_model().objects.filter(is_active=True)
                .filter(Q(role="SUPERADMIN") | Q(is_superuser=True)).distinct())


def usuarios_valida_informes():
    """Usuarios activos que validan, para avisarles."""
    return _usuarios_con(VALIDA_INFORMES)


def usuarios_avisar_validar():
    """A quién se avisa de que hay un informe listo para validar: a quien
    coordina Competición de tardes (decisión 11). Si nadie tiene la función,
    a todos los que validan."""
    return _usuarios_con(COORDINA_TARDES, con_direccion=False) or usuarios_valida_informes()


def resumen(user):
    """Lo que la interfaz necesita saber para enseñar solo lo que funciona."""
    return {
        "perfil": user.perfil,
        "funciones": sorted(user.codigos_funcion()) if not es_direccion(user) else [
            TOCA_CUADRANTE, VE_CUADRANTE, APRUEBA_INVITADOS, COORDINA_TARDES, VALIDA_INFORMES, ENVIA_INFORMES, COORDINA_FISICO],
        "toca_cuadrante": toca_cuadrante(user),
        "ve_cuadrante": ve_cuadrante(user),
        "aprueba_invitados": aprueba_invitados(user),
        "cierra_pistas": cierra_pistas(user),
        "mueve_divisiones": mueve_divisiones(user),
        "ve_reglas_jugador": ve_reglas_jugador(user),
        "ve_todos_los_jugadores": ve_todos_los_jugadores(user),
        "coordina_informes": coordina_informes(user),
        "valida_informes": valida_informes(user),
        "envia_informes": envia_informes(user),
        "evalua_fisico": evalua_fisico(user),
        "coordina_fisico": coordina_fisico(user),
        "evalua_tenis_informes": evalua_tenis_solo_informes(user),
        "ve_informes": ve_informes(user),
        "ve_tardes": ve_tardes(user),
        "valida_alto_rendimiento": valida_alto_rendimiento(user),
        "lleva_torneos": lleva_torneos(user),
        "equipo_fisico": equipo_fisico(user),
        "ve_lesiones": ve_lesiones(user),
        "ve_asistencia": ve_asistencia(user),
        # Compatibilidad con pantallas que aún lo leen.
        "gestion_deportiva": es_direccion(user),
    }


class ReadOnlyOrDireccion(BasePermission):
    """Lectura para cualquier autenticado; escritura solo para dirección."""

    message = "Solo dirección puede cambiar esto."

    def has_permission(self, request, view):
        if not _autenticado(request.user):
            return False
        if request.method in SAFE_METHODS:
            return True
        return es_direccion(request.user)


class DireccionOrCoachWrite(BasePermission):
    """Lectura para cualquier autenticado; escritura para dirección y head
    coaches. El alcance fino lo aplica el get_queryset de cada vista."""

    message = "Solo dirección o un head coach pueden cambiar esto."

    def has_permission(self, request, view):
        if not _autenticado(request.user):
            return False
        if request.method in SAFE_METHODS:
            return True
        return es_direccion(request.user) or es_coach(request.user)


class ReglasJugador(BasePermission):
    """Rencillas y contratos: ni leer ni escribir para quien no es dirección
    ni head coach (decisión 7)."""

    message = "Las rencillas y los contratos solo los ven dirección y los head coaches."

    def has_permission(self, request, view):
        return ve_reglas_jugador(request.user)


class TocaCuadrante(BasePermission):
    """Lectura para cualquier autenticado; cambios para quien toca el cuadrante."""

    message = "No tienes la función «Toca el cuadrante»."

    def has_permission(self, request, view):
        if not _autenticado(request.user):
            return False
        if request.method in SAFE_METHODS:
            return True
        return toca_cuadrante(request.user)
