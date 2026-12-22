"""El informe en PDF: lo que se guarda en Drive y lo que se enviará a las familias.

Se maqueta en HTML (`informe/informe.html`) y WeasyPrint lo pasa a PDF. Los
textos fijos van en el idioma del informe; los nombres de bloque y criterio
salen del catálogo.
"""
import base64
import logging
import math
import re
from pathlib import Path

from django.template import Context, Template
from django.utils import timezone

from . import catalogo, traduccion

log = logging.getLogger(__name__)

CARPETA = Path(__file__).parent / "informe"
# Perímetro del anillo de cada bloque en la portada (r = 26 en la plantilla).
PERIMETRO = 2 * math.pi * 26

TEXTOS = {
    "ES": {
        "lang": "es", "informe": "Informe de rendimiento", "academia": "Alto rendimiento",
        "evaluado": "Evaluado por", "media": "Media global", "sobre": "sobre 5",
        "nota_media": "Media de las 34 notas, del 1 al 5, que ha puesto el entrenador.",
        "por_bloque": "Rendimiento por bloque", "punto_fuerte": "Punto fuerte", "a_trabajar": "A trabajar",
        "escala_corta": "34 aspectos puntuados del 1 al 5 por su entrenador.", "fortalezas": "Fortalezas", "mejoras": "Áreas de mejora",
        "competicion": "Competición", "detalle": "Detalle por bloque",
        "escala": "Cada aspecto se puntúa del 1 al 5. Debajo, el comentario del entrenador.",
        "sin_observaciones": "Sin observaciones", "sin_resultados": "Sin resultados registrados",
        "fisico_titulo": "Preparación física", "fisico_sub": "Evaluación trimestral del preparador físico. Cada aspecto del 1 al 5.",
        "tenis": "Tenis", "preparador": "Preparación física", "vs_anterior": "vs. informe anterior",
        "academia_tardes": "Competición de tardes", "academia_invitado": "Jugador invitado",
        "valoracion": "Valoración del entrenador", "texto_sub": "Valoración escrita por su entrenador.",
        "fisico_texto_sub": "Valoración del preparador físico.",
        "meses": ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
                  "septiembre", "octubre", "noviembre", "diciembre"],
    },
    "EN": {
        "lang": "en", "informe": "Performance report", "academia": "High performance",
        "evaluado": "Assessed by", "media": "Overall average", "sobre": "out of 5",
        "nota_media": "Average of the 34 scores, from 1 to 5, given by the coach.",
        "por_bloque": "Performance by area", "punto_fuerte": "Strongest area", "a_trabajar": "Focus area",
        "escala_corta": "34 aspects scored from 1 to 5 by the coach.", "fortalezas": "Strengths", "mejoras": "Areas to improve",
        "competicion": "Competition", "detalle": "Detail by area",
        "escala": "Each aspect is scored from 1 to 5. Below, the coach's comment.",
        "sin_observaciones": "No observations", "sin_resultados": "No results recorded",
        "fisico_titulo": "Physical preparation", "fisico_sub": "Quarterly assessment by the strength and conditioning coach. Each aspect from 1 to 5.",
        "tenis": "Tennis", "preparador": "Physical preparation", "vs_anterior": "vs. previous report",
        "academia_tardes": "Afternoon competition", "academia_invitado": "Guest player",
        "valoracion": "Coach's assessment", "texto_sub": "Written assessment by the coach.",
        "fisico_texto_sub": "Assessment by the strength and conditioning coach.",
        "meses": ["January", "February", "March", "April", "May", "June", "July", "August",
                  "September", "October", "November", "December"],
    },
}


def _num(valor, idioma):
    if valor is None:
        return "—"
    texto = f"{valor:.1f}"
    return texto.replace(".", ",") if idioma == "ES" else texto


def _fecha(d, t):
    mes = t["meses"][d.month - 1]
    return f"{d.day} de {mes} de {d.year}" if t["lang"] == "es" else f"{d.day} {mes} {d.year}"


def nombre(ev, idioma=None):
    """`Xu Guilin-22-07-2026-EN.pdf`"""
    jugador = re.sub(r'[\\/:*?"<>|]', "", ev.jugador.nombre).strip()
    return f"{jugador}-{ev.fecha:%d-%m-%Y}-{idioma or ev.idioma}.pdf"


