"""Revisiones y obsoletos: reglas de limpieza de SERVPORT.

Tres reglas, siempre en este orden y siempre sobre el recorrido actual de las carpetas:

1. Carpetas VIGENTES (todas las que no son obsoletas):
   a. Revisiones: en una familia (misma carpeta, mismo nombre y misma versión) conviven varias versiones pero una sola
      revisión. La revisión más baja va a OBSOLETO.
   b. Duplicados: dos archivos que se llaman igual y solo cambia el formato (.xls / .xlsx), o que dicen lo mismo con
      «- copia», «(2)» o «Copia de». Se compara el CONTENIDO.
        · Iguales → el más antiguo (el que se modificó antes) va a OBSOLETO; queda el último en modificarse.
        · Con diferencias, o con exactamente la misma fecha de modificación → no se mueve ninguno: una persona
          elige cuál mantener y cuál va a OBSOLETO.
2. Carpetas OBSOLETAS (nombre con «obsolet»: OBSOLETO, Obsoletos, «<código> - codificacion OBSOLETA»): ahí no rige nada de
   lo anterior (pueden repetirse nombres, versiones y revisiones). Lo único que se controla es la antigüedad: el
   archivo con MÁS de 10 años va a la papelera del portal (nunca se borra de golpe).

Nada se ejecuta solo: el análisis solo mira. Cada acción tiene un identificador que incluye la fecha y el tamaño de los archivos;
al ejecutar se vuelve a analizar y solo se hace lo que sigue siendo cierto. Cada limpieza queda registrada y se puede deshacer."""
import datetime as dt
import errno
import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import time
from collections import namedtuple
from pathlib import Path

from . import engine
from . import links as linkmod
from . import ods
from . import progreso
from .config import settings

OBS = engine.OBS
ANIOS_VENCIMIENTO = 10
MAX_REVISIONES_OBSOLETAS = 4                          # 1 vigente + 4 en OBSOLETO = 5 revisiones: las obsoletas más viejas que esas 4 van a la papelera
FECHA_MINIMA_CONFIABLE = dt.datetime(1980, 1, 2)      # 0 / 1970 / 1980: la fecha se perdió al copiar; no sirve para decidir un borrado
PLANILLAS = frozenset(engine.EXTS)                    # .xlsx .xlsm .ods .xls: entre estos formatos un archivo puede ser copia de otro
COMPARABLES = PLANILLAS | frozenset({".lnk", ".url"})            # lo que se revisa por copias: planillas y los accesos directos a ellas
ENLACES = frozenset({".lnk", ".url"})
_BASURA_NOMBRES = frozenset({"thumbs.db", "desktop.ini", ".ds_store"})
MAX_DESCARGA = 60 * 1024 * 1024
TTL_INCOMPLETO = 20                                   # segundos que dura un análisis incompleto antes de rehacerse
TTL_ANALISIS = 90                                      # segundos que se reutiliza el análisis al abrir la pantalla

Archivo = namedtuple("Archivo", "ruta nombre ext mtime_ns tam obs")


# ---------------------------------------------------------------- nombres
_SUFIJO_COPIA = re.compile(r"(?:(?:\s*[-–_]\s*|\s+)(?:copia|copy)(?:\s*\(\d+\))?|\s*\(\d+\))\s*$", re.I)
_PREFIJO_COPIA = re.compile(r"^(?:copia\s+de|copy\s+of)\s+", re.I)


def nombre_base(nombre):
    """Nombre sin extensión y sin las marcas de copia («- copia», «(2)», «Copia de»), en minúscula: dos archivos con la misma
    base son candidatos a duplicado."""
    base = Path(nombre).stem.strip()
    for _ in range(4):
        nuevo = _SUFIJO_COPIA.sub("", base).strip()
        nuevo = _PREFIJO_COPIA.sub("", nuevo).strip()
        if not nuevo or nuevo == base:
            break
        base = nuevo
    return base.lower()


def _es_basura(nombre):
    n = nombre.lower()
    return n.startswith(("~$", ".tmp_", ".~lock")) or n in _BASURA_NOMBRES


def _familia_formato(ext, ruta=None):
    """Las planillas son intercambiables entre sí (un .xls puede ser el mismo archivo que un .xlsx, o que un Google Sheets en Drive); el resto, solo con la misma extensión."""
    return "planilla" if ext in PLANILLAS or (ext == GSHEET and ruta is not None and engine.es_de_drive(ruta)) else ext


def _iso(ns):
    return dt.datetime.fromtimestamp(ns / 1e9).isoformat(timespec="seconds")


def _segundos(a):
    return a.mtime_ns // 1_000_000_000


# ---------------------------------------------------------------- recorrido (una sola pasada)
def _es_papelera(p):
    try:
        return os.path.normcase(os.path.abspath(p)) == os.path.normcase(os.path.abspath(settings.papelera_dir))
    except Exception:
        return False


PAUSAS_REINTENTO = (0, 0.5, 1.5)                        # 3 intentos para abrir cada carpeta


HILOS_RECORRIDO = 8                                     # carpetas que se abren a la vez: por la red (VPN) cada una tarda por la espera, no por el trabajo


def _abrir_carpeta(d):
    """(entradas, error): abre una carpeta con reintentos (la red de Z: a veces falla un instante en carpetas que sí existen)."""
    error = None
    for pausa in PAUSAS_REINTENTO:
        try:
            with os.scandir(d) as it:
                return list(it), None
        except OSError as e:
            error = e
            if pausa:
                time.sleep(pausa)
    return None, error


_PREVIO_CARPETAS = [0]       # cuántas carpetas tenía el análisis anterior: sirve de total estimado para la barra mientras se recorre


def _progreso_inicio(clave):
    """Tarjeta «Revisando versiones y revisiones» en la barra de tareas, con el avance real (carpetas recorridas sobre las del análisis anterior)."""
    try:
        _PREVIO_CARPETAS[0] = int((_leer_ultimo(clave) or {}).get("carpetas") or 0)
    except (TypeError, ValueError):
        _PREVIO_CARPETAS[0] = 0
    progreso.iniciar("revisiones", "Revisando versiones y revisiones de las planillas", total=_PREVIO_CARPETAS[0], etapa="Recorriendo las carpetas")
    progreso.fase("revisiones", 0, 90)


def _recorrer(root):
    """Una sola pasada por las carpetas, por tandas: las carpetas de cada nivel se abren en paralelo (la espera de la red es lo que
    más tarda). Devuelve ({carpeta: {"archivos": [Archivo], "marcas": {nombres en minúscula}, "obs": bool}}, omitidos)."""
    from concurrent.futures import ThreadPoolExecutor
    carpetas, omitidos = {}, []
    with ThreadPoolExecutor(max_workers=HILOS_RECORRIDO, thread_name_prefix="limpieza-recorrido") as pool:
        for _label, base in engine.roots_list(root):
            if not base.exists():
                continue
            nivel = [(base, False)]
            while nivel:
                resultados = list(pool.map(lambda t: _abrir_carpeta(t[0]), nivel))     # conserva el orden: el resultado no depende de los hilos
                siguiente = []
                for (d, obs), (entradas, error) in zip(nivel, resultados):
                    if entradas is None:
                        omitidos.append({"file": _rel(root, d), "sin_abrir": True,
                                         "motivo": f"no se pudo abrir la carpeta ({type(error).__name__}): no se analizó lo que hay adentro"})
                        continue
                    archivos, marcas = [], set()
                    for e in entradas:
                        nombre = e.name
                        try:
                            if e.is_dir(follow_symlinks=False):
                                p = d / nombre
                                if engine._skip_sistema(nombre) or _es_papelera(p):
                                    continue
                                siguiente.append((p, obs or engine.es_carpeta_obsoleta(nombre)))
                                continue
                            if not e.is_file(follow_symlinks=False):
                                continue
                        except OSError:
                            continue
                        if nombre.startswith(("~$", ".~lock")):
                            marcas.add(nombre.lower())
                            continue
                        if _es_basura(nombre):
                            continue
                        try:
                            st = e.stat(follow_symlinks=False)
                        except OSError as ex:
                            omitidos.append({"file": _rel(root, d / nombre), "motivo": f"no se pudo leer ({type(ex).__name__})"})
                            continue
                        archivos.append(Archivo(d / nombre, nombre, Path(nombre).suffix.lower(), st.st_mtime_ns, st.st_size, obs))
                    carpetas[d] = {"archivos": archivos, "marcas": marcas, "obs": obs}
                nivel = siguiente
                hecho = len(carpetas)                                  # avance REAL para la barra de tareas (no hace nada si no hay una tarea en curso)
                progreso.avanzar("revisiones", hecho, max(hecho + len(siguiente), _PREVIO_CARPETAS[0]))
    return carpetas, omitidos


def _rel(root, p):
    try:
        return engine.to_rel(root, p)
    except ValueError:
        return "@" + engine.DRIVE_LABEL if engine._nk(p) == engine._nk(engine.drive_base()) else str(p)


