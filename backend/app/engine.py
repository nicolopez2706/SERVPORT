"""Motor de planillas: busca codigos, los cambia, renombra revisiones y arma la hoja
"Control de cambios". Formatos: .xlsx/.xlsm (openpyxl), .ods (XML, conserva formato) y
.xls (se convierte a .xlsx con LibreOffice; el archivo nuevo queda como .xlsx)."""
import datetime as dt
import json
import os
import re
import shutil
import socket
import subprocess
import functools
import tempfile
import threading
import time
import warnings
import zipfile
from pathlib import Path

from copy import copy

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from . import links as linkmod
from . import ods as odsmod
from .config import settings

XLSX_EXTS = {".xlsx", ".xlsm"}
EXTS = XLSX_EXTS | {".ods", ".xls"}
PAPELERA_DRIVE = "Papelera SERVPORT"   # carpeta de la unidad de Google Drive donde la limpieza deja lo que saca (se puede deshacer)
SKIP_DIRS = {"_registros", PAPELERA_DRIVE.lower()}          # las carpetas obsoletas ya no se listan acá: las cubre es_carpeta_obsoleta (cualquier nombre con «obsolet»)
OBS = "OBSOLETO"


def es_carpeta_obsoleta(nombre):
    """Una carpeta es obsoleta cuando su nombre CONTIENE «obsolet» o es exactamente «obs»: OBSOLETO, Obsoletos, «<código viejo> - codificacion OBSOLETA»… (sin importar mayúsculas).
    Dentro de una carpeta obsoleta todo es válido (versiones y revisiones repetidas): no se revisa ni se manda a limpiar."""
    n = str(nombre).strip().lower()
    return "obsolet" in n or n == "obs"
CTL_SHEET = "Control de cambios"
SUG_HEADER = "Sugerencias"
FILE_RE = re.compile(r"(^|[_\-\s])([LD])(\d+)V(\d+)R(\d+)(?=$|[_\-\s.])", re.I)
DATE_RE = re.compile(r"(\d{2})-(\d{2})-(\d{4}|\d{2})")


def norm(code):
    return str(code or "").strip().upper()


# ---------------------------------------------------------------- nombres
def file_info(name):
    m = FILE_RE.search(name)
    if not m:
        return None
    pre, kind, n, v, r = m.groups()
    return {"kind": kind.upper(), "n": int(n), "v": int(v), "r": int(r), "tag": f"{kind}{n}V{v}R{r}",
            "family": name[: m.start()] + "|" + kind.upper() + n + "V" + v}


def bump_name(name, mode, today=None, new_ext=None):
    """mode 'rev': R+1. mode 'ver': V+1 y R0. Actualiza la fecha del nombre si la tiene.
    Si el nombre no tiene revision, lo deja igual (solo cambia la extension si hace falta)."""
    today = today or dt.date.today()
    m = FILE_RE.search(name)
    out = name
    if m:
        pre, kind, n, v, r = m.groups()
        v2, r2 = (int(v), int(r) + 1) if mode == "rev" else (int(v) + 1, 0)
        start = m.start() + len(pre)
        out = name[:start] + f"{kind}{n}V{v2}R{r2}" + name[m.end():]
        dm = DATE_RE.search(out, start)
        if dm:
            yr = today.strftime("%Y") if len(dm.group(3)) == 4 else today.strftime("%y")
            out = out[: dm.start()] + today.strftime("%d-%m-") + yr + out[dm.end():]
    if new_ext:
        out = str(Path(out).with_suffix(new_ext))
    return out


