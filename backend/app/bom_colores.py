"""Lectura de los COLORES de las filas de una lista de materiales (LDM) de SERVELEC. SOLO LECTURA: nunca guarda ni modifica el archivo.

Los colores de fila de la LDM significan (reunión de producción):
    blanco   = ítem definido y comprable (sin relleno o relleno blanco)
    amarillo = insumo comercial ya definido que Abastecimiento tiene que codificar en Magnus
    naranja  = ítem sin definir: trabajo de Ingeniería

analizar(ruta) devuelve un diccionario con la cantidad de filas de cada color y los colores reales encontrados (para poder
revisar cómo se interpretó cada uno). Funciona con .xlsx/.xlsm (openpyxl), .xls (xlrd) y .ods (XML)."""
import colorsys
import re
import zipfile
from collections import Counter
from pathlib import Path

from . import ods, xml_seguro

# ------------------------------------------------------------------ clasificación de colores
def hex_a_clase(h):
    """'#RRGGBB' (o None = sin relleno) -> 'blanco' | 'amarillo' | 'naranja' | 'otro'."""
    if not h:
        return "blanco"
    h = h.lstrip("#")
    if len(h) == 8:
        h = h[2:]
    try:
        r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except ValueError:
        return "otro"
    hh, s, v = colorsys.rgb_to_hsv(r, g, b)
    hue = hh * 360
    if s < 0.12 and v > 0.80:
        return "blanco"                              # blanco o gris clarísimo
    if s < 0.12:
        return "otro"                                # grises oscuros, negro
    if 12 <= hue <= 50 and s >= 0.45:
        return "naranja"                             # FFC000 (el «naranja» de la paleta estándar de Excel), F79646, ED7D31…
    if 40 <= hue <= 75:
        return "amarillo"                            # FFFF00, FFFF99, FFF2CC…
    return "otro"


SEVERIDAD = {"blanco": 0, "otro": 1, "amarillo": 2, "naranja": 3}
MAX_LINEAS = 1000            # tope de filas amarillas/naranjas que se guardan por lista (para exportarlas)

# ------------------------------------------------------------------ encabezado de la lista
_CLAVES = ("item", "referencia", "detalle", "codigo", "código", "descripci", "insumo", "cantidad", "fabricante", "proveedor", "unidad")
_HOJA = re.compile(r"material|lista|listado|ldm|bom", re.I)


def _es_encabezado(textos):
    t = " ".join(textos).lower()
    return sum(1 for k in _CLAVES if k in t) >= 2 and len(textos) >= 3


def clasificar_filas(filas):
    """filas = lista de filas; cada fila = lista de (texto, '#RRGGBB' o None) de las celdas con algo escrito.
    Devuelve el resumen de colores por fila de datos (las de debajo del encabezado)."""
    ini, aviso = None, None
    for i, f in enumerate(filas[:60]):
        if _es_encabezado([t for t, _ in f]):
            ini = i
            break
    if ini is None:
        ini, aviso = -1, "no se reconoció el encabezado de columnas: se cuentan todas las filas con 3 celdas o más"
    cuenta, colores, datos = Counter(), Counter(), 0
    muestra = {"amarillo": [], "naranja": [], "otro": []}
    lineas = []                                                          # filas amarillas y naranjas completas (para exportarlas)
    ccod, cdet, ccan = _columnas(filas[ini]) if ini >= 0 else (None, None, None)
    for n, f in enumerate(filas[ini + 1:], ini + 2):                     # n = número de fila en la planilla (empieza en 1)
        celdas = [(t, c) for t, c in f if t not in (None, "")]
        minimo = 2 if ini >= 0 else 3
        if len(celdas) < minimo:
            continue
        primero = str(celdas[0][0]).strip().lower()
        if primero.startswith(("total", "observ", "notas", "nota:")):
            continue
        datos += 1
        clases = []
        for _, c in celdas:
            cl = hex_a_clase(c)
            clases.append(cl)
            colores[(c or "sin relleno", cl)] += 1
        peor = max(clases, key=lambda x: SEVERIDAD[x])
        cuenta[peor] += 1
        if peor in muestra and len(muestra[peor]) < 25:                 # qué filas son (para avisar con detalle)
            muestra[peor].append(" | ".join(str(t).strip()[:40] for t, _ in celdas[:4]))
        if peor in ("amarillo", "naranja") and len(lineas) < MAX_LINEAS:
            g = lambda k: str(f[k][0]).strip()[:120] if k is not None and k < len(f) and f[k][0] not in (None, "") else ""
            lineas.append({"fila": n, "color": peor, "codigo": g(ccod) if ini >= 0 else "", "detalle": g(cdet) if ini >= 0 else "",
                           "cantidad": g(ccan) if ini >= 0 else "",
                           "texto": " | ".join(str(t).strip()[:40] for t, _ in celdas[:4]) if (ini < 0 or not (g(ccod) or g(cdet))) else ""})
    return {"filas": datos, "blanco": cuenta["blanco"], "amarillo": cuenta["amarillo"], "naranja": cuenta["naranja"],
            "otro": cuenta["otro"], "muestra": muestra, "lineas": lineas,
            "colores": {f"{c} → {cl}": n for (c, cl), n in colores.most_common()}, "aviso": aviso}


