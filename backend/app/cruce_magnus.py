"""Cruce con Magnus (fase de prueba): se suben DOS archivos y se comparan, sin tocar nada.

  1. La exportación de Magnus con los códigos vigentes (código, y si la trae: descripción, precio, estado).
  2. Un archivo con los códigos propios de la persona (una columna de códigos alcanza).

Resultado: qué códigos propios no están en Magnus, qué códigos de Magnus no están en la lista propia, y qué códigos de Magnus no tienen precio.
Como todavía no hay exportaciones reales de Magnus, las columnas se detectan por el nombre del encabezado y se pueden indicar a mano
(letra de columna, «B», o el texto del encabezado). Lo que se detectó se muestra siempre para poder comprobarlo."""
import base64
import binascii
import io
import re
import shutil
import tempfile
import unicodedata
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import magnus
from .permissions import require

MAX_BYTES = 20 * 1024 * 1024
MAX_DETALLE = 500                      # filas de cada lista que se devuelven a la pantalla (el Excel lleva todas)
_H_COD = re.compile(r"(?i)^\s*(c[oó]d(igo|\.)?(\s+(magnus|art[ií]culo|producto|material|item|propio))?|art[ií]culo|item|material|referencia|sku|code)\s*$")
_H_DESC = re.compile(r"(?i)^\s*(descripci[oó]n(\s+\w+)?|detalle|denominaci[oó]n|nombre|description)\s*$")
_H_PRECIO = re.compile(r"(?i)^\s*(precio(\s+\w+)*|costo(\s+\w+)*|valor|importe|price|cost|p\.?\s*unit\w*|[uú]ltimo\s+precio)\s*$")
_H_ESTADO = re.compile(r"(?i)^\s*(estado|vigente|vigencia|activo|situaci[oó]n|status)\s*$")
_NO_VIGENTE = re.compile(r"(?i)\b(baja|inactiv\w*|obsolet\w*|no\s+vigente|discontinu\w*|bloquead\w*|anulad\w*|n|no|0|false)\b")


class CruceError(ValueError):
    """Problema con los archivos: el mensaje se le muestra a la persona."""


def _normal(c):
    """Código comparable: sin apóstrofo inicial (Excel lo agrega para guardar texto), espacios juntados y en mayúsculas."""
    t = unicodedata.normalize("NFKC", str(c if c is not None else ""))
    if t.startswith("'"):
        t = t[1:]
    return re.sub(r"\s+", " ", t).strip().upper()


def _precio(x):
    """Número del precio, o None si está vacío, en cero o no es un número. Acepta «1.234,56», «1,234.56», «$ 12,5»."""
    if x is None:
        return None
    if isinstance(x, (int, float)):
        return float(x) if x > 0 else None
    t = re.sub(r"[^\d,.\-]", "", str(x))
    if not re.search(r"\d", t):
        return None
    if "," in t and "." in t:
        t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
    elif "," in t:
        decimales = t.rsplit(",", 1)[1]
        t = t.replace(",", ".") if t.count(",") == 1 and len(decimales) != 3 else t.replace(",", "")
    try:
        v = float(t)
    except ValueError:
        return None
    return v if v > 0 else None


def _guardar_tmp(adj, etiqueta):
    """Archivo subido ({name, base64}) -> ruta temporal. Devuelve (ruta, carpeta_temporal)."""
    if not isinstance(adj, dict) or not adj.get("base64"):
        raise CruceError(f"Falta el archivo de {etiqueta}.")
    nombre = Path(str(adj.get("name") or "archivo")).name
    ext = Path(nombre).suffix.lower()
    if ext not in magnus.EXTS_EXPORT:
        raise CruceError(f"El archivo de {etiqueta} («{nombre}») no es una planilla ni un CSV. Formatos: {', '.join(sorted(magnus.EXTS_EXPORT))}.")
    try:
        datos = base64.b64decode(str(adj["base64"]), validate=False)
    except (binascii.Error, ValueError):
        raise CruceError(f"No se pudo leer el archivo de {etiqueta}: llegó dañado.")
    if len(datos) > MAX_BYTES:
        raise CruceError(f"El archivo de {etiqueta} pesa más de {MAX_BYTES // 1048576} MB.")
    if not datos:
        raise CruceError(f"El archivo de {etiqueta} está vacío.")
    tmp = Path(tempfile.mkdtemp(prefix="cruce_"))
    ruta = tmp / ("archivo" + ext)
    ruta.write_bytes(datos)
    return ruta, tmp, nombre


