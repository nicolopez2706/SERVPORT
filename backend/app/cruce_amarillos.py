"""Cruce de los AMARILLOS de las listas de materiales contra Magnus. SOLO LECTURA: no abre ni cambia ninguna planilla ni escribe en Magnus.

Una fila amarilla es un insumo ya definido que Abastecimiento tiene que tener codificado en Magnus. Para cada una, este módulo mira en Magnus (con las
exportaciones «Inventario de artículos valorizado», compra y venta juntas) y dice qué hay que hacer:

  Quitar el amarillo                      el código ya existe en Magnus tal cual: solo hay que sacar el color de la lista
  Poner el código en la lista             el código ya existe y alguien (Fabri) lo corrigió: falta escribirlo en la lista
  Cambiar el código en la lista           existe con otra escritura (espacios, guiones, mayúsculas, ceros): usar el código de Magnus
  Confirmar si ya existe                  hay un artículo parecido en Magnus (o el código figura en su descripción): una persona decide
  Dar de alta en Magnus                   no está: hay que codificarlo (la hoja trae una ficha por artículo, sin repetir los que están en varias listas)
  Derivar a Ingeniería                    no es un artículo sino un símbolo o algo «a definir» (K5, Q3, «falta definir…»): es naranja
  Confirmar con la exportación            solo con la API: no figura, pero la API no ve todo Magnus, así que no se lo puede declarar inexistente

Si viene una planilla con las anotaciones de una persona (columna «Observacion»), se comprueba cada anotación contra Magnus y se marca en
qué coincide y en qué no. La fuente de los artículos es intercambiable (exportaciones hoy, API de Magnus cuando devuelva todos los artículos)."""
import base64
import io
import json
import re
import time
from collections import Counter, defaultdict
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import cruce_magnus, exportar_listas, magnus_articulos as ma, zstats
from .config import settings
from .permissions import require

MAX_DETALLE = 500
MAX_EXPORTACIONES = 8

A_QUITAR = "Quitar el amarillo (ya está en Magnus)"
A_PONER = "Poner el código en la lista (ya existe en Magnus)"
A_CAMBIAR = "Cambiar el código en la lista"
A_CONFIRMAR = "Confirmar si ya existe"
A_ALTA = "Dar de alta en Magnus"
A_ING = "Derivar a Ingeniería"
A_NOVISTO = "Confirmar con la exportación (la API no lo ve)"
ACCIONES = [A_QUITAR, A_PONER, A_CAMBIAR, A_CONFIRMAR, A_ALTA, A_ING, A_NOVISTO]
AREA = {A_QUITAR: "Quien mantiene la lista", A_PONER: "Quien mantiene la lista", A_CAMBIAR: "Quien mantiene la lista", A_CONFIRMAR: "Abastecimiento",
        A_ALTA: "Abastecimiento", A_ING: "Ingeniería", A_NOVISTO: "Abastecimiento"}
NIVEL_TEXTO = {"exacto": "Mismo código", "recortado": "Mismo código con espacios o mayúsculas distintos", "formato": "Mismo código con espacios o guiones distintos",
               "ceros": "Mismo código con ceros a la izquierda distintos", "en_detalle": "El código figura en la descripción de un artículo de Magnus",
               "parecido": "Descripción parecida", "none": "No encontrado"}
_A_DEFINIR = re.compile(r"(?i)\b(falta\s+definir|a\s+definir|sin\s+definir|reutilizad\w*|por\s+definir)\b")


class CruceAmarillosError(ValueError):
    """Problema con los archivos o con la fuente: el mensaje se le muestra a la persona."""


# --------------------------------------------------------------------------------------------------------------- índice guardado
def _ruta_indice():
    return settings.data_dir / "magnus_indice.json"


def guardar_indice(fichas, info):
    """Guarda la última exportación leída para no tener que subirla de nuevo en cada cruce. Es una foto: se muestra de qué día es."""
    try:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = _ruta_indice().with_suffix(".tmp")
        tmp.write_text(json.dumps({"info": info, "fichas": list(fichas.values())}, ensure_ascii=False), encoding="utf-8")
        tmp.replace(_ruta_indice())
    except OSError:
        pass                                     # no guardar no impide el cruce


