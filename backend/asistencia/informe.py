"""Las cuentas de la asistencia entre dos fechas: pantalla y Excel."""
from collections import Counter, defaultdict
from datetime import timedelta
from functools import partial

from django.utils import timezone

from academy.models import Entrenador, Jugador
from scheduling.models import Festivo

from .models import DiaGuardado, SesionEntrenador, SesionJugador
from .registro import BLOQUE, INICIO, J, E

DIAS = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]


def dias_guardados(desde, hasta):
    return list(DiaGuardado.objects.filter(fecha__range=(desde, hasta)).order_by("fecha"))


def _filas(modelo, dias, **filtro):
    """Las filas de esos días que cuentan: fuera las de un día sin entreno."""
    por_id = {d.id: d for d in dias}
    for r in modelo.objects.filter(dia_id__in=por_id, **filtro):
        r.dia = por_id[r.dia_id]
        if r.dia.cuenta(r.bloque):
            yield r


def _agrupar(filas, clave, vivos):
    """{quién: filas}. Una ficha borrada no tiene clave: va por su nombre. Con
    la ficha viva manda su nombre de ahora, por si se corrigió."""
    grupos = defaultdict(list)
    for r in filas:
        pk = getattr(r, clave)
        grupos[(pk, vivos.get(pk) or r.nombre) if pk else (None, r.nombre)].append(r)
    return grupos


def _motivos(filas):
    return dict(Counter(r.motivo for r in filas).most_common())


def jugadores(dias):
    vivos = dict(Jugador.objects.values_list("id", "nombre"))
    out = []
    for (pk, nombre), filas in _agrupar(_filas(SesionJugador, dias), "jugador_id", vivos).items():
        entrena = [r for r in filas if r.estado == J.ENTRENA]
        falta = [r for r in filas if r.estado == J.FALTA]
        ultima = max(filas, key=lambda r: r.dia.fecha)
        out.append({
            "id": pk, "nombre": nombre, "division": ultima.division, "escuela": ultima.escuela,
            "invitado": ultima.invitado,
            "dias": len({r.dia_id for r in entrena}), "entrena": len(entrena),
            "faltas": len(falta), "motivos": _motivos(falta),
            "tardias": sum(r.tardia for r in falta),
            "sin_pista": sum(r.estado == J.SIN_PISTA for r in filas),
            # Quedarse sin pista no es cosa suya: no baja su asistencia.
            "asistencia": (round(100 * len(entrena) / (len(entrena) + len(falta)))
                           if entrena or falta else None),
        })
    return sorted(out, key=lambda x: x["nombre"].lower())


def entrenadores(dias):
    vivos = dict(Entrenador.objects.values_list("id", "nombre"))
    out = []
    for (pk, nombre), filas in _agrupar(_filas(SesionEntrenador, dias), "entrenador_id", vivos).items():
        clase = [r for r in filas if r.estado == E.DA_CLASE]
        fuera = [r for r in filas if r.estado == E.NO_ESTA]
        out.append({
            "id": pk, "nombre": nombre,
            "dias": len({r.dia_id for r in clase}), "clases": len(clase),
            "minutos": sum(r.minutos for r in clase),
            "faltas": len(fuera), "dias_fuera": len({r.dia_id for r in fuera}),
            "motivos": _motivos(fuera),
            "sin_pista": sum(r.estado == E.SIN_PISTA for r in filas),
        })
    return sorted(out, key=lambda x: x["nombre"].lower())


def estado_dia(d):
    return {
        "fecha": d.fecha, "reconstruido": d.reconstruido, "sin_entreno": d.sin_entreno,
        "sin_entreno_motivo": d.sin_entreno_motivo,
    }


def hhmm(t):
    return t.strftime("%H:%M") if t else ""


def sesion_jugador(r):
    return {
        "fecha": r.dia.fecha, "bloque": r.bloque, "turno": r.turno,
        "hora_inicio": hhmm(r.hora_inicio), "hora_fin": hhmm(r.hora_fin),
        "estado": r.estado, "motivo": r.motivo, "nota": r.nota, "tardia": r.tardia,
        "apuntada_por": r.apuntada_por, "sede": r.sede, "pista": r.pista,
        "superficie": r.superficie, "entrenador": r.entrenador_nombre,
        "nombre": r.nombre, "jugador": r.jugador_id, "division": r.division,
        "invitado": r.invitado,
    }