def _leer_filas(adj, etiqueta):
    ruta, tmp, nombre = _guardar_tmp(adj, etiqueta)
    try:
        try:
            filas = magnus.filas_export(ruta)
        except magnus.MagnusError as e:
            raise CruceError(str(e))
        except Exception as e:
            raise CruceError(f"No se pudo abrir el archivo de {etiqueta} («{nombre}»): {type(e).__name__}. ¿Está dañado o protegido con clave?")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if not any(any(c for c in f) for f in filas):
        raise CruceError(f"El archivo de {etiqueta} («{nombre}») no tiene datos.")
    return filas, nombre


def _col(fila, pedido):
    """Índice de columna por letra («B») o por el texto del encabezado."""
    pedido = str(pedido or "").strip()
    if not pedido:
        return None
    if re.fullmatch(r"[A-Za-z]{1,2}", pedido):
        n = 0
        for ch in pedido.upper():
            n = n * 26 + ord(ch) - 64
        return n - 1
    for i, c in enumerate(fila):
        if str(c).strip().lower() == pedido.lower():
            return i
    return None


def _detectar(filas, cols, patrones, requeridos):
    """(fila_encabezado, {campo: índice}). Busca en las primeras 25 filas la que tenga las columnas requeridas."""
    for i, fila in enumerate(filas[:25]):
        r = {}
        for campo, rx in patrones.items():
            pedido = (cols or {}).get(campo)
            if pedido:
                r[campo] = _col(fila, pedido)
            else:
                r[campo] = next((j for j, x in enumerate(fila) if j not in r.values() and rx.match(str(x))), None)
        if all(r.get(c) is not None for c in requeridos):
            return i, r
    return None, {}


def _tabla(filas, cols, patrones, requeridos, etiqueta, nombre, sin_encabezado_columna=None):
    ini, idx = _detectar(filas, cols, patrones, requeridos)
    if ini is None:
        if sin_encabezado_columna is not None:                 # lista propia sin encabezado conocido: la primera columna son los códigos
            primera = next((f for f in filas if any(str(c).strip() for c in f)), [])
            titulo = bool(primera) and not re.search(r"\d", str(primera[sin_encabezado_columna] if sin_encabezado_columna < len(primera) else ""))
            ini = filas.index(primera) if titulo else -1       # una primera celda sin ningún número («Mis códigos») es un título, no un código
            idx = {"codigo": sin_encabezado_columna}
        else:
            raise CruceError(f"No encontré la columna de {', '.join(requeridos)} en el archivo de {etiqueta} («{nombre}»). "
                             f"Indicala a mano (letra de la columna, por ejemplo B, o el texto exacto del encabezado).")
    cab = filas[ini] if ini >= 0 else []
    return ini, idx, cab, (ini < 0)


def _filas_datos(filas, ini, idx):
    for n, f in enumerate(filas[ini + 1:], start=ini + 2):
        def g(campo):
            j = idx.get(campo)
            return f[j] if j is not None and j < len(f) else ""
        cod = _normal(g("codigo"))
        if cod:
            yield n, cod, g("desc"), g("precio"), g("estado")


