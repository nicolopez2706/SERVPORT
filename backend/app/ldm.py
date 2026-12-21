"""Lectura de listas de materiales (LDM) por producto, SOLO LECTURA. Lo usan el escaner (escanear_listas_materiales.py) y el pase
de verde a azul. Nunca modifica, mueve ni borra nada en las carpetas de documentos."""
import copy
import json
import os
import re
import shutil
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import bom_colores, engine, google_drive, links as linkmod, progreso
from .config import settings

MARCAS_PRODUCTO = ("productos_catalogo", "productos_especiales")
LINKS_EXT = (".lnk", ".url", ".gsheet", ".gdoc")
CARPETA_LISTA = re.compile(r"list\w*\s*(de\s*)?materiales|^\d+\W*\s*ldm", re.I)


# ------------------------------------------------------------------ regla de pase a azul (configurable aqui)
def decision(r):
    """Regla de la reunion del 11/12: blanco o blanco+amarillo pasa; amarillo genera tarea a Abastecimiento; cualquier naranja
    bloquea y avisa a Ingenieria. Devuelve (clave, texto)."""
    if r["filas"] == 0:
        return "sin_filas", "no se encontraron filas de datos"
    if r["naranja"] > 0:
        return "bloquea", "BLOQUEA: hay filas naranja (Ingeniería tiene que resolverlas)"
    if r["otro"] > 0:
        return "revisar", "REVISAR: hay filas con un color que no es blanco/amarillo/naranja"
    if r["amarillo"] > 0:
        return "pasa_con_tarea", "PASA con tarea a Abastecimiento por las filas amarillas"
    return "pasa", "PASA: lista completa (todo blanco)"


# ------------------------------------------------------------------ recorrido
def _es_obsoleto(nombre):
    """Carpeta que NO se escanea: «OBSOLETO», «Obsoletos», «<código viejo> - codificacion OBSOLETA», «obs»… Usa la misma regla que el resto del
    portal (engine.es_carpeta_obsoleta): una sola definición de «obsoleta» para todos los módulos.
    Ahí puede haber filas amarillas/naranjas que ya no importan: son listas y códigos viejos."""
    return engine.es_carpeta_obsoleta(nombre)


def _recorrer(carpeta, omitidas=None):
    """Archivos de un producto (carpeta y subcarpetas) sin entrar a OBSOLETO. Devuelve [(Path, en_carpeta_de_lista)].
    «omitidas»: lista opcional donde se anotan las carpetas obsoletas que se salteó (para mostrarlas y poder revisarlas a mano)."""
    out, pila = [], [(Path(carpeta), False)]
    while pila:
        d, en_lista = pila.pop()
        try:
            with os.scandir(d) as it:
                entradas = sorted(it, key=lambda e: e.name)
        except OSError:
            continue
        for e in entradas:
            try:
                es_dir = e.is_dir()
            except OSError:
                es_dir = False
            if es_dir:
                if _es_obsoleto(e.name):
                    if omitidas is not None:
                        omitidas.append(str(d / e.name))
                    continue
                if e.name.lower() in (".git", "_registros", "$recycle.bin"):
                    continue
                pila.append((d / e.name, en_lista or bool(CARPETA_LISTA.search(e.name))))
            elif not e.name.startswith(("~$", ".~lock", ".tmp_")):
                out.append((d / e.name, en_lista))
    return out


SALTEAR_CARPETAS = {"placas", "instructivos", "protocolos_procedimientos", "1_comercial", "documentación_en_proceso", "documentacion_en_proceso",
                    "thumbs.db", "varios"}          # no tienen productos con lista de materiales (placas electrónicas, instructivos, comercial…)
MAX_NIVEL = 5


def _es_producto(nombre):
    """Una carpeta de producto empieza con un código (tiene algún número): «RIT4H2MA 110 50 CD L». «Topograficos genericos» no."""
    return any(ch.isdigit() for ch in _codigo_de_carpeta(nombre))


def _hijos_dir(p):
    try:
        return sorted((c for c in p.iterdir() if c.is_dir() and not _es_obsoleto(c.name)), key=lambda c: c.name.lower())
    except OSError:
        return []


