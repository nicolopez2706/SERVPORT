"""Facturación · lectura del export de Magnus (o de cualquier listado de facturas: el del punteo, «Mis Comprobantes Recibidos» de ARCA…). No escribe nada en Magnus.

Todavía no hay un export real de facturas de Magnus para mirar, así que las columnas se reconocen por su título y siempre se muestra qué se entendió de cada una.
Si alguna sale mal, la persona indica a mano la letra de la columna (o el título exacto) y el portal lo recuerda para la próxima vez."""
import csv
import io
import re
import tempfile
from html.parser import HTMLParser
from pathlib import Path

from .facturacion_leer import TIPOS, _IB, _JUR_ALT, comprobante, cuit, fecha, jurisdiccion, llano, numero

EXTS = {".xlsx", ".xlsm", ".xls", ".ods", ".csv", ".txt", ".htm", ".html"}
MAX_BYTES = 20 * 1024 * 1024
MAX_FILAS = 60000


class ExportError(ValueError):
    """Problema con el listado: el mensaje se le muestra a la persona."""


# ------------------------------------------------------------------ archivo -> hojas de filas
class _Html(HTMLParser):
    """Algunos sistemas exportan una página web con extensión .xls: se leen sus tablas."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.filas, self.celda = [], None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.filas.append([])
        elif tag in ("td", "th"):
            self.celda = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.celda is not None:
            if not self.filas:
                self.filas.append([])
            self.filas[-1].append(re.sub(r"\s+", " ", "".join(self.celda)).strip())
            self.celda = None

    def handle_data(self, data):
        if self.celda is not None:
            self.celda.append(data)


def _texto(datos):
    if datos[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return datos.decode("utf-16", "replace")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return datos.decode(enc)
        except UnicodeDecodeError:
            continue
    return datos.decode("latin-1")


def _de_csv(texto):
    lineas = [li for li in texto.splitlines() if li.strip()]
    muestra = lineas[:40]
    delim = max(";\t|,", key=lambda c: (sum(1 for li in muestra if li.count(c) >= 3), sum(li.count(c) for li in muestra)))
    return [[c.strip() for c in f] for f in csv.reader(lineas, delimiter=delim)]


def hojas(nombre, datos):
    """[(nombre de la hoja, filas)] de un archivo. Se mira el contenido y no la extensión (los sistemas suelen exportar cualquier cosa como «.xls»)."""
    ext = Path(str(nombre or "")).suffix.lower()
    if ext not in EXTS:
        raise ExportError(f"«{nombre}» no es una planilla ni un CSV. Formatos: {', '.join(sorted(EXTS))}.")
    if not datos:
        raise ExportError(f"«{nombre}» está vacío.")
    if len(datos) > MAX_BYTES:
        raise ExportError(f"«{nombre}» pesa más de {MAX_BYTES // 1048576} MB.")
    try:
        if ext == ".ods":
            from . import magnus
            with tempfile.TemporaryDirectory(prefix="fact_") as t:
                p = Path(t) / "e.ods"
                p.write_bytes(datos)
                return [("Hoja 1", magnus.filas_export(p))]
        if datos[:2] == b"PK":
            from openpyxl import load_workbook
            wb = load_workbook(io.BytesIO(datos), read_only=True, data_only=True)
            try:
                out = []
                for ws in wb.worksheets[:12]:
                    ws.reset_dimensions()
                    out.append((ws.title, [list(f) for _n, f in zip(range(MAX_FILAS), ws.iter_rows(values_only=True))]))
                return out
            finally:
                wb.close()
        if datos[:4] == b"\xd0\xcf\x11\xe0":
            import xlrd
            wb = xlrd.open_workbook(file_contents=datos)

            def val(c):
                if c.ctype == xlrd.XL_CELL_DATE:
                    try:
                        return xlrd.xldate_as_datetime(c.value, wb.datemode)
                    except Exception:
                        return c.value
                return None if c.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK, xlrd.XL_CELL_ERROR) else c.value
            return [(ws.name, [[val(c) for c in ws.row(i)] for i in range(min(ws.nrows, MAX_FILAS))]) for ws in wb.sheets()[:12]]
        t = _texto(datos)
        if re.search(r"<t(?:able|r|d)\b", t[:20000], re.I):
            h = _Html()
            h.feed(t)
            return [("Hoja 1", h.filas)]
        return [("Hoja 1", _de_csv(t))]
    except ExportError:
        raise
    except Exception as e:
        raise ExportError(f"No se pudo abrir «{nombre}» ({type(e).__name__}). ¿Está dañado o protegido con clave?")


# ------------------------------------------------------------------ qué es cada columna
_C = r"(?:COMP\w*|CBTE\w*|CPTE\w*|FACT\w*|DOC\w*)"
_IVA = r"I\.?V\.?A\.?"
CAMPOS = {                                           # campo -> (cómo se le dice a la persona, título de columna que se reconoce)
    "codigo": ("Código de comprobante (32 / 36)", rf"(?:COD\w*\.? (?:DE )?(?:TIPO (?:DE )?)?{_C}|{_C} COD\w*\.?|COD\w*\.? TIPO.*|TIPO COD\w*\.?|{_C}\.? ID)"),
    "tipo": ("Tipo de comprobante", rf"(?:TIPO(?: DE)?(?: {_C})?|DESC\w*\.? (?:DEL? )?(?:TIPO (?:DE )?)?{_C}|CLASE(?: DE)?(?: {_C})?|{_C}\.? (?:DESC\w*|TIPO|NOMBRE))"),
    "letra": ("Letra", r"(?:LETRA.*|LET\.?|L)"),
    "pv": ("Punto de venta", r"(?:P(?:UNTO|TO|DO)?\.? ?(?:DE )?V(?:EN)?TA\.?|P\.? ?V\.?|PREFIJO|PUNTO DE VENTA.*)"),
    "nro": ("Número de factura", rf"(?:N(?:RO|UMERO|[º°O])?\.? ?(?:DE )?{_C}(?: PROV\w*\.?)?|N(?:RO|UMERO)\.?(?: DESDE| EXTERNO| PROV\w*)?|{_C} ?(?:N(?:RO|UMERO|[º°O])\.?|PROV\w*)|FACTURA|COMPROBANTE|N[º°])"),
    "interno": ("Número interno de Magnus", r"(?:(?:N(?:RO|UMERO|[º°])?\.? ?(?:DE )?)?INTERNO|(?:NRO\.? )?INT\.?|N(?:RO|UMERO|[º°])?\.? ?(?:DE )?(?:ASIENTO|TRANSACCION|REGISTRO)|ASIENTO)"),
    "fecha": ("Fecha de emisión", rf"(?:(?:FECHA|FEC|F)\.? ?(?:DE )?(?:EMISION|{_C}|EMIS\.?)|FECHA|EMISION)"),
    "vto": ("Fecha de vencimiento", r"(?:(?:FECHA|FEC|F)\.? ?(?:DE )?)?(?:VTO|VENC\w*)\.?(?: (?:DEL? )?(?:PAGO|FACT\w*|COMP\w*))?"),
    "carga": ("Fecha de carga o período", r"(?:(?:FECHA|FEC|F)\.? ?(?:DE )?(?:CARGA|CONTABLE|IMPUTACION|INGRESO|REGISTRO|REGISTRACION|PROCESO)|PERIODO.*|MES(?: IVA)?)"),
    "cuit": ("CUIT del proveedor", r"(?:C\.?U\.?I\.?T\.?.*|N(?:RO|UMERO)\.? DOC\w*\.?(?: EMISOR| VENDEDOR)?|DOC\w*\.? EMISOR)"),
    "razon": ("Razón social del proveedor", r"(?:RAZON SOCIAL.*|PROVEEDOR|(?:NOMBRE|DENOMINACION|DESC\w*\.?)(?: (?:DEL? )?(?:PROVEEDOR|EMISOR|VENDEDOR))?|PROV\w*\.? (?:NOMBRE|RAZON SOCIAL|DESC\w*))"),
    "neto": ("Neto gravado", r"(?:(?:IMP\w*\.? |TOTAL |MONTO )?NETO(?: GRAV\w*\.?)?(?: TOTAL)?|(?:IMP\w*\.? |TOTAL )?GRAVADO|BASE IMPONIBLE|SUB ?TOTAL)"),
    "iva_total": ("IVA (total)", rf"(?:(?:IMP\w*\.? |TOTAL |MONTO )?(?:DE )?{_IVA}(?: (?:TOTAL|INSC\w*\.?|CREDITO(?: FISCAL)?|COMPRAS|CF))?)"),
    "nogravado": ("No gravado", r"(?:.*NO GRAV\w*\.?.*)"),
    "exento": ("Exento", r"(?:.*EXENT[OA]S?\.?.*)"),
    "perc_iva": ("Percepción de IVA", rf"(?:PER\w*\.? (?:DE )?{_IVA}.*|{_IVA} PER\w*\.?|RG ?3337.*)"),
    "perc_gan": ("Percepción de Ganancias", r"(?:PER\w*\.? .*GAN\w*\.?.*)"),
    "internos": ("Impuestos internos", r"(?:IMP\w*\.? INT\w*\.?.*)"),
    "otros": ("Otros tributos", r"(?:OTROS (?:TRIB\w*|IMP\w*|CONCEPTOS).*|TOTAL PERCEP\w*)"),
    "iibb": ("Percepción de IIBB (importe)", None),
    "jur": ("Jurisdicción de IIBB", r"(?:(?:COD\w*\.? )?JURIS\w*\.?.*|JUR\.?|PROVINCIA (?:DE )?(?:IIBB|PERC\w*|INGRESOS BRUTOS)|PROV\.? IIBB)"),
    "total": ("Total", rf"(?:(?:IMP\w*\.? |MONTO )?TOTAL(?: {_C}| GENERAL| PESOS| \$)?|IMPORTE(?: {_C})?|MONTO)"),
    "moneda": ("Moneda", r"(?:MONEDA|MON\.?)"),
    "ctz": ("Cotización", r"(?:COTIZ\w*\.?|TIPO (?:DE )?CAMBIO|T\.? ?C\.?)"),
}
_RX = {k: re.compile(r"^" + v[1] + r"$") for k, v in CAMPOS.items() if v[1]}
# el orden en que se prueba cada título: los más específicos primero
_ORDEN = ["perc_iva", "perc_gan", "nogravado", "exento", "internos", "otros", "jur", "codigo", "interno", "vto", "carga", "fecha", "cuit", "razon", "letra", "pv", "tipo", "ctz", "moneda",
          "iva_total", "neto", "total", "nro"]
_RX_IIBB = re.compile(_IB + r"|PER\w*\.?.*(?:" + _JUR_ALT + r")|\bPER\w*\.? 9\d\d\b")
_RX_ALIC = re.compile(r"(?<!\d)(27|21|10[.,]50?|2[.,]50?|5|0)(?:[.,]0+)?\s*%?(?!\d)")
IMPORTES = ("neto", "iva_total", "nogravado", "exento", "perc_iva", "perc_gan", "internos", "otros", "total")


def _tit(c):
    return re.sub(r"\s+", " ", llano(c if c is not None else "").replace("_", " ").replace(":", " ")).strip()


def _campo(titulo):
    """(campo, detalle) de un título de columna. Las de IVA por alícuota devuelven ("iva", "21"), las de IIBB ("iibb", jurisdicción o None)."""
    t = _tit(titulo)
    if not t or len(t) > 60 or not re.search(r"[A-Z]", t.replace("Nº", "N")):
        return None, None
    if _RX_IIBB.search(t) and not re.search(r"JURISD|COD\w*\.? ?JUR|PROVINCIA|N(?:RO|UMERO)\.? ", t) and not re.search(r"\bBASE\b|ALIC", t):
        return "iibb", jurisdiccion(t)
    if re.search(_IVA, t) and not re.search(r"PER[CI. ]|COND", t):
        m = _RX_ALIC.search(re.sub(r"RG ?\d+", "", t))
        if m:
            a = f"{float(m.group(1).replace(',', '.')):g}"
            return ("neto_alic" if re.search(r"NETO|GRAV|BASE", t) else "iva"), a
    for k in _ORDEN:
        if _RX[k].match(t):
            return k, None
    return None, None


def letra_col(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _indice(fila, pedido):
    """Columna pedida a mano: la letra («H») o el título exacto."""
    p = str(pedido or "").strip()
    if re.fullmatch(r"[A-Za-z]{1,2}", p):
        n = 0
        for ch in p.upper():
            n = n * 26 + ord(ch) - 64
        return n - 1
    return next((i for i, c in enumerate(fila) if _tit(c) == _tit(p)), None)


def _mapear(fila):
    m = {"unicos": {}, "iva": {}, "neto_alic": {}, "iibb": []}
    for i, c in enumerate(fila):
        k, det = _campo(c)
        if k == "iibb":
            m["iibb"].append((i, det))
        elif k in ("iva", "neto_alic"):
            m[k].setdefault(det, i)
        elif k and k not in m["unicos"]:
            m["unicos"][k] = i
    return m


def _puntos(m):
    u = m["unicos"]
    return len(u) + len(m["iva"]) + len(m["iibb"]) + (2 if "nro" in u else 0) + (1 if "total" in u else 0) + (1 if "fecha" in u else 0)


def detectar(hs, cols=None):
    """(hoja, fila del encabezado, mapa) del listado. `cols`: {campo: letra o título} elegidos a mano, que mandan sobre lo detectado."""
    mejor = None
    for nom, filas in hs:
        for i, f in enumerate(filas[:40]):
            if sum(1 for c in f if c not in (None, "")) < 3:
                continue
            m = _mapear(f)
            p = _puntos(m)
            if p >= 5 and (mejor is None or p > mejor[0]):
                mejor = (p, nom, filas, i, m)
    manual = {k: v for k, v in (cols or {}).items() if k in CAMPOS and str(v or "").strip()}
    if mejor is None:
        if not manual:
            raise ExportError("No reconocí los títulos de las columnas. Tiene que haber un renglón con títulos como «Número», «Fecha», «CUIT», «Neto», «IVA» y «Total». "
                              "Si los títulos son otros, indicá las columnas a mano (letra de la columna o título exacto).")
        nom, filas = max(hs, key=lambda h: len(h[1]))
        i = next((n for n, f in enumerate(filas) if sum(1 for c in f if c not in (None, "")) >= 3), 0)
        mejor = (0, nom, filas, i, _mapear(filas[i] if filas else []))
    _p, nom, filas, i, m = mejor
    for k, v in manual.items():
        j = _indice(filas[i], v)
        if j is None or j < 0:
            raise ExportError(f"No encontré la columna «{v}» que indicaste para «{CAMPOS[k][0]}».")
        for otro in [o for o, q in m["unicos"].items() if q == j and o != k]:
            del m["unicos"][otro]
        m["iibb"] = [x for x in m["iibb"] if x[0] != j]
        for g in ("iva", "neto_alic"):
            m[g] = {a: q for a, q in m[g].items() if q != j}
        if k == "iibb":
            m["iibb"] = [(j, jurisdiccion(filas[i][j]) if j < len(filas[i]) else None)]
        else:
            m["unicos"][k] = j
    return nom, filas, i, m


def _celda(f, j):
    return f[j] if j is not None and j < len(f) else None


def _entero(x):
    m = re.match(r"\s*(\d{1,4})(?:\.0+)?(?=\s*(?:$|[-–:.\s]))", str(x if x is not None else ""))
    return int(m.group(1)) if m else None


def _clase_letra(txt):
    t = llano(txt)
    clase = "NC" if re.search(r"CRED|\bN\.?/?\s?C\b|\bNC[ABCEM]?\b", t) else "ND" if re.search(r"DEB|\bN\.?/?\s?D\b|\bND[ABCEM]?\b", t) else "REC" if re.search(r"\bRECIBO|\bREC\b", t) else \
        "F" if re.search(r"FAC|\bF\.?C?[ABCEM]?\b|TIQUE|TICKET", t) else None
    m = re.search(r"(?:FACTURA|CREDITO|DEBITO|\bF\.?C?|\bN\.?/?\s?[CD]|TIQUE|\bRECIBO)[\s\"'.\-]*(?:ELECTRONICA\s+)?([ABCEM])\b", t) or re.search(r"(?:^|\s)([ABCEM])$", t.strip())
    return clase, (m.group(1) if m else None)


def leer(nombre, datos, cols=None, codigos=(32, 36)):
    """Lee un listado y devuelve {"facturas": [...], "columnas": [...], "faltan": [...], "tiene": [...], "avisos": [...], "filas": n, "arca": bool}."""
    hs = hojas(nombre, datos)
    nom, filas, ini, m = detectar(hs, cols)
    enc = filas[ini]
    u = m["unicos"]
    arca = any(re.search(r"EMISOR|VENDEDOR", _tit(c)) for c in enc) and any(_tit(c).startswith("TIPO") for c in enc)
    avisos = []
    datos_f = [(n, f) for n, f in enumerate(filas[ini + 1:], start=ini + 2) if any(c not in (None, "") for c in f)]
    if "codigo" not in u and not arca:               # sin título claro: la columna donde casi todo es 32 o 36
        libres = set(range(len(enc))) - {v for k, v in u.items() if k not in ("tipo", "razon")} - set(m["iva"].values()) - {j for j, _d in m["iibb"]}
        for j in sorted(libres):
            vals = [_entero(_celda(f, j)) for _n, f in datos_f if _celda(f, j) not in (None, "")]
            if vals and sum(1 for v in vals if v in codigos) >= 0.6 * len(vals):
                u["codigo"] = j
                for k in [k for k in ("tipo", "razon") if u.get(k) == j]:
                    if k == "razon":
                        del u[k]
                avisos.append(f"Tomé la columna {letra_col(j)} («{enc[j] if j < len(enc) and enc[j] else 'sin título'}») como código de comprobante porque trae los códigos {' y '.join(map(str, codigos))}.")
                break
    if "nro" not in u:
        raise ExportError("No encontré la columna con el número de factura. Indicala a mano (letra de la columna o título exacto).")
    # ¿la coma es el decimal? se decide mirando todos los importes escritos como texto
    cols_imp = [u[k] for k in IMPORTES if k in u] + list(m["iva"].values()) + list(m["neto_alic"].values()) + [j for j, _d in m["iibb"]]
    txt = [str(_celda(f, j)).strip() for _n, f in datos_f for j in cols_imp if isinstance(_celda(f, j), str)]
    con_coma, con_punto = sum(1 for t in txt if re.search(r",\d{1,2}\)?$", t)), sum(1 for t in txt if re.search(r"\.\d{1,2}\)?$", t))
    coma = True if con_coma > con_punto else False if con_punto > con_coma else None

    crudas = []
    for n, f in datos_f:
        letra, pv, nro = comprobante(_celda(f, u["nro"]))
        if nro is None or not nro:
            continue                                 # totales, subtítulos o renglones sin número
        if u.get("pv") is not None:
            pv = _entero(_celda(f, u["pv"])) if _entero(_celda(f, u["pv"])) is not None else pv
        cod = _entero(_celda(f, u.get("codigo")))
        txt_tipo = " ".join(str(_celda(f, u[k])) for k in ("tipo", "codigo") if k in u and _celda(f, u[k]) not in (None, ""))
        clase = le2 = None
        if arca and _entero(txt_tipo) in TIPOS:
            clase, le2 = TIPOS[_entero(txt_tipo)]
            cod = None
        else:
            clase, le2 = _clase_letra(txt_tipo)
            if clase is None:
                clase, le3 = _clase_letra(_celda(f, u["nro"]) if isinstance(_celda(f, u["nro"]), str) else "")
                le2 = le2 or le3
        l1 = llano(_celda(f, u.get("letra")) or "").strip()[:1]
        imp = {k: numero(_celda(f, u[k]), coma) for k in IMPORTES if k in u}
        iva = {a: v for a, j in m["iva"].items() if (v := numero(_celda(f, j), coma))}
        if imp.get("neto") is None and m["neto_alic"]:
            vs = [numero(_celda(f, j), coma) for j in m["neto_alic"].values()]
            imp["neto"] = round(sum(v or 0 for v in vs), 2) if any(v is not None for v in vs) else None
        jur_fila = jurisdiccion(_celda(f, u["jur"])) if "jur" in u and _celda(f, u["jur"]) not in (None, "") else None
        iibb = [{"jur": d if d is not None else jur_fila, "importe": v} for j, d in m["iibb"] if (v := numero(_celda(f, j), coma))]
        if clase is None:
            clase = "NC" if (imp.get("total") or 0) < 0 else "F"
        mon = llano(_celda(f, u.get("moneda")) or "")
        c = cuit(_celda(f, u.get("cuit"))) if "cuit" in u else None
        crudas.append({"fila": n, "codigo": cod, "tipo": txt_tipo[:60], "clase": clase, "letra": l1 if l1 in "ABCEM" and l1 else (letra or le2), "pv": pv, "nro": nro,
                       "fecha": fecha(_celda(f, u.get("fecha"))), "vto": fecha(_celda(f, u.get("vto"))), "cuit": c,
                       "cuit_mal": str(_celda(f, u["cuit"])).strip()[:20] if "cuit" in u and not c and re.search(r"\d", str(_celda(f, u["cuit"]) or "")) else "",
                       "razon": re.sub(r"\s+", " ", str(_celda(f, u.get("razon")) or "")).strip()[:120], "interno": str(_celda(f, u.get("interno")) or "").replace(".0", "").strip(),
                       "moneda": "DOL" if re.search(r"DOL|USD|U\$S|\b0?2\b", mon) else "PES", "ctz": numero(_celda(f, u.get("ctz")), coma), "iva": iva, "iibb": iibb,
                       **{k: imp.get(k) for k in IMPORTES}, "_todo": tuple(str(x) for x in f)})
    if not crudas:
        raise ExportError(f"Reconocí los títulos (renglón {ini + 1} de «{nom}») pero no hay ninguna factura con número debajo. ¿Es la columna correcta?")
    facturas = _agrupar(crudas)
    if arca:
        avisos.append("Es un listado de ARCA («Mis Comprobantes»): no trae la jurisdicción de IIBB, el código 32/36 ni el vencimiento.")
    usadas = [(j, k, None) for k, j in u.items()] + [(j, "iva", a) for a, j in m["iva"].items()] + [(j, "neto_alic", a) for a, j in m["neto_alic"].items()] + [(j, "iibb", d) for j, d in m["iibb"]]
    nombres = {"iva": lambda d: f"IVA {d.replace('.', ',')} %", "neto_alic": lambda d: f"Neto al {d.replace('.', ',')} %",
               "iibb": lambda d: "Percepción de IIBB" + (f" · {d} {_JN(d)}" if d else " (sin jurisdicción en el título)")}
    columnas = [{"col": letra_col(j), "titulo": str(enc[j]) if j < len(enc) and enc[j] is not None else "", "campo": k, "que": nombres[k](d) if k in nombres else CAMPOS[k][0]} for j, k, d in sorted(usadas, key=lambda x: x[0])]
    ya = {j for j, _k, _d in usadas}
    sin_usar = [{"col": letra_col(j), "titulo": str(c)} for j, c in enumerate(enc) if j not in ya and c not in (None, "")]
    tiene = set(u) | ({"iva_total", "iva"} if m["iva"] else set()) | ({"iibb"} if m["iibb"] else set()) | ({"neto"} if m["neto_alic"] else set())
    if "jur" in u or any(d for _j, d in m["iibb"]):
        tiene.add("jur")
    obligan = ["codigo", "fecha", "vto", "cuit", "neto", "iva_total", "iibb", "jur", "total"]
    return {"facturas": facturas, "columnas": columnas, "sin_usar": sin_usar, "faltan": [CAMPOS[k][0] for k in obligan if k not in tiene], "tiene": sorted(tiene), "avisos": avisos,
            "filas": len(crudas), "hoja": nom, "encabezado": ini + 1, "arca": arca}


def _JN(cod):
    from .facturacion_leer import JURISDICCIONES
    return JURISDICCIONES.get(cod, "")


def _agrupar(crudas):
    """Varias filas de una misma factura (una por alícuota, jurisdicción o artículo) pasan a ser una sola. Dos cargas de la misma factura siguen siendo dos."""
    grupos = {}
    for r in crudas:
        prov = r["cuit"] or llano(r["razon"])[:25]
        k = (prov, r["clase"], r["pv"], r["nro"], r["interno"])
        grupos.setdefault(k, []).append(r)
    out = []
    for g in grupos.values():
        # filas EXACTAMENTE iguales de punta a punta: la factura está cargada más de una vez (no son renglones de una misma factura)
        unicas, copias = [], 0
        for r in g:
            if any(r["_todo"] == o["_todo"] for o in unicas):
                copias += 1
            else:
                unicas.append(r)
        b = dict(unicas[0])
        b["filas"] = [r["fila"] for r in g]
        b["veces"] = 1 + copias
        if len(unicas) > 1:
            for k in ("codigo", "fecha", "vto", "letra", "ctz", "cuit", "razon"):
                b[k] = next((r[k] for r in unicas if r[k] not in (None, "")), None)
            tot = {r["total"] for r in unicas if r["total"] is not None}
            una = {k: max((r[k] for r in unicas if r[k] is not None), key=abs, default=None) for k in IMPORTES}
            suma = {k: round(sum(r[k] or 0 for r in unicas), 2) if any(r[k] is not None for r in unicas) else None for k in IMPORTES}
            distintos = {k: len({r[k] for r in unicas if r[k] is not None}) > 1 for k in IMPORTES}
            iibb, iva = {}, {}
            iguales_iibb = len({tuple((x["jur"], x["importe"]) for x in r["iibb"]) for r in unicas}) == 1
            iguales_iva = len({tuple(sorted(r["iva"].items())) for r in unicas}) == 1
            for n, r in enumerate(unicas):
                for x in r["iibb"]:
                    if n == 0 or not iguales_iibb:
                        iibb[x["jur"]] = round(iibb.get(x["jur"], 0) + x["importe"], 2)
                for a, v in r["iva"].items():
                    if n == 0 or not iguales_iva:
                        iva[a] = round(iva.get(a, 0) + v, 2)
            b["iibb"] = [{"jur": j, "importe": v} for j, v in iibb.items()]
            b["iva"] = iva
            b["total"] = una["total"] if len(tot) <= 1 else suma["total"]
            # cada importe: ¿se repite en todas las filas o hay que sumarlo? Se elige lo que hace cerrar la cuenta con el total
            for k in IMPORTES:
                if k != "total":
                    b[k] = suma[k] if distintos[k] else una[k]
            if b["total"] is not None and not _cierra(b):
                prueba = dict(b, **{k: suma[k] for k in IMPORTES if k != "total"})
                if _cierra(prueba):
                    b = prueba
        b.pop("_todo", None)
        out.append(b)
    # la misma factura con distinto número interno: cargada dos veces
    por = {}
    for b in out:
        por.setdefault((b["cuit"] or llano(b["razon"])[:25], b["clase"], b["pv"], b["nro"]), []).append(b)
    final = []
    for g in por.values():
        b = g[0]
        if len(g) > 1:
            b["veces"] = sum(x["veces"] for x in g)
            b["filas"] = sorted(n for x in g for n in x["filas"])
            b["nros_internos"] = [x["interno"] for x in g if x["interno"]]
        final.append(b)
    return final


def partes(b):
    iva = b["iva_total"] if b.get("iva_total") is not None else sum(b["iva"].values())
    return round(sum(abs(x or 0) for x in (b.get("neto"), iva, b.get("nogravado"), b.get("exento"), b.get("perc_iva"), b.get("perc_gan"), b.get("internos")))
                 + sum(abs(x["importe"]) for x in b["iibb"]), 2)


def _cierra(b):
    return abs(partes(b) - abs(b["total"] or 0)) <= 1
