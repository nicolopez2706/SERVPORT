"""Facturación: control entre las facturas reales de proveedores (carpeta FACTURAS_ROOT de Z:) y lo cargado en Magnus (export que sube la persona).

  Control del mes  export de Magnus + carpeta del mes -> qué falta cargar, qué está mal cargado, qué está en Magnus sin archivo.
  Punteo           una lista de facturas del período de IVA -> ¿IVA, jurisdicción de IIBB y demás coinciden con la factura real?
  Buscar           rastrea una factura por proveedor, número, CUIT o importe, en las carpetas ya leídas y en los controles.
  Nombres          propone «Razón social - fecha» para los archivos; lo confirma una persona, queda copia de respaldo y se puede deshacer.

Reglas:
  - Magnus no se toca nunca. La carpeta de facturas solo se lee, salvo al cambiar nombres, que lo confirma una persona y está bloqueado con READ_ONLY=1.
  - Las facturas se leen EN ESTA PC (facturacion_leer.py). Ningún dato de facturas va a n8n ni a un servicio de inteligencia artificial, y la auditoría guarda solo cantidades.
  - Leer cientos de archivos tarda: corre en segundo plano con su tarjeta de avance, se puede cancelar y lo ya leído queda guardado (solo se vuelve a leer lo que cambió)."""
import base64
import binascii
import hashlib
import json
import os
import re
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path, PurePosixPath

from . import facturacion_control as C
from . import facturacion_excel as X
from . import facturacion_leer as L
from . import facturacion_magnus as M
from . import progreso, services
from .config import settings
from .db import connect
from .permissions import can, require

MAX_ARCHIVOS = 4000
MAX_CARPETAS = 800
MIME = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".tif": "image/tiff", ".tiff": "image/tiff"}      # propia: la tabla de tipos de Windows puede venir cambiada
PROHIBIDOS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVADOS = {"CON", "PRN", "AUX", "NUL"} | {f"{a}{n}" for a in ("COM", "LPT") for n in range(1, 10)}
_TRABAJO = threading.Lock()              # un control o una lectura a la vez: leen la misma carpeta de red

SCHEMA = """
CREATE TABLE IF NOT EXISTS fact_ajustes (clave TEXT PRIMARY KEY, valor TEXT NOT NULL, por TEXT NOT NULL, en TEXT NOT NULL);
-- razón social de cada CUIT, aprendida de los exports de Magnus (para nombrar archivos y mostrar siempre el mismo nombre)
CREATE TABLE IF NOT EXISTS fact_proveedores (cuit TEXT PRIMARY KEY, razon TEXT NOT NULL, en TEXT NOT NULL);
-- lo que se leyó de cada archivo: se reusa mientras el archivo no cambie
CREATE TABLE IF NOT EXISTS fact_docs (
  rel TEXT PRIMARY KEY, carpeta TEXT NOT NULL, tam INTEGER NOT NULL, mtime INTEGER NOT NULL, version INTEGER NOT NULL, ocr INTEGER NOT NULL DEFAULT 0,
  sin_ocr INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '', datos TEXT NOT NULL DEFAULT '[]', leido TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_fact_docs ON fact_docs(carpeta);
CREATE TABLE IF NOT EXISTS fact_controles (
  id INTEGER PRIMARY KEY AUTOINCREMENT, tipo TEXT NOT NULL, periodo TEXT NOT NULL, carpetas TEXT NOT NULL, subcarpetas INTEGER NOT NULL DEFAULT 1, estado TEXT NOT NULL,
  mensaje TEXT NOT NULL DEFAULT '', listado TEXT NOT NULL DEFAULT '', magnus TEXT NOT NULL DEFAULT '{}', export TEXT NOT NULL DEFAULT '', resumen TEXT NOT NULL DEFAULT '{}',
  avisos TEXT NOT NULL DEFAULT '[]', anterior TEXT NOT NULL DEFAULT '', creado_por TEXT NOT NULL, creado TEXT NOT NULL, terminado TEXT
);
CREATE TABLE IF NOT EXISTS fact_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT, control_id INTEGER NOT NULL REFERENCES fact_controles(id) ON DELETE CASCADE, orden INTEGER NOT NULL, estado TEXT NOT NULL,
  clave TEXT NOT NULL, datos TEXT NOT NULL, revisado_por TEXT, revisado TEXT, nota TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_fact_items ON fact_items(control_id, orden);
CREATE TABLE IF NOT EXISTS fact_renombres (
  id INTEGER PRIMARY KEY AUTOINCREMENT, lote TEXT NOT NULL, viejo TEXT NOT NULL, nuevo TEXT NOT NULL, sha TEXT NOT NULL, respaldo TEXT NOT NULL, por TEXT NOT NULL, en TEXT NOT NULL,
  deshecho_por TEXT, deshecho TEXT
);
CREATE INDEX IF NOT EXISTS ix_fact_renombres ON fact_renombres(lote);
"""


# ------------------------------------------------------------------ carpeta de facturas
def _raiz():
    r = settings.facturas_root
    if not r:
        raise ValueError("Todavía no está configurada la carpeta de facturas: Sistemas tiene que poner su ruta en FACTURAS_ROOT (archivo .env) y reiniciar el portal.")
    p = Path(r)
    if not p.is_dir():
        raise ValueError(f"No se encuentra la carpeta de facturas ({r}). ¿Está conectada la unidad de red?")
    return p


def _rel(rel):
    """Ruta relativa segura: nunca sale de la carpeta de facturas."""
    if not isinstance(rel, str) or "\x00" in rel or len(rel) > 500:
        raise ValueError("La carpeta o el archivo elegido no es válido.")
    partes = [p for p in rel.replace("\\", "/").split("/") if p not in ("", ".")]
    if any(p == ".." or ":" in p for p in partes):
        raise ValueError("Esa ruta está fuera de la carpeta de facturas.")
    return "/".join(partes)


def _ruta(rel):
    raiz = _raiz()
    p = raiz.joinpath(*_rel(rel).split("/")) if _rel(rel) else raiz
    real, base = os.path.realpath(p), os.path.realpath(raiz)
    if real != base and not real.startswith(base.rstrip("\\/") + os.sep):       # un acceso o vínculo que lleva a otro lado
        raise ValueError("Esa ruta está fuera de la carpeta de facturas.")
    return p


def _error_red(e):
    return "Windows no dejó abrir el archivo (sin permiso o abierto por otra persona)." if isinstance(e, PermissionError) else \
        "El archivo ya no está en la carpeta." if isinstance(e, FileNotFoundError) else f"No se pudo leer de la red ({type(e).__name__})."


_MES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
_MES_LARGO = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"]


def nombre_mes(periodo):
    a, m = periodo.split("-")
    return f"{_MES_LARGO[int(m) - 1]} {a}"