def cargar_indice():
    """(fichas, info) del último guardado, o (None, None)."""
    try:
        d = json.loads(_ruta_indice().read_text(encoding="utf-8"))
        return {f["codigo"]: f for f in d["fichas"]}, d["info"]
    except (OSError, ValueError, KeyError, TypeError):
        return None, None


def estado_fuentes():
    """Para la pantalla: qué fuentes hay para cruzar."""
    fichas, info = cargar_indice()
    try:
        from . import magnus_api
        api = bool(getattr(magnus_api, "leer_articulos", None))
    except ImportError:
        api = False
    return {"guardado": info if fichas else None, "api": api}


def _leer_exportaciones(adjuntos):
    if not isinstance(adjuntos, list) or not adjuntos:
        raise CruceAmarillosError("Falta subir las exportaciones de Magnus.")
    if len(adjuntos) > MAX_EXPORTACIONES:
        raise CruceAmarillosError(f"Subiste {len(adjuntos)} archivos: el máximo es {MAX_EXPORTACIONES} (productos y insumos, cada uno de compra y de venta).")
    lecturas = []
    for i, adj in enumerate(adjuntos, 1):
        ruta, tmp, nombre = cruce_magnus._guardar_tmp(adj, f"la exportación {i}")
        try:
            try:
                filas = ma.filas_de_archivo(ruta)
            except Exception as e:
                raise CruceAmarillosError(f"No se pudo abrir «{nombre}»: {type(e).__name__}. ¿Está dañado o protegido con clave?")
            try:
                lecturas.append(ma.leer_exportacion(filas, nombre))
            except ma.ExportError as e:
                raise CruceAmarillosError(str(e))
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)
    fichas, repetidos = ma.juntar(lecturas)
    tipos = Counter(l["tipo"] for l in lecturas)
    avisos = []
    if not tipos.get("compra"):
        avisos.append("No subiste ninguna exportación «enfoque compra»: el costo de compra queda vacío.")
    if not tipos.get("venta"):
        avisos.append("No subiste ninguna exportación «enfoque venta»: el costo de venta queda vacío.")
    if tipos.get("sin_costo"):
        avisos.append("Una exportación no trae columna de costo unitario: sirve para saber si el código existe, no para los costos.")
    fechas = sorted({l["fecha"][:10] for l in lecturas if l["fecha"]})
    if len(fechas) > 1:
        avisos.append("Las exportaciones son de días distintos (" + ", ".join(fechas) + "): conviene sacarlas el mismo día.")
    info = {"fuente": "exportaciones", "cobertura": "completa", "guardado": datetime.now().strftime("%d/%m/%Y %H:%M"), "avisos": avisos,
            "archivos": [{"nombre": l["nombre"], "tipo": l["tipo"], "fecha": l["fecha"], "articulos": len(l["fichas"])} for l in lecturas],
            "repetidos": repetidos[:50]}
    return fichas, info


def _fuente(params):
    """(fichas, info) según lo que se pidió: exportaciones subidas, la última guardada o la API."""
    fuente = str(params.get("fuente") or "").strip().lower()
    subidas = params.get("exportaciones")
    if not fuente:
        fuente = "exportaciones" if subidas else "guardado"
    if fuente == "exportaciones":
        fichas, info = _leer_exportaciones(subidas)
        guardar_indice(fichas, info)
        return fichas, info
    if fuente == "guardado":
        fichas, info = cargar_indice()
        if not fichas:
            raise CruceAmarillosError("Todavía no hay una exportación guardada: subí las exportaciones de Magnus (compra y venta, de productos y de insumos).")
        return fichas, dict(info, fuente="guardado", avisos=list(info.get("avisos", [])) + [f"Se usó la exportación guardada el {info.get('guardado', '?')}: es una foto, no lo que hay hoy en Magnus."])
    if fuente == "api":
        try:
            from . import magnus_api
            leer = getattr(magnus_api, "leer_articulos", None)
        except ImportError:
            leer = None
        if leer is None:
            raise CruceAmarillosError("La lectura de artículos por la API de Magnus todavía no está disponible en este portal. Por ahora usá las exportaciones.")
        fichas = leer()
        return fichas, {"fuente": "api", "cobertura": "parcial", "guardado": datetime.now().strftime("%d/%m/%Y %H:%M"), "archivos": [],
                        "avisos": ["La API solo ve los artículos marcados «mostrar en web»: un código que no aparece puede existir igual en Magnus."]}
    raise CruceAmarillosError(f"Fuente desconocida «{fuente}».")