# ---------------------------------------------------------------- LibreOffice (.xls)
def find_soffice():
    cands = [os.getenv("SOFFICE_PATH"), shutil.which("soffice"), shutil.which("libreoffice"),
             r"C:\Program Files\LibreOffice\program\soffice.exe", r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"]
    for c in cands:
        if c and Path(c).exists():
            return c
    return None


TANDA_XLS = 20     # archivos por llamada a LibreOffice: con cientos de rutas largas la orden supera el límite de Windows (~32.000 caracteres)


def convert_to_xlsx(paths, outdir):
    """Convierte .xls a .xlsx en 'outdir', en tandas de hasta TANDA_XLS archivos por llamada a LibreOffice.
    Si una tanda falla, se sigue con las demás: los archivos que no se pudieron convertir simplemente no aparecen en 'outdir'."""
    exe = find_soffice()
    if not exe:
        raise RuntimeError("falta LibreOffice para leer .xls (instalarlo o definir SOFFICE_PATH)")
    paths = [Path(p) for p in paths]
    # LibreOffice deja cada archivo como <nombre>.xlsx en la carpeta de salida: dos archivos con el mismo nombre (de carpetas distintas, o «X.xls» y
    # «X.ods») se pisarían y uno quedaría con el contenido del otro. Cada repetición va a su propia subcarpeta.
    vistos, destino = {}, {}
    for p in paths:
        k = vistos.get(p.stem.lower(), 0)
        vistos[p.stem.lower()] = k + 1
        destino[p] = Path(outdir) / str(k) if k else Path(outdir)
    profile = Path(tempfile.mkdtemp(prefix="lo_profile_"))
    errores, tandas = [], 0
    try:
        for sub in sorted(set(destino.values()), key=str):
            grupo = [p for p in paths if destino[p] == sub]
            sub.mkdir(parents=True, exist_ok=True)
            cmd = [exe, f"-env:UserInstallation={profile.as_uri()}", "--headless", "--convert-to", "xlsx", "--outdir", str(sub)]
            for i in range(0, len(grupo), TANDA_XLS):
                tandas += 1
                try:
                    subprocess.run(cmd + [str(p) for p in grupo[i:i + TANDA_XLS]], check=True, capture_output=True, timeout=600)
                except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as e:
                    errores.append(e)
    finally:
        shutil.rmtree(profile, ignore_errors=True)
    if errores and len(errores) >= tandas:                       # fallaron todas las tandas: que se vea el error real
        raise errores[0]
    return {p: destino[p] / (p.stem + ".xlsx") for p in paths}


# ---------------------------------------------------------------- documentos
class XlsxDoc:
    kind = "xlsx"

    def __init__(self, path, out_ext=None):
        self.path = Path(path)
        with warnings.catch_warnings(record=True) as avisos:
            warnings.simplefilter("always")
            self.wb = load_workbook(path, keep_vba=self.path.suffix.lower() == ".xlsm")
        # openpyxl avisa «... will be removed» cuando descarta algo que no sabe conservar (minigráficos, validaciones extendidas...)
        self.descartado = sorted({str(w.message).split(" extension")[0].split(" will be")[0][:80] for w in avisos
                                  if "removed" in str(w.message) or "lost" in str(w.message)})
        self.out_ext = out_ext or self.path.suffix

    @staticmethod
    def _qty_col(ws):
        for row in ws.iter_rows(min_row=1, max_row=15):
            for c in row:
                if isinstance(c.value, str) and c.value.strip().lower().startswith("cant"):
                    return c.column
        return None

    def apply_change(self, old, new, factor=None):
        old, new, changes = norm(old), norm(new), []
        for ws in self.wb.worksheets:
            if ws.title == CTL_SHEET:
                continue
            qcol = self._qty_col(ws) if factor not in (None, 1, 1.0) else None
            for row in ws.iter_rows():
                for c in row:
                    if c.value is not None and norm(c.value) == old:
                        c.value = new
                        item = {"sheet": ws.title, "cell": c.coordinate, "before": old, "after": new}
                        if qcol:
                            q = ws.cell(row=c.row, column=qcol)
                            if isinstance(q.value, (int, float)):
                                item["qty"] = {"before": q.value, "after": q.value * factor}
                                q.value = q.value * factor
                        changes.append(item)
        return changes

    @staticmethod
    def _header_row(ws):
        """Fila del encabezado de la tabla: la que dice 'Cantidad...' o, si no hay, la primera con contenido."""
        for row in ws.iter_rows(min_row=1, max_row=15):
            for c in row:
                if isinstance(c.value, str) and c.value.strip().lower().startswith("cant"):
                    return c.row
        for row in ws.iter_rows(min_row=1, max_row=15):
            if any(c.value not in (None, "") for c in row):
                return row[0].row
        return 1

    def add_suggestions(self, code, alts, header=SUG_HEADER):
        """Escribe los codigos sugeridos en una columna 'Sugerencias' (la crea si no existe) en cada fila donde
        esta 'code'. Si la fila ya tenia sugerencias, se suman sin repetir."""
        code, alts, changes = norm(code), [norm(a) for a in alts], []
        for ws in self.wb.worksheets:
            if ws.title == CTL_SHEET:
                continue
            hits = [c for row in ws.iter_rows() for c in row if c.value is not None and norm(c.value) == code]
            if not hits:
                continue
            hr = self._header_row(ws)
            col = next((c.column for c in ws[hr] if str(c.value or "").strip().lower().startswith("sugerencia")), None)
            if col is None:
                last = max(c.column for row in ws.iter_rows() for c in row if c.value not in (None, ""))
                col = last + 1
                h = ws.cell(row=hr, column=col, value=header)
                prev = ws.cell(row=hr, column=col - 1)
                if prev.has_style:
                    h.font, h.fill, h.border, h.alignment = copy(prev.font), copy(prev.fill), copy(prev.border), copy(prev.alignment)
                ws.column_dimensions[get_column_letter(col)].width = 28
            seen_rows = set()
            for c in hits:
                if c.row <= hr or c.row in seen_rows:
                    continue
                seen_rows.add(c.row)
                cell = ws.cell(row=c.row, column=col)
                cur = [x.strip() for x in str(cell.value or "").split(",") if x.strip()]
                have = {x.upper() for x in cur}
                merged = cur + [a for a in alts if a not in have]
                if merged != cur:
                    cell.value = ", ".join(merged)
                    changes.append({"sheet": ws.title, "cell": cell.coordinate, "before": ", ".join(cur), "after": cell.value})
        return changes

    def write_control(self, entry):
        if CTL_SHEET in self.wb.sheetnames:
            ws = self.wb[CTL_SHEET]
        else:
            ws = self.wb.create_sheet(CTL_SHEET)
            ws.append(["Revisión", "Qué cambió", "Motivo", "Quién lo pidió", "Quién lo autorizó", "Fecha", "Pedido"])
            for col, w in zip("ABCDEFG", (12, 60, 40, 24, 24, 12, 10)):
                ws.column_dimensions[col].width = w
        ws.append([entry["rev"], entry["what"], entry.get("why", ""), entry["by"], entry["auth"], entry["date"], entry["order"]])

    def save(self, dest):
        self.wb.save(dest)


# ---------------------------------------------------------------- que no se pierda contenido al guardar un .xlsx
# openpyxl vuelve a escribir el archivo entero y no conoce todo lo que Excel puede guardar: formas y cuadros de texto,
# tablas dinamicas, segmentaciones; y sin Pillow tampoco conserva imagenes. Antes de reemplazar nada se compara
# lo que tenia el original con lo que quedo en el archivo nuevo; si falta algo, ese archivo no se toca.
_PARTES = (("imágenes", r"^xl/media/"), ("gráficos", r"^xl/charts/chart\d*\.xml$"),
           ("tablas dinámicas", r"^xl/pivotTables/pivotTable\d*\.xml$"), ("segmentaciones", r"^xl/slicers/"),
           ("controles de formulario", r"^xl/ctrlProps/"), ("objetos incrustados", r"^xl/embeddings/"))
_OBJ_RE = re.compile(rb"<(?:\w+:)?(sp|pic|graphicFrame|cxnSp|grpSp)[ >/]")


def _contenido_xlsx(path):
    """{tipo de contenido: cantidad} de lo que openpyxl podria perder."""
    out = {}
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        for etiqueta, pat in _PARTES:
            n = sum(1 for x in names if re.search(pat, x))
            if n:
                out[etiqueta] = n
        formas = 0
        for x in names:
            if re.match(r"^xl/drawings/drawing\d*\.xml$", x):
                formas += len(_OBJ_RE.findall(z.read(x)))
        if formas:
            out["dibujos y formas"] = formas
    return out


def check_no_loss(original, nuevo):
    """Falla si el archivo guardado perdio algo de lo que tenia el original."""
    if settings.allow_content_loss:
        return
    antes, despues = _contenido_xlsx(original), _contenido_xlsx(nuevo)
    perdido = [f"{k} ({v} → {despues.get(k, 0)})" for k, v in antes.items() if despues.get(k, 0) < v]
    if perdido:
        raise ValueError("no se modificó porque se perdería contenido que el portal no sabe conservar: " + ", ".join(perdido)
                         + ". Cambialo a mano en esa planilla.")


def open_doc(path):
    ext = Path(path).suffix.lower()
    if ext in XLSX_EXTS:
        return XlsxDoc(path)
    if ext == ".ods":
        return odsmod.OdsDoc(path)
    if ext == ".xls":
        tmp = Path(tempfile.mkdtemp(prefix="xls_"))
        try:
            conv = convert_to_xlsx([path], tmp)[Path(path)]
            doc = XlsxDoc(conv, out_ext=".xlsx")
            doc._tmpdir = tmp
            return doc
        except Exception:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
    raise ValueError(f"formato {ext} no soportado")


# ---------------------------------------------------------------- indice (con cache)
_CACHE = {}          # ruta -> (firma, [(hoja, celda, texto)])
_CACHE_LOADED = False
_DIRTY = False       # hay celdas nuevas en memoria que todavia no se guardaron en disco
_BLOB = {}           # ruta -> (firma, texto en mayusculas de todo el archivo, celdas): filtro rapido para buscar
_SNAP = {}           # raiz -> (momento, datos, omitidos, descubrimiento): resultado reciente de scan() para consultas de lectura
_SNAP_VIEJO = {}     # raiz -> (momento, datos, omitidos, descubrimiento): el ultimo recorrido aunque ya haya vencido o un cambio lo haya invalidado: sirve para responder al instante mientras se rehace por detras
_SNAP_EPOCH = {}     # raiz -> hora (reloj) en que se armo el ultimo recorrido: para decir «datos de hace N minutos»
_FAILED = {}         # ruta -> (firma, motivo): planillas que no se pudieron abrir; no se reintentan hasta que cambien
_DISC = {}           # raiz -> (momento, descubrimiento): ultimo recorrido completo, para los avisos del sistema
_GEN = [0]           # aumenta con cada cambio de archivos: un recorrido que empezo antes de un cambio no se guarda
_REFRESCANDO = [False]   # True mientras la actualizacion en segundo plano recorre Z: (las consultas usan el ultimo recorrido sin esperar)
_IDX_LOCK = threading.RLock()
_SNAP_LOCK = threading.RLock()


def invalidate_scan():
    """Olvida el resultado reciente de scan(): se llama en todo lo que modifica archivos. El ultimo recorrido se conserva aparte (_SNAP_VIEJO):
    las consultas de lectura lo siguen usando al instante mientras se rehace por detras (los pedidos vuelven a leer sus carpetas al aprobarse)."""
    _GEN[0] += 1
    _SNAP_VIEJO.update(_SNAP)
    _SNAP.clear()
    _DISC.clear()


def _writes(fn):
    @functools.wraps(fn)
    def wrapper(*a, **k):
        invalidate_scan()
        try:
            return fn(*a, **k)
        finally:
            invalidate_scan()
    return wrapper


def _cache_file():
    return settings.data_dir / "indice_celdas.json"


def _load_cache():
    global _CACHE_LOADED
    if _CACHE_LOADED:
        return
    _CACHE_LOADED = True
    try:
        raw = json.loads(_cache_file().read_text(encoding="utf-8"))
        _CACHE.update({k: (tuple(v[0]), [tuple(c) for c in v[1]]) for k, v in raw.items()})
    except Exception:
        pass


def save_cache():
    """Guarda el indice en disco solo si cambio algo (antes se reescribia entero en cada busqueda)."""
    global _DIRTY
    if not _DIRTY:
        return
    try:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = _cache_file().with_suffix(".json.tmp")
        tmp.write_text(json.dumps({k: [list(v[0]), [list(c) for c in v[1]]] for k, v in _CACHE.items()}), encoding="utf-8")
        os.replace(tmp, _cache_file())
        _DIRTY = False
    except Exception:
        pass


def reset_cache():
    global _CACHE_LOADED, _DIRTY
    _CACHE.clear()
    _BLOB.clear()
    _SNAP.clear()
    _SNAP_VIEJO.clear()
    _SNAP_EPOCH.clear()
    _FAILED.clear()
    _DISC.clear()
    _CACHE_LOADED = False
    _DIRTY = False


def _blob(p, cells):
    """Todo el texto del archivo en mayusculas, en una sola cadena: permite descartar de un vistazo los archivos
    que no contienen lo buscado sin recorrer sus celdas una por una."""
    key = str(p)
    ent = _CACHE.get(key)
    b = _BLOB.get(key)
    if ent is not None and b is not None and b[0] == ent[0] and b[2] is cells:
        return b[1]
    text = "\x00".join(t.upper() for _s, _c, t in cells)
    if ent is not None:
        _BLOB[key] = (ent[0], text, cells)
    return text


def _sig(p):
    st = p.stat()
    return (st.st_mtime_ns, st.st_size)


def _read_xlsx_cells(path):
    wb = load_workbook(path, read_only=True, data_only=False)
    out = []
    for ws in wb.worksheets:
        if ws.title == CTL_SHEET:
            continue
        for row in ws.iter_rows():
            for c in row:
                if c.value is not None and str(c.value).strip():
                    out.append((ws.title, c.coordinate, str(c.value).strip()))
    wb.close()
    return out


def index_files(paths, sigs=None, avance=None):
    """sigs: {clave de ruta: firma} que ya trajo el recorrido de carpetas (evita volver a preguntarle al servidor).
    avance(hecho, total): se llama cada tanto mientras se leen las planillas (para la barra de progreso)."""
    with _IDX_LOCK:
        return _index_files(paths, sigs, avance)


def _parece_danada(e):
    import zipfile
    return isinstance(e, (zipfile.BadZipFile, KeyError, EOFError)) or "zip" in type(e).__name__.lower()


def _motivo_ilegible(p, e):
    """Por qué no se pudo abrir una planilla, en palabras: el nombre del error solo («BadZipFile») no le dice nada a nadie."""
    try:
        if os.stat(p).st_size == 0:
            return "no se pudo abrir: el archivo está vacío (0 bytes)"
    except OSError:
        pass
    if _parece_danada(e):
        return (f"no se pudo abrir: el archivo está dañado o no es realmente un {Path(p).suffix.lower()} ({type(e).__name__}). "
                "Abrilo a mano y guardalo de nuevo con el formato correcto")
    if isinstance(e, PermissionError):
        return "no se pudo abrir: sin permiso para leerlo (PermissionError)"
    return f"no se pudo abrir ({type(e).__name__})"


def _index_files(paths, sigs=None, avance=None):
    """Devuelve {ruta: celdas}. Lee solo lo que cambio desde la ultima vez. Los .xls pendientes
    se convierten todos juntos con una sola llamada a LibreOffice.
    Una planilla que no se pudo abrir no se vuelve a intentar mientras no cambie (misma firma): antes se reintentaba
    en cada busqueda, y con los .xls eso significaba abrir LibreOffice cada vez."""
    global _DIRTY
    _load_cache()
    res, errors, pend_xls, firmas = {}, {}, [], {}
    for i, p in enumerate(paths):
        if avance and i % 20 == 0:
            avance(i, len(paths))
        sg = sigs.get(_nk(p)) if sigs else None
        if sg is None:
            sg = _sig(p)
        hit = _CACHE.get(str(p))
        if hit and hit[0] == sg:
            res[p] = hit[1]
            continue
        bad = _FAILED.get(str(p))
        if bad and bad[0] == sg:
            errors[p] = bad[1]
            continue
        if p.suffix.lower() == ".xls":
            pend_xls.append(p)
            firmas[p] = sg
            continue
        try:
            cells = _read_xlsx_cells(p) if p.suffix.lower() in XLSX_EXTS else odsmod.OdsDoc(p).cells()
            _CACHE[str(p)] = (sg, cells); res[p] = cells; _DIRTY = True
            _FAILED.pop(str(p), None)
        except Exception as e:
            errors[p] = _motivo_ilegible(p, e)
            _FAILED[str(p)] = (sg, errors[p])
    if avance:
        avance(len(paths), len(paths), len(pend_xls))
    if pend_xls:
        tmp = Path(tempfile.mkdtemp(prefix="xlsidx_"))
        try:
            conv = convert_to_xlsx(pend_xls, tmp)
            for p, c in conv.items():
                try:
                    cells = _read_xlsx_cells(c)
                    _CACHE[str(p)] = (firmas[p], cells); res[p] = cells; _DIRTY = True
                    _FAILED.pop(str(p), None)
                except Exception as e:
                    errors[p] = f"no se pudo convertir ({type(e).__name__})"
                    _FAILED[str(p)] = (firmas[p], errors[p])
        except Exception as e:
            for p in pend_xls:
                errors[p] = str(e) if isinstance(e, RuntimeError) else f"no se pudo convertir ({type(e).__name__})"
                if not isinstance(e, RuntimeError):          # falta LibreOffice: se reintenta (puede instalarse sin reiniciar)
                    _FAILED[str(p)] = (firmas[p], errors[p])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    save_cache()
    return res, errors


# ---------------------------------------------------------------- servidores de red que no responden
# Los accesos directos guardan el destino como letra de unidad (Z:\\...) y como \\\\servidor\\recurso. Desde una computadora
# que no esta en la red de la oficina, preguntarle a Windows si ese archivo existe puede quedar esperando minutos
# (por cada acceso directo). Se evita de dos maneras: se prueba una vez si el servidor responde, y cualquier consulta
# a la red tiene un tiempo maximo de espera; si se pasa, ese servidor/unidad queda marcado como caido por un rato.
NET_TIMEOUT = 5.0
_HOSTS = {}
_DRV = {}


def _drive_host(letter):
    """None = unidad local; '' = unidad de red de la que no se sabe el servidor; 'host' = unidad de red conectada a ese servidor."""
    if os.name != "nt":
        return None
    hit = _DRV.get(letter)
    if hit and time.monotonic() - hit[0] < 120:
        return hit[1]
    res = None
    try:
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(letter + ":\\") == 4:            # 4 = unidad de red
            buf, n = ctypes.create_unicode_buffer(1024), ctypes.c_ulong(1024)
            r = ctypes.windll.mpr.WNetGetConnectionW(letter + ":", buf, ctypes.byref(n))   # 0 conectada, 1201 recordada pero desconectada
            res = buf.value[2:].split("\\", 1)[0] if r in (0, 1201) and buf.value.startswith("\\\\") else ""
    except Exception:
        res = None
    _DRV[letter] = (time.monotonic(), res)
    return res


def _net_target(path):
    """(clave, servidor) si la ruta esta en la red; (None, None) si es local."""
    s = str(path).replace("/", "\\")
    if s.startswith("\\\\"):
        host = s[2:].split("\\", 1)[0]
        return (host.lower(), host) if host else (None, None)
    if len(s) >= 2 and s[1] == ":" and s[0].isalpha():
        h = _drive_host(s[0].upper())
        return (None, None) if h is None else (s[0].upper() + ":", h)
    return None, None


def _reachable(path):
    key, host = _net_target(path)
    if key is None:
        return True
    now = time.monotonic()
    hit = _HOSTS.get(key)
    if hit and now - hit[0] < 120:
        return hit[1]
    ok = True
    if host:
        try:
            with socket.create_connection((host, 445), timeout=1.5):
                pass
        except OSError:
            ok = False
    if hit is None or hit[1] != ok or now - hit[0] >= 120:
        _HOSTS[key] = (now, ok)
    return ok


def _net_call(fn, c):
    """Consulta al sistema de archivos con tiempo maximo si la ruta esta en la red."""
    key, _ = _net_target(c)
    if key is None:
        return fn(c)
    if not _reachable(c):
        return False
    out = []
    t = threading.Thread(target=lambda: out.append(fn(c)), daemon=True, name="consulta-red")
    t.start()
    t.join(NET_TIMEOUT)
    if t.is_alive():                                    # Windows sigue esperando: se da por caido ese servidor/unidad
        _HOSTS[key] = (time.monotonic(), False)
        return False
    return bool(out and out[0])


def _exists(c):
    return _net_call(os.path.exists, c)


def _isdir(c):
    return _net_call(os.path.isdir, c)


# ---------------------------------------------------------------- rutas
LINK_EXTS = {".lnk", ".url", ".gsheet", ".gdoc"}
GOOGLE_EXTS = (".gsheet", ".gdoc", ".gslides")
OK_STATES = ("ok", "desactualizado")      # estados en los que el acceso directo se puede mantener al revisar


def _skip_sistema(name):
    """Carpetas que ningun recorrido del portal abre (sistema, herramientas, EXCLUDE_DIRS)."""
    n = name.lower()
    return n in SKIP_DIRS or n in settings.exclude_dirs or n in (".git", "node_modules", "__pycache__", "$recycle.bin")


def _skip_dir(name):
    """Carpetas que NO se recorren al buscar ni al cambiar codigos: las de sistema y TODA carpeta obsoleta (nombre con «obsolet»).
    Lo que esta en una carpeta obsoleta solo lo toca la limpieza (borra lo que tiene mas de 10 años): ver limpieza.py."""
    return _skip_sistema(name) or es_carpeta_obsoleta(name)


def _nk(p):
    """Clave para comparar rutas sin importar mayusculas ni el tipo de barra."""
    return str(p).replace("\\", "/").rstrip("/").lower()


def _native(s):
    return s if os.name == "nt" else s.replace("\\", "/")


def roots_list(root):
    """[(etiqueta, carpeta)]: la raiz de documentos y las carpetas extra (EXTRA_ROOTS)."""
    return [("", Path(root))] + [(n, Path(p)) for n, p in settings.extra_roots]


DRIVE_LABEL = "Drive"


def drive_base():
    """Carpeta VIRTUAL donde se ubican las planillas de la unidad de Google Drive que no tienen acceso directo en Z: («@Drive/…» en pantalla).
    No existe en el disco y ningún recorrido de carpetas la abre: solo sirve para darles una ruta estable a esas planillas."""
    return Path(settings.data_dir) / "drive_virtual" / settings.google_unidad


_NO_VALE_EN_RUTA = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def parte_virtual(nombre):
    """Nombre de Drive como parte de una ruta virtual: Drive admite «/», «:» o «?» en un nombre y Windows no (se cambian por «_»)."""
    return _NO_VALE_EN_RUTA.sub("_", str(nombre)).strip() or "_"


def ruta_virtual(nombres):
    """Ruta virtual (@Drive/…) de un archivo o carpeta de la unidad a partir de los nombres de sus carpetas desde la raíz (y el suyo)."""
    return drive_base().joinpath(*[parte_virtual(n) for n in nombres])


def es_de_drive(p):
    return _nk(p).startswith(_nk(drive_base()) + "/")


def to_rel(root, path):
    path = Path(path)
    if _nk(path) == _nk(drive_base()):          # carpeta de una planilla suelta en la raíz de la unidad de Drive
        return f"@{DRIVE_LABEL}"
    if es_de_drive(path):
        return f"@{DRIVE_LABEL}/" + str(path.relative_to(drive_base())).replace("\\", "/")
    for label, base in roots_list(root):
        try:
            r = str(path.relative_to(base)).replace("\\", "/")
        except ValueError:
            continue
        if r == ".":
            return "." if not label else f"@{label}"
        return r if not label else f"@{label}/{r}"
    raise ValueError(f"{path} está fuera de las carpetas configuradas")


def from_rel(root, rel):
    if rel.startswith("@"):
        label, _, r = rel[1:].partition("/")
        if label == DRIVE_LABEL and not any(n == label for n, _ in roots_list(root)[1:]):
            return drive_base() / r
        for n, base in roots_list(root)[1:]:
            if n == label:
                return base / r
        raise ValueError(f"carpeta extra desconocida: {label}")
    return Path(root) / rel


def rel_folder(root, path):
    return to_rel(root, Path(path).parent)


BLOQ_TTL = 60                 # segundos que se recuerda si un archivo está realmente abierto (la comprobación va al servidor)
_BLOQ = {}                    # clave de ruta -> (momento, resultado de estado_bloqueo)
_BLOQ_LOCK = threading.Lock()


def _marcas_de(p):
    par = Path(p).parent
    return [par / ("~$" + Path(p).name), par / (".~lock." + Path(p).name + "#")]


def _leer_dueno(marca):
    """Nombre de quien tiene el archivo abierto, según la marca de bloqueo que dejó su programa. Excel (~$archivo): un byte con el largo del nombre y el nombre
    de usuario de Windows. LibreOffice (.~lock.archivo#): texto «usuario,equipo,...». Vacío si no se puede leer."""
    try:
        with open(marca, "rb") as f:
            raw = f.read(512)
    except OSError:
        return ""
    try:
        if Path(marca).name.startswith(".~lock."):
            return raw.decode("utf-8", "replace").split(",")[0].strip()[:60]
        n = raw[0] if raw else 0
        if 0 < n < 100:
            return raw[1:1 + n].decode("cp1252", "replace").strip("\x00 \r\n")[:60]
    except Exception:
        pass
    return ""


def _tomado_ahora(path):
    """¿Excel (u otro programa) tiene el archivo realmente abierto ahora? Se intenta abrirlo para escribir, SIN escribir nada: si alguien lo tiene
    abierto, Windows y el servidor de archivos lo rechazan por uso compartido (error 32 o 33).
    True: está tomado. False: se pudo abrir, o sea que la marca ~$ quedó de un cierre mal hecho (Excel que se cayó, corte de red…).
    None: no se puede saber (no es Windows, o falta permiso): se asume que sí está abierto."""
    if os.name != "nt":
        return None
    try:
        fd = os.open(str(path), os.O_RDWR | getattr(os, "O_BINARY", 0))
    except PermissionError as e:
        return True if getattr(e, "winerror", None) in (32, 33) else None
    except OSError:
        return None
    os.close(fd)
    return False


def estado_bloqueo(path, marcas_vistas=None, forzar=False):
    """None si se puede trabajar con el archivo. Si no, {"dueno": nombre o "", "programa": "Excel"|"LibreOffice", "verificado": bool}.
    Antes bastaba con que existiera la marca ~$archivo para decir «abierto por otra persona»: las marcas que quedan huérfanas (Excel que se cierra mal)
    daban decenas de falsos «abierto». Ahora, si hay marca de Excel, se comprueba además que el archivo esté realmente tomado.
    marcas_vistas: claves (_nk) de las marcas que ya vio el recorrido de carpetas (evita preguntarle al servidor por cada archivo)."""
    if settings.ignore_locks:
        return None
    p = Path(path)
    clave = _nk(p)
    ahora = time.monotonic()
    if not forzar:
        with _BLOQ_LOCK:
            hit = _BLOQ.get(clave)
        if hit and ahora - hit[0] < BLOQ_TTL:
            return hit[1]
    res = None
    for m in _marcas_de(p):
        if marcas_vistas is not None and _nk(m) not in marcas_vistas:
            continue
        if marcas_vistas is None and not m.exists():
            continue
        dueno = _leer_dueno(m)
        try:
            desde = os.stat(m).st_mtime
        except OSError:
            desde = None
        if m.name.startswith(".~lock."):                         # LibreOffice no toma el archivo: solo deja la marca, no se puede comprobar más
            res = {"dueno": dueno, "programa": "LibreOffice", "verificado": False, "desde": desde, "marca": m.name}
            break
        tomado = _tomado_ahora(p)
        if tomado is False:                                      # marca huérfana: nadie lo tiene abierto
            continue
        res = {"dueno": dueno, "programa": "Excel", "verificado": tomado is True, "desde": desde, "marca": m.name}
        break
    with _BLOQ_LOCK:
        if len(_BLOQ) > 20000:
            _BLOQ.clear()
        _BLOQ[clave] = (ahora, res)
    return res


def motivo_bloqueo(estado):
    """Texto para mostrar: «abierto por otra persona (usuario)». Empieza siempre igual: el resto del portal reconoce el motivo por ese comienzo.
    Si la marca tiene más de un día, se dice desde cuándo: casi siempre es una marca vieja de un programa que se cerró mal, y se puede borrar."""
    if not estado:
        return ""
    quien = estado.get("dueno") or ""
    txt = "abierto por otra persona" + (f" ({quien})" if quien else "")
    desde = estado.get("desde")
    if desde and time.time() - desde > 86400:
        txt += (f" · la marca de {estado.get('programa') or 'bloqueo'} es del {time.strftime('%d/%m/%Y', time.localtime(desde))}: si nadie lo tiene abierto, "
                "quedó de un cierre mal hecho y se puede borrar (archivo «" + (estado.get("marca") or "~$…") + "» en la misma carpeta)")
    return txt


def is_locked(path):
    return estado_bloqueo(path) is not None


# ---------------------------------------------------------------- recorrido y accesos directos
class _Index:
    def __init__(self):
        self.files, self.dirs = {}, {}           # nk -> Path (solo lo recorrido)
        self.by_dir, self.names, self.dnames = {}, {}, {}
        self.bases = []
        self.sigs = {}                            # nk -> firma (fecha, tamaño) leida al recorrer
        self.locks = set()                        # nk de las marcas de bloqueo (~$archivo, .~lock.archivo#)

    def add_dir(self, p):
        self.dirs[_nk(p)] = p
        self.dnames.setdefault(p.name.lower(), []).append(p)

    def add_file(self, p):
        self.files[_nk(p)] = p
        self.by_dir.setdefault(_nk(p.parent), []).append(p)
        self.names.setdefault(p.name.lower(), []).append(p)


def _is_symlink(entry):
    try:
        return entry.is_symlink()
    except OSError:
        return False


def _hilos_recorrido():
    """WALK_HILOS = carpetas de Z: que se piden a la vez al recorrer el árbol (por defecto 8; 1 = de a una, como antes). Z: es una unidad de red:
    con 20 mil carpetas, preguntar de a una tardaba minutos."""
    try:
        return max(1, min(32, int(os.getenv("WALK_HILOS", "8"))))
    except ValueError:
        return 8


def _listar_dir(dp):
    """Entradas de una carpeta ordenadas por nombre; None si no se pudo leer (sin permiso, desapareció)."""
    try:
        with os.scandir(dp) as it:
            return sorted(it, key=lambda e: e.name)
    except OSError:
        return None


def _walk(root):
    """Recorre la raiz y las carpetas extra. Devuelve (indice, accesos directos).
    Usa os.scandir: en Windows la lista de una carpeta ya trae, para cada archivo, si es carpeta o enlace, la fecha y
    el tamaño. Antes se volvia a preguntar al servidor por cada archivo (si era enlace, su firma, si tenia marca de
    bloqueo): con miles de archivos en una unidad de red eran miles de viajes de ida y vuelta.
    Las carpetas se piden al servidor en varios hilos y por adelantado (en cuanto se sabe que existen), pero se PROCESAN una a una en el mismo
    orden de siempre (cada carpeta y después sus subcarpetas): el resultado es idéntico al de recorrer de a una."""
    from concurrent.futures import ThreadPoolExecutor
    idx, lnks = _Index(), []
    seen = set()
    prev = _dirs_previas()                              # cuantas carpetas tuvo el recorrido anterior: da un % aproximado
    n_dirs = 0
    hilos = _hilos_recorrido()
    ex = ThreadPoolExecutor(max_workers=hilos) if hilos > 1 else None
    try:
        for label, base in roots_list(root):
            if not base.exists():
                continue
            idx.bases.append(base)
            pila = [(base, ex.submit(_listar_dir, base) if ex else None)]
            while pila:                                 # mismo orden que os.walk: cada carpeta y despues sus subcarpetas
                dp, fut = pila.pop()
                entradas = fut.result() if fut else _listar_dir(dp)
                if entradas is None:                    # carpeta sin permiso o que desaparecio: se saltea (como os.walk)
                    continue
                idx.add_dir(dp)
                n_dirs += 1
                if n_dirs % 25 == 0:
                    _avance_indice(f"Recorriendo las carpetas: {n_dirs} revisadas" + (f" de unas {prev}" if prev else ""), min(n_dirs, prev - 1) if prev else 0, prev, _TRAMO_CARPETAS)
                subdirs = []
                for e in entradas:
                    full = dp / e.name
                    try:
                        es_dir = e.is_dir()
                    except OSError:
                        es_dir = False
                    if es_dir:
                        if _skip_dir(e.name):
                            continue
                        if _is_symlink(e):
                            lnks.append((full, "symlink"))
                        else:
                            subdirs.append((full, ex.submit(_listar_dir, full) if ex else None))
                        continue
                    fn = e.name
                    if fn.startswith(("~$", ".~lock")):
                        idx.locks.add(_nk(full))
                        continue
                    if fn.startswith(".tmp_"):
                        continue
                    ext = full.suffix.lower()
                    if ext in LINK_EXTS:
                        lnks.append((full, ext[1:]))
                    elif _is_symlink(e):
                        lnks.append((full, "symlink"))
                    elif ext in EXTS and _nk(full) not in seen:
                        seen.add(_nk(full))
                        idx.add_file(full)
                        try:
                            st = e.stat()
                            idx.sigs[_nk(full)] = (st.st_mtime_ns, st.st_size)
                        except OSError:
                            pass                        # se averigua despues, archivo por archivo
                pila.extend(reversed(subdirs))
    finally:
        if ex:
            ex.shutdown(wait=False, cancel_futures=True)
    _guardar_dirs(n_dirs)
    return idx, lnks


def _dirs_previas():
    try:
        return int(json.loads((settings.data_dir / "indice_meta.json").read_text(encoding="utf-8")).get("dirs", 0))
    except Exception:
        return 0


def _guardar_dirs(n):
    try:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        (settings.data_dir / "indice_meta.json").write_text(json.dumps({"dirs": int(n)}), encoding="utf-8")
    except Exception:
        pass


def _locked_in(idx, p):
    """Como is_locked, pero con las marcas de bloqueo que ya vio el recorrido (sin consultar el servidor por cada archivo):
    solo los archivos que tienen marca se comprueban de verdad. Devuelve el estado (dict) o None."""
    if settings.ignore_locks:
        return None
    par = Path(p).parent
    if not (_nk(par / ("~$" + p.name)) in idx.locks or _nk(par / (".~lock." + p.name + "#")) in idx.locks):
        return None
    return estado_bloqueo(p, idx.locks)


def _unique(lst):
    return lst[0] if len(lst) == 1 else None


def _find_dir(idx, raws, lnk_path, rel, maps):
    """Busca una carpeta por: ruta directa, mapeo, ruta relativa, cola de la ruta, nombre unico.
    Devuelve (Path|None, metodo, raw_usado, raiz_perdida, n_candidatos)."""
    cands = []
    for raw in raws:
        cands.append((_native(raw), "directo", raw))
        for src, dst in maps:
            if _nk(raw) == _nk(src) or _nk(raw).startswith(_nk(src) + "/"):
                cands.append((_native(dst + raw[len(src):]), "mapeado", raw))
    if rel:
        cands.append((str(Path(lnk_path).parent / _native(rel)), "relativo", raws[0] if raws else rel))
    for c, how, raw in cands:
        if _isdir(c):
            return idx.dirs.get(_nk(Path(c)), Path(c)), how, raw, "", 1
    for raw in raws[:1]:
        parts = [x for x in raw.replace("/", "\\").split("\\") if x and not x.endswith(":")]
        for k in range(len(parts), 1, -1):
            tail = parts[-k:]
            for base in idx.bases:
                c = base.joinpath(*tail)
                if os.path.isdir(c):
                    lost = raw[: len(raw.rstrip("\\")) - len("\\".join(tail))].rstrip("\\")
                    return idx.dirs.get(_nk(c), c), "sufijo", raw, lost, 1
        if parts:
            c = idx.dnames.get(parts[-1].lower(), [])
            if len(c) == 1:
                return c[0], "nombre", raw, "", 1
            if len(c) > 1:
                return None, "ambiguo", raw, "", len(c)
    return None, "", "", "", 0


def _family_newest(idx, folder, name):
    """Archivo vigente de la misma familia (misma version, mayor revision) en esa carpeta."""
    info = file_info(name)
    if not info:
        return None
    best = None
    for f in idx.by_dir.get(_nk(folder), []):
        fi = file_info(f.name)
        if fi and fi["family"] == info["family"]:
            key = (fi["r"], f.suffix.lower() != ".xls")
            if best is None or key > best[0]:
                best = (key, f)
    return best[1] if best else None


def _resolve_link(idx, lnk_path, kind, maps, info_override=None):
    out = {"lnk": Path(lnk_path), "kind": kind, "is_dir": False, "raw": None, "status": "roto", "method": "",
           "target": None, "lost": "", "note": "", "drive_name": "", "drive_id": ""}
    try:
        if info_override is not None:
            info = info_override
        elif kind == "symlink":
            real = os.path.realpath(lnk_path)
            info = {"raws": [real], "rel": "", "is_dir": os.path.isdir(real)}
        else:
            info = linkmod.read_link(lnk_path)
    except Exception as e:
        out.update(status="ilegible", note=f"no se pudo leer ({type(e).__name__})")
        return out
    if info.get("url") and not info["raws"]:
        sid = re.search(r"/d/([A-Za-z0-9_-]+)", info["url"])
        out.update(status="drive" if "google.com" in info["url"] else "ilegible", raw=info["url"],
                   note=("Google Sheets (id " + sid.group(1)[:12] + "…): todavía no se modifica desde el portal") if sid and "google.com" in info["url"]
                   else "es un enlace web, no un archivo")
        return out
    raws, rel, is_dir = info["raws"], info["rel"], info["is_dir"]
    gtarget = next((r for r in raws if r.lower().endswith(GOOGLE_EXTS)), None)
    if gtarget:                                       # acceso directo a un Google Sheets dentro de Google Drive para escritorio
        out.update(status="drive", raw=gtarget, method="google")
        out["drive_name"] = gtarget.replace("/", "\\").rsplit("\\", 1)[-1]
        try:                                          # si G: esta disponible, el .gsheet trae el id del documento
            j = json.loads(Path(_native(gtarget)).read_text(encoding="utf-8-sig"))
            out["drive_id"] = j.get("doc_id") or ""
        except Exception:
            out["drive_id"] = ""
        out["note"] = ("Google Sheets «" + out["drive_name"] + "»" + (" (id leído)" if out["drive_id"] else " (G: no disponible en esta computadora)")
                       + ": todavía no se modifica desde el portal")
        return out
    out["is_dir"] = is_dir
    if not raws and not rel:
        out.update(status="ilegible", note="no tiene destino que se pueda leer")
        return out
    out["raw"] = raws[0] if raws else rel
    if is_dir:
        d, how, raw, lost, n = _find_dir(idx, raws, lnk_path, rel, maps)
        if d is not None:
            inside = _nk(d) in idx.dirs
            out.update(target=d, method=how, raw=raw, lost=lost,
                       status=("ok" if how in ("directo", "mapeado", "relativo") else "aprox") if inside else "fuera")
        elif how == "ambiguo":
            out.update(status="ambiguo", note=f"hay {n} carpetas con ese nombre")
        else:
            out.update(note="la carpeta no existe")
        return out
    # --- archivo
    cands = []
    for raw in raws:
        cands.append((_native(raw), "directo", raw))
        for src, dst in maps:
            if _nk(raw) == _nk(src) or _nk(raw).startswith(_nk(src) + "/"):
                cands.append((_native(dst + raw[len(src):]), "mapeado", raw))
    if rel:
        cands.append((str(Path(lnk_path).parent / _native(rel)), "relativo", raws[0] if raws else rel))
    hit = None
    for c, how, raw in cands:
        if _exists(c):
            hit = (Path(c), how, raw, "")
            break
    name = (raws[0] if raws else rel).replace("/", "\\").rsplit("\\", 1)[-1]
    if hit is None and raws:
        parts = [x for x in raws[0].replace("/", "\\").split("\\") if x and not x.endswith(":")]
        for k in range(len(parts), 1, -1):
            tail = parts[-k:]
            found = None
            for base in idx.bases:
                if os.path.isfile(base.joinpath(*tail)):
                    found = base.joinpath(*tail)
                    break
            if found:
                hit = (found, "sufijo", raws[0], raws[0][: len(raws[0].rstrip("\\")) - len("\\".join(tail))].rstrip("\\"))
                break
    if hit is not None:
        path, how, raw, lost = hit
        canon = idx.files.get(_nk(path))
        out.update(method=how, raw=raw, lost=lost)
        if canon is not None:
            newest = _family_newest(idx, canon.parent, canon.name)
            if newest is not None and _nk(newest) != _nk(canon):
                out.update(status="desactualizado", target=newest, note=f"apunta a {canon.name}; la vigente es {newest.name}")
            else:
                out.update(status="ok" if how in ("directo", "mapeado", "relativo") else "aprox", target=canon)
            return out
        par = path.parent
        if es_carpeta_obsoleta(par.name) and _nk(par.parent) in idx.dirs:
            newest = _family_newest(idx, par.parent, path.name)
            if newest is not None:
                out.update(status="desactualizado", target=newest, note=f"apunta a OBSOLETO; la vigente es {newest.name}")
                return out
        out.update(status="fuera", target=path, note="existe pero está fuera de las carpetas configuradas")
        return out
    # no existe: buscar la carpeta y la revision vigente, o el nombre en todo el arbol
    d, how, raw, lost, n = _find_dir(idx, [raws[0].rsplit("\\", 1)[0]] if raws else [], lnk_path, "", maps)
    if d is not None:
        d_eff = d.parent if es_carpeta_obsoleta(d.name) else d
        exact = idx.files.get(_nk(d_eff / name))
        newest = exact and _family_newest(idx, d_eff, exact.name) or _family_newest(idx, d_eff, name)
        tgt = newest or exact
        if tgt is not None:
            same = exact is not None and _nk(tgt) == _nk(exact)
            out.update(method=how, lost=lost, target=tgt,
                       status=("ok" if how in ("directo", "mapeado") else "aprox") if same else "desactualizado",
                       note="" if same else f"apunta a {name}, que ya no está; la vigente es {tgt.name}")
            return out
    same = idx.names.get(name.lower(), [])
    if len(same) == 1:
        out.update(status="aprox", method="nombre", target=same[0], note="encontrado solo por el nombre del archivo")
    elif len(same) > 1:
        out.update(status="ambiguo", note=f"hay {len(same)} archivos con ese nombre")
    else:
        out.update(note="el archivo no existe")
    return out


def _hilos_accesos():
    """LINKS_HILOS = accesos directos que se resuelven a la vez (por defecto 8; 1 = de a uno). Cada uno hay que leerlo en Z:, que es red."""
    try:
        return max(1, min(32, int(os.getenv("LINKS_HILOS", "8"))))
    except ValueError:
        return 8


def _resolver_accesos(idx, lnk_files, maps):
    """Resuelve todos los accesos directos (mismo orden que la lista). En paralelo porque casi todo el tiempo es esperar a la red."""
    n = len(lnk_files)
    hilos = _hilos_accesos()
    if n < 40 or hilos == 1:
        out = []
        for i, (p, k) in enumerate(lnk_files):
            if i % 20 == 0:
                _avance_indice("Leyendo los accesos directos", i, n, _TRAMO_ACCESOS)
            out.append(_resolve_link(idx, p, k, maps))
        return out
    from concurrent.futures import ThreadPoolExecutor
    hecho = [0]

    def uno(par):
        r = _resolve_link(idx, par[0], par[1], maps)
        hecho[0] += 1
        if hecho[0] % 20 == 0:
            _avance_indice("Leyendo los accesos directos", hecho[0], n, _TRAMO_ACCESOS)
        return r
    with ThreadPoolExecutor(max_workers=hilos) as ex:
        return list(ex.map(uno, lnk_files))


def discover(root):
    """Recorre todo: archivos de planilla (en la raiz y en carpetas extra) y accesos directos.
    Devuelve {"files": [Path], "links": [dict], "via": {clave_archivo: [dict]}, "index": _Index}."""
    t0 = time.monotonic()
    idx, lnk_files = _walk(root)
    t1 = time.monotonic()
    maps = settings.link_map
    links = _resolver_accesos(idx, lnk_files, maps)
    t2 = time.monotonic()
    bad = [l for l in links if l["status"] == "ilegible" and l["kind"] == "lnk"]
    if bad and os.name == "nt":                     # segundo intento con Windows
        _avance_indice(f"Consultando a Windows {len(bad)} accesos directos que no se pudieron leer", 0, 0, (50, 50))
        got = linkmod.ps_read([l["lnk"] for l in bad])
        for l in bad:
            t = got.get(str(l["lnk"]))
            if t:
                l.update(_resolve_link_from_target(idx, l["lnk"], t, maps))
    via = {}
    for l in links:
        if l["status"] in OK_STATES + ("aprox",) and l["target"] is not None and not l["is_dir"]:
            via.setdefault(_nk(l["target"]), []).append(l)
    drive_dir = {}
    for l in links:
        if l["status"] == "drive":
            drive_dir.setdefault(_nk(Path(l["lnk"]).parent), []).append(l)
    t3 = time.monotonic()
    if t3 - t0 > 2:                                 # aviso en la consola del portal: ayuda a ver donde se va el tiempo
        print(f"[portal] recorrido de carpetas: {t3 - t0:.1f}s en total (carpetas {t1 - t0:.1f}s, accesos directos {t2 - t1:.1f}s, "
              f"lectura con Windows de {len(bad)} ilegibles {t3 - t2:.1f}s; {len(idx.files)} planillas, {len(links)} accesos)", flush=True)
    return {"files": list(idx.files.values()), "links": links, "via": via, "index": idx, "drive_dir": drive_dir}


def _resolve_link_from_target(idx, lnk_path, target, maps):
    """Reusa la resolucion cuando Windows ya nos dio el destino en texto."""
    info = {"raws": [target], "rel": "", "is_dir": _isdir(_native(target))}
    return _resolve_link(idx, lnk_path, "lnk", maps, info_override=info)


def _via_entries(root, d, p):
    out = []
    for l in d["via"].get(_nk(p), []):
        out.append({"lnk": to_rel(root, l["lnk"]), "kind": l["kind"], "status": l["status"], "raw": l["raw"]})
    return out


def _drive_twin(root, d, p):
    """Planilla gemela en Google Sheets: acceso directo a un .gsheet en la misma carpeta del archivo o en la de un
    nivel o dos mas arriba (carpeta del producto)."""
    cur = Path(p).parent
    for _ in range(3):
        hit = d["drive_dir"].get(_nk(cur))
        if hit:
            return [{"lnk": to_rel(root, l["lnk"]), "name": l["drive_name"], "id": l["drive_id"]} for l in hit]
        if _nk(cur) in {_nk(b) for b in d["index"].bases}:
            break
        cur = cur.parent
    return []


# Tramos del 0 a 100 % del índice de planillas: así la barra es una sola, sube de corrido y no vuelve a cero al pasar de una etapa a la otra.
_TRAMO_CARPETAS, _TRAMO_ACCESOS, _TRAMO_LEER = (0, 35), (35, 50), (50, 90)
_TRAMO_GOOGLE_ACCESOS, _TRAMO_GOOGLE_UNIDAD = (90, 93), (93, 100)               # planillas de Google Drive: con acceso directo en Z: y el resto de la unidad


def _avance_indice(etapa, hecho=None, total=None, tramo=None):
    """Informa a la barra de progreso (tarea «indice») si hay una en curso; si no, no hace nada. «tramo» = (desde, hasta) por ciento de la etapa actual."""
    from . import progreso
    if tramo:
        progreso.fase("indice", *tramo)
    progreso.avanzar("indice", hecho, total, etapa)


def scan_full(root):
    """(datos, omitidos, descubrimiento)."""
    gen = _GEN[0]
    _avance_indice("Recorriendo las carpetas y los accesos directos", 0, 0, _TRAMO_CARPETAS)
    d = discover(root)
    ok, skipped, bloqueados = [], [], {}
    for p in sorted(d["files"], key=lambda x: _nk(x)):
        est = _locked_in(d["index"], p)
        if est:                                  # abierta por alguien: se LEE igual (Excel y LibreOffice dejan leer); solo no se puede modificar
            bloqueados[_nk(p)] = motivo_bloqueo(est)
        ok.append(p)
    d["bloqueados"] = bloqueados
    def _avance(i, n, xls=0):
        if xls and i >= n:
            _avance_indice("Convirtiendo %d planillas .xls con LibreOffice" % xls, 0, 0, (99, 99))
        else:
            _avance_indice("Leyendo las planillas que cambiaron", i, n, _TRAMO_LEER)
    data, errors = index_files(ok, d["index"].sigs, _avance)
    for p, why in errors.items():
        skipped.append({"file": to_rel(root, p), "why": why})
    gdata, gskip, d["google"] = indexar_google(root, d)
    skipped.extend(gskip)
    if gen == _GEN[0]:
        _DISC[str(root)] = (time.monotonic(), d)
    res = {p: data[p] for p in ok if p in data}
    res.update(gdata)
    return res, skipped, d


# ---------------------------------------------------------------- planillas de Google Sheets en el índice
# Cada acceso directo de Z: que apunta a un Google Sheets entra al índice como una planilla más, con una ruta «virtual»: la carpeta del acceso
# directo + el nombre del archivo en Drive terminado en .gsheet (p. ej. «…\\RIT4H2MA\\RIT4H2MA_L2V2R1.gsheet»). Así la búsqueda, los códigos,
# el control contra Magnus, Lexa y la simulación de pedidos la ven igual que a un .xlsx de esa carpeta. Esa ruta NO existe en el disco:
# para leer o cambiar la planilla se usa d["google"][clave]["id"]. Si dos accesos directos apuntan a la misma planilla, entra una vez.
GOOGLE_EXT = ".gsheet"


def es_google(p):
    """True si la ruta es una planilla de Google Drive (ruta virtual): una Google Sheets (.gsheet) o una planilla de la carpeta virtual @Drive."""
    return Path(str(p)).suffix.lower() == GOOGLE_EXT or es_de_drive(p)


def google_de(d, p):
    """Datos de la planilla de Google detrás de una ruta virtual (o None): {"id", "url", "nombre", "drive", "lnks": [{"lnk", "raw", "kind"}]}."""
    return (d or {}).get("google", {}).get(_nk(p))


def ruta_google_de_id(root, file_id):
    """Ruta virtual (…\\X.gsheet) de una planilla de Google en el último índice, o None. Sirve para pasar de «google:<id>» (escáner de listas) al índice."""
    _, _, d = _scan_snap(Path(root), settings.scan_ttl or 300)
    for g in (d or {}).get("google", {}).values():
        if g.get("id") == file_id and g.get("ruta"):
            return Path(g["ruta"])
    return None


def _google_escribe():
    from . import google_drive as G
    return G.escritura_habilitada()


def _via_google(g):
    """Accesos directos de una planilla de Google que guardan la ruta de Drive para escritorio (…\\X.gsheet): son los que hay que reapuntar
    si la planilla se renombra. Los que guardan la dirección web o el id siguen andando solos."""
    return [{"lnk": x["lnk"], "kind": "lnk", "status": "ok", "raw": x["raw"]} for x in g.get("lnks", [])
            if x.get("kind") == "lnk" and str(x.get("raw") or "").lower().endswith(GOOGLE_EXT)]


def _google_en_carpetas(root, d, scope):
    """Para aprobar un pedido: vuelve a mirar en Drive las planillas de Google de las carpetas del pedido (si cambiaron, se releen).
    -> ({ruta virtual: celdas}, omitidos)"""
    from . import google_drive as G
    data, omitidos = {}, []
    if not d.get("google") or not settings.google_indice or not G.configurado():
        return data, omitidos
    _load_cache()
    for g in d["google"].values():
        vp = Path(g.get("ruta") or "")
        if not g.get("ruta") or rel_folder(root, vp) not in scope:
            continue
        try:
            m = G.metadatos(g["id"])
            sg = ("google", g["id"], m["modified"])
            _leer_google(G, vp, g["id"], sg, g.get("subida") or None, data,
                         lambda lugar, why: omitidos.append({"file": to_rel(root, lugar), "why": "Google Sheets: " + why}))
        except Exception as e:
            omitidos.append({"file": to_rel(root, vp), "why": f"Google Sheets: no se pudo volver a leer ({str(e)[:140]})"})
    return data, omitidos


def indexar_google(root, d, avance=True):
    """-> ({ruta virtual: celdas}, omitidos, {clave: datos}). Sin credenciales de Google (o con GOOGLE_INDICE=0) no hace nada.
    Lee solo las planillas que cambiaron en Drive desde la última vez (firma = fecha de modificación de Drive). SOLO LECTURA."""
    from . import google_drive as G
    enlaces = sorted((l for l in d.get("links", []) if l.get("status") == "drive"), key=lambda l: _nk(l["lnk"]))
    if not settings.google_indice or not G.configurado() or not (enlaces or settings.google_drive_completo):
        return {}, [], {}
    _load_cache()
    root = Path(root)
    _GOOGLE_LEIDAS[0] = 0
    omitidos, info, por_id, res = [], {}, {}, {}
    try:
        ar = G.arbol()
    except Exception as e:                       # sin el mapa igual se intenta uno por uno (más lento)
        ar = None
        print(f"[portal] Google: no se pudo leer el mapa de la unidad ({str(e)[:160]}); se resuelve acceso por acceso", flush=True)

    def _omitir(lugar, why):
        try:
            omitidos.append({"file": to_rel(root, lugar), "why": "Google Sheets: " + why})
        except ValueError:
            pass
    n = len(enlaces)
    for k, l in enumerate(enlaces):
        if avance:
            _avance_indice(_etapa_google("Google Sheets con acceso directo en Z:", k, n), k, n, _TRAMO_GOOGLE_ACCESOS)
        lnk = Path(l["lnk"])
        dato = l.get("drive_id") or l.get("raw") or ""
        if str(dato).lower().endswith((".gdoc", ".gslides")):
            continue                             # documentos y presentaciones: tampoco se indexan los locales
        try:
            fid = G.resolver_rapido(dato, ar)
        except Exception as e:
            fid, err = "", str(e)[:160]
        else:
            err = "no se pudo saber a qué archivo de Google apunta el acceso directo"
        roto = ""
        if not fid and ar:                       # la carpeta de Drive cambió de nombre o de lugar: se busca la planilla por su nombre en toda la unidad
            buscado = _nombre_destino(l, lnk)
            cands = [i for i in G.hojas_llamadas(buscado, ar) if not any(_skip_dir(x) for x in G.partes_en_drive(i, ar)[:-1])]
            if len(cands) == 1:
                fid, roto = cands[0], f"el acceso directo apunta a una ruta de Drive que ya no existe; se usó «{buscado}», que está en «{G.ruta_en_drive(cands[0], ar)}»"
            elif len(cands) > 1:
                err = f"el acceso directo está roto y en Drive hay {len(cands)} planillas llamadas «{buscado}»: no se sabe cuál es (repará el acceso directo)"
            else:
                err = f"el acceso directo está roto: «{buscado}» no está en Drive con ese nombre (¿la renombraron o la borraron?)"
        if not fid:
            if settings.google_drive_completo and ar:
                continue                         # se revisa la unidad entera: si la planilla existe con otro nombre, ya está en el índice (@Drive); no es algo «sin leer»
            _omitir(lnk.parent / (l.get("drive_name") or lnk.name), err)
            continue
        if fid in por_id:                        # otro acceso directo a la misma planilla: se anota y no se lee dos veces
            por_id[fid]["lnks"].append({"lnk": str(lnk), "raw": str(l.get("raw") or ""), "kind": l.get("kind", "lnk")})
            continue
        meta = (ar or {}).get("items", {}).get(fid)
        try:
            if meta is None:
                m = G.metadatos(fid)
                meta = {"name": m["name"], "mime": m["mime"], "modified": m["modified"]}
        except Exception as e:
            _omitir(lnk.parent / (l.get("drive_name") or lnk.name), str(e)[:160])
            continue
        if meta["mime"] and meta["mime"] != G.MIME_HOJA:
            continue
        nombre = re.sub(r"\.gsheet$", "", l.get("drive_name") or meta["name"] or fid, flags=re.I).strip() + GOOGLE_EXT
        vp = lnk.parent / nombre
        dato_g = {"ruta": str(vp), "id": fid, "url": G.url_de(fid), "nombre": meta["name"] or nombre[:-len(GOOGLE_EXT)], "lnks": [{"lnk": str(lnk), "raw": str(l.get("raw") or ""), "kind": l.get("kind", "lnk")}],
                  "drive": G.ruta_en_drive(fid, ar) if ar else ""}
        if roto:
            dato_g["acceso_roto"] = roto
        por_id[fid] = dato_g
        info[_nk(vp)] = dato_g
        sg = ("google", fid, meta["modified"])
        _leer_google(G, vp, fid, sg, None, res, _omitir)
        _avance_google(k + 1, n, "accesos directos a Google Sheets")
    if ar and settings.google_drive_completo:      # el resto de la unidad: planillas sin acceso directo en Z:, en la carpeta virtual @Drive
        sub = [(i, it) for i, it in ar["items"].items() if i not in por_id and (it["mime"] == G.MIME_HOJA or it["mime"] in G.SUBIDAS)]
        for k, (fid, it) in enumerate(sorted(sub, key=lambda x: (G.ruta_en_drive(x[0], ar).lower(), x[0]))):
            if avance:
                _avance_indice(_etapa_google("planillas solo en Google Drive", k, len(sub)), k, len(sub), _TRAMO_GOOGLE_UNIDAD)
            partes = G.partes_en_drive(fid, ar)
            ruta_d = "/".join(partes)
            if not partes or any(_skip_dir(x) for x in partes[:-1]):
                continue                         # carpetas obsoletas: igual que en Z:, no entran al índice
            subida = G.SUBIDAS.get(it["mime"])
            nombre = partes[-1]
            if subida:
                nombre = nombre if nombre.lower().endswith(subida) else nombre + subida
            else:
                nombre = re.sub(r"\.gsheet$", "", nombre, flags=re.I) + GOOGLE_EXT
            vp, n_igual = ruta_virtual(partes[:-1] + [nombre]), 2
            while _nk(vp) in info:               # Drive admite dos planillas con el mismo nombre en una carpeta: la segunda entra como «… (2)» (igual que en la limpieza)
                vp = ruta_virtual(partes[:-1] + [f"{Path(nombre).stem} ({n_igual}){Path(nombre).suffix}"])
                n_igual += 1
            dato_g = {"ruta": str(vp), "id": fid, "url": G.url_de(fid) if not subida else f"https://drive.google.com/file/d/{fid}/view",
                      "nombre": it["name"], "lnks": [], "drive": ruta_d, "subida": subida or ""}
            por_id[fid] = dato_g
            info[_nk(vp)] = dato_g
            _leer_google(G, vp, fid, ("google", fid, it["modified"]), subida, res, _omitir)
            _avance_google(k + 1, len(sub), "planillas de la unidad de Drive")
    with _IDX_LOCK:
        save_cache()
    return res, omitidos, info


_GOOGLE_LEIDAS = [0]


def _etapa_google(que, hecho, total):
    """Texto de la tarea «Índice» mientras se revisa Google Drive: cuántas se leyeron de nuevo (las demás salen de lo ya guardado)."""
    leidas = _GOOGLE_LEIDAS[0]
    return f"Revisando {que}" + (f" · {leidas} leídas de nuevo desde Drive (unas 55 por minuto, por el límite de Google)" if leidas else "")


def _avance_google(hecho, total, que):
    """Cada 20 planillas: guarda en disco lo leído (un corte no pierde lo hecho) y deja el avance en la consola del portal."""
    if hecho % 20 == 0 or hecho == total:
        with _IDX_LOCK:
            save_cache()
        if _GOOGLE_LEIDAS[0]:
            print(f"[portal] Google: {hecho} de {total} {que} revisadas ({_GOOGLE_LEIDAS[0]} leídas de nuevo desde Drive)", flush=True)


def _nombre_destino(l, lnk):
    """Nombre de la planilla de Google a la que apunta un acceso directo: el del destino guardado (…\\X.gsheet) o, si no, el del propio acceso."""
    raw = str(l.get("raw") or "").replace("/", "\\")
    if raw.lower().endswith(GOOGLE_EXT):
        return raw.rsplit("\\", 1)[-1][:-len(GOOGLE_EXT)]
    n = l.get("drive_name") or lnk.name
    return re.sub(r"\.gsheet.*$", "", n, flags=re.I).strip()


def _leer_google(G, vp, fid, sg, subida, res, _omitir):
    """Celdas de una planilla de Google (Sheets por la API; subida = .xlsx/.ods/.xls: se baja a una carpeta temporal y se lee como un archivo local),
    con caché por fecha de modificación en Drive."""
    global _DIRTY
    hit = _CACHE.get(str(vp))
    if hit and tuple(hit[0]) == sg:
        res[vp] = hit[1]
        return
    bad = _FAILED.get(str(vp))
    if bad and tuple(bad[0]) == sg:
        _omitir(vp, bad[1])
        return
    try:
        if subida:
            tmp = Path(tempfile.mkdtemp(prefix="drive_"))
            try:
                local = Path(G.bajar(fid, tmp / ("planilla" + subida)))
                if subida == ".xls":
                    local = convert_to_xlsx([local], tmp / "conv")[local]
                cells = _read_xlsx_cells(local) if local.suffix.lower() in XLSX_EXTS else odsmod.OdsDoc(local).cells()
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        else:
            cells = G.celdas(fid)
        _CACHE[str(vp)] = (sg, cells); res[vp] = cells; _DIRTY = True
        _FAILED.pop(str(vp), None)
        _GOOGLE_LEIDAS[0] += 1
    except Exception as e:
        why = f"no se pudo leer ({type(e).__name__}: {str(e)[:120]})"
        transitorio = "429" in str(e) or (isinstance(e, RuntimeError) and subida == ".xls")   # cupo de Google o falta LibreOffice: se reintenta la próxima vez
        if not transitorio:
            _FAILED[str(vp)] = (sg, why)
        _omitir(vp, why)


def _snap_archivo():
    return settings.data_dir / "indice_recorrido.json"


def _guardar_recorrido(root, data, skipped, d):
    """Deja el recorrido como el ultimo conocido (en memoria y en disco). En disco va lo justo para responder consultas de lectura despues de reiniciar
    el portal: la lista de planillas, lo omitido y los accesos directos que apuntan a cada una (las celdas ya estan en indice_celdas.json)."""
    key = str(root)
    ahora = time.monotonic()
    _SNAP[key] = (ahora, data, skipped, d)
    _SNAP_VIEJO[key] = (ahora, data, skipped, d)
    _SNAP_EPOCH[key] = time.time()
    try:
        doc = {"version": 1, "raiz": key, "epoch": _SNAP_EPOCH[key], "archivos": [str(p) for p in data], "omitidos": skipped,
               "via": {k: [{"lnk": str(l["lnk"]), "kind": l["kind"], "status": l["status"], "raw": l["raw"]} for l in v] for k, v in d["via"].items()},
               "drive_dir": {k: [{"lnk": str(l["lnk"]), "drive_name": l.get("drive_name"), "drive_id": l.get("drive_id")} for l in v]
                             for k, v in d["drive_dir"].items()},
               "bases": [str(b) for b in d["index"].bases], "google": d.get("google", {}), "bloqueados": d.get("bloqueados", {})}
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = _snap_archivo().with_suffix(".json.tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, default=str), encoding="utf-8")
        os.replace(tmp, _snap_archivo())
    except Exception as e:                      # es solo una ayuda para arrancar rapido: si no se puede guardar, todo sigue andando
        print(f"[portal] no se pudo guardar el ultimo recorrido de carpetas: {e!r}", flush=True)


def _snapshot_de_disco(root):
    """El ultimo recorrido guardado por una corrida anterior del portal, con la forma de _SNAP: (momento, datos, omitidos, descubrimiento) o None.
    Sirve solo para consultas de lectura (buscar, ver que se cambiaria): las celdas salen del indice en disco y los archivos que ya no tienen
    celdas guardadas se dejan afuera. Se guarda en memoria como _SNAP_VIEJO para no releer el archivo."""
    key = str(root)
    try:
        doc = json.loads(_snap_archivo().read_text(encoding="utf-8"))
        if doc.get("version") != 1 or doc.get("raiz") != key:
            return None
        _load_cache()
        data = {}
        for p in doc["archivos"]:
            hit = _CACHE.get(p)
            if hit is not None:
                data[Path(p)] = hit[1]
        if not data:
            return None
        idx = _Index()
        idx.bases = [Path(b) for b in doc.get("bases", [])]
        via = {k: [{"lnk": Path(l["lnk"]), "kind": l["kind"], "status": l["status"], "raw": l["raw"]} for l in v] for k, v in doc.get("via", {}).items()}
        drive_dir = {k: [{"lnk": Path(l["lnk"]), "drive_name": l.get("drive_name"), "drive_id": l.get("drive_id")} for l in v]
                     for k, v in doc.get("drive_dir", {}).items()}
        d = {"files": list(data), "links": [], "via": via, "index": idx, "drive_dir": drive_dir, "desde_disco": True, "google": doc.get("google", {}),
             "bloqueados": doc.get("bloqueados", {})}
        _SNAP_EPOCH.setdefault(key, float(doc.get("epoch") or 0))
        hit = (time.monotonic() - max(0.0, time.time() - _SNAP_EPOCH[key]), data, doc.get("omitidos", []), d)
        _SNAP_VIEJO[key] = hit
        return hit
    except Exception:
        return None


def info_recorrido(root):
    """{"edad": segundos desde que se armo el recorrido que usan las consultas de lectura (None si todavia no hay), "actualizando": bool}."""
    key = str(root)
    ep = _SNAP_EPOCH.get(key)
    ocupado = not _REFRESH_BUSY.acquire(blocking=False)
    if not ocupado:
        _REFRESH_BUSY.release()
    return {"edad": None if not ep else max(0, int(time.time() - ep)), "actualizando": bool(_REFRESCANDO[0] or ocupado)}


def _scan_snap(root, ttl=0):
    """(datos, omitidos, descubrimiento). Con ttl > 0 reusa el resultado de hace poco (ver scan)."""
    key = str(root)
    if ttl:
        hit = _SNAP.get(key)
        if hit and (time.monotonic() - hit[0] < ttl or _REFRESCANDO[0]):
            # con la actualización en segundo plano en marcha se usa el último recorrido aunque ya haya vencido: es lo que existe para que
            # las búsquedas no esperen minutos (la actualización lo renueva sola cuando termina)
            return hit[1], hit[2], hit[3]
        if settings.scan_stale:
            # «usar lo último que se sabe»: recorrer Z: por la VPN lleva minutos y antes cada consulta que llegaba con el recorrido vencido (más de SCAN_TTL)
            # esperaba un recorrido completo. Ahora se responde al instante con el último recorrido (de este arranque, de uno anterior en disco o el que un cambio
            # dejó atrás) y se rehace por detrás. Nada se modifica con datos viejos: al aprobar un pedido se vuelven a leer las carpetas del pedido.
            viejo = hit or _SNAP_VIEJO.get(key) or _snapshot_de_disco(root)
            if viejo:
                refresh_async(root, forzar=True)
                return viejo[1], viejo[2], viejo[3]
    t_espera = time.monotonic()
    with _SNAP_LOCK:
        espera = time.monotonic() - t_espera
        if ttl:                                         # otro hilo pudo haberlo calculado mientras esperabamos
            hit = _SNAP.get(key)
            if hit and time.monotonic() - hit[0] < ttl:
                if espera > 2:
                    print(f"[portal] busqueda: espero {espera:.1f}s a que otro termine de armar el indice (y lo reuso)", flush=True)
                return hit[1], hit[2], hit[3]
        gen = _GEN[0]
        t_arma = time.monotonic()
        data, skipped, d = _scan_con_barra(root, "Armando el índice de planillas para la búsqueda")
        if espera > 2 or time.monotonic() - t_arma > 2:
            print(f"[portal] busqueda: espero {espera:.1f}s, recorrer y leer las planillas {time.monotonic() - t_arma:.1f}s ({len(data)} planillas)", flush=True)
        if ttl and gen == _GEN[0]:                      # si mientras tanto se modifico algo, no guardar un resultado viejo
            _guardar_recorrido(root, data, skipped, d)
    return data, skipped, d


def scan(root, ttl=0):
    """Todos los archivos soportados con su contenido: (archivos, omitidos).
    Con ttl > 0 (segundos) reusa el resultado de hace poco: sirve para consultas de lectura (buscar, catalogo)
    y evita volver a recorrer el servidor en cada pedido. Todo lo que modifica archivos lo descarta.
    Quien llame con ttl no debe modificar lo devuelto."""
    data, skipped, _ = _scan_snap(root, ttl)
    return data, skipped


def _scan_con_barra(root, titulo):
    """scan_full con la tarjeta de progreso «indice»: si ya hay una en curso (la del arranque) la usa; si no, la crea y la cierra."""
    from . import progreso
    propia = not progreso.en_curso("indice")
    t0 = time.monotonic()
    if propia:
        progreso.iniciar("indice", titulo, etapa="Recorriendo las carpetas y los accesos directos")
    try:
        r = scan_full(root)
    except BaseException as e:
        if propia:
            progreso.fallar("indice", type(e).__name__)
        raise
    if propia:
        if time.monotonic() - t0 < 3:                   # fue instantáneo (todo estaba al día): no se muestra
            progreso.descartar("indice")
        else:
            progreso.terminar("indice", f"{len(r[0])} planillas")
    return r


def refresh_scan(root):
    """Vuelve a recorrer las carpetas y deja el resultado listo para las busquedas (lo usa la actualizacion en
    segundo plano: asi quien busca no tiene que esperar el recorrido). Devuelve la cantidad de planillas."""
    key = str(root)
    with _SNAP_LOCK:
        gen = _GEN[0]
        _REFRESCANDO[0] = True
        try:
            data, skipped, d = _scan_con_barra(root, "Actualizando el índice de planillas")
        finally:
            _REFRESCANDO[0] = False
        if gen == _GEN[0]:
            _guardar_recorrido(root, data, skipped, d)
    return len(data)


_REFRESH_BUSY = threading.Lock()


def refresh_async(root, forzar=False):
    """Despues de un cambio de archivos, vuelve a armar el recorrido en segundo plano para que la proxima busqueda o
    pedido no tenga que esperarlo. Solo con SCAN_REFRESH activo (en las pruebas queda apagado) o con forzar=True (lo pide una consulta que
    recibio un recorrido viejo). Si ya hay una actualizacion en marcha no empieza otra."""
    if not (forzar or settings.scan_refresh) or not _REFRESH_BUSY.acquire(blocking=False):
        return False

    def _run():
        try:
            refresh_scan(root)
        except Exception as e:
            print(f"[portal] no se pudo actualizar el indice despues del cambio: {e!r}", flush=True)
        finally:
            _REFRESH_BUSY.release()
    threading.Thread(target=_run, daemon=True, name="indice-tras-cambio").start()
    return True


def _build_sim(root, code, data, skipped, d):
    folders = {}
    for p, cells in data.items():
        if code not in _blob(p, cells):
            continue
        hits = [[s, c] for s, c, t in cells if t.upper() == code]
        if hits:
            e = {"file": to_rel(root, p), "cells": hits}
            if (d or {}).get("bloqueados", {}).get(_nk(p)):
                e["abierto"] = d["bloqueados"][_nk(p)]       # se ve en la simulación; al aprobar se vuelve a mirar y, si sigue abierta, queda pendiente
            v = _via_entries(root, d, p)
            if v:
                e["via"] = v
            gs = google_de(d, p)
            if gs:
                e["google"] = {"id": gs["id"], "url": gs["url"], "nombre": gs["nombre"], "drive": gs.get("drive", ""), "subida": gs.get("subida", "")}
                gv = [dict(v, lnk=to_rel(root, v["lnk"])) for v in _via_google(gs)]
                if gv:
                    e["via"] = gv                 # accesos directos a reapuntar si la planilla cambia de nombre (revisión)
            elif not d.get("google"):            # con Google conectado la gemela ya está en el índice como planilla propia
                g = _drive_twin(root, d, p)
                if g:
                    e["drive"] = g
            folders.setdefault(rel_folder(root, p), []).append(e)
    folders = {k: sorted(v, key=lambda x: x["file"]) for k, v in sorted(folders.items())}
    return {"code": code, "folders": folders,
            "total_cells": sum(len(f["cells"]) for fs in folders.values() for f in fs),
            "total_files": sum(len(fs) for fs in folders.values()), "skipped": skipped,
            "links_total": sum(len(f.get("via", [])) for fs in folders.values() for f in fs),
            "drive_files": sum(1 for fs in folders.values() for f in fs if f.get("drive")),
            "google_files": sum(1 for fs in folders.values() for f in fs if f.get("google")),
            "abiertos": sum(1 for fs in folders.values() for f in fs if f.get("abierto")),
            "google_escribir": _google_escribe()}


def simulate(root, code, ttl=0):
    """Que pasaria con 'code': carpetas -> archivos -> celdas. No modifica nada.
    Cada archivo trae 'via': los accesos directos que apuntan a el.
    ttl > 0: usa el recorrido reciente (para mostrar y guardar el pedido; al aprobar se vuelve a revisar)."""
    root, code = Path(root), norm(code)
    data, skipped, d = _scan_snap(root, ttl)
    return _build_sim(root, code, data, skipped, d)


def simulate_scope(root, code, folders, ttl=0):
    """Como simulate, pero vuelve a leer del servidor solo las carpetas indicadas (las del pedido): es lo que se usa
    al aprobar. Los archivos de esas carpetas se revisan en el momento (si cambiaron, se releen); los accesos
    directos que apuntan a ellos salen del recorrido reciente (o de uno completo si no hay)."""
    root, code = Path(root), norm(code)
    _, prev_skipped, d = _scan_snap(root, ttl)
    scope = set(folders)
    # las planillas que no se pudieron leer FUERA de las carpetas del pedido siguen contando (podrian tener el codigo):
    # con eso el pedido queda «parcial» igual que antes. Las de adentro se revisan de nuevo abajo.
    skipped = [x for x in prev_skipped if (x["file"].rsplit("/", 1)[0] if "/" in x["file"] else ".") not in scope]
    files, sigs, locks = [], {}, set()
    for rel in folders:
        dp = from_rel(root, rel)
        try:
            with os.scandir(dp) as it:
                entradas = sorted(it, key=lambda e: e.name)
        except OSError:
            continue
        for e in entradas:
            full = dp / e.name
            if e.name.startswith(("~$", ".~lock")):
                locks.add(_nk(full))
                continue
            if e.name.startswith(".tmp_") or full.suffix.lower() not in EXTS:
                continue
            try:
                if e.is_dir() or e.is_symlink():
                    continue
                st = e.stat()
                sigs[_nk(full)] = (st.st_mtime_ns, st.st_size)
            except OSError:
                pass
            files.append(full)
    idx = _Index()
    idx.locks = locks
    ok = []
    for p in files:
        est = _locked_in(idx, p)
        if est:
            skipped.append({"file": to_rel(root, p), "why": motivo_bloqueo(est)})
        else:
            ok.append(p)
    data, errors = index_files(ok, sigs)
    for p, why in errors.items():
        skipped.append({"file": to_rel(root, p), "why": why})
    res = {p: data[p] for p in ok if p in data}
    gdata, gskip = _google_en_carpetas(root, d, scope)
    res.update(gdata)
    skipped.extend(gskip)
    return _build_sim(root, code, res, skipped, d)


def search_text(root, text, limit=200):
    """Busca texto dentro de cualquier celda (codigos o descripciones)."""
    return search_full(root, text, limit)["items"]


def explain_skipped(skipped, soffice=None):
    """Texto claro de por que hay archivos que no se pudieron leer (para avisar en vez de callar)."""
    if not skipped:
        return ""
    xls = [x for x in skipped if x["file"].lower().endswith(".xls")]
    por = {}
    for x in skipped:
        por[x["why"]] = por.get(x["why"], 0) + 1
    partes = [f"{n} ({w})" for w, n in sorted(por.items(), key=lambda kv: -kv[1])]
    t = f"{len(skipped)} planillas NO se pudieron leer y podrían contener el código: " + "; ".join(partes) + "."
    if xls and not (soffice if soffice is not None else find_soffice()):
        t += " Hay archivos .xls y falta instalar LibreOffice en esta computadora (libreoffice.org): sin él no se pueden leer ni cambiar."
    return t


def _acceso_rapido(root, d, p):
    """Para los botones de la búsqueda: dónde está el archivo de verdad. Local: su ruta completa (para pegar en el Explorador) y su carpeta.
    Google: la dirección web de la planilla y, si tiene, el acceso directo de Z: que la abre."""
    g = google_de(d, p) if es_google(p) else None
    if g:
        lnk = next((x["lnk"] for x in g.get("lnks", []) if x.get("lnk")), "")
        return {"tipo": "google", "url": g.get("url", ""), "ruta": g.get("url", ""), "acceso": str(lnk),
                "drive": (f"{settings.google_unidad}/{g['drive']}" if g.get("drive") else "")}
    return {"tipo": "local", "ruta": str(p), "carpeta": str(Path(p).parent)}


def search_full(root, text, limit=200):
    root, q = Path(root), text.strip().upper()
    data, skipped = scan(root, settings.scan_ttl)
    d = _scan_snap(root, settings.scan_ttl or 300)[2] if any(es_google(p) for p in data) else None
    out = []
    for p, cells in data.items():
        if q not in _blob(p, cells):
            continue
        hits = [(s, c, t) for s, c, t in cells if q in t.upper()]
        if hits:
            out.append({"file": to_rel(root, p), "folder": rel_folder(root, p), **_acceso_rapido(root, d, p),
                        "hits": [{"sheet": s, "cell": c, "text": t[:120]} for s, c, t in hits[:5]], "count": len(hits)})
        if len(out) >= limit:
            break
    return {"items": out, "skipped": skipped, "skipped_note": explain_skipped(skipped)}


MAX_DESCARGA_BUSQUEDA = 60 * 1024 * 1024


def archivo_de_busqueda(root, rel):
    """Para el botón «Abrir» de la búsqueda. Google: {"url"}. Local: una copia del archivo ({"name", "base64"}) para abrirla desde el navegador;
    solo archivos de planilla dentro de las carpetas del portal. SOLO LECTURA."""
    import base64
    if not rel or "\x00" in rel:
        raise ValueError("Falta elegir el archivo.")
    root = Path(root)
    p = from_rel(root, rel)
    if es_google(p):
        _, _, d = _scan_snap(root, settings.scan_ttl or 300)
        g = google_de(d, p)
        if not g:
            raise LookupError("Esa planilla de Google ya no está en el índice: buscá de nuevo.")
        return {"name": Path(p).name, "url": g.get("url", "")}
    real = Path(os.path.realpath(p))
    bases = [Path(os.path.realpath(b)) for _l, b in roots_list(root)]
    if not any(b in real.parents for b in bases):
        raise ValueError("Ese archivo está fuera de las carpetas del portal.")
    if real.suffix.lower() not in EXTS:
        raise ValueError("Solo se pueden abrir planillas desde acá.")
    if not real.is_file():
        raise LookupError("El archivo ya no está: buscá de nuevo.")
    tam = real.stat().st_size
    if tam > MAX_DESCARGA_BUSQUEDA:
        raise ValueError(f"El archivo es muy grande para abrirlo desde acá ({tam // (1024 * 1024)} MB): usá «Copiar ruta» y abrilo desde el Explorador.")
    return {"name": real.name, "base64": base64.b64encode(real.read_bytes()).decode("ascii"), "ruta": str(p)}


def _split_coord(coord):
    m = re.fullmatch(r"([A-Z]+)(\d+)", coord)
    n = 0
    for ch in m.group(1):
        n = n * 26 + ord(ch) - 64
    return n, int(m.group(2))


def _col_letter(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


_HEAD_CODE = re.compile(r"(?i)^\s*(c[oó]d(igo|\.)?(\s+(magnus|art[ií]culo|producto|material))?|codigoarticulo|c[oó]digo\s+\w+)\s*$")
_HEAD_DESC = re.compile(r"(?i)^\s*(detalle|descripci[oó]n|denominaci[oó]n)\s*$")
_HEAD_REF = re.compile(r"(?i)^\s*(referencias?|ref\.?|posici[oó]n|designaci[oó]n)\s*$")
# lo que parece codigo pero no lo es cuando no esta en una columna de codigos: etiquetas de version (L1V1R0, PDS_V2R1)
# y referencias de circuito (K1, X2, TR1, SW1)
_NOT_CODE = re.compile(r"^(?:[LD]\d+V\d+R\d+|[A-Z_]*V\d+R\d+|[A-Z]{1,9}\d{1,2})$", re.I)
_CODE_SHAPE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.\-_]*")
_CODE_COL_SHAPE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.\-_/]*")


def _code_columns(cells):
    """({(hoja, columna): fila_del_encabezado} de codigos, {(hoja, columna)} de referencias, {hoja: columna} de descripcion).
    Los encabezados se buscan en las primeras filas."""
    cod, ref, desc = {}, set(), {}
    for s_, c_, t in cells:
        if len(t) > 40:
            continue
        m = re.fullmatch(r"([A-Z]+)(\d+)", c_)
        if not m or int(m.group(2)) > 25:
            continue
        if _HEAD_CODE.match(t):
            cod.setdefault((s_, m.group(1)), int(m.group(2)))
        elif _HEAD_REF.match(t):
            ref.add((s_, m.group(1)))
        elif _HEAD_DESC.match(t):
            desc.setdefault(s_, m.group(1))
    return cod, ref, desc


def code_usage(root):
    """{codigo: {cells, folders, desc}} para las celdas que parecen codigos. La descripcion es el texto
    de la celda de la derecha (o de la siguiente con texto no numerico) en la misma fila.
    Una celda debajo de un encabezado de codigo («Código», «Código Magnus»…) es un codigo. Fuera de esas columnas
    solo cuenta si tiene forma de codigo y no es una etiqueta de version ni una referencia de circuito (K1, X2, L1V1R0)."""
    root = Path(root)
    data, _ = scan(root, settings.scan_ttl)
    use = {}
    for p, cells in data.items():
        fol = rel_folder(root, p)
        grid = {(s, c): t for s, c, t in cells}
        cod, ref, dcol = _code_columns(cells)
        for s_, c_, t in cells:
            col_l = re.match(r"[A-Z]+", c_).group(0)
            row_n = int(c_[len(col_l):])
            if (s_, col_l) in ref:
                continue
            en_col = (s_, col_l) in cod and row_n > cod[(s_, col_l)]
            if en_col:
                if " " in t or len(t) > 30 or not _CODE_COL_SHAPE.fullmatch(t) or t.replace(".", "").replace(",", "").isdigit():
                    continue
            elif " " in t or len(t) > 30 or not re.search(r"\d", t) or not re.search(r"[A-Za-z]", t) \
                    or not _CODE_SHAPE.fullmatch(t) or _NOT_CODE.fullmatch(t):
                continue
            e = use.setdefault(t.upper(), {"cells": 0, "folders": set(), "desc": ""})
            e["cells"] += 1; e["folders"].add(fol)
            if not e["desc"] and en_col and s_ in dcol:         # la columna «Detalle»/«Descripción» de esa hoja
                d_ = grid.get((s_, f"{dcol[s_]}{row_n}"))
                if d_ and re.search(r"[A-Za-z]{3}", d_):
                    e["desc"] = d_[:120]
            if not e["desc"]:
                col, row = _split_coord(c_)
                for k in (1, 2):
                    nxt = grid.get((s_, f"{_col_letter(col + k)}{row}"))
                    if nxt and re.search(r"[A-Za-z]{3}", nxt) and not nxt.replace(".", "").isdigit():
                        e["desc"] = nxt[:120]; break
    return {k: {"cells": v["cells"], "folders": len(v["folders"]), "desc": v["desc"]} for k, v in use.items()}


# ---------------------------------------------------------------- cambios
def _verificar_guardado(path, doc, tmp):
    """Antes de reemplazar una planilla por la version nueva (tmp) se comprueba que no se pierda nada y que el archivo no este roto."""
    try:
        if getattr(doc, "kind", "") == "xlsx" and Path(path).suffix.lower() in XLSX_EXTS:
            check_no_loss(path, tmp)
            if getattr(doc, "descartado", None) and not settings.allow_content_loss:
                raise ValueError("no se modificó porque se perdería contenido que el portal no sabe conservar: "
                                 + ", ".join(doc.descartado) + ". Cambialo a mano en esa planilla.")
        elif getattr(doc, "kind", "") == "ods":
            odsmod.verificar(tmp, hojas_minimas=len(doc.sheets))      # nunca reemplazar una planilla por un archivo roto
    except Exception:
        Path(tmp).unlink(missing_ok=True)
        raise


@_writes
def save_in_place(path, doc, entry):
    """Guarda el archivo modificado CON EL MISMO NOMBRE: no cambia ni la version ni la revision y no se mueve nada a OBSOLETO (es lo que corresponde a las
    sugerencias de codigos: son una anotacion, no un cambio de ingenieria). El respaldo del original lo hace quien llama. La hoja «Control de cambios»
    deja anotado igual que cambio, con la revision que el archivo ya tenia."""
    path = Path(path)
    if doc.out_ext.lower() != path.suffix.lower():
        raise ValueError(f"es un archivo {path.suffix}: para no cambiarle la revisión no se modifica. Pasalo a .xlsx a mano y reintentá")
    info = file_info(path.name)
    doc.write_control(dict(entry, rev=info["tag"] if info else "—"))
    tmp = path.parent / (".tmp_" + path.name)
    doc.save(tmp)
    _verificar_guardado(path, doc, tmp)
    try:
        os.replace(tmp, path)
    except Exception:
        Path(tmp).unlink(missing_ok=True)
        raise
    if getattr(doc, "_tmpdir", None):
        shutil.rmtree(doc._tmpdir, ignore_errors=True)
    return {"orig": str(path), "new": str(path), "obsoleto": None, "obs_overwrote": False}


@_writes
def revise_and_save(path, doc, mode, entry, today=None):
    """Guarda el archivo modificado con el nombre nuevo.
    rev: el original va a OBSOLETO (pisa si ya hay uno igual). ver: el original sigue vigente."""
    path = Path(path)
    folder = path.parent
    ext_changed = doc.out_ext.lower() != path.suffix.lower()
    newname = bump_name(path.name, mode, today, new_ext=doc.out_ext if ext_changed else None)
    newpath = folder / newname
    if mode == "ver" and newname == path.name:
        raise ValueError("el nombre no tiene versión (L#V#R#): no se puede crear una versión nueva")
    if newpath.exists() and newpath != path:
        raise ValueError(f"ya existe {newname}")
    info = file_info(newname)
    doc.write_control(dict(entry, rev=info["tag"] if info else "—"))
    tmp = folder / (".tmp_" + newname)
    doc.save(tmp)
    _verificar_guardado(path, doc, tmp)
    obs_path, obs_prev, moved = None, False, False
    try:
        if mode == "rev":
            (folder / OBS).mkdir(exist_ok=True)
            obs_path = folder / OBS / path.name
            obs_prev = obs_path.exists()
            os.replace(path, obs_path)
            moved = True
        os.replace(tmp, newpath)
    except Exception:
        if moved and not path.exists():       # deshacer el movimiento a OBSOLETO si fallo el segundo paso
            try:
                os.replace(obs_path, path)
            except Exception:
                pass
        if tmp.exists():
            tmp.unlink()
        raise
    if getattr(doc, "_tmpdir", None):
        shutil.rmtree(doc._tmpdir, ignore_errors=True)
    return {"orig": str(path), "new": str(newpath), "obsoleto": str(obs_path) if obs_path else None, "obs_overwrote": obs_prev}


def backup_file(root, path, backup_dir):
    rel = to_rel(root, path).replace("@", "_extra_", 1)
    dest = Path(backup_dir) / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, dest)
    return str(dest)


