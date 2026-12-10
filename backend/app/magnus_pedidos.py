"""Cronos · lectura de los pedidos de Magnus (SOLO LECTURA: este módulo nunca escribe en Magnus ni en sus carpetas).

De dónde salen los pedidos (se elige con el .env; una sola función, `leer_pedidos()`, así se cambia de fuente sin tocar el resto):
  1. Conexión directa de solo lectura a la vista de la base SQL Server de Magnus (MAGNUS_SQL_CONN, vista
     `dbo.vw_Servelec_PedidosVenta_Detalle`). Necesita un usuario que solo pueda leer esa vista. NO está probada contra la
     base real: se probó con una base de prueba que imita la vista.
  2. Un archivo con la misma vista (`Vista Pedidos.xlsx` o un CSV igual): MAGNUS_PEDIDOS. Es lo que se usa hasta que haya usuario SQL.

Opcionalmente (MAGNUS_LISTADO) se cruza con el «Listado de artículos pedidos» de Magnus, que sí trae el número de pedido que usa
Ingeniería (Ped/Dev) y la Línea de cada artículo; la vista todavía no los trae.

Qué es cada dato de la vista (confirmado con las pantallas de Magnus):
  Numero_Pedido_Interno = «Nº Interno»      Codigo_Pedido = «Cód. Comprob.» (41 = acopio transformadores, 42 = acopio equipos...)
  Estado_Pedido «Confirmado» = verde        Ped/Dev (el número del pedido para Ingeniería) = parte final del «Nro. Comp.»"""
import csv
import datetime as dt
import fnmatch
import io
import re
import unicodedata
from decimal import Decimal
from pathlib import Path

from .config import settings

EXTS = {".xlsx", ".xlsm", ".csv"}
MAX_FILAS_SQL = 50000


class PedidosError(ValueError):
    """Problema para leer los pedidos (no configurado, archivo ausente, columnas que no se reconocen...). El mensaje se le muestra a la persona."""


# ------------------------------------------------------------------ encabezados
def _norm(s):
    """'Numero_Pedido_Interno' / 'PEDIDO - NRO.INTERNO' → texto sin acentos, mayúsculas ni signos, para comparar."""
    t = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", t.lower())


# campo → nombres de columna posibles (ya normalizados). Los primeros son los de la vista de Magnus.
ALIAS = {
    "interno": ["numeropedidointerno", "nrointerno", "pedidonrointerno"],
    "comprobante": ["codigopedido", "codcomprob", "codigocomprobante"],
    "cliente_codigo": ["codigocliente", "codcliente"],
    "cliente": ["cliente", "razonsocialcliente", "razonsocial"],
    "estado": ["estadopedido", "estado"],
    "fecha_pedido": ["fechapedido"],
    "entrega": ["fechaentregapactada", "fechaentrega"],
    "confirmacion": ["fechaconfirmacion"],
    "observaciones": ["observacionespedido", "observaciones"],
    "renglon": ["numerorenglon", "renglon", "nroitem"],
    "codigo": ["codigoarticulo", "codarticulo"],
    "descripcion": ["detallearticulo", "nombrearticulo", "descripcionarticulo"],
    "cantidad": ["cantidadpedida"],
    "derivada": ["cantidadderiv", "cantidadpedidaderivada"],
    "complemento": ["detallecomplementario"],
    # opcionales: la vista todavía no los trae; cuando los agreguen, se usan solos
    "ped_dev": ["peddev", "numeropedido", "pedidonumero", "nropedido", "numerocomprobante", "nrocomprobante", "pedidonrocomprobante"],
    "linea": ["linea", "codnivel1", "codigolinea", "nivel1"],
    "linea_desc": ["descripcionnivel1", "descripcionlinea", "detallelinea"],
}
OBLIGATORIOS = ["interno", "codigo"]


def _mapear(encabezados):
    """{campo: posición} según los nombres de columna; reconoce los de la vista y variantes habituales."""
    pos = {}
    nombres = [_norm(h) for h in encabezados]
    for campo, alias in ALIAS.items():
        for a in alias:
            if a in nombres:
                pos[campo] = nombres.index(a)
                break
    return pos


