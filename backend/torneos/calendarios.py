"""El calendario de torneos en PDF cuando se quiera (10/12/2026, Sergio).

Desde la página de cada jugador se elige el periodo: como el correo a las
familias (este mes y el siguiente; con el mes empezado, lo que queda de él y
los dos siguientes), toda la temporada desde hoy o entre dos fechas. Desde
«Torneos por jugador», los de un grupo de una vez: un ZIP con un PDF por
jugador, cada uno en el idioma de su familia si no se elige otro. Todos llevan
las normas de torneos al final, como el correo.
"""
import io
import re
import zipfile

from django.utils import timezone

from . import mensual, pdf
from .por_jugador import ficha, torneos_de
from .serializers import es_de_tardes

CORREO, TEMPORADA, FECHAS = "correo", "temporada", "fechas"
PERIODOS = (CORREO, TEMPORADA, FECHAS)
# Un ZIP sale en una sola petición (≈1 s por PDF en Fly): un grupo cabe de sobra.
MAX_JUGADORES = 80


class PeriodoError(ValueError):
    """Algo que el usuario tiene que saber (se devuelve como 400)."""


def periodo(tipo=CORREO, desde=None, hasta=None, hoy=None):
    """(desde, hasta) del PDF; `hasta` None es sin final."""
    tipo = tipo or CORREO
    if tipo not in PERIODOS:
        raise PeriodoError(f"Periodo desconocido: «{tipo}».")
    desde = desde or hoy or timezone.localdate()
    if tipo == TEMPORADA:
        return desde, None
    if tipo == FECHAS:
        if hasta is not None and hasta < desde:
            raise PeriodoError("La fecha final va antes que la de inicio.")
        return desde, hasta
    return desde, mensual.fin_del_tramo(mensual.primero_de_mes(desde), desde)


def titulo(tipo, desde, hasta, idioma="ES"):
    """(subtítulo del PDF, final del nombre del fichero)."""
    t = pdf.textos(idioma)
    if (tipo or CORREO) == CORREO:
        meses = pdf.lista_meses(mensual.meses_del_tramo(desde, hasta), idioma)
        return t["meses_correo"].format(meses=meses), meses
    if hasta is None:
        return (t["desde"].format(fecha=pdf.fecha_larga(desde, idioma)),
                t["desde_corto"].format(fecha=pdf.fecha_corta(desde, idioma)))
    fechas = {"desde": pdf.fecha_corta(desde, idioma), "hasta": pdf.fecha_corta(hasta, idioma)}
    return t["entre"].format(**fechas), t["entre_corto"].format(**fechas)


def _pdf(jugador, torneos, tipo, desde, hasta, idioma):
    subtitulo, sufijo = titulo(tipo, desde, hasta, idioma)
    return mensual.calendario_pdf(ficha(jugador), torneos, subtitulo, sufijo, idioma,
                                  mensual.normas(idioma), pdf.foto_de(jugador))


def pdf_de(jugador, idioma="ES", tipo=CORREO, desde=None, hasta=None, hoy=None):
    """(nombre del fichero, PDF) de un jugador para ese periodo."""
    d, h = periodo(tipo, desde, hasta, hoy)
    return _pdf(jugador, torneos_de(jugador, desde=d, hasta=h), tipo, d, h, idioma)


def zip_de(jugadores, idioma=None, tipo=CORREO, desde=None, hasta=None, hoy=None):
    """(ZIP, cuántos PDF lleva, nombres de los que no tienen torneos en esas
    fechas y se quedan fuera). `idioma` None = el de cada familia."""
    jugadores = list(jugadores)
    if len(jugadores) > MAX_JUGADORES:
        raise PeriodoError(f"Como mucho {MAX_JUGADORES} jugadores a la vez: filtra por grupo.")
    d, h = periodo(tipo, desde, hasta, hoy)
    buf, hechos, sin, usados = io.BytesIO(), 0, [], set()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for j in jugadores:
            torneos = torneos_de(j, desde=d, hasta=h)
            if not torneos:
                sin.append(j.nombre)
                continue
            nombre, contenido = _pdf(j, torneos, tipo, d, h, idioma or mensual.idioma_de(j))
            if nombre.lower() in usados:  # dos fichas con el mismo nombre
                nombre = f"{nombre[:-4]} ({j.id}).pdf"
            usados.add(nombre.lower())
            z.writestr(nombre, contenido)
            hechos += 1
    return buf.getvalue(), hechos, sin


def nombre_zip(grupo, tipo, desde, hasta):
    _, sufijo = titulo(tipo, desde, hasta)
    grupo = re.sub(r'[\\/:*?"<>|]', "", grupo or "").strip()[:60]
    return " ".join(x for x in ("Calendarios de torneos", grupo, sufijo) if x) + ".zip"


# ---------------------------------------------------------------- grupos

SIN_GRUPO = {"grupo": "sin-grupo", "grupo_nombre": "Sin grupo", "color": "", "grupo_orden": 90}
TARDES = {"grupo": "tardes", "grupo_nombre": "Competición de tardes", "color": "", "grupo_orden": 95}


def grupo_de(jugador, mapa):
    """Su grupo de color, como en Grupos (`grupos.Mapa`: el del head coach de
    la columna de su responsable), para filtrar «Torneos por jugador» y sacar
    los calendarios de un grupo. Los de Competición de tardes, aparte."""
    if jugador is None:
        return SIN_GRUPO
    if es_de_tardes(jugador):
        return TARDES
    bloque, _ = mapa.de(jugador)
    if bloque is None:
        return SIN_GRUPO
    return {"grupo": f"color-{bloque.id}", "grupo_nombre": f"Grupo {bloque.get_color_display().lower()} · {bloque.nombre}",
            "color": bloque.color, "grupo_orden": mapa.orden_color(bloque)}
