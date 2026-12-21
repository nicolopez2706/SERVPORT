"""Detalle de un pedido en Excel: quién lo pidió, quién lo autorizó (o rechazó), fechas, qué se cambió en cada archivo (con sus rutas),
los que fallaron o se omitieron, los accesos directos y el historial completo. Solo LEE la base: no modifica ningún pedido ni ninguna planilla."""
import base64
import datetime as dt
import io
import json
import re

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import engine, services
from .config import settings
from .db import connect

AZUL = PatternFill("solid", fgColor="1F4E78")
GRIS = PatternFill("solid", fgColor="E7EEF7")
COLORES = {"Aplicado": "E2F0D9", "Falló": "F8D7DA", "Sin cambios": "FFF2CC", "No se aplicó": "EDEDED",
           "Quedó pendiente": "FFE5B4", "Sacada al aprobar": "EDEDED", "Omitido": "FFE5B4", "Omitido a mano": "FCE4D6",
           "Falló, omitido a mano": "FCE4D6"}

TIPOS = {"codigo": "Cambio de código", "reemplazos": "Reemplazos posibles", "cruce": "Cruce con Magnus: cambios en las listas"}
ESTADOS = {"pendiente": "Espera aprobación", "ejecutando": "Ejecutando", "completado": "Completado", "parcial": "Con pendientes",
           "rechazado": "Rechazado", "cancelado": "Cancelado", "revertido": "Revertido", "falló": "Falló"}


def _fecha(s):
    if not s:
        return ""
    try:
        return dt.datetime.fromisoformat(s).strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return str(s)


def _ruta(rel):
    """Ruta completa en el servidor (la que se ve en el Explorador). Si ya viene completa, se deja igual."""
    if not rel:
        return ""
    s = str(rel)
    if re.match(r"^([A-Za-z]:[\\/]|\\\\|/)", s):
        return s
    try:
        return str(engine.from_rel(settings.docs_root, s))
    except Exception:
        return s


def _persona(con, email):
    """«Nombre (correo)». Lee solo el nombre y el rol del usuario (nunca claves)."""
    if not email:
        return ""
    if email == "sistema":
        return "Sistema"
    r = con.execute("SELECT name, role FROM users WHERE email=?", (email,)).fetchone()
    return f"{r['name']} ({email})" if r else email


def _rol(con, email):
    r = con.execute("SELECT role FROM users WHERE email=?", (email,)).fetchone() if email and email != "sistema" else None
    return r["role"] if r else ""


def _despues(texto, marca):
    """Lo que viene después de «Comentario:» / «Motivo:» en el texto de un evento (vacío si no hay)."""
    return texto.split(marca, 1)[1].strip() if marca in texto else ""


def _titulo(o):
    p = o["params"]
    if o["type"] == "reemplazos":
        return f"Agregar reemplazos posibles de {p.get('code', '')}"
    if o["type"] == "cruce":
        r = p.get("resumen") or {}
        return "Cruce con Magnus: " + " y ".join(([f"quitar el amarillo de {r['quitar']} fila(s)"] if r.get("quitar") else [])
                                                + ([f"corregir el código en {r['cambiar']} fila(s)"] if r.get("cambiar") else []))
    return f"Cambiar {p.get('from', '')} por {p.get('to', '')}"


def _estado_archivo(o, rel, done, failed, unchanged, scope, folder, omit=False):
    if rel in done:
        return "Aplicado", ""
    if rel in failed:
        return ("Omitido a mano", "Falló y se dio por terminado sin cambiarlo. " + failed[rel]) if omit else ("Falló", failed[rel])
    if rel in unchanged:
        return "Sin cambios", "El archivo ya tenía lo pedido."
    if scope is not None and folder not in scope:
        return "Sacada al aprobar", "Quien aprobó sacó esta carpeta del pedido."
    st = o["status"]
    if st in ("rechazado", "cancelado"):
        return "No se aplicó", f"El pedido quedó {st}."
    if st == "revertido":
        return "No se aplicó", "El pedido se revirtió."
    if st == "pendiente":
        return "No se aplicó", "El pedido todavía espera una decisión."
    if omit:
        return "Omitido a mano", "No llegó a aplicarse y se dio por terminado sin cambiarlo (ver «Errores y omitidos»)."
    return "Quedó pendiente", "No llegó a aplicarse (ver «Errores y omitidos»)."