def _iniciales(nombre):
    """Las dos primeras letras de nombre y apellido, sin comillas ni signos."""
    palabras = [p for p in nombre.split() if any(c.isalpha() for c in p)]
    return "".join(next(c for c in p if c.isalpha()) for p in palabras[:2]).upper()


def _foto(jugador):
    """La foto del jugador incrustada (data URI). Si no tiene o no se puede
    bajar, la plantilla pone sus iniciales en el mismo hueco."""
    url = getattr(jugador, "foto_url", "")
    if not url:
        return ""
    try:
        import requests

        r = requests.get(url, timeout=6)
        tipo = r.headers.get("Content-Type", "").split(";")[0]
        if r.ok and tipo.startswith("image/") and len(r.content) < 8_000_000:
            return f"data:{tipo};base64,{base64.b64encode(r.content).decode()}"
    except Exception:
        log.warning("No se ha podido bajar la foto de %s", jugador, exc_info=True)
    return ""


# Los textos que hablan de la escala del tenis; el de la física
# (`fisico_sub`) va aparte, con la escala de la evaluación física.
_TEXTOS_ESCALA = ("sobre", "nota_media", "escala_corta", "escala")


def _con_escala(t, escala):
    if escala == 5:
        return t
    cambia = lambda v: (v.replace("del 1 al 5", f"del 1 al {escala}").replace("from 1 to 5", f"from 1 to {escala}")
                        .replace("sobre 5", f"sobre {escala}").replace("out of 5", f"out of {escala}"))
    return {k: cambia(v) if k in _TEXTOS_ESCALA else v for k, v in t.items()}


def _destacado(frases):
    """La primera frase del entrenador para un recuadro de la portada; si es
    larga, con letra más pequeña para que quepa."""
    texto = next((f.strip() for f in frases or [] if f and f.strip()), "") or "—"
    return {"texto": texto, "tam": "" if len(texto) <= 24 else "larga" if len(texto) <= 44 else "muy-larga"}


def _pie(t, ev):
    # El pie va dentro de una regla CSS: se escapa como CSS, no como HTML.
    pie = f"G Tenis · {t['informe']} · {ev.jugador.nombre}"
    return re.sub(r"[<>]", "", pie).replace("\\", "\\\\").replace('"', '\\"')


def datos(ev, idioma=None):
    """Todo lo que pinta la plantilla, ya calculado y formateado, en `idioma`
    (por defecto, el de la evaluación). Los textos del entrenador se traducen
    si hace falta (`traduccion.tenis`)."""
    idioma = idioma or ev.idioma
    escala = ev.escala or 5
    t = _con_escala(TEXTOS[idioma], escala)
    en = idioma == "EN"
    tr = traduccion.tenis(ev, idioma)
    if ev.formato == "TEXTO":
        # Informe de texto (03/12/2026): la portada y los apartados, sin notas.
        return {"t": t, "escala": escala, "pie": _pie(t, ev), "jugador": ev.jugador.nombre,
                "entrenador": ev.nombre_evaluador, "fecha": _fecha(ev.fecha, t),
                "iniciales": _iniciales(ev.jugador.nombre), "foto": _foto(ev.jugador),
                "texto": tr["secciones"]}
    bloques = []
    for i, b in enumerate(catalogo.BLOQUES, 1):
        notas = [ev.puntuaciones.get(k) for k, _, _ in b["criterios"]]
        puestas = [n for n in notas if n]
        media = sum(puestas) / len(puestas) if puestas else None
        bloques.append({
            "n": i,
            "titulo": b["titulo_en"] if en else b["titulo"],
            "corto": b["corto_en"] if en else b["corto"],
            "media_num": media,
            "media": _num(media, idioma),
            # Como texto: Django pintaría los decimales con coma y el SVG/CSS no lo entiende.
            "ancho": f"{(media or 0) / escala * 100:.1f}",
            "arco": f"{(media or 0) / escala * PERIMETRO:.2f}",
            "comentario": tr["comentarios"].get(b["clave"], ""),
            "criterios": [{
                "etiqueta": en_ if en else es,
                "nota": n or "—",
                "segmentos": [bool(n) and i < n for i in range(escala)],
            } for (_, es, en_), n in zip(b["criterios"], notas)],
        })
    todas = [n for n in ev.puntuaciones.values() if n]
    ordenados = sorted(bloques, key=lambda b: -(b["media_num"] or 0))
    return {
        "t": t,
        "escala": escala,
        # La leyenda de la página 2: algo más de la mitad encendida.
        "leyenda": [i < round(escala * 0.6) for i in range(escala)],
        "pie": _pie(t, ev),
        "jugador": ev.jugador.nombre,
        "entrenador": ev.nombre_evaluador,
        "fecha": _fecha(ev.fecha, t),
        "media": _num(sum(todas) / len(todas) if todas else None, idioma),
        "bloques": bloques,
        "pares": [bloques[i:i + 2] for i in range(0, len(bloques), 2)],
        "filas_anillos": [bloques[:4], bloques[4:]],
        # «Punto fuerte» y «A trabajar» de la portada: lo primero que escribió
        # el entrenador, no el bloque con más o menos nota (Sergio, 12/11/2026:
        # eso lo ponen los entrenadores, no la app).
        "punto_fuerte": _destacado(tr["fortalezas"]),
        "a_trabajar": _destacado(tr["mejoras"]),
        "ordenados": ordenados,
        "iniciales": _iniciales(ev.jugador.nombre),
        "foto": _foto(ev.jugador),
        "fortalezas": tr["fortalezas"],
        "mejoras": tr["mejoras"],
        "competicion": tr["comentarios"].get(catalogo.COMPETICION, ""),
    }