# ------------------------------------------------------------------ valores
def _texto(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    t = str(v)
    if "_x" in t:                                   # el Excel escribe los saltos de línea de Windows como «_x000D_» y algunas lecturas no los convierten
        t = re.sub(r"_x([0-9A-Fa-f]{4})_", lambda m: chr(int(m.group(1), 16)), t)
    return t.replace("\r\n", "\n").replace("\r", "\n").strip()


def _entero(v):
    if v is None or v == "":
        return None
    try:
        return int(float(str(v).strip().replace(",", ".")))
    except ValueError:
        return None


def _numero(v):
    if v is None or v == "":
        return None
    if isinstance(v, (int, float, Decimal)):
        return float(v)
    s = str(v).strip()
    if "," in s:                                  # «1.234,50» o «4,000»: coma decimal
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _fecha(v):
    if v is None or v == "":
        return None
    if isinstance(v, dt.datetime):
        return v.date().isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    s = str(v).strip()
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y"):
        try:
            return dt.datetime.strptime(s[:19] if "%H" in fmt else s[:10], fmt).date().isoformat()
        except ValueError:
            continue
    return None


def numero_pedido(v):
    """Ped/Dev: la parte final del comprobante («A-0001-00046139» → «46139»); si ya es un número, tal cual."""
    m = re.search(r"(\d+)\s*$", _texto(v))
    return str(int(m.group(1))) if m else None


# ------------------------------------------------------------------ armar pedidos a partir de filas
def _agrupar(filas, pos, avisos):
    """filas: listas de valores. Devuelve la lista de pedidos (cada uno con sus renglones), en el orden de la fuente."""
    def val(f, campo):
        i = pos.get(campo)
        return f[i] if i is not None and i < len(f) else None

    pedidos, por_interno, ignoradas = [], {}, 0
    for f in filas:
        interno, codigo = _entero(val(f, "interno")), _texto(val(f, "codigo"))
        if interno is None or not codigo:
            ignoradas += 1
            continue
        p = por_interno.get(interno)
        if p is None:
            p = {"interno": interno, "comprobante": _entero(val(f, "comprobante")), "cliente_codigo": _texto(val(f, "cliente_codigo")),
                 "cliente": _texto(val(f, "cliente")), "estado": _texto(val(f, "estado")), "fecha_pedido": _fecha(val(f, "fecha_pedido")),
                 "entrega": _fecha(val(f, "entrega")), "confirmacion": _fecha(val(f, "confirmacion")),
                 "observaciones": _texto(val(f, "observaciones")), "ped_dev": numero_pedido(val(f, "ped_dev")), "renglones": []}
            por_interno[interno] = p
            pedidos.append(p)
        ren = _entero(val(f, "renglon"))
        usados = {r["renglon"] for r in p["renglones"]}
        if ren is None or ren in usados or ren < 0:          # el número de renglón identifica al equipo: no puede repetirse
            ren = max(usados, default=0) + 1
        p["renglones"].append({
            "renglon": ren, "codigo": codigo,
            "descripcion": _texto(val(f, "descripcion")), "cantidad": _numero(val(f, "cantidad")),
            "derivada": _numero(val(f, "derivada")), "complemento": _texto(val(f, "complemento")),
            "linea": _texto(val(f, "linea")) or None, "linea_desc": _texto(val(f, "linea_desc")) or None})
    if ignoradas:
        avisos.append(f"{ignoradas} fila(s) sin número interno o sin código de artículo no se tuvieron en cuenta.")
    return pedidos


ESENCIALES = {"estado": "Estado_Pedido", "comprobante": "Codigo_Pedido"}


def _validar_columnas(pos, de_donde):
    sin = [n for c, n in ESENCIALES.items() if c not in pos and all(o in pos for o in OBLIGATORIOS)]
    if sin:        # sin estado o sin comprobante no se puede saber qué pedidos entran: mejor avisar que no traer ninguno en silencio
        raise PedidosError(f"En {de_donde} no se encuentra la columna {' ni la columna '.join('«' + n + '»' for n in sin)}. "
                           "Sin ella no se puede saber qué pedidos están confirmados: puede haber cambiado la vista de Magnus.")
    faltan = [c for c in OBLIGATORIOS if c not in pos]
    if faltan:
        raise PedidosError(f"No se reconocen las columnas de {de_donde}: faltan «Numero_Pedido_Interno» y/o «Codigo_Articulo». "
                           "Tiene que ser la vista de pedidos de Magnus (Vista Pedidos.xlsx).")


# ------------------------------------------------------------------ fuente: archivo
def _archivo(raw, etiqueta):
    """Archivo a usar: la ruta tal cual, o el más nuevo de una carpeta."""
    if not raw:
        raise PedidosError(f"Todavía no está configurado {etiqueta} en el archivo .env.")
    p = Path(raw)
    if p.is_dir():
        cand = [f for f in p.iterdir() if f.is_file() and f.suffix.lower() in EXTS and not f.name.startswith(("~$", "."))]
        if not cand:
            raise PedidosError(f"No hay ninguna planilla ni CSV en la carpeta {p}.")
        return max(cand, key=lambda f: f.stat().st_mtime_ns)
    if not p.is_file():
        raise PedidosError(f"No se encuentra el archivo de Magnus: {p}")
    if p.suffix.lower() not in EXTS:
        raise PedidosError(f"El archivo {p.name} no se puede leer: tiene que ser .xlsx o .csv.")
    return p


def _decodificar(raw):
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace")


def _lectura_segura(path, leer):
    """Ejecuta la lectura de un archivo de Magnus y convierte lo que pueda salir mal (archivo tomado por Excel, guardándose, dañado)
    en un mensaje que se entienda. Nunca escribe: solo abre para leer."""
    import zipfile
    try:
        return leer(path)
    except PedidosError:
        raise
    except PermissionError:
        raise PedidosError(f"No se pudo leer {path.name}: otro programa lo tiene tomado (¿alguien lo está guardando o lo abrió de forma "
                           "exclusiva?) o el usuario del portal no tiene permiso de lectura. Probá de nuevo en un rato.")
    except (zipfile.BadZipFile, KeyError, EOFError):
        raise PedidosError(f"No se pudo abrir {path.name}: puede estar guardándose en este momento o estar dañado. Probá de nuevo en un minuto.")
    except (csv.Error, UnicodeError):
        raise PedidosError(f"No se pudo interpretar {path.name}: el formato no es el esperado.")
    except OSError as e:
        raise PedidosError(f"No se pudo leer {path.name}: {e.strerror or type(e).__name__}. Revisá que la unidad S: esté conectada.")


def _filas_csv(path):
    texto = _decodificar(path.read_bytes())
    muestra = texto[:4096]
    delim = ";" if muestra.count(";") >= muestra.count(",") else ","
    return [r for r in csv.reader(io.StringIO(texto), delimiter=delim) if any(c.strip() for c in r)]


def _filas_xlsx(path):
    """Primera hoja que tenga las columnas de la vista (en el Vista Pedidos.xlsx hay una segunda hoja vacía)."""
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            filas = [list(r) for r in ws.iter_rows(values_only=True)]
            for i, f in enumerate(filas[:10]):
                if all(c in _mapear(f) for c in OBLIGATORIOS):
                    return filas[i:]
        raise PedidosError(f"En {path.name} no se encontró la tabla de pedidos (faltan las columnas «Numero_Pedido_Interno» y «Codigo_Articulo»).")
    finally:
        wb.close()


def _leer_archivo(avisos):
    path = _archivo(settings.magnus_pedidos, "MAGNUS_PEDIDOS")
    filas = _lectura_segura(path, _filas_csv if path.suffix.lower() == ".csv" else _filas_xlsx)
    if not filas:
        raise PedidosError(f"El archivo {path.name} está vacío.")
    pos = _mapear(filas[0])
    _validar_columnas(pos, path.name)
    info = {"origen": "archivo", "fuente": str(path),
            "actualizado": dt.datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="minutes")}
    return _agrupar(filas[1:], pos, avisos), info