# ------------------------------------------------------------------ .xlsx
_TEMA_DEFECTO = ["FFFFFF", "000000", "E7E6E6", "44546A", "4472C4", "ED7D31", "A5A5A5", "FFC000", "5B9BD5", "70AD47"]


def _tema(wb):
    """Colores del tema del libro (orden de Excel: claro1, oscuro1, claro2, oscuro2, acento1..6)."""
    try:
        raw = getattr(wb, "loaded_theme", None)
        if not raw:
            return _TEMA_DEFECTO
        raiz = xml_seguro.fromstring(raw)
        esq = next(e for e in raiz.iter() if e.tag.endswith("}clrScheme"))
        por = {}
        for hijo in esq:
            nombre = hijo.tag.split("}")[1]
            c = list(hijo)[0]
            por[nombre] = c.get("val") if c.tag.endswith("srgbClr") else c.get("lastClr")
        orden = ["lt1", "dk1", "lt2", "dk2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6"]
        return [por.get(n) or _TEMA_DEFECTO[i] for i, n in enumerate(orden)]
    except Exception:
        return _TEMA_DEFECTO


def _con_tinte(hexa, tinte):
    if not tinte:
        return hexa
    r, g, b = (int(hexa[i:i + 2], 16) / 255 for i in (0, 2, 4))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    l = l * (1 + tinte) if tinte < 0 else l * (1 - tinte) + tinte
    r, g, b = colorsys.hls_to_rgb(h, max(0, min(1, l)), s)
    return "%02X%02X%02X" % (round(r * 255), round(g * 255), round(b * 255))


def _relleno_xlsx(celda, tema):
    f = celda.fill
    if f is None or f.patternType != "solid":
        return None
    c = f.fgColor
    try:
        if c.type == "rgb" and isinstance(c.rgb, str):
            return "#" + c.rgb[-6:]
        if c.type == "theme":
            return "#" + _con_tinte(tema[c.theme] if c.theme < len(tema) else "FFFFFF", c.tint)
        if c.type == "indexed":
            from openpyxl.styles.colors import COLOR_INDEX
            v = COLOR_INDEX[c.indexed] if c.indexed < len(COLOR_INDEX) else None
            return ("#" + v[-6:]) if isinstance(v, str) else None
    except Exception:
        return None
    return None


def _elegir_hoja(nombres, vacio=None):
    """Hoja de la lista de materiales: la que se llama como tal; si no, la única; si no, la primera."""
    for n in nombres:
        if _HOJA.search(n):
            return n
    return nombres[0] if nombres else vacio