# ----------------------------------------------------------------------------------------------------------------- filas amarillas
_CAMPOS = {"obs": ("observacion", "observaciones", "anotacion"), "familia": ("familia",), "producto": ("producto",), "fila": ("fila en la planilla", "fila"),
           "codigo": ("codigo", "cod", "cod."), "detalle": ("detalle", "descripcion"), "cantidad": ("cantidad", "cant"), "archivo": ("archivo",),
           "carpeta": ("carpeta del producto (ruta completa)",), "ruta": ("archivo (ruta completa)",)}


def filas_desde_portal(user, familia=""):
    """Las filas amarillas del último recorrido guardado de Z: (sin abrir ninguna planilla)."""
    require(user, "zstats_exportar")
    if not exportar_listas.habilitada():
        raise CruceAmarillosError("Esta PC no tiene habilitada la lectura de las listas (EXPORTAR_LISTAS=1 en backend\\.env). Subí la planilla de amarillos que bajaste de «Listas: naranja y amarillo».")
    filas, meta = zstats.filas_con_lineas(user, familia)
    if filas is None:
        raise CruceAmarillosError(meta.get("mensaje") or "Todavía no hay un recorrido de las carpetas.")
    out = []
    for r in sorted(filas, key=lambda r: (r["fam"].lower(), r["prod"].lower())):
        for x in sorted((x for x in r.get("lin", []) if x[1] == "a"), key=lambda x: x[0]):
            out.append({"obs": "", "familia": r["fam"], "producto": r["prod"], "fila": x[0], "codigo": str(x[2] or ""), "detalle": str(x[3] or x[5] or ""),
                        "cantidad": x[4], "archivo": r.get("arch", ""), "carpeta": r.get("carp", ""), "ruta": r.get("ruta", "")})
    return out, {"origen": "último recorrido de Z:", "datos_de": str(meta.get("actualizado", "")).replace("T", " "), "incompleto": bool(meta.get("incompleto"))}


def filas_desde_planilla(adj):
    """La planilla de amarillos bajada del portal (hoja «Amarillos - Abastecimiento»), con o sin la columna «Observacion» de quien la revisó."""
    filas, nombre = cruce_magnus._leer_filas(adj, "la lista de amarillos")
    ini = next((i for i, f in enumerate(filas[:15]) if any(ma._n(c) in _CAMPOS["codigo"] for c in f) and any(ma._n(c) in _CAMPOS["detalle"] for c in f)), None)
    if ini is None:
        raise CruceAmarillosError(f"En «{nombre}» no encontré las columnas «Código» y «Detalle». Subí la planilla que se baja de «Listas: naranja y amarillo».")
    cab = [ma._n(c) for c in filas[ini]]
    idx = {k: next((j for j, c in enumerate(cab) if c in v), None) for k, v in _CAMPOS.items()}
    out = []
    for f in filas[ini + 1:]:
        def g(k):
            j = idx.get(k)
            return str(f[j]).strip() if j is not None and j < len(f) else ""
        if not (g("codigo") or g("detalle")):
            continue
        out.append({"obs": g("obs"), "familia": g("familia"), "producto": g("producto"), "fila": g("fila"), "codigo": g("codigo"), "detalle": g("detalle"),
                    "cantidad": g("cantidad"), "archivo": g("archivo"), "carpeta": g("carpeta"), "ruta": g("ruta")})
    if not out:
        raise CruceAmarillosError(f"«{nombre}» no tiene filas.")
    return out, {"origen": f"planilla «{nombre}»", "datos_de": "", "incompleto": False}


# ------------------------------------------------------------------------------------------------------------------ clasificación
def categoria_obs(obs):
    """Lo que anotó una persona -> categoría. None si no hay anotación o no se entiende."""
    t = ma._n(obs)
    if not t:
        return None
    if "naranja" in t:
        return "naranja"
    if "espacios" in t:
        return "espacios"
    if t.startswith("poner en la lista") or "poner en la lista" in t:
        return "poner"
    if "no lo encontre" in t or "no encontre" in t:
        return "no_encontrado"
    if "existe" in t:
        return "existe"
    return "otra"