# ------------------------------------------------------------------ fuente: SQL de solo lectura
def _conectar():
    """Conexión a la base de Magnus. Aparte para que las pruebas la reemplacen por una base de mentira."""
    try:
        import pyodbc
    except ImportError:
        raise PedidosError("Para leer Magnus directo hace falta instalar el componente pyodbc (pip install pyodbc) y el driver ODBC de SQL Server.")
    return pyodbc.connect(settings.magnus_sql_conn, timeout=15, autocommit=True)


def _leer_sql(avisos):
    vista = settings.magnus_sql_vista
    if not re.fullmatch(r"[A-Za-z0-9_.\[\]]+", vista):
        raise PedidosError("MAGNUS_SQL_VISTA tiene caracteres que no corresponden a un nombre de vista.")
    try:
        con = _conectar()
    except PedidosError:
        raise
    except Exception as e:      # el mensaje de pyodbc puede traer el servidor o el usuario, nunca la clave
        raise PedidosError(f"No se pudo conectar a la base de Magnus: {type(e).__name__}. Revisá MAGNUS_SQL_CONN, que el servidor esté "
                           "encendido y que el usuario pueda leer la vista.")
    try:
        cur = con.cursor()
        cur.execute(f"SELECT * FROM {vista}")        # solo lectura: no hay otra consulta en todo el portal
        encabezados = [c[0] for c in cur.description]
        pos = _mapear(encabezados)
        _validar_columnas(pos, f"la vista {vista}")
        filas = [list(r) for r in cur.fetchmany(MAX_FILAS_SQL)]
    finally:
        con.close()
    return _agrupar(filas, pos, avisos), {"origen": "sql", "fuente": vista, "actualizado": dt.datetime.now().isoformat(timespec="minutes")}


