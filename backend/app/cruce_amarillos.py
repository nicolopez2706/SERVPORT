"""Cruce de los AMARILLOS de las listas de materiales contra Magnus. SOLO LECTURA: no abre ni cambia ninguna planilla ni escribe en Magnus.

Una fila amarilla es un insumo ya definido que Abastecimiento tiene que tener codificado en Magnus. Para cada una, este módulo mira en Magnus (con las
exportaciones «Inventario de artículos valorizado», compra y venta juntas) y dice qué hay que hacer:

  Quitar el amarillo                      el código ya existe en Magnus tal cual: solo hay que sacar el color de la lista
  Cambiar el código en la lista           existe con otra escritura (espacios, guiones, mayúsculas, ceros): usar el código de Magnus (se muestra qué cambia)
  Confirmar si ya existe                  hay un artículo parecido en Magnus (o el código figura en su descripción): va al MISMO recuadro que «Dar de alta», marcado «A confirmar», con el código de Magnus que podría ser
  Dar de alta en Magnus                   no está: hay que codificarlo (una ficha por artículo, sin repetir los que están en varias listas; con el parecido más cercano)
  Derivar a Ingeniería                    SOLO si la fila está pintada de naranja en la lista original (no se decide por cómo se ve el código)
  Confirmar con la exportación            solo con la API: no figura, pero la API no ve todo Magnus, así que no se lo puede declarar inexistente

La decisión sale únicamente del COLOR de la fila (que se vuelve a comprobar abriendo la lista original, en solo lectura) y de lo que hay en Magnus.
Las anotaciones de una persona (columna «Observacion»), si vienen, NO cambian nada: solo se comparan contra Magnus en un recuadro aparte.
Cada recuadro de resultados se puede bajar a su propio Excel. La fuente de los artículos es intercambiable (exportaciones hoy, API de Magnus cuando
devuelva todos los artículos)."""
import base64
import difflib
import io
import json
import os
import re
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import cruce_ejecutar, cruce_magnus, exportar_listas, magnus_articulos as ma, zstats
from .config import settings
from .permissions import require

MAX_DETALLE = 500
MAX_EXPORTACIONES = 8

A_QUITAR = "Quitar el amarillo (ya está en Magnus)"
A_CAMBIAR = "Cambiar el código en la lista"
A_CONFIRMAR = "Confirmar si ya existe"
A_ALTA = "Dar de alta en Magnus"
A_ING = "Derivar a Ingeniería"
A_NOVISTO = "Confirmar con la exportación (la API no lo ve)"
ACCIONES = [A_QUITAR, A_CAMBIAR, A_CONFIRMAR, A_ALTA, A_ING, A_NOVISTO]
# lo que dice cada tarjeta del resumen según se crucen filas amarillas o una lista de códigos cualquiera, a qué recuadro lleva y con qué ícono
ETIQUETA = {"amarillos": {a: a for a in ACCIONES},
            "codigos": {A_QUITAR: "Ya están en Magnus (nada que hacer)", A_CAMBIAR: "Corregir el código en tu lista", A_CONFIRMAR: "Confirmar si ya existe",
                        A_ALTA: "No están en Magnus (dar de alta)", A_ING: "Derivar a Ingeniería", A_NOVISTO: "Confirmar con la exportación (la API no lo ve)"}}
CAJA = {A_QUITAR: "quitar", A_CAMBIAR: "corregir", A_CONFIRMAR: "altas", A_ALTA: "altas", A_ING: "ingenieria", A_NOVISTO: "altas"}
ICONO = {A_QUITAR: ("check-circle", "t-gr"), A_CAMBIAR: ("swap", "t-in"), A_CONFIRMAR: ("search", "t-am"), A_ALTA: ("tag", "t-or"), A_ING: ("users", "t-tl"), A_NOVISTO: ("alert", "t-am")}
AREA = {A_QUITAR: "Quien mantiene la lista", A_CAMBIAR: "Quien mantiene la lista", A_CONFIRMAR: "Abastecimiento",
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
           "carpeta": ("carpeta del producto (ruta completa)",), "ruta": ("archivo (ruta completa)",), "color": ("color",)}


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
                        "cantidad": x[4], "archivo": r.get("arch", ""), "carpeta": r.get("carp", ""), "ruta": r.get("ruta", ""), "color": "amarillo"})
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
                    "cantidad": g("cantidad"), "archivo": g("archivo"), "carpeta": g("carpeta"), "ruta": g("ruta"),
                    "color": "naranja" if "naranja" in ma._n(g("color")) else "amarillo"})
    if not out:
        raise CruceAmarillosError(f"«{nombre}» no tiene filas.")
    return out, {"origen": f"planilla «{nombre}»", "datos_de": "", "incompleto": False}


def filas_desde_codigos(adj, cols=None):
    """Una lista de códigos cualquiera (una columna alcanza; con o sin encabezado; con descripción si la trae). Reemplaza al viejo «Cruce con Magnus (prueba)»."""
    cols = cols or {}
    filas, nombre = cruce_magnus._leer_filas(adj, "la lista de códigos")
    ini, ic, idd = None, None, None
    for i, f in enumerate(filas[:15]):
        j = next((k for k, c in enumerate(f) if cruce_magnus._H_COD.match(str(c))), None)
        if j is not None:
            ini, ic = i, j
            idd = next((k for k, c in enumerate(f) if cruce_magnus._H_DESC.match(str(c))), None)
            break
    if ini is None and (cols.get("codigo") or cols.get("detalle")):
        ini = 0                                                     # si la persona indica las columnas, la primera fila es el encabezado
    if ini is not None:
        cab = filas[ini]
        pc, pd = cruce_magnus._col(cab, cols.get("codigo")), cruce_magnus._col(cab, cols.get("detalle"))
    else:
        pc, pd = cruce_magnus._col([], cols.get("codigo")), cruce_magnus._col([], cols.get("detalle"))
    ic = pc if pc is not None else (ic if ic is not None else 0)
    idd = pd if pd is not None else idd
    out = []
    for i, f in enumerate(filas[(ini + 1 if ini is not None else 0):], start=(ini + 2 if ini is not None else 1)):
        def g(j):
            return str(f[j]).strip().lstrip("'") if j is not None and j < len(f) and f[j] is not None else ""
        cod, det = g(ic), g(idd)
        if not (cod or det):
            continue
        out.append({"obs": "", "familia": "", "producto": nombre, "fila": i, "codigo": cod, "detalle": det, "cantidad": "", "archivo": nombre, "carpeta": "", "ruta": "", "color": ""})
    if not out:
        raise CruceAmarillosError(f"«{nombre}» no tiene códigos. Alcanza con una columna de códigos (con o sin encabezado); si no es la primera, indicá su letra en «Columnas a mano».")
    return out, {"origen": f"lista de códigos «{nombre}»", "datos_de": "", "incompleto": False, "modo": "codigos"}