def _hilos():
    """Z_HILOS = cuántas carpetas/archivos se consultan a la vez en Z: (por defecto 8; 1 = de a uno, como antes). Z: es una unidad de red: el
    tiempo se va esperando la respuesta, no calculando, así que preguntar varias cosas a la vez acelera mucho."""
    try:
        return max(1, min(32, int(os.getenv("Z_HILOS", "8"))))
    except ValueError:
        return 8


def _productos(raiz, filtro_familia="", parar=None):
    """[(familia, nombre_producto, carpeta)], con_marca. Producto = carpeta dentro de Productos_Catalogo / Productos_Especiales, que
    puede estar a cualquier profundidad (SISTEMAS_CC\\RC\\RIT\\Productos_Catalogo\\<producto>). La familia es la ruta hasta ahí
    («SISTEMAS_CC/RC/RIT»). Si la raiz no tiene ese esquema, se usa familia/producto (dos niveles).
    Recorre por niveles y consulta varias carpetas a la vez (ver _hilos); el resultado sale en el mismo orden de siempre (por ruta).
    «parar»: función opcional; si devuelve True entre un nivel y otro, se corta con progreso.Cancelada."""
    raiz = Path(raiz)
    if not raiz.is_dir():
        raise SystemExit(f"No se puede leer {raiz}")
    res = []
    with ThreadPoolExecutor(max_workers=_hilos()) as ex:
        nivel_actual = [(raiz, [])]                                 # (carpeta, ruta de familia hasta ella)
        for nivel in range(1, MAX_NIVEL + 1):
            if not nivel_actual:
                break
            if parar and parar():
                raise progreso.Cancelada()
            listados = list(ex.map(_hijos_dir, [d for d, _ in nivel_actual]))
            siguiente, marcas = [], []
            for (d, ruta), hijos in zip(nivel_actual, listados):
                for h in hijos:
                    if h.name.lower() in SALTEAR_CARPETAS:
                        continue
                    if h.name.lower() in MARCAS_PRODUCTO:
                        fam = "/".join(ruta) or d.name
                        if not filtro_familia or filtro_familia.lower() in fam.lower():
                            marcas.append((fam, h))
                    elif nivel < MAX_NIVEL:
                        siguiente.append((h, ruta + [h.name]))
            for (fam, _), prods in zip(marcas, ex.map(_hijos_dir, [h for _, h in marcas])):
                res.extend((fam, prod.name, prod) for prod in prods if _es_producto(prod.name))
            nivel_actual = siguiente
        res.sort(key=lambda x: tuple(c.lower() for c in x[2].relative_to(raiz).parts))      # el orden de siempre (carpeta por carpeta)
        if res:
            return _sumar_drive(res, filtro_familia), True
        for fam in _hijos_dir(raiz):                                # sin carpetas de catálogo: familia/producto
            if filtro_familia and filtro_familia.lower() not in fam.name.lower():
                continue
            for prod in _hijos_dir(fam):
                res.append((fam.name, prod.name, prod))
    return _sumar_drive(res, filtro_familia), False


def _codigo_de_carpeta(nombre):
    return nombre.split()[0] if nombre.strip() else nombre


# ------------------------------------------------------------------ listas que viven en la unidad de Google Drive
# Con GOOGLE_DRIVE_COMPLETO=1 el portal ve TODA la unidad (no solo lo que tiene acceso directo en Z:). Una lista de materiales que está en Drive
# cuenta igual que una local: entra como candidata del producto (misma regla de versión y revisión) y, si el producto no tiene carpeta en Z:,
# aparece como producto «solo en Drive». SOLO LECTURA.
_DP = {"ar": None, "datos": None, "fallo": 0.0}
ESPERA_TRAS_FALLO = 120                                  # segundos sin volver a preguntarle a Drive si no respondió (sin red no se frena cada carpeta)
_DP_LOCK = threading.Lock()


def _drive_activo():
    return bool(settings.google_indice and settings.google_drive_completo and google_drive.configurado())