@_writes
def restore(item, backup_orig, backup_obs_prev=None):
    """Deshace un archivo: borra el nuevo y vuelve el original desde el respaldo."""
    orig, new = Path(item["orig"]), Path(item["new"])
    if new.exists() and new != orig:
        new.unlink()
    shutil.copy2(backup_orig, orig)
    if item.get("obsoleto"):
        obs = Path(item["obsoleto"])
        if backup_obs_prev and Path(backup_obs_prev).exists():
            shutil.copy2(backup_obs_prev, obs)
        elif obs.exists():
            obs.unlink()
        if obs.parent.exists() and not any(obs.parent.iterdir()):
            obs.parent.rmdir()


def cleanup_pendientes(root, ttl=None):
    """Lo que la limpieza mandaría a OBSOLETO sin dudas (revisiones anteriores y copias idénticas), sin tocar nada.
    Usa el análisis guardado de limpieza.py (una sola pasada por Z:, que ya no se repite en cada apertura). Con ttl vacío o 0, analiza de nuevo."""
    from . import limpieza
    return [{k: a[k] for k in ("file", "keep", "overwrote", "motivo", "tipo")} for a in limpieza.analizar(root, forzar=not ttl)["acciones"]]


@_writes
def cleanup_folders(root, dry_run=False):
    """Manda a OBSOLETO lo que sobra en las carpetas vigentes: las revisiones anteriores de cada versión y los duplicados idénticos
    (el más antiguo). Lo que necesita decisión de una persona o va a la papelera NO se toca acá. Devuelve [{file, keep, overwrote, ...}].
    Las reglas completas están en limpieza.py."""
    from . import limpieza
    return limpieza.ejecutar(root, "sistema", acciones=None, decisiones=None, dry_run=dry_run)["moved"]


