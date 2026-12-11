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
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

from app.config import settings
from app.ldm import (MARCAS_PRODUCTO, decision, escanear_producto, _productos)    # noqa: F401  (los tests las usan desde aca)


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
