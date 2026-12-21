"""Inventario de SOLO LECTURA de la unidad compartida de Google Drive (GOOGLE_UNIDAD, por defecto Doc_Productos), para decidir cómo aplicar
«Revisiones y obsoletos» dentro de Drive. No modifica nada en Google ni en el disco, salvo el informe.

Uso (PowerShell COMÚN, dentro de backend):
    .\\.venv\\Scripts\\python.exe inventario_drive.py
Salida: resumen en pantalla (sin nombres de personas ni contenidos) y el detalle en data\\informes_ldm\\inventario_drive.csv
(una fila por archivo: carpeta, nombre, tipo, fecha de modificación, si está en una carpeta obsoleta, revisión L#V#R#)."""
import csv
import datetime as dt
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from app import engine, google_drive as G  # noqa: E402
from app.config import settings  # noqa: E402

TIPOS = {G.MIME_CARPETA: "carpeta", G.MIME_HOJA: "Google Sheets", "application/vnd.google-apps.document": "Google Docs",
         "application/vnd.google-apps.shortcut": "acceso directo de Drive", "application/pdf": "PDF",
         "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx", "application/vnd.ms-excel": "xls",
         "application/vnd.oasis.opendocument.spreadsheet": "ods"}


def listar_todo():
    r = G._api("GET", G.DRIVE + "/drives", {"pageSize": 100, "fields": "drives(id,name)"})
    unidad = next((d["id"] for d in r.get("drives", []) if G._norm_nombre(d["name"]) == G._norm_nombre(settings.google_unidad)), "")
    if not unidad:
        raise SystemExit(f"✗ La cuenta no ve la unidad «{settings.google_unidad}». Ve: " + (", ".join(d["name"] for d in r.get("drives", [])) or "ninguna"))
    items, token = {}, ""
    while True:
        p = {"corpora": "drive", "driveId": unidad, "includeItemsFromAllDrives": "true", "supportsAllDrives": "true", "pageSize": 1000,
             "q": "trashed = false", "fields": "nextPageToken,files(id,name,mimeType,parents,modifiedTime,size)"}
        if token:
            p["pageToken"] = token
        r = G._api("GET", G.DRIVE + "/files", p)
        for f in r.get("files", []):
            items[f["id"]] = f
        token = r.get("nextPageToken", "")
        print(f"  … {len(items)} elementos leídos", flush=True)
        if not token:
            return unidad, items


def ruta(i, items, unidad):
    partes, vistos = [], set()
    while i in items and i not in vistos:
        vistos.add(i)
        partes.append(items[i]["name"])
        i = (items[i].get("parents") or [""])[0]
    return "/".join(reversed(partes)) if i == unidad else "?/" + "/".join(reversed(partes))


def main():
    e = G.estado()
    if not e["configurado"]:
        raise SystemExit("✗ Sin conexión: " + e["motivo"])
    print("Leyendo la unidad (solo lectura)…", flush=True)
    unidad, items = listar_todo()
    tipos, filas = Counter(), []
    familias = Counter()
    hoy = dt.datetime.now(dt.timezone.utc)
    viejos_obs = 0
    carpetas_obs = 0
    for i, f in items.items():
        tipo = TIPOS.get(f["mimeType"], f["mimeType"])
        tipos[tipo] += 1
        r = ruta(i, items, unidad)
        en_obs = any(engine.es_carpeta_obsoleta(x) for x in r.split("/")[:-1])
        if f["mimeType"] == G.MIME_CARPETA:
            carpetas_obs += engine.es_carpeta_obsoleta(f["name"])
            continue
        fi = engine.file_info(f["name"])
        if fi and not en_obs:
            familias[(r.rsplit("/", 1)[0], fi["family"])] += 1
        mod = f.get("modifiedTime", "")
        try:
            anios = (hoy - dt.datetime.fromisoformat(mod.replace("Z", "+00:00"))).days / 365.25
        except ValueError:
            anios = 0
        if en_obs and anios > 10:
            viejos_obs += 1
        filas.append({"carpeta": r.rsplit("/", 1)[0] if "/" in r else "", "nombre": f["name"], "tipo": tipo, "modificado": mod[:10],
                      "anios": round(anios, 1), "en_obsoleta": "sí" if en_obs else "no", "revision": fi["tag"] if fi else "", "tam": f.get("size", "")})
    destino = settings.data_dir / "informes_ldm" / "inventario_drive.csv"
    destino.parent.mkdir(parents=True, exist_ok=True)
    with open(destino, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=list(filas[0]) if filas else ["carpeta"], delimiter=";")
        w.writeheader()
        w.writerows(filas)
    print(f"\n✓ Unidad «{settings.google_unidad}»: {len(items)} elementos")
    for t, n in tipos.most_common():
        print(f"   {n:>7}  {t}")
    print(f"   Carpetas obsoletas (nombre con «obsolet» u «obs»): {carpetas_obs}")
    print(f"   Familias con más de una revisión fuera de OBSOLETO: {sum(1 for n in familias.values() if n > 1)}")
    print(f"   Archivos de más de 10 años dentro de carpetas obsoletas: {viejos_obs}")
    print(f"   Detalle: {destino}")


if __name__ == "__main__":
    main()