def _ficha_corta(f):
    return {"codigo": f["codigo"].strip(), "detalle": f.get("detalle", ""), "linea": f.get("linea", ""), "sub_linea": f.get("sub_linea", ""), "rubro": f.get("rubro", ""),
            "costo_compra": f.get("costo_compra"), "costo_venta": f.get("costo_venta"), "existencia": f.get("existencia"), "estado_prov": f.get("estado_prov", ""),
            "con_espacios": f["codigo"] != f["codigo"].strip()}


def _avisos_ficha(f):
    av = []
    if f.get("costo_compra") is not None and not f["costo_compra"] and not f.get("costo_venta"):
        av.append("Sin costo cargado en Magnus")
    elif f.get("costo_compra") == 0:
        av.append("Sin costo de compra")
    if f.get("costo_compra") and f.get("costo_venta") and f["costo_venta"] < f["costo_compra"] * 0.999:
        av.append("Costo de venta menor que el de compra")
    if f.get("estado_prov") in ("Suspendido", "Cerrado"):
        av.append(f"Proveedor habitual {f['estado_prov'].lower()}")
    if f["codigo"] != f["codigo"].strip():
        av.append("El código en Magnus tiene espacios o caracteres invisibles al final")
    return av


def _es_simbolo(codigo, detalle):
    c, d = ma.recortado(codigo), ma.recortado(detalle)
    return bool(_A_DEFINIR.search(detalle or "")) or (bool(c) and c == d)


def clasificar(fila, ix, parcial=False):
    """Una fila amarilla -> dict con la acción y todo lo que la respalda."""
    cod, det = fila["codigo"], fila["detalle"]
    r = {"accion": None, "nivel": "none", "codigo_a_usar": "", "magnus": [], "avisos": [], "motivo": ""}
    if _es_simbolo(cod, det):
        r.update(accion=A_ING, motivo="No es un artículo: es un símbolo o algo que Ingeniería todavía tiene que definir.")
        return r
    b = ix.buscar(cod, det)
    r["nivel"] = b["nivel"]
    fichas = [ix.fichas[c] for c in b["codigos"]]
    r["magnus"] = [_ficha_corta(f) for f in fichas]
    if b["nivel"] == "exacto":
        r.update(accion=A_QUITAR, codigo_a_usar=fichas[0]["codigo"].strip(), motivo="El código existe en Magnus tal cual está en la lista.")
        r["avisos"] = _avisos_ficha(fichas[0])
    elif b["nivel"] in ("recortado", "formato", "ceros"):
        if len(fichas) == 1:
            r.update(accion=A_CAMBIAR, codigo_a_usar=fichas[0]["codigo"].strip(), motivo=f"{NIVEL_TEXTO[b['nivel']]}: en Magnus se escribe «{fichas[0]['codigo'].strip()}».")
            r["avisos"] = _avisos_ficha(fichas[0])
        else:
            r.update(accion=A_CONFIRMAR, motivo=f"{NIVEL_TEXTO[b['nivel']]} en {len(fichas)} artículos de Magnus: hay que elegir cuál es.")
    elif b["nivel"] == "en_detalle":
        r.update(accion=A_CONFIRMAR, codigo_a_usar=fichas[0]["codigo"].strip() if len(fichas) == 1 else "",
                 motivo="El código de la lista figura dentro de la descripción de " + ("este artículo" if len(fichas) == 1 else f"{len(fichas)} artículos") + " de Magnus (suele ser el código del fabricante).")
    elif b["nivel"] == "parecido":
        r.update(accion=A_CONFIRMAR, motivo=f"Hay {len(fichas)} artículo(s) con una descripción parecida (parecido {b['puntaje']:.0%}): puede ser el mismo con otro código.")
    else:
        if parcial:
            r.update(accion=A_NOVISTO, motivo="No figura en lo que devuelve la API, que no ve todo Magnus.")
        else:
            r.update(accion=A_ALTA, motivo="No está en Magnus ni por código ni por descripción." + ("" if cod.strip() else " La lista no trae código."))
    r["puntaje"] = b["puntaje"]
    return r


