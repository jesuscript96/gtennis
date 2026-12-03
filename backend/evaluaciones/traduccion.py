"""El PDF para la familia en su idioma (02/11/2026).

En la app todo se escribe y se revisa en español; solo el PDF que se envía a
una familia que lo pide en inglés sale traducido. La traducción se guarda en
la propia evaluación (`traduccion`) con una firma de los textos de origen: si
nadie cambia nada, no se vuelve a pedir a Claude. Si Claude falla, quien llama
recibe `ia.IANoDisponible`.
"""
import hashlib
import json
import re

from . import catalogo, ia


def _traducir(obj, textos, origen, idioma):
    if idioma == origen or not textos:
        return textos
    jugador = obj.jugador
    nombre, sexo = jugador.nombre.split()[0], jugador.sexo or ""
    firma = hashlib.sha1(json.dumps([idioma, nombre, sexo, textos], sort_keys=True, ensure_ascii=False)
                         .encode()).hexdigest()
    cache = obj.traduccion or {}
    if cache.get("firma") == firma:
        return cache["textos"]
    out = ia.traducir(textos, idioma, nombre, sexo)
    obj.traduccion = {"firma": firma, "textos": out}
    obj.save(update_fields=["traduccion"])
    return out


def parrafos(texto):
    """Los párrafos de un apartado: separados por una línea en blanco; un salto
    de línea suelto queda como un espacio."""
    return [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n", texto or "") if p.strip()]


def secciones(obj, origen, idioma):
    """Los apartados de un informe de texto (03/12/2026) en `idioma`:
    [{"titulo", "parrafos"}]. Cada título y cada párrafo se traduce aparte."""
    apartados = [(s.get("titulo") or "", parrafos(s.get("texto"))) for s in obj.texto or []]
    apartados = [(t, ps) for t, ps in apartados if ps]
    textos = {}
    for i, (titulo, ps) in enumerate(apartados):
        if titulo.strip():
            textos[f"s{i}_t"] = titulo.strip()
        textos.update({f"s{i}_p{j}": p for j, p in enumerate(ps)})
    out = _traducir(obj, textos, origen, idioma)
    return [{"titulo": out.get(f"s{i}_t", ""), "parrafos": [out[f"s{i}_p{j}"] for j in range(len(ps))]}
            for i, (_, ps) in enumerate(apartados)]


def tenis(ev, idioma):
    """Los textos de la evaluación de tenis en `idioma`:
    `{"comentarios": {bloque: texto}, "fortalezas": [...], "mejoras": [...]}`;
    si es de texto, además `"secciones"` (y lo demás vacío)."""
    if ev.formato == "TEXTO":
        return {"comentarios": {}, "fortalezas": [], "mejoras": [],
                "secciones": secciones(ev, ev.idioma, idioma)}
    fortalezas = [f for f in ev.fortalezas if f.strip()]
    mejoras = [m for m in ev.mejoras if m.strip()]
    textos = {f"c_{k}": c["pulido"] for k, c in ev.comentarios.items() if (c or {}).get("pulido")}
    textos.update({f"f_{i}": f for i, f in enumerate(fortalezas)})
    textos.update({f"m_{i}": m for i, m in enumerate(mejoras)})
    out = _traducir(ev, textos, ev.idioma, idioma)
    return {
        "comentarios": {k[2:]: v for k, v in out.items() if k.startswith("c_")},
        "fortalezas": [out[f"f_{i}"] for i in range(len(fortalezas))],
        "mejoras": [out[f"m_{i}"] for i in range(len(mejoras))],
    }


def fisica(evf, idioma):
    """Los textos del preparador físico (se escriben en español) en `idioma`.
    Si es de texto, `{"secciones": [...]}`."""
    if evf.formato == "TEXTO":
        return {"secciones": secciones(evf, "ES", idioma)}
    textos = {k: v for k, v in evf.textos.items() if k in dict(catalogo.TEXTOS_FISICO) and (v or "").strip()}
    return _traducir(evf, textos, "ES", idioma)