def periodo_de(rel):
    """Período AAAA-MM que nombra una carpeta («2026/11 Noviembre», «11-2026», «NOV 26», «202611»). None si no se entiende."""
    t = L.llano(rel).lower()
    anio = mes = None
    m = re.search(r"(?<!\d)(20\d{2})[ _.\-/]?(0[1-9]|1[0-2])(?!\d)", t) or None
    if m:
        anio, mes = int(m.group(1)), int(m.group(2))
    else:
        m = re.search(r"(?<!\d)(0?[1-9]|1[0-2])[ _.\-/]?(20\d{2}|2\d)(?!\d)", t)
        if m:
            mes, anio = int(m.group(1)), int(m.group(2)) % 100 + 2000
    pal = re.findall(r"(?<![a-z])(ene|feb|mar|abr|may|jun|jul|ago|sep|set|oct|nov|dic)(?:[a-z]*)(?![a-z])", t.rsplit("/", 1)[-1]) or re.findall(r"(?<![a-z])(ene|feb|mar|abr|may|jun|jul|ago|sep|set|oct|nov|dic)(?:[a-z]*)", t)
    if pal:
        mes = _MES.index("sep" if pal[0] == "set" else pal[0]) + 1
        if anio is None:
            y = re.findall(r"(?<!\d)(20\d{2})(?!\d)", t) or re.findall(r"(?<!\d)(2\d)(?!\d)", t)
            anio = int(y[-1]) % 100 + 2000 if y else None
    elif anio is None:                               # «2026/11»
        y, n = re.findall(r"(?<!\d)(20\d{2})(?!\d)", t), re.fullmatch(r"(0?[1-9]|1[0-2])\D*", t.rsplit("/", 1)[-1])
        if y and n:
            anio, mes = int(y[-1]), int(n.group(1))
    return f"{anio}-{mes:02d}" if anio and mes else None


def carpetas(u, periodo=""):
    """Subcarpetas (hasta 3 niveles) para elegir, y cuál parece ser la del período."""
    require(u, "fact_ver")
    raiz = _raiz()
    out, pend, cortado = [], [("", raiz, 0)], False
    while pend:
        rel, p, nivel = pend.pop(0)
        if len(out) >= MAX_CARPETAS:
            cortado = True
            break
        if rel:
            out.append({"rel": rel, "nivel": nivel, "periodo": periodo_de(rel)})
        if nivel >= 3:
            continue
        try:
            with os.scandir(p) as it:
                hijos = sorted((e.name for e in it if not e.name.startswith((".", "~", "$")) and e.is_dir()), key=str.lower)
        except OSError:
            continue
        pend.extend((f"{rel}/{h}" if rel else h, p / h, nivel + 1) for h in hijos)
    out.sort(key=lambda c: [x.lower() for x in c["rel"].split("/")])
    sug = next((c["rel"] for c in out if periodo and c["periodo"] == periodo), None)
    return {"raiz": str(raiz), "carpetas": out, "sugerida": sug, "cortado": cortado}


def _listar(rels, subcarpetas=True):
    """[(rel, tamaño, fecha de modificación)] de los archivos que pueden ser facturas."""
    out, vistos, cortado = [], set(), False
    for rel in rels:
        base = _ruta(rel)
        if not base.is_dir():
            raise ValueError(f"No se encuentra la carpeta «{_rel(rel) or base}».")
        pend = [(_rel(rel), base)]
        while pend:
            r, p = pend.pop()
            try:
                with os.scandir(p) as it:
                    for e in it:
                        if e.name.startswith((".", "~", "$")):
                            continue
                        x = f"{r}/{e.name}" if r else e.name
                        if e.is_dir():
                            if subcarpetas:
                                pend.append((x, p / e.name))
                        elif Path(e.name).suffix.lower() in L.EXTS and x not in vistos:
                            vistos.add(x)
                            st = e.stat()
                            out.append((x, st.st_size, st.st_mtime_ns))
            except OSError as e:
                raise ValueError(f"No se pudo abrir la carpeta «{r or base}»: {_error_red(e)}")
            if len(out) > MAX_ARCHIVOS:
                cortado, pend = True, []
    out.sort(key=lambda x: x[0].lower())
    return out[:MAX_ARCHIVOS], cortado


# ------------------------------------------------------------------ ajustes
DEFECTO = {**C.AJUSTES, "formato_fecha": "DD-MM-AAAA", "columnas": {}}


def ajustes(con=None):
    propio = con is None
    con = con or connect()
    try:
        r = dict(DEFECTO)
        for f in con.execute("SELECT clave, valor FROM fact_ajustes"):
            if f["clave"] in r:
                r[f["clave"]] = json.loads(f["valor"])
        return r
    finally:
        if propio:
            con.close()


def guardar_ajustes(u, b):
    require(u, "fact_config")
    nuevo = {}
    if "cuit_propio" in b:
        t = str(b["cuit_propio"] or "").strip()
        c = L.cuit(t)
        if t and not c:
            raise ValueError("Ese CUIT no es válido: tiene que tener 11 números y el último (verificador) no coincide. Revisalo.")
        nuevo["cuit_propio"] = c or ""
    if "nombres_propios" in b:
        t = re.sub(r"\s+", " ", str(b["nombres_propios"] or "")).strip()
        if len(re.sub(r"[^A-Za-z]", "", L.llano(t))) < 3 or len(t) > 200:
            raise ValueError("Escribí al menos un nombre de la empresa, como figura en las facturas (si son varios, separados con punto y coma).")
        nuevo["nombres_propios"] = t
    for k in ("codigo_propio", "codigo_otros"):
        if k in b:
            if not re.fullmatch(r"\d{1,4}", str(b[k]).strip()):
                raise ValueError("Los códigos de comprobante son números (por ejemplo 32 y 36).")
            nuevo[k] = int(str(b[k]).strip())
    if "tolerancia" in b:
        t = L.numero(b["tolerancia"])
        if t is None or not 0 <= t <= 1000:
            raise ValueError("La tolerancia de redondeo tiene que ser un importe entre 0 y 1000 pesos.")
        nuevo["tolerancia"] = max(t, 0.01)
    if "formato_fecha" in b:
        if b["formato_fecha"] not in ("DD-MM-AAAA", "AAAA-MM-DD"):
            raise ValueError("Elegí uno de los dos formatos de fecha.")
        nuevo["formato_fecha"] = b["formato_fecha"]
    if "columnas" in b:
        nuevo["columnas"] = _cols(b["columnas"])
    con = connect()
    try:
        final = {**ajustes(con), **nuevo}
        if final["codigo_propio"] == final["codigo_otros"]:
            raise ValueError("Los dos códigos de comprobante no pueden ser iguales.")
        for k, v in nuevo.items():
            con.execute("INSERT INTO fact_ajustes(clave,valor,por,en) VALUES(?,?,?,?) ON CONFLICT(clave) DO UPDATE SET valor=excluded.valor, por=excluded.por, en=excluded.en",
                        (k, json.dumps(v, ensure_ascii=False), u["email"], services.now()))
        services.audit(con, u["email"], "Cambió los ajustes de Facturación", "", ", ".join(sorted(nuevo)))
        con.commit()
    finally:
        con.close()
    return ver_ajustes(u)


def _cols(x):
    if not isinstance(x, dict):
        return {}
    return {k: str(v).strip()[:60] for k, v in x.items() if k in M.CAMPOS and str(v or "").strip()}


def ver_ajustes(u):
    require(u, "fact_ver")
    con = connect()
    try:
        r = ajustes(con)
        sug = {}
        if not r["cuit_propio"]:                     # a qué CUIT están hechas las facturas que nombran a la empresa: casi seguro es el propio
            rx = C.nombres_rx(r)
            for f in con.execute("SELECT datos FROM fact_docs WHERE error='' ORDER BY leido DESC LIMIT 400"):
                for d in json.loads(f["datos"]):
                    n = d["receptor"]["doc_nro"]
                    if d["receptor"]["doc_tipo"] == 80 and L.cuit(n) and rx and rx.search(L.llano(d.get("texto") or "")):
                        sug[n] = sug.get(n, 0) + 1
        mejor = max(sug, key=sug.get) if sug else ""
        return {"ajustes": r, "cuit_sugerido": mejor, "cuit_sugerido_n": sug.get(mejor, 0), "puede_editar": can(u["role"], "fact_config"),
                "campos": [{"id": k, "nombre": v[0]} for k, v in M.CAMPOS.items()], "raiz": settings.facturas_root, "lectores": L.estado_lectores(), "solo_lectura": settings.read_only}
    finally:
        con.close()