# ------------------------------------------------------------------------------------------------------------------ color real de la fila
def _dentro_de_docs(ruta):
    """Solo se abren listas que están dentro de la carpeta de documentos del portal (nunca un archivo cualquiera de la PC)."""
    try:
        raiz = os.path.normcase(os.path.realpath(str(settings.docs_root)))
        p = os.path.normcase(os.path.realpath(str(ruta)))
        return p == raiz or p.startswith(raiz.rstrip("\\/") + os.sep)
    except OSError:
        return False


def _leer_lista(ruta):
    """Filas de la lista original con el relleno de cada celda, o None si no se puede abrir. Solo lectura."""
    from . import bom_colores as bc
    p = Path(ruta)
    try:
        if not _dentro_de_docs(p) or not p.is_file():
            return None
        ext = p.suffix.lower()
        if ext in (".xlsx", ".xlsm"):
            return bc._leer_xlsx(p)[1]
        if ext == ".xls":
            return bc._leer_xls(p)[1]
        if ext == ".ods":
            return bc._leer_ods(p)[1]
    except Exception:
        return None
    return None


def _leer_listas_en_paralelo(rutas, presupuesto):
    """{ruta: filas | None | _SIN_TIEMPO}. Las listas están en Z: (red/VPN): el tiempo se va esperando, así que se leen varias a la vez (Z_HILOS, por defecto 8)."""
    from concurrent.futures import ThreadPoolExecutor, wait
    from . import ldm
    cache = {}
    if not rutas:
        return cache
    ex = ThreadPoolExecutor(max_workers=max(1, min(ldm._hilos(), len(rutas))), thread_name_prefix="cruce-color")
    futs = {ex.submit(_leer_lista, r): r for r in rutas}
    hechos, _ = wait(list(futs), timeout=presupuesto)
    for f, r in futs.items():
        if f in hechos:
            try:
                cache[r] = f.result()
            except Exception:
                cache[r] = None
        else:
            cache[r] = _SIN_TIEMPO
    ex.shutdown(wait=False, cancel_futures=True)
    return cache


_SIN_TIEMPO = object()


def comprobar_colores(filas, presupuesto=120):
    """Abre cada lista original (solo lectura) y mira de qué color está pintada CADA fila: completa x['color_real'] (amarillo / naranja / blanco / otro, o vacío si no se
    pudo comprobar). La fila toma el color más grave de sus celdas, igual que el recorrido del portal. Las listas se leen en paralelo. Devuelve el resumen."""
    from . import bom_colores as bc
    res = Counter()
    cache = _leer_listas_en_paralelo(list(dict.fromkeys(x.get("ruta") for x in filas if x.get("ruta"))), presupuesto)
    for x in filas:
        x["color_real"], x["color_celdas"] = "", ""
        try:
            n = int(float(str(x.get("fila"))))
        except (TypeError, ValueError):
            res["sin número de fila"] += 1
            continue
        ruta = x.get("ruta")
        if not ruta:
            res["sin ruta de la lista"] += 1
            continue
        datos = cache.get(ruta)
        if datos is _SIN_TIEMPO:
            res["sin tiempo"] += 1
            continue
        if datos is None:
            try:
                existe = Path(ruta).is_file()
            except OSError:
                existe = False
            res["lista que ya no está en esa ruta" if not existe else "lista que no se pudo abrir"] += 1
            continue
        if not 1 <= n <= len(datos):
            x["aviso_color"] = "La lista original ya no tiene esa fila."
            res["la fila ya no existe"] += 1
            continue
        celdas = [(t, c) for t, c in datos[n - 1] if t not in (None, "")]
        texto = ma.solo_alfanum(" ".join(str(t) for t, _ in celdas))
        cod, det = ma.solo_alfanum(x.get("codigo", "")), ma.solo_alfanum(x.get("detalle", ""))[:20]
        if (cod and cod not in texto) and (not det or det not in texto):
            x["aviso_color"] = "Esa fila cambió en la lista original: no se pudo comprobar su color."
            res["la fila cambió"] += 1
            continue
        if _es_referencia(x.get("codigo", ""), x.get("detalle", "")):
            _releer_fila(x, datos[n - 1], datos)
        clases = [bc.hex_a_clase(c) for _, c in celdas]
        peor = max(clases, key=lambda c: bc.SEVERIDAD[c]) if clases else ""
        x["color_real"] = peor
        x["color_celdas"] = ", ".join(sorted({c or "sin relleno" for _, c in celdas}))
        res[peor or "sin celdas"] += 1
    return dict(res)


# ------------------------------------------------------------------------------------------------------------------ clasificación
def categoria_obs(obs):
    """Lo que anotó una persona -> categoría. None si no hay anotación o no se entiende. Solo sirve para el recuadro de comparación: no decide nada."""
    t = ma._n(obs)
    if not t:
        return None
    if "naranja" in t:
        return "naranja"
    if "espacios" in t:
        return "espacios"
    if "poner en la lista" in t:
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


def _aviso_sin_definir(detalle):
    """Solo un AVISO (nunca cambia la acción ni va a «Revisar el color»): la descripción dice que el artículo todavía no está definido."""
    if _A_DEFINIR.search(detalle or ""):
        return "La descripción dice que falta definir algo (valores, modelo…): definirlo antes de dar de alta el código."
    return ""


def _es_referencia(codigo, detalle):
    """True si el «código» leído es en realidad la referencia del circuito (K5, Q1, F1…): el código y la descripción leídos son lo mismo."""
    c = ma.solo_alfanum(codigo)
    return bool(c) and c == ma.solo_alfanum(detalle)


_LECTURA = ("Esta fila no tiene código en la columna «Código Magnus» (lo leído «{ref}» es la referencia del circuito, no un código): "
            "va a codificar. Se usó la descripción de la fila.")


def _columnas_estrictas(datos):
    """(fila del encabezado, columna del código, del detalle y de la referencia) de una lista. El código SOLO sale de «Código Magnus» (o de una columna llamada exactamente
    «Código»): nunca de «Referencia». None en lo que no se encuentre."""
    from . import bom_colores as bc
    for i, f in enumerate(datos[:60]):
        if not bc._es_encabezado([t for t, _ in f if t]):
            continue
        h = [ma._n(t) for t, _ in f]
        cod = next((j for j, t in enumerate(h) if "codigo magnus" in t), None)
        if cod is None:
            cod = next((j for j, t in enumerate(h) if t in ("codigo", "cod", "cod.", "cod. articulo", "codigo articulo")), None)
        det = next((j for j, t in enumerate(h) if t.startswith(("detalle", "descripcion", "insumo"))), None)
        ref = next((j for j, t in enumerate(h) if t.startswith("referencia")), None)
        return i, cod, det, ref
    return None