def sesion_entrenador(r):
    return {
        "fecha": r.dia.fecha, "bloque": r.bloque, "turno": r.turno,
        "hora_inicio": hhmm(r.hora_inicio), "hora_fin": hhmm(r.hora_fin), "minutos": r.minutos,
        "estado": r.estado, "motivo": r.motivo, "pistas": r.pistas, "jugadores": r.jugadores,
        "nombre": r.nombre, "entrenador": r.entrenador_id,
    }


def detalle(modelo, a_dict, dias, **filtro):
    filas = sorted(_filas(modelo, dias, **filtro),
                   key=lambda r: (r.dia.fecha, r.bloque, r.turno))
    return [a_dict(r) for r in filas]


# --- Excel ------------------------------------------------------------------

def _duda(d):
    if d.sin_entreno:
        txt = f"No se entrenó ({d.get_sin_entreno_display().lower()})"
        return txt + (f": {d.sin_entreno_motivo}" if d.sin_entreno_motivo else "")
    return "Reconstruido" if d.reconstruido else ""


def hoja(wb, nombre, columnas, filas, anchos, fijas=1):
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    ws = wb.create_sheet(nombre)
    ws.append(columnas)
    for f in filas:
        ws.append(f)
    for fila in ws.iter_rows():
        for c in fila:
            # Un texto escrito a mano que empiece por «=» no es una fórmula.
            if c.data_type == "f":
                c.data_type = "s"
    for c in ws[1]:
        c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="EAE6DD")
        c.alignment = Alignment(wrap_text=True, vertical="center")
    for i, ancho in enumerate(anchos, 1):
        ws.column_dimensions[get_column_letter(i)].width = ancho
    ws.freeze_panes = ws.cell(row=2, column=fijas + 1)
    if filas:
        ws.auto_filter.ref = ws.dimensions
    return ws


