"""Los catálogos de la parte física, de ida y vuelta en Excel (17/12/2026).

`exportar_*` escribe el Excel que se le pasa al fisio (o a Josep) con lo que
hay ahora en la base de datos; `leer_*` lee ese mismo Excel cuando lo
devuelven corregido, y `cargar` lo deja en la base de datos:
- lo que está en el Excel se crea o se actualiza;
- lo que ya no está, o lleva «No» en «¿Se usa?», se desactiva (no se borra:
  puede haber lesiones o valoraciones que lo usan).

`cargar` recibe las clases de modelo para poder usarse también desde una
migración (con los modelos históricos).
"""
from django.utils.text import slugify

TEJIDOS = [("MUSCULO", "Músculo"), ("TENDON", "Tendón"), ("ARTICULACION", "Articulación"),
           ("HUESO", "Hueso"), ("OTRO", "Otro")]
TEJIDO_DE_NOMBRE = {n.lower(): c for c, n in TEJIDOS} | {c.lower(): c for c, _ in TEJIDOS}
NOMBRE_TEJIDO = dict(TEJIDOS)


def _si(valor, por_defecto=True):
    if valor is None or str(valor).strip() == "":
        return por_defecto
    return str(valor).strip().lower() in ("sí", "si", "s", "x", "1", "true", "yes")


def _codigo(texto, usados):
    base = slugify(texto)[:36].replace("-", "_") or "x"
    codigo, n = base, 2
    while codigo in usados:
        codigo, n = f"{base}_{n}", n + 1
    usados.add(codigo)
    return codigo


# --- Carga ---------------------------------------------------------------

def cargar(modelos, zonas=None, tipos=None, movilidad=None, pruebas=None):
    """Deja los catálogos como dicen los datos. `modelos` = {"ZonaLesion": …,
    "EstructuraLesion": …, …}. Cada parte es opcional.

    zonas: [(codigo|None, nombre, con_lado, {tejido: [(estructura, se_usa)]})]
    tipos: {tejido: [(nombre, se_usa)]}
    movilidad: [(codigo|None, nombre, descripcion, peso, se_usa,
                 [(codigo|None, texto, peso, por_lado, se_usa)])]
    pruebas: la lista de `semilla.PRUEBAS`.
    Devuelve un resumen {"zonas": n, "estructuras": n, …}.
    """
    r = {}
    if zonas is not None:
        r.update(_cargar_zonas(modelos["ZonaLesion"], modelos["EstructuraLesion"], zonas))
    if tipos is not None:
        r["tipos"] = _cargar_tipos(modelos["TipoLesion"], tipos)
    if movilidad is not None:
        r.update(_cargar_movilidad(modelos["TestMovilidad"], modelos["ItemMovilidad"], movilidad))
    if pruebas is not None:
        r["pruebas"] = _cargar_pruebas(modelos["PruebaFisica"], pruebas)
    return r


def _cargar_zonas(Zona, Estructura, zonas):
    usados = set(Zona.objects.values_list("codigo", flat=True))
    vistas_z, vistas_e, n_e = set(), set(), 0
    for orden, (codigo, nombre, con_lado, por_tejido) in enumerate(zonas):
        zona = (Zona.objects.filter(codigo=codigo).first() if codigo else None) \
            or Zona.objects.filter(nombre__iexact=nombre).first()
        if zona is None:
            zona = Zona(codigo=codigo if codigo and codigo not in usados else _codigo(nombre, usados))
        zona.nombre, zona.con_lado, zona.orden, zona.activa = nombre, bool(con_lado), orden, True
        zona.save()
        vistas_z.add(zona.pk)
        for tejido, lista in por_tejido.items():
            for o, item in enumerate(lista):
                texto, se_usa = (item, True) if isinstance(item, str) else item
                e, _ = Estructura.objects.get_or_create(zona=zona, tejido=tejido, nombre=texto)
                e.orden, e.activa = o, bool(se_usa)
                e.save()
                vistas_e.add(e.pk)
                n_e += 1
    Zona.objects.exclude(pk__in=vistas_z).update(activa=False)
    Estructura.objects.exclude(pk__in=vistas_e).update(activa=False)
    return {"zonas": len(vistas_z), "estructuras": n_e}


