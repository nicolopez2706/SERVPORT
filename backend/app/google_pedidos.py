"""Pedidos de cambio de código sobre planillas de Google Sheets (fase 2): la MISMA regla que con los archivos locales.

  * Respaldo: antes de tocar nada se baja una copia .xlsx de la planilla a la carpeta de respaldos del pedido.
  * Cambio de código (y cantidades con factor), sugerencias de reemplazo y la hoja «Control de cambios», como engine.XlsxDoc.
  * Tipo de cambio:
      rev     -> una copia de la planilla tal como estaba va a la carpeta OBSOLETO (en Drive, junto a la planilla) con el nombre viejo;
                 la planilla se edita y se renombra con la revisión siguiente. Conserva su enlace de Google (mismo id) y los accesos
                 directos de Z: se reapuntan al nombre nuevo igual que con los archivos locales.
      ver     -> se crea una copia con la versión siguiente (en la misma carpeta) y se edita la copia; la anterior sigue vigente.
      inplace -> (sugerencias) se edita la misma planilla sin cambiarle el nombre.
  * Antes de escribir se verifica que cada celda siga diciendo lo que se leyó (si alguien la cambió en el medio, no se toca nada).
  * Revertir: vuelve cada celda a su valor anterior, saca la fila agregada en «Control de cambios», devuelve el nombre y manda a la
    papelera de Drive las copias que había creado el pedido.
Todo exige GOOGLE_ESCRIBIR=1 (google_drive._exigir_escritura)."""
import re
from pathlib import Path

from . import engine
from . import google_drive as G

CTL = engine.CTL_SHEET
CABECERA_CONTROL = ["Revisión", "Qué cambió", "Motivo", "Quién lo pidió", "Quién lo autorizó", "Fecha", "Pedido"]


def _letra(col):
    return G._col_letra(col - 1)


def _coord(f, c):
    return f"{_letra(c)}{f}"


