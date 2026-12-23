"""Una persona entre dos fechas (23/12/2026): qué días entrenó o dio clase,
cuándo faltó y a qué torneos fue. Para Asistencia › Por persona y su Excel.

Los entrenos salen del registro. Los torneos, del módulo de torneos, que sabe
quién está apuntado y no quién fue: cuenta como asistido el que ya ha empezado
con el jugador confirmado y el torneo validado (para un entrenador, el torneo
validado en el que figura como acompañante). Lo que se quedó a medias va
aparte, sin confirmar; lo cancelado no sale.

Muchos jugadores confirmados al final no fueron y nadie los quitó: si esos días
estaba entrenando (`DUDA`), el torneo va aparte y no suma.
"""
from collections import Counter
from datetime import timedelta
from io import BytesIO

from django.db.models import Q
from django.utils import timezone

from academy.models import Entrenador, Jugador
from torneos.circuito import confirmado
from torneos.models import Participante, Torneo
from torneos.serializers import de_baja

from . import informe
from .models import SesionEntrenador, SesionJugador

# Días en el cuadrante, dentro de un torneo, para dudar de que el jugador fuera
# (todos, si el torneo es más corto).
DUDA = 3
HECHO = {"jugador": SesionJugador.Estado.ENTRENA, "entrenador": SesionEntrenador.Estado.DA_CLASE}
MODELO = {"jugador": (SesionJugador, informe.sesion_jugador),
          "entrenador": (SesionEntrenador, informe.sesion_entrenador)}


def personas():
    """Todos los que se pueden elegir: con ficha, también de baja, y los que ya
    no la tienen pero siguen en el registro (sin id, van por su nombre)."""
    out = [{"tipo": "jugador", "id": j.id, "nombre": j.nombre, "baja": de_baja(j),
            "division": j.division.nivel if j.division else None}
           for j in Jugador.objects.select_related("division", "escuela")]
    out += [{"tipo": "entrenador", "id": e.id, "nombre": e.nombre, "baja": not e.activo, "division": None}
            for e in Entrenador.objects.all()]
    for tipo, (modelo, _d) in MODELO.items():
        out += [{"tipo": tipo, "id": None, "nombre": n, "baja": True, "division": None}
                for n in modelo.objects.filter(**{f"{tipo}__isnull": True})
                .order_by("nombre").values_list("nombre", flat=True).distinct()]
    return sorted(out, key=lambda p: (p["baja"], p["nombre"].lower()))


def _dias_del_torneo(t):
    """Los días que ocupa: la previa y el cuadro; si es solo de fines de
    semana, sábados y domingos."""
    tramos = [(t.fecha_inicio, t.fecha_fin)]
    if t.qualy_inicio:
        tramos.append((t.qualy_inicio, t.qualy_fin or t.qualy_inicio))
    return {d for ini, fin in tramos
            for d in (ini + timedelta(days=i) for i in range((fin - ini).days + 1))
            if not t.solo_fines_semana or d.weekday() >= 5}


def torneos(tipo, pk, nombre, desde, hasta):
    """[(torneo, ¿confirmado?, sus días hasta hoy)] de los que caen en esas
    fechas, por fecha. Los que aún no han empezado no salen."""
    hoy = timezone.localdate()
    vivos = Torneo.objects.exclude(estado=Torneo.Estado.CANCELADO)
    if tipo == "jugador":
        # Un apuntado sin enlazar con su ficha se reconoce por el nombre.
        suyo = Q(jugador__isnull=True, nombre__iexact=nombre)
        if pk:
            suyo |= Q(jugador_id=pk)
        pares = {}
        for p in (Participante.objects.filter(suyo, torneo__in=vivos)
                  .select_related("torneo").prefetch_related("torneo__acompanantes")):
            pares[p.torneo_id] = (p.torneo, confirmado(p) or pares.get(p.torneo_id, (None, False))[1])
        lista = list(pares.values())
    else:
        # Al borrar la ficha de un entrenador se va también de sus torneos.
        lista = [(t, t.estado == Torneo.Estado.VALIDADO)
                 for t in vivos.filter(acompanantes=pk).prefetch_related("acompanantes")] if pk else []
    out = [(t, ok, sorted(d for d in _dias_del_torneo(t) if d <= hoy)) for t, ok in lista]
    return sorted((x for x in out if any(desde <= d <= hasta for d in x[2])), key=lambda x: (x[2][0], x[0].nombre))