# ---------------------------------------------------------------- accesos directos: actualizar y diagnosticar
def _new_raw(raw, newname):
    """Misma carpeta que decia el acceso directo (sin OBSOLETO), con el nombre nuevo."""
    r = raw.replace("/", "\\")
    parent = r.rsplit("\\", 1)[0] if "\\" in r else ""
    if es_carpeta_obsoleta(parent.rsplit("\\", 1)[-1]):
        parent = parent.rsplit("\\", 1)[0]
    return parent + "\\" + newname


def _backup_link(root, lnk, bdir):
    dest = Path(bdir) / "_accesos" / to_rel(root, lnk).replace("@", "_extra_", 1)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(lnk, dest)
    return str(dest)


@_writes
def retarget_links(root, via, orig, newpath, bdir):
    """Despues de una revision (el original paso a OBSOLETO y hay un archivo nuevo), apunta los accesos
    directos al archivo nuevo. via: lista que trae simulate(). Devuelve (hechos, manuales).
    'manuales' son los que hay que tocar a mano (.url, enlaces simbolicos, ubicacion dudosa)."""
    done, manual = [], []
    newpath, orig = Path(newpath), Path(orig)
    for v in via:
        if v["kind"] != "lnk" or v["status"] not in OK_STATES or not v.get("raw"):
            manual.append({"lnk": v["lnk"], "why": "no se actualiza solo (" + ("ubicación dudosa" if v["status"] == "aprox" else v["kind"]) + ")"})
            continue
        lnk = from_rel(root, v["lnk"])
        bk = None
        try:
            bk = _backup_link(root, lnk, bdir)
            new_raw = _new_raw(v["raw"], newpath.name)
            linkmod.write_link(lnk, new_raw)
            new_lnk = None
            if orig.stem in lnk.name:
                cand = lnk.with_name(lnk.name.replace(orig.stem, newpath.stem))
                if not cand.exists():
                    os.replace(lnk, cand)
                    new_lnk = to_rel(root, cand)
            done.append({"lnk": v["lnk"], "bk": bk, "new_lnk": new_lnk, "raw": new_raw})
        except Exception as e:
            try:                                    # dejar el acceso directo como estaba
                if bk and Path(bk).exists():
                    shutil.copy2(bk, lnk)
            except Exception:
                pass
            manual.append({"lnk": v["lnk"], "why": f"falló al actualizarlo: {e}"})
    return done, manual


