"""Ejecutar en las listas de materiales lo que propone el «Cruce con Magnus»: quitar el amarillo de una fila y corregir el código según Magnus.

Nada se cambia en el momento. Los botones de la pantalla arman un PEDIDO (tipo «cruce») que va a «Pedidos» como cualquier otro:
  - otra persona con permiso de aprobar lo aprueba (salvo Sistemas, nadie aprueba lo que pidió) y puede sacar carpetas;
  - con READ_ONLY=1 se arma pero no se ejecuta;
  - al ejecutarse, cada archivo se respalda antes de tocarlo, se guarda CON EL MISMO NOMBRE (no cambia versión ni revisión: lo pidió Nico el 21/12),
    se anota en la hoja «Control de cambios» y el pedido se puede revertir desde «Pedidos».

Qué hace cada acción sobre UNA fila de UNA lista (nunca un reemplazo global en todas las planillas: para eso está «Cambiar un código»):
  quitar   saca el relleno amarillo de las celdas de esa fila. Una celda naranja o de otro color no se toca.
  cambiar  escribe el código de Magnus en la celda de la columna «Código Magnus» (o «Código») de esa fila y además le saca el amarillo.

Antes de tocar cada fila se vuelve a leer la lista: si la fila ya no tiene el código que mostró el cruce, o está pintada de naranja, NO se toca
(queda anotado por qué). El código nuevo tiene que existir tal cual en la última exportación de Magnus guardada.
Formatos: .xlsx, .xlsm, .ods y Google Sheets (con GOOGLE_ESCRIBIR=1; lo hace google_pedidos.trabajar_cruce con la misma lógica de _aplicar_en).
Los .xls no (para guardarlos con el mismo nombre habría que convertirlos y cambiaría el formato)."""
import copy
import json
import zipfile
from pathlib import Path

from openpyxl.styles import PatternFill

from . import bom_colores as bc
from . import engine, magnus_articulos as ma, ods as odsmod, xml_seguro
from .config import settings
from .permissions import PermissionDenied, SERVICE_ROLE, require

TIPOS = ("quitar", "cambiar")
EXTS_OK = (".xlsx", ".xlsm", ".ods")
MAX_ITEMS = 3000
MOTIVO_DEF = "Cruce con Magnus"
QUE = {"quitar": "Quitar el amarillo", "cambiar": "Corregir el código según Magnus y quitar el amarillo"}


class CruceEjecutarError(ValueError):
    """Problema con lo que se pidió: el mensaje se le muestra a la persona."""


# ------------------------------------------------------------------------------------------------------ acciones que ofrece la pantalla
def accion_de_fila(x, tipo, codigo_nuevo=""):
    """Lo que la pantalla manda de vuelta si la persona tilda esa fila. None si esa fila no se puede ejecutar desde el portal (sin ruta o sin fila)."""
    ruta = str(x.get("ruta") or "")
    try:
        fila = int(float(str(x.get("fila"))))
    except (TypeError, ValueError):
        return None
    if not ruta or fila < 1:
        return None
    a = {"tipo": tipo, "ruta": ruta, "fila": fila, "codigo": str(x.get("codigo") or "").strip(), "detalle": str(x.get("detalle") or "")[:120],
         "producto": str(x.get("producto") or "")[:120]}
    if tipo == "cambiar":
        a["codigo_nuevo"] = str(codigo_nuevo or "").strip()
    no = motivo_no_ejecutable(ruta)
    if no:
        a["no"] = no                                  # la pantalla muestra la casilla apagada con este motivo
    return a


def accion_de_alta(a):
    """Recuadro «Dar de alta en Magnus»: un artículo puede estar en varias listas. Cuando Abastecimiento ya lo creó en Magnus, la persona escribe ese código y la
    acción lo pone en TODAS esas filas y les saca el amarillo (el código tiene que estar en la exportación guardada: después del alta hay que volver a subir las exportaciones)."""
    items = [x for x in (accion_de_fila(f, "cambiar", "") for f in a.get("origen") or []) if x]
    if not items:
        return None
    acc = {"tipo": "cambiar", "multi": True, "items": items, "editable": True, "codigo_nuevo": ""}
    if all(i.get("no") for i in items):
        acc["no"] = items[0]["no"]
    return acc