def _cargar_tipos(Tipo, tipos):
    vistos = set()
    for tejido, lista in tipos.items():
        for o, item in enumerate(lista):
            nombre, se_usa = (item, True) if isinstance(item, str) else item
            t, _ = Tipo.objects.get_or_create(tejido=tejido, nombre=nombre)
            t.orden, t.activo = o, bool(se_usa)
            t.save()
            vistos.add(t.pk)
    Tipo.objects.exclude(pk__in=vistos).update(activo=False)
    return len(vistos)


def _cargar_movilidad(Test, Item, tests):
    usados = set(Test.objects.values_list("codigo", flat=True))
    vistos_t, vistos_i = set(), set()
    for orden, (codigo, nombre, descripcion, peso, se_usa, items) in enumerate(tests):
        test = (Test.objects.filter(codigo=codigo).first() if codigo else None) \
            or Test.objects.filter(nombre__iexact=nombre).first()
        if test is None:
            test = Test(codigo=codigo if codigo and codigo not in usados else _codigo(nombre, usados))
        test.nombre, test.descripcion, test.orden = nombre, descripcion or "", orden
        test.peso, test.activo = max(1, int(peso or 1)), bool(se_usa)
        test.save()
        vistos_t.add(test.pk)
        cod_items = set(Item.objects.filter(test=test).values_list("codigo", flat=True))
        for o, (icod, texto, ipeso, por_lado, iusa) in enumerate(items):
            item = (Item.objects.filter(test=test, codigo=icod).first() if icod else None) \
                or Item.objects.filter(test=test, texto__iexact=texto).first()
            if item is None:
                item = Item(test=test, codigo=icod if icod and icod not in cod_items else _codigo(texto, cod_items))
            item.texto, item.orden, item.por_lado, item.activo = texto, o, bool(por_lado), bool(iusa)
            item.peso = min(3, max(1, int(ipeso or 1)))
            item.save()
            vistos_i.add(item.pk)
    Test.objects.exclude(pk__in=vistos_t).update(activo=False)
    Item.objects.exclude(pk__in=vistos_i).update(activo=False)
    return {"tests_movilidad": len(vistos_t), "items_movilidad": len(vistos_i)}


def _cargar_pruebas(Prueba, pruebas):
    for orden, (codigo, nombre, bloque, unidad, por_lado, mejor, tipo, ajustes, ayuda) in enumerate(pruebas):
        Prueba.objects.update_or_create(codigo=codigo, defaults=dict(
            nombre=nombre, bloque=bloque, unidad=unidad, por_lado=por_lado, mejor=mejor, tipo=tipo,
            ajustes=ajustes, ayuda=ayuda, orden=orden, activa=True))
    Prueba.objects.exclude(codigo__in=[p[0] for p in pruebas]).update(activa=False)
    return len(pruebas)


def semilla_como_datos():
    """El borrador de `semilla.py` en el formato de `cargar`."""
    from . import semilla
    zonas = [(c, n, l, {t: list(lista) for t, lista in d.items()}) for c, n, l, d in semilla.ZONAS]
    movilidad = [(c, n, d, p, True, [(ic, it, ip, il, True) for ic, it, ip, il in items])
                 for c, n, d, p, items in semilla.MOVILIDAD]
    return {"zonas": zonas, "tipos": semilla.TIPOS, "movilidad": movilidad, "pruebas": semilla.PRUEBAS}


def modelos_actuales():
    from . import models as m
    return {n: getattr(m, n) for n in ("ZonaLesion", "EstructuraLesion", "TipoLesion", "TestMovilidad",
                                       "ItemMovilidad", "PruebaFisica")}


# --- Excel ---------------------------------------------------------------

def _libro():
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    estilos = {
        "cab": Font(bold=True, color="FFFFFF"),
        "fondo": PatternFill("solid", fgColor="C96442"),
        "gris": PatternFill("solid", fgColor="F4F1EA"),
        "ajuste": Alignment(wrap_text=True, vertical="top"),
        "negrita": Font(bold=True),
    }
    return wb, estilos


def _cabecera(ws, titulos, anchos, e):
    ws.append(titulos)
    for i, ancho in enumerate(anchos, start=1):
        c = ws.cell(row=1, column=i)
        c.font, c.fill = e["cab"], e["fondo"]
        ws.column_dimensions[c.column_letter].width = ancho
    ws.freeze_panes = "A2"


