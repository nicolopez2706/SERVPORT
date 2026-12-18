"""Muestra POR QUÉ falló (o quedó con pendientes) un pedido del portal. Solo LEE las tablas «orders» y «events» (nunca toca la de usuarios, que tiene las claves).

Uso (en PowerShell, con el portal prendido o apagado, da igual):
    cd C:\\servport\\backend
    .\\.venv\\Scripts\\python.exe ..\\scripts\\ver_pedido_fallido.py            # el último pedido que falló o quedó con pendientes
    .\\.venv\\Scripts\\python.exe ..\\scripts\\ver_pedido_fallido.py 57         # un pedido en particular (por su número)
"""
import json
import os
import sqlite3
import sys
from pathlib import Path

aqui = Path(__file__).resolve().parent.parent / "backend"
datos = Path(os.getenv("DATA_DIR") or (aqui / "data"))
db = datos / "portal.db"
if not db.exists():
    sys.exit(f"No encuentro {db}. Corré este comando desde C:\\servport\\backend (o poné DATA_DIR).")
con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)       # solo lectura
con.row_factory = sqlite3.Row
if len(sys.argv) > 1:
    o = con.execute("SELECT id, type, status, created_by, created_at, result FROM orders WHERE id=?", (int(sys.argv[1]),)).fetchone()
else:
    o = con.execute("SELECT id, type, status, created_by, created_at, result FROM orders WHERE status IN ('falló','parcial') ORDER BY id DESC LIMIT 1").fetchone()
if not o:
    sys.exit("No hay ningún pedido con ese número, o ninguno falló.")
print(f"Pedido #{o['id']} ({o['type']}) · estado: {o['status']} · pedido por {o['created_by']} el {o['created_at']}\n")
r = json.loads(o["result"]) if o["result"] else {}
print(f"Archivos aplicados: {len(r.get('done', []))} · con error: {len(r.get('failed', []))} · omitidos: {len(r.get('skipped', []))}\n")
from collections import Counter
for titulo, lista in (("CON ERROR", r.get("failed", [])), ("OMITIDOS", r.get("skipped", []))):
    if not lista:
        continue
    print(f"--- {titulo}: motivos agrupados ---")
    for motivo, n in Counter((x.get("why") or x.get("motivo") or "sin motivo") for x in lista).most_common():
        print(f"{n:5d}  {motivo}")
    print(f"--- {titulo}: primeros 15 ---")
    for x in lista[:15]:
        print(" *", x.get("file"), "->", x.get("why") or x.get("motivo"), ("| " + x["detalle"]) if x.get("detalle") else "")
    print()
print("--- Historial del pedido ---")
for e in con.execute("SELECT at, by, text FROM events WHERE order_id=? ORDER BY id", (o["id"],)):
    print(f"{e['at']}  {e['by']}: {e['text']}")
