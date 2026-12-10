"""El desplegable de apuntar a torneos, por grupos (10/12/2026).

Antes salía la academia entera por orden alfabético con el entrenador detrás y
a Pablo, que apunta a todos, le salía «un popurrí sin sentido» (Sergio). Ahora
va por grupos de color como en Grupos: primero el de quien mira y, dentro de
cada grupo, por columnas (el orden de Grupos) y por nombre. Después los que no
tienen grupo, los de Competición de tardes y, si se piden, los de baja.

Mismo día, Sergio: «que salga listado de alto rendimiento y después
competición tardes… ese concepto que sea para todo». Cada fila lleva su
sección (`seccion`): «ar» (los grupos de color y los sin grupo), «tardes» y
«baja»; la pantalla pone una cabecera grande por sección.
"""
from academy.models import Coach, Entrenador

from .serializers import de_baja, es_de_tardes

# Claves fijas de los grupos que no son de color.
SIN_GRUPO = "sin-grupo"
TARDES = "tardes"
BAJA = "baja"

# Las secciones, en su orden: Alto rendimiento y después Competición de tardes.
AR = "ar"
SECCIONES = {AR: "Alto rendimiento", TARDES: "Competición de tardes", BAJA: "De baja"}


def seccion_de(jugador):
    """«tardes» si es de Competición de tardes; si no, «ar» (Alto rendimiento)."""
    return TARDES if es_de_tardes(jugador) else AR


class Mapa:
    """Columna y grupo de color de cada entrenador activo, calculados una vez
    para toda la lista (como `GrupoViewSet._organigrama`)."""

    def __init__(self):
        entrenadores = list(Entrenador.objects.filter(activo=True).prefetch_related("coaches"))
        por_id = {e.id: e for e in entrenadores}

        def principal_de(e):
            # Quien comparte columna va en la del principal; una cadena o un
            # ciclo (solo salen de editar a mano) deja a cada uno en la suya.
            visto, actual = {e.id}, e
            while actual.columna_con_id in por_id and actual.columna_con_id != actual.id:
                if actual.columna_con_id in visto:
                    return e
                actual = por_id[actual.columna_con_id]
                visto.add(actual.id)
            return actual

        self.principal = {e.id: principal_de(e) for e in entrenadores}
        miembros = {}
        for e in sorted(entrenadores, key=lambda x: (x.orden_grupo, x.nombre)):
            miembros.setdefault(self.principal[e.id].id, []).append(e)
        # «Mario Muniesa / Jorge Ibáñez», el principal primero.
        self.nombre_columna = {
            pid: " / ".join(m.nombre for m in sorted(ms, key=lambda m: m.id != pid))
            for pid, ms in miembros.items()
        }

        def bloque_de(e):
            suyos = sorted((c for c in e.coaches.all() if c.activo), key=lambda c: (not c.color, c.nombre))
            return suyos[0] if suyos and suyos[0].color else None

        self.bloque = {pid: bloque_de(self.principal[pid]) for pid in miembros}
        orden = {v: i for i, v in enumerate(Coach.Color.values)}
        self.orden_color = lambda c: orden.get(c.color, len(orden))

    def de(self, jugador):
        """(grupo, columna) de `jugador`: el bloque de color de la columna de
        su responsable, o None si no tiene."""
        e = self.principal.get(jugador.entrenador_responsable_id)
        if e is None:
            return None, None
        return self.bloque.get(e.id), e


def mi_bloque(user, mapa):
    """El grupo de color con el que trabaja quien mira: el head coach, el
    suyo; el entrenador, el de su columna. Dirección, ninguno."""
    coach = getattr(user, "coach", None)
    if coach is not None and coach.activo and coach.color:
        return coach.id
    ent = getattr(user, "entrenador", None)
    principal = mapa.principal.get(ent.id) if ent is not None else None
    bloque = mapa.bloque.get(principal.id) if principal is not None else None
    return bloque.id if bloque else None


def ordenar(jugadores, user, dia=None):
    """Las filas del desplegable, ya en orden, con el grupo de cada una.

    Cada fila lleva `grupo` (clave), `grupo_nombre`, `color` y `columna`: la
    pantalla pinta una cabecera cada vez que cambia `grupo`. `suyo` marca los
    del grupo de quien mira."""
    mapa = Mapa()
    propio = mi_bloque(user, mapa)
    filas = []
    for j in jugadores:
        baja = de_baja(j, dia)
        bloque, columna = mapa.de(j)
        # Las secciones ya llevan su cabecera: los de tardes y los de baja no
        # tienen grupo dentro (grupo_nombre vacío).
        if baja:
            clave, nombre, color, rango = BAJA, "", "", (9, 0)
        elif es_de_tardes(j):
            clave, nombre, color, rango = TARDES, "", "", (8, 0)
        elif bloque is None:
            clave, nombre, color, rango = SIN_GRUPO, "Sin grupo", "", (7, 0)
        else:
            clave = f"color-{bloque.id}"
            nombre = f"Grupo {bloque.get_color_display().lower()} · {bloque.nombre}"
            color = bloque.color
            rango = (0 if bloque.id == propio else 1, mapa.orden_color(bloque))
        orden_col = (columna.orden_grupo, columna.nombre) if columna is not None and not baja else (0, "")
        seccion = BAJA if baja else seccion_de(j)
        nombre_col = mapa.nombre_columna.get(columna.id, "") if columna is not None else ""
        if baja and es_de_tardes(j):
            nombre_col = "Competición de tardes"
        filas.append((rango, orden_col, j.nombre, {
            "seccion": seccion, "seccion_nombre": SECCIONES[seccion],
            "grupo": clave, "grupo_nombre": nombre, "color": color,
            "columna": nombre_col,
            "suyo": bool(propio and bloque is not None and bloque.id == propio and not baja),
            "de_baja": baja,
        }, j))
    filas.sort(key=lambda f: f[:3])
    return [(j, extra) for _, _, _, extra, j in filas]