def _torneo(tipo, t, ok, dias, hechos):
    # Se miran todos los días del torneo, también los de fuera del periodo:
    # si no, el mismo torneo sería dudoso o no según las fechas elegidas.
    en_el_club = len(hechos.intersection(dias))
    dudoso = ok and tipo == "jugador" and en_el_club >= min(DUDA, len(dias))
    return {
        "id": t.id, "nombre": t.nombre, "circuito": t.circuito, "nivel": t.nivel, "lugar": t.lugar,
        "superficie": t.get_superficie_display() if t.superficie else "",
        "fecha_inicio": min(x for x in (t.qualy_inicio, t.fecha_inicio) if x), "fecha_fin": t.fecha_fin,
        "acompanantes": [e.nombre for e in t.acompanantes.all()],
        "acompanante_nota": t.acompanante_nota, "dias": len(dias), "en_el_club": en_el_club,
        "asistido": ok and not dudoso, "dudoso": dudoso,
    }


def _es_torneo(motivo):
    return "torneo" in motivo.lower()  # «Torneo», «En torneo»


def ficha(tipo, pk, nombre, desde, hasta):
    """Todo lo de una persona entre dos fechas."""
    if pk:
        nombre = ((Jugador if tipo == "jugador" else Entrenador).objects
                  .filter(pk=pk).values_list("nombre", flat=True).first())
        if nombre is None:
            return None
    modelo, a_dict = MODELO[tipo]
    guardados = informe.dias_guardados(desde, hasta)
    filtro = {f"{tipo}_id": pk} if pk else {f"{tipo}__isnull": True, "nombre": nombre}
    sesiones = informe.detalle(modelo, a_dict, guardados, **filtro)
    suyos = torneos(tipo, pk, nombre, desde, hasta)
    if suyos:
        a, b = min(x[2][0] for x in suyos), max(x[2][-1] for x in suyos)
        hechos = {s["fecha"] for s in informe.detalle(modelo, a_dict, informe.dias_guardados(a, b), **filtro)
                  if s["estado"] == HECHO[tipo]}
        suyos = [(_torneo(tipo, *x, hechos), x[2]) for x in suyos]
    festivos = informe.festivos(desde, hasta)

    # Lo que manda en cada día del calendario, de menos a más.
    dias = {f["fecha"]: "SIN_ENTRENO" for f in festivos if f["ambito"] == "DIA"}
    dias.update({d.fecha: "SIN_ENTRENO" for d in guardados if d.sin_entreno == "DIA"})
    peso = {"SIN_ENTRENO": 0, "SIN_PISTA": 1, "FALTA": 2, "TORNEO": 3, "HECHO": 4}

    def marca(fecha, que):
        if peso[que] > peso.get(dias.get(fecha), -1):
            dias[fecha] = que
    hechas = [s for s in sesiones if s["estado"] == HECHO[tipo]]
    fuera = [s for s in sesiones if s["estado"] in ("FALTA", "NO_ESTA")]
    for s in sesiones:
        marca(s["fecha"], "HECHO" if s["estado"] == HECHO[tipo] else "SIN_PISTA"
              if s["estado"] == "SIN_PISTA" else "TORNEO" if _es_torneo(s["motivo"]) else "FALTA")
    for t, suyos_dias in suyos:
        for d in suyos_dias if t["asistido"] else ():
            if desde <= d <= hasta:
                marca(d, "TORNEO")

    # Estar en un torneo no es faltar: se cuenta con los torneos.
    faltas = [s for s in fuera if not _es_torneo(s["motivo"])]
    cuenta = Counter(dias.values())
    return {
        "tipo": tipo, "id": pk, "nombre": nombre, "desde": desde, "hasta": hasta,
        "primer_dia": informe.primer_dia(),
        "resumen": {
            "dias": cuenta["HECHO"], "sesiones": len(hechas),
            "minutos": sum(s.get("minutos", 0) for s in hechas),
            "faltas": len(faltas), "motivos": dict(Counter(s["motivo"] for s in faltas).most_common()),
            "sin_pista": sum(s["estado"] == "SIN_PISTA" for s in sesiones),
            "torneos": sum(t["asistido"] for t, _d in suyos), "dias_torneo": cuenta["TORNEO"],
        },
        "dias": [{"fecha": f, "que": q} for f, q in sorted(dias.items())],
        "sesiones": sesiones, "torneos": [t for t, _d in suyos], "festivos": festivos,
        "reconstruidos": sum(d.reconstruido for d in guardados),
        "sin_guardar": informe.dias_sin_guardar(desde, hasta),
    }