def _proveedores(con):
    return {r["cuit"]: r["razon"] for r in con.execute("SELECT cuit, razon FROM fact_proveedores")}


# ------------------------------------------------------------------ leer facturas (con lo ya leído guardado)
def _valida(f, tam, mt, hay_ocr):
    return f and f["tam"] == tam and f["mtime"] == mt and f["version"] == L.VERSION and not (f["sin_ocr"] and hay_ocr)


def _leer_uno(rel, cancelado):
    try:
        datos = _ruta(rel).read_bytes()
    except OSError as e:
        return {"error": _error_red(e), "temporal": True}
    except ValueError as e:
        return {"error": str(e), "temporal": True}
    try:
        return L.leer(datos, Path(rel).suffix, cancelado)
    except InterruptedError:
        raise
    except L.LecturaError as e:
        return {"error": str(e)}
    except Exception as e:                           # un archivo rarísimo no corta el control de los demás
        traceback.print_exc()
        return {"error": f"No se pudo leer ({type(e).__name__}). Abrilo y controlalo a mano."}


def leer_archivos(lista, tid=""):
    """Lee los archivos de la lista (o usa lo guardado) y devuelve [{"rel", "docs", "error", "sin_ocr"}] en el mismo orden. Muestra el avance en la tarea `tid`."""
    hay_ocr = bool(L.buscar_tesseract())
    con = connect()
    res, faltan = {}, []
    try:
        guard = {r["rel"]: r for r in con.execute("SELECT * FROM fact_docs")}
        for rel, tam, mt in lista:
            f = guard.get(rel)
            if _valida(f, tam, mt, hay_ocr):
                res[rel] = {"rel": rel, "docs": json.loads(f["datos"]), "error": f["error"], "sin_ocr": f["sin_ocr"]}
            else:
                faltan.append((rel, tam, mt))
        hechos = len(res)
        progreso.avanzar(tid, hecho=hechos, total=len(lista), etapa="Leyendo facturas" if faltan else "Todas las facturas ya estaban leídas")

        def cancelado():
            return bool(tid) and progreso.cancelada(tid)
        with ThreadPoolExecutor(max_workers=settings.fact_hilos, thread_name_prefix="facturas") as ex:
            fut = {ex.submit(_leer_uno, rel, cancelado): (rel, tam, mt) for rel, tam, mt in faltan}
            try:
                for f in as_completed(fut):
                    if cancelado():
                        raise progreso.Cancelada()
                    rel, tam, mt = fut[f]
                    try:
                        r = f.result()
                    except InterruptedError:
                        raise progreso.Cancelada()
                    x = {"rel": rel, "docs": r.get("docs", []), "error": r.get("error", ""), "sin_ocr": r.get("sin_ocr", 0)}
                    res[rel] = x
                    if not r.get("temporal"):        # un corte de red no se guarda: la próxima vez se intenta de nuevo
                        con.execute("INSERT OR REPLACE INTO fact_docs(rel,carpeta,tam,mtime,version,ocr,sin_ocr,error,datos,leido) VALUES(?,?,?,?,?,?,?,?,?,?)",
                                    (rel, str(PurePosixPath(rel).parent) if "/" in rel else "", tam, mt, L.VERSION, r.get("ocr", 0), x["sin_ocr"], x["error"], json.dumps(x["docs"], ensure_ascii=False), services.now()))
                        con.commit()
                    hechos += 1
                    progreso.avanzar(tid, hecho=hechos, total=len(lista))
            except BaseException:
                ex.shutdown(wait=False, cancel_futures=True)
                raise
        return [res[rel] for rel, _t, _m in lista]
    finally:
        con.close()


def _limpiar_borrados(con, rels, lista, subcarpetas):
    """Olvida lo leído de archivos que ya no están en esas carpetas (los movieron, los borraron o les cambiaron el nombre)."""
    hay = {x[0] for x in lista}
    for r in con.execute("SELECT rel, carpeta FROM fact_docs").fetchall():
        dentro = any(r["carpeta"] == b or (subcarpetas and (not b or r["carpeta"].startswith(b + "/"))) for b in rels)
        if dentro and r["rel"] not in hay:
            con.execute("DELETE FROM fact_docs WHERE rel=?", (r["rel"],))


def _lanzar(fn, *a):
    """Corre el trabajo por detrás. El candado ya está tomado: lo suelta el trabajo al terminar."""
    def corre():
        try:
            fn(*a)
        finally:
            _TRABAJO.release()
    if settings.fact_segundo_plano:
        threading.Thread(target=corre, daemon=True, name="facturacion").start()
    else:
        corre()


def _tomar():
    if not _TRABAJO.acquire(blocking=False):
        raise ValueError("Ya hay una lectura de facturas en marcha: esperá a que termine (el avance se ve abajo a la derecha).")


def leer_carpeta(u, b):
    """Lee una carpeta sin controlar nada: deja las facturas listas para buscarlas y para proponer nombres."""
    require(u, "fact_control")
    rels = _elegidas(b)
    sub = b.get("subcarpetas") is not False
    vista = "fact-nombres" if b.get("para") == "nombres" else "fact-buscar"
    _tomar()
    try:
        progreso.iniciar("fact-leer", "Lectura de facturas", etapa="Buscando archivos", vista=vista, cancelable=True, permiso="fact_control")
    except BaseException:
        _TRABAJO.release()
        raise

    def trabajo():
        try:
            lista, _c = _listar(rels, sub)
            r = leer_archivos(lista, "fact-leer")
            con = connect()
            try:
                _limpiar_borrados(con, rels, lista, sub)
                con.commit()
            finally:
                con.close()
            mal = sum(1 for x in r if x["error"])
            progreso.terminar("fact-leer", f"{len(r)} archivos" + (f", {mal} no se pudieron abrir" if mal else ""))
        except progreso.Cancelada:
            progreso.marcar_cancelado("fact-leer")
        except Exception as e:
            if not isinstance(e, ValueError):
                traceback.print_exc()
            progreso.fallar("fact-leer", "No se pudo leer la carpeta: fijate que la unidad de red esté conectada.")
    _lanzar(trabajo)
    return {"ok": True, "en_marcha": progreso.en_curso("fact-leer")}


def _elegidas(b):
    x = b.get("carpetas")
    if isinstance(x, str):
        x = [x]
    if not isinstance(x, list) or not x or len(x) > 12:
        raise ValueError("Elegí la carpeta de las facturas (hasta 12).")
    out = list(dict.fromkeys(_rel(r) for r in x))
    out = [r for r in out if not any(o != r and (not o or r.startswith(o + "/")) for o in out)] if b.get("subcarpetas") is not False else out
    for r in out:
        if not _ruta(r).is_dir():
            raise ValueError(f"No se encuentra la carpeta «{r}».")
    return out