def motivo_no_ejecutable(ruta):
    """Por qué una lista no se puede cambiar desde el portal ('' si se puede). No toca el disco salvo para saber si está dentro de la carpeta de documentos."""
    r = str(ruta or "")
    if r.lower().startswith("google:"):
        from . import google_drive
        if not google_drive.escritura_habilitada():
            return "Está en Google Sheets y la edición de Google está apagada (GOOGLE_ESCRIBIR=1 en el .env). Cambiala a mano."
        return ""
    ext = Path(r).suffix.lower()
    if ext == ".xls":
        return "Es un .xls: para guardarla con el mismo nombre hay que pasarla a .xlsx a mano."
    if ext not in EXTS_OK:
        return f"Formato {ext or 'desconocido'}: el portal solo cambia .xlsx, .xlsm y .ods."
    return ""


# ------------------------------------------------------------------------------------------------------ armar el pedido
def _indice_magnus():
    from . import cruce_amarillos
    fichas, info = cruce_amarillos.cargar_indice()
    if not fichas:
        raise CruceEjecutarError("No hay una exportación de Magnus guardada para comprobar los códigos. Corré el cruce con las exportaciones y volvé a probar.")
    return ma.Indice(fichas), info


def _limpiar_items(items):
    if not isinstance(items, list) or not items:
        raise CruceEjecutarError("No elegiste ninguna fila.")
    if len(items) > MAX_ITEMS:
        raise CruceEjecutarError(f"Elegiste {len(items)} filas: el máximo por pedido es {MAX_ITEMS}. Partilo en dos.")
    out = []
    for it in items:
        if not isinstance(it, dict):
            raise CruceEjecutarError("Los datos de una fila vinieron mal.")
        tipo = str(it.get("tipo") or "").strip()
        if tipo not in TIPOS:
            raise CruceEjecutarError(f"Acción desconocida «{tipo}».")
        try:
            fila = int(it.get("fila"))
        except (TypeError, ValueError):
            raise CruceEjecutarError("Una fila no tiene número de fila.")
        if fila < 1:
            raise CruceEjecutarError("Una fila tiene un número de fila inválido.")
        out.append({"tipo": tipo, "ruta": str(it.get("ruta") or "").strip(), "fila": fila, "codigo": str(it.get("codigo") or "").strip()[:120],
                    "codigo_nuevo": str(it.get("codigo_nuevo") or "").strip()[:120] if tipo == "cambiar" else "",
                    "detalle": str(it.get("detalle") or "")[:120], "producto": str(it.get("producto") or "")[:120]})
    return out


def _dentro_de_docs(ruta):
    from . import cruce_amarillos
    return cruce_amarillos._dentro_de_docs(ruta)


def armar(items):
    """(items válidos, simulación con el formato de los pedidos, rechazadas). Las rechazadas no entran al pedido y se muestran con su motivo."""
    ix, _info = _indice_magnus()
    root = Path(settings.docs_root)
    validos, rechazados, vistos = [], [], {}
    for it in _limpiar_items(items):
        clave = (it["ruta"].lower(), it["fila"])
        if clave in vistos:
            raise CruceEjecutarError(f"La fila {it['fila']} de «{Path(it['ruta']).name}» está elegida dos veces "
                                     "(en «Confirmar» se elige UN solo código de Magnus por fila).")
        vistos[clave] = True
        why = motivo_no_ejecutable(it["ruta"])
        es_google = it["ruta"].lower().startswith("google:")
        if es_google and not why:
            virtual = engine.ruta_google_de_id(root, it["ruta"][7:])
            if not virtual:
                why = "La planilla de Google no está en el índice del portal (¿falta su acceso directo en Doc_Productos?). Actualizá el índice y volvé a correr el cruce."
        if not es_google and not why and not _dentro_de_docs(it["ruta"]):
            why = "La lista no está dentro de la carpeta de documentos del portal."
        if not es_google and not why and not Path(it["ruta"]).is_file():
            why = "La lista ya no está en esa ruta (¿la movieron o le subieron la revisión?). Volvé a correr el cruce."
        if not why and it["tipo"] == "cambiar":
            nuevo = it["codigo_nuevo"]
            if not nuevo:
                why = "Falta el código de Magnus."
            elif ix.buscar(nuevo, "")["nivel"] != "exacto":
                why = f"«{nuevo}» no está tal cual en la exportación de Magnus guardada."
            elif engine.norm(nuevo) == engine.norm(it["codigo"]):
                it["tipo"], it["codigo_nuevo"] = "quitar", ""      # ya tiene ese código: solo falta sacar el color
        if not why and it["tipo"] == "quitar" and it["codigo"] and ix.buscar(it["codigo"], "")["nivel"] != "exacto":
            why = f"«{it['codigo']}» no está tal cual en Magnus: no se le saca el amarillo."
        if not why and it["tipo"] == "quitar" and not it["codigo"]:
            why = "La fila no tiene código: no se le puede sacar el amarillo hasta que tenga el de Magnus."
        if why:
            rechazados.append({"file": it["ruta"], "why": f"Fila {it['fila']}: {why}"})
            continue
        it["file"] = engine.to_rel(root, virtual if es_google else it["ruta"])
        validos.append(it)
    return validos, simulacion(validos, rechazados), rechazados