def _parece_codigo(nombre):
    """«RIT4H2MA 110 50 CD L» sí; «04 - SISTEMAS_CC» o «02 - Lista de materiales» no (el código de producto tiene letras y números)."""
    c = _codigo_de_carpeta(nombre)
    return len(c) >= 4 and any(ch.isdigit() for ch in c) and any(ch.isalpha() for ch in c) and not CARPETA_LISTA.search(nombre)


def _es_lista(nombre, en_carpeta_de_lista):
    if nombre.upper().startswith("HC-"):
        return False
    info = engine.file_info(nombre)
    return nombre.upper().startswith("LDM") or bool(info and info["kind"] == "L") or en_carpeta_de_lista


def _drive_productos():
    """Carpetas de producto de la unidad de Drive que tienen listas de materiales (Google Sheets), fuera de las carpetas obsoletas.
    -> {"carpetas": [...], "por_ruta", "por_nombre", "por_codigo"} o None (Drive apagado o sin acceso). Se arma una vez por mapa de la unidad."""
    if not _drive_activo():
        return None
    if time.monotonic() - _DP["fallo"] < ESPERA_TRAS_FALLO:
        return None
    try:
        ar = google_drive.arbol()
    except Exception as e:
        _DP["fallo"] = time.monotonic()
        print(f"[portal] listas de materiales: no se pudo leer la unidad de Google Drive ({str(e)[:160]}); se sigue solo con Z:", flush=True)
        return None
    with _DP_LOCK:
        if _DP["ar"] is ar:
            return _DP["datos"]
    items = ar["items"]

    def cadena(fid):                                    # [(id, nombre)] de las carpetas, desde la raíz de la unidad hasta la del archivo
        out, actual, vistos = [], (items[fid].get("parents") or [""])[0], set()
        while actual in items and actual not in vistos:
            vistos.add(actual)
            out.append((actual, items[actual]["name"]))
            actual = (items[actual].get("parents") or [""])[0]
        return list(reversed(out)) if actual == ar["unidad"] else None

    carpetas = {}
    for fid, it in items.items():
        if it["mime"] != google_drive.MIME_HOJA:
            continue
        ch = cadena(fid)
        if not ch or any(_es_obsoleto(nm) or nm.lower() in SALTEAR_CARPETAS or engine._skip_sistema(nm) for _i, nm in ch):
            continue
        if not _es_lista(it["name"], any(CARPETA_LISTA.search(nm) for _i, nm in ch)):
            continue
        k = next((k for k in range(len(ch) - 1, -1, -1) if _parece_codigo(ch[k][1])), None)
        if k is None:
            continue                                    # sin carpeta de producto reconocible: no se adivina a qué producto pertenece
        pid = ch[k][0]
        c = carpetas.setdefault(pid, {"id": pid, "nombre": ch[k][1], "ruta": "/".join(nm for _i, nm in ch[:k + 1]), "partes": [nm for _i, nm in ch[:k + 1]],
                                      "fam": "/".join(nm for _i, nm in ch[:k]), "listas": []})
        info = engine.file_info(it["name"])
        c["listas"].append({"id": fid, "nombre": it["name"], "modified": it.get("modified", ""), "clave": (info["v"], info["r"]) if info else (0, 0),
                            "tag": info["tag"] if info else "", "ruta": c["ruta"] + "/" + "/".join(nm for _i, nm in ch[k + 1:] + [(fid, it["name"])]),
                            "partes": [nm for _i, nm in ch] + [it["name"]]})
    por_nombre, por_codigo = {}, {}
    for c in carpetas.values():
        c["listas"].sort(key=lambda x: (x["clave"], x["modified"]), reverse=True)
        por_nombre.setdefault(google_drive._norm_nombre(c["nombre"]), []).append(c)
        por_codigo.setdefault(_clave(_codigo_de_carpeta(c["nombre"])), []).append(c)
    datos = {"carpetas": sorted(carpetas.values(), key=lambda c: c["ruta"].lower()),
             "por_ruta": {"/".join(engine.parte_virtual(x) for x in c["partes"]).lower(): c for c in carpetas.values()},
             "por_nombre": por_nombre, "por_codigo": por_codigo}
    with _DP_LOCK:
        _DP.update(ar=ar, datos=datos)
    return datos