# ------------------------------------------------------------------ controles
def _adjunto(a, que):
    if not isinstance(a, dict) or not a.get("base64"):
        raise ValueError(f"Falta el archivo: {que}.")
    s = str(a["base64"])
    if len(s) > M.MAX_BYTES * 4 // 3 + 100:
        raise ValueError(f"El archivo pesa más de {M.MAX_BYTES // 1048576} MB.")
    try:
        return re.split(r"[\\/]", str(a.get("name") or "listado"))[-1][:120], base64.b64decode(s)
    except (binascii.Error, ValueError):
        raise ValueError(f"El archivo llegó dañado: {que}.")


def _periodo(x):
    x = str(x or "").strip()
    if not re.fullmatch(r"20\d{2}-(0[1-9]|1[0-2])", x):
        raise ValueError("Elegí el mes (período) a controlar.")
    return x


def crear_control(u, b):
    """Empieza un control del mes o un punteo. Lo que se sube se entiende ya mismo (si algo está mal se avisa enseguida); las facturas se leen por detrás."""
    require(u, "fact_control")
    tipo = "punteo" if b.get("tipo") == "punteo" else "control"
    periodo = _periodo(b.get("periodo"))
    rels = _elegidas(b)
    aj = ajustes()
    cols = _cols(b.get("columnas"))
    nombre, datos = _adjunto(b.get("listado"), "el listado de facturas a puntear" if tipo == "punteo" else "el export de Magnus")
    cods = (aj["codigo_propio"], aj["codigo_otros"])
    mag = dict(M.leer(nombre, datos, cols, cods), a_mano=cols)
    exp = None
    if tipo == "punteo" and b.get("export"):
        n2, d2 = _adjunto(b["export"], "el export de Magnus")
        exp = M.leer(n2, d2, None, cods)
        nombre += f" + {n2}"
    _tomar()
    try:
        con = connect()
        try:
            for x in (mag, exp):
                if x and not x["arca"]:
                    for f in x["facturas"]:
                        if f["cuit"] and f["razon"]:
                            con.execute("INSERT INTO fact_proveedores(cuit,razon,en) VALUES(?,?,?) ON CONFLICT(cuit) DO UPDATE SET razon=excluded.razon, en=excluded.en", (f["cuit"], f["razon"], services.now()))
            if cols and b.get("recordar"):
                con.execute("INSERT INTO fact_ajustes(clave,valor,por,en) VALUES('columnas',?,?,?) ON CONFLICT(clave) DO UPDATE SET valor=excluded.valor, por=excluded.por, en=excluded.en",
                            (json.dumps(cols, ensure_ascii=False), u["email"], services.now()))
            cid = con.execute("INSERT INTO fact_controles(tipo,periodo,carpetas,subcarpetas,estado,listado,magnus,export,creado_por,creado) VALUES(?,?,?,?,?,?,?,?,?,?)",
                              (tipo, periodo, json.dumps(rels, ensure_ascii=False), int(b.get("subcarpetas") is not False), "leyendo", nombre, json.dumps(mag, ensure_ascii=False),
                               json.dumps(exp, ensure_ascii=False) if exp else "", u["email"], services.now())).lastrowid
            services.audit(con, u["email"], "Empezó un punteo de facturas" if tipo == "punteo" else "Empezó un control de facturas", f"FC{cid}", f"{periodo}: {len(mag['facturas'])} comprobantes en el listado")
            con.commit()
        finally:
            con.close()
        _iniciar_tarea(cid, tipo, periodo)
    except BaseException:
        _TRABAJO.release()
        raise
    _lanzar(_trabajar, cid)
    return {"id": cid}


def _iniciar_tarea(cid, tipo, periodo):
    progreso.iniciar(f"fact-{cid}", ("Punteo de facturas" if tipo == "punteo" else "Control de facturas") + f" · {nombre_mes(periodo)}", etapa="Buscando archivos",
                     vista="fact-punteo" if tipo == "punteo" else "fact-control", cancelable=True, permiso="fact_control")


def repetir(u, cid, b):
    """Vuelve a controlar: con las mismas carpetas (solo se lee lo nuevo) y, si se sube otro, con el export actualizado. Conserva lo que ya se marcó como resuelto."""
    require(u, "fact_control")
    aj = ajustes()
    con = connect()
    try:
        c = _fila(con, cid)
        if c["estado"] == "leyendo" and progreso.en_curso(f"fact-{cid}"):
            raise ValueError("Ese control todavía se está haciendo.")
        nuevo = None
        if b.get("listado"):
            nombre, datos = _adjunto(b["listado"], "el export de Magnus")
            nuevo = (nombre, M.leer(nombre, datos, _cols(b.get("columnas")) or json.loads(c["export"] or c["magnus"]).get("a_mano") or (aj["columnas"] if c["tipo"] == "control" else None), (aj["codigo_propio"], aj["codigo_otros"])))
        _tomar()
        try:
            if nuevo:
                # en un punteo con export aparte, lo que se actualiza es el export; la lista a puntear es la misma
                col = "export" if c["export"] else "magnus"
                con.execute(f"UPDATE fact_controles SET {col}=?, listado=? WHERE id=?", (json.dumps(nuevo[1], ensure_ascii=False), nuevo[0], cid))  # nosec B608
            con.execute("UPDATE fact_controles SET estado='leyendo', mensaje='', anterior=CASE WHEN resumen<>'{}' THEN resumen ELSE anterior END WHERE id=?", (cid,))
            services.audit(con, u["email"], "Repitió un control de facturas", f"FC{cid}", c["periodo"] + (" con un export nuevo" if nuevo else ""))
            con.commit()
            _iniciar_tarea(cid, c["tipo"], c["periodo"])
        except BaseException:
            _TRABAJO.release()
            raise
    finally:
        con.close()
    _lanzar(_trabajar, cid)
    return {"id": cid}


