"""Lectura de listas de materiales (LDM) por producto, SOLO LECTURA. Lo usan el escaner (escanear_listas_materiales.py) y el pase
de verde a azul. Nunca modifica, mueve ni borra nada en las carpetas de documentos."""
import os
import re
import shutil
import tempfile
from pathlib import Path

from . import bom_colores, engine, links as linkmod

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
    return nombre.lower() == "obsoleto" or nombre.lower().startswith("obsoleto")


def _recorrer(carpeta):
    """Archivos de un producto (carpeta y subcarpetas) sin entrar a OBSOLETO. Devuelve [(Path, en_carpeta_de_lista)]."""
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
                if _es_obsoleto(e.name) or e.name.lower() in (".git", "_registros", "$recycle.bin"):
                    continue
                pila.append((d / e.name, en_lista or bool(CARPETA_LISTA.search(e.name))))
            elif not e.name.startswith(("~$", ".~lock", ".tmp_")):
                out.append((d / e.name, en_lista))
    return out


def _productos(raiz, filtro_familia=""):
    """[(familia, nombre_producto, carpeta)]. Producto = carpeta dentro de Productos_Catalogo / Productos_Especiales; si la
    raiz no tiene ese esquema, se usa familia/producto (dos niveles)."""
    raiz = Path(raiz)
    res, con_marca = [], False
    try:
        familias = sorted((p for p in raiz.iterdir() if p.is_dir() and not _es_obsoleto(p.name)), key=lambda p: p.name.lower())
    except OSError as e:
        raise SystemExit(f"No se puede leer {raiz}: {e}")
    for fam in familias:
        if filtro_familia and filtro_familia.lower() not in fam.name.lower():
            continue
        try:
            hijos = sorted((p for p in fam.iterdir() if p.is_dir() and not _es_obsoleto(p.name)), key=lambda p: p.name.lower())
        except OSError:
            continue
        marcados = [h for h in hijos if h.name.lower() in MARCAS_PRODUCTO]
        if marcados:
            con_marca = True
            for m in marcados:
                try:
                    for prod in sorted((p for p in m.iterdir() if p.is_dir() and not _es_obsoleto(p.name)), key=lambda p: p.name.lower()):
                        res.append((fam.name, prod.name, prod))
                except OSError:
                    continue
        else:
            for h in hijos:
                res.append((fam.name, h.name, h))
    return res, con_marca


def _codigo_de_carpeta(nombre):
    return nombre.split()[0] if nombre.strip() else nombre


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


def _leer_con_copia(path):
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


def _resolver_acceso(p):
    """('google', url) | ('archivo', Path) | ('roto', motivo)."""
    try:
        info = linkmod.read_link(p)
    except Exception as e:
        return "roto", f"no se pudo leer el acceso directo ({type(e).__name__})"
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
            "pase": "", "detalle": "", "otras_listas": 0, "colores": {}, "muestra": {}}
    archivos = _recorrer(carpeta)
    planillas, accesos = _candidatas(archivos)
    fila["otras_listas"] = max(0, len(planillas) - 1)
    objetivo, via = (planillas[0], "") if planillas else (None, "")
    google = []
    for a in accesos:
        tipo, dato = _resolver_acceso(a)
        if tipo == "archivo" and objetivo is None:
            objetivo, via = dato, str(a)
        elif tipo == "google":
            google.append((a, dato))
        elif tipo == "roto" and objetivo is None:
            fila["detalle"] = f"{a.name}: {dato}"
    if objetivo is None:
        if google:
            fila["estado"] = "solo_google_sheets"
            fila["detalle"] = f"la lista está en Google Sheets ({google[0][0].name}): hace falta la cuenta de servicio de Google para leerla"
        else:
            fila["estado"] = "acceso_roto" if fila["detalle"] else "sin_lista"
            fila["detalle"] = fila["detalle"] or "no se encontró ninguna lista de materiales fuera de OBSOLETO"
        return fila
    fila["archivo"], fila["via_acceso"] = str(objetivo), via
    try:
        r = _leer_con_copia(objetivo)
    except Exception as e:
        fila["estado"] = "ilegible"
        fila["detalle"] = f"no se pudo leer ({type(e).__name__}: {str(e)[:80]})"
        return fila
    fila.update({k: r[k] for k in ("filas", "blanco", "amarillo", "naranja", "otro", "hoja")})
    fila["colores"], fila["muestra"] = r["colores"], r.get("muestra", {})
    if r["filas"]:
        for k in ("blanco", "amarillo", "naranja"):
            fila["pct_" + k] = round(100 * r[k] / r["filas"], 1)
    clave, texto = decision(r)
    fila["estado"] = "leida" if clave != "sin_filas" else "sin_filas"
    fila["pase"], fila["detalle"] = clave, texto + (f" · {r['aviso']}" if r.get("aviso") else "")
    if google:
        fila["detalle"] += " · además hay acceso a Google Sheets en la carpeta"
    return fila


# ------------------------------------------------------------------ producto de un pedido -> su carpeta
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