def _releer_fila(x, fila_celdas, datos):
    """La fila quedó con «código» = «descripción» (era la referencia): se vuelve a leer de la lista original con las columnas del encabezado.
    El código sale solo de «Código Magnus»; si está vacío, la fila no tiene código."""
    ref = x.get("codigo", "")
    col = _columnas_estrictas(datos)
    g = lambda k: str(fila_celdas[k][0]).strip() if k is not None and k < len(fila_celdas) and fila_celdas[k][0] not in (None, "") else ""
    codigo = g(col[1]) if col else ""
    if ma.solo_alfanum(codigo) == ma.solo_alfanum(ref) or ma.solo_alfanum(codigo) == ma.solo_alfanum(g(col[3]) if col else ""):
        codigo = ""
    detalle = g(col[2]) if col else ""
    if not detalle or ma.solo_alfanum(detalle) == ma.solo_alfanum(ref):
        otros = [str(t).strip() for t, _ in fila_celdas if t not in (None, "") and ma.solo_alfanum(str(t)) != ma.solo_alfanum(ref) and not re.fullmatch(r"[\d.,\s]+", str(t).strip())]
        detalle = max(otros, key=len) if otros else ""
    x["referencia"], x["codigo"], x["detalle"] = ref, codigo, detalle
    x["aviso_lectura"] = _LECTURA.format(ref=ref) if not codigo else ""


def clasificar(fila, ix, parcial=False, modo="amarillos"):
    """Una fila de la lista -> dict con la acción y todo lo que la respalda. Decide solo por el color de la fila y por lo que hay en Magnus."""
    cod, det = fila["codigo"], fila["detalle"]
    r = {"accion": None, "nivel": "none", "codigo_a_usar": "", "propuesto": "", "magnus": [], "avisos": [], "motivo": "", "aviso_color": fila.get("aviso_color", ""),
         "dif": "", "aviso_alta": ""}
    real = fila.get("color_real") or ""
    if fila.get("color") == "naranja" or real == "naranja":
        r.update(accion=A_ING, motivo="En la lista la fila está pintada de naranja: es trabajo de Ingeniería (no se busca en Magnus).")
        return r
    if real == "blanco":
        r["aviso_color"] = (r["aviso_color"] + " " if r["aviso_color"] else "") + "En la lista original esa fila ya está en blanco (ya no es amarilla)."
    elif real == "otro":
        r["aviso_color"] = (r["aviso_color"] + " " if r["aviso_color"] else "") + "En la lista original esa fila tiene un color que no es amarillo ni naranja."
    r["aviso_alta"] = " ".join(a for a in (fila.get("aviso_lectura", ""), _aviso_sin_definir(det) if modo == "amarillos" else "") if a)
    b = ix.buscar(cod, det)
    r["nivel"] = b["nivel"]
    fichas = [ix.fichas[c] for c in b["codigos"]]
    r["magnus"] = [_ficha_corta(f) for f in fichas]
    if b["nivel"] == "exacto":
        r.update(accion=A_QUITAR, codigo_a_usar=fichas[0]["codigo"].strip(), motivo="El código existe en Magnus tal cual está en la lista.")
        r["avisos"] = _avisos_ficha(fichas[0])
    elif b["nivel"] in ("recortado", "formato", "ceros"):
        if len(fichas) == 1:
            dif, sa, sb = ma.diferencia(cod, fichas[0]["codigo"])
            r.update(accion=A_CAMBIAR, codigo_a_usar=fichas[0]["codigo"].strip(), dif=dif, dif_lista=sa, dif_magnus=sb,
                     motivo=f"{NIVEL_TEXTO[b['nivel']]}: en Magnus se escribe «{fichas[0]['codigo'].strip()}».")
            r["avisos"] = _avisos_ficha(fichas[0])
        else:
            r.update(accion=A_CONFIRMAR, propuesto=fichas[0]["codigo"].strip(), motivo=f"{NIVEL_TEXTO[b['nivel']]} en {len(fichas)} artículos de Magnus: hay que elegir cuál es.")
    elif b["nivel"] == "en_detalle":
        r.update(accion=A_CONFIRMAR, propuesto=fichas[0]["codigo"].strip(),
                 motivo="El código de la lista figura dentro de la descripción de " + ("este artículo" if len(fichas) == 1 else f"{len(fichas)} artículos") + " de Magnus (suele ser el código del fabricante).")
    elif b["nivel"] == "parecido":
        r.update(accion=A_CONFIRMAR, propuesto=fichas[0]["codigo"].strip(), motivo=f"Hay {len(fichas)} artículo(s) con una descripción parecida (parecido {b['puntaje']:.0%}): puede ser el mismo con otro código.")
    else:
        if parcial:
            r.update(accion=A_NOVISTO, motivo="No figura en lo que devuelve la API, que no ve todo Magnus.")
        else:
            r.update(accion=A_ALTA, motivo="No está en Magnus ni por código ni por descripción." + ("" if cod.strip() else " La lista no trae código."))
    r["puntaje"] = b["puntaje"]
    return r


def verificar_anotacion(fila, res, cat, ix):
    """Compara lo que anotó una persona con lo que dice Magnus y con el color real de la fila. Devuelve (veredicto, detalle). No cambia ninguna acción."""
    if not cat:
        return "", ""
    a, n = res["accion"], res["nivel"]
    real = fila.get("color_real") or ""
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
            return "Coincide", "En la lista la fila está pintada de naranja."
        if real == "amarillo":
            return "No coincide", "En la lista la fila está pintada de AMARILLO, no de naranja: se cruzó como amarilla."
        if a in (A_QUITAR, A_CAMBIAR):
            return "No coincide", "Ese código sí existe en Magnus: puede no ser naranja."
        return "A confirmar", "No se pudo comprobar el color de la fila en la lista original."
    return "", ""


def _clave_alta(f):
    return ma.formato(f["codigo"]) or ma.solo_alfanum(f["detalle"])[:60]


def _propuesto_alta(ix, a, vec):
    """El artículo de Magnus más parecido a uno que no está: primero uno con los mismos valores; si no, uno casi igual (un carácter de diferencia); si no, el más cercano."""
    for c, p, cov in vec:
        if cov is None or cov >= 0.75:
            return {"codigo": ix.fichas[c]["codigo"].strip(), "detalle": ix.fichas[c].get("detalle", ""), "como": f"Descripción parecida ({p:.0%}), mismos valores"}
    casi = ix.casi(a["codigo"]) if a["codigo"] else []
    if casi:
        f = ix.fichas[casi[0]]
        return {"codigo": f["codigo"].strip(), "detalle": f.get("detalle", ""), "como": "Casi igual: " + ma.diferencia(a["codigo"], f["codigo"])[0]}
    if vec:
        c, p, cov = vec[0]
        return {"codigo": ix.fichas[c]["codigo"].strip(), "detalle": ix.fichas[c].get("detalle", ""), "como": f"Se parece ({p:.0%}) pero con valores distintos: probablemente NO es el mismo"}
    return None


