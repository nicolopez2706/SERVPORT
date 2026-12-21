"""Muestra CÓMO lee el portal las filas amarillas/naranjas de UNA lista de materiales: qué columna toma como código, cuál como detalle y cuál como referencia,
y lo que guardaría el recorrido de Z: frente a lo que sale de «Código Magnus». SOLO LEE: no modifica la lista.

Sirve para ver por qué una fila aparece con código «K5» y detalle «K5» (la referencia del circuito leída como código).

Uso (PowerShell COMÚN, con Z: conectado):
    cd C:\\servport\\backend
    .\\.venv\\Scripts\\python.exe ..\\scripts\\revisar_lectura_lista.py "Z:\\Doc_Productos\\...\\LISTA_L1V1R0.ods"
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from app import bom_colores as bc          # noqa: E402
from app import cruce_amarillos as ca      # noqa: E402


def main(ruta):
    p = Path(ruta)
    ext = p.suffix.lower()
    hoja, filas = bc._leer_xlsx(p) if ext in (".xlsx", ".xlsm") else bc._leer_xls(p) if ext == ".xls" else bc._leer_ods(p)
    print(f"Archivo: {p}\nHoja: {hoja} · {len(filas)} filas")
    col = ca._columnas_estrictas(filas)
    if not col:
        print("No se reconoció el encabezado de columnas.")
        return
    i, ccod, cdet, cref = col
    enc = [t for t, _ in filas[i]]
    nom = lambda k: f"columna {k + 1} «{enc[k]}»" if k is not None and k < len(enc) else "(no hay)"
    print(f"Encabezado en la fila {i + 1}: {enc}")
    print(f"  Código  -> {nom(ccod)}\n  Detalle -> {nom(cdet)}\n  Referencia -> {nom(cref)}")
    pcod, pdet, _ = bc._columnas(filas[i])
    print(f"  (lectura del recorrido: código -> {nom(pcod)} · detalle -> {nom(pdet)})")
    r = bc.clasificar_filas(filas)
    print(f"\nFilas: {r['filas']} · amarillas {r['amarillo']} · naranjas {r['naranja']}\n")
    print(f"{'Fila':>5}  {'Color':9} {'Código que guardaría el recorrido':36} {'Detalle que guardaría':40} Código Magnus real")
    for x in r["lineas"]:
        celdas = filas[x["fila"] - 1]
        real = str(celdas[ccod][0]).strip() if ccod is not None and ccod < len(celdas) else ""
        print(f"{x['fila']:>5}  {x['color']:9} {x['codigo'][:34]:36} {x['detalle'][:38]:40} {real or '(vacío: sin código)'}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