def _leer_xlsx(path):
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True)            # solo lectura: nunca se llama a save()
    try:
        hoja = _elegir_hoja(wb.sheetnames)
        ws = wb[hoja]
        tema = _tema(wb)
        filas = []
        for fila in ws.iter_rows():
            filas.append([(("" if c.value is None else str(c.value).strip()), _relleno_xlsx(c, tema)) for c in fila])
        return hoja, filas
    finally:
        wb.close()


# ------------------------------------------------------------------ .xls
def _leer_xls(path):
    import xlrd
    libro = xlrd.open_workbook(str(path), formatting_info=True, on_demand=True)
    try:
        hoja = _elegir_hoja(libro.sheet_names())
        sh = libro.sheet_by_name(hoja)
        filas = []
        for r in range(sh.nrows):
            fila = []
            for c in range(sh.ncols):
                v = sh.cell_value(r, c)
                texto = "" if v in (None, "") else (str(int(v)) if isinstance(v, float) and v == int(v) else str(v)).strip()
                color = None
                try:
                    xf = libro.xf_list[sh.cell_xf_index(r, c)]
                    if xf.background.fill_pattern == 1:                      # relleno sólido
                        rgb = libro.colour_map.get(xf.background.pattern_colour_index)
                        if rgb:
                            color = "#%02X%02X%02X" % rgb
                except Exception:
                    color = None
                fila.append((texto, color))
            filas.append(fila)
        return hoja, filas
    finally:
        libro.release_resources()


# ------------------------------------------------------------------ .ods
_ST = lambda n: "{urn:oasis:names:tc:opendocument:xmlns:style:1.0}" + n
_FO_BG = "{urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0}background-color"
_TB = lambda n: "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}" + n


def _estilos_ods(raices):
    """nombre de estilo -> '#RRGGBB' o None, siguiendo los estilos «padre»."""
    crudo = {}
    for raiz in raices:
        for st in raiz.iter(_ST("style")):
            nombre = st.get(_ST("name"))
            props = st.find(_ST("table-cell-properties"))
            if props is None:
                props = st.find(_ST("table-row-properties"))
            bg = props.get(_FO_BG) if props is not None else None
            crudo[nombre] = (bg, st.get(_ST("parent-style-name")))

    def color(n, prof=0):
        if n not in crudo or prof > 10:
            return None
        bg, padre = crudo[n]
        if bg is not None:
            return None if bg == "transparent" else bg.upper()
        return color(padre, prof + 1) if padre else None
    return {n: color(n) for n in crudo}


def _leer_ods(path):
    with zipfile.ZipFile(path) as z:
        contenido = xml_seguro.fromstring(z.read("content.xml"))
        estilos_xml = xml_seguro.fromstring(z.read("styles.xml")) if "styles.xml" in z.namelist() else None
    col = _estilos_ods([r for r in (estilos_xml, contenido) if r is not None])
    tablas = {t.get(_TB("name")): t for t in contenido.iter(ods.TABLE)}
    hoja = _elegir_hoja(list(tablas))
    tabla = tablas[hoja]
    # estilo de celda por defecto de cada columna
    por_col = []
    for c in tabla.iter(_TB("table-column")):
        n = int(c.get(ods.REP_C) or 1)
        por_col.extend([c.get(_TB("default-cell-style-name"))] * min(n, 200))
    filas = []
    for fila in ods._rows(tabla):
        rep_f = min(int(fila.get(ods.REP_R) or 1), 2000)
        estilo_fila = col.get(fila.get(_TB("style-name")))
        celdas, j = [], 0
        for cel in fila:
            if cel.tag not in (ods.CELL, ods.COVERED):
                continue
            rep = int(cel.get(ods.REP_C) or 1)
            texto = ods.cell_text(cel) if cel.tag == ods.CELL else ""
            vacia = not texto and not cel.get(ods.VTYPE)
            for _ in range(min(rep, 300 if vacia else 50)):          # las vacías también ocupan lugar: las columnas tienen que seguir alineadas
                nombre = cel.get(_TB("style-name")) or (por_col[j] if j < len(por_col) else None)
                celdas.append(("" if vacia else texto, col.get(nombre) or estilo_fila))
                j += 1
            j += max(0, rep - (300 if vacia else 50))
        hay = any(t for t, _ in celdas)
        for _ in range(rep_f if (hay or rep_f <= 2000) else 1):
            filas.append(celdas if hay else [])
    return hoja, filas