def excel(desde, hasta):
    """El libro para contabilidad: los totales de cada uno, el parte día a día
    y, detrás, cada sesión por si hay que comprobar algo."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, PatternFill

    dias = dias_guardados(desde, hasta)
    wb = Workbook()
    wb.remove(wb.active)
    nueva = partial(hoja, wb)
    rojo, gris = PatternFill("solid", fgColor="F6D5D5"), PatternFill("solid", fgColor="EDEDED")

    js, es = jugadores(dias), entrenadores(dias)
    nueva("Jugadores", ["Jugador", "División", "Escuela", "Días que ha entrenado", "Sesiones",
                       "Faltas", "Asistencia", "Faltas avisadas tarde", "Sin pista", "Motivos de las faltas"],
         [[_con_invitado(j), j["division"], j["escuela"],
           j["dias"], j["entrena"], j["faltas"],
           None if j["asistencia"] is None else j["asistencia"] / 100,
           j["tardias"], j["sin_pista"], lista(j["motivos"])] for j in js],
         [30, 9, 20, 13, 10, 8, 11, 13, 10, 60])
    for c in wb["Jugadores"]["G"][1:]:
        c.number_format = "0%"
    nueva("Entrenadores", ["Entrenador", "Días que ha dado clase", "Clases", "Horas",
                          "Clases que no ha estado", "Días que no ha estado", "Libre, sin pista", "Motivos"],
         [[e["nombre"], e["dias"], e["clases"], round(e["minutos"] / 60, 2), e["faltas"],
           e["dias_fuera"], e["sin_pista"], lista(e["motivos"])] for e in es],
         [30, 13, 9, 9, 14, 13, 12, 60])

    # El parte: una fila por persona y una columna por día.
    cols = [f"{DIAS[d.fecha.weekday()]} {d.fecha:%d/%m}" for d in dias]
    anchos = [30] + [9] * len(dias)
    celdas = defaultdict(list)
    for r in _filas(SesionJugador, dias):
        celdas[(r.jugador_id, None if r.jugador_id else r.nombre, r.dia_id)].append(r)

    def de_jugador(j, d):
        rs = celdas.get((j["id"], None if j["id"] else j["nombre"], d.id))
        if not rs:
            return None
        n = sum(r.estado == J.ENTRENA for r in rs)
        falta = next((r.motivo for r in rs if r.estado == J.FALTA), "")
        return " + ".join(x for x in (str(n) if n else "", falta) if x) or "Sin pista"

    def numero(v):
        return int(v) if v and v.isdigit() else v
    ws = nueva("Parte jugadores", ["Jugador", *cols],
              [[j["nombre"], *(numero(de_jugador(j, d)) for d in dias)] for j in js], anchos)
    celdas_e = defaultdict(list)
    for r in _filas(SesionEntrenador, dias):
        celdas_e[(r.entrenador_id, None if r.entrenador_id else r.nombre, r.dia_id)].append(r)

    def de_entrenador(e, d):
        rs = celdas_e.get((e["id"], None if e["id"] else e["nombre"], d.id))
        if not rs:
            return None
        minutos = sum(r.minutos for r in rs if r.estado == E.DA_CLASE)
        if minutos:
            return round(minutos / 60, 2)
        return next((r.motivo for r in rs if r.estado == E.NO_ESTA), "Sin pista")
    ws2 = nueva("Parte entrenadores (horas)", ["Entrenador", *cols],
               [[e["nombre"], *(de_entrenador(e, d) for d in dias)] for e in es], anchos)
    for parte in (ws, ws2):
        for fila in parte.iter_rows(min_row=2, min_col=2):
            for c in fila:
                c.alignment = Alignment(horizontal="center", wrap_text=True, vertical="center")
                if isinstance(c.value, str):
                    c.fill = gris if c.value == "Sin pista" else rojo

    estados_j = dict(SesionJugador.Estado.choices)
    nueva("Detalle jugadores",
         ["Fecha", "Día", "Jugador", "División", "Parte del día", "Franja", "De", "A", "Estado", "Motivo",
          "Nota", "Avisada tarde", "Apuntada por", "Sede", "Pista", "Entrenador"],
         [[r["fecha"], DIAS[r["fecha"].weekday()], r["nombre"], r["division"],
           BLOQUE.get(r["bloque"], r["bloque"]).capitalize(), r["turno"], r["hora_inicio"], r["hora_fin"],
           estados_j[r["estado"]], r["motivo"], r["nota"], "Sí" if r["tardia"] else "",
           r["apuntada_por"], r["sede"], r["pista"], r["entrenador"]]
          for r in detalle(SesionJugador, sesion_jugador, dias)],
         [12, 6, 30, 9, 10, 9, 7, 7, 11, 22, 26, 9, 20, 16, 7, 24], fijas=3)
    estados_e = dict(SesionEntrenador.Estado.choices)
    nueva("Detalle entrenadores",
         ["Fecha", "Día", "Entrenador", "Franja", "De", "A", "Horas", "Estado", "Motivo", "Pista", "Jugadores"],
         [[r["fecha"], DIAS[r["fecha"].weekday()], r["nombre"], r["turno"], r["hora_inicio"], r["hora_fin"],
           round(r["minutos"] / 60, 2) if r["estado"] == "DA_CLASE" else 0, estados_e[r["estado"]],
           r["motivo"], r["pistas"], r["jugadores"]]
          for r in detalle(SesionEntrenador, sesion_entrenador, dias)],
         [12, 6, 30, 8, 7, 7, 8, 11, 30, 16, 10], fijas=3)
    for nombre in ("Detalle jugadores", "Detalle entrenadores"):
        for c in wb[nombre]["A"][1:]:
            c.number_format = "dd/mm/yyyy"
    ws = nueva("Días", ["Fecha", "Día", "Observaciones", "Corregido después"],
              [[d.fecha, DIAS[d.fecha.weekday()], _duda(d), n] for d, n in
               ((d, d.cambios.count()) for d in dias)], [12, 6, 50, 18])
    for c in ws["A"][1:]:
        c.number_format = "dd/mm/yyyy"
    return wb


def _con_invitado(j):
    ya = not j["invitado"] or "(invitad" in j["nombre"].lower()
    return j["nombre"] if ya else f"{j['nombre']} (invitado)"


def lista(motivos):
    return ", ".join(f"{m} {n}" for m, n in motivos.items())


def primer_dia():
    return (DiaGuardado.objects.order_by("fecha").values_list("fecha", flat=True).first()
            or INICIO)


def festivos(desde, hasta):
    """Los que dirección declaró en esas fechas, hasta hoy (22/12/2026)."""
    return [{"fecha": f.fecha, "ambito": f.ambito, "nombre": f.nombre}
            for f in Festivo.objects.filter(
                fecha__range=(desde, min(hasta, timezone.localdate()))).order_by("fecha")]


def dias_sin_guardar(desde, hasta):
    """Días de lunes a sábado ya pasados que no están: un día sin cuadrante
    que nadie declaró festivo, o un día que el programador no llegó a guardar."""
    from scheduling.festivos import bloques_abiertos

    from .registro import terminado

    hechos = set(DiaGuardado.objects.filter(fecha__range=(desde, hasta)).values_list("fecha", flat=True))
    d, out = max(desde, primer_dia()), []
    while d <= hasta and terminado(d):
        if d.weekday() != 6 and d not in hechos and bloques_abiertos(d):
            out.append(d)
        d += timedelta(days=1)
    return out