def _ruta_drive(carpeta):
    """Carpeta virtual de Drive (…\\drive_virtual\\<unidad>\\04 - X\\RIT…) -> '04 - X/RIT…'; '' si es una carpeta de Z:."""
    try:
        return Path(carpeta).relative_to(engine.drive_base()).as_posix() if engine.es_de_drive(carpeta) else ""
    except ValueError:
        return ""


def _coincidencias_drive(dp, nombre, carpeta):
    """Carpetas de Drive del mismo producto: por ruta (producto solo en Drive), por nombre completo, o por código si el nombre no coincide."""
    rd = _ruta_drive(carpeta)
    if rd:
        c = dp["por_ruta"].get(rd.lower())
        return [c] if c else []
    exactas = dp["por_nombre"].get(google_drive._norm_nombre(nombre))
    if exactas:
        return exactas
    cod = _codigo_de_carpeta(nombre).lower()             # por código solo si una de las dos carpetas se llama exactamente como el código («RIT4H2MA»)
    return [c for c in dp["por_codigo"].get(_clave(cod), []) if google_drive._norm_nombre(c["nombre"]) == cod or google_drive._norm_nombre(nombre) == cod]


def drive_de_producto(nombre, carpeta):
    """(carpeta de Drive del producto o None, aviso). Si hay más de una posible no se elige ninguna (aviso)."""
    dp = _drive_productos()
    if not dp:
        return None, ""
    c = _coincidencias_drive(dp, nombre, carpeta)
    if len(c) > 1:
        return None, "en Google Drive hay más de una carpeta posible para este producto (" + ", ".join(x["ruta"] for x in c[:3]) + "): no se usó ninguna"
    return (c[0] if c else None), ""


def _sumar_drive(res, filtro_familia=""):
    """Agrega los productos que tienen listas en Drive y ninguna carpeta en Z: (familia «Drive/…», carpeta virtual de Drive)."""
    dp = _drive_productos()
    if not dp:
        return res
    usadas = set()
    for _fam, nom, carpeta in res:
        usadas.update(c["id"] for c in _coincidencias_drive(dp, nom, carpeta))
    for c in dp["carpetas"]:
        if c["id"] in usadas:
            continue
        fam = "Drive/" + c["fam"] if c["fam"] else "Drive"
        if filtro_familia and filtro_familia.lower() not in fam.lower():
            continue
        res.append((fam, c["nombre"], engine.ruta_virtual(c["partes"])))
    return res


def _candidatas(archivos):
    """(planillas, accesos): listas de materiales candidatas del producto, ordenadas de la mas nueva a la mas vieja."""
    planillas, accesos = [], []
    for p, en_lista in archivos:
        n = p.name
        ext = p.suffix.lower()
        if n.upper().startswith("HC-"):
            continue
        info = engine.file_info(n)
        es_ldm = n.upper().startswith("LDM") or (info and info["kind"] == "L") or en_lista
        if not es_ldm and ext in LINKS_EXT and CARPETA_LISTA.search(n):      # «02. Lista de Materiales.lnk»: es un acceso a la lista (si está roto se informa como roto, no como «sin lista»)
            es_ldm = True
        if not es_ldm:
            continue
        if ext in engine.EXTS:
            clave = (info["v"], info["r"]) if info else (0, 0)
            try:
                mt = p.stat().st_mtime
            except OSError:
                mt = 0
            planillas.append((clave, mt, p))
        elif ext in LINKS_EXT:
            accesos.append(p)
    planillas.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [p for _, _, p in planillas], accesos


# ------------------------------------------------------------------ memoria de listas ya leídas
# Leer los colores de una lista es lo más lento del recorrido. Si el archivo no cambió (misma fecha y tamaño), se reusa lo que se leyó la vez
# anterior: el segundo recorrido solo vuelve a abrir las listas que alguien modificó. Se guarda en DATA_DIR/z_cache_listas.json.
# Z_CACHE=0 la apaga. Solo guarda números de colores y filas amarillas/naranjas (lo mismo que ya guarda z_resumen.json).
CACHE_VERSION = 1
_CL = threading.Lock()
_C = {"ruta": None, "listas": {}, "sucio": False, "reusadas": 0, "leidas": 0}