# ------------------------------------------------------------------ entrada principal
def analizar(ruta):
    """Resumen de colores de una lista de materiales. Lanza una excepción si el archivo no se puede leer."""
    p = Path(ruta)
    ext = p.suffix.lower()
    if ext in (".xlsx", ".xlsm"):
        hoja, filas = _leer_xlsx(p)
    elif ext == ".xls":
        hoja, filas = _leer_xls(p)
    elif ext == ".ods":
        hoja, filas = _leer_ods(p)
    else:
        raise ValueError(f"formato no soportado: {ext}")
    r = clasificar_filas(filas)
    r["hoja"], r["formato"] = hoja, ext.lstrip(".")
    return r


def analizar_filas(hoja, filas, formato="gsheet"):
    """Resumen de colores desde filas ya leídas (Google Sheets)."""
    r = clasificar_filas(filas)
    r["hoja"], r["formato"] = hoja, formato
    return r


# ------------------------------------------------------------------ filas con sus columnas (para los agentes)
def _col(enc, *claves):
    for i, t in enumerate(enc):
        tl = t.lower()
        if any(k in tl for k in claves):
            return i
    return None


def leer_filas(ruta, maximo=400):
    """Filas de datos de la lista: [{fila, codigo, detalle, cantidad, color, relleno}] más el encabezado detectado. SOLO LECTURA.
    «codigo» es la columna del código de Magnus («Código Magnus», «Código»)."""
    p = Path(ruta)
    ext = p.suffix.lower()
    hoja, filas = (_leer_xlsx(p) if ext in (".xlsx", ".xlsm") else _leer_xls(p) if ext == ".xls" else _leer_ods(p))
    return estructurar(hoja, filas, maximo)


def _columnas(enc_fila):
    """Posición (0 = columna A) del código, el detalle y la cantidad según el encabezado: (ccod, cdet, ccan); None si no está."""
    enc = [t for t, _ in enc_fila]
    ccod = _col(enc, "código magnus", "codigo magnus")
    if ccod is None:
        ccod = _col(enc, "código", "codigo", "cód", "cod")
    return ccod, _col(enc, "detalle", "descrip", "insumo"), _col(enc, "cantidad", "cant.")


def estructurar(hoja, filas, maximo=400):
    """Igual que leer_filas pero desde filas ya leídas (también sirve para Google Sheets): cada fila = lista de (texto, '#RRGGBB'|None),
    con las filas vacías incluidas para que el número de fila coincida con el de la planilla. Agrega «col_codigo» (0 = columna A)."""
    for i, f in enumerate(filas[:60]):
        if _es_encabezado([t for t, _ in f if t]):
            enc = [t for t, _ in f]
            ccod, cdet, ccan = _columnas(f)
            out = []
            for n, fila in enumerate(filas[i + 1:], i + 2):
                celdas = [(t, c) for t, c in fila if t]
                if len(celdas) < 2 or str(celdas[0][0]).strip().lower().startswith(("total", "observ", "nota")):
                    continue
                g = lambda k: (fila[k][0] if k is not None and k < len(fila) else "")
                clases = [hex_a_clase(c) for _, c in celdas]
                out.append({"fila": n, "codigo": str(g(ccod)).strip(), "detalle": str(g(cdet)).strip(), "cantidad": str(g(ccan)).strip(),
                            "color": max(clases, key=lambda x: SEVERIDAD[x])})
                if len(out) >= maximo:
                    break
            return {"hoja": hoja, "encabezado": [t for t in enc if t], "filas": out, "recortado": len(out) >= maximo, "col_codigo": ccod}
    return {"hoja": hoja, "encabezado": [], "filas": [], "recortado": False, "aviso": "no se reconoció el encabezado de columnas"}