def html(ev, idioma=None):
    plantilla = Template((CARPETA / "informe.html").read_text(encoding="utf-8"))
    return plantilla.render(Context(datos(ev, idioma)))


def generar(ev, idioma=None):
    """Los bytes del PDF."""
    from weasyprint import HTML  # carga pango: solo cuando de verdad se genera

    return HTML(string=html(ev, idioma), base_url=str(CARPETA)).write_pdf()


# --- Informe conjunto de Competición de tardes (27/10/2026) -----------------

def _foto_subida(jugador):
    from .models import FotoJugador

    f = FotoJugador.objects.filter(jugador=jugador).first()
    if f is None:
        return ""
    return f"data:{f.tipo};base64,{base64.b64encode(bytes(f.imagen)).decode()}"


def _media(puntuaciones, claves):
    notas = [puntuaciones.get(k) for k in claves if puntuaciones.get(k)]
    return sum(notas) / len(notas) if notas else None


def _evol(actual, anterior, idioma):
    """Flecha y diferencia respecto al informe anterior («▲ 0,5»)."""
    if actual is None or anterior is None:
        return None
    d = actual - anterior
    if abs(d) < 0.05:
        return {"dir": "igual", "txt": "="}
    return {"dir": "sube" if d > 0 else "baja", "txt": f"{'▲' if d > 0 else '▼'} {_num(abs(d), idioma)}"}


def anterior(inf):
    """El último informe validado del jugador antes de este."""
    from .models import Informe

    qs = inf.jugador.informes.filter(estado=Informe.Estado.VALIDADO, validado_en__isnull=False).exclude(pk=inf.pk)
    if inf.validado_en:
        qs = qs.filter(validado_en__lt=inf.validado_en)
    return qs.order_by("-validado_en").select_related("tenis", "fisica").first()


def datos_fisico(inf, idioma):
    ev = inf.fisica
    en = idioma == "EN"
    escala = ev.escala or 5
    t = TEXTOS[idioma]
    if ev.formato == "TEXTO":
        return {"escala": escala, "sub": t["fisico_texto_sub"], "evaluador": ev.nombre_evaluador,
                "bloques": [], "textos": [], "sin_observaciones": t["sin_observaciones"],
                "texto": traduccion.fisica(ev, idioma)["secciones"]}
    previo = anterior(inf)
    # Uno de texto puede guardar notas sueltas de antes de cambiarlo: no cuentan.
    prev_p = (previo.fisica.puntuaciones
              if previo and previo.fisica and previo.fisica.formato != "TEXTO" else None)
    # Si el anterior se puntuó con otra escala (del 1 al 5), se lleva a la de ahora.
    factor = escala / (previo.fisica.escala or 5) if prev_p else 1
    bloques = []
    for b in catalogo.BLOQUES_FISICO:
        claves = [c[0] for c in b["criterios"]]
        media = _media(ev.puntuaciones, claves)
        antes = _media(prev_p, claves) if prev_p else None
        bloques.append({
            "titulo": catalogo.FISICO_EN[b["clave"]] if en else b["titulo"],
            "corto": catalogo.CORTO_FISICO[b["clave"]][1 if en else 0],
            "media": _num(media, idioma),
            "arco": f"{(media or 0) / escala * PERIMETRO:.2f}",
            "evol": _evol(media, None if antes is None else antes * factor, idioma),
            "criterios": [{
                "etiqueta": catalogo.FISICO_EN[k] if en else e,
                "nota": ev.puntuaciones.get(k) or "—",
                "segmentos": [bool(ev.puntuaciones.get(k)) and i < ev.puntuaciones.get(k) for i in range(escala)],
            } for k, e, _ in b["criterios"]],
        })
    textos = traduccion.fisica(ev, idioma)
    t = TEXTOS[idioma]
    sub = t["fisico_sub"]
    if escala != 5:
        sub = sub.replace("del 1 al 5", f"del 1 al {escala}").replace("from 1 to 5", f"from 1 to {escala}")
    return {
        "escala": escala,
        "sub": sub,
        "evaluador": ev.nombre_evaluador,
        "bloques": bloques,
        "textos": [{"etiqueta": catalogo.FISICO_EN[k] if en else e, "texto": textos.get(k, "")}
                   for k, e in catalogo.TEXTOS_FISICO],
        "sin_observaciones": t["sin_observaciones"],
    }


