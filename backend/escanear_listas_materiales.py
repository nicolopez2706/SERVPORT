"""Escaner de LISTAS DE MATERIALES (LDM) de la carpeta de documentos de productos. SOLO LECTURA: no modifica, mueve ni borra nada
en Z: (ni en ninguna otra carpeta); lo unico que escribe son los informes .csv en la carpeta de salida.

Para cada producto lee su LDM mas nueva (la mas alta L<n>V<v>R<r>, o LDM-<codigo>-...), cuenta cuantas filas estan en blanco,
amarillo o naranja y arma:
  * listas_productos.csv   un renglon por producto: archivo usado, filas, % de cada color, y que haria la regla de pase a azul
  * listas_familias.csv    un renglon por familia: cuantos productos hay, cuantos tienen lista, % de filas por color
  * listas_sin_lista.csv   productos sin lista de materiales (o con una que no se pudo leer)
  * listas_colores.csv     colores reales encontrados y como se interpreto cada uno (para revisar que el criterio es el correcto)
No mira dentro de las carpetas OBSOLETO. Los accesos directos a Google Sheets se cuentan aparte: sin una cuenta de servicio
de Google no se pueden leer.

Uso (dentro de backend, con el entorno virtual):
    python escanear_listas_materiales.py                     (usa DOCS_ROOT del .env)
    python escanear_listas_materiales.py "Z:\\Doc_Productos"
    python escanear_listas_materiales.py --familia RIT       (solo carpetas de familia cuyo nombre contiene RIT)
    python escanear_listas_materiales.py --limite 30         (prueba rapida: los primeros 30 productos)
    python escanear_listas_materiales.py --salida C:\\informes
"""
import argparse
import csv
import os
import re
import shutil
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

from app import bom_colores, engine, links as linkmod
from app.config import settings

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
            "pase": "", "detalle": "", "otras_listas": 0, "colores": {}}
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
    fila["colores"] = r["colores"]
    if r["filas"]:
        for k in ("blanco", "amarillo", "naranja"):
            fila["pct_" + k] = round(100 * r[k] / r["filas"], 1)
    clave, texto = decision(r)
    fila["estado"] = "leida" if clave != "sin_filas" else "sin_filas"
    fila["pase"], fila["detalle"] = clave, texto + (f" · {r['aviso']}" if r.get("aviso") else "")
    if google:
        fila["detalle"] += " · además hay acceso a Google Sheets en la carpeta"
    return fila


# ------------------------------------------------------------------ informes
def _csv(path, cabecera, filas):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(cabecera)
        w.writerows(filas)