def _trabajar(cid):
    tid = f"fact-{cid}"
    con = connect()
    try:
        c = con.execute("SELECT * FROM fact_controles WHERE id=?", (cid,)).fetchone()
        rels, sub = json.loads(c["carpetas"]), bool(c["subcarpetas"])
        lista, cortado = _listar(rels, sub)
        archivos = leer_archivos(lista, tid)
        progreso.avanzar(tid, etapa="Comparando con Magnus")
        _limpiar_borrados(con, rels, lista, sub)
        aj, provs = ajustes(con), _proveedores(con)
        elegidos = {x[0] for x in lista}
        fuera = []
        for r in con.execute("SELECT rel, datos FROM fact_docs WHERE error=''"):
            if r["rel"] not in elegidos:
                fuera += [dict(C.completar(d, aj), archivo=r["rel"], copias=[]) for d in json.loads(r["datos"]) if L.hay_factura(d)]
        mag = json.loads(c["magnus"])
        res = _puntear(mag, json.loads(c["export"]) if c["export"] else None, archivos, fuera, aj, c["periodo"], provs) if c["tipo"] == "punteo" else C.cruzar(mag, archivos, aj, c["periodo"], provs, fuera)
        if cortado:
            res["avisos"].insert(0, f"La carpeta tiene más de {MAX_ARCHIVOS} archivos: se leyeron los primeros {MAX_ARCHIVOS}. Elegí la carpeta de un solo mes.")
        if not lista:
            res["avisos"].insert(0, "En la carpeta elegida no hay ningún PDF ni imagen: ¿es la carpeta correcta?")
        res["resumen"]["jurisdicciones"] = _jurisdicciones(res["items"])
        for x in res["items"]:
            if x["estado"] == "falta_cargar" and x["clase"] == "F":
                d = next((d for a in archivos if a["rel"] == x["archivo"] for d in a["docs"] if d["nro"] == x["nro"]), None)
                q = C.a_nombre_de(d, aj)[0] if d else None
                x["codigo_sugerido"] = aj["codigo_propio"] if q == "propio" else aj["codigo_otros"] if q else None
        previos = {(r["clave"], r["estado"]): r for r in con.execute("SELECT * FROM fact_items WHERE control_id=? AND revisado_por IS NOT NULL", (cid,))}
        con.execute("DELETE FROM fact_items WHERE control_id=?", (cid,))
        for n, x in enumerate(res["items"]):
            k = f"{x['cuit'] or x['proveedor']}|{x['clase']}|{x['pv']}|{x['nro']}" if x["nro"] else x["archivo"]
            p = previos.get((k, x["estado"]))
            con.execute("INSERT INTO fact_items(control_id,orden,estado,clave,datos,revisado_por,revisado,nota) VALUES(?,?,?,?,?,?,?,?)",
                        (cid, n, x["estado"], k, json.dumps(x, ensure_ascii=False), p["revisado_por"] if p else None, p["revisado"] if p else None, p["nota"] if p else ""))
        con.execute("UPDATE fact_controles SET estado='listo', mensaje='', resumen=?, avisos=?, terminado=? WHERE id=?",
                    (json.dumps(res["resumen"], ensure_ascii=False), json.dumps(res["avisos"], ensure_ascii=False), services.now(), cid))
        con.commit()
        progreso.terminar(tid, f"{len(res['items'])} comprobantes controlados")        # la barra la ven todas las áreas: el detalle queda en Facturación
    except progreso.Cancelada:
        con.rollback()
        con.execute("UPDATE fact_controles SET estado='cancelado', mensaje='Se canceló antes de terminar. Lo que se llegó a leer quedó guardado.' WHERE id=?", (cid,))
        con.commit()
        progreso.marcar_cancelado(tid)
    except Exception as e:
        con.rollback()
        if not isinstance(e, ValueError):
            traceback.print_exc()
        msg = str(e) if isinstance(e, ValueError) else f"Error inesperado ({type(e).__name__}). Avisá a Sistemas."
        con.execute("UPDATE fact_controles SET estado='error', mensaje=? WHERE id=?", (msg[:400], cid))
        con.commit()
        progreso.fallar(tid, "No se pudo terminar: el motivo está en Facturación.")
    finally:
        con.close()


def _jurisdicciones(items):
    """Percepciones de IIBB por jurisdicción: lo cargado contra lo que dicen las facturas (solo de las que están en los dos lados)."""
    t = {}
    for x in items:
        if x["magnus"] and x["factura"]:
            s = -1 if x["clase"] == "NC" else 1
            for lado in ("magnus", "factura"):
                for p in x[lado]["iibb"]:
                    t.setdefault(p["jur"], {"magnus": 0, "factura": 0})[lado] += s * abs(p["importe"])
    return [{"jur": j, "nombre": L.nombre_jur(j), "magnus": round(v["magnus"], 2), "factura": round(v["factura"], 2), "diferencia": round(v["magnus"] - v["factura"], 2)} for j, v in sorted(t.items(), key=lambda z: z[0] or 999)]


def _puntear(lista, export, archivos, fuera, aj, periodo, provs):
    """Punteo: cada factura de la lista contra la factura real y, si se subió, contra el export de Magnus."""
    mag, notas = lista, {}
    if export:
        # la lista dice CUÁLES controlar; los datos cargados se toman del export
        como_docs = [dict(f, cuits=[f["cuit"]] if f["cuit"] else [], total=abs(f["total"]) if f["total"] is not None else None, moneda="PES", ctz=None) for f in export["facturas"]]
        par = {i: j for i, j, _c in C.emparejar(lista["facturas"], como_docs, float(aj["tolerancia"]))}
        fs = []
        for i, f in enumerate(lista["facturas"]):
            if i in par:
                e = export["facturas"][par[i]]
                fs.append(e)
                dif = []
                for k, n in (("neto", "neto"), ("iva_total", "IVA"), ("total", "total")):
                    a, b = _valor(f, k), _valor(e, k)
                    if k in lista["tiene"] and k in export["tiene"] and a is not None and b is not None and abs(abs(a) - abs(b)) > float(aj["tolerancia"]):
                        dif.append(f"{n} {C.pesos(a)} en la lista y {C.pesos(b)} en Magnus")
                if dif:
                    notas[(e["cuit"], e["nro"])] = "La lista y Magnus no dicen lo mismo: " + "; ".join(dif) + "."
            else:
                fs.append(dict(f, no_esta=True))
        mag = dict(export, facturas=fs, avisos=lista["avisos"] + [a for a in export["avisos"] if a not in lista["avisos"]])
    # primero las carpetas elegidas; lo que no aparezca ahí se busca entre lo ya leído de otras carpetas
    r = C.cruzar(mag, archivos, aj, periodo, provs)
    falta = [x for x in r["items"] if x["estado"] == "sin_archivo"]
    if falta and fuera:
        ms = [x["magnus"] for x in falta]
        for i, j, _c in C.emparejar(ms, fuera, float(aj["tolerancia"])):
            cs = C.comparar(ms[i], fuera[j], aj, mag["tiene"])
            est = "mal_cargada" if any(c["estado"] == "mal" for c in cs) else "revisar" if any(c["estado"] == "revisar" for c in cs) else "ok"
            r["items"][r["items"].index(falta[i])] = C._item(est, ms[i], fuera[j], cs, provs, f"El archivo está en otra carpeta: {fuera[j]['archivo']}")
    r["items"] = [x for x in r["items"] if x["estado"] not in ("falta_cargar", "no_factura")]       # la lista es parcial: lo demás de la carpeta no interesa acá
    for x in r["items"]:
        m = x["magnus"]
        if not m:
            continue
        n = notas.get((m["cuit"], m["nro"]))
        if n:
            x["nota"] = (n + " " + x["nota"]).strip()
        if m.get("no_esta"):
            x["campos"].insert(0, {"campo": "cargas", "que": "En Magnus", "magnus": "no está", "factura": "—", "estado": "mal", "detalle": "Está en la lista del punteo pero no en el export de Magnus."})
            x["mal"] = ["cargas"] + x["mal"]
            x["estado"] = "mal_cargada"
    r["items"].sort(key=lambda x: (C.ORDEN.index(x["estado"]), L.llano(x["proveedor"]), x["fecha"] or "", x["nro"] or 0))
    r["resumen"]["estados"] = {e: sum(1 for x in r["items"] if x["estado"] == e) for e in C.ORDEN}
    r["resumen"]["por_campo"] = {}
    for x in r["items"]:
        if x["estado"] == "mal_cargada":
            for c in dict.fromkeys(x["mal"]):
                r["resumen"]["por_campo"][c] = r["resumen"]["por_campo"].get(c, 0) + 1
    return r


def _valor(f, k):
    return f[k] if k != "iva_total" or f.get("iva_total") is not None else (sum(f["iva"].values()) if f["iva"] else None)


def _fila(con, cid):
    c = con.execute("SELECT * FROM fact_controles WHERE id=?", (cid,)).fetchone()
    if not c:
        raise LookupError("Ese control no existe (o lo borraron).")
    return c