# ---------------------------------------------------------------- Google Drive: la unidad compartida con las MISMAS reglas que Z:
# Con GOOGLE_DRIVE_COMPLETO=1 (y la cuenta de servicio configurada) el análisis también recorre la unidad de Drive (rutas «@Drive/…»): revisiones,
# copias, carpetas de obsoletos, más de 10 años y más de 5 revisiones. Analizar es SOLO LECTURA. Ejecutar en Drive exige además GOOGLE_ESCRIBIR=1:
# se mueve el archivo (mismo id, así los accesos directos con la dirección web siguen andando) a la carpeta OBSOLETO de su carpeta, o a la carpeta
# «Papelera SERVPORT» de la unidad (nunca a la papelera de Google ni se borra). Todo queda en el registro de la limpieza y se puede deshacer.
_DRV = {"archivos": {}, "carpetas": {}}           # del último recorrido de Drive: ruta virtual -> datos del archivo / id de la carpeta
GSHEET = ".gsheet"


def _drive_activo():
    from . import google_drive as G
    return bool(settings.google_indice and settings.google_drive_completo and G.configurado())


def _ns_de(iso):
    """'2026-12-20T10:00:00.000Z' -> nanosegundos (0 si no se entiende)."""
    try:
        return int(dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp() * 1_000_000_000)
    except (TypeError, ValueError):
        return 0


def _es_pl(a):
    """Planilla: .xlsx/.xlsm/.ods/.xls (en Z: o subida a Drive) o un Google Sheets de la unidad."""
    return a.ext in PLANILLAS or (a.ext == GSHEET and engine.es_de_drive(a.ruta))


def _es_de_drive(p):
    return engine.es_de_drive(p) or engine._nk(p) == engine._nk(engine.drive_base())


def _recorrer_drive(root):
    """Mismo resultado que _recorrer(), para la unidad de Google Drive, con rutas virtuales (@Drive/…). Una o dos consultas a Drive (el mapa de la unidad)."""
    from . import google_drive as G
    if not _drive_activo():
        _DRV.update(archivos={}, carpetas={})
        return {}, []
    try:
        ar = G.arbol(forzar=True)                   # siempre lo último: de esto depende qué se mueve
    except Exception as e:
        _DRV.update(archivos={}, carpetas={})
        return {}, [{"file": "@" + engine.DRIVE_LABEL, "sin_abrir": True, "motivo": f"no se pudo abrir la unidad de Google Drive ({str(e)[:160]}): no se analizó nada de Drive"}]
    base, items = engine.drive_base(), ar["items"]
    rutas = {ar["unidad"]: (base, False)}

    def ruta_de(cid, vistos=()):
        if cid in rutas:
            return rutas[cid]
        it = items.get(cid)
        if not it or it["mime"] != G.MIME_CARPETA or cid in vistos or not it.get("parents"):
            return None
        padre = ruta_de(it["parents"][0], vistos + (cid,))
        if padre is None or engine._skip_sistema(it["name"]):
            rutas[cid] = None
            return None
        rutas[cid] = (padre[0] / engine.parte_virtual(it["name"]), padre[1] or engine.es_carpeta_obsoleta(it["name"]))
        return rutas[cid]

    carpetas = {base: {"archivos": [], "marcas": set(), "obs": False}}
    ids_carpetas, archivos = {str(base): ar["unidad"]}, {}
    for cid, it in items.items():
        if it["mime"] == G.MIME_CARPETA:
            r = ruta_de(cid)
            if r and r[0] not in carpetas:
                carpetas[r[0]] = {"archivos": [], "marcas": set(), "obs": r[1]}
                ids_carpetas[str(r[0])] = cid
    for fid, it in sorted(items.items(), key=lambda x: (x[1]["name"].lower(), x[0])):
        if it["mime"] != G.MIME_HOJA and it["mime"] not in G.SUBIDAS:
            continue
        padre = (it.get("parents") or [""])[0]
        r = ruta_de(padre) if padre else None
        if not r:
            continue
        nombre = engine.parte_virtual(it["name"])
        if it["mime"] == G.MIME_HOJA:
            ext = GSHEET
            nombre = nombre + GSHEET
        else:
            ext = Path(nombre).suffix.lower() if Path(nombre).suffix.lower() in PLANILLAS else G.SUBIDAS[it["mime"]]
            nombre = nombre if nombre.lower().endswith(ext) else nombre + ext
        ruta = r[0] / nombre
        k = 2
        while str(ruta) in archivos:              # Drive admite dos archivos con el mismo nombre en una carpeta: el segundo se muestra con «(2)»
            ruta = r[0] / f"{Path(nombre).stem} ({k}){ext}"
            k += 1
        ns = _ns_de(it.get("modified"))
        archivos[str(ruta)] = {"id": fid, "padre": padre, "mime": it["mime"], "nombre": it["name"], "ns": ns}
        carpetas[r[0]]["archivos"].append(Archivo(ruta, ruta.name, ext, ns, 0, r[1]))
    _DRV.update(archivos=archivos, carpetas=ids_carpetas)       # de una vez: quien esté ejecutando ve el recorrido anterior o este, nunca uno a medias
    return carpetas, []


def _drive_de(ruta):
    m = _DRV["archivos"].get(str(ruta))
    if m is None:
        raise FileNotFoundError("ya no está")
    return m


def _celdas_drive(a):
    """(celdas como las del índice, textos de «Control de cambios») de una planilla de Drive. SOLO LECTURA."""
    from . import google_drive as G
    m = _drive_de(a.ruta)
    if m["mime"] == G.MIME_HOJA:
        cells, ctl = [], ()
        for h in G.grilla(m["id"]):
            if h["titulo"] == engine.CTL_SHEET:
                ctl = tuple(str(v).strip() for _k, v in sorted(h["celdas"].items()))
                continue
            cells.extend((h["titulo"], f"{G._col_letra(c - 1)}{f}", str(v).strip()) for (f, c), v in sorted(h["celdas"].items()))
        return cells, ctl
    tmp = Path(tempfile.mkdtemp(prefix="drivefirma_"))
    try:
        local = Path(G.bajar(m["id"], tmp / ("planilla" + a.ext)))
        if a.ext == ".xls":
            local = engine.convert_to_xlsx([local], tmp / "conv")[local]
        cells = engine._read_xlsx_cells(local) if local.suffix.lower() in engine.XLSX_EXTS else ods.OdsDoc(local).cells()
        return cells, _hoja_control(local)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _firma_drive(a):
    clave = (str(a.ruta), a.mtime_ns, a.tam)
    with _HASH_LOCK:
        if clave in _FIRMAS:
            return _FIRMAS[clave]
    try:
        cells, ctl = _celdas_drive(a)
        firma = ("planilla", tuple(sorted((s, c, _norm_texto(t)) for s, c, t in cells)), ctl)
    except Exception:
        return None
    with _HASH_LOCK:
        _FIRMAS[clave] = firma
    return firma


def _abierto_estado(info, a):
    """None si nadie lo tiene abierto. Hay marca de bloqueo de Excel o LibreOffice junto al archivo Y, en el caso de Excel, el archivo está realmente tomado
    (una marca ~$ huérfana, de un Excel que se cerró mal, ya no cuenta). Devuelve el estado con el nombre de quien lo tiene, si la marca lo dice."""
    if settings.ignore_locks:
        return None
    m = info["marcas"]
    if not (("~$" + a.nombre).lower() in m or (".~lock." + a.nombre + "#").lower() in m):
        return None
    return engine.estado_bloqueo(a.ruta)


def _abierto(info, a):
    return _abierto_estado(info, a) is not None


# ---------------------------------------------------------------- contenido
_NUM = re.compile(r"^-?\d+(\.\d+)?([eE][-+]?\d+)?$")
_HASH = {}
_HASH_LOCK = threading.Lock()


def _norm_texto(t):
    """Los números se comparan como números (5 y 5.0 son lo mismo); el resto, tal cual. «007» no se toca."""
    t = str(t).strip()
    if _NUM.match(t) and not (len(t.lstrip("-")) > 1 and t.lstrip("-")[0] == "0" and not t.lstrip("-").startswith("0.")):
        try:
            return format(float(t), ".12g")
        except (ValueError, OverflowError):
            return t
    return t


def _hoja_control(ruta):
    """Texto de la hoja «Control de cambios» (el índice de celdas no la incluye): si una copia la tiene y la otra no, no son iguales."""
    ext = ruta.suffix.lower()
    if ext in engine.XLSX_EXTS:
        from openpyxl import load_workbook
        wb = load_workbook(ruta, read_only=True, data_only=False)
        try:
            if engine.CTL_SHEET not in wb.sheetnames:
                return ()
            return tuple(str(c.value).strip() for row in wb[engine.CTL_SHEET].iter_rows() for c in row if c.value is not None and str(c.value).strip())
        finally:
            wb.close()
    if ext == ".ods":
        from . import ods
        doc = ods.OdsDoc(ruta)
        for t in doc.sheets:
            if t.get(ods.NAME) == engine.CTL_SHEET:
                return tuple(txt for _r, _c, _row, _cell, txt in ods.iter_cells(t))
        return ()
    return ()