def _leeme(ws, lineas, e):
    ws.column_dimensions["A"].width = 110
    for i, texto in enumerate(lineas, start=1):
        c = ws.cell(row=i, column=1, value=texto)
        c.alignment = e["ajuste"]
        if i == 1:
            c.font = e["negrita"]


def exportar_lesiones(ruta):
    from .models import EstructuraLesion, Lesion, TipoLesion, ZonaLesion

    wb, e = _libro()
    ws = wb.active
    ws.title = "Léeme"
    _leeme(ws, [
        "Lista de lesiones · borrador para el fisio (G Tennis, Alto rendimiento)",
        "",
        "Esta es la lista que sale en la app cuando especificas una lesión, en tres pasos: ZONA → TEJIDO → ESTRUCTURA. "
        "Después, si quieres, el TIPO (qué le pasa: contractura, esguince leve, fractura por estrés…), el lado y cómo se hizo.",
        "",
        "Es un primer borrador hecho a partir de la clasificación de lesiones del Comité Olímpico Internacional (2020) y "
        "de su versión para el tenis de la Federación Internacional (2021), recortada a lo que se ve en una academia. "
        "Corrígela con total libertad:",
        "  · Cambia cualquier nombre, añade filas o quítalas.",
        "  · Para quitar algo puedes borrar la fila o poner «No» en «¿Se usa?».",
        "  · «¿Tiene lado?»: «Sí» si hay que decir izquierdo o derecho (rodilla), «No» si no (zona lumbar).",
        "  · Tejidos: Músculo, Tendón, Articulación, Hueso u Otro. Hueso lo he añadido yo (fracturas por estrés y "
        "zonas de crecimiento, frecuentes en jugadores jóvenes): si prefieres que vaya en Otro, muévelo.",
        "  · En la app, en cada zona y tejido siempre hay además «Otra (escribir)» para lo que no esté en la lista.",
        "  · Usa la columna «Comentarios» para lo que quieras decirme.",
        "",
        "Cuando la tengas, devuélvela tal cual: la app se carga desde este mismo Excel.",
    ], e)

    ws = wb.create_sheet("Lista")
    _cabecera(ws, ["Zona", "¿Tiene lado?", "Tejido", "Estructura", "¿Se usa?", "Comentarios", "código zona"],
              [26, 12, 14, 52, 10, 40, 14], e)
    orden_tejido = [c for c, _ in TEJIDOS]
    for z in ZonaLesion.objects.filter(activa=True):
        for est in sorted(EstructuraLesion.objects.filter(zona=z, activa=True),
                          key=lambda x: (orden_tejido.index(x.tejido), x.orden)):
            ws.append([z.nombre, "Sí" if z.con_lado else "No", NOMBRE_TEJIDO[est.tejido], est.nombre,
                       "Sí", "", z.codigo])
    ws = wb.create_sheet("Tipos de lesión")
    _cabecera(ws, ["Tejido", "Tipo (qué le pasa)", "¿Se usa?", "Comentarios"], [14, 44, 10, 40], e)
    for t in sorted(TipoLesion.objects.filter(activo=True),
                    key=lambda x: ([c for c, _ in TEJIDOS].index(x.tejido), x.orden)):
        ws.append([NOMBRE_TEJIDO[t.tejido], t.nombre, "Sí", ""])
    ws = wb.create_sheet("Cómo se hizo")
    _cabecera(ws, ["Opción", "Comentarios"], [60, 50], e)
    for _, etiqueta in Lesion.Mecanismo.choices:
        ws.append([etiqueta, ""])
    ws.append([])
    ws.append(["Dónde (opcional)", ""])
    for _, etiqueta in Lesion.Donde.choices:
        ws.append([etiqueta, ""])
    wb.save(ruta)