def _control(c, detalle=False):
    est = c["estado"]
    if est == "leyendo" and not progreso.en_curso(f"fact-{c['id']}"):
        est = "interrumpido"                         # se reinició el portal en el medio: lo leído quedó guardado, alcanza con repetirlo
    r = {"id": c["id"], "tipo": c["tipo"], "periodo": c["periodo"], "mes": nombre_mes(c["periodo"]), "carpetas": json.loads(c["carpetas"]), "estado": est, "mensaje": c["mensaje"], "listado": c["listado"],
         "resumen": json.loads(c["resumen"]), "creado_por": c["creado_por"], "creado": c["creado"], "terminado": c["terminado"]}
    if detalle:
        m = json.loads(c["export"] or c["magnus"])
        r.update(avisos=json.loads(c["avisos"]), anterior=json.loads(c["anterior"]) if c["anterior"] else None, columnas=m.get("columnas", []), sin_usar=m.get("sin_usar", []), con_export=bool(c["export"]))
    return r


def listar(u, tipo=""):
    require(u, "fact_ver")
    con = connect()
    try:
        q, p = "SELECT * FROM fact_controles", []
        if tipo:
            q, p = q + " WHERE tipo=?", [tipo]
        return {"controles": [_control(c) for c in con.execute(q + " ORDER BY id DESC LIMIT 60", p)]}
    finally:
        con.close()


def _items(con, cid):
    out = []
    for r in con.execute("SELECT * FROM fact_items WHERE control_id=? ORDER BY orden", (cid,)):
        out.append(dict(json.loads(r["datos"]), id=r["id"], revisado_por=r["revisado_por"], revisado=r["revisado"], nota_persona=r["nota"]))
    return out


def ver(u, cid):
    require(u, "fact_ver")
    con = connect()
    try:
        c = _control(_fila(con, cid), True)
        items = _items(con, cid) if c["estado"] != "leyendo" else []
        for x in items:                              # la pantalla usa «campos»; el detalle crudo queda para el Excel
            x["en_factura"] = {k: (x["factura"] or {}).get(k) for k in ("neto", "iva_total", "iibb", "perc_iva", "vto", "ocr")} if x["factura"] else None
            x.pop("magnus")
            x.pop("factura")
        c["items"] = items
        return c
    finally:
        con.close()


def exportar(u, cid):
    require(u, "fact_ver")
    con = connect()
    try:
        c = _control(_fila(con, cid), True)
        if not c["resumen"]:
            raise ValueError("Ese control todavía no tiene resultado.")
        return {"name": f"{'punteo' if c['tipo'] == 'punteo' else 'control_facturas'}_{c['periodo']}.xlsx", "base64": base64.b64encode(X.armar(c, _items(con, cid))).decode("ascii")}
    finally:
        con.close()


def marcar(u, iid, b):
    """Marca un comprobante como resuelto (ya se corrigió en Magnus, ya se pidió el archivo…) o lo vuelve a abrir. No cambia nada en Magnus."""
    require(u, "fact_control")
    hecho, nota = b.get("hecho") is not False, re.sub(r"\s+", " ", str(b.get("nota") or "")).strip()[:300]
    con = connect()
    try:
        r = con.execute("SELECT * FROM fact_items WHERE id=?", (iid,)).fetchone()
        if not r:
            raise LookupError("Ese comprobante ya no está en el control: actualizá la pantalla.")
        con.execute("UPDATE fact_items SET revisado_por=?, revisado=?, nota=? WHERE id=?", (u["email"] if hecho else None, services.now() if hecho else None, nota if hecho else "", iid))
        services.audit(con, u["email"], "Marcó una factura como resuelta" if hecho else "Reabrió una factura", f"FC{r['control_id']}", "")
        con.commit()
        return {"ok": True}
    finally:
        con.close()


def archivo(u, rel):
    """El archivo de una factura, para abrirlo desde la pantalla."""
    require(u, "fact_ver")
    p = _ruta(rel)
    if p.suffix.lower() not in L.EXTS:
        raise ValueError("Desde acá solo se abren PDF e imágenes.")
    try:
        if not p.is_file():
            raise LookupError("El archivo ya no está en la carpeta (¿lo movieron o le cambiaron el nombre?).")
        if p.stat().st_size > L.MAX_BYTES:
            raise ValueError("El archivo es muy grande para abrirlo desde acá: abrilo desde la carpeta.")
        datos = p.read_bytes()
    except OSError as e:
        raise ValueError(_error_red(e))
    return {"name": p.name, "ruta": str(p), "mime": MIME[p.suffix.lower()], "base64": base64.b64encode(datos).decode("ascii")}


# ------------------------------------------------------------------ buscar
def _ultimos(con):
    """El control más nuevo y terminado de cada mes (los punteos no: son listas parciales)."""
    vistos, out = set(), []
    for c in con.execute("SELECT * FROM fact_controles WHERE tipo='control' AND estado='listo' ORDER BY id DESC"):
        if c["periodo"] not in vistos:
            vistos.add(c["periodo"])
            out.append(c)
    return sorted(out, key=lambda c: c["periodo"], reverse=True)


def filtro(texto):
    """Qué se está buscando: {"nro", "pv", "cuit", "importe", "palabras"}."""
    t = re.sub(r"\s+", " ", str(texto or "")).strip()[:200]
    q = {"nro": None, "pv": None, "cuit": None, "importe": None, "palabras": []}
    m = L._RX_CUIT.search(t)
    if m and L.cuit(m.group(0)):
        q["cuit"] = L.cuit(m.group(0))
        t = t.replace(m.group(0), " ")
    m = re.search(r"(?<!\d)(\d{1,5})\s?-\s?(\d{1,8})(?!\d)(?!\s?-)", t)
    if m:
        q["pv"], q["nro"] = int(m.group(1)), int(m.group(2))
        t = t.replace(m.group(0), " ")
    m = re.search(r"\$\s*([\d.,]+)|(?<![\d.,])(\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+,\d{1,2}|\d+\.\d{2})(?![\d.,]*\d)", t)
    if m:
        q["importe"] = L.numero(m.group(1) or m.group(2))
        t = t.replace(m.group(0), " ")
    m = re.search(r"(?<!\d)(\d{2,8})(?!\d)", t)
    if m and q["nro"] is None:
        q["nro"] = int(m.group(1))
        t = t.replace(m.group(0), " ")
    vacias = {"DE", "DEL", "LA", "EL", "LOS", "LAS", "FACTURA", "FACTURAS", "FC", "SRL", "SA", "SAS", "Y", "POR", "PROVEEDOR", "NRO", "NUMERO", "CON", "UN", "UNA"}
    q["palabras"] = [w for w in re.findall(r"[A-Z0-9ÑÜ]{2,}", re.sub(r"\.", "", L.llano(t))) if w not in vacias]
    return q