def analizar(filas, ix, parcial=False, modo="amarillos"):
    """Clasifica todas las filas. Devuelve {"filas": [...], "altas": [...]} (altas sin repetir)."""
    out, altas = [], {}
    for f in filas:
        if modo == "amarillos" and _es_referencia(f.get("codigo", ""), f.get("detalle", "")):
            # no se pudo releer la lista original: el «código» es la referencia del circuito, no un código. Se trata como fila SIN código.
            f = dict(f, referencia=f["codigo"], codigo="", aviso_lectura=_LECTURA.format(ref=f["codigo"]) + " (No se pudo abrir la lista para leer su descripción completa.)")
        res = clasificar(f, ix, parcial, modo)
        cat = categoria_obs(f.get("obs", ""))
        veredicto, det_v = verificar_anotacion(f, res, cat, ix)
        item = dict(f, accion=res["accion"], area=AREA.get(res["accion"], ""), nivel=res["nivel"], nivel_texto=NIVEL_TEXTO[res["nivel"]], codigo_a_usar=res["codigo_a_usar"],
                    propuesto=res["propuesto"], dif=res["dif"], dif_lista=res.get("dif_lista"), dif_magnus=res.get("dif_magnus"), aviso_color=res["aviso_color"],
                    motivo=res["motivo"], magnus=res["magnus"], avisos=res["avisos"], cat_obs=cat, veredicto=veredicto, detalle_veredicto=det_v,
                    aviso_alta=res["aviso_alta"])
        out.append(item)
        if res["accion"] in (A_ALTA, A_NOVISTO, A_CONFIRMAR):
            k = _clave_alta(f)
            a = altas.setdefault(k, {"codigo": f["codigo"].strip(), "detalle": f["detalle"], "cantidad": 0.0, "productos": [], "filas": 0, "avisos": set(), "rutas": [], "confirma": None,
                                     "origen": []})
            a["origen"].append(f)                       # cada fila de cada lista donde está: para escribirle el código de Magnus con el botón del recuadro
            if res["accion"] == A_CONFIRMAR and not a["confirma"]:
                a["confirma"] = {"codigo": res["propuesto"], "detalle": res["magnus"][0]["detalle"] if res["magnus"] else "", "linea": res["magnus"][0]["linea"] if res["magnus"] else "",
                                 "como": res["motivo"] + (" Otros posibles: " + ", ".join(m["codigo"] for m in res["magnus"][1:3]) + "." if len(res["magnus"]) > 1 else "")}
            a["filas"] += 1
            try:
                a["cantidad"] += float(str(f.get("cantidad") or "0").replace(",", "."))
            except ValueError:
                pass
            a["productos"].append(f["producto"])
            if f.get("ruta") and f["ruta"] not in a["rutas"]:
                a["rutas"].append(f["ruta"])
            if res["aviso_alta"]:
                a["avisos"].add(res["aviso_alta"])
            if len(f["detalle"]) > len(a["detalle"]):
                a["detalle"] = f["detalle"]
            if not a["codigo"] and f["codigo"].strip():
                a["codigo"] = f["codigo"].strip()
    lista_altas = []
    for k, a in altas.items():
        vec = ix._parecidos(a["detalle"], 0.35, tope=3, codigo=a["codigo"]) if a["detalle"] else []
        lineas = Counter(ix.fichas[c].get("linea", "") for c, _, _ in vec if ix.fichas[c].get("linea"))
        sug = lineas.most_common(1)[0][0] if lineas else ""
        conf = a["confirma"]
        lista_altas.append({"a_confirmar": bool(conf), "codigo": a["codigo"], "detalle": a["detalle"], "cantidad": a["cantidad"], "en_listas": a["filas"], "productos": sorted(set(a["productos"])), "rutas": a["rutas"],
                            "linea_sugerida": (conf["linea"] if conf and conf["linea"] else sug), "propuesto": conf if conf else _propuesto_alta(ix, a, vec), "aviso": " ".join(sorted(a["avisos"])),
                            "parecidos": [dict(_ficha_corta(ix.fichas[c]), puntaje=p, mismos_valores=(cov is None or cov >= 0.75)) for c, p, cov in vec],
                            "origen": a["origen"]})
    lista_altas.sort(key=lambda a: (not a["a_confirmar"], -a["en_listas"], a["detalle"].lower()))
    return {"filas": out, "altas": lista_altas}


# --------------------------------------------------------------------------------------------------------------------- recuadros y Excel
def _plano(v):
    """Una celda con segmentos [texto, marcado] pasa a texto plano (para el Excel)."""
    if isinstance(v, list):
        return "".join(t for t, _ in v)
    return v


def _m(res, k):
    return res["magnus"][0][k] if res["magnus"] else ""