def cruzar(adj_magnus, adj_mio, cols=None):
    """Compara y devuelve el resultado (sin Excel). cols = {"magnus_codigo","magnus_precio","magnus_desc","magnus_estado","mio_codigo"} (opcionales)."""
    cols = cols or {}
    fm, nm = _leer_filas(adj_magnus, "Magnus")
    fp, np_ = _leer_filas(adj_mio, "tus códigos")
    ini_m, idx_m, cab_m, _ = _tabla(fm, {"codigo": cols.get("magnus_codigo"), "desc": cols.get("magnus_desc"), "precio": cols.get("magnus_precio"), "estado": cols.get("magnus_estado")},
                                 {"codigo": _H_COD, "desc": _H_DESC, "precio": _H_PRECIO, "estado": _H_ESTADO}, ["codigo"], "Magnus", nm)
    ini_p, idx_p, cab_p, sin_enc = _tabla(fp, {"codigo": cols.get("mio_codigo")}, {"codigo": _H_COD, "desc": _H_DESC}, ["codigo"], "tus códigos", np_, sin_encabezado_columna=0)

    magnus_cod, dup_m, no_vig = {}, [], 0
    for n, cod, desc, precio, estado in _filas_datos(fm, ini_m, idx_m):
        if idx_m.get("estado") is not None and _NO_VIGENTE.search(str(estado or "")) and str(estado).strip():
            no_vig += 1
            continue
        if cod in magnus_cod:
            dup_m.append({"codigo": cod, "fila": n})
            continue
        magnus_cod[cod] = {"codigo": cod, "desc": str(desc or "").strip(), "precio": _precio(precio), "precio_texto": str(precio or "").strip(), "fila": n}
    mios, dup_p = {}, []
    for n, cod, desc, _p, _e in _filas_datos(fp, ini_p, idx_p):
        if cod in mios:
            dup_p.append({"codigo": cod, "fila": n})
            continue
        mios[cod] = {"codigo": cod, "desc": str(desc or "").strip(), "fila": n}
    if not magnus_cod:
        raise CruceError(f"No quedó ningún código de Magnus para comparar (archivo «{nm}»): revisá la columna de códigos" + (" y el filtro de vigentes." if no_vig else "."))
    if not mios:
        raise CruceError(f"No encontré códigos en el archivo de tus códigos («{np_}»).")

    tiene_precio = idx_m.get("precio") is not None
    faltan = [mios[c] for c in mios if c not in magnus_cod]
    solo_magnus = [magnus_cod[c] for c in magnus_cod if c not in mios]
    sin_precio = [dict(m, en_mi_lista=m["codigo"] in mios) for m in magnus_cod.values() if m["precio"] is None] if tiene_precio else []
    desc_distinta = []
    if idx_m.get("desc") is not None and idx_p.get("desc") is not None:
        for c, p in mios.items():
            m = magnus_cod.get(c)
            if m and p["desc"] and m["desc"] and _normal(p["desc"]) != _normal(m["desc"]):
                desc_distinta.append({"codigo": c, "desc_mia": p["desc"], "desc_magnus": m["desc"]})

    def nombre_col(cab, j):
        return None if j is None else (f"{get_column_letter(j + 1)}" + (f" ({cab[j]})" if cab and j < len(cab) and str(cab[j]).strip() else ""))
    avisos = []
    if not tiene_precio:
        avisos.append("No encontré una columna de precio en la exportación de Magnus, así que no se puede decir qué códigos no tienen precio. Indicala a mano (letra o encabezado).")
    if idx_m.get("estado") is None:
        avisos.append("La exportación no trae una columna de estado: se consideran todos los códigos como vigentes.")
    r = {
        "prueba": True,
        "archivos": {"magnus": nm, "mio": np_},
        "columnas": {"magnus_codigo": nombre_col(cab_m, idx_m.get("codigo")), "magnus_desc": nombre_col(cab_m, idx_m.get("desc")),
                     "magnus_precio": nombre_col(cab_m, idx_m.get("precio")), "magnus_estado": nombre_col(cab_m, idx_m.get("estado")),
                     "mio_codigo": "A (sin encabezado)" if sin_enc else nombre_col(cab_p, idx_p.get("codigo")), "mio_desc": nombre_col(cab_p, idx_p.get("desc"))},
        "fila_encabezado_magnus": ini_m + 1 if ini_m >= 0 else None,
        "totales": {"magnus": len(magnus_cod), "mios": len(mios), "en_comun": len(set(magnus_cod) & set(mios)), "faltan_en_magnus": len(faltan),
                    "solo_en_magnus": len(solo_magnus), "sin_precio": len(sin_precio), "sin_precio_en_mi_lista": sum(1 for x in sin_precio if x["en_mi_lista"]),
                    "descripcion_distinta": len(desc_distinta), "repetidos_magnus": len(dup_m), "repetidos_mios": len(dup_p), "no_vigentes_descartados": no_vig},
        "avisos": avisos,
        "faltan_en_magnus": faltan[:MAX_DETALLE], "solo_en_magnus": solo_magnus[:MAX_DETALLE], "sin_precio": sin_precio[:MAX_DETALLE],
        "descripcion_distinta": desc_distinta[:MAX_DETALLE], "repetidos_magnus": dup_m[:MAX_DETALLE], "repetidos_mios": dup_p[:MAX_DETALLE],
        "recortado": any(len(x) > MAX_DETALLE for x in (faltan, solo_magnus, sin_precio, desc_distinta, dup_m, dup_p)),
    }
    r["_completo"] = {"faltan": faltan, "solo_magnus": solo_magnus, "sin_precio": sin_precio, "desc_distinta": desc_distinta, "dup_m": dup_m, "dup_p": dup_p}
    return r