@_writes
def restore_links(root, done):
    for d in done:
        lnk = from_rel(root, d["lnk"])
        if d.get("new_lnk"):
            nl = from_rel(root, d["new_lnk"])
            if nl.exists():
                nl.unlink()
        lnk.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(d["bk"], lnk)


def _revisar_drive(links):
    """Con la cuenta de servicio de Google, los accesos directos a Google Sheets dejan de ser «pendientes»: se revisan como los locales.
      ok              la planilla existe en Drive (y no hay una revisión más nueva al lado)
      desactualizado  existe una revisión más nueva de la misma versión en la misma carpeta de Drive (se puede reparar si el acceso guarda la ruta G:\\…)
      roto            la planilla ya no está (la renombraron, movieron o borraron) o no se pudo saber a cuál apunta
    Sin credenciales no hace nada (quedan en «drive»). SOLO LECTURA: no cambia nada en Google."""
    from . import google_drive as G
    pend = [l for l in links if l.get("status") == "drive"]
    if not pend or not G.configurado():
        return
    try:
        ar = G.arbol()
    except Exception as e:
        for l in pend:
            l["note"] = f"Google Sheets: no se pudo revisar ({str(e)[:120]})"
        return
    for l in pend:
        raw = str(l.get("raw") or "")
        if raw.lower().endswith((".gdoc", ".gslides")):
            continue
        dato = l.get("drive_id") or raw
        try:
            fid = G.resolver_rapido(dato, ar)
        except Exception:
            fid = ""
        nombre = re.sub(r"\.gsheet$", "", (l.get("drive_name") or raw.replace("/", "\\").rsplit("\\", 1)[-1]), flags=re.I)
        carpeta = ar["items"].get(fid, {}).get("parents", [""])[0] if fid else ""
        if not carpeta and raw.lower().endswith(GOOGLE_EXT):              # la planilla no está: se mira la carpeta donde estaba
            carpeta = _carpeta_en_arbol(G, raw.replace("/", "\\").rsplit("\\", 1)[0], ar)
        mejor = None
        fi = file_info(nombre)
        if fi and carpeta:
            for i, it in ar["items"].items():
                if carpeta in it["parents"] and it["mime"] == G.MIME_HOJA:
                    f2 = file_info(it["name"])
                    if f2 and f2["family"] == fi["family"] and f2["r"] > fi["r"] and (mejor is None or f2["r"] > mejor[0]):
                        mejor = (f2["r"], it["name"])
        if mejor and raw.lower().endswith(GOOGLE_EXT):
            l.update(status="desactualizado", target=Path(mejor[1] + GOOGLE_EXT),
                     note=f"Google Sheets: apunta a «{nombre}» y la vigente es «{mejor[1]}»")
        elif fid and (fid in ar["items"] or _existe_en_google(G, fid)):
            l.update(status="ok", note="Google Sheets «" + (ar["items"].get(fid, {}).get("name") or nombre) + "»"
                     + (f" · revisión nueva: «{mejor[1]}» (este acceso guarda la dirección web: se cambia a mano)" if mejor else ""))
        else:
            otras = [i for i in G.hojas_llamadas(nombre, ar) if not any(_skip_dir(x) for x in G.partes_en_drive(i, ar)[:-1])]
            donde = (f" Hay una planilla con ese nombre en «{G.ruta_en_drive(otras[0], ar)}»: seguramente cambió de carpeta; rehacé el acceso directo apuntando ahí."
                     if len(otras) == 1 else "")
            l.update(status="roto", note=f"Google Sheets: no se encontró «{nombre}» en esa ruta de Drive (¿la renombraron, la movieron o la borraron?)." + donde)