def excel(f):
    """La ficha en un libro: resumen, entrenos y torneos."""
    from openpyxl import Workbook

    de_entrenador, r = f["tipo"] == "entrenador", f["resumen"]
    wb = Workbook()
    wb.remove(wb.active)
    filas = [["Desde", f["desde"]], ["Hasta", f["hasta"]],
             ["Días que ha dado clase" if de_entrenador else "Días que ha entrenado", r["dias"]],
             ["Clases" if de_entrenador else "Sesiones", r["sesiones"]]]
    if de_entrenador:
        filas.append(["Horas", round(r["minutos"] / 60, 2)])
    filas += [["Clases que no ha estado" if de_entrenador else "Faltas", r["faltas"]],
              ["Motivos", informe.lista(r["motivos"])],
              ["Libre, sin pista" if de_entrenador else "Sin pista", r["sin_pista"]],
              ["Torneos", r["torneos"]], ["Días de torneo", r["dias_torneo"]]]
    informe.hoja(wb, "Resumen", [f["nombre"], ""], filas, [34, 40])
    if de_entrenador:
        estados = dict(SesionEntrenador.Estado.choices)
        cols = ["Fecha", "Día", "Franja", "De", "A", "Horas", "Estado", "Motivo", "Pista", "Jugadores"]
        filas = [[s["fecha"], informe.DIAS[s["fecha"].weekday()], s["turno"], s["hora_inicio"], s["hora_fin"],
                  round(s["minutos"] / 60, 2) if s["estado"] == "DA_CLASE" else 0, estados[s["estado"]],
                  s["motivo"], s["pistas"], s["jugadores"]] for s in f["sesiones"]]
        anchos = [12, 6, 8, 7, 7, 8, 11, 30, 20, 10]
    else:
        estados = dict(SesionJugador.Estado.choices)
        cols = ["Fecha", "Día", "Franja", "De", "A", "Estado", "Motivo", "Nota", "Sede", "Pista", "Entrenador"]
        filas = [[s["fecha"], informe.DIAS[s["fecha"].weekday()], s["turno"], s["hora_inicio"], s["hora_fin"],
                  estados[s["estado"]], s["motivo"], s["nota"], s["sede"], s["pista"], s["entrenador"]]
                 for s in f["sesiones"]]
        anchos = [12, 6, 9, 7, 7, 11, 24, 26, 18, 7, 24]
    informe.hoja(wb, "Entrenamientos", cols, filas, anchos)
    informe.hoja(
        wb, "Torneos", ["Del", "Al", "Torneo", "Circuito", "Nivel", "Lugar", "Acompaña", "Días",
                        "De esos, en el cuadrante", "Estado"],
        [[t["fecha_inicio"], t["fecha_fin"], t["nombre"], t["circuito"], t["nivel"], t["lugar"],
          ", ".join(t["acompanantes"]) or t["acompanante_nota"], t["dias"], t["en_el_club"],
          "Asistido" if t["asistido"] else "Confirmado, pero estaba entrenando" if t["dudoso"]
          else "Sin confirmar"] for t in f["torneos"]],
        [12, 12, 40, 18, 10, 24, 28, 7, 13, 34])
    for ws in wb:
        for fila in ws.iter_rows(min_row=2):
            for c in fila:
                if c.is_date:
                    c.number_format = "dd/mm/yyyy"
    salida = BytesIO()
    wb.save(salida)
    return salida.getvalue()