def _cache_activa():
    return os.getenv("Z_CACHE", "1").strip() != "0"


def _cache_listas():
    ruta = settings.data_dir / "z_cache_listas.json"
    with _CL:
        if _C["ruta"] != str(ruta):
            _C.update(ruta=str(ruta), listas={}, sucio=False)
            try:
                d = json.loads(ruta.read_text(encoding="utf-8"))
                if d.get("version") == CACHE_VERSION:
                    _C["listas"] = d.get("listas", {})
            except Exception:
                pass
        return _C["listas"]


def cache_reiniciar_contadores():
    with _CL:
        _C["reusadas"] = _C["leidas"] = 0


def cache_contadores():
    with _CL:
        return {"reusadas": _C["reusadas"], "leidas": _C["leidas"]}


def cache_guardar():
    """Escribe la memoria en disco (si cambió). Un fallo acá nunca frena el recorrido."""
    if not _cache_activa():
        return
    with _CL:
        if not _C["sucio"] or not _C["ruta"]:
            return
        datos = {"version": CACHE_VERSION, "listas": dict(_C["listas"])}
        ruta = Path(_C["ruta"])
        _C["sucio"] = False
    try:
        tmp = ruta.with_suffix(".tmp")
        tmp.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
        tmp.replace(ruta)
    except OSError:
        pass


def _analizar_directo(path):
    """Si el archivo esta tomado por otro programa, se lee una copia temporal (el original no se toca)."""
    try:
        return bom_colores.analizar(path)
    except PermissionError:
        tmp = Path(tempfile.mkdtemp(prefix="ldm_")) / path.name
        try:
            shutil.copy2(path, tmp)
            return bom_colores.analizar(tmp)
        finally:
            shutil.rmtree(tmp.parent, ignore_errors=True)


def _leer_con_copia(path):
    """Colores de la lista. Reusa la lectura anterior si el archivo no cambió (misma fecha de modificación y tamaño)."""
    if not _cache_activa():
        return _analizar_directo(path)
    path = Path(path)
    listas = _cache_listas()
    try:
        st = path.stat()
        marca = [st.st_mtime_ns, st.st_size]
    except OSError:
        return _analizar_directo(path)
    hit = listas.get(str(path))
    if hit and hit.get("m") == marca:
        with _CL:
            _C["reusadas"] += 1
        return copy.deepcopy(hit["r"])
    r = _analizar_directo(path)
    with _CL:
        _C["leidas"] += 1
        listas[str(path)] = {"m": marca, "r": r}
        _C["sucio"] = True
    return r


def _resolver_acceso(p):
    """('google', url) | ('archivo', Path) | ('roto', motivo)."""
    nombre = Path(p).name.lower()
    if p.suffix.lower() in (".gsheet", ".gdoc"):                    # archivo de Drive para escritorio: trae el id adentro
        return "google", str(p)
    if ".gsheet" in nombre or ".gdoc" in nombre:                    # «X.gsheet - Acceso directo.lnk»: la lista vive en Google Drive
        try:
            info = linkmod.read_link(p)
            raw = next((str(r) for r in info.get("raws", []) if str(r).lower().endswith(engine.GOOGLE_EXTS)), "") or info.get("url", "")
            if raw:
                return "google", raw
        except Exception:
            pass
        return "google", nombre
    try:
        info = linkmod.read_link(p)
    except Exception as e:
        return "roto", f"no se pudo leer el acceso directo ({type(e).__name__})"
    if any(str(r).lower().endswith(engine.GOOGLE_EXTS) for r in info.get("raws", [])):
        return "google", next(str(r) for r in info["raws"] if str(r).lower().endswith(engine.GOOGLE_EXTS))
    if info.get("url"):
        return ("google", info["url"]) if "google.com" in info["url"] else ("roto", "enlace web que no es de Google")
    for raw in info.get("raws", []):
        cand = Path(raw)
        if cand.suffix.lower() in engine.EXTS and cand.exists():
            return "archivo", cand
    return "roto", "el acceso directo apunta a algo que no existe o no es una planilla"