def verificar_anotacion(fila, res, cat, ix):
    """Compara lo que anotó una persona con lo que dice Magnus. Devuelve (veredicto, detalle)."""
    if not cat:
        return "", ""
    a, n = res["accion"], res["nivel"]
    esp = res["magnus"][0] if res["magnus"] else None
    if cat == "existe":
        if a == A_QUITAR:
            return "Coincide", "Existe en Magnus con ese código."
        if a == A_CAMBIAR:
            return "Coincide a medias", f"Existe, pero con otra escritura: en Magnus es «{res['codigo_a_usar']}»."
        return "No coincide", "Ese código no está en Magnus." + (" Hay algo parecido: revisar." if a == A_CONFIRMAR else "")
    if cat == "no_encontrado":
        if a in (A_ALTA, A_NOVISTO):
            return "Coincide", "Tampoco aparece en las exportaciones, ni por código ni por descripción."
        if a == A_QUITAR:
            return "No coincide", "Sí está en Magnus con ese mismo código: no hace falta darlo de alta."
        if a == A_CAMBIAR:
            return "No coincide", f"Sí existe: en Magnus se escribe «{res['codigo_a_usar']}» ({NIVEL_TEXTO[n].lower()})."
        if a == A_CONFIRMAR:
            return "A confirmar", "No está con ese código, pero hay un artículo que podría ser el mismo."
        return "", ""
    if cat in ("espacios", "poner"):
        if a == A_QUITAR:
            return "Coincide", "El código que dejó existe en Magnus: falta escribirlo en la lista."
        if a == A_CAMBIAR:
            return "No coincide", f"El código que dejó no es exactamente el de Magnus: usar «{res['codigo_a_usar']}»."
        if a == A_CONFIRMAR:
            return "A confirmar", "El código que dejó no está en Magnus, pero hay algo parecido."
        return "No coincide", "El código que dejó NO está en Magnus: no se puede poner en la lista tal cual."
    if cat == "naranja":
        if a == A_ING:
            return "Coincide", "Es un símbolo o algo sin definir: va a Ingeniería."
        if a in (A_QUITAR, A_CAMBIAR):
            return "No coincide", "Ese código sí existe en Magnus: puede no ser naranja."
        return "A confirmar", "No está en Magnus; Ingeniería decide si es un artículo a codificar."
    return "", ""


def _accion_final(fila_cat, res):
    """Si quien revisó dejó el código corregido y existe, la tarea es escribirlo en la lista (no quitar el color)."""
    if fila_cat in ("espacios", "poner") and res["accion"] == A_QUITAR:
        return A_PONER
    return res["accion"]


def _clave_alta(f):
    return ma.formato(f["codigo"]) or ma.solo_alfanum(f["detalle"])[:60]


def analizar(filas, ix, parcial=False):
    """Clasifica todas las filas. Devuelve {"filas": [...], "altas": [...]} (altas sin repetir)."""
    out, altas = [], {}
    for f in filas:
        res = clasificar(f, ix, parcial)
        cat = categoria_obs(f.get("obs", ""))
        accion = _accion_final(cat, res)
        veredicto, det_v = verificar_anotacion(f, res, cat, ix)
        item = dict(f, accion=accion, area=AREA.get(res["accion"], ""), nivel=res["nivel"], nivel_texto=NIVEL_TEXTO[res["nivel"]], codigo_a_usar=res["codigo_a_usar"],
                    motivo=res["motivo"], magnus=res["magnus"], avisos=res["avisos"], cat_obs=cat, veredicto=veredicto, detalle_veredicto=det_v)
        out.append(item)
        if res["accion"] in (A_ALTA, A_NOVISTO):
            k = _clave_alta(f)
            a = altas.setdefault(k, {"codigo": f["codigo"].strip(), "detalle": f["detalle"], "cantidad": 0.0, "productos": [], "archivos": set(), "filas": 0, "obs": set()})
            a["filas"] += 1
            try:
                a["cantidad"] += float(str(f.get("cantidad") or "0").replace(",", "."))
            except ValueError:
                pass
            a["productos"].append(f["producto"])
            if f.get("obs"):
                a["obs"].add(f["obs"][:60])
            if len(f["detalle"]) > len(a["detalle"]):
                a["detalle"] = f["detalle"]
            if not a["codigo"] and f["codigo"].strip():
                a["codigo"] = f["codigo"].strip()
    lista_altas = []
    for k, a in altas.items():
        vec = ix._parecidos(a["detalle"], 0.35, tope=3, codigo=a["codigo"]) if a["detalle"] else []
        lineas = Counter(ix.fichas[c].get("linea", "") for c, _, _ in vec if ix.fichas[c].get("linea"))
        sug = lineas.most_common(1)[0][0] if lineas else ""
        lista_altas.append({"codigo": a["codigo"], "detalle": a["detalle"], "cantidad": a["cantidad"], "en_listas": a["filas"], "productos": sorted(set(a["productos"])),
                            "linea_sugerida": sug, "casi": [dict(_ficha_corta(ix.fichas[c])) for c in ix.casi(a["codigo"])[:4]] if a["codigo"] else [], "parecidos": [dict(_ficha_corta(ix.fichas[c]), puntaje=p, mismos_valores=(cov is None or cov >= 0.75)) for c, p, cov in vec]})
    lista_altas.sort(key=lambda a: (-a["en_listas"], a["detalle"].lower()))
    return {"filas": out, "altas": lista_altas}


