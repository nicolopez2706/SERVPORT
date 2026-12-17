"""Revisa las carpetas que el recorrido marcó «sin_lista» y dice POR QUÉ (para saber si el número es correcto o si se está perdiendo alguna lista).
SOLO LECTURA: recorre Z: sin abrir ni modificar nada. Uso (PowerShell COMÚN, dentro de backend):  .\\.venv\\Scripts\\python.exe diagnostico_sin_lista.py
Clasifica cada carpeta sin lista en:
  A) no tiene ninguna planilla ni acceso directo a planilla (es correcto: no hay nada que leer)
  B) las planillas están SOLO dentro de carpetas OBSOLETO / codificación OBSOLETA (correcto: se omiten a propósito)
  C) hay planillas FUERA de obsoleto pero ninguna se llama como una lista de materiales (REVISAR: puede ser una lista con otro nombre)"""
import json
import os
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from app import bom_colores, ldm  # noqa: E402
from app.config import settings  # noqa: E402

PLAN = (".xls", ".xlsx", ".xlsm", ".xlsb", ".ods", ".gsheet", ".lnk")
ruta = settings.data_dir / "z_resumen.json"
if not ruta.exists():
    print("No hay recorrido guardado todavía.")
    sys.exit(2)
d = json.loads(ruta.read_text(encoding="utf-8"))
sin = {(r["fam"], r["prod"]) for r in d["productos"] if r["est"] == "sin_lista"}
print(f"Carpetas sin lista en el último recorrido: {len(sin)}. Buscando sus rutas en {settings.docs_root} ...")
prods, _ = ldm._productos(settings.docs_root, "")
cat = {"A": [], "B": [], "C": []}
repetidas = 0
for fam, nom, carpeta in prods:
    if (fam, nom) not in sin:
        continue
    pl, ac = ldm._candidatas(ldm._recorrer(carpeta))
    if pl or ac:                                         # otra carpeta con el mismo nombre ya tiene lista: no es una carpeta sin lista
        repetidas += 1
        continue
    fuera, dentro = [], []
    for base, dirs, files in os.walk(carpeta):
        obs = any(ldm._es_obsoleto(p) for p in Path(base).relative_to(carpeta).parts)
        for f in files:
            if f.lower().endswith(PLAN) and not f.startswith("~$"):
                (dentro if obs else fuera).append(str(Path(base, f).relative_to(carpeta)))
    cat["C" if fuera else "B" if dentro else "A"].append((fam, nom, fuera or dentro, carpeta))
if repetidas:
    print(f"(se descartaron {repetidas} carpetas con el mismo nombre que otra que SÍ tiene lista: no cuentan como «sin lista»)")
print(f"\n  A) sin ninguna planilla (correcto):              {len(cat['A'])}")
print(f"  B) planillas solo en OBSOLETO (correcto, omitido): {len(cat['B'])}")
print(f"  C) planillas fuera de obsoleto sin nombre de lista (REVISAR): {len(cat['C'])}")
RUIDO = ("electrico estandar",)                      # accesos a planos eléctricos estándar: ya revisado, no son listas
if cat["B"]:
    print("\nEjemplos B (lista solo en obsoleto):")
    for fam, nom, ej, _c in cat["B"][:6]:
        print(f"  {fam.split('/')[-1][:28]:28} | {nom[:34]:34} | {ej[:1]}")
if cat["C"]:
    print("\nGrupo C sin contar los «Electrico ESTANDAR» (cada línea: familia | producto | archivos fuera de obsoleto):")
    for fam, nom, ej, carpeta in cat["C"]:
        resto = [e for e in ej if not any(r in e.lower() for r in RUIDO)]
        if not resto:
            continue
        print(f"  {fam.split('/')[-1][:24]:24} | {nom[:30]:30} | {resto[:4]}")
        for e in resto[:4]:
            if e.lower().endswith(".lnk") and "list" in e.lower():          # accesos con pinta de lista: a dónde apuntan
                try:
                    print(f"        {e} -> {ldm._resolver_acceso(Path(carpeta, e))}")
                except Exception as ex:
                    print(f"        {e} -> no se pudo resolver ({type(ex).__name__})")
    print(f"\n(«Electrico ESTANDAR» ignorados: {sum(1 for _, _, ej, _c in cat['C'] if ej and all(any(r in e.lower() for r in RUIDO) for e in ej))} carpetas)")

# --- prueba de lectura: ¿estas planillas del grupo C tienen filas amarillas/naranjas? (solo lectura; abre cada archivo una vez)
EXT_LEER = (".xls", ".xlsx", ".xlsm", ".ods")
pend = [(nom, Path(carpeta, e)) for fam, nom, ej, carpeta in cat["C"] for e in ej if e.lower().endswith(EXT_LEER)]
VER = len(sys.argv) > 2 and sys.argv[1] == "ver"
if pend and not VER:
    print(f"\nPrueba de lectura de {len(pend)} planillas del grupo C (filas / amarillo / naranja):")
    tot = Counter()
    for nom, ruta_arch in pend:
        try:
            r = bom_colores.analizar(ruta_arch)
            tot["con amarillo o naranja" if (r["amarillo"] or r["naranja"]) else "sin amarillo ni naranja"] += 1
            print(f"  {nom[:26]:26} | {ruta_arch.name[:46]:46} | {r['filas']:4d} / {r['amarillo']:3d} / {r['naranja']:3d}  hoja: {str(r.get('hoja'))[:20]}")
        except Exception as ex:
            tot["error al leer"] += 1
            print(f"  {nom[:26]:26} | {ruta_arch.name[:46]:46} | no se pudo leer ({type(ex).__name__})")
    print("\nResumen:", dict(tot))

# --- ver las filas amarillas/naranjas de una planilla:  diagnostico_sin_lista.py ver TMS1K008AA   (parte del nombre del producto)
if VER:
    for nom, ruta_arch in pend:
        if sys.argv[2].lower() in nom.lower():
            try:
                r = bom_colores.analizar(ruta_arch)
            except Exception as ex:
                print(f"\n=== {nom} | {ruta_arch.name}: no se pudo leer ({type(ex).__name__})")
                continue
            print(f"\n=== {nom} | {ruta_arch.name} | hoja {r.get('hoja')} | filas {r['filas']} amarillo {r['amarillo']} naranja {r['naranja']}")
            for x in r.get("lineas", [])[:12]:
                print(f"  fila {x['fila']:3} {x['color']:9} | cód: {str(x['codigo'])[:22]:22} | {str(x['detalle'])[:48]:48} | cant {x['cantidad']} | {str(x['texto'])[:60]}")