def _carpeta_en_arbol(G, ruta_carpeta, ar):
    partes = [x for x in re.split(r"[\\/]+", ruta_carpeta) if x]
    if partes and re.fullmatch(r"[A-Za-z]:", partes[0]):
        partes = partes[1:]
    if len(partes) < 2 or partes[0].lower() not in ("unidades compartidas", "shared drives") or G._norm_nombre(partes[1]) != G._norm_nombre(ar["nombre"]):
        return ""
    padre = ar["unidad"]
    for nombre in partes[2:]:
        hall = ar["hijos"].get((padre, G._norm_nombre(nombre)), [])
        if len(hall) != 1:
            return ""
        padre = hall[0]
    return padre


def _existe_en_google(G, fid):
    try:
        G.metadatos(fid)
        return True
    except Exception:
        return False


def links_report(root):
    """Estado de todos los accesos directos y que hacer con los que no sirven."""
    d = discover(root)
    _revisar_drive(d["links"])
    maps = settings.link_map
    items, summary = [], {}
    groups = {}
    for l in d["links"]:
        summary[l["status"]] = summary.get(l["status"], 0) + 1
        items.append({"lnk": to_rel(root, l["lnk"]), "kind": l["kind"], "is_dir": l["is_dir"], "raw": l["raw"],
                      "status": l["status"], "method": l["method"], "note": l["note"],
                      "target": to_rel(root, l["target"]) if l["target"] is not None and _nk(l["target"]) in
                      {**d["index"].files, **d["index"].dirs} else (str(l["target"]) if l["target"] else None)})
        raw = l["raw"] or ""
        if l["status"] in ("roto", "fuera", "aprox") and raw:
            r = raw.replace("/", "\\")
            parts = [x for x in r.split("\\") if x]
            if r.startswith("\\\\") and len(parts) >= 3:
                pre = "\\\\" + "\\".join(parts[:3])
            elif len(parts) >= 2 and parts[0].endswith(":"):
                pre = "\\".join(parts[:2])
            elif r.startswith("\\") and len(parts) >= 2:
                pre = "\\" + "\\".join(parts[:2])
            else:
                pre = ""
            if l.get("lost"):
                pre = l["lost"]
            if pre:
                g = groups.setdefault((pre, l["status"]), {"prefix": pre, "status": l["status"], "count": 0})
                g["count"] += 1
    sugg = []
    for g in sorted(groups.values(), key=lambda x: -x["count"]):
        if g["status"] == "fuera":
            g["hint"] = f"EXTRA_ROOTS=nombre={g['prefix']}  (si esa carpeta tiene que modificarse también)"
        elif g["status"] == "roto":
            g["hint"] = f"LINK_MAP={g['prefix']}={settings.docs_root}  (solo si esa carpeta existe en otro lugar, por ejemplo una copia; si no, son accesos rotos)"
        else:
            g["hint"] = f"LINK_MAP={g['prefix']}={settings.docs_root}  (para que esos accesos directos se lean sin adivinar)"
        sugg.append(g)
    order = {"roto": 0, "ambiguo": 1, "ilegible": 2, "fuera": 3, "drive": 4, "desactualizado": 5, "aprox": 6, "ok": 7}
    items.sort(key=lambda x: (order.get(x["status"], 9), x["lnk"]))
    return {"total": len(items), "summary": summary, "items": items, "suggestions": sugg,
            "link_map": [list(m) for m in maps], "extra_roots": [[n, str(p)] for n, p in settings.extra_roots],
            "docs_root": str(root)}