def buscar(u, texto, limite=60):
    """Facturas que coinciden, juntando lo leído en las carpetas con el resultado del último control de cada mes."""
    require(u, "fact_ver")
    q = filtro(texto)
    con = connect()
    try:
        prov, hay = _proveedores(con), {}
        for c in _ultimos(con):
            for r in con.execute("SELECT id, estado, datos, revisado_por FROM fact_items WHERE control_id=?", (c["id"],)):
                x = json.loads(r["datos"])
                if not x["nro"]:
                    continue
                hay.setdefault((x["cuit"] or L.llano(x["proveedor"]), x["clase"], x["pv"], x["nro"]),
                               {"proveedor": x["proveedor"], "cuit": x["cuit"], "comprobante": x["comprobante"], "pv": x["pv"], "nro": x["nro"], "fecha": x["fecha"], "total": x["total"], "archivo": x["archivo"],
                                "estado": x["estado"], "periodo": c["periodo"], "control": c["id"], "resuelto": bool(r["revisado_por"]), "item": r["id"],
                                "detalle": [f"{k['que']}: en Magnus {k['magnus']}, en la factura {k['factura']}. {k['detalle']}".strip() for k in x["campos"] if k["estado"] in ("mal", "revisar")], "nota": x["nota"],
                                "iibb": (x["factura"] or x["magnus"] or {}).get("iibb") or []})
        aj = ajustes(con)
        for r in con.execute("SELECT rel, datos FROM fact_docs WHERE error=''"):
            for d in json.loads(r["datos"]):
                d = C.completar(d, aj)
                if not L.hay_factura(d):
                    continue
                k = (d["cuit"] or L.llano(d["razon"] or ""), d["clase"], d["pv"], d["nro"])
                if k in hay:
                    hay[k]["archivo"] = hay[k]["archivo"] or r["rel"]
                    continue
                i = C._item("sin_control", None, d, [], prov, "", r["rel"])
                hay[k] = {f: i[f] for f in ("proveedor", "cuit", "comprobante", "pv", "nro", "fecha", "total", "archivo", "estado", "nota")} | {"periodo": (d["fecha"] or "")[:7], "control": None, "resuelto": False, "item": None, "detalle": [], "iibb": d["iibb"]}

        def va(x):
            if q["cuit"] and x["cuit"] != q["cuit"]:
                return False
            if q["nro"] is not None and x["nro"] != q["nro"]:
                return False
            if q["pv"] is not None and x["pv"] is not None and x["pv"] != q["pv"]:
                return False
            if q["importe"] is not None and (x["total"] is None or abs(abs(x["total"]) - q["importe"]) > 1):
                return False
            nom = re.sub(r"\.", "", L.llano(x["proveedor"] + " " + PurePosixPath(x["archivo"] or "").name))
            return all(w in nom for w in q["palabras"])
        todo = [x for x in hay.values() if any(v not in (None, []) for v in q.values()) and va(x)]
        todo.sort(key=lambda x: (x["fecha"] or "", x["nro"]), reverse=True)
        return {"total": len(todo), "facturas": todo[:limite], "leidas": con.execute("SELECT COUNT(*) FROM fact_docs").fetchone()[0]}
    finally:
        con.close()


# ------------------------------------------------------------------ nombres de archivo
def _limpio(nombre):
    """Nombre de archivo que Windows acepta."""
    n = re.sub(r"\s+", " ", PROHIBIDOS.sub(" ", str(nombre or ""))).strip(" .")
    return "_" + n if n.split(".")[0].upper() in RESERVADOS else n


def _nombre(razon, fecha, aj):
    f = "-".join(reversed(fecha.split("-"))) if aj["formato_fecha"] == "DD-MM-AAAA" else fecha
    r = re.sub(r"\s+", " ", PROHIBIDOS.sub(" ", razon)).strip()[:90].strip()          # el punto de «S.A.» se conserva: no queda al final del nombre
    return _limpio(f"{r} - {f}")


def proponer(u, carpeta):
    """Nombres «Razón social - fecha» para los archivos ya leídos de una carpeta. No cambia nada."""
    require(u, "fact_ver")
    rel = _rel(carpeta or "")
    lista, _c = _listar([rel], False)
    hay_ocr = bool(L.buscar_tesseract())
    con = connect()
    try:
        aj, provs = ajustes(con), _proveedores(con)
        guard = {r["rel"]: r for r in con.execute("SELECT * FROM fact_docs WHERE carpeta=?", (rel,))}
        sin_leer, prop, no, bien, usados = 0, [], [], 0, {x[0].rsplit("/", 1)[-1].lower() for x in lista}
        for r, tam, mt in lista:
            f, nombre = guard.get(r), r.rsplit("/", 1)[-1]
            if not _valida(f, tam, mt, hay_ocr):
                sin_leer += 1
                continue
            docs = [C.completar(d, aj) for d in json.loads(f["datos"])]
            if f["error"] or not docs or not L.hay_factura(docs[0]):
                no.append({"rel": r, "nombre": nombre, "motivo": f["error"] or "No se pudo identificar la factura."})
                continue
            if len(docs) > 1:
                no.append({"rel": r, "nombre": nombre, "motivo": f"Trae {len(docs)} facturas en un mismo archivo."})
                continue
            d = docs[0]
            raz = provs.get(d["cuit"]) or d["razon"]
            if not raz or not d["fecha"]:
                no.append({"rel": r, "nombre": nombre, "motivo": "No se pudo leer " + ("la razón social." if not raz else "la fecha.")})
                continue
            ext = Path(nombre).suffix
            prop.append({"rel": r, "nombre": nombre, "base": _nombre(raz, d["fecha"], aj), "ext": ext.lower(), "nro": L.numero_lindo(d["pv"], d["nro"]), "comprobante": C._item("x", None, d, [], provs)["comprobante"],
                         "total": d["total"], "seguro": d["fuentes"].get("fecha") in ("qr", "texto") and not (d["ocr"] and d["fuentes"].get("fecha") != "qr") and (d["cuit"] in provs or not d["ocr"])})
        # dos facturas del mismo proveedor y la misma fecha: se agrega el número a todas, para que se distingan
        cuenta = {}
        for p in prop:
            cuenta[(p["base"] + p["ext"]).lower()] = cuenta.get((p["base"] + p["ext"]).lower(), 0) + 1
        out = []
        for p in prop:
            simple, largo = p["base"] + p["ext"], f"{p['base']} - {p['nro']}{p['ext']}"
            nuevo = largo if cuenta[simple.lower()] > 1 else simple
            if p["nombre"].lower() in (nuevo.lower(), largo.lower()):
                bien += 1
                continue
            if nuevo.lower() in usados:
                nuevo = largo
            k, libre = 2, nuevo
            while libre.lower() in usados:
                libre = f"{nuevo[:-len(p['ext'])]} ({k}){p['ext']}"
                k += 1
            usados.add(libre.lower())
            out.append({"rel": p["rel"], "nombre": p["nombre"], "nuevo": libre, "comprobante": p["comprobante"], "total": p["total"], "seguro": p["seguro"]})
        return {"carpeta": rel, "archivos": len(lista), "sin_leer": sin_leer, "leyendo": progreso.en_curso("fact-leer"), "propuestas": out, "bien": bien, "no_se_puede": no, "solo_lectura": settings.read_only, "puede": can(u["role"], "fact_renombrar"), "ejemplo": _nombre("Razón social", "2026-11-05", aj) + ".pdf"}
    finally:
        con.close()