def exportar_movilidad(ruta):
    from openpyxl.worksheet.datavalidation import DataValidation

    from .models import ItemMovilidad, TestMovilidad

    wb, e = _libro()
    ws = wb.active
    ws.title = "Léeme"
    _leeme(ws, [
        "Tests de movilidad · plantilla para el fisio (G Tennis, Alto rendimiento)",
        "",
        "OJO: los cinco tests, sus ítems y sus pesos son un EJEMPLO inventado para que veas cómo funciona. "
        "Cámbialo todo por los tuyos.",
        "",
        "Cómo se rellena en la app: en cada test, cada ítem se marca como NO, LEVE o MARCADO. Si el ítem es «por lado», "
        "se marca en el izquierdo y en el derecho.",
        "",
        "Cómo sale la nota de un test (sobre 10):",
        "  · Cada ítem vale su peso: 1 (poco importante), 2 o 3 (muy importante).",
        "  · LEVE pierde la mitad del peso del ítem; MARCADO, el peso entero; NO, nada.",
        "  · Nota = 10 × (1 − puntos perdidos ÷ suma de los pesos del test).",
        "  · Si el test tiene ítems por lado, se calcula la nota de cada lado y la del test es la del PEOR lado.",
        "  · La nota global de movilidad es la media de los tests hechos; cada test cuenta según su «Peso en la nota global».",
        "",
        "Ejemplo con la sentadilla de esta plantilla (pesos 3, 3, 2, 2, 2, 1, 3 = 16 puntos): si solo «No baja del "
        "paralelo» está marcado, pierde 3 → 10 × (1 − 3/16) = 8,1. Si solo caen los brazos, pierde 1 → 9,4.",
        "En la hoja «Probar la nota» puedes marcar 0, 1 o 2 en cada ítem y ver la nota al momento, para ajustar los pesos "
        "hasta que las notas te cuadren con lo que ves en pista.",
        "",
        "Qué rellenar:",
        "  · Hoja «Tests»: un test por fila, con cómo se hace y su peso en la nota global (normalmente 1).",
        "  · Hoja «Ítems»: lo que miras en cada test, una fila por ítem, con su peso (1 a 3) y si va por lado.",
        "  · Para quitar algo, borra la fila o pon «No» en «¿Se usa?».",
        "  · Si cambias un peso más adelante, la app recalcula también las notas de las valoraciones anteriores, "
        "para que se sigan pudiendo comparar.",
        "",
        "Preguntas para ti (contéstalas en «Comentarios» o de palabra):",
        "  · ¿La nota del test debe ser la del peor lado o la media de los dos?",
        "  · ¿«Leve» y «marcado» te bastan o quieres un tercer nivel?",
        "  · ¿El dolor debe dejar el test directamente en 0 (como en otros tests de movimiento) o restar como un ítem más?",
    ], e)

    ws = wb.create_sheet("Tests")
    _cabecera(ws, ["Test", "Cómo se hace", "Peso en la nota global", "¿Se usa?", "Comentarios", "código"],
              [36, 70, 12, 10, 40, 14], e)
    tests = list(TestMovilidad.objects.filter(activo=True))
    for t in tests:
        ws.append([t.nombre, t.descripcion, t.peso, "Sí", "", t.codigo])
        ws.cell(row=ws.max_row, column=2).alignment = e["ajuste"]

    ws = wb.create_sheet("Ítems")
    _cabecera(ws, ["Test", "Ítem (qué se ve)", "Peso (1 a 3)", "¿Por lado?", "¿Se usa?", "Comentarios", "código"],
              [36, 52, 12, 11, 10, 40, 14], e)
    dv = DataValidation(type="whole", operator="between", formula1="1", formula2="3", allow_blank=False,
                        showErrorMessage=True, errorTitle="Peso", error="El peso va del 1 al 3.")
    ws.add_data_validation(dv)
    items = list(ItemMovilidad.objects.filter(activo=True, test__activo=True).select_related("test"))
    for it in items:
        ws.append([it.test.nombre, it.texto, it.peso, "Sí" if it.por_lado else "No", "Sí", "", it.codigo])
        dv.add(f"C{ws.max_row}")

    # Calculadora: marca 0/1/2 y ve la nota (un solo lado, para probar pesos).
    ws = wb.create_sheet("Probar la nota")
    _cabecera(ws, ["Test", "Ítem", "Peso", "Marca (0 no · 1 leve · 2 marcado)", "Pierde", "", "Test", "Nota /10"],
              [32, 50, 8, 16, 9, 3, 32, 10], e)
    marca_dv = DataValidation(type="whole", operator="between", formula1="0", formula2="2", allow_blank=True)
    ws.add_data_validation(marca_dv)
    fila = 2
    resumen = []
    for t in tests:
        primera = fila
        for it in [i for i in items if i.test_id == t.id]:
            ws.cell(row=fila, column=1, value=t.nombre)
            ws.cell(row=fila, column=2, value=it.texto)
            ws.cell(row=fila, column=3, value=it.peso)
            ws.cell(row=fila, column=4, value=0)
            marca_dv.add(f"D{fila}")
            ws.cell(row=fila, column=5, value=f"=C{fila}*D{fila}/2")
            fila += 1
        resumen.append((t.nombre, primera, fila - 1))
        fila += 1
    for i, (nombre, a, b) in enumerate(resumen, start=2):
        ws.cell(row=i, column=7, value=nombre)
        ws.cell(row=i, column=8, value=f"=ROUND(10*(1-SUM(E{a}:E{b})/SUM(C{a}:C{b})),1)")
        ws.cell(row=i, column=8).font = e["negrita"]
    ws.cell(row=len(resumen) + 3, column=7,
            value="Los pesos de esta hoja son una copia: si los cambias aquí para probar, pásalos luego a «Ítems».")
    wb.save(ruta)