def _celdas(it):
    if it["tipo"] == "cambiar":
        return [f"Fila {it['fila']}", f"{it['codigo'] or '(sin código)'} → {it['codigo_nuevo']} y sin amarillo"]
    return [f"Fila {it['fila']}", f"{it['codigo']}: sin amarillo"]


def simulacion(items, rechazados=None, scope=None):
    """Mismo formato que engine.simulate: {folders: {carpeta: [{file, cells}]}, total_cells, total_files, skipped}. Así «Pedidos» lo muestra y deja elegir carpetas."""
    root = Path(settings.docs_root)
    folders = {}
    for it in items:
        fol = engine.rel_folder(root, engine.from_rel(root, it["file"]))
        if scope is not None and fol not in scope:
            continue
        fs = folders.setdefault(fol, {})
        fs.setdefault(it["file"], []).append(_celdas(it))
    folders = {k: [{"file": f, "cells": c} for f, c in sorted(v.items())] for k, v in sorted(folders.items())}
    return {"code": "", "folders": folders, "total_cells": sum(len(f["cells"]) for fs in folders.values() for f in fs),
            "total_files": sum(len(fs) for fs in folders.values()), "skipped": list(rechazados or []), "links_total": 0, "drive_files": 0}


def crear_pedido(user, params):
    """API: params = {"items": [{tipo, ruta, fila, codigo, codigo_nuevo?, detalle, producto}], "motivo": ""}. Devuelve el pedido creado (va a aprobación)."""
    require(user, "magnus")
    require(user, "create")
    if user.get("role") == SERVICE_ROLE:
        raise PermissionDenied("Los cambios del cruce los pide una persona, no un usuario automático.")
    if not isinstance(params, dict):
        raise CruceEjecutarError("Faltan los datos.")
    from . import services
    validos, sim, rechazados = armar(params.get("items"))
    if not validos:
        motivos = "; ".join(r["why"] for r in rechazados[:5])
        raise CruceEjecutarError("Ninguna de las filas elegidas se puede cambiar desde el portal" + (f": {motivos}" if motivos else "."))
    n_q = sum(1 for i in validos if i["tipo"] == "quitar")
    n_c = len(validos) - n_q
    clean = {"items": validos, "reason": (str(params.get("motivo") or "").strip()[:300] or MOTIVO_DEF), "rev_mode": "inplace",
             "resumen": {"quitar": n_q, "cambiar": n_c, "rechazadas": len(rechazados)}}
    sim["indice"] = {"fuente": "cruce con Magnus"}
    con = services.connect()
    try:
        cur = con.execute("INSERT INTO orders(type,status,params,sim,created_by,created_at) VALUES(?,?,?,?,?,?)",
                          ("cruce", services.OPEN, json.dumps(clean), json.dumps(sim), user["email"], services.now()))
        oid = cur.lastrowid
        partes = ([f"quitar el amarillo de {n_q} fila(s)"] if n_q else []) + ([f"corregir el código según Magnus en {n_c} fila(s)"] if n_c else [])
        services.event(con, oid, user["email"], f"Creó el pedido desde el Cruce con Magnus: {' y '.join(partes)}, en {sim['total_files']} archivo(s) de "
                                                f"{len(sim['folders'])} carpeta(s). Se guardan con el mismo nombre."
                                                + (f" {len(rechazados)} fila(s) no entraron (ver «omitidos»)." if rechazados else ""))
        services.audit(con, user["email"], "Creó pedido del cruce", f"#{oid}", f"quitar {n_q}, corregir {n_c}")
        con.commit()
        return services.order_dict(con, services._order(con, oid))
    finally:
        con.close()