_FIRMAS = {}                     # (ruta, mtime_ns, tamaño) -> firma de contenido: un archivo que no cambió no se vuelve a leer


def _leer_celdas(archivos):
    """{ruta: celdas o None}. NO usa engine.index_files: ese tiene un candado que queda tomado todo el tiempo que el portal está
    actualizando su índice (minutos, con Z: por VPN) y la pantalla se quedaba esperando. Se mira primero lo que el índice ya tiene
    (leer el diccionario no necesita el candado) y lo demás se lee directo."""
    out, pend_xls = {}, []
    engine._load_cache()
    for a in archivos:
        hit = engine._CACHE.get(str(a.ruta))
        if hit and hit[0] == (a.mtime_ns, a.tam):
            out[a.ruta] = hit[1]
        elif a.ext == ".xls":
            pend_xls.append(a)
        else:
            try:
                out[a.ruta] = engine._read_xlsx_cells(a.ruta) if a.ext in engine.XLSX_EXTS else ods.OdsDoc(a.ruta).cells()
            except Exception:
                out[a.ruta] = None
    if pend_xls:
        tmp = Path(tempfile.mkdtemp(prefix="xlsfirma_"))
        try:
            conv = engine.convert_to_xlsx([a.ruta for a in pend_xls], tmp)
            for a in pend_xls:
                try:
                    out[a.ruta] = engine._read_xlsx_cells(conv[a.ruta]) if conv.get(a.ruta) else None
                except Exception:
                    out[a.ruta] = None
        except Exception:
            for a in pend_xls:
                out[a.ruta] = None
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return out


def _firma_planillas(archivos):
    """{Archivo: firma o None}. Dos archivos con los mismos bytes tienen el mismo contenido: se leen una sola vez. Las celdas salen del
    índice del portal (que solo relee lo que cambió; los .xls se convierten con LibreOffice) y la firma ya calculada se recuerda."""
    out = {a: None for a in archivos}
    por_bytes = {}
    for a in archivos:
        if engine.es_de_drive(a.ruta):
            out[a] = _firma_drive(a)
            continue
        clave = (str(a.ruta), a.mtime_ns, a.tam)
        with _HASH_LOCK:
            vista = _FIRMAS.get(clave)
        if vista is not None:
            out[a] = vista
            continue
        h = _sha256(a)
        if h:
            por_bytes.setdefault(h, []).append(a)
    if not por_bytes:
        return out
    reps = [lista[0] for lista in por_bytes.values()]
    try:
        data = _leer_celdas(reps)
    except Exception:
        return out
    for lista in por_bytes.values():
        rep = lista[0]
        cells = data.get(rep.ruta)
        if cells is None:
            continue
        try:
            firma = ("planilla", tuple(sorted((s, c, _norm_texto(t)) for s, c, t in cells)), _hoja_control(rep.ruta))
        except Exception:
            continue
        with _HASH_LOCK:
            if len(_FIRMAS) > 5000:
                _FIRMAS.clear()
            for a in lista:
                out[a] = firma
                _FIRMAS[(str(a.ruta), a.mtime_ns, a.tam)] = firma
    return out


def _sha256(a):
    clave = (str(a.ruta), a.mtime_ns, a.tam)
    with _HASH_LOCK:
        if clave in _HASH:
            return _HASH[clave]
    h = hashlib.sha256()
    try:
        with open(a.ruta, "rb") as f:
            for bloque in iter(lambda: f.read(1 << 20), b""):
                h.update(bloque)
    except OSError:
        return None
    with _HASH_LOCK:
        if len(_HASH) > 5000:
            _HASH.clear()
        _HASH[clave] = h.hexdigest()
    return _HASH[clave]


def _destino_enlace(a):
    try:
        info = linkmod.read_link(a.ruta)
    except Exception:
        return None
    destino = (info.get("raws") or [info.get("url") or info.get("rel") or ""])[0]
    return str(destino).replace("/", "\\").rstrip("\\").lower() or None


def _firmas(grupo):
    """{Archivo: firma o None}: dos archivos con la misma firma tienen exactamente el mismo contenido."""
    out = {}
    if _es_pl(grupo[0]):
        return _firma_planillas(grupo)
    for a in grupo:
        if a.ext in ENLACES:
            d = _destino_enlace(a)
            out[a] = ("enlace", d) if d else None
        else:
            h = _sha256(a)
            out[a] = ("archivo", a.ext, a.tam, h) if h else None
    return out


# ---------------------------------------------------------------- análisis
def _id(tipo, *partes):
    return hashlib.sha1("|".join([tipo, *map(str, partes)]).encode("utf-8")).hexdigest()[:16]


def _url_drive(ruta):
    from . import google_drive as G
    m = _DRV["archivos"].get(str(ruta))
    if not m:
        return ""
    return G.url_de(m["id"]) if m["mime"] == G.MIME_HOJA else f"https://drive.google.com/file/d/{m['id']}/view"