def _filas(ws):
    """Filas de una hoja como dicts por cabecera (sin las vacías)."""
    filas = list(ws.iter_rows(values_only=True))
    if not filas:
        return []
    cab = [str(c or "").strip() for c in filas[0]]
    out = []
    for f in filas[1:]:
        if not any(v not in (None, "") for v in f):
            continue
        out.append({cab[i]: (v.strip() if isinstance(v, str) else v) for i, v in enumerate(f) if i < len(cab)})
    return out


def _tejido(valor, donde):
    t = TEJIDO_DE_NOMBRE.get(str(valor or "").strip().lower())
    if not t:
        raise ValueError(f"{donde}: tejido «{valor}» desconocido (Músculo, Tendón, Articulación, Hueso u Otro).")
    return t


def leer_lesiones(ruta):
    from openpyxl import load_workbook

    wb = load_workbook(ruta, data_only=True)
    zonas = {}
    for n, f in enumerate(_filas(wb["Lista"]), start=2):
        nombre = f.get("Zona")
        if not nombre or not f.get("Estructura"):
            continue
        z = zonas.setdefault(nombre, [f.get("código zona") or None, nombre, _si(f.get("¿Tiene lado?")), {}])
        z[3].setdefault(_tejido(f.get("Tejido"), f"Lista, fila {n}"), []).append(
            (str(f["Estructura"]), _si(f.get("¿Se usa?"))))
    tipos = {}
    if "Tipos de lesión" in wb.sheetnames:
        for n, f in enumerate(_filas(wb["Tipos de lesión"]), start=2):
            if f.get("Tipo (qué le pasa)"):
                tipos.setdefault(_tejido(f.get("Tejido"), f"Tipos de lesión, fila {n}"), []).append(
                    (str(f["Tipo (qué le pasa)"]), _si(f.get("¿Se usa?"))))
    return {"zonas": [tuple(z) for z in zonas.values()], "tipos": tipos or None}


def leer_movilidad(ruta):
    from openpyxl import load_workbook

    wb = load_workbook(ruta, data_only=True)
    tests = {}
    for f in _filas(wb["Tests"]):
        if f.get("Test"):
            tests[f["Test"]] = [f.get("código") or None, f["Test"], f.get("Cómo se hace") or "",
                                f.get("Peso en la nota global") or 1, _si(f.get("¿Se usa?")), []]
    for n, f in enumerate(_filas(wb["Ítems"]), start=2):
        if not f.get("Ítem (qué se ve)"):
            continue
        test = tests.get(f.get("Test"))
        if test is None:
            raise ValueError(f"Ítems, fila {n}: el test «{f.get('Test')}» no está en la hoja «Tests».")
        try:
            peso = int(f.get("Peso (1 a 3)") or 1)
        except (TypeError, ValueError):
            raise ValueError(f"Ítems, fila {n}: el peso va del 1 al 3.")
        if not 1 <= peso <= 3:
            raise ValueError(f"Ítems, fila {n}: el peso va del 1 al 3.")
        test[5].append((f.get("código") or None, str(f["Ítem (qué se ve)"]), peso,
                        _si(f.get("¿Por lado?"), False), _si(f.get("¿Se usa?"))))
    return {"movilidad": [tuple(t) for t in tests.values()]}