# ------------------------------------------------------------------------------------------------------ ejecución (la llama services._execute)
def alcance(root, params):
    """Lo que hay que aplicar en las carpetas aprobadas, con el formato de engine.simulate_scope. Las listas abiertas por alguien se omiten."""
    sim = simulacion(params["items"], scope=set(params.get("scope") or []))
    libres = {}
    for fol, fs in sim["folders"].items():
        for f in fs:
            path = engine.from_rel(root, f["file"])
            est = None if engine.es_google(path) else engine.estado_bloqueo(path)
            if est:
                sim["skipped"].append({"file": f["file"], "why": engine.motivo_bloqueo(est)})
            else:
                libres.setdefault(fol, []).append(f)
    sim["folders"] = libres
    return sim


def items_de(params, rel):
    return [i for i in params["items"] if i["file"] == rel]


def aplicar(doc, path, items):
    """Aplica las acciones de UN archivo sobre el documento abierto (engine.open_doc). Devuelve (cambios, qué cambió, filas no tocadas con su motivo).
    Si ninguna fila se pudo tocar por un problema (no porque ya estuviera bien), lanza ValueError con los motivos: el archivo queda «con error» y se puede reintentar."""
    ext = Path(path).suffix.lower()
    if ext not in EXTS_OK or getattr(doc, "out_ext", ext).lower() != ext:
        raise ValueError(motivo_no_ejecutable(path) or "formato no soportado")
    hoja, filas = (bc._leer_ods(path) if ext == ".ods" else bc._leer_xlsx(path))
    ed = _EdOds(doc, path, hoja) if ext == ".ods" else _EdXlsx(doc, hoja)
    return _aplicar_en(hoja, filas, ed, items)


def _aplicar_en(hoja, filas, ed, items):
    """El corazón de aplicar(), igual para .xlsx, .ods y Google Sheets: «ed» sabe cambiar un código y sacar el amarillo en su formato."""
    est = bc.estructurar(hoja, filas, maximo=100000)
    if not est.get("encabezado"):
        raise ValueError("no se reconoció el encabezado de la lista: cambiala a mano")
    por_fila = {r["fila"]: r for r in est["filas"]}
    ccod = est.get("col_codigo")
    cambios, omitidas, ya_bien = [], [], []
    n_q = n_c = 0
    codigos = []
    for it in sorted(items, key=lambda i: i["fila"]):
        n = it["fila"]
        r = por_fila.get(n)
        if r is None:
            omitidas.append({"fila": n, "why": "esa fila ya no es una fila de la lista (¿se agregaron o borraron filas?)"})
            continue
        esperado = ma.solo_alfanum(it["codigo"])
        if esperado:
            if ma.solo_alfanum(r["codigo"]) != esperado:
                omitidas.append({"fila": n, "why": f"la fila cambió: ahora dice «{r['codigo'] or 'sin código'}» y el cruce vio «{it['codigo']}»"})
                continue
        else:
            det = ma.solo_alfanum(it["detalle"])[:20]
            if r["codigo"] or (det and det not in ma.solo_alfanum(r["detalle"])):
                omitidas.append({"fila": n, "why": "la fila cambió desde el cruce"})
                continue
        if r["color"] == "naranja":
            omitidas.append({"fila": n, "why": "la fila está pintada de naranja (es de Ingeniería): no se toca"})
            continue
        if it["tipo"] == "cambiar":
            if ccod is None:
                omitidas.append({"fila": n, "why": "no se encontró la columna «Código Magnus» o «Código»"})
                continue
            c = ed.cambiar_codigo(n, ccod + 1, it["codigo"], it["codigo_nuevo"])
            if isinstance(c, str):
                omitidas.append({"fila": n, "why": c})
                continue
            cambios.append(c)
            n_c += 1
            codigos.append(f"{it['codigo'] or '(vacío)'}→{it['codigo_nuevo']}")
        q = ed.quitar_amarillo(n, len(filas[n - 1]) if n <= len(filas) else 0)
        cambios += q
        if it["tipo"] == "quitar":
            if q:
                n_q += 1
            else:
                ya_bien.append(n)
    if not cambios:
        if omitidas:
            raise ValueError("no se tocó ninguna fila: " + "; ".join(f"fila {o['fila']}: {o['why']}" for o in omitidas))
        return [], "", omitidas
    partes = []
    if n_q:
        partes.append(f"quitó el amarillo de {n_q} fila(s)")
    if n_c:
        partes.append(f"corrigió el código según Magnus en {n_c} fila(s) ({', '.join(codigos[:6])}{' …' if len(codigos) > 6 else ''})")
    what = "Cruce con Magnus: " + "; ".join(partes)
    if ya_bien:
        omitidas += [{"fila": n, "why": "ya no estaba amarilla"} for n in ya_bien]
    return cambios, what, omitidas