def escanear_producto(fam, nombre, carpeta):
    fila = {"familia": fam, "producto": nombre, "carpeta": str(carpeta), "estado": "", "archivo": "", "via_acceso": "", "hoja": "",
            "filas": 0, "blanco": 0, "amarillo": 0, "naranja": 0, "otro": 0, "pct_blanco": "", "pct_amarillo": "", "pct_naranja": "",
            "pase": "", "detalle": "", "otras_listas": 0, "colores": {}, "muestra": {}, "lineas": [], "obsoletas": []}
    obsoletas = []
    archivos = _recorrer(carpeta, obsoletas)
    fila["obsoletas"] = obsoletas
    planillas, accesos = _candidatas(archivos)
    fila["otras_listas"] = max(0, len(planillas) - 1)
    cands, google, roto = [], [], ""            # cands: (clave de versión, local?, ruta, vía)
    for pth in planillas:
        i = engine.file_info(pth.name)
        cands.append(((i["v"], i["r"]) if i else (0, 0), 1, pth, ""))
    for a in accesos:
        tipo, dato = _resolver_acceso(a)
        i = engine.file_info(a.name)
        clave = (i["v"], i["r"], i["tag"]) if i else (0, 0, "")
        if tipo == "archivo":
            cands.append((clave[:2], 1, dato, str(a)))
        elif tipo == "google":
            google.append((clave[:2], clave[2], a, dato))
        elif not roto:
            roto = f"{a.name}: {dato}"
    en_drive, aviso_drive = drive_de_producto(nombre, carpeta)
    for li in (en_drive or {}).get("listas", []):          # después de los accesos directos: a igual versión gana el acceso directo de Z:
        google.append((li["clave"], li["tag"], engine.ruta_virtual(li["partes"]), google_drive.url_de(li["id"]), li))
    mejor_local = max(cands, key=lambda c: (c[0], c[1]), default=None)
    mejor_google = max(google, key=lambda g: g[0], default=None)
    objetivo, via = (mejor_local[2], mejor_local[3]) if mejor_local else (None, "")
    if mejor_google and (mejor_local is None or mejor_google[0] > mejor_local[0]):
        # la versión vigente está en Google Sheets: la copia local (si hay) quedó vieja y NO sirve para decidir
        if google_drive.configurado():
            return _desde_google(fila, mejor_google, objetivo)
        fila["estado"] = "solo_google_sheets"
        fila["archivo"] = str(objetivo or "")
        fila["detalle"] = (f"la versión vigente ({mejor_google[1] or mejor_google[2].name}) está en Google Sheets; hace falta la cuenta de servicio de Google para leerla"
                           + (f". La última copia local ({Path(str(objetivo)).name}) está desactualizada" if objetivo else ""))
        return fila
    if objetivo is None:
        fila["estado"] = "acceso_roto" if roto else "sin_lista"
        fila["detalle"] = (roto or "no se encontró ninguna lista de materiales fuera de OBSOLETO") + (f" · {aviso_drive}" if aviso_drive else "")
        return fila
    fila["otras_listas"] = max(0, len(cands) - 1)
    fila["archivo"], fila["via_acceso"] = str(objetivo), via
    try:
        r = _leer_con_copia(objetivo)
    except Exception as e:
        fila["estado"] = "ilegible"
        fila["detalle"] = f"no se pudo leer ({type(e).__name__}: {str(e)[:80]})"
        return fila
    fila.update({k: r[k] for k in ("filas", "blanco", "amarillo", "naranja", "otro", "hoja")})
    fila["colores"], fila["muestra"], fila["lineas"] = r["colores"], r.get("muestra", {}), r.get("lineas", [])
    if r["filas"]:
        for k in ("blanco", "amarillo", "naranja"):
            fila["pct_" + k] = round(100 * r[k] / r["filas"], 1)
    clave, texto = decision(r)
    fila["estado"] = "leida" if clave != "sin_filas" else "sin_filas"
    fila["pase"], fila["detalle"] = clave, texto + (f" · {r['aviso']}" if r.get("aviso") else "")
    if any(len(g) < 5 for g in google):
        fila["detalle"] += " · además hay acceso a Google Sheets en la carpeta"
    if any(len(g) == 5 for g in google):
        fila["detalle"] += " · en Google Drive hay una versión anterior o igual de la lista"
    if aviso_drive:
        fila["detalle"] += f" · {aviso_drive}"
    return fila