def _resumen_familias(filas):
    por = defaultdict(list)
    for f in filas:
        por[f["familia"]].append(f)
    out = []
    for fam, lst in sorted(por.items(), key=lambda x: x[0].lower()):
        leidas = [f for f in lst if f["estado"] == "leida"]
        tot = sum(f["filas"] for f in leidas)
        pct = lambda k: round(100 * sum(f[k] for f in leidas) / tot, 1) if tot else ""
        c = Counter(f["pase"] for f in leidas)
        out.append([fam, len(lst), len(leidas), sum(f["estado"] == "solo_google_sheets" for f in lst),
                    sum(f["estado"] in ("sin_lista", "acceso_roto") for f in lst), sum(f["estado"] in ("ilegible", "sin_filas") for f in lst),
                    tot, pct("blanco"), pct("amarillo"), pct("naranja"),
                    c["pasa"], c["pasa_con_tarea"], c["bloquea"], c["revisar"]])
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Escáner SOLO LECTURA de listas de materiales.")
    ap.add_argument("raiz", nargs="?", help="carpeta de documentos (por defecto DOCS_ROOT del .env)")
    ap.add_argument("--salida", help="carpeta donde dejar los informes (por defecto backend/data/informes_ldm)")
    ap.add_argument("--familia", default="", help="solo carpetas de familia cuyo nombre contenga este texto")
    ap.add_argument("--limite", type=int, default=0, help="procesar solo los primeros N productos (prueba)")
    a = ap.parse_args(argv)
    raiz = Path(a.raiz) if a.raiz else settings.docs_root
    if not raiz.exists():
        print(f"No existe la carpeta: {raiz}")
        return 1
    salida = Path(a.salida) if a.salida else settings.data_dir / "informes_ldm"
    salida.mkdir(parents=True, exist_ok=True)
    print(f"Carpeta: {raiz}\nSolo lectura. Informes en: {salida}")
    prods, con_marca = _productos(raiz, a.familia)
    if not con_marca:
        print("Aviso: no encontré carpetas «Productos_Catalogo» / «Productos_Especiales»; tomo familia/producto (dos niveles).")
    if a.limite:
        prods = prods[: a.limite]
    print(f"{len(prods)} productos para revisar…", flush=True)
    t0, filas = time.time(), []
    for i, (fam, nom, carpeta) in enumerate(prods, 1):
        try:
            filas.append(escanear_producto(fam, nom, carpeta))
        except Exception as e:                                     # un producto roto no frena el resto
            filas.append({"familia": fam, "producto": nom, "carpeta": str(carpeta), "estado": "ilegible", "archivo": "", "via_acceso": "",
                          "hoja": "", "filas": 0, "blanco": 0, "amarillo": 0, "naranja": 0, "otro": 0, "pct_blanco": "", "pct_amarillo": "",
                          "pct_naranja": "", "pase": "", "detalle": f"error inesperado: {type(e).__name__}: {str(e)[:80]}",
                          "otras_listas": 0, "colores": {}})
        if i % 50 == 0 or i == len(prods):
            print(f"  {i}/{len(prods)}  ({time.time() - t0:.0f}s)", flush=True)

    _csv(salida / "listas_productos.csv",
         ["familia", "producto", "estado", "pase_a_azul", "filas", "blanco", "amarillo", "naranja", "otro", "% blanco", "% amarillo",
          "% naranja", "archivo", "via acceso directo", "hoja", "otras listas vigentes", "detalle"],
         [[f["familia"], f["producto"], f["estado"], f["pase"], f["filas"], f["blanco"], f["amarillo"], f["naranja"], f["otro"],
           f["pct_blanco"], f["pct_amarillo"], f["pct_naranja"], f["archivo"], f["via_acceso"], f["hoja"], f["otras_listas"], f["detalle"]]
          for f in filas])
    _csv(salida / "listas_familias.csv",
         ["familia", "productos", "con lista leída", "solo Google Sheets", "sin lista", "ilegibles/sin filas", "filas leídas", "% blanco",
          "% amarillo", "% naranja", "pasan", "pasan con tarea", "bloquean", "a revisar"], _resumen_familias(filas))
    _csv(salida / "listas_sin_lista.csv", ["familia", "producto", "estado", "detalle", "carpeta"],
         [[f["familia"], f["producto"], f["estado"], f["detalle"], f["carpeta"]] for f in filas
          if f["estado"] in ("sin_lista", "acceso_roto", "ilegible", "sin_filas", "solo_google_sheets")])
    colores = Counter()
    for f in filas:
        for k, n in f["colores"].items():
            colores[k] += n
    _csv(salida / "listas_colores.csv", ["color encontrado → como se interpretó", "celdas"], colores.most_common())

    est = Counter(f["estado"] for f in filas)
    pase = Counter(f["pase"] for f in filas if f["estado"] == "leida")
    print("\n=== RESUMEN ===")
    print(f"Productos revisados: {len(filas)}  (en {time.time() - t0:.0f} s)")
    for k, t in (("leida", "con lista leída"), ("solo_google_sheets", "solo con lista en Google Sheets (no se lee todavía)"),
                 ("sin_lista", "SIN lista de materiales"), ("acceso_roto", "con acceso directo roto"), ("ilegible", "con lista ilegible"),
                 ("sin_filas", "con lista sin filas de datos")):
        print(f"  {t}: {est[k]}")
    print("Según la regla de pase a azul (solo las leídas): " + ", ".join(f"{k} {v}" for k, v in sorted(pase.items())))
    print(f"\nInformes: {salida}\n  listas_productos.csv · listas_familias.csv · listas_sin_lista.csv · listas_colores.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