# ------------------------------------------------------------------ complemento: listado de artículos pedidos
def leer_listado(path):
    """{'ped_dev': {interno: número}, 'linea': {(interno, código): (línea, detalle)}, 'linea_codigo': {código: (línea, detalle)}}."""
    filas = _lectura_segura(path, _filas_csv if path.suffix.lower() == ".csv" else _filas_xlsx_listado)
    if not filas:
        return {"ped_dev": {}, "linea": {}, "linea_codigo": {}}
    nombres = [_norm(h) for h in filas[0]]

    def col(*cands):
        for c in cands:
            if c in nombres:
                return nombres.index(c)
        return None

    i_int, i_num, i_cod = col("pedidonrointerno"), col("pedidonumero"), col("codarticulo")
    i_lin, i_det = col("codnivel1"), col("descripcionnivel1")
    if i_int is None or i_cod is None:
        raise PedidosError(f"En {path.name} no se reconoce el «Listado de artículos pedidos» (faltan «PEDIDO - NRO.INTERNO» o «COD.ARTICULO»).")
    ped, lin, lin_cod = {}, {}, {}
    for f in filas[1:]:
        g = lambda i: f[i] if i is not None and i < len(f) else None
        interno, codigo = _entero(g(i_int)), _texto(g(i_cod))
        if interno is None or not codigo:
            continue
        if i_num is not None and numero_pedido(g(i_num)):
            ped[interno] = numero_pedido(g(i_num))
        if i_lin is not None and _texto(g(i_lin)):
            dato = (_texto(g(i_lin)), _texto(g(i_det)) or None)
            lin[(interno, codigo)] = dato
            lin_cod[codigo] = dato
    return {"ped_dev": ped, "linea": lin, "linea_codigo": lin_cod}


def _filas_xlsx_listado(path):
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        return [list(r) for r in wb.worksheets[0].iter_rows(values_only=True)]
    finally:
        wb.close()


def _enriquecer(pedidos, avisos, info):
    if not settings.magnus_listado:
        return
    try:
        path = _archivo(settings.magnus_listado, "MAGNUS_LISTADO")
        datos = leer_listado(path)
    except PedidosError as e:
        avisos.append(f"No se pudo usar el listado de artículos pedidos: {e}")
        return
    con_ped = con_linea = 0
    for p in pedidos:
        if not p["ped_dev"] and p["interno"] in datos["ped_dev"]:
            p["ped_dev"] = datos["ped_dev"][p["interno"]]
            con_ped += 1
        for r in p["renglones"]:
            if not r["linea"]:
                d = datos["linea"].get((p["interno"], r["codigo"])) or datos["linea_codigo"].get(r["codigo"])
                if d:
                    r["linea"], r["linea_desc"] = d
                    con_linea += 1
    info["listado"] = {"archivo": path.name, "pedidos_con_numero": con_ped, "renglones_con_linea": con_linea}
    sin_ped = [p["interno"] for p in pedidos if not p["ped_dev"]]
    if sin_ped:
        avisos.append(f"{len(sin_ped)} pedido(s) quedaron sin el número de pedido de Ingeniería (no están en el listado de artículos pedidos).")