# --------------------------------------------------------------------------------------------------------------------- Excel
def _hoja(wb, nombre, cab, datos, anchos=None, titulo=None):
    h = wb.create_sheet(nombre[:31])
    h.append(cab)
    for c in h[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F3A5F")
        c.alignment = Alignment(vertical="center", wrap_text=True)
    n = 0
    for d in datos:
        h.append(list(d))
        n += 1
    for i in range(1, len(cab) + 1):
        h.column_dimensions[get_column_letter(i)].width = (anchos[i - 1] if anchos and i <= len(anchos) else 22)
    h.freeze_panes = "A2"
    if n:
        h.auto_filter.ref = f"A1:{get_column_letter(len(cab))}{n + 1}"
    return h


def _m(res, k):
    return res["magnus"][0][k] if res["magnus"] else ""


def _excel(r):
    wb = Workbook()
    ws = wb.active
    ws.title = "Resumen"
    t = r["totales"]
    filas = [("Cruce de amarillos con Magnus", ""), ("Generado", time.strftime("%d/%m/%Y %H:%M")), ("Filas amarillas", f"{t['filas']} ({r['origen']})"), ("", "")]
    filas += [("Qué hacer", "Filas")] + [(a, t["por_accion"].get(a, 0)) for a in ACCIONES] + [("", "")]
    filas += [("Artículos distintos para dar de alta", t["altas"]), ("", "")]
    if r["verificacion"]:
        v = r["verificacion"]
        filas += [("Anotaciones de quien revisó la lista", v["con_anotacion"]), ("   coinciden con Magnus", v["coincide"]), ("   coinciden a medias", v["a_medias"]),
                  ("   NO coinciden con Magnus", v["no_coincide"]), ("   a confirmar", v["a_confirmar"]), ("", "")]
    fi = r["fuente"]
    filas += [("Fuente de los artículos", fi.get("fuente", "")), ("Cobertura", "completa" if fi.get("cobertura") == "completa" else "PARCIAL (la API no ve todo Magnus)"),
              ("Artículos en Magnus", r["articulos_magnus"]), ("Guardado", fi.get("guardado", ""))]
    for a in fi.get("archivos", []):
        filas.append((f"   {a['tipo']}", f"{a['nombre']} · {a['articulos']} artículos · {a['fecha']}"))
    filas.append(("", ""))
    for a in r["avisos"]:
        filas.append(("Aviso", a))
    for f in filas:
        ws.append(list(f))
    ws["A1"].font = Font(bold=True, size=13)
    ws.column_dimensions["A"].width = 46
    ws.column_dimensions["B"].width = 90
    for c in ws["A"]:
        if c.value in ("Qué hacer",):
            c.font = Font(bold=True)

    filas_ = r["_filas"]
    cab = ["Qué hacer", "Quién", "Código en la lista", "Código a usar (Magnus)", "Detalle en la lista", "Cantidad", "Producto", "Familia", "Fila", "Cómo se encontró", "Motivo",
           "Artículo en Magnus", "Línea", "Costo compra", "Costo venta", "Existencia", "Avisos", "Lo que anotó quien revisó", "¿Coincide con Magnus?", "Detalle de la comparación", "Archivo", "Archivo (ruta completa)"]
    anch = [34, 22, 24, 24, 50, 10, 30, 22, 7, 34, 60, 50, 24, 13, 13, 11, 40, 36, 18, 60, 40, 80]

    def reg(x):
        return [x["accion"], x["area"], x["codigo"], x["codigo_a_usar"], x["detalle"], x["cantidad"], x["producto"], x["familia"], x["fila"], x["nivel_texto"], x["motivo"],
                _m(x, "detalle"), _m(x, "linea"), _m(x, "costo_compra"), _m(x, "costo_venta"), _m(x, "existencia"), "; ".join(x["avisos"]), x["obs"], x["veredicto"],
                x["detalle_veredicto"], x["archivo"], x["ruta"]]
    _hoja(wb, "Todas las filas", cab, [reg(x) for x in filas_], anch)
    for nombre, acc in (("Quitar amarillo", (A_QUITAR,)), ("Código en la lista", (A_PONER, A_CAMBIAR)), ("A confirmar", (A_CONFIRMAR, A_NOVISTO)), ("Ingeniería", (A_ING,))):
        sub = [x for x in filas_ if x["accion"] in acc]
        if nombre == "Código en la lista":
            _hoja(wb, nombre, ["Qué hacer", "Producto", "Fila", "Código que hay en la lista", "Código que tiene que quedar", "Archivo (ruta completa)", "Motivo"],
                  [[x["accion"], x["producto"], x["fila"], x["codigo"], x["codigo_a_usar"], x["ruta"], x["motivo"]] for x in sub], [34, 34, 7, 26, 28, 80, 60])
        elif nombre == "A confirmar":
            filas_c = []
            for x in sub:
                for m in (x["magnus"] or [{}])[:3]:
                    filas_c.append([x["accion"], x["producto"], x["fila"], x["codigo"], x["detalle"], x["motivo"], m.get("codigo", ""), m.get("detalle", ""), m.get("linea", ""), x["ruta"]])
            _hoja(wb, nombre, ["Qué hacer", "Producto", "Fila", "Código en la lista", "Detalle en la lista", "Por qué", "Posible artículo (código)", "Posible artículo (descripción)", "Línea", "Archivo (ruta completa)"],
                  filas_c, [34, 30, 7, 24, 46, 60, 24, 50, 24, 80])
        else:
            _hoja(wb, nombre, ["Producto", "Fila", "Código", "Detalle", "Cantidad", "Motivo", "Archivo (ruta completa)"],
                  [[x["producto"], x["fila"], x["codigo"], x["detalle"], x["cantidad"], x["motivo"], x["ruta"]] for x in sub], [34, 7, 24, 60, 10, 60, 80])
    altas = r["_altas"]
    h = _hoja(wb, "Dar de alta", ["Código de la lista", "Descripción", "Cantidad total", "En cuántas listas", "Productos que lo usan", "Línea sugerida (por parecidos)",
                                  "Artículos cercanos que ya están en Magnus (ojo con los valores)", "Códigos casi iguales en Magnus (¿error de tipeo?)", "Código definitivo en Magnus (completar)", "Hecho"],
              [[a["codigo"], a["detalle"], a["cantidad"] or "", a["en_listas"], ", ".join(a["productos"][:12]) + (" …" if len(a["productos"]) > 12 else ""), a["linea_sugerida"],
                " | ".join(f"{p['codigo']} – {p['detalle'][:50]} ({p['puntaje']:.0%}{'' if p['mismos_valores'] else ', valores distintos'})" for p in a["parecidos"]),
                " | ".join(f"{p['codigo']} – {p['detalle'][:40]}" for p in a["casi"]), "", ""] for a in altas], [24, 60, 10, 10, 50, 28, 80, 50, 28, 8])
    for fila in h.iter_rows(min_row=2):
        fila[8].fill = PatternFill("solid", fgColor="FFF2CC")
        fila[9].fill = PatternFill("solid", fgColor="FFF2CC")
        for c in fila:
            c.alignment = Alignment(vertical="top", wrap_text=True)
    if r["verificacion"]:
        sub = [x for x in filas_ if x["cat_obs"]]
        _hoja(wb, "Verificación de anotaciones", ["¿Coincide?", "Lo que anotó", "Código", "Detalle", "Producto", "Fila", "Qué dice Magnus", "Qué hacer"],
              [[x["veredicto"], x["obs"], x["codigo"], x["detalle"], x["producto"], x["fila"], x["detalle_veredicto"], x["accion"]] for x in sorted(sub, key=lambda x: (x["veredicto"] == "Coincide", x["producto"]))],
              [18, 40, 24, 50, 30, 7, 70, 36])
    cal = r["_calidad"]
    if cal:
        _hoja(wb, "Magnus - duplicados", ["Código A", "Descripción A", "Código B", "Descripción B", "Parecido"],
              [[d["codigo_a"], d["detalle_a"], d["codigo_b"], d["detalle_b"], d["parecido"]] for d in cal["duplicados"]], [26, 55, 26, 55, 10])
        _hoja(wb, "Magnus - códigos raros", ["Código (con sus espacios)", "Descripción"], [[repr(d["codigo"]), d["detalle"]] for d in cal["espacios_extremos"]], [30, 70])
        _hoja(wb, "Magnus - stock sin costo", ["Código", "Descripción", "Existencia"], [[d["codigo"], d["detalle"], d["existencia"]] for d in cal["stock_sin_costo"]], [26, 70, 12])
        _hoja(wb, "Magnus - venta distinta", ["Código", "Descripción", "Costo compra", "Costo venta", "Veces"],
              [[d["codigo"], d["detalle"], d["compra"], d["venta"], d.get("veces", "")] for d in cal["venta_menor_compra"] + cal["diferencia_grande"]], [26, 70, 14, 14, 8])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------------------------------------------------------ punto de entrada
def cruce(user, params):
    """API: params = {"fuente": exportaciones|guardado|api, "exportaciones": [{name, base64}...], "lista": {name, base64} | None, "familia": ""}."""
    require(user, "magnus")
    if not isinstance(params, dict):
        raise CruceAmarillosError("Faltan los datos.")
    fichas, info = _fuente(params)
    parcial = info.get("cobertura") == "parcial"
    ix = ma.Indice(fichas)
    if params.get("lista"):
        filas, meta = filas_desde_planilla(params["lista"])
    else:
        filas, meta = filas_desde_portal(user, str(params.get("familia") or "")[:60])
    if not filas:
        raise CruceAmarillosError("No hay filas amarillas para cruzar.")
    a = analizar(filas, ix, parcial)
    rows, altas = a["filas"], a["altas"]
    por_accion = Counter(x["accion"] for x in rows)
    con_anot = [x for x in rows if x["cat_obs"]]
    v = Counter(x["veredicto"] for x in con_anot)
    verificacion = {"con_anotacion": len(con_anot), "coincide": v["Coincide"], "a_medias": v["Coincide a medias"], "no_coincide": v["No coincide"], "a_confirmar": v["A confirmar"]} if con_anot else None
    avisos = list(info.get("avisos", []))
    if meta.get("incompleto"):
        avisos.append("El último recorrido de Z: quedó incompleto: faltan carpetas.")
    if meta.get("datos_de"):
        avisos.append(f"Las filas amarillas son del recorrido de {meta['datos_de']}: si alguien corrigió una lista después, no se ve hasta el próximo recorrido.")
    if not parcial and len(info.get("archivos", [])) < 4:
        avisos.append("Subiste menos de 4 exportaciones. Solo cuentan los artículos de las que subiste: si falta la de productos o la de insumos, códigos que sí existen figurarán como «Dar de alta».")
    cal = ix.calidad() if not parcial else None
    r = {"origen": meta["origen"], "fuente": {k: info.get(k) for k in ("fuente", "cobertura", "guardado", "archivos")}, "articulos_magnus": len(ix),
         "totales": {"filas": len(rows), "por_accion": dict(por_accion), "altas": len(altas)}, "verificacion": verificacion, "avisos": avisos}
    r["filas"] = [{k: x[k] for k in ("accion", "area", "codigo", "codigo_a_usar", "detalle", "producto", "fila", "nivel_texto", "motivo", "avisos", "obs", "veredicto", "detalle_veredicto")}
                  | {"magnus": x["magnus"][:3]} for x in rows[:MAX_DETALLE]]
    r["altas"] = altas[:MAX_DETALLE]
    r["recortado"] = len(rows) > MAX_DETALLE or len(altas) > MAX_DETALLE
    r["calidad"] = {k: len(v_) for k, v_ in cal.items()} if cal else None
    r["_filas"], r["_altas"], r["_calidad"] = rows, altas, cal
    xls = _excel(r)
    for k in ("_filas", "_altas", "_calidad"):
        r.pop(k)
    r["informe"] = {"name": "cruce_amarillos_magnus.xlsx", "base64": base64.b64encode(xls).decode("ascii")}
    return r


def estado(user):
    require(user, "magnus")
    return estado_fuentes() | {"lista_del_portal": exportar_listas.habilitada()}