VACIO = "∅ "          # una celda vacía no se deja en blanco: lleva este signo y la razón (en pantalla y en el Excel)
_NADA = "La fila de la lista no tiene código, solo descripción: se buscó por la descripción."
_SIN_PARECIDO = "Sin parecido en Magnus: es un alta nueva."
EXPLICA = {
    "Código en la lista": _NADA, "Código de la lista": _NADA, "Código": _NADA,
    "Detalle": "La fila de la lista no tiene descripción.", "Detalle en la lista": "La fila de la lista no tiene descripción.",
    "Descripción": "No tiene descripción cargada.", "Producto": "La fila no trae el nombre del producto.", "Fila": "La fila no trae el número de fila.",
    "Línea sugerida": "Sin parecido en Magnus para tomar la línea: elegirla a mano.",
    "Código parecido en Magnus": _SIN_PARECIDO, "Cómo se parece": _SIN_PARECIDO, "Descripción del parecido": _SIN_PARECIDO,
    "Código propuesto (Magnus)": "No hay ningún artículo de Magnus para proponer (con la API no se ve todo Magnus: confirmar con la exportación).",
    "Descripción en Magnus": "Magnus no tiene descripción cargada para ese artículo.", "Línea": "Ese artículo de Magnus no tiene línea cargada.",
    "Aviso": "Sin avisos.", "Aviso de Magnus": "Sin avisos de Magnus.", "Aviso de color": "Sin avisos: el color está como se esperaba.",
    "Avisos": "Sin avisos.", "Aviso de alta": "Sin avisos.", "Cantidad total": "Ninguna fila de la lista trae cantidad.", "Cantidad": "La fila de la lista no trae cantidad.",
    "Archivo (ruta completa)": "La planilla subida no trae la ruta del archivo (solo el recorrido del portal la conoce).",
    "Rutas de las listas": "La planilla subida no trae la ruta del archivo (solo el recorrido del portal la conoce).",
    "Lo que anotó": "Esa fila no tiene anotación en la planilla.", "Color en la lista": "No se pudo leer el color de esa fila en la lista original.",
    "¿Ya existe en Magnus?": "Sin dato.",
    "Productos que lo usan": "No se sabe en qué producto está.", "Qué diferencia hay": "No hay diferencia que explicar.",
    "Qué dice Magnus": "No hay nada para decir de Magnus.", "Por qué": "No hay motivo para mostrar.", "Existencia": "Magnus no informa existencia de ese artículo.",
    "Costo compra": "Magnus no tiene costo de compra cargado.", "Costo venta": "Magnus no tiene costo de venta cargado.",
    "Código a usar (Magnus)": "No corresponde: el código no existe en Magnus o hay que confirmarlo.", "Artículo en Magnus": "No hay ese artículo en Magnus.",
    "Cómo se encontró": "No se encontró nada en Magnus.", "Motivo": "Sin motivo.", "Quién": "Sin responsable asignado.", "Familia": "La fila no trae la familia.",
    "Archivo": "La planilla subida no trae el nombre del archivo.",
}
# razones que dependen del recuadro (pisan a las de arriba)
EXPLICA_T = {
    ("altas", "Descripción"): "La fila de la lista no tiene descripción.",
    ("sincosto", "Descripción"): "Magnus no tiene descripción cargada para ese artículo.",
    ("dup", "Descripción A"): "Magnus no tiene descripción cargada para ese artículo.", ("dup", "Descripción B"): "Magnus no tiene descripción cargada para ese artículo.",
    ("raros", "Descripción"): "Magnus no tiene descripción cargada para ese artículo.", ("ventamenor", "Descripción"): "Magnus no tiene descripción cargada para ese artículo.",
    ("sincosto", "Código"): "Magnus no tiene código.", ("ventamenor", "Código"): "Magnus no tiene código.",
}
_A_MANO = ("completar", "Hecho")       # columnas para llenar a mano: se dejan en blanco a propósito (el encabezado lo dice)
_INVISIBLES = {"\u00a0", "\t", "\u200b", "\u200c", "\u200d", "\ufeff"}


def marcar_espacios(c):
    """Texto con espacios sobrantes (al principio, al final o repetidos) o caracteres invisibles -> lista de segmentos [texto, marcado]. Los espacios quedan como
    espacios reales (la pantalla y el Excel los resaltan en fluor, sin dibujar puntos); solo lo que no se vería de otro modo (tabulación, ancho cero, control)
    se dibuja. Si no tiene nada raro, devuelve el mismo texto. Un espacio suelto en el medio es normal."""
    s = str(c)
    n = len(s)
    if not n:
        return c
    mk = [False] * n
    k = 0
    while k < n and s[k].isspace():
        mk[k] = True
        k += 1
    k = n - 1
    while k >= 0 and s[k].isspace():
        mk[k] = True
        k -= 1
    for m in re.finditer(r"[ \u00a0]{2,}", s):
        for j in range(m.start(), m.end()):
            mk[j] = True
    for j, ch in enumerate(s):
        if ch in _INVISIBLES or ord(ch) < 32 or ord(ch) == 127:
            mk[j] = True
    if not any(mk):
        return c
    segs = []
    for ch, m in zip(s, mk):
        t = ma.para_ver(ch)
        if segs and segs[-1][1] == m:
            segs[-1][0] += t
        else:
            segs.append([t, m])
    return segs


def _hay_marca(v):
    return isinstance(v, list) and any(m for _, m in v)


def _vacio(v):
    return v is None or (isinstance(v, str) and not v.strip())


def pulir(clave, cols, filas):
    """Última mano a cada recuadro: espacios raros resaltados en las columnas de código y, en cada celda vacía, la razón de por qué está vacía."""
    out = []
    for f in filas:
        g = []
        for c, v in zip(cols, f):
            if any(t in c for t in _A_MANO):
                g.append(v)
            elif _vacio(v):
                g.append(VACIO + EXPLICA_T.get((clave, c), EXPLICA.get(c, "Sin dato en el origen.")))
            elif c.startswith("Código") and isinstance(v, str):
                g.append(marcar_espacios(v))
            else:
                g.append(v)
        out.append(g)
    return out


_SOLO_AMARILLOS = {"Archivo (ruta completa)", "Rutas de las listas", "Producto", "Productos que lo usan", "En cuántas listas"}


