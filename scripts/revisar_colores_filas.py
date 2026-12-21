"""Comprueba, fila por fila, de qué COLOR está pintada de verdad cada fila de una exportación de listas (naranja o amarillo). SOLO LEE: no modifica ninguna lista.

Para cada fila de la exportación abre la lista original (columna «Archivo (ruta completa)»), mira el relleno de cada celda con texto de esa fila
(la misma lectura que usa el portal) y muestra el color real de cada celda y la clase que el portal le da (blanco / amarillo / naranja / otro).
Regla del portal: la fila toma el color MÁS grave de sus celdas (naranja > amarillo > otro > blanco).

Uso (PowerShell COMÚN, en tu PC con Z: conectado):
    cd C:\\servport\\backend
    .\\.venv\\Scripts\\python.exe ..\\scripts\\revisar_colores_filas.py "C:\\ruta\\listas_amarillos.xlsx"
    .\\.venv\\Scripts\\python.exe ..\\scripts\\revisar_colores_filas.py "C:\\ruta\\listas_amarillos.xlsx" --solo NARANJA     # solo las filas cuya Observación contiene NARANJA
Opcional: --hoja "Amarillos - Abastecimiento" para elegir la hoja (por defecto, la primera).
"""
import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from app import bom_colores as bc          # noqa: E402


def leer(ruta):
    p = Path(ruta)
    ext = p.suffix.lower()
    if ext in (".xlsx", ".xlsm"):
        return bc._leer_xlsx(p)
    if ext == ".xls":
        return bc._leer_xls(p)
    if ext == ".ods":
        return bc._leer_ods(p)
    raise ValueError(f"formato no soportado: {ext}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("excel", help="exportación de filas amarillas o naranjas del portal")
    ap.add_argument("--solo", help="texto que tiene que contener la columna Observación")
    ap.add_argument("--hoja", help="nombre de la hoja de la exportación")
    a = ap.parse_args()
    import openpyxl
    wb = openpyxl.load_workbook(a.excel, read_only=True, data_only=True)
    ws = wb[a.hoja] if a.hoja else wb[wb.sheetnames[0]]
    filas = list(ws.iter_rows(values_only=True))
    enc = [str(x or "").strip() for x in filas[0]]
    def col(*nombres):
        for i, e in enumerate(enc):
            if any(n.lower() in e.lower() for n in nombres):
                return i
        return None
    c_obs, c_fila, c_cod, c_ruta = col("observ"), col("fila en"), col("código", "codigo"), col("archivo (ruta")
    if c_fila is None or c_ruta is None:
        sys.exit("La hoja no tiene las columnas «Fila en la planilla» y «Archivo (ruta completa)».")
    cache, final, n = {}, Counter(), 0
    for f in filas[1:]:
        if not f or f[c_ruta] in (None, ""):
            continue
        obs = str(f[c_obs] or "") if c_obs is not None else ""
        if a.solo and a.solo.lower() not in obs.lower():
            continue
        ruta, nfila = str(f[c_ruta]), int(f[c_fila])
        if ruta not in cache:
            try:
                cache[ruta] = leer(ruta)[1]
            except Exception as e:                       # archivo que no se puede abrir: se cuenta y se sigue
                cache[ruta] = e
        datos = cache[ruta]
        if isinstance(datos, Exception):
            print(f"[{Path(ruta).name}] fila {nfila}: NO SE PUDO LEER ({type(datos).__name__})")
            final["no se pudo leer"] += 1
            continue
        if not 1 <= nfila <= len(datos):
            print(f"[{Path(ruta).name}] fila {nfila}: la lista tiene solo {len(datos)} filas")
            final["fila inexistente"] += 1
            continue
        celdas = [(t, c) for t, c in datos[nfila - 1] if t not in (None, "")]
        clases = [bc.hex_a_clase(c) for _, c in celdas]
        peor = max(clases, key=lambda x: bc.SEVERIDAD[x]) if clases else "sin celdas"
        final[peor] += 1
        n += 1
        det = " | ".join(f"{str(t)[:18]}={c or 'sin relleno'}→{cl}" for (t, c), cl in zip(celdas, clases))
        print(f"{Path(ruta).name} · fila {nfila} · código {f[c_cod] if c_cod is not None else ''} · obs «{obs[:30]}» → portal: {peor.upper()}\n    {det}")
    print(f"\nFilas revisadas: {n}. Color final según el portal: " + ", ".join(f"{k}: {v}" for k, v in final.most_common()))


if __name__ == "__main__":
    main()