# ---- .xlsx / .xlsm
class _EdXlsx:
    def __init__(self, doc, hoja):
        self.wb = doc.wb
        self.ws = self.wb[hoja]
        self.tema = bc._tema(self.wb)

    def cambiar_codigo(self, n, col, viejo, nuevo):
        c = self.ws.cell(row=n, column=col)
        v = c.value
        if isinstance(v, str) and v.startswith("="):
            return "el código es una fórmula: cambialo a mano"
        if ma.solo_alfanum(str(v or "")) != ma.solo_alfanum(viejo):
            return f"la celda {c.coordinate} no tiene el código esperado"
        c.value = nuevo
        return {"sheet": self.ws.title, "cell": c.coordinate, "before": "" if v is None else str(v), "after": nuevo}

    def quitar_amarillo(self, n, _ancho):
        out = []
        for c in self.ws[n]:
            h = bc._relleno_xlsx(c, self.tema)
            if h and bc.hex_a_clase(h) == "amarillo":
                c.fill = PatternFill(fill_type=None)
                out.append({"sheet": self.ws.title, "cell": c.coordinate, "before": f"relleno {h}", "after": "sin relleno"})
        return out


# ---- .ods: se toca solo el XML (content.xml). El amarillo se saca con un estilo automático nuevo, copia del que tenía la celda pero sin fondo;
# las demás celdas que usaban ese estilo no cambian.
_ST = bc._ST
_TB = bc._TB
_FO_BG = bc._FO_BG
_OFFICE = "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}"