def construir_tablas(rows, altas, cal, verificacion, modo="amarillos", ix=None):
    """Cada recuadro de la pantalla: {clave, titulo, ayuda, cols, filas, vacio, anchos, solo_excel}. De acá salen la pantalla y los Excel (uno por recuadro y el general)."""
    T = []

    def tabla(clave, titulo, ayuda, cols, filas, vacio, anchos, solo_excel=0, acciones=None):
        if modo == "codigos":                       # en una lista de códigos suelta no hay producto ni ruta de lista del portal: esas columnas no dicen nada
            quitar = {i for i, c in enumerate(cols) if c in _SOLO_AMARILLOS}
            if quitar:
                solo_excel -= sum(1 for i in quitar if i >= len(cols) - solo_excel)
                cols = [c for i, c in enumerate(cols) if i not in quitar]
                anchos = [w for i, w in enumerate(anchos) if i not in quitar]
                filas = [[v for i, v in enumerate(f) if i not in quitar] for f in filas]
        t = {"clave": clave, "titulo": titulo, "ayuda": ayuda, "cols": cols, "filas": pulir(clave, cols, filas), "vacio": vacio, "anchos": anchos, "solo_excel": solo_excel}
        if acciones is not None and modo == "amarillos" and any(acciones):
            t["acciones"] = acciones                # una por fila (o None): lo que el botón del recuadro puede ejecutar en la lista (cruce_ejecutar.py)
        T.append(t)

    def de(*acc):
        return [x for x in rows if x["accion"] in acc]

    cod = modo == "codigos"

    tabla("corregir", "Códigos para corregir en tu lista" if cod else "Código para corregir en la lista",
          "El código de la lista y el de Magnus son el mismo artículo escrito distinto. Lo que está resaltado en fluor es lo que cambia (un espacio resaltado es un espacio; una barrita fluor es algo que falta en ese código).",
          ["Producto", "Fila", "Código en la lista", "Código en Magnus", "Qué diferencia hay", "Archivo (ruta completa)"],
          [[x["producto"], x["fila"], x["dif_lista"], x["dif_magnus"], x["dif"], x["ruta"]] for x in de(A_CAMBIAR)],
          "No hay códigos para corregir.", [34, 7, 28, 28, 70, 80], acciones=[cruce_ejecutar.accion_de_fila(x, "cambiar", x["codigo_a_usar"]) for x in de(A_CAMBIAR)])
    tabla("altas", "Dar de alta en Magnus, o confirmar si ya existe (sin repetir)" if cod else "Dar de alta en Magnus, o confirmar si ya existe (sin repetir)",
          ("Artículos que hay que codificar en Magnus. Los marcados «A confirmar» tienen un artículo de Magnus que podría ser el mismo (se muestra su código y por qué se parece): una persona confirma si es el mismo "
           "(mismos valores) y, si lo es, no se da de alta. Los demás no existen en Magnus: son altas nuevas. Los que no traen código en la lista también van acá, aunque la descripción diga «a definir» (en ese caso se avisa). "
           "Cada artículo aparece una sola vez aunque esté en varias listas. El artículo de Magnus más parecido se muestra para que no se codifique dos veces. «Copiar rutas» copia la ruta de cada lista donde está, para abrirla a mano."),
          ["Código de la lista", "Descripción", "¿Ya existe en Magnus?", "En cuántas listas", "Línea sugerida", "Código parecido en Magnus", "Cómo se parece", "Aviso", "Rutas de las listas",
           "Cantidad total", "Descripción del parecido", "Productos que lo usan", "Código definitivo en Magnus (completar)", "Hecho"],
          [[a["codigo"], a["detalle"], "A confirmar: puede ser el mismo" if a["a_confirmar"] else "No existe: alta nueva",
            a["en_listas"], a["linea_sugerida"], (a["propuesto"] or {}).get("codigo", ""), (a["propuesto"] or {}).get("como", ""), a["aviso"],
            "\n".join(a["rutas"]), a["cantidad"] or "", (a["propuesto"] or {}).get("detalle", ""), ", ".join(a["productos"][:12]) + (" …" if len(a["productos"]) > 12 else ""), "", ""]
           for a in altas],
          "No hay artículos para dar de alta ni para confirmar.", [24, 60, 26, 10, 28, 26, 60, 50, 80, 10, 50, 50, 28, 8], solo_excel=5,
          acciones=[cruce_ejecutar.accion_de_alta(a) for a in altas])
    tabla("quitar", "Ya están en Magnus (nada que hacer)" if cod else "Quitar el amarillo (ya está en Magnus)",
          "El código existe en Magnus tal cual está en tu lista." if cod else "El código existe en Magnus tal cual: solo hay que sacar el color de la lista.",
          ["Producto", "Fila", "Código", "Detalle", "Aviso de Magnus", "Archivo (ruta completa)"],
          [[x["producto"], x["fila"], x["codigo"], x["detalle"], "; ".join(x["avisos"]), x["ruta"]] for x in de(A_QUITAR)], "Ninguno.", [34, 7, 26, 60, 50, 80],
          acciones=[cruce_ejecutar.accion_de_fila(x, "quitar") for x in de(A_QUITAR)])
    if not cod:
        tabla("ingenieria", "Pintadas de naranja (Ingeniería)",
              "Filas que en la lista original están pintadas de naranja: son trabajo de Ingeniería y no se buscan en Magnus.",
              ["Producto", "Fila", "Código", "Detalle", "Color en la lista", "Archivo (ruta completa)"],
              [[x["producto"], x["fila"], x["codigo"], x["detalle"], x.get("color_celdas") or "naranja", x["ruta"]] for x in de(A_ING)], "Ninguna.", [34, 7, 24, 60, 30, 80])
    if verificacion:
        sub = sorted((x for x in rows if x["cat_obs"]), key=lambda x: (x["veredicto"] == "Coincide", x["producto"]))
        tabla("verificacion", "Anotaciones de quien revisó la lista (solo comparación)",
              "No cambian el resultado: se comparan contra Magnus y contra el color real de la fila.",
              ["¿Coincide?", "Lo que anotó", "Código", "Detalle", "Producto", "Fila", "Qué dice Magnus", "Qué hace el cruce", "Archivo (ruta completa)"],
              [[x["veredicto"], x["obs"], x["codigo"], x["detalle"], x["producto"], x["fila"], x["detalle_veredicto"], x["accion"], x["ruta"]] for x in sub], "Ninguna.",
              [18, 40, 24, 50, 30, 7, 70, 36, 80])
    if cal:
        dups = []
        for d in cal["duplicados"]:
            texto, sa, sb = ma.diferencia(d["codigo_a"], d["codigo_b"])
            dups.append([sa, d["detalle_a"], sb, d["detalle_b"], d["parecido"], texto])
        tabla("dup", "Magnus: posibles duplicados", "Dos códigos de Magnus que parecen el mismo artículo. En fluor, lo que cambia entre uno y otro.",
              ["Código A", "Descripción A", "Código B", "Descripción B", "Parecido", "Qué diferencia hay"], dups, "Ninguno.", [26, 55, 26, 55, 10, 60])
        tabla("raros", "Magnus: códigos con espacios o caracteres invisibles",
              "Códigos de Magnus con espacios al principio, al final o repetidos, o con caracteres invisibles. En fluor, lo que sobra: cada espacio sobrante se ve como un bloque resaltado (→ = tabulación, ▯ = carácter invisible).",
              ["Código (con sus espacios)", "Descripción"], [[marcar_espacios(d["codigo"]), d["detalle"]] for d in cal["espacios_extremos"]], "Ninguno.", [30, 70])
        tabla("sincosto", "Magnus: con stock y sin costo", "Artículos con existencia y sin costo cargado.", ["Código", "Descripción", "Existencia"],
              [[d["codigo"], d["detalle"], d["existencia"]] for d in cal["stock_sin_costo"]], "Ninguno.", [26, 70, 12])
        tabla("ventamenor", "Magnus: costo de venta MENOR que el de compra",
              "Solo se marca cuando el costo de venta es menor que el de compra (se estaría vendiendo por debajo del costo). Que la venta sea más cara que la compra es lo normal y no se marca.",
              ["Código", "Descripción", "Costo compra", "Costo venta", "Venta por debajo del costo (%)"],
              [[d["codigo"], d["detalle"], d["compra"], d["venta"], round((1 - d["venta"] / d["compra"]) * 100, 1)] for d in sorted(cal["venta_menor_compra"], key=lambda d: d["venta"] / d["compra"])],
              "Ninguno: ningún artículo tiene la venta por debajo de la compra.", [26, 70, 14, 14, 18])
    if cod and ix is not None:
        usados, dd, sc = set(), [], []
        for x in rows:
            if x["accion"] in (A_QUITAR, A_CAMBIAR) and x["magnus"]:
                f = x["magnus"][0]
                usados.add(f["codigo"])
                if x["detalle"] and f.get("detalle"):
                    sim = difflib.SequenceMatcher(None, ma.solo_alfanum(x["detalle"]), ma.solo_alfanum(f["detalle"])).ratio()
                    if sim < 0.5:
                        dd.append([f["codigo"].strip(), x["detalle"], f["detalle"], round(sim * 100)])
                if not f.get("costo_compra") and not f.get("costo_venta"):
                    sc.append([f["codigo"].strip(), f.get("detalle", ""), f.get("costo_compra"), f.get("costo_venta"), f.get("existencia")])
        tabla("descdist", "Descripción distinta a la de Magnus",
              "El código existe, pero tu descripción no se parece a la de Magnus: puede ser otro artículo con el mismo código.",
              ["Código", "Tu descripción", "Descripción en Magnus", "Parecido (%)"], sorted(dd, key=lambda d: d[3]), "Ninguna: todas las descripciones se parecen.", [26, 55, 55, 12])
        tabla("sincosto_lista", "De tu lista: sin costo en Magnus", "Artículos de tu lista que existen en Magnus pero no tienen costo cargado.",
              ["Código", "Descripción", "Costo compra", "Costo venta", "Existencia"], sc, "Ninguno.", [26, 70, 14, 14, 12])
        fuera = [[f["codigo"], f.get("detalle", ""), f.get("linea", ""), f.get("costo_compra"), f.get("costo_venta"), f.get("existencia")]
                 for c, f in sorted(ix.fichas.items(), key=lambda kv: kv[0].lower()) if c.strip() not in usados]
        tabla("fuera", "Códigos de Magnus que no están en tu lista", "Artículos de Magnus (de las exportaciones) que no aparecen en tu lista. Solo en el Excel están todos.",
              ["Código", "Descripción", "Línea", "Costo compra", "Costo venta", "Existencia"], fuera, "Tu lista tiene todos los códigos de Magnus.", [26, 70, 24, 14, 14, 12])
    return T