# ------------------------------------------------------------------ función principal
def fuente_configurada():
    """'sql', 'archivo' o None."""
    if settings.magnus_sql_conn:
        return "sql"
    if settings.magnus_pedidos:
        return "archivo"
    return None


def leer_pedidos(origen=None):
    """(pedidos, info). origen: 'sql' o 'archivo'; sin indicar, el que esté configurado (la conexión directa, si hay)."""
    origen = origen or fuente_configurada()
    if not origen:
        raise PedidosError("Todavía no está configurada la fuente de pedidos de Magnus: poné MAGNUS_PEDIDOS (archivo o carpeta) "
                           "o MAGNUS_SQL_CONN (conexión directa de solo lectura) en el archivo .env.")
    avisos = []
    if origen == "sql":
        pedidos, info = _leer_sql(avisos)
    elif origen == "archivo":
        pedidos, info = _leer_archivo(avisos)
    else:
        raise PedidosError("La fuente tiene que ser «sql» o «archivo».")
    _enriquecer(pedidos, avisos, info)
    info["avisos"] = avisos
    info["pedidos"] = len(pedidos)
    info["renglones"] = sum(len(p["renglones"]) for p in pedidos)
    return pedidos, info


# ------------------------------------------------------------------ qué entra y cómo se clasifica
def estado_ok(p):
    quiere = {_norm(e) for e in settings.magnus_estados}
    return _norm(p["estado"]) in quiere


def comprobante_ok(p):
    return p["comprobante"] in settings.magnus_comprobantes


def renglon_ignorado(codigo, linea=None):
    """Servicio técnico, envíos, celdas y repuestos no son equipos de Ingeniería: se reconocen por el código (MAGNUS_IGNORAR) o, si se
    conoce, por la Línea del artículo (MAGNUS_LINEAS_IGNORAR)."""
    if linea and str(linea).strip() in settings.magnus_lineas_ignorar:
        return True
    c = str(codigo or "").strip().upper()
    return any(fnmatch.fnmatchcase(c, pat.upper()) for pat in settings.magnus_ignorar)


def fecha_ok(p):
    """Con MAGNUS_DESDE, los pedidos anteriores a esa fecha no entran (si el pedido no trae fecha, entra)."""
    desde = settings.magnus_desde
    return not desde or not p["fecha_pedido"] or p["fecha_pedido"] >= desde


# código de comprobante → tipo probable (solo sugerencia débil: un pedido puede mezclar tipos)
_TIPO_POR_COMPROBANTE = {41: "transformador", 46: "transformador", 450: "transformador",
                         42: "equipo", 47: "equipo", 452: "equipo", 43: "equipo", 48: "equipo", 453: "equipo",
                         45: "banco", 50: "banco", 455: "banco"}
_PREFIJOS_TRANSFORMADOR = ("TAT", "TAM", "TMM", "TMS")


def sugerir_tipo(codigo, comprobante, linea):
    """(tipo, motivo, firme). «firme» = hay evidencia propia del artículo (su Línea o su código); si solo es por el tipo de pedido,
    se deja sugerido pero NO se aplica solo. «Estándar» nunca se sugiere: lo decide Ingeniería."""
    lineas = settings.magnus_lineas_tipo
    if linea and str(linea).strip() in lineas:
        return lineas[str(linea).strip()], f"Línea {str(linea).strip()} de Magnus", True
    c = str(codigo or "").strip().upper()
    if c.startswith("BB"):
        return "banco", "el código empieza con BB (bancos de baterías)", True
    if c.startswith(_PREFIJOS_TRANSFORMADOR):
        return "transformador", f"el código empieza con {c[:3]} (transformadores)", True
    if comprobante in _TIPO_POR_COMPROBANTE:
        return _TIPO_POR_COMPROBANTE[comprobante], f"el pedido es del comprobante {comprobante}", False
    return None, "", False