def _hoja(wb, nombre, cab, filas, anchos, estado_col=None):
    h = wb.create_sheet(nombre)
    h.append(cab)
    for c in h[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = AZUL
        c.alignment = Alignment(vertical="center", wrap_text=True)
    for f in filas:
        h.append(list(f))
    for i, w in enumerate(anchos, start=1):
        h.column_dimensions[get_column_letter(i)].width = w
    for fila in h.iter_rows(min_row=2):
        for c in fila:
            c.alignment = Alignment(vertical="top", wrap_text=True)
        if estado_col is not None:
            col = COLORES.get(str(fila[estado_col].value))
            if col:
                fila[estado_col].fill = PatternFill("solid", fgColor=col)
    h.freeze_panes = "A2"
    if filas:
        h.auto_filter.ref = h.dimensions
    return h


def _resumen(wb, con, o, evs, res, filas_estado):
    ws = wb.active
    ws.title = "Resumen"
    p, st = o["params"], o["status"]
    quien_aprobo = next((e for e in evs if e["text"].startswith("Aprobó el pedido")), None)
    quien_rechazo = next((e for e in evs if e["text"].startswith("Rechazó el pedido")), None)
    quien_cancelo = next((e for e in evs if e["text"].startswith("Canceló el pedido")), None)
    revirtio = next((e for e in reversed(evs) if e["text"].startswith("Revirtió el pedido")), None)
    fin = next((e for e in reversed(evs) if e["by"] == "sistema" and (e["text"].startswith(("Terminó", "Listo")) or "terminó" in e["text"].lower())), None)
    filas = [("DETALLE DEL PEDIDO", "")]
    filas += [("Pedido", f"#{o['id']}"), ("Qué se pidió", _titulo(o)), ("Tipo", TIPOS.get(o["type"], o["type"])),
              ("Estado actual", ESTADOS.get(st, st) + (" (con pendientes omitidos a mano)" if (res or {}).get("omitido_a_mano") else "")), ("", "")]
    filas += [("QUIÉN Y CUÁNDO", ""),
              ("Lo pidió", _persona(con, o["created_by"])), ("Área de quien lo pidió", _rol(con, o["created_by"])), ("Fecha y hora del pedido", _fecha(o["created_at"]))]
    if quien_aprobo or (o["decided_by"] and st not in ("rechazado", "cancelado", "pendiente")):
        e = quien_aprobo or {"by": o["decided_by"], "at": o["decided_at"], "text": ""}
        filas += [("Lo autorizó (aprobó)", _persona(con, e["by"])), ("Área de quien lo autorizó", _rol(con, e["by"])),
                  ("Fecha y hora de la autorización", _fecha(e["at"])), ("Comentario al aprobar", _despues(e["text"], "Comentario:"))]
    if st == "rechazado" or quien_rechazo:
        e = quien_rechazo or {"by": o["decided_by"], "at": o["decided_at"], "text": ""}
        filas += [("Lo rechazó", _persona(con, e["by"])), ("Área de quien lo rechazó", _rol(con, e["by"])),
                  ("Fecha y hora del rechazo", _fecha(e["at"])), ("Motivo del rechazo", _despues(e["text"], "Motivo:"))]
    if quien_cancelo:
        filas += [("Lo canceló", _persona(con, quien_cancelo["by"])), ("Fecha y hora de la cancelación", _fecha(quien_cancelo["at"]))]
    if st == "pendiente":
        filas += [("Decisión", "Todavía no se decidió")]
    if fin:
        filas += [("Terminó de aplicarse", _fecha(fin["at"]))]
    om = res.get("omitido_a_mano") if res else None
    if om:
        filas += [("Pendientes omitidos a mano por", _persona(con, om["by"])), ("Fecha y hora en que se omitieron", _fecha(om["at"])),
                  ("Motivo para omitirlos", om.get("comment", "")),
                  ("Archivos con error que NO se cambiaron", om.get("con_error", 0)), ("Archivos omitidos que NO se cambiaron", om.get("omitidos", 0))]
    if revirtio:
        filas += [("Lo revirtió", _persona(con, revirtio["by"])), ("Fecha y hora de la reversión", _fecha(revirtio["at"]))]
    filas += [("", ""), ("QUÉ SE PEDÍA", "")]
    if o["type"] == "codigo":
        filas += [("Código actual", p.get("from", "")), ("Código nuevo", p.get("to", "")),
                  ("Tipo de cambio en los archivos", "Versión nueva (V+1): la versión anterior sigue vigente al lado" if p.get("rev_mode") == "ver"
                   else "Revisión nueva (R+1): la revisión anterior va a la carpeta OBSOLETO"),
                  ("Cantidades", (f"Cambian: por cada 1 de {p.get('from')} van {p['qty']['factor']:g} de {p.get('to')}"
                                  + (f" ({p['qty']['note']})" if p["qty"].get("note") else "")) if (p.get("qty") or {}).get("on") else "No cambian")]
        if p.get("alts"):
            filas += [("Códigos posibles", ", ".join(p["alts"])), ("Se escriben en las planillas (columna «Sugerencias»)", "Sí" if p.get("suggest_col") else "No, solo en el catálogo")]
    elif o["type"] == "cruce":
        filas += [("Qué se cambia", "Solo las filas elegidas en el Cruce con Magnus: quitar el amarillo y, donde corresponde, escribir el código de Magnus"),
                  ("Archivos", "Se guardan con el mismo nombre (no cambia la versión ni la revisión)")]
    else:
        filas += [("Código", p.get("code", "")), ("Reemplazos posibles", ", ".join(p.get("alts") or [])),
                  ("Planillas", "Se escribe la columna «Sugerencias» en cada archivo (el archivo conserva su nombre, versión y revisión)" if p.get("planillas")
                   else "No se modifica ninguna planilla: solo el catálogo de códigos")]
    filas += [("Motivo del pedido", p.get("reason", ""))]
    filas += [("", ""), ("RESULTADO", "")]
    if o["sim"]:
        s = o["sim"]
        filas += [("Alcance al pedirlo (simulación)", f"{s['total_cells']} celdas en {s['total_files']} archivos de {len(s['folders'])} carpetas")]
    if p.get("scope_orig"):
        filas += [("Carpetas que se aplicaron", f"{len(p.get('scope') or [])} de {len(p['scope_orig'])} (quien aprobó sacó el resto)")]
    if res:
        if "done" in res:
            filas += [("Archivos modificados", len(res.get("done", []))), ("Celdas cambiadas", res.get("changes", 0)),
                      ("Archivos sin cambios", len(res.get("unchanged", []))), ("Archivos con error", len(res.get("failed", []))),
                      ("Archivos omitidos", len(res.get("skipped", []))), ("Accesos directos actualizados", res.get("links_updated", 0)),
                      ("Accesos directos para revisar a mano", len(res.get("links_manual", [])))]
        if "added" in res:
            filas += [("Reemplazos agregados al catálogo", ", ".join(res["added"]))]
    elif st in ("rechazado", "cancelado", "pendiente"):
        filas += [("Resultado", "No se tocó ningún archivo.")]
    filas += [("", ""), ("DATOS DE ESTE INFORME", ""), ("Exportado el", dt.datetime.now().strftime("%d/%m/%Y %H:%M")),
              ("Carpeta de documentos", str(settings.docs_root)),
              ("Respaldos de este pedido", str(settings.backup_dir / f"pedido_{o['id']}") if o["sim"] else "")]
    for a, b in filas:
        ws.append([a, b])
    ws["A1"].font = Font(bold=True, size=14)
    for fila in ws.iter_rows(min_row=2):
        a, b = fila
        if a.value and not b.value and a.value.isupper():
            a.font = Font(bold=True, color="FFFFFF")
            a.fill = AZUL
            b.fill = AZUL
        elif a.value:
            a.font = Font(bold=True)
            a.fill = GRIS
        b.alignment = Alignment(vertical="top", wrap_text=True, horizontal="left")
        a.alignment = Alignment(vertical="top", wrap_text=True)
    ws.column_dimensions["A"].width = 42
    ws.column_dimensions["B"].width = 95


def armar(o, con):
    """Arma el libro de Excel del pedido 'o' (dict de services.order_dict con detalle). Devuelve el Workbook."""
    res = o.get("result") or {}
    evs = o.get("events") or []
    sim = o.get("sim") or {"folders": {}}
    p = o["params"]
    scope = p.get("scope")
    omit = bool(res.get("omitido_a_mano"))
    done = {d.get("file"): d for d in res.get("done", []) if d.get("file")}
    failed = {f["file"]: f["why"] + (f" [{f['detalle']}]" if f.get("detalle") else "") for f in res.get("failed", [])}
    unchanged = set(res.get("unchanged", []))
    # una fila por archivo: primero los de la simulación, después los que se tocaron y no estaban en ella
    filas_estado, vistos = [], set()
    for carpeta, fs in sim["folders"].items():
        for f in fs:
            est, obs = _estado_archivo(o, f["file"], done, failed, unchanged, scope, carpeta, omit)
            filas_estado.append((f, est, obs, carpeta))
            vistos.add(f["file"])
    for rel, d in done.items():
        if rel not in vistos:
            filas_estado.append(({"file": rel, "cells": [], "via": []}, "Aplicado", "Apareció al aprobar (no estaba en la simulación).", rel.rsplit("/", 1)[0] if "/" in rel else "."))
            vistos.add(rel)
    filas_estado = [(f, est, (obs, carpeta)) for f, est, obs, carpeta in filas_estado]

    wb = Workbook()
    _resumen(wb, con, o, evs, res, [(f["file"], est, obs) for f, est, obs in filas_estado])

    # ---- cambios por archivo (con rutas)
    cambios = []
    for f, est, (obs, carpeta) in filas_estado:
        d = done.get(f["file"], {})
        nuevo = d.get("new") or ""
        igual = nuevo and nuevo == d.get("orig")
        n_cel = d.get("cells") if d else len(f.get("cells", []))
        lnk = len(d.get("links", [])) if d else len(f.get("via", []))
        cambios.append([est, _ruta(carpeta), _ruta(f["file"]), n_cel, ("(el mismo archivo)" if igual else nuevo), d.get("obsoleto") or "",
                        d.get("bk") or "", lnk, obs])
    _hoja(wb, "Cambios por archivo", ["Qué pasó", "Carpeta (ruta)", "Archivo original (ruta completa)", "Celdas", "Archivo resultante (ruta completa)",
                                      "Revisión anterior movida a (OBSOLETO)", "Respaldo guardado en", "Accesos directos", "Observación"],
          cambios, [16, 55, 70, 9, 70, 60, 60, 11, 45], estado_col=0)

    # ---- celdas
    que = ""
    if o["type"] == "codigo":
        qty = p.get("qty") or {}
        que = f"{p.get('from')} → {p.get('to')}" + (f" (cantidad × {qty['factor']:g})" if qty.get("on") else "")
    elif o["type"] == "cruce":
        que = "Cruce con Magnus"
    else:
        que = f"Sugerencias: {', '.join(p.get('alts') or [])}"
    celdas = []
    for f, est, (obs, carpeta) in filas_estado:
        for hoja, cel in f.get("cells", []):
            celdas.append([est, _ruta(f["file"]), hoja, cel, que])
    if celdas:
        _hoja(wb, "Celdas", ["Qué pasó", "Archivo (ruta completa)", "Hoja", "Celda", "Cambio"], celdas, [16, 80, 22, 10, 45], estado_col=0)

    # ---- errores y omitidos
    prob = [["Falló, omitido a mano" if omit else "Falló", _ruta(f["file"]), f.get("why", ""), f.get("detalle", "")] for f in res.get("failed", [])]
    prob += [["Omitido a mano" if omit else "Omitido", _ruta(s["file"]), s.get("why", ""), s.get("detalle", "")] for s in res.get("skipped", [])]
    _hoja(wb, "Errores y omitidos", ["Qué pasó", "Archivo (ruta completa)", "Motivo", "Detalle técnico"], prob, [12, 80, 60, 60], estado_col=0)

    # ---- accesos directos
    acc = []
    for rel, d in done.items():
        for lk in d.get("links", []):
            acc.append(["Actualizado", _ruta(lk.get("lnk") if isinstance(lk, dict) else lk), _ruta(rel), (lk.get("new_lnk") or "") if isinstance(lk, dict) else ""])
    for m in res.get("links_manual", []):
        acc.append(["Revisar a mano", _ruta(m.get("lnk", "")), m.get("why", ""), ""])
    if acc:
        _hoja(wb, "Accesos directos", ["Qué pasó", "Acceso directo (ruta)", "Archivo al que apunta / motivo", "Acceso nuevo"], acc, [16, 80, 70, 60])

    # ---- historial
    hist = [[_fecha(e["at"]), _persona(con, e["by"]), e["text"]] for e in evs]
    _hoja(wb, "Historial", ["Fecha y hora", "Quién", "Qué pasó"], hist, [18, 38, 120])
    return wb


def _nombre_archivo(o):
    p = o["params"]
    base = (f"Pedido_{o['id']}_{p.get('from', '')}_a_{p.get('to', '')}" if o["type"] == "codigo" else f"Pedido_{o['id']}_cruce_con_Magnus" if o["type"] == "cruce"
            else f"Pedido_{o['id']}_reemplazos_{p.get('code', '')}")
    return re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("_") + ".xlsx"


def exportar(user, oid):
    """Punto de entrada de la API: {name, base64} con el Excel del pedido. Pide el mismo permiso que ver el pedido."""
    services.require(user, "view")
    con = connect()
    try:
        o = services.order_dict(con, services._order(con, oid))
        if o["status"] == "ejecutando":
            raise ValueError("El pedido se está aplicando todavía: esperá a que termine para exportarlo.")
        wb = armar(o, con)
        buf = io.BytesIO()
        wb.save(buf)
        return {"name": _nombre_archivo(o), "base64": base64.b64encode(buf.getvalue()).decode("ascii"), "pedido": o["id"], "estado": o["status"]}
    finally:
        con.close()