def _hoja(wb, nombre, cab, datos, anchos=None):
    h = wb.create_sheet(nombre[:31])
    h.append(cab)
    for c in h[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F3A5F")
        c.alignment = Alignment(vertical="center", wrap_text=True)
    n = 0
    for d in datos:
        h.append([_plano(v) for v in d])
        n += 1
        for c, v in zip(h[n + 1], d):
            if _hay_marca(v):
                c.fill = PatternFill("solid", fgColor="FFFF00")           # fluor: la celda trae espacios o caracteres que cambian
                if any(m and t for t, m in v):                            # y lo que cambia, además, en negrita roja subrayada (así se ve dónde está el espacio)
                    c.value = CellRichText(*[TextBlock(InlineFont(b=True, u="single", color="FFC00000"), t) if m and t else t for t, m in v if t])
            elif isinstance(v, str) and v.startswith(VACIO):
                c.font = Font(italic=True, color="7F7F7F")                  # celda vacía con la razón de por qué
    for i in range(1, len(cab) + 1):
        h.column_dimensions[get_column_letter(i)].width = (anchos[i - 1] if anchos and i <= len(anchos) else 22)
    h.freeze_panes = "A2"
    if n:
        h.auto_filter.ref = f"A1:{get_column_letter(len(cab))}{n + 1}"
    return h


def _estilo_tabla(h, t):
    """Las columnas para completar a mano (solo Excel) van en amarillo."""
    if t["solo_excel"] and t["clave"] == "altas":
        for fila in h.iter_rows(min_row=2):
            for c in fila[-2:]:
                c.fill = PatternFill("solid", fgColor="FFF2CC")
    for fila in h.iter_rows(min_row=2):
        for c in fila:
            c.alignment = Alignment(vertical="top", wrap_text=True)


def _guardar(wb):
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


HOJAS = {"corregir": "Corregir código", "altas": "Dar de alta y confirmar", "quitar": "Quitar amarillo", "ingenieria": "Naranjas (Ingeniería)",
         "verificacion": "Anotaciones", "dup": "Magnus - duplicados", "raros": "Magnus - códigos raros", "sincosto": "Magnus - stock sin costo", "ventamenor": "Magnus - venta menor", "descdist": "Descripcion distinta", "sincosto_lista": "Sin costo en Magnus", "fuera": "No estan en tu lista"}


def _excel_tabla(t):
    wb = Workbook()
    wb.remove(wb.active)
    h = _hoja(wb, HOJAS.get(t["clave"], "Recuadro"), t["cols"], t["filas"], t["anchos"])
    _estilo_tabla(h, t)
    return _guardar(wb)


def _nombre_archivo(titulo):
    base = re.sub(r"[^A-Za-z0-9 ._-]+", "", ma._sin_acentos(titulo)).strip().replace(" ", "_")
    return (base[:60] or "recuadro") + ".xlsx"


def _excel(r, tablas, rows):
    wb = Workbook()
    ws = wb.active
    ws.title = "Resumen"
    t = r["totales"]
    etiq = ETIQUETA[r.get("modo", "amarillos")]
    filas = [("Cruce con Magnus" + (" (lista de códigos)" if r.get("modo") == "codigos" else " (filas amarillas)"), ""), ("Generado", time.strftime("%d/%m/%Y %H:%M")), ("Filas", f"{t['filas']} ({r['origen']})"), ("", "")]
    filas += [("Qué hacer", "Filas")] + [(etiq[a], t["por_accion"].get(a, 0)) for a in ACCIONES] + [("", "")]
    filas += [("Artículos distintos para dar de alta", t["altas"]), ("", "")]
    if t.get("colores"):
        filas += [("Color real de las filas (leído de la lista original)", "")] + [(f"   {k}", v) for k, v in t["colores"].items()] + [("", "")]
    if r["verificacion"]:
        v = r["verificacion"]
        filas += [("Anotaciones de quien revisó la lista (solo comparación)", v["con_anotacion"]), ("   coinciden con Magnus", v["coincide"]), ("   coinciden a medias", v["a_medias"]),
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
    ws.column_dimensions["A"].width = 52
    ws.column_dimensions["B"].width = 90
    cab = ["Qué hacer", "Quién", "Código en la lista", "Código a usar (Magnus)", "Qué diferencia hay", "Detalle en la lista", "Cantidad", "Producto", "Familia", "Fila", "Color en la lista",
           "Cómo se encontró", "Motivo", "Artículo en Magnus", "Línea", "Costo compra", "Costo venta", "Existencia", "Avisos", "Aviso de color", "Aviso de alta", "Archivo", "Archivo (ruta completa)"]
    anch = [34, 22, 24, 24, 60, 50, 10, 30, 22, 7, 16, 34, 60, 50, 24, 13, 13, 11, 40, 50, 50, 40, 80]
    todas = [[etiq[x["accion"]], x["area"], x["codigo"], x["codigo_a_usar"] or x["propuesto"], x["dif"], x["detalle"], x["cantidad"], x["producto"], x["familia"], x["fila"],
              x.get("color_real") or "sin comprobar", x["nivel_texto"], x["motivo"], _m(x, "detalle"), _m(x, "linea"), _m(x, "costo_compra"), _m(x, "costo_venta"),
              _m(x, "existencia"), "; ".join(x["avisos"]), x["aviso_color"], x.get("aviso_alta", ""),
              x["archivo"], x["ruta"]] for x in rows]
    _hoja(wb, "Todas las filas", cab, pulir("todas", cab, todas), anch)
    for t_ in tablas:
        h = _hoja(wb, HOJAS.get(t_["clave"], "Recuadro"), t_["cols"], t_["filas"], t_["anchos"])
        _estilo_tabla(h, t_)
    return _guardar(wb)


# ------------------------------------------------------------------------------------------------------------------ punto de entrada
def cruce(user, params):
    """API: params = {"fuente": exportaciones|guardado|api, "exportaciones": [{name, base64}...], "lista": {name, base64} | None, "familia": "", "comprobar_colores": true}."""
    require(user, "magnus")
    if not isinstance(params, dict):
        raise CruceAmarillosError("Faltan los datos.")
    fichas, info = _fuente(params)
    parcial = info.get("cobertura") == "parcial"
    ix = ma.Indice(fichas)
    if params.get("lista") and params.get("lista_tipo") == "codigos":
        filas, meta = filas_desde_codigos(params["lista"], params.get("columnas") if isinstance(params.get("columnas"), dict) else {})
    elif params.get("lista"):
        filas, meta = filas_desde_planilla(params["lista"])
    else:
        filas, meta = filas_desde_portal(user, str(params.get("familia") or "")[:60])
    if not filas:
        raise CruceAmarillosError("No hay filas para cruzar.")
    modo = meta.get("modo", "amarillos")
    comprobar = modo == "amarillos" and params.get("comprobar_colores", True)
    colores = comprobar_colores(filas) if comprobar else {}
    a = analizar(filas, ix, parcial, modo)
    rows, altas = a["filas"], a["altas"]
    por_accion = Counter(x["accion"] for x in rows)
    con_anot = [x for x in rows if x["cat_obs"]]
    v = Counter(x["veredicto"] for x in con_anot)
    verificacion = {"con_anotacion": len(con_anot), "coincide": v["Coincide"], "a_medias": v["Coincide a medias"], "no_coincide": v["No coincide"], "a_confirmar": v["A confirmar"]} if con_anot else None
    avisos = list(info.get("avisos", []))
    if meta.get("incompleto"):
        avisos.append("El último recorrido de Z: quedó incompleto: faltan carpetas.")
    if meta.get("datos_de"):
        avisos.append(f"Las filas son del recorrido de {meta['datos_de']}: si alguien corrigió una lista después, no se ve hasta el próximo recorrido.")
    if not parcial and len(info.get("archivos", [])) < 4:
        avisos.append("Subiste menos de 4 exportaciones. Solo cuentan los artículos de las que subiste: si falta la de productos o la de insumos, códigos que sí existen figurarán como «Dar de alta».")
    if colores.get("naranja"):
        avisos.append(f"{colores['naranja']} fila(s) de esta lista están pintadas de NARANJA en la lista original: se separaron para Ingeniería y no se buscaron en Magnus.")
    sin = sum(n for k, n in colores.items() if k not in ("amarillo", "naranja", "blanco", "otro", "sin celdas"))
    if comprobar and sin:
        motivos = ", ".join(f"{n} {k}" for k, n in colores.items() if k not in ("amarillo", "naranja", "blanco", "otro", "sin celdas"))
        avisos.append(f"No se pudo comprobar el color de {sin} fila(s) en la lista original ({motivos}): esas filas se cruzaron como amarillas, tal como vienen en la planilla, y no se puede asegurar que no haya naranjas entre ellas. "
                      "Si la lista cambió de ruta, volvé a sacar la exportación de colores del portal.")
    cal = ix.calidad() if not parcial else None
    tablas = construir_tablas(rows, altas, cal, verificacion, modo, None if parcial else ix)
    etiq = ETIQUETA[modo]
    tarjetas = [{"texto": etiq[acc], "n": por_accion[acc], "icono": ICONO[acc][0], "tinte": ICONO[acc][1], "caja": CAJA[acc]} for acc in ACCIONES if por_accion.get(acc)]
    r = {"modo": modo, "tarjetas": tarjetas, "origen": meta["origen"], "fuente": {k: info.get(k) for k in ("fuente", "cobertura", "guardado", "archivos")}, "articulos_magnus": len(ix),
         "totales": {"filas": len(rows), "por_accion": dict(por_accion), "altas": len(altas), "colores": colores}, "verificacion": verificacion, "avisos": avisos}
    r["filas"] = [{k: x[k] for k in ("accion", "area", "codigo", "codigo_a_usar", "propuesto", "dif", "detalle", "producto", "fila", "nivel_texto", "motivo", "avisos", "aviso_color", "aviso_alta", "obs", "veredicto", "detalle_veredicto")}
                  | {"color_real": x.get("color_real", ""), "magnus": x["magnus"][:3]} for x in rows[:MAX_DETALLE]]
    r["altas"] = [{k: v for k, v in a.items() if k != "origen"} for a in altas[:MAX_DETALLE]]
    r["recortado"] = len(rows) > MAX_DETALLE or len(altas) > MAX_DETALLE
    r["calidad"] = {k: len(v_) for k, v_ in cal.items()} if cal else None
    r["tablas"] = []
    for t in tablas:
        n_ui = len(t["cols"]) - t["solo_excel"]
        r["tablas"].append({"clave": t["clave"], "titulo": t["titulo"], "ayuda": t["ayuda"], "vacio": t["vacio"], "total": len(t["filas"]), "cols": t["cols"][:n_ui],
                            "filas": [f[:n_ui] for f in t["filas"][:MAX_DETALLE]], "acciones": (t.get("acciones") or [])[:MAX_DETALLE] or None,
                            "informe": {"name": _nombre_archivo(t["titulo"]), "base64": base64.b64encode(_excel_tabla(t)).decode("ascii")}})
    xls = _excel(r, tablas, rows)
    r["informe"] = {"name": "cruce_amarillos_magnus.xlsx", "base64": base64.b64encode(xls).decode("ascii")}
    return r


def estado(user):
    require(user, "magnus")
    return estado_fuentes() | {"lista_del_portal": exportar_listas.habilitada()}