# ------------------------------------------------------------------ producto de un pedido -> su carpeta
def _fecha_nombre(nombre):
    import datetime as dt
    m = engine.DATE_RE.search(nombre)
    if not m:
        return None
    d, mo, a = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return dt.date(a if a > 99 else 2000 + a, mo, d)
    except ValueError:
        return None


def versiones_producto(carpeta):
    """Todas las listas de materiales de la carpeta (fuera de OBSOLETO) con versión, revisión y fecha del nombre, cuál es la vigente
    (REGLA: se usa siempre la última = mayor versión y, dentro de ella, mayor revisión; si empatan, la fecha más nueva) y los avisos de
    inconsistencia. SOLO LECTURA: mira nombres, no abre archivos."""
    planillas, accesos = _candidatas(_recorrer(carpeta))
    items = []
    for pth in planillas:
        items.append({"archivo": pth.name, "via": "archivo local", "pth": pth})
    for a in accesos:
        tipo, dato = _resolver_acceso(a)
        items.append({"archivo": a.name, "via": {"google": "Google Sheets (acceso directo)", "archivo": "archivo local (acceso directo)", "roto": "acceso directo roto"}[tipo], "pth": a})
    en_drive, _aviso = drive_de_producto(Path(carpeta).name, carpeta)
    if en_drive:
        con_acceso = {re.sub(r"\.gsheet.*$", "", it["archivo"], flags=re.I).strip().lower() for it in items if it["via"].startswith("Google Sheets")}
        for li in en_drive["listas"]:
            if li["nombre"].strip().lower() not in con_acceso:
                items.append({"archivo": li["nombre"], "via": "Google Drive (sin acceso directo en Z:)", "pth": None})
    for it in items:
        i = engine.file_info(it["archivo"])
        it["tag"] = i["tag"] if i else ""
        it["clave"] = (i["v"], i["r"]) if i else None
        it["fecha"] = _fecha_nombre(it["archivo"])
    con_version = [it for it in items if it["clave"] is not None and not it["via"].endswith("roto")]
    vigente = max(con_version, key=lambda it: (it["clave"], it["fecha"] or __import__("datetime").date.min), default=None)
    avisos = []
    # REGLA DE NICO (17/12/2026): en una carpeta pueden convivir VARIAS VERSIONES (L1V1 junto a L2V2, un .ods viejo al lado del Google Sheets nuevo), pero NUNCA
    # dos REVISIONES de la misma versión (L1V1R1 y L1V1R2): la anterior va a OBSOLETO. El formato del nombre no es una regla estricta (un «Ldm_V1_R1» no es un error).
    # Se avisa solo de lo que rompe esa regla; el resto (versión vieja al lado, nombre distinto, fecha, copia local vieja) NO es un problema.
    grupos = {}
    for it in con_version:
        i = engine.file_info(it["archivo"])
        grupos.setdefault((i["kind"], i["n"], i["v"]), []).append(it)
    for its in grupos.values():
        if len(its) < 2:
            continue
        etiquetas = sorted({it["tag"] for it in its})
        if len(etiquetas) > 1:
            avisos.append(f"hay dos revisiones de la misma versión fuera de OBSOLETO ({', '.join(etiquetas)}): solo puede quedar la última, la anterior debe ir a OBSOLETO")
        else:
            avisos.append(f"hay dos archivos con la misma versión y revisión {etiquetas[0]} fuera de OBSOLETO: no se sabe cuál es el vigente (¿una copia?)")
    return [{"archivo": it["archivo"], "via": it["via"], "version": it["tag"], "fecha": f"{it['fecha']:%d-%m-%Y}" if it["fecha"] else "", "vigente": it is vigente} for it in items], avisos


