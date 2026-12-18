import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from app.config import settings

ruta = settings.data_dir / "z_resumen.json"
if not ruta.exists():
    print("No hay recorrido guardado:", ruta)
    sys.exit(2)
d = json.loads(ruta.read_text(encoding="utf-8"))
P = d["productos"]
print("Recorrido del", d["actualizado"], "|", len(P), "carpetas | incompleto:", d.get("incompleto"), "| version", d.get("version", 1), "\n")
for k, n in Counter(r["est"] for r in P).most_common():
    print(f"  {n:5d}  {k}")
print("\nPor familia (carpetas NO leidas):")
por = defaultdict(Counter)
for r in P:
    if r["est"] != "leida":
        por[r["fam"]][r["est"]] += 1
for fam, c in sorted(por.items(), key=lambda x: -sum(x[1].values()))[:15]:
    print(f"  {sum(c.values()):4d}  {fam}  " + ", ".join(f"{k}: {n}" for k, n in c.most_common()))
print("\nMotivos mas frecuentes:")
for e in ("ilegible", "acceso_roto", "sin_filas"):
    for m, n in Counter(r["det"][:90] for r in P if r["est"] == e).most_common(8):
        print(f"  [{e}] {n:4d} x {m}")
    print(f"  [{e}] por tipo de archivo:", dict(Counter((Path(r["arch"]).suffix.lower() or "(sin archivo)") for r in P if r["est"] == e)))