def datos_informe(inf, idioma="ES"):
    """El informe: en español para la app y dirección; en el idioma de la
    familia para el PDF que se le envía (02/11/2026). Tardes lleva además la
    página física; Alto rendimiento, solo tenis (12/11/2026)."""
    d = datos(inf.tenis, idioma)
    if inf.circuito == "tardes":
        d["t"] = {**d["t"], "academia": d["t"]["academia_tardes"]}
    elif inf.circuito == "invitado":
        # Invitados (01/12/2026): cabecera propia; su informe no es trimestral.
        d["t"] = {**d["t"], "academia": d["t"]["academia_invitado"]}
    previo = anterior(inf)
    if previo and previo.tenis and previo.tenis.formato != "TEXTO" and not d.get("texto"):
        # Si el anterior se puntuó con otra escala (del 1 al 5), se lleva a la de ahora.
        factor = (inf.tenis.escala or 5) / (previo.tenis.escala or 5)

        def antes(claves):
            m = _media(previo.tenis.puntuaciones, claves)
            return None if m is None else m * factor

        for b, cat in zip(d["bloques"], catalogo.BLOQUES):
            claves = [c[0] for c in cat["criterios"]]
            b["evol"] = _evol(b["media_num"], antes(claves), idioma)
        actual = _media(inf.tenis.puntuaciones, catalogo.CRITERIOS)
        d["evol_media"] = _evol(actual, antes(catalogo.CRITERIOS), idioma)
    # La página física solo sale terminada: en Alto rendimiento puede estar a medias.
    from .models import EvaluacionFisica

    d["fisico"] = (datos_fisico(inf, idioma)
                   if inf.fisica and inf.fisica.estado == EvaluacionFisica.Estado.TERMINADA else None)
    if d["fisico"] and inf.circuito == "invitado":
        d["fisico"]["sub"] = (d["fisico"]["sub"].replace("Evaluación trimestral del", "Evaluación del")
                              .replace("Quarterly assessment by", "Assessment by"))
        sin_ciclo = {"puntos_fuertes": ("Puntos fuertes", "Strengths"),
                     "a_mejorar": ("Aspectos físicos prioritarios a mejorar", "Physical priorities to work on")}
        for (clave, _), texto in zip(catalogo.TEXTOS_FISICO, d["fisico"]["textos"]):
            if clave in sin_ciclo:
                texto["etiqueta"] = sin_ciclo[clave][1 if idioma == "EN" else 0]
    d["foto"] = _foto_subida(inf.jugador) or d["foto"]
    if inf.validado_en:
        d["fecha"] = _fecha(timezone.localtime(inf.validado_en).date(), d["t"])
    return d


def nombre_informe(inf, idioma="ES"):
    jugador = re.sub(r'[\\/:*?"<>|]', "", inf.jugador.nombre).strip()
    fecha = timezone.localtime(inf.validado_en).date() if inf.validado_en else timezone.localdate()
    return f"{jugador}-{fecha:%d-%m-%Y}-{idioma}.pdf"


def html_informe(inf, idioma="ES"):
    plantilla = Template((CARPETA / "informe.html").read_text(encoding="utf-8"))
    return plantilla.render(Context(datos_informe(inf, idioma)))


def generar_informe(inf, idioma="ES"):
    from weasyprint import HTML

    return HTML(string=html_informe(inf, idioma), base_url=str(CARPETA)).write_pdf()