def renombrar(u, b):
    """Cambia los nombres que confirmó la persona. Antes de tocar cada archivo guarda una copia y comprueba que quedó igual; nunca pisa otro archivo."""
    require(u, "fact_renombrar")
    services._writable()
    items = b.get("items")
    if not isinstance(items, list) or not items or len(items) > 1000 or not all(isinstance(x, dict) for x in items):
        raise ValueError("Elegí al menos un archivo.")
    _tomar()
    con = connect()
    try:
        lote = services.now().replace(":", "").replace("-", "") + "-" + hashlib.sha256(os.urandom(8)).hexdigest()[:4]
        resp = settings.data_dir / "facturacion" / "respaldos" / lote
        hechos, fallos = [], []
        progreso.iniciar("fact-nombres", "Cambio de nombres de facturas", total=len(items), etapa="Guardando copia y cambiando nombres", vista="fact-nombres")
        for n, it in enumerate(items):
            progreso.avanzar("fact-nombres", hecho=n)
            viejo = str(it.get("rel") or "")
            try:
                rel = _rel(viejo)
                p = _ruta(rel)
                pedido = str(it.get("nuevo") or "")
                nuevo = _limpio(pedido)
                if not nuevo or nuevo != pedido.strip(" .") or len(nuevo) > 180:
                    raise ValueError("el nombre nuevo tiene caracteres que Windows no acepta o es muy largo")
                if Path(nuevo).suffix.lower() != p.suffix.lower() or p.suffix.lower() not in L.EXTS:
                    raise ValueError(f"tiene que terminar en {p.suffix}")
                if not p.is_file():
                    raise ValueError("el archivo ya no está")
                q = p.with_name(nuevo)
                if q.exists() and not (q.name.lower() == p.name.lower() and os.path.samefile(q, p)):
                    raise ValueError(f"ya existe «{nuevo}»")
                datos = p.read_bytes()
                sha = hashlib.sha256(datos).hexdigest()
                resp.mkdir(parents=True, exist_ok=True)
                copia = resp / f"{n:04d}{p.suffix.lower()}"
                copia.write_bytes(datos)
                if hashlib.sha256(copia.read_bytes()).hexdigest() != sha:
                    raise ValueError("la copia de respaldo no quedó bien guardada: no se cambió el nombre")
                os.rename(p, q)
                rn = f"{rel.rsplit('/', 1)[0]}/{nuevo}" if "/" in rel else nuevo
                con.execute("INSERT INTO fact_renombres(lote,viejo,nuevo,sha,respaldo,por,en) VALUES(?,?,?,?,?,?,?)", (lote, rel, rn, sha, str(copia.relative_to(settings.data_dir)), u["email"], services.now()))
                _seguir(con, rel, rn)
                con.commit()                         # de a uno: si algo corta en el medio, lo hecho queda registrado y se puede deshacer
                hechos.append(rn)
            except OSError as e:
                fallos.append({"archivo": viejo, "motivo": "Windows no dejó cambiarlo: el usuario del portal no tiene permiso de escritura en esa carpeta, o el archivo está abierto." if isinstance(e, PermissionError) else _error_red(e)})
            except ValueError as e:
                fallos.append({"archivo": viejo, "motivo": str(e)})
        if hechos:
            services.audit(con, u["email"], "Cambió nombres de facturas", lote, f"{len(hechos)} archivos")
            con.commit()
        (progreso.terminar if hechos or not fallos else progreso.fallar)("fact-nombres", f"{len(hechos)} cambiados" + (f", {len(fallos)} no se pudieron" if fallos else ""))
        return {"lote": lote if hechos else None, "cambiados": len(hechos), "fallos": fallos}
    except BaseException as e:
        progreso.fallar("fact-nombres", type(e).__name__)
        raise
    finally:
        con.close()
        _TRABAJO.release()


def _seguir(con, viejo, nuevo):
    """El archivo cambió de nombre: lo ya leído y los controles hechos siguen apuntando a él."""
    con.execute("DELETE FROM fact_docs WHERE rel=?", (nuevo,))
    con.execute("UPDATE fact_docs SET rel=? WHERE rel=?", (nuevo, viejo))
    a, b = json.dumps(viejo, ensure_ascii=False), json.dumps(nuevo, ensure_ascii=False)
    for r in con.execute("SELECT id, datos FROM fact_items WHERE instr(datos, ?) > 0", (a,)).fetchall():
        d = json.loads(r["datos"])
        if d["archivo"] == viejo:
            d["archivo"] = nuevo
        d["otras_copias"] = [nuevo if x == viejo else x for x in d["otras_copias"]]
        con.execute("UPDATE fact_items SET datos=? WHERE id=?", (json.dumps(d, ensure_ascii=False), r["id"]))
    return a, b


def historial_nombres(u):
    require(u, "fact_ver")
    con = connect()
    try:
        out = []
        for r in con.execute("SELECT lote, por, MIN(en) AS en, COUNT(*) AS n, SUM(deshecho IS NOT NULL) AS d, MIN(viejo) AS uno FROM fact_renombres GROUP BY lote ORDER BY MIN(id) DESC LIMIT 30"):
            out.append({"lote": r["lote"], "por": r["por"], "en": r["en"], "archivos": r["n"], "deshechos": r["d"], "carpeta": r["uno"].rsplit("/", 1)[0] if "/" in r["uno"] else ""})
        return {"lotes": out, "puede": can(u["role"], "fact_renombrar"), "solo_lectura": settings.read_only}
    finally:
        con.close()


def deshacer(u, lote):
    """Vuelve a poner los nombres anteriores de un cambio."""
    require(u, "fact_renombrar")
    services._writable()
    _tomar()
    con = connect()
    try:
        filas = con.execute("SELECT * FROM fact_renombres WHERE lote=? AND deshecho IS NULL ORDER BY id DESC", (str(lote or ""),)).fetchall()
        if not filas:
            raise LookupError("Ese cambio no existe o ya se deshizo.")
        hechos, fallos = 0, []
        for r in filas:
            try:
                p, q = _ruta(r["nuevo"]), _ruta(r["viejo"])
                if not p.is_file():
                    raise ValueError("el archivo ya no está con ese nombre (lo movieron o lo renombraron después)")
                if q.exists() and not (q.name.lower() == p.name.lower() and os.path.samefile(q, p)):
                    raise ValueError(f"ya hay otro archivo que se llama «{q.name}»")
                os.rename(p, q)
                con.execute("UPDATE fact_renombres SET deshecho=?, deshecho_por=? WHERE id=?", (services.now(), u["email"], r["id"]))
                _seguir(con, r["nuevo"], r["viejo"])
                con.commit()
                hechos += 1
            except OSError as e:
                fallos.append({"archivo": r["nuevo"], "motivo": _error_red(e)})
            except ValueError as e:
                fallos.append({"archivo": r["nuevo"], "motivo": str(e)})
        services.audit(con, u["email"], "Deshizo un cambio de nombres de facturas", str(lote), f"{hechos} archivos")
        con.commit()
        return {"deshechos": hechos, "fallos": fallos}
    finally:
        con.close()
        _TRABAJO.release()


# ------------------------------------------------------------------ inicio de la sección
def panel(u):
    require(u, "fact_ver")
    con = connect()
    try:
        ult = _ultimos(con)
        r = {"raiz": settings.facturas_root, "raiz_ok": bool(settings.facturas_root) and Path(settings.facturas_root).is_dir(), "lectores": L.estado_lectores(), "solo_lectura": settings.read_only,
             "cuit": bool(ajustes(con)["cuit_propio"]), "leidas": con.execute("SELECT COUNT(*) FROM fact_docs").fetchone()[0],
             "controles": [_control(c) for c in con.execute("SELECT * FROM fact_controles ORDER BY id DESC LIMIT 8")], "ultimo": _control(ult[0]) if ult else None, "pendientes": 0}
        if ult:
            r["pendientes"] = con.execute("SELECT COUNT(*) FROM fact_items WHERE control_id=? AND revisado_por IS NULL AND estado IN ('falta_cargar','mal_cargada','revisar','sin_archivo','ilegible')", (ult[0]["id"],)).fetchone()[0]
        return r
    finally:
        con.close()