class _EdOds:
    def __init__(self, doc, path, hoja):
        self.doc = doc
        self.tabla = next(t for t in doc.sheets if t.get(odsmod.NAME) == hoja)
        with zipfile.ZipFile(path) as z:
            estilos = xml_seguro.fromstring(z.read("styles.xml")) if "styles.xml" in z.namelist() else None
        self.colores = bc._estilos_ods([r for r in (estilos, doc.root) if r is not None])
        self.auto = doc.root.find(_OFFICE + "automatic-styles")
        if self.auto is None:
            self.auto = doc.root.makeelement(_OFFICE + "automatic-styles", {})
            doc.root.insert(0, self.auto)
        self.por_nombre = {st.get(_ST("name")): st for st in self.auto.iter(_ST("style"))}
        self.nombres = set(self.colores) | set(self.por_nombre)
        self.sin_fondo = {}                                              # (estilo original, familia) -> estilo sin fondo (se crea una sola vez)
        self.creados = set()
        self.por_col = []
        for c in self.tabla.iter(_TB("table-column")):
            k = int(c.get(odsmod.REP_C) or 1)
            self.por_col.extend([c.get(_TB("default-cell-style-name"))] * min(k, 1024))

    def _fila(self, n):
        """El elemento <table-row> de la fila n (contando igual que bom_colores._leer_ods). Si es un grupo repetido, se parte para tocar solo esa."""
        k = 0
        for fila in odsmod._rows(self.tabla):
            rep = int(fila.get(odsmod.REP_R) or 1)
            hay = any(odsmod.cell_text(c) for c in fila if c.tag == odsmod.CELL)
            cuenta = rep if (hay or rep <= 2000) else 1
            if k < n <= k + cuenta:
                if rep == 1:
                    return fila
                antes, despues = n - k - 1, k + cuenta - n
                padre = next(p for p in self.tabla.iter() if fila in list(p))
                idx = list(padre).index(fila)
                partes = []
                if antes:
                    a = copy.deepcopy(fila); a.set(odsmod.REP_R, str(antes)); partes.append(a)
                medio = copy.deepcopy(fila)
                medio.attrib.pop(odsmod.REP_R, None)
                partes.append(medio)
                if despues:
                    d = copy.deepcopy(fila); d.set(odsmod.REP_R, str(despues)); partes.append(d)
                padre.remove(fila)
                for j, p in enumerate(partes):
                    padre.insert(idx + j, p)
                return medio
            k += cuenta
        return None

    def cambiar_codigo(self, n, col, viejo, nuevo):
        fila = self._fila(n)
        cel = odsmod.OdsDoc._cell_at(fila, col) if fila is not None else None
        if cel is None or cel.tag != odsmod.CELL:
            return "no se encontró la celda del código"
        if cel.get(odsmod.FORMULA):
            return "el código es una fórmula: cambialo a mano"
        antes = odsmod.cell_text(cel)
        if ma.solo_alfanum(antes) != ma.solo_alfanum(viejo):
            return f"la celda {odsmod.col_letter(col)}{n} no tiene el código esperado"
        odsmod.OdsDoc._set_text(cel, nuevo)
        cel.set(odsmod.VTYPE, "string")
        for a in (odsmod.VAL, odsmod.T("office", "string-value")):
            cel.attrib.pop(a, None)
        calc = "{urn:org:documentfoundation:names:experimental:calc:xmlns:calcext:1.0}value-type"
        if calc in cel.attrib:
            cel.set(calc, "string")
        return {"sheet": self.tabla.get(odsmod.NAME), "cell": f"{odsmod.col_letter(col)}{n}", "before": antes, "after": nuevo}

    def _nombre_nuevo(self, base):
        i = 1
        while f"{base}{i}" in self.nombres:
            i += 1
        self.nombres.add(f"{base}{i}")
        return f"{base}{i}"

    def _sin_fondo(self, nombre, familia="table-cell"):
        """Nombre de un estilo automático igual a 'nombre' pero con el fondo transparente."""
        clave = (nombre, familia)
        if clave in self.sin_fondo:
            return self.sin_fondo[clave]
        props_tag = _ST("table-cell-properties" if familia == "table-cell" else "table-row-properties")
        nuevo_nombre = self._nombre_nuevo("ceSinAmarillo" if familia == "table-cell" else "roSinAmarillo")
        orig = self.por_nombre.get(nombre) if nombre else None
        if orig is not None:                                             # estilo automático de content.xml: copia exacta, sin el fondo
            st = copy.deepcopy(orig)
            st.set(_ST("name"), nuevo_nombre)
        else:                                                            # estilo con nombre (styles.xml) o ninguno: uno nuevo que hereda de él
            st = self.auto.makeelement(_ST("style"), {_ST("name"): nuevo_nombre, _ST("family"): familia})
            if nombre:
                st.set(_ST("parent-style-name"), nombre)
        props = st.find(props_tag)
        if props is None:
            props = st.makeelement(props_tag, {})
            st.append(props)
        props.set(_FO_BG, "transparent")
        self.auto.append(st)
        self.por_nombre[nuevo_nombre] = st
        self.sin_fondo[clave] = nuevo_nombre
        self.creados.add(nuevo_nombre)
        return nuevo_nombre

    def quitar_amarillo(self, n, ancho):
        fila = self._fila(n)
        if fila is None:
            return []
        out = []
        st_fila = fila.get(_TB("style-name"))
        color_fila = self.colores.get(st_fila)
        for col in range(1, max(ancho, 0) + 1):
            cel = odsmod.OdsDoc._cell_at(fila, col)
            if cel is None:
                break
            propio = cel.get(_TB("style-name"))
            nombre = propio or (self.por_col[col - 1] if col - 1 < len(self.por_col) else None)
            if nombre in self.creados:
                continue                                                 # ya se le sacó el fondo (celda repetida que se partió)
            efectivo = (self.colores.get(nombre) if nombre else None) or color_fila
            if not efectivo or bc.hex_a_clase(efectivo) != "amarillo":
                continue
            cel.set(_TB("style-name"), self._sin_fondo(nombre))
            out.append({"sheet": self.tabla.get(odsmod.NAME), "cell": f"{odsmod.col_letter(col)}{n}", "before": f"relleno {efectivo}", "after": "sin relleno"})
        if color_fila and bc.hex_a_clase(color_fila) == "amarillo":    # el amarillo venía de la fila entera: también se le saca a la fila
            fila.set(_TB("style-name"), self._sin_fondo(st_fila, "table-row"))
        return out