def _desde_google(fila, mejor, local):
    """Lee la versión vigente desde Google Sheets (cuenta de servicio, solo lectura) y completa la fila como si fuera local."""
    de_drive = mejor[4] if len(mejor) > 4 else None       # lista de la unidad de Drive sin acceso directo en Z:
    nombre = (de_drive or {}).get("nombre") or mejor[1] or mejor[2].name
    fila["via_acceso"] = ("Google Drive: " + de_drive["ruta"]) if de_drive else str(mejor[2])
    try:
        try:
            ar = google_drive.arbol()                # mapa de la unidad (se reusa 5 minutos): evita una consulta por carpeta
        except Exception:
            ar = None
        fid = de_drive["id"] if de_drive else google_drive.resolver_rapido(mejor[3], ar)
        if not fid:
            raise LookupError("no se pudo saber a qué archivo de Google apunta el acceso directo")
        r = _analizar_google(fid, (de_drive or {}).get("modified") or ((ar or {}).get("items", {}).get(fid) or {}).get("modified", ""))
    except Exception as e:
        fila["estado"] = "google_sin_acceso"
        fila["archivo"] = str(local or "")
        fila["detalle"] = f"la versión vigente ({nombre}) está en Google Sheets y no se pudo leer: {str(e)[:160]}"
        return fila
    fila["google_id"] = fid
    fila["archivo"] = f"google:{fid}"
    fila.update({k: r[k] for k in ("filas", "blanco", "amarillo", "naranja", "otro", "hoja")})
    fila["colores"], fila["muestra"], fila["lineas"] = r["colores"], r.get("muestra", {}), r.get("lineas", [])
    if r["filas"]:
        for k in ("blanco", "amarillo", "naranja"):
            fila["pct_" + k] = round(100 * r[k] / r["filas"], 1)
    clave, texto = decision(r)
    fila["estado"] = "leida" if clave != "sin_filas" else "sin_filas"
    origen = "Google Drive, sin acceso directo en Z:" if de_drive else "Google Sheets"
    fila["pase"], fila["detalle"] = clave, texto + f" · leída desde {origen} ({nombre})" + (f" · {r['aviso']}" if r.get("aviso") else "")
    return fila


def _analizar_google(fid, modificado):
    """Colores de una lista de Google Sheets. Reusa la lectura anterior si en Drive no cambió (misma fecha de modificación): el segundo
    recorrido solo vuelve a leer las listas que alguien tocó (Google limita las lecturas por minuto)."""
    if not _cache_activa() or not modificado:
        return google_drive.analizar(fid)
    listas = _cache_listas()
    clave = "google:" + fid
    hit = listas.get(clave)
    if hit and hit.get("m") == [modificado]:
        with _CL:
            _C["reusadas"] += 1
        return copy.deepcopy(hit["r"])
    r = google_drive.analizar(fid)
    with _CL:
        _C["leidas"] += 1
        listas[clave] = {"m": [modificado], "r": r}
        _C["sucio"] = True
    return r


def leer_filas_de(fila, maximo=400):
    """Filas (con código y color) de una fila del escáner ya «leida»: local o Google."""
    if str(fila["archivo"]).startswith("google:"):
        return google_drive.leer_filas(fila["archivo"][7:], maximo)
    return bom_colores.leer_filas(fila["archivo"], maximo)


def _clave(texto):
    return re.sub(r"[^A-Z0-9]", "", str(texto or "").upper())


def indice_productos(raiz, filtro_familia=""):
    """{codigo_normalizado: [(familia, nombre_carpeta, Path)]} para buscar la carpeta de un código de artículo."""
    prods, _ = _productos(raiz, filtro_familia)
    idx = {}
    for fam, nom, carpeta in prods:
        idx.setdefault(_clave(_codigo_de_carpeta(nom)), []).append((fam, nom, carpeta))
    return idx


def carpeta_de_codigo(idx, codigo):
    """Carpeta del producto cuyo código es el del artículo (primera palabra del nombre de carpeta idéntica al código).
    Devuelve (lista_de_coincidencias, aviso). Más de una coincidencia = ambiguo."""
    k = _clave(codigo)
    if not k:
        return [], "el renglón no tiene código"
    exactas = idx.get(k, [])
    if exactas:
        return exactas, ""
    parecidas = [x for kk, v in idx.items() if kk.startswith(k) for x in v]
    if parecidas:
        return parecidas, "no hay carpeta con ese nombre exacto: se encontraron carpetas que empiezan igual"
    return [], "no se encontró la carpeta del producto"