def _es_numero(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


class GoogleDoc:
    """Una planilla de Google en memoria con la misma interfaz que engine.XlsxDoc (apply_change, add_suggestions, write_control).
    Nada se escribe en Google hasta guardar()."""
    kind = "gsheet"

    def __init__(self, file_id):
        self.id = file_id
        self.hojas = G.grilla(file_id)
        self.escritos = {}                       # (hoja, fila, col) -> [antes, después]
        self.control = None
        self.control_info = None
        self.formatos = []                       # [(hoja, fila, col, '#RRGGBB' anterior)]: celdas a las que se les saca el relleno

    def hoja(self, titulo):
        return next((h for h in self.hojas if h["titulo"] == titulo), None)

    def _de_datos(self):
        return [h for h in self.hojas if h["titulo"] != CTL]

    def _poner(self, h, f, c, v):
        k = (h["titulo"], f, c)
        antes = self.escritos[k][0] if k in self.escritos else h["celdas"].get((f, c))
        h["celdas"][(f, c)] = v
        self.escritos[k] = [antes, v]

    @staticmethod
    def _col_cantidad(h):
        for (f, c), v in sorted(h["celdas"].items()):
            if f <= 15 and isinstance(v, str) and v.strip().lower().startswith("cant"):
                return c
        return None

    @staticmethod
    def _fila_encabezado(h):
        for (f, c), v in sorted(h["celdas"].items()):
            if f <= 15 and isinstance(v, str) and v.strip().lower().startswith("cant"):
                return f
        filas = [f for (f, c), v in h["celdas"].items() if f <= 15 and v not in (None, "")]
        return min(filas) if filas else 1

    def apply_change(self, old, new, factor=None):
        old, new, changes = engine.norm(old), engine.norm(new), []
        for h in self._de_datos():
            qcol = self._col_cantidad(h) if factor not in (None, 1, 1.0) else None
            for (f, c), v in sorted(h["celdas"].items()):
                if v is not None and engine.norm(v) == old:
                    self._poner(h, f, c, new)
                    item = {"sheet": h["titulo"], "cell": _coord(f, c), "before": old, "after": new}
                    if qcol:
                        q = h["celdas"].get((f, qcol))
                        if _es_numero(q):
                            item["qty"] = {"before": q, "after": q * factor}
                            self._poner(h, f, qcol, q * factor)
                    changes.append(item)
        return changes

    def add_suggestions(self, code, alts, header=engine.SUG_HEADER):
        code, alts, changes = engine.norm(code), [engine.norm(a) for a in alts], []
        for h in self._de_datos():
            hits = [(f, c) for (f, c), v in sorted(h["celdas"].items()) if v is not None and engine.norm(v) == code]
            if not hits:
                continue
            hr = self._fila_encabezado(h)
            col = next((c for (f, c), v in sorted(h["celdas"].items()) if f == hr and str(v or "").strip().lower().startswith("sugerencia")), None)
            if col is None:
                col = max(c for (f, c), v in h["celdas"].items() if v not in (None, "")) + 1
                self._poner(h, hr, col, header)
            vistas = set()
            for f, _c in hits:
                if f <= hr or f in vistas:
                    continue
                vistas.add(f)
                cur = [x.strip() for x in str(h["celdas"].get((f, col)) or "").split(",") if x.strip()]
                have = {x.upper() for x in cur}
                merged = cur + [a for a in alts if a not in have]
                if merged != cur:
                    self._poner(h, f, col, ", ".join(merged))
                    changes.append({"sheet": h["titulo"], "cell": _coord(f, col), "before": ", ".join(cur), "after": ", ".join(merged)})
        return changes

    def write_control(self, entry):
        self.control = [entry["rev"], entry["what"], entry.get("why", ""), entry["by"], entry["auth"], entry["date"], entry["order"]]

    def guardar(self):
        """Verifica que nada haya cambiado en Google desde que se leyó y escribe las celdas y la fila de «Control de cambios».
        -> [{"rango", "antes", "despues"}]"""
        G._exigir_escritura()
        claves = sorted(self.escritos)
        rangos = [G.rango(t, _coord(f, c)) for t, f, c in claves]
        actuales = G.leer_valores(self.id, rangos)
        for (t, f, c), actual in zip(claves, actuales):
            antes = self.escritos[(t, f, c)][0]
            if str(actual if actual is not None else "").strip().upper() != str(antes if antes is not None else "").strip().upper():
                raise G.ConflictoEdicion(f"la celda {_coord(f, c)} de «{t}» ahora dice «{actual}» y no «{antes if antes is not None else ''}»: "
                                         "alguien cambió la planilla. No se modificó nada.")
        G.escribir_valores(self.id, [(rg, self.escritos[k][1]) for rg, k in zip(rangos, claves)])
        if self.formatos:
            G.cambios_de_hojas(self.id, [_pedido_relleno(self.hoja(t)["id"], f, c, None) for t, f, c, _h in self.formatos])
        if self.control:
            ctl = next((h for h in self.hojas if h["titulo"] == CTL), None)
            if ctl is None:
                r = G.cambios_de_hojas(self.id, [{"addSheet": {"properties": {"title": CTL}}}])
                sid = (r[0].get("addSheet", {}).get("properties", {}).get("sheetId") if r else None)
                G.escribir_valores(self.id, [(G.rango(CTL, "A1:G1"), CABECERA_CONTROL), (G.rango(CTL, "A2:G2"), self.control)])
                self.control_info = {"hoja_creada": True, "sheet_id": sid, "fila": 2}
            else:
                fila = max([f for (f, _c) in ctl["celdas"]] or [0]) + 1
                G.escribir_valores(self.id, [(G.rango(CTL, f"A{fila}:G{fila}"), self.control)])
                self.control_info = {"hoja_creada": False, "sheet_id": ctl["id"], "fila": fila}
        return [{"rango": rg, "antes": self.escritos[k][0], "despues": self.escritos[k][1]} for rg, k in zip(rangos, claves)]


def _rgb(h):
    h = h.lstrip("#")
    return {"red": int(h[0:2], 16) / 255, "green": int(h[2:4], 16) / 255, "blue": int(h[4:6], 16) / 255}


def _pedido_relleno(sheet_id, f, c, hex_color):
    """repeatCell sobre una celda: hex_color=None saca el relleno; '#RRGGBB' lo pone (para revertir)."""
    formato = {"backgroundColor": _rgb(hex_color)} if hex_color else {}
    return {"repeatCell": {"range": {"sheetId": sheet_id, "startRowIndex": f - 1, "endRowIndex": f, "startColumnIndex": c - 1, "endColumnIndex": c},
                           "cell": {"userEnteredFormat": formato},
                           "fields": "userEnteredFormat.backgroundColor" + ("" if hex_color else ",userEnteredFormat.backgroundColorStyle")}}


class _EdGoogle:
    """Editor del cruce para Google Sheets (misma interfaz que cruce_ejecutar._EdXlsx): trabaja sobre GoogleDoc y los colores leídos."""

    def __init__(self, doc, titulo, filas):
        self.doc, self.titulo, self.filas = doc, titulo, filas
        self.h = doc.hoja(titulo)
        if self.h is None:
            raise ValueError(f"no se encontró la hoja «{titulo}» en la planilla de Google")

    def cambiar_codigo(self, n, col, viejo, nuevo):
        from . import magnus_articulos as ma
        v = self.h["celdas"].get((n, col))
        if isinstance(v, str) and v.startswith("="):
            return "el código es una fórmula: cambialo a mano"
        if ma.solo_alfanum(str(v if v is not None else "")) != ma.solo_alfanum(viejo):
            return f"la celda {_coord(n, col)} no tiene el código esperado"
        self.doc._poner(self.h, n, col, nuevo)
        return {"sheet": self.titulo, "cell": _coord(n, col), "before": "" if v is None else str(v), "after": nuevo}

    def quitar_amarillo(self, n, _ancho):
        from . import bom_colores as bc
        out = []
        for j, (_t, h) in enumerate(self.filas[n - 1] if 1 <= n <= len(self.filas) else []):
            if h and bc.hex_a_clase(h) == "amarillo":
                self.doc.formatos.append((self.titulo, n, j + 1, h))
                out.append({"sheet": self.titulo, "cell": _coord(n, j + 1), "before": f"relleno {h}", "after": "sin relleno"})
        return out


def trabajar_cruce(root, f, items, bdir, entrada):
    """Pedido del «Cruce con Magnus» sobre una lista de Google Sheets: misma lógica que cruce_ejecutar.aplicar (mismas comprobaciones por fila),
    guardado en el lugar (sin cambiar el nombre) con respaldo y «Control de cambios». Devuelve la tupla de services._execute."""
    from . import cruce_ejecutar
    G._exigir_escritura()
    rutas = {str(i.get("ruta") or "") for i in items}
    if len(rutas) != 1 or not next(iter(rutas)).lower().startswith("google:"):
        raise ValueError("las filas de esta planilla de Google vinieron mal: volvé a correr el cruce")
    fid = next(iter(rutas))[7:]
    bk = G.exportar_xlsx(fid, Path(bdir) / (f["file"].replace("@", "_extra_", 1) + ".xlsx"))
    titulo, filas, _ = G.leer_filas_crudas(fid, maximo=None)
    doc = GoogleDoc(fid)
    changes, what, omitidas = cruce_ejecutar._aplicar_en(titulo, filas, _EdGoogle(doc, titulo, filas), items)
    info = {"bk": bk}
    if omitidas:
        info["filas_omitidas"] = omitidas
    if not changes:
        return ("unchanged", f["file"], None, 0)
    nombre = G.info_archivo(fid)["name"]
    doc.write_control(dict(entrada, what=what, rev=(engine.file_info(nombre) or {}).get("tag", "—")))
    gi = {"id": fid, "modo": "inplace", "nombre_antes": nombre, "nombre_despues": nombre, "copia": "", "obs_previos": []}
    gi["escritos"] = doc.guardar()
    gi["formatos"] = [{"sheet_id": doc.hoja(t)["id"], "fila": fl, "col": c, "antes": h} for t, fl, c, h in doc.formatos]
    gi["control"] = doc.control_info
    vp = str(engine.from_rel(root, f["file"]))
    info.update(google=gi, obs_prev=None, orig=vp, new=vp, obsoleto=None, obs_overwrote=False, cells=len(changes), file=f["file"])
    return ("done", f["file"], info, len(changes))


def via_de(g):
    """Accesos directos que hay que reapuntar si la planilla cambia de nombre (ver engine._via_google)."""
    return engine._via_google(g)


def trabajar(root, f, params, modo, bdir, factor, entrada):
    """Hace con UNA planilla de Google lo que services._execute hace con un archivo local. Devuelve la misma tupla
    («done»|«unchanged», archivo, info, cantidad de cambios). entrada = {"by", "auth", "date", "order", "why"}."""
    G._exigir_escritura()
    g = f["google"]
    if g.get("subida"):
        raise ValueError(f"es una planilla {g['subida']} subida a Google Drive como archivo: el portal la lee pero todavía no la modifica. Cambiala a mano")
    fid = g["id"]
    vp = engine.from_rel(root, f["file"])
    bk = G.exportar_xlsx(fid, Path(bdir) / (f["file"].replace("@", "_extra_", 1) + ".xlsx"))
    doc = GoogleDoc(fid)
    if "from" in params:
        changes = doc.apply_change(params["from"], params["to"], factor)
        what = f"{params['from']} por {params['to']} en {len(changes)} celdas"
        if factor:
            what += f"; cantidades x{factor:g}"
        if params.get("suggest_col") and params.get("alts"):
            sug = doc.add_suggestions(params["to"], params["alts"])
            changes += sug
            what += f"; sugerencias ({', '.join(params['alts'])}) en {len(sug)} filas"
    else:
        changes = doc.add_suggestions(params["code"], params["alts"])
        what = f"Sugerencias de {params['code']} ({', '.join(params['alts'])}) en {len(changes)} filas"
        if not changes:
            return ("unchanged", f["file"], None, 0)
    meta = G.info_archivo(fid)
    nombre = meta["name"]
    padre = meta["parents"][0] if meta["parents"] else ""
    gi = {"id": fid, "modo": modo, "nombre_antes": nombre, "nombre_despues": nombre, "copia": "", "obs_previos": []}
    info = {"bk": bk, "google": gi, "obs_prev": None, "orig": str(vp), "new": str(vp), "obsoleto": None, "obs_overwrote": False}
    if modo == "inplace":
        doc.write_control(dict(entrada, what=what, rev=(engine.file_info(nombre) or {}).get("tag", "—")))
        gi["escritos"] = doc.guardar()
    elif modo == "ver":
        nuevo = engine.bump_name(nombre, "ver")
        if nuevo == nombre:
            raise ValueError("el nombre no tiene versión (L#V#R#): no se puede crear una versión nueva")
        if G.buscar_en_carpeta(padre, nuevo, G.MIME_HOJA):
            raise ValueError(f"ya existe {nuevo} en Google Drive")
        doc.write_control(dict(entrada, what=what, rev=(engine.file_info(nuevo) or {}).get("tag", "—")))
        copia = G.copiar(fid, nuevo, padre)
        gi.update(copia=copia, nombre_despues=nuevo, id=copia, original=fid)
        doc.id = copia
        try:
            gi["escritos"] = doc.guardar()
        except Exception:
            _sin_error(G.a_la_papelera, copia)
            raise
        info["new"] = str(vp.with_name(nuevo + engine.GOOGLE_EXT))
    else:                                        # rev
        nuevo = engine.bump_name(nombre, "rev")
        doc.write_control(dict(entrada, what=what, rev=(engine.file_info(nuevo) or {}).get("tag", "—")))
        obs = G.carpeta(padre, engine.OBS, crear=True)
        previos = G.buscar_en_carpeta(obs, nombre, G.MIME_HOJA)
        for p in previos:                        # como con los locales: la copia nueva reemplaza a la que ya estaba en OBSOLETO (queda en la papelera de Drive)
            G.a_la_papelera(p)
        gi["obs_previos"] = previos
        copia = G.copiar(fid, nombre, obs)
        gi["copia"] = copia
        try:
            gi["escritos"] = doc.guardar()
            if nuevo != nombre:
                G.renombrar(fid, nuevo)
        except Exception:                        # deshacer lo hecho en Drive: la planilla queda como estaba
            if gi.get("escritos"):
                _sin_error(_volver_celdas, fid, gi["escritos"], doc.control_info)
            _sin_error(G.a_la_papelera, copia)
            for p in previos:
                _sin_error(G.a_la_papelera, p, False)
            raise
        gi["nombre_despues"] = nuevo
        info["new"] = str(vp.with_name(nuevo + engine.GOOGLE_EXT))
        info["obsoleto"] = "/".join(x for x in (g.get("drive", "").rsplit("/", 1)[0] if "/" in g.get("drive", "") else "", engine.OBS, nombre) if x)
        info["obs_overwrote"] = bool(previos)
    gi["control"] = doc.control_info
    info.update(cells=len(changes), file=f["file"])
    return ("done", f["file"], info, len(changes))


def _sin_error(fn, *a):
    try:
        fn(*a)
    except Exception:
        pass


def _volver_celdas(fid, escritos, control):
    G.escribir_valores(fid, [(e["rango"], e["antes"] if e["antes"] is not None else "") for e in escritos])
    if control and control.get("sheet_id") is not None:
        if control["hoja_creada"]:
            G.cambios_de_hojas(fid, [{"deleteSheet": {"sheetId": control["sheet_id"]}}])
        else:
            G.cambios_de_hojas(fid, [{"deleteDimension": {"range": {"sheetId": control["sheet_id"], "dimension": "ROWS",
                                                                     "startIndex": control["fila"] - 1, "endIndex": control["fila"]}}}])


def restaurar(item):
    """Deshace lo que trabajar() hizo con una planilla de Google (lo usa services._revert)."""
    gi = item["google"]
    if gi["modo"] == "ver":                      # la versión nueva era una copia: va a la papelera; la anterior nunca se tocó
        G.a_la_papelera(gi["copia"])
        return
    _volver_celdas(gi["id"], gi.get("escritos", []), gi.get("control"))
    if gi.get("formatos"):                       # el cruce había sacado rellenos amarillos: vuelven
        G.cambios_de_hojas(gi["id"], [_pedido_relleno(x["sheet_id"], x["fila"], x["col"], x["antes"]) for x in gi["formatos"]])
    if gi["modo"] == "rev":
        if gi["nombre_despues"] != gi["nombre_antes"]:
            G.renombrar(gi["id"], gi["nombre_antes"])
        if gi.get("copia"):
            G.a_la_papelera(gi["copia"])
        for p in gi.get("obs_previos", []):
            G.a_la_papelera(p, False)