def _excel(r):
    c = r.pop("_completo")
    wb = Workbook()
    ws = wb.active
    ws.title = "Resumen"
    t = r["totales"]
    filas = [("Cruce con Magnus (PRUEBA)", ""), ("Archivo de Magnus", r["archivos"]["magnus"]), ("Archivo con tus códigos", r["archivos"]["mio"]), ("", ""),
             ("Códigos en Magnus", t["magnus"]), ("Códigos propios", t["mios"]), ("En común", t["en_comun"]),
             ("Tuyos que faltan en Magnus", t["faltan_en_magnus"]), ("En Magnus y no en tu lista", t["solo_en_magnus"]),
             ("De Magnus sin precio", t["sin_precio"]), ("   de ellos, en tu lista", t["sin_precio_en_mi_lista"]),
             ("Con descripción distinta", t["descripcion_distinta"]), ("Repetidos en Magnus", t["repetidos_magnus"]), ("Repetidos en tu lista", t["repetidos_mios"]), ("", "")]
    filas += [("Columnas usadas", "")] + [(k, v or "(no encontrada)") for k, v in r["columnas"].items()] + [("", "")] + [("Aviso", a) for a in r["avisos"]]
    for f in filas:
        ws.append(list(f))
    ws["A1"].font = Font(bold=True, size=13)
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 60

    def hoja(nombre, cab, datos):
        h = wb.create_sheet(nombre)
        h.append(cab)
        for cel in h[1]:
            cel.font = Font(bold=True, color="FFFFFF")
            cel.fill = PatternFill("solid", fgColor="1F4E78")
            cel.alignment = Alignment(vertical="center")
        for d in datos:
            h.append(d)
        for i, _ in enumerate(cab, start=1):
            h.column_dimensions[get_column_letter(i)].width = 24 if i > 1 else 22
        h.freeze_panes = "A2"
    hoja("Faltan en Magnus", ["Código", "Descripción (tu archivo)", "Fila en tu archivo"], [[x["codigo"], x["desc"], x["fila"]] for x in c["faltan"]])
    hoja("Solo en Magnus", ["Código", "Descripción", "Precio", "Fila en Magnus"], [[x["codigo"], x["desc"], x["precio_texto"], x["fila"]] for x in c["solo_magnus"]])
    hoja("Sin precio", ["Código", "Descripción", "Precio en el archivo", "Está en tu lista", "Fila en Magnus"],
         [[x["codigo"], x["desc"], x["precio_texto"], "sí" if x["en_mi_lista"] else "no", x["fila"]] for x in c["sin_precio"]])
    hoja("Descripción distinta", ["Código", "Tu descripción", "Descripción en Magnus"], [[x["codigo"], x["desc_mia"], x["desc_magnus"]] for x in c["desc_distinta"]])
    hoja("Repetidos", ["Dónde", "Código", "Fila"], [["Magnus", x["codigo"], x["fila"]] for x in c["dup_m"]] + [["Tu lista", x["codigo"], x["fila"]] for x in c["dup_p"]])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def cruce(user, params):
    """Punto de entrada de la API: params = {"magnus": {name, base64}, "mio": {name, base64}, "cols": {...}}. Solo lee y compara."""
    require(user, "magnus")
    if not isinstance(params, dict):
        raise CruceError("Faltan los archivos.")
    cols = params.get("cols") if isinstance(params.get("cols"), dict) else {}
    r = cruzar(params.get("magnus"), params.get("mio"), {k: str(v)[:60] for k, v in cols.items()})
    xls = _excel(r)
    r["informe"] = {"name": "cruce_magnus.xlsx", "base64": base64.b64encode(xls).decode("ascii")}
    return r