def _ficha(root, a):
    d = {"rel": _rel(root, a.ruta), "ruta": str(a.ruta), "nombre": a.nombre, "ext": a.ext, "tam": a.tam,
         "modificado": _iso(a.mtime_ns), "ts": a.mtime_ns // 1_000_000_000, "ns": a.mtime_ns}
    if engine.es_de_drive(a.ruta):
        d["url"] = _url_drive(a.ruta)
    return d


def _destino_obsoleto(carpeta):
    """Carpeta de obsoletos donde va un archivo de 'carpeta': la que ya existe (OBSOLETO, o Obsoletos…) o OBSOLETO si hay que crearla."""
    if _es_de_drive(carpeta):
        hijos = [Path(k) for k in _DRV["carpetas"] if Path(k).parent == Path(carpeta)]
    else:
        try:
            hijos = [c for c in carpeta.iterdir() if c.is_dir()]
        except OSError:
            hijos = []
    for ok in (lambda n: n.lower() == "obsoleto", lambda n: n.lower() in ("obsoletos", "obsoleta", "obsoletas")):
        for c in hijos:
            if ok(c.name):
                return c, False
    return carpeta / OBS, True


def _accion(root, a, tipo, keep, motivo, extra=None):
    """keep: el Archivo que queda vigente. Se guarda cómo era para comprobar, antes de mover, que sigue ahí y sin cambios."""
    keep_txt = keep.nombre
    destino, _nueva = _destino_obsoleto(a.ruta.parent)
    d = {"id": _id(tipo, _rel(root, a.ruta), a.mtime_ns, a.tam, keep_txt), "tipo": tipo, "file": _rel(root, a.ruta),
         "ruta": str(a.ruta), "keep": keep_txt, "motivo": motivo, "destino": str(destino), "modificado": _iso(a.mtime_ns),
         "tam": a.tam, "ns": a.mtime_ns, "overwrote": False,
         "keep_ruta": str(keep.ruta), "keep_ns": keep.mtime_ns, "keep_tam": keep.tam}
    if engine.es_de_drive(a.ruta):
        d["url"] = _url_drive(a.ruta)
    if extra:
        d.update(extra)
    return d


def _fecha_limite(ahora):
    try:
        return ahora.replace(year=ahora.year - ANIOS_VENCIMIENTO)
    except ValueError:                                  # 29 de febrero
        return ahora.replace(year=ahora.year - ANIOS_VENCIMIENTO, day=28)


def _analizar_carpeta(root, d, info, acciones, conflictos, omitidos):
    """Reglas 1a y 1b sobre una carpeta vigente."""
    archivos = [a for a in info["archivos"]]
    # ---- 1a. revisiones: la más baja de cada familia va a OBSOLETO
    por_rev = set()
    familias = {}
    for a in archivos:
        if _es_pl(a):
            fi = engine.file_info(a.nombre)
            if fi:
                familias.setdefault(fi["family"], []).append((fi, a))
    for lst in familias.values():
        rmax = max(fi["r"] for fi, _ in lst)
        vigentes = sorted((a for fi, a in lst if fi["r"] == rmax), key=lambda a: -a.mtime_ns)
        for fi, a in lst:
            if fi["r"] < rmax:
                est = _abierto_estado(info, a)
                if est:
                    omitidos.append({"file": _rel(root, a.ruta), "motivo": engine.motivo_bloqueo(est)})
                    por_rev.add(a)       # no se vuelve a considerar en los duplicados
                    continue
                acciones.append(_accion(root, a, "revision", vigentes[0],
                                        f"revisión anterior (R{fi['r']}): la vigente es R{rmax}"))
                por_rev.add(a)
    # ---- 1b. duplicados
    grupos = {}
    for a in archivos:
        if a in por_rev or not (_es_pl(a) or a.ext in COMPARABLES):    # la regla es solo para planillas (y sus accesos directos): fotos, PDF, planos, copias de seguridad de Altium… no se comparan
            continue
        grupos.setdefault((_familia_formato(a.ext, a.ruta), nombre_base(a.nombre)), []).append(a)
    unidades = []                                       # cada unidad: archivos que quedan vigentes de un grupo de nombres parecidos
    for grupo in grupos.values():
        if len(grupo) < 2:
            unidades.append((grupo, "solo"))
            continue
        if any(_abierto(info, a) for a in grupo):
            omitidos.append({"file": _rel(root, grupo[0].ruta), "motivo": "parece haber copias, pero uno está abierto por otra persona: no se analizó"})
            unidades.append((grupo, "omitido"))
            continue
        firmas = _firmas(grupo)
        if any(f is None for f in firmas.values()):
            malos = ", ".join(a.nombre for a in grupo if firmas[a] is None)
            falta_lo = " (falta LibreOffice en esta PC para leer los .xls)" if any(a.ext == ".xls" and firmas[a] is None for a in grupo) and not engine.find_soffice() else ""
            if not falta_lo and any(engine.es_de_drive(a.ruta) for a in grupo):
                falta_lo = " (Google Drive no respondió: puede ser el límite de lecturas por minuto; volvé a analizar en un rato)"
            omitidos.append({"file": _rel(root, grupo[0].ruta), "motivo": f"parece haber copias, pero no se pudo leer el contenido de {malos}{falta_lo}: no se movió nada"})
            unidades.append((grupo, "omitido"))
            continue
        clases = {}
        for a in grupo:
            clases.setdefault(firmas[a], []).append(a)
        sobrevivientes = []
        for miembros in clases.values():
            miembros.sort(key=lambda a: -a.mtime_ns)
            tope = [a for a in miembros if _segundos(a) == _segundos(miembros[0])]
            for a in miembros:
                if a in tope:
                    continue
                acciones.append(_accion(root, a, "duplicado", tope[0],
                                        "el mismo contenido que " + tope[0].nombre + ", pero modificado antes"))
            sobrevivientes.extend(tope)
        unidades.append((sobrevivientes, "clases" if len(clases) > 1 else "igual"))
    # ---- archivos que siguen empatados: una persona decide
    comp = []                                           # componentes de conflicto: [set(Archivo), set(motivos)]

    def sumar(archs, motivo):
        archs = set(archs)
        for c in list(comp):
            if c[0] & archs:
                archs |= c[0]
                motivo = motivo | c[1]
                comp.remove(c)
        comp.append([archs, motivo])

    for sobr, estado in unidades:
        if len(sobr) >= 2 and estado in ("clases", "igual"):
            sumar(sobr, {"distintos" if estado == "clases" else "misma_fecha"})
    # misma revisión repetida con nombres distintos (por ejemplo, dos fechas en el nombre): no se sabe cuál es el vigente
    vivos = {a for sobr, e in unidades if e != "omitido" for a in sobr}         # lo que no se pudo analizar no se muestra también como conflicto
    for lst in familias.values():
        rmax = max(fi["r"] for fi, _ in lst)
        tope = [a for fi, a in lst if fi["r"] == rmax and a in vivos]
        if len(tope) >= 2:
            sumar(tope, {"misma_revision"})
    for archs, motivos in comp:
        if len(archs) < 2:
            continue
        orden = sorted(archs, key=lambda a: (-a.mtime_ns, a.nombre.lower()))
        conflictos.append({"id": _id("conflicto", *[(_rel(root, a.ruta), a.mtime_ns, a.tam) for a in orden]),
                           "carpeta": _rel(root, d), "motivos": sorted(motivos), "archivos": [_ficha(root, a) for a in orden],
                           "destino": str(_destino_obsoleto(d)[0]), "comparable": all(_es_pl(a) for a in orden)})


def _analizar_obsoleta(root, info, vencidos, dudosos, omitidos, ahora):
    """Regla 2: en una carpeta obsoleta solo cuenta la antigüedad (más de 10 años)."""
    limite = _fecha_limite(ahora)
    for a in info["archivos"]:
        try:
            fecha = dt.datetime.fromtimestamp(a.mtime_ns / 1e9)
        except (OverflowError, OSError, ValueError):
            dudosos.append({"file": _rel(root, a.ruta), "motivo": "la fecha de modificación no se puede leer"})
            continue
        if fecha >= limite:
            continue
        if fecha < FECHA_MINIMA_CONFIABLE or fecha > ahora:
            dudosos.append({"file": _rel(root, a.ruta), "motivo": "la fecha de modificación no es confiable (%s): no se toca" % fecha.date()})
            continue
        est = _abierto_estado(info, a)
        if est:
            omitidos.append({"file": _rel(root, a.ruta), "motivo": engine.motivo_bloqueo(est)})
            continue
        anios = (ahora - fecha).days / 365.25
        vencidos.append({"id": _id("vencido", _rel(root, a.ruta), a.mtime_ns, a.tam), "tipo": "vencido", "file": _rel(root, a.ruta),
                         "ruta": str(a.ruta), "modificado": fecha.isoformat(timespec="seconds"), "anios": round(anios, 1), "tam": a.tam, "ns": a.mtime_ns,
                         "motivo": f"más de {ANIOS_VENCIMIENTO} años sin modificarse"})


def _ignorados():
    try:
        from .db import connect
        con = connect()
        try:
            return {r["clave"] for r in con.execute("SELECT clave FROM limpieza_ignorados")}
        finally:
            con.close()
    except Exception:
        return set()


def _clave_ignorado(c):
    return hashlib.sha1("|".join(f"{a['rel']}|{a['ts']}|{a['tam']}" for a in c["archivos"]).encode("utf-8")).hexdigest()


def _analizar_excedentes(root, carpetas, vencidos, excedentes, omitidos):
    """Regla 3: de cada planilla se conservan la revisión vigente (carpeta de siempre) y las MAX_REVISIONES_OBSOLETAS revisiones obsoletas más nuevas
    (en la carpeta de obsoletos de esa misma carpeta). Las obsoletas más viejas que esas van a la papelera, sin importar los años que tengan.
    Solo se toca lo que está dentro de una carpeta de obsoletos, y solo si la planilla vigente existe (sin ella no se sabe cuántas revisiones hay)."""
    ya = {v["ruta"] for v in vencidos}                  # lo que ya va a la papelera por antigüedad no se cuenta dos veces
    hijos = {}
    for d, info in carpetas.items():
        if info["obs"] and d.parent in carpetas and not carpetas[d.parent]["obs"]:
            hijos.setdefault(d.parent, []).append(d)
    for padre, obs_dirs in hijos.items():
        vigentes = {}
        for a in carpetas[padre]["archivos"]:
            if _es_pl(a):
                fi = engine.file_info(a.nombre)
                if fi:
                    v = vigentes.get(fi["family"])
                    if v is None or fi["r"] > v[0]:
                        vigentes[fi["family"]] = (fi["r"], a.nombre)
        if not vigentes:
            continue
        fams = {}                                       # familia -> revisión -> [(Archivo, info de su carpeta)]
        for od in obs_dirs:
            for a in carpetas[od]["archivos"]:
                if not _es_pl(a):
                    continue
                fi = engine.file_info(a.nombre)
                if fi and fi["family"] in vigentes:
                    fams.setdefault(fi["family"], {}).setdefault(fi["r"], []).append((a, carpetas[od]))
        for fam, por_r in fams.items():
            revs = sorted(por_r, reverse=True)
            quedan = revs[:MAX_REVISIONES_OBSOLETAS]
            r_vig, nom_vig = vigentes[fam]
            for r in revs[MAX_REVISIONES_OBSOLETAS:]:
                for a, info in por_r[r]:
                    if str(a.ruta) in ya:
                        continue
                    est = _abierto_estado(info, a)
                    if est:
                        omitidos.append({"file": _rel(root, a.ruta), "motivo": engine.motivo_bloqueo(est)})
                        continue
                    excedentes.append({"id": _id("exceso", _rel(root, a.ruta), a.mtime_ns, a.tam), "tipo": "exceso", "file": _rel(root, a.ruta),
                                       "ruta": str(a.ruta), "modificado": _iso(a.mtime_ns), "tam": a.tam, "ns": a.mtime_ns, "revision": r,
                                       "vigente": nom_vig,
                                       "motivo": f"revisión R{r}: ya hay más de {MAX_REVISIONES_OBSOLETAS + 1} revisiones (vigente R{r_vig} + las {MAX_REVISIONES_OBSOLETAS} obsoletas más nuevas: "
                                                 f"{', '.join('R' + str(x) for x in sorted(quedan))})"})


def _espacio(vencidos, excedentes):
    """Bytes que se liberan al mandar todo eso a la papelera (la papelera del portal está en otro lugar de Z: o en otro disco; ver PAPELERA_DIR)."""
    v, e = sum(x["tam"] for x in vencidos), sum(x["tam"] for x in excedentes)
    return {"vencidos": v, "excedentes": e, "total": v + e, "archivos": len(vencidos) + len(excedentes)}


def _analizar_ahora(root, ahora=None):
    t0 = time.monotonic()
    ahora = ahora or dt.datetime.now()
    carpetas, omitidos = _recorrer(root)
    if _drive_activo():
        progreso.avanzar("revisiones", etapa="Recorriendo la unidad de Google Drive")
    c_drive, o_drive = _recorrer_drive(root)
    carpetas.update(c_drive)
    omitidos.extend(o_drive)
    progreso.fase("revisiones", 90, 100)
    progreso.avanzar("revisiones", 0, 0, "Comparando copias y revisiones")
    acciones, conflictos, vencidos, dudosos = [], [], [], []
    vigentes, familias_v = 0, {}
    for d in sorted(carpetas, key=lambda p: str(p).lower()):
        info = carpetas[d]
        if info["obs"]:
            _analizar_obsoleta(root, info, vencidos, dudosos, omitidos, ahora)
            continue
        for a in info["archivos"]:
            if _es_pl(a):
                vigentes += 1
                fi = engine.file_info(a.nombre)
                if fi:
                    familias_v.setdefault(fi["family"].split("|")[0], set()).add((fi["kind"], fi["n"], fi["v"]))
        _analizar_carpeta(root, d, info, acciones, conflictos, omitidos)
    excedentes = []
    _analizar_excedentes(root, carpetas, vencidos, excedentes, omitidos)
    ign = _ignorados()
    visibles, n_ign = [], 0
    for c in conflictos:
        if _clave_ignorado(c) in ign:
            n_ign += 1
        else:
            visibles.append(c)
    acciones.sort(key=lambda x: x["file"].lower())
    visibles.sort(key=lambda c: c["carpeta"].lower())
    vencidos.sort(key=lambda x: x["file"].lower())
    excedentes.sort(key=lambda x: x["file"].lower())
    sin_abrir = sum(1 for o in omitidos if o.get("sin_abrir"))
    return {"calculado": ahora.isoformat(timespec="seconds"), "segundos": round(time.monotonic() - t0, 2), "sin_abrir": sin_abrir, "carpetas": len(carpetas),
            "vigentes": vigentes, "con_varias_versiones": sum(1 for v in familias_v.values() if len(v) > 1),
            "acciones": acciones, "conflictos": visibles, "vencidos": vencidos, "excedentes": excedentes, "espacio": _espacio(vencidos, excedentes),
            "max_revisiones_obsoletas": MAX_REVISIONES_OBSOLETAS, "fechas_dudosas": dudosos,
            "omitidos": omitidos, "ignorados": n_ign, "papelera": str(settings.papelera_dir),
            "drive": _resumen_drive(c_drive, o_drive)}


def _resumen_drive(c_drive, o_drive):
    """Para la pantalla: si se revisó Google Drive, cuántas planillas, y si se puede ejecutar ahí (GOOGLE_ESCRIBIR)."""
    from . import google_drive as G
    if not _drive_activo():
        return {"activo": False}
    return {"activo": True, "unidad": settings.google_unidad, "error": (o_drive[0]["motivo"] if o_drive else ""), "carpetas": len(c_drive),
            "planillas": sum(1 for i in c_drive.values() for a in i["archivos"]), "escritura": G.escritura_habilitada(), "papelera": engine.PAPELERA_DRIVE}


_CACHE = {}
_CACHE_LOCK = threading.Lock()


def _clave_cache(root):
    return str(root) + "|" + ";".join(f"{n}={p}" for n, p in settings.extra_roots)


def _archivo_ultimo():
    return settings.data_dir / "limpieza_ultimo.json"


def invalidar():
    """Descarta el análisis guardado (en memoria y en disco): se usa después de mover archivos."""
    with _CACHE_LOCK:
        _CACHE.clear()
    try:
        _archivo_ultimo().unlink(missing_ok=True)
    except OSError:
        pass


def _guardar_ultimo(clave, res):
    """El último análisis queda en disco: al reiniciar el portal, la pantalla lo muestra enseguida y lo actualiza por detrás
    (recorrer Z: por VPN lleva minutos). Es solo para mirar: antes de mover algo siempre se vuelve a analizar."""
    try:
        d = _archivo_ultimo()
        d.parent.mkdir(parents=True, exist_ok=True)
        tmp = d.with_suffix(".tmp")
        tmp.write_text(json.dumps({"clave": clave, "res": res}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, d)
    except (OSError, TypeError, ValueError):
        pass


def _leer_ultimo(clave):
    try:
        data = json.loads(_archivo_ultimo().read_text(encoding="utf-8"))
        if data.get("clave") == clave and isinstance(data.get("res"), dict) and "acciones" in data["res"]:
            return data["res"]
    except (OSError, ValueError):
        pass
    return None


_EN_CURSO = {}          # clave -> recorrido de Z: en marcha (un solo recorrido por vez; los demás pedidos esperan a ese)


def analizar(root, ttl=None, forzar=False, ahora=None):
    """Análisis completo (solo mira, no cambia nada). Se reutiliza unos segundos para que abrir la pantalla no recorra Z: cada vez;
    cualquier cambio de archivos del portal lo descarta (engine._GEN)."""
    ttl = TTL_ANALISIS if ttl is None else ttl
    clave = _clave_cache(root)
    if not forzar and ttl and ahora is None:
        with _CACHE_LOCK:
            hit = _CACHE.get(clave)
        if hit and time.monotonic() - hit[0] < ttl and hit[1] == engine._GEN[0]:
            return hit[2]
    gen = engine._GEN[0]
    propio = None
    if ahora is None:
        # Recorrer Z: por VPN lleva minutos: si ya hay un recorrido igual en marcha (por ejemplo la persona salió de la pantalla y volvió a entrar),
        # no se empieza otro en paralelo (los dos irían el doble de lento): se espera el que ya está y se devuelve su resultado.
        with _CACHE_LOCK:
            otro = _EN_CURSO.get(clave)
            if otro is not None and otro["gen"] == gen:
                propio = None
            else:
                otro = None
                propio = _EN_CURSO[clave] = {"gen": gen, "evento": threading.Event(), "res": None, "error": None}
        if otro is not None:
            otro["evento"].wait()
            if otro["error"] is not None:
                raise otro["error"]
            return otro["res"]
    if propio is not None:
        _progreso_inicio(clave)
    try:
        res = _analizar_ahora(root, ahora)
        if ahora is None:
            # un análisis incompleto (carpetas que no se pudieron abrir) dura poco y no se guarda en disco: no tiene que
            # quedar como «lo último» ni mostrarse como si estuviera todo revisado
            vigencia = time.monotonic() if not res["sin_abrir"] else time.monotonic() - TTL_ANALISIS + TTL_INCOMPLETO
            with _CACHE_LOCK:
                if gen == engine._GEN[0]:
                    _CACHE[clave] = (vigencia, gen, res)
            if gen == engine._GEN[0] and not res["sin_abrir"]:
                _guardar_ultimo(clave, res)
        if propio is not None:
            propio["res"] = res
            progreso.terminar("revisiones", f"{res['vigentes']} planillas vigentes, {len(res['acciones'])} para pasar a OBSOLETO")
        return res
    except BaseException as e:
        if propio is not None:
            propio["error"] = e
            progreso.fallar("revisiones", type(e).__name__)
        raise
    finally:
        if propio is not None:
            with _CACHE_LOCK:
                if _EN_CURSO.get(clave) is propio:
                    del _EN_CURSO[clave]
            propio["evento"].set()


_ACTUALIZANDO = {}


def analizar_rapido(root):
    """(resultado, segundos_desde_que_se_calculó, actualizando). Para abrir la pantalla: si ya hay un análisis, lo devuelve al instante
    aunque sea viejo y, si pasó el tiempo de vigencia, lo rehace en segundo plano (recorrer Z: por VPN tarda minutos). Lo que se ve
    puede estar atrasado, pero nada se ejecuta sin volver a analizar y comprobar cada archivo. Solo la primera vez espera."""
    clave = _clave_cache(root)
    with _CACHE_LOCK:
        hit = _CACHE.get(clave)
    if hit is None:
        previo = _leer_ultimo(clave)
        if previo is None:
            return analizar(root, forzar=True), 0.0, False
        try:
            vieja = max(0.0, (dt.datetime.now() - dt.datetime.fromisoformat(previo["calculado"])).total_seconds())
        except (KeyError, ValueError):
            vieja = float(TTL_ANALISIS) + 1
        hit = (time.monotonic() - vieja, -1, previo)           # del reinicio anterior: se muestra y se rehace por detrás
    edad = time.monotonic() - hit[0]
    if edad < TTL_ANALISIS and hit[1] == engine._GEN[0]:
        return hit[2], edad, False
    with _CACHE_LOCK:
        ocupado = _ACTUALIZANDO.get(clave, False)
        _ACTUALIZANDO[clave] = True

    if not ocupado:
        def _rehacer():
            try:
                analizar(root, forzar=True)
            except Exception as e:
                print(f"[portal] no se pudo actualizar el análisis de revisiones y obsoletos: {e!r}", flush=True)
            finally:
                with _CACHE_LOCK:
                    _ACTUALIZANDO[clave] = False
        threading.Thread(target=_rehacer, daemon=True, name="limpieza-analisis").start()
    return hit[2], edad, True


CATEGORIAS_OMITIDOS = (
    ("sin_abrir", "Carpetas que no se pudieron abrir",
     "Windows no pudo abrir la carpeta (casi siempre un corte de la red o de la VPN a Z:, o falta de permiso). No se revisó nada de lo que hay adentro.",
     "Con la conexión estable, tocá «Volver a analizar». Si se repite siempre en la misma carpeta, probá abrirla a mano en el Explorador y revisá los permisos."),
    ("abierto", "Archivos abiertos por otra persona",
     "Hay una marca de Excel o LibreOffice (~$ o .~lock) junto al archivo: alguien lo está usando. Se lo saltea para no mover un archivo en uso.",
     "Pedí que lo cierren. Si nadie lo tiene abierto, la marca quedó vieja (por un cierre mal hecho) y se puede borrar a mano."),
    ("ilegible", "Copias cuyo contenido no se pudo leer",
     "Parece haber copias, pero no se pudo leer el contenido de alguna para compararlas (archivo dañado, protegido, cortado por la red, o un .xls sin LibreOffice para abrirlo).",
     "Abrí los archivos a mano y decidí cuál queda. Si es un .xls, instalar LibreOffice en esta PC permite compararlos solos."),
    ("no_leido", "Archivos que no se pudieron consultar",
     "Windows no devolvió los datos del archivo (fecha o tamaño), así que no se lo tuvo en cuenta.",
     "Volvé a analizar. Si sigue, abrí la carpeta a mano para ver si el archivo está dañado."),
    ("otro", "Otros", "Casos que el portal no pudo analizar.", "Revisá el detalle de cada uno."),
)


def clasificar_omitidos(omitidos):
    """Agrega a cada omitido su categoría (para mostrar qué no se pudo leer, abrir o analizar, y por qué). No cambia los originales."""
    out = []
    for o in omitidos:
        m = o.get("motivo", "")
        if o.get("sin_abrir") or "no se pudo abrir la carpeta" in m:
            cat = "sin_abrir"
        elif "abierto por otra persona" in m:
            cat = "abierto"
        elif "no se pudo leer el contenido" in m:
            cat = "ilegible"
        elif m.startswith("no se pudo leer"):
            cat = "no_leido"
        else:
            cat = "otro"
        out.append({**o, "categoria": cat})
    return out


def automaticas(res):
    """Lo que la limpieza puede hacer sin preguntar (a OBSOLETO), con el formato de siempre (file / keep / overwrote)."""
    return res["acciones"]


# ---------------------------------------------------------------- ejecución
def _libre(carpeta, nombre):
    destino = carpeta / nombre
    if not destino.exists():
        return destino
    p = Path(nombre)
    k = 2
    while True:
        destino = carpeta / f"{p.stem} ({k}){p.suffix}"
        if not destino.exists():
            return destino
        k += 1


def _mover(src, dst):
    """Mueve sin pisar nada. Si es otra unidad (la papelera puede estar en otro disco), copia, verifica el tamaño y recién ahí quita el original."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        raise FileExistsError(str(dst))
    try:
        os.replace(src, dst)
        return
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
    tmp = dst.with_name(".tmp_" + dst.name)
    try:
        shutil.copy2(src, tmp)
        if tmp.stat().st_size != Path(src).stat().st_size:
            raise OSError("la copia quedó incompleta")
        os.replace(tmp, dst)
        try:
            os.unlink(src)
        except OSError:
            dst.unlink(missing_ok=True)                 # no se pudo quitar el original: se deshace la copia, nada queda duplicado
            raise
    finally:
        tmp.unlink(missing_ok=True)


def _escribir_registro(ruta, reg):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(reg, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, ruta)


def _verificar_igual(a_ruta, mtime_ns, tam):
    try:
        st = os.stat(a_ruta)
    except OSError:
        return False
    return st.st_mtime_ns == mtime_ns and st.st_size == tam


def _con_marca(src):
    """Estado de bloqueo (None si está libre): se vuelve a mirar justo antes de mover, sin usar lo recordado."""
    return engine.estado_bloqueo(src, forzar=True)


def _en_obsoleta(root, p):
    """¿El archivo está dentro de una carpeta obsoleta (de cualquiera de las carpetas del portal)?"""
    for _l, base in engine.roots_list(root):
        try:
            rel = Path(p).relative_to(base)
        except ValueError:
            continue
        return any(engine.es_carpeta_obsoleta(x) for x in rel.parts[:-1])
    return False


def ejecutar(root, usuario, acciones=None, decisiones=None, dry_run=True, ahora=None):
    """Ejecuta (o simula) la limpieza.
    acciones:   ids a ejecutar (los del análisis). None = todas las que van a OBSOLETO (revisiones y duplicados idénticos);
                lo que va a la papelera (más de 10 años) solo se hace si su id viene en la lista.
    decisiones: [{"id": caso, "mantener": [rutas relativas]}  |  {"id": caso, "ignorar": true}]
                lo que no se mantiene va a OBSOLETO. Un caso sin decisión no se toca.
    Antes de tocar nada se vuelve a analizar: lo que cambió desde que la persona miró la pantalla no se ejecuta."""
    res = analizar(root, forzar=True, ahora=ahora)
    todas = {a["id"]: a for a in res["acciones"]}
    venc = {v["id"]: v for v in res["vencidos"]}
    exc = {x["id"]: x for x in res.get("excedentes", [])}
    confl = {c["id"]: c for c in res["conflictos"]}
    salida = {"dry_run": bool(dry_run), "liberado_bytes": 0, "moved": [], "vencidos": [], "decididos": [], "ignorados": [], "omitidos": [], "errores": [], "limpieza": None}
    if acciones is None:
        elegidas, a_papelera = list(todas.values()), []
    else:
        pedidas = {str(i) for i in acciones}
        elegidas = [a for i, a in todas.items() if i in pedidas]
        a_papelera = [v for i, v in venc.items() if i in pedidas] + [x for i, x in exc.items() if i in pedidas]
        for i in sorted(pedidas - set(todas) - set(venc) - set(exc)):
            salida["omitidos"].append({"id": i, "motivo": "ya cambió desde que lo viste: volvé a analizar"})
    tareas = [("accion", a) for a in elegidas]
    for dec in decisiones or []:
        c = confl.get(dec.get("id"))
        if c is None:
            salida["omitidos"].append({"id": dec.get("id"), "motivo": "ese caso ya cambió o ya se resolvió: volvé a analizar"})
            continue
        if dec.get("ignorar"):
            salida["ignorados"].append(c)
            continue
        rels = {f["rel"]: f for f in c["archivos"]}
        pedidos = list(dec.get("mantener") or [])
        mantener = [m for m in dict.fromkeys(pedidos) if m in rels]
        if not mantener or len(mantener) != len(set(pedidos)):
            salida["omitidos"].append({"id": c["id"], "motivo": "elegí cuál mantener (uno de los archivos de ese caso)"})
            continue
        if len(mantener) >= len(rels):
            salida["omitidos"].append({"id": c["id"], "motivo": "al menos uno tiene que ir a OBSOLETO (para dejar todos como están usá «Mantener todos»)"})
            continue
        quedan = ", ".join(rels[m]["nombre"] for m in mantener)
        for rel, f in rels.items():
            if rel not in mantener:
                tareas.append(("decision", {"id": c["id"], "file": rel, "ruta": f["ruta"], "ns": f["ns"], "tam": f["tam"], "keep": quedan,
                                            "motivo": "lo elegiste vos", "tipo": "decision"}))
    drive_escribe = _drive_escribe()
    if dry_run:
        if not drive_escribe:
            for k, a in [t for t in tareas if engine.es_de_drive(t[1]["ruta"])]:
                salida["omitidos"].append({"id": a.get("id", ""), "file": a["file"], "motivo": _MOTIVO_SIN_ESCRITURA})
            for v in [v for v in a_papelera if engine.es_de_drive(v["ruta"])]:
                salida["omitidos"].append({"id": v["id"], "file": v["file"], "motivo": _MOTIVO_SIN_ESCRITURA})
            tareas = [t for t in tareas if not engine.es_de_drive(t[1]["ruta"])]
            a_papelera = [v for v in a_papelera if not engine.es_de_drive(v["ruta"])]
        for k, a in tareas:
            salida["decididos" if k == "decision" else "moved"].append({"file": a["file"], "keep": a["keep"], "overwrote": False, "motivo": a["motivo"], "tipo": a["tipo"]})
        salida["vencidos"] = [{"file": v["file"], "modificado": v["modificado"], "anios": v.get("anios"), "tipo": v["tipo"], "tam": v["tam"]} for v in a_papelera]
        salida["liberado_bytes"] = sum(v["tam"] for v in a_papelera)
        salida["ignorados"] = [{"id": c["id"], "carpeta": c["carpeta"]} for c in salida["ignorados"]]
        return salida
    sello = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    reg = {"sello": sello, "usuario": usuario, "cuando": dt.datetime.now().isoformat(timespec="seconds"), "operaciones": [], "revertida": None}
    try:
        for k, a in tareas:
            src = Path(a["ruta"])
            if engine.es_de_drive(src):
                if not drive_escribe:
                    salida["omitidos"].append({"id": a.get("id", ""), "file": a["file"], "motivo": _MOTIVO_SIN_ESCRITURA})
                    continue
                try:
                    op = _obsoleto_drive(a)
                    reg["operaciones"].append(op)
                    salida["decididos" if k == "decision" else "moved"].append({"file": a["file"], "keep": a["keep"], "overwrote": False, "motivo": a["motivo"],
                                                                              "tipo": a["tipo"], "destino": op["dst"]})
                except Exception as e:
                    salida["errores"].append({"file": a["file"], "motivo": _porque(e)})
                continue
            try:
                if not src.exists():
                    raise FileNotFoundError("ya no está")
                if not _verificar_igual(src, a["ns"], a["tam"]):
                    raise ValueError("cambió desde que lo viste")
                est = _con_marca(src)
                if est:
                    raise PermissionError(engine.motivo_bloqueo(est))
                if a.get("keep_ruta") and not _verificar_igual(a["keep_ruta"], a["keep_ns"], a["keep_tam"]):
                    raise ValueError(f"el que tenía que quedar ({a['keep']}) cambió o ya no está: no se movió nada")
                carpeta, nueva = _destino_obsoleto(src.parent)
                dst = _libre(carpeta, src.name)
                _mover(src, dst)
                reg["operaciones"].append({"op": "obsoleto", "src": str(src), "dst": str(dst), "carpeta_creada": str(carpeta) if nueva else None})
                salida["decididos" if k == "decision" else "moved"].append({"file": a["file"], "keep": a["keep"], "overwrote": False, "motivo": a["motivo"],
                                                                          "tipo": a["tipo"], "destino": str(dst)})
            except Exception as e:
                salida["errores"].append({"file": a["file"], "motivo": _porque(e)})
        limite = _fecha_limite(ahora or dt.datetime.now())
        for v in a_papelera:
            src = Path(v["ruta"])
            if engine.es_de_drive(src):
                if not drive_escribe:
                    salida["omitidos"].append({"id": v["id"], "file": v["file"], "motivo": _MOTIVO_SIN_ESCRITURA})
                    continue
                try:
                    if v["tipo"] == "vencido":
                        fecha = dt.datetime.fromtimestamp(v["ns"] / 1e9)
                        if not (FECHA_MINIMA_CONFIABLE <= fecha < limite):
                            raise ValueError(f"no tiene más de {ANIOS_VENCIMIENTO} años")
                    op = _papelera_drive(v, sello)
                    reg["operaciones"].append(op)
                    salida["vencidos"].append({"file": v["file"], "modificado": v["modificado"], "anios": v.get("anios"), "tipo": v["tipo"], "tam": v["tam"], "papelera": op["dst"]})
                except Exception as e:
                    salida["errores"].append({"file": v["file"], "motivo": _porque(e)})
                continue
            try:
                if not src.exists():
                    raise FileNotFoundError("ya no está")
                if not _verificar_igual(src, v["ns"], v["tam"]):
                    raise ValueError("cambió desde que lo viste")
                if not _en_obsoleta(root, src):
                    raise ValueError("ya no está en una carpeta obsoleta")
                if v["tipo"] == "vencido":
                    fecha = dt.datetime.fromtimestamp(v["ns"] / 1e9)
                    if not (FECHA_MINIMA_CONFIABLE <= fecha < limite):
                        raise ValueError(f"no tiene más de {ANIOS_VENCIMIENTO} años")
                est = _con_marca(src)
                if est:
                    raise PermissionError(engine.motivo_bloqueo(est))
                dst = _libre((_destino_papelera(sello, v["file"])).parent, _destino_papelera(sello, v["file"]).name)
                _mover(src, dst)
                reg["operaciones"].append({"op": "papelera", "src": str(src), "dst": str(dst), "carpeta_creada": None})
                salida["vencidos"].append({"file": v["file"], "modificado": v["modificado"], "anios": v.get("anios"), "tipo": v["tipo"], "tam": v["tam"], "papelera": str(dst)})
                salida["liberado_bytes"] += v["tam"]
            except Exception as e:
                salida["errores"].append({"file": v["file"], "motivo": _porque(e)})
        hechos = []
        for c in salida["ignorados"]:
            try:
                _marcar_ignorado(c, usuario)
                hechos.append({"id": c["id"], "carpeta": c["carpeta"]})
            except Exception as e:
                salida["errores"].append({"file": c["carpeta"], "motivo": _porque(e)})
        salida["ignorados"] = hechos
    finally:
        if reg["operaciones"]:
            _escribir_registro(settings.limpiezas_dir / f"{sello}.json", reg)
            salida["limpieza"] = sello
        engine.invalidate_scan()
        invalidar()
    return salida


_MOTIVO_SIN_ESCRITURA = "está en Google Drive y la edición de Google está apagada (GOOGLE_ESCRIBIR=1 en el .env para hacerlo desde el portal): no se movió"


def _drive_escribe():
    from . import google_drive as G
    return _drive_activo() and G.escritura_habilitada()


def _nombre_libre_drive(G, carpeta_id, nombre):
    """El nombre tal cual si en esa carpeta de Drive no hay otro igual; si no, «nombre (2)», «nombre (3)»…"""
    if not G.buscar_en_carpeta(carpeta_id, nombre):
        return nombre
    p = Path(nombre)
    base, ext = (p.stem, p.suffix) if p.suffix.lower() in PLANILLAS else (nombre, "")
    k = 2
    while G.buscar_en_carpeta(carpeta_id, f"{base} ({k}){ext}"):
        k += 1
    return f"{base} ({k}){ext}"


def _comprobar_drive(G, m, ns):
    """Justo antes de mover: sigue en la misma carpeta y sin cambios desde el análisis (se vuelve a preguntar a Drive, sin usar lo recordado)."""
    info = G.info_archivo(m["id"])
    if info["trashed"] or m["padre"] not in info["parents"]:
        raise FileNotFoundError("ya no está")
    if _ns_de(G.metadatos(m["id"])["modified"]) != ns:
        raise ValueError("cambió desde que lo viste")


def _obsoleto_drive(a):
    """Pasa una planilla de Drive a la carpeta de obsoletos de su carpeta (la crea si no hay). -> operación para el registro."""
    from . import google_drive as G
    src = Path(a["ruta"])
    m = _drive_de(src)
    if m["ns"] != a["ns"]:
        raise ValueError("cambió desde que lo viste")
    _comprobar_drive(G, m, a["ns"])
    if a.get("keep_ruta"):
        try:
            k = _drive_de(a["keep_ruta"]) if engine.es_de_drive(a["keep_ruta"]) else None
        except FileNotFoundError:
            k = None
        if engine.es_de_drive(a["keep_ruta"]) and (k is None or k["ns"] != a["keep_ns"]):
            raise ValueError(f"el que tenía que quedar ({a['keep']}) cambió o ya no está: no se movió nada")
    destino, _ = _destino_obsoleto(src.parent)
    dest_id = _DRV["carpetas"].get(str(destino)) or G.carpeta(m["padre"], destino.name)
    creada = None
    if not dest_id:
        dest_id = creada = G.carpeta(m["padre"], destino.name, crear=True)
        _DRV["carpetas"][str(destino)] = dest_id
    nombre = _nombre_libre_drive(G, dest_id, m["nombre"])
    G.mover(m["id"], m["padre"], dest_id, nombre if nombre != m["nombre"] else None)
    vista = nombre + (GSHEET if src.suffix.lower() == GSHEET else "")
    return {"op": "obsoleto", "src": str(src), "dst": str(destino / vista), "carpeta_creada": str(destino) if creada else None,
            "drive": {"id": m["id"], "de": m["padre"], "a": dest_id, "nombre": m["nombre"], "nombre_nuevo": nombre if nombre != m["nombre"] else None,
                      "carpeta_creada_id": creada}}


def _papelera_drive(v, sello):
    """Lleva una planilla de una carpeta de obsoletos de Drive a «Papelera SERVPORT/<limpieza>» en la misma unidad (no a la papelera de Google)."""
    from . import google_drive as G
    src = Path(v["ruta"])
    m = _drive_de(src)
    if m["ns"] != v["ns"]:
        raise ValueError("cambió desde que lo viste")
    rel = Path(v["file"]).parts
    if not any(engine.es_carpeta_obsoleta(x) for x in rel[:-1]):
        raise ValueError("ya no está en una carpeta obsoleta")
    _comprobar_drive(G, m, v["ns"])
    unidad = _DRV["carpetas"].get(str(engine.drive_base()))
    pap = G.carpeta(unidad, engine.PAPELERA_DRIVE, crear=True)
    dest_id = G.carpeta(pap, sello, crear=True)
    nombre = _nombre_libre_drive(G, dest_id, m["nombre"])
    G.mover(m["id"], m["padre"], dest_id, nombre if nombre != m["nombre"] else None)
    return {"op": "papelera", "src": str(src), "dst": f"Google Drive: {settings.google_unidad}/{engine.PAPELERA_DRIVE}/{sello}/{nombre}", "carpeta_creada": None,
            "drive": {"id": m["id"], "de": m["padre"], "a": dest_id, "nombre": m["nombre"], "nombre_nuevo": nombre if nombre != m["nombre"] else None,
                      "carpeta_creada_id": None}}


def _deshacer_drive(o):
    """Devuelve a su carpeta un archivo que la limpieza movió en Drive (y le devuelve el nombre si se lo cambió)."""
    from . import google_drive as G
    d = o["drive"]
    info = G.info_archivo(d["id"])
    if info["trashed"] or d["a"] not in info["parents"]:
        raise FileNotFoundError("ya no está donde se había movido")
    if G.buscar_en_carpeta(d["de"], d["nombre"]):
        raise FileExistsError("ya hay otro archivo con ese nombre en su carpeta original")
    G.mover(d["id"], d["a"], d["de"], d["nombre"] if d.get("nombre_nuevo") else None)
    if d.get("carpeta_creada_id") and not G.tiene_contenido(d["carpeta_creada_id"]):
        G.a_la_papelera(d["carpeta_creada_id"])


def _destino_papelera(sello, rel):
    partes = [x for x in re.split(r"[\\/]+", rel.replace("@", "extra_", 1)) if x not in ("", ".", "..")]
    return settings.papelera_dir / sello / Path(*partes)


def _porque(e):
    from . import google_drive as G
    if isinstance(e, G.NoConfigurado):
        return "la edición de Google Drive está apagada o sin credenciales: " + str(e)
    if isinstance(e, G.ConflictoEdicion) or (isinstance(e, (LookupError, RuntimeError)) and "Google" in str(e)):
        return str(e)[:200]
    if isinstance(e, FileNotFoundError):
        return "ya no está"
    if isinstance(e, PermissionError):
        return str(e) if str(e).startswith("abierto por otra persona") else "sin permiso o abierto por otra persona"
    if isinstance(e, (ValueError, FileExistsError)):
        return str(e)
    return f"no se pudo ({type(e).__name__})"


def _marcar_ignorado(c, usuario):
    from .db import connect
    con = connect()
    try:
        con.execute("INSERT OR REPLACE INTO limpieza_ignorados(clave, por, cuando, detalle) VALUES(?,?,?,?)",
                    (_clave_ignorado(c), usuario, dt.datetime.now().isoformat(timespec="seconds"), c["carpeta"]))
        con.commit()
    finally:
        con.close()


# ---------------------------------------------------------------- deshacer
def limpiezas_recientes(n=8):
    out = []
    d = settings.limpiezas_dir
    if not d.exists():
        return out
    for f in sorted(d.glob("*.json"), reverse=True)[:n]:
        try:
            r = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        ops = r.get("operaciones", [])
        out.append({"limpieza": r.get("sello", f.stem), "usuario": r.get("usuario", ""), "cuando": r.get("cuando", ""),
                    "obsoleto": sum(1 for o in ops if o["op"] == "obsoleto"), "papelera": sum(1 for o in ops if o["op"] == "papelera"),
                    "revertida": r.get("revertida")})
    return out


def deshacer(sello, usuario):
    """Devuelve cada archivo a donde estaba (sin pisar nada que haya aparecido ahí mientras tanto)."""
    if not re.fullmatch(r"\d{8}_\d{6}", str(sello)):
        raise ValueError("Esa limpieza no existe.")
    f = settings.limpiezas_dir / f"{sello}.json"
    if not f.exists():
        raise LookupError("Esa limpieza no existe.")
    reg = json.loads(f.read_text(encoding="utf-8"))
    if reg.get("revertida"):
        raise ValueError("Esa limpieza ya se deshizo.")
    vueltos, errores = 0, []
    for o in reversed(reg["operaciones"]):
        src, dst = Path(o["src"]), Path(o["dst"])
        if o.get("drive"):
            try:
                _deshacer_drive(o)
                vueltos += 1
            except Exception as e:
                errores.append({"file": _rel(settings.docs_root, src), "motivo": _porque(e)})
            continue
        try:
            if not dst.exists():
                raise FileNotFoundError("ya no está donde se había movido")
            if src.exists():
                raise FileExistsError("ya hay otro archivo con ese nombre en su carpeta original")
            _mover(dst, src)
            vueltos += 1
            c = o.get("carpeta_creada")
            if c and Path(c).is_dir() and not any(Path(c).iterdir()):
                Path(c).rmdir()
        except Exception as e:
            errores.append({"file": str(src), "motivo": _porque(e)})
    if not errores:
        reg["revertida"] = {"por": usuario, "cuando": dt.datetime.now().isoformat(timespec="seconds")}
        _escribir_registro(f, reg)
    engine.invalidate_scan()
    invalidar()
    return {"vueltos": vueltos, "errores": errores, "limpieza": sello, "completa": not errores}


# ---------------------------------------------------------------- ver un caso: diferencias y descarga
def _celdas(rutas):
    rutas = list(rutas)
    locales = [r for r in rutas if not engine.es_de_drive(r)]
    data, _err = engine.index_files(locales) if locales else ({}, {})
    for r in rutas:
        if engine.es_de_drive(r):
            try:
                data[r] = _celdas_drive(Archivo(r, r.name, r.suffix.lower(), 0, 0, False))[0]
            except Exception:
                pass
    return data


def _coord(c):
    from openpyxl.utils.cell import column_index_from_string, coordinate_from_string
    col, fila = coordinate_from_string(c)
    return fila, column_index_from_string(col)


def comparar(root, conflicto_id, max_dif=200):
    """Qué cambia entre los archivos de un caso: celdas distintas y una vista de las primeras filas de cada uno."""
    res = analizar(root)
    c = next((x for x in res["conflictos"] if x["id"] == conflicto_id), None)
    if c is None:
        raise LookupError("Ese caso ya cambió o se resolvió: volvé a analizar.")
    out = {"id": c["id"], "archivos": [], "diferencias": [], "total_diferencias": 0, "comparable": c["comparable"], "nota": ""}
    if not c["comparable"]:
        out["archivos"] = [{"rel": f["rel"], "nombre": f["nombre"], "hojas": [], "vista": []} for f in c["archivos"]]
        out["nota"] = "Estos archivos no son planillas: no se puede mostrar su contenido. Abrilos para decidir."
        return out
    rutas = [Path(f["ruta"]) for f in c["archivos"]]
    data = _celdas(rutas)
    if any(r not in data for r in rutas):
        out["nota"] = "No se pudo leer alguno de los archivos para compararlos. Abrilos para decidir."
    mapas = []
    for f, r in zip(c["archivos"], rutas):
        cells = data.get(r) or []
        mapa = {(s, co): _norm_texto(t) for s, co, t in cells}
        mapas.append(mapa)
        hojas = []
        for s, _co, _t in cells:
            if s not in hojas:
                hojas.append(s)
        vista = []
        if hojas:
            filas = {}
            for s, co, t in cells:
                if s == hojas[0]:
                    fila, col = _coord(co)
                    if fila <= 15 and col <= 8:
                        filas.setdefault(fila, {})[col] = t[:60]
            for fila in sorted(filas):
                vista.append([filas[fila].get(col, "") for col in range(1, 9)])
        out["archivos"].append({"rel": f["rel"], "nombre": f["nombre"], "hojas": hojas[:10], "vista": vista, "hoja_vista": hojas[0] if hojas else ""})
    claves = set()
    for m in mapas:
        claves |= set(m)
    difs = []
    for k in claves:
        vals = [m.get(k, "") for m in mapas]
        if len(set(vals)) > 1:
            difs.append((k, vals))
    difs.sort(key=lambda kv: (kv[0][0], *_coord(kv[0][1])))
    out["total_diferencias"] = len(difs)
    out["diferencias"] = [{"hoja": k[0], "celda": k[1], "valores": [v[:80] for v in vals]} for k, vals in difs[:max_dif]]
    if not difs and not out["nota"]:
        out["nota"] = "Las celdas son iguales: tienen la misma fecha de modificación (o difieren en algo que no son celdas, como la hoja «Control de cambios»)."
    return out


def archivo(root, rel):
    """Contenido de un archivo para abrirlo desde la pantalla (solo los que están dentro de las carpetas del portal)."""
    if not rel or "\x00" in rel:
        raise ValueError("Falta elegir el archivo.")
    p = engine.from_rel(root, rel)
    if engine.es_de_drive(p):                           # en Google Drive: se abre en el navegador
        url = _url_drive(p)
        if not url:
            raise LookupError("Ese archivo de Google Drive ya no está en el último análisis: volvé a analizar.")
        return {"name": p.name, "url": url, "ruta": rel}
    real = Path(os.path.realpath(p))
    bases = [Path(os.path.realpath(b)) for _l, b in engine.roots_list(root)]
    if not any(real == b or b in real.parents for b in bases):
        raise ValueError("Ese archivo está fuera de las carpetas del portal.")
    if not real.is_file():
        raise LookupError("El archivo ya no está.")
    if real.stat().st_size > MAX_DESCARGA:
        raise ValueError(f"El archivo es muy grande para abrirlo desde acá ({real.stat().st_size // (1024 * 1024)} MB): abrilo desde su ruta.")
    import base64
    return {"name": real.name, "base64": base64.b64encode(real.read_bytes()).decode("ascii"), "ruta": str(p)}