@_writes
def repair_links(root, bdir, dry_run=True):
    """Apunta a la revision vigente los accesos directos 'desactualizados' (los que quedaron en una
    revision vieja o en OBSOLETO). Guarda copia de cada uno en bdir."""
    d = discover(root)
    _revisar_drive(d["links"])
    todo = [l for l in d["links"] if l["status"] == "desactualizado" and l["kind"] == "lnk" and not l["is_dir"]
            and l["target"] is not None]
    res = {"fixed": [], "failed": []}
    for l in todo:
        item = {"lnk": to_rel(root, l["lnk"]), "from": l["note"], "to": l["target"].name}
        if dry_run:
            res["fixed"].append(item)
            continue
        try:
            bk = _backup_link(root, l["lnk"], bdir)
            new_raw = _new_raw(l["raw"], l["target"].name)
            linkmod.write_link(l["lnk"], new_raw)
            res["fixed"].append(dict(item, bk=bk, raw=new_raw))
        except Exception as e:
            res["failed"].append(dict(item, why=str(e)))
    return res


# ---------------------------------------------------------------- avisos del sistema
_WARN = {}
_WARN_BUSY = set()


def _calc_warnings(root):
    out = []
    root = Path(root)
    if not root.exists():
        out.append({"code": "sin_carpeta", "text": f"No existe la carpeta de documentos ({root}). Revisá DOCS_ROOT en el archivo .env."})
    else:
        hit = _DISC.get(str(root))                  # si hace poco se recorrio todo (busqueda, segundo plano), se reusa
        d = hit[1] if hit and time.monotonic() - hit[0] < 600 else discover(root)
        xls = [p for p in d["files"] if p.suffix.lower() == ".xls"]
        if xls and not find_soffice():
            out.append({"code": "sin_libreoffice", "count": len(xls),
                        "text": f"Hay {len(xls)} planillas .xls y no se encontró LibreOffice: esas planillas no se leen, así que las búsquedas "
                                "y los cambios NO las incluyen. Instalá LibreOffice (libreoffice.org) en la computadora donde corre el portal."})
    return out


def system_warnings(root, ttl=120, wait=True):
    """Cosas que hacen que el portal 'no vea' planillas y que conviene avisar a todos.
    Con wait=False nunca espera: devuelve lo ultimo que se calculo (o nada si todavia no hay) y lo actualiza en segundo plano.
    Asi entrar al portal no depende de recorrer todas las carpetas."""
    import time
    key = str(root)
    hit = _WARN.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    if wait:
        out = _calc_warnings(root)
        _WARN[key] = (time.time(), out)
        return out
    if not Path(root).exists():
        return _calc_warnings(root)                 # esto es instantaneo
    if key not in _WARN_BUSY:
        _WARN_BUSY.add(key)

        def _bg():
            try:
                _WARN[key] = (time.time(), _calc_warnings(root))
            except Exception:
                _WARN[key] = (time.time(), [])
            finally:
                _WARN_BUSY.discard(key)
        threading.Thread(target=_bg, daemon=True, name="avisos-sistema").start()
    return hit[1] if hit else []
