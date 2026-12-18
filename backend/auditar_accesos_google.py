"""Revisa TODOS los accesos directos de Doc_Productos (Z:) y dice, uno por uno, si la cuenta de servicio de Google puede LEER y EDITAR
el archivo al que apuntan. SOLO LECTURA: no abre contenido, no modifica nada en Z: ni en Google.

Uso (PowerShell COMÚN, dentro de backend):
    python auditar_accesos_google.py Z:\\Doc_Productos            -> informe en data\\informes_ldm\\accesos_google.csv
    python auditar_accesos_google.py Z:\\Doc_Productos --sin-google  (solo clasifica los accesos, sin consultar Google)
Salida: una línea por acceso directo con tipo (google / archivo local / roto), id de Google, lectura (sí/no), edición (sí/no) y el motivo si falla.
Las carpetas OBSOLETO no se recorren."""
import argparse
import csv
import os
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from app import google_drive, ldm  # noqa: E402

COLUMNAS = ["carpeta", "acceso", "tipo", "destino", "id_google", "lectura", "edicion", "detalle"]


def accesos(raiz):
    for base, dirs, files in os.walk(raiz):
        dirs[:] = [d for d in dirs if not ldm._es_obsoleto(d)]
        for f in files:
            if f.lower().endswith(ldm.LINKS_EXT):
                yield Path(base) / f


def revisar(raiz, con_google=True, limite=0, avance=None):
    filas, cache = [], {}
    for n, a in enumerate(accesos(raiz), 1):
        if limite and n > limite:
            break
        fila = dict.fromkeys(COLUMNAS, "")
        fila["carpeta"], fila["acceso"] = str(a.parent), a.name
        tipo, dato = ldm._resolver_acceso(a)
        fila["tipo"] = {"google": "google", "archivo": "archivo local", "roto": "roto"}[tipo]
        fila["destino"] = str(dato)
        if tipo == "roto":
            fila["detalle"] = str(dato)
        elif tipo == "archivo":
            fila["lectura"] = "sí (archivo en Z:, solo lectura)"
            fila["edicion"] = "no (Z: es de solo lectura para el portal)"
        elif con_google:
            try:
                fid = google_drive.resolver(dato)
                if not fid:
                    raise LookupError("no se pudo saber a qué archivo de Google apunta")
                fila["id_google"] = fid
                if fid not in cache:
                    cache[fid] = google_drive.permisos(fid)
                p = cache[fid]
                fila["lectura"], fila["edicion"] = "sí", "sí" if p["edicion"] else "no (solo lector)"
            except Exception as e:
                fila["lectura"] = fila["edicion"] = "no"
                fila["detalle"] = f"{type(e).__name__}: {str(e)[:160]}"
        filas.append(fila)
        if avance and n % 25 == 0:
            avance(n)
    return filas


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("raiz")
    ap.add_argument("--salida", default=str(Path(__file__).resolve().parent / "data" / "informes_ldm"))
    ap.add_argument("--sin-google", action="store_true")
    ap.add_argument("--limite", type=int, default=0, help="revisar solo los primeros N accesos (para probar)")
    a = ap.parse_args(argv)
    if not Path(a.raiz).is_dir():
        print("No existe la carpeta:", a.raiz)
        return 2
    con_google = not a.sin_google
    if con_google and not google_drive.configurado():
        print("Falta conectar la cuenta de servicio de Google (variable GOOGLE_CREDENCIALES en .env). Ver docs/GOOGLE_CUENTA_SERVICIO.md.")
        print("Mientras tanto se puede clasificar sin consultar Google con --sin-google.")
        return 2
    filas = revisar(a.raiz, con_google, a.limite, lambda n: print(f"  … {n} accesos revisados"))
    salida = Path(a.salida)
    salida.mkdir(parents=True, exist_ok=True)
    with open(salida / "accesos_google.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNAS, delimiter=";")
        w.writeheader()
        w.writerows(filas)
    c = Counter(f["tipo"] for f in filas)
    print(f"Accesos directos revisados: {len(filas)}  (a Google: {c['google']}, a archivos locales: {c['archivo local']}, rotos: {c['roto']})")
    if con_google:
        g = [f for f in filas if f["tipo"] == "google"]
        print(f"De los de Google: leen {sum(f['lectura'] == 'sí' for f in g)} · editan {sum(f['edicion'] == 'sí' for f in g)} · sin acceso {sum(f['lectura'] == 'no' for f in g)}")
        for f in [x for x in g if x["lectura"] == "no"][:8]:
            print("   sin acceso:", f["acceso"], "→", f["detalle"])
    print("Informe:", salida / "accesos_google.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
