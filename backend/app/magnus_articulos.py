"""Índice de artículos de Magnus (código -> ficha) y búsqueda de un código aunque esté escrito distinto. SOLO LECTURA: no escribe en Magnus.

De dónde sale el índice (se pueden combinar):
  * Exportaciones de Magnus «Inventario de artículos valorizado» (Productos = líneas 1 a 499, Insumos = líneas 500 a 999). Magnus no deja sacar el costo de
    compra y el de venta en el mismo archivo: se exportan dos veces (enfoque compra / enfoque venta) y acá se juntan por código. Es la fuente COMPLETA.
  * La API de Magnus/Glowix (magnus_api.articulos): solo ve lo marcado «mostrar en web», así que puede no traer un artículo que sí existe en Magnus.
    Por eso cada ficha lleva de qué fuente salió y, con la API sola, un código no encontrado NUNCA se declara inexistente (lo decide quien arma el cruce).

Cómo se busca un código (de más a menos seguro; se corta en el primer nivel que encuentra algo):
  exacto            igual, letra por letra
  recortado         igual sin espacios de los costados, sin importar mayúsculas/minúsculas ni espacios repetidos
  formato           igual si se ignoran espacios, guiones medios y bajos («ACA 70 MTC» = «ACA70MTC» = «ACA-70-MTC»). El punto y la barra SÍ cuentan:
                    «ACC 2.5/1 MTC» y «ACC 25/1 MTC» son artículos distintos de Magnus
  ceros             igual si además se ignoran los ceros a la izquierda de cada número («092» = «92»)
  en_detalle        el código figura escrito dentro de la descripción de algún artículo de Magnus (típico: el código del fabricante)
  parecido          descripción muy parecida (palabras en común); es una pista, la tiene que confirmar una persona
Si un nivel encuentra más de un artículo, no se elige uno solo: se devuelven todos y la persona decide.
Aparte, casi(codigo) lista los códigos de Magnus que difieren en UNA letra o número: sirve como pista de un error de tipeo, pero NO se usa para decidir
(«NXB-63 1P C32» y «NXB-63 2P C32» difieren en un carácter y son artículos distintos)."""
import difflib
import re
import unicodedata
from collections import defaultdict

from . import magnus

# --------------------------------------------------------------------------------------------------------- normalizaciones


def _nfkc(x):
    t = unicodedata.normalize("NFKC", str(x if x is not None else "")).replace("\u00a0", " ").replace("\u200b", "")
    return re.sub(r"[\x00-\x1f\x7f]", " ", t)                      # caracteres de control invisibles (Magnus deja algunos al final de ciertos códigos)


def recortado(c):
    return re.sub(r"\s+", " ", _nfkc(c)).strip().upper()


def formato(c):
    """Sin espacios, guiones medios ni bajos. Deja el punto y la barra (cambian el artículo: 2.5 no es 25)."""
    return re.sub(r"[\s\-_–—]+", "", recortado(c))


def ceros(c):
    """Como «formato», sin los ceros a la izquierda de cada número («094.71» -> «94.71»; «TC05» -> «TC5»)."""
    return re.sub(r"(?<![0-9])0+(?=[0-9])", "", formato(c))


def _sin_acentos(t):
    return "".join(ch for ch in unicodedata.normalize("NFD", t) if unicodedata.category(ch) != "Mn")


def solo_alfanum(texto):
    return re.sub(r"[^A-Z0-9]", "", _sin_acentos(_nfkc(texto)).upper())


_PARADA = set("DE LA EL LOS LAS PARA CON SIN POR UN UNA Y O A EN AL DEL P COD CODIGO TIPO MODELO MARCA".split())


def palabras(texto):
    """Palabras que sirven para comparar descripciones: sin acentos, en mayúsculas, sin conectores, y con los números pegados a su unidad."""
    t = _sin_acentos(_nfkc(texto)).upper().replace(",", ".")
    t = re.sub(r"(\d)\s*(MM2|MM|KV|KA|VCA|VCC|VAC|VDC|KVA|VA|HZ|UF|AMP|A|V|W|K|M)\b", r"\1\2", t)
    return [w for w in re.findall(r"[A-Z0-9][A-Z0-9./+]*", t) if w not in _PARADA and len(w) > 1]


# ------------------------------------------------------------------------------------------------------ lectura de exportaciones

_CAB = {"codigo": ("cod. articulo", "cod articulo", "codigo articulo", "codigo"), "detalle": ("detalle articulo", "detalle", "descripcion"),
        "linea": ("linea",), "sub_linea": ("sub linea",), "sub_rubro": ("sub rubro",), "rubro": ("rubro",), "estado_prov": ("estado proveed", "estado proveedor"),
        "proveedor": ("razon social prov. habitual", "razon social prov habitual"), "existencia": ("existencia",), "moneda": ("moneda",)}


def _n(t):
    return _sin_acentos(_nfkc(t)).strip().lower()


def numero(x):
    """Número de una celda (texto o número). None si está vacía o no es un número. Acepta «1.234,56» y «1,234.56»."""
    if x is None or x == "":
        return None
    if isinstance(x, (int, float)):
        return float(x)
    t = re.sub(r"[^\d,.\-]", "", str(x))
    if not re.search(r"\d", t):
        return None
    if "," in t and "." in t:
        t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
    elif "," in t:
        t = t.replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return None


def _filas_xls(path):
    """Un .xls de Magnus leído directo (rápido). None si no se puede (entonces se usa el lector común del portal, que pasa por LibreOffice)."""
    try:
        import xlrd
        hoja = xlrd.open_workbook(str(path), on_demand=True).sheet_by_index(0)
        return [[magnus._texto(c) if not isinstance(c, str) else c for c in (hoja.cell_value(r, k) for k in range(hoja.ncols))] for r in range(hoja.nrows)]
    except Exception:
        return None


def filas_de_archivo(path):
    f = _filas_xls(path) if str(path).lower().endswith(".xls") else None
    return f if f is not None else magnus.filas_export(path)


class ExportError(ValueError):
    """La exportación no tiene el formato esperado: el mensaje se le muestra a la persona."""


def leer_exportacion(filas, nombre="exportación"):
    """Filas de una exportación de Magnus -> {"tipo": compra|venta|sin_costo, "fichas": [...], "nombre", "fila_encabezado"}.
    El encabezado se busca en las primeras 30 filas (Magnus pone antes la empresa, la fecha y el título del informe)."""
    for i, fila in enumerate(filas[:30]):
        cab = [_n(c) for c in fila]
        if any(c in _CAB["codigo"] for c in cab) and any(c in _CAB["detalle"] for c in cab):
            break
    else:
        raise ExportError(f"En «{nombre}» no encontré el encabezado con «Cod. Artículo» y «Detalle Artículo». ¿Es la exportación «Inventario de artículos valorizado»?")
    idx = {}
    for campo, nombres in _CAB.items():
        idx[campo] = next((j for j, c in enumerate(cab) if c in nombres), None)
    j_costo = next((j for j, c in enumerate(cab) if c.startswith("costo unitario")), None)
    tipo = "sin_costo"
    if j_costo is not None:
        tipo = "venta" if "venta" in cab[j_costo] else "compra" if "compra" in cab[j_costo] else "sin_costo"
    fecha = ""
    for f0 in filas[:i]:
        m = next((re.search(r"\d{1,2}/\d{1,2}/\d{4}(?:\s*-?\s*\d{1,2}:\d{2})?", str(c)) for c in f0 if re.search(r"\d{1,2}/\d{1,2}/\d{4}", str(c))), None)
        if m:
            fecha = m.group(0)
            break
    fichas = []
    for n, f in enumerate(filas[i + 1:], start=i + 2):
        def g(campo):
            j = idx.get(campo)
            return f[j] if j is not None and j < len(f) else ""
        cod = _nfkc(g("codigo"))
        if not cod.strip():
            continue
        fichas.append({"codigo": cod, "detalle": str(g("detalle")).strip(), "linea": str(g("linea")).strip(), "sub_linea": str(g("sub_linea")).strip(),
                       "sub_rubro": str(g("sub_rubro")).strip(), "rubro": str(g("rubro")).strip(), "estado_prov": str(g("estado_prov")).strip(),
                       "existencia": numero(g("existencia")), "costo": numero(f[j_costo]) if j_costo is not None and j_costo < len(f) else None,
                       "tipo_costo": tipo, "fila": n, "archivo": nombre})
    if not fichas:
        raise ExportError(f"«{nombre}» no tiene artículos debajo del encabezado.")
    return {"tipo": tipo, "fichas": fichas, "nombre": nombre, "fila_encabezado": i + 1, "fecha": fecha}


def juntar(lecturas):
    """Junta varias lecturas (compra y venta, productos e insumos) en un solo diccionario código -> ficha.
    Ficha: codigo, detalle, linea, sub_linea, sub_rubro, rubro, existencia, costo_compra, costo_venta, estado_prov, fuente, archivos."""
    out, repetidos = {}, []
    for lec in lecturas:
        vistos = set()
        for f in lec["fichas"]:
            c = f["codigo"]
            if c in vistos:
                repetidos.append({"codigo": c, "archivo": lec["nombre"], "fila": f["fila"]})
                continue
            vistos.add(c)
            a = out.get(c)
            if a is None:
                a = out[c] = {k: f[k] for k in ("codigo", "detalle", "linea", "sub_linea", "sub_rubro", "rubro", "estado_prov", "existencia", "fila")}
                a.update({"costo_compra": None, "costo_venta": None, "fuente": "exportacion", "archivos": []})
            if lec["nombre"] not in a["archivos"]:
                a["archivos"].append(lec["nombre"])
            if f["tipo_costo"] == "compra":
                a["costo_compra"] = f["costo"]
            elif f["tipo_costo"] == "venta":
                a["costo_venta"] = f["costo"]
    return out, repetidos


# ----------------------------------------------------------------------------------------------------------------- el índice

def _a_una_letra(a, b):
    """True si a y b difieren en exactamente una letra (cambiada, agregada o quitada)."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    corto, largo = (a, b) if len(a) < len(b) else (b, a)
    i = 0
    while i < len(corto) and corto[i] == largo[i]:
        i += 1
    return corto[i:] == largo[i + 1:]


class Indice:
    """Búsqueda de códigos sobre un diccionario código -> ficha (ver juntar / magnus_api.articulos)."""

    def __init__(self, fichas):
        self.fichas = fichas
        self._d = {k: defaultdict(list) for k in ("exacto", "recortado", "formato", "ceros")}
        self._tokens = defaultdict(set)
        self._pal = {}
        self._compactos = []
        for c, f in fichas.items():
            self._d["exacto"][c].append(c)
            self._d["recortado"][recortado(c)].append(c)
            self._d["formato"][formato(c)].append(c)
            self._d["ceros"][ceros(c)].append(c)
            ws = set(palabras(f.get("detalle", "")) + palabras(c))
            self._pal[c] = ws
            for w in ws:
                self._tokens[w].add(c)
            self._compactos.append((c, solo_alfanum(f.get("detalle", ""))))
        n = max(1, len(fichas))
        self._rareza = {w: len(s) / n for w, s in self._tokens.items()}

    def __len__(self):
        return len(self.fichas)

    def buscar(self, codigo, detalle="", min_parecido=0.55):
        """{"nivel", "codigos": [...], "puntaje"}. nivel = none si no encontró nada."""
        codigo = _nfkc(codigo)
        if codigo.strip():
            for nivel, clave in (("exacto", codigo), ("recortado", recortado(codigo)), ("formato", formato(codigo)), ("ceros", ceros(codigo))):
                hit = self._d[nivel].get(clave)
                if hit:
                    return {"nivel": nivel, "codigos": list(hit), "puntaje": 1.0}
            k = solo_alfanum(codigo)
            if (len(k) >= 6 and re.search(r"\d", k) and re.search(r"[A-Z]", k)) or len(k) >= 7:
                hit = [c for c, d in self._compactos if k in d]
                if hit:
                    return {"nivel": "en_detalle", "codigos": hit[:8], "puntaje": 0.9}
        if detalle and detalle.strip():
            # «parecido» solo si coinciden los valores y modelos (los tokens con números): un guardamotor de 4-6,3 A NO es el de 0,63-1 A
            cand = [(c, s) for c, s, cov in self._parecidos(detalle, min_parecido, codigo=codigo) if (cov is None and s >= 0.7) or (cov is not None and cov >= 0.75)]
            if cand:
                return {"nivel": "parecido", "codigos": [c for c, _ in cand], "puntaje": cand[0][1]}
        return {"nivel": "none", "codigos": [], "puntaje": 0.0}

    def casi(self, codigo):
        """Códigos de Magnus cuya clave «formato» difiere de la del código dado en una sola letra o número (cambiada, de más o de menos). Códigos de 8+ caracteres."""
        k = formato(codigo)
        if len(k) < 8:
            return []
        if not hasattr(self, "_por_largo"):
            self._por_largo = defaultdict(list)
            for clave, cods in self._d["formato"].items():
                self._por_largo[len(clave)].append((clave, cods))
        out = []
        for n in (len(k) - 1, len(k), len(k) + 1):
            for clave, cods in self._por_largo.get(n, ()):
                if clave != k and _a_una_letra(k, clave):
                    out.extend(cods)
        return out

    def _parecidos(self, detalle, minimo, tope=5, codigo=""):
        """[(código, puntaje, cobertura)] de los artículos con descripción parecida. cobertura = qué parte de los valores y modelos (palabras con números)
        de la consulta están también en el artículo; None si la consulta no tiene ninguno."""
        ws = [w for w in dict.fromkeys(palabras(detalle) + palabras(codigo))]
        q_num = {w for w in ws if re.search(r"\d", w)}
        if len(ws) < 2:
            return []
        puntos = defaultdict(float)
        for w in ws:
            for c in self._tokens.get(w, ()):
                puntos[c] += 1.0 / (0.02 + self._rareza.get(w, 1.0))     # una palabra rara (un modelo) pesa más que «CABLE»
        if not puntos:
            return []
        top = sorted(puntos, key=puntos.get, reverse=True)[:40]
        mio = solo_alfanum(detalle)
        res = []
        for c in top:
            otros = self._pal[c]
            comunes = len(set(ws) & otros)
            jacc = comunes / max(1, len(set(ws) | otros))
            cont = comunes / max(1, min(len(ws), len(otros)))
            sec = difflib.SequenceMatcher(None, mio, solo_alfanum(self.fichas[c].get("detalle", ""))).ratio()
            s = 0.4 * jacc + 0.3 * cont + 0.3 * sec
            if s >= minimo and comunes >= 2:
                res.append((c, round(s, 3), (len(q_num & otros) / len(q_num)) if q_num else None))
        res.sort(key=lambda x: -x[1])
        return res[:tope]

    # ------------------------------------------------------------------------------------- calidad del catálogo (cruce masivo)
    def calidad(self):
        """Inconsistencias del propio catálogo de Magnus: códigos con espacios sobrantes, posibles duplicados (mismo código escrito distinto y
        misma descripción), artículos con stock y sin costo, venta por debajo de compra. Solo con lo que traiga la fuente."""
        r = {"espacios_extremos": [], "duplicados": [], "stock_sin_costo": [], "venta_menor_compra": [], "diferencia_grande": []}
        for c, f in self.fichas.items():
            if c != c.strip() or "  " in c or re.search(r"[\x00-\x1f\x7f\u00a0\u200b]", c):
                r["espacios_extremos"].append({"codigo": c, "detalle": f.get("detalle", "")})
            cc, cv, ex = f.get("costo_compra"), f.get("costo_venta"), f.get("existencia")
            if ex and ex > 0 and not cc and not cv and (cc is not None or cv is not None):
                r["stock_sin_costo"].append({"codigo": c, "detalle": f.get("detalle", ""), "existencia": ex})
            if cc and cv and cv < cc * 0.999:
                r["venta_menor_compra"].append({"codigo": c, "detalle": f.get("detalle", ""), "compra": cc, "venta": cv})
            elif cc and cv and cv > cc * 1.10:
                r["diferencia_grande"].append({"codigo": c, "detalle": f.get("detalle", ""), "compra": cc, "venta": cv, "veces": round(cv / cc, 2)})
        vistos = set()
        for k, cods in self._d["formato"].items():
            if len(cods) < 2:
                continue
            for i, a in enumerate(cods):
                for b in cods[i + 1:]:
                    da, db = self.fichas[a].get("detalle", ""), self.fichas[b].get("detalle", "")
                    sim = difflib.SequenceMatcher(None, solo_alfanum(da), solo_alfanum(db)).ratio()
                    if sim >= 0.9 and (a, b) not in vistos:
                        vistos.add((a, b))
                        r["duplicados"].append({"codigo_a": a, "codigo_b": b, "detalle_a": da, "detalle_b": db, "parecido": round(sim, 2)})
        return r


# ------------------------------------------------------------------------------------------------ diferencias entre dos códigos
_VISIBLE = {" ": "·", "\u00a0": "⍽", "\t": "→", "\u200b": "▯", "\u200c": "▯", "\u200d": "▯", "\ufeff": "▯"}
_NOMBRE_CAR = {" ": "un espacio", "\u00a0": "un espacio duro (invisible)", "-": "un guion", "_": "un guion bajo", "0": "un cero", "\t": "una tabulación", ".": "un punto", "/": "una barra"}


def visible(c):
    """El código tal cual, con los espacios y los caracteres invisibles dibujados (· = espacio, ⍽ = espacio duro, ▯ = invisible) para que se vean."""
    out = []
    for ch in str(c or ""):
        out.append(_VISIBLE.get(ch) or ("▯" if ord(ch) < 32 or ord(ch) == 127 else ch))
    return "".join(out)


def _car(ch):
    return _NOMBRE_CAR.get(ch) or f"«{ch}»"


def para_ver(c):
    """Para resaltar en pantalla: el texto con sus espacios REALES (el resaltado los hace visibles) y solo los caracteres que de otro modo no se ven
    (tabulación, ancho cero, control) dibujados."""
    return "".join({"\t": "→"}.get(ch) or ("▯" if ch in "\u200b\u200c\u200d\ufeff" or ord(ch) < 32 or ord(ch) == 127 else ch) for ch in str(c or ""))


def _que(t):
    """Qué es lo que sobra o falta, en palabras: «un espacio», «2 espacios», «-», «AB»."""
    if t and set(t) <= {" "}:
        return "un espacio" if len(t) == 1 else f"{len(t)} espacios"
    if len(t) == 1:
        return _car(t)
    return f"«{visible(t)}»"


def diferencia(a, b):
    """Compara el código de la lista (a) con el de Magnus (b). Devuelve (texto, seg_a, seg_b): una explicación en palabras simples y los dos códigos
    como segmentos [texto, marcado] (marcado = lo que cambia). Los espacios van como espacios reales: la pantalla y el Excel los resaltan. Donde le
    falta algo a un código, ese código lleva un segmento marcado vacío (un hueco)."""
    a, b = str(a or ""), str(b or "")
    if a == b:
        return "Son idénticos.", [[para_ver(a), False]], [[para_ver(b), False]]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    seg_a, seg_b, partes = [], [], []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        ta, tb = a[i1:i2], b[j1:j2]
        if op == "equal":
            seg_a.append([para_ver(ta), False])
            seg_b.append([para_ver(tb), False])
            continue
        seg_a.append([para_ver(ta), True])              # vacío si a la lista le falta algo: es el hueco
        seg_b.append([para_ver(tb), True])
        if op == "delete":
            ctx = f" (después de «{visible(a[max(0, i1 - 6):i1])}»)" if i1 else " (al principio)"
            partes.append(f"En la lista sobra {_que(ta)}" + (" (al final)" if i2 == len(a) else ctx))
        elif op == "insert":
            ctx = f" (después de «{visible(a[max(0, i1 - 6):i1])}»)" if i1 else " (al principio)"
            partes.append(f"En la lista falta {_que(tb)}" + ctx)
        else:
            if ta.lower() == tb.lower():
                partes.append(f"Mayúsculas o minúsculas distintas («{visible(ta)}» / «{visible(tb)}»)")
            else:
                partes.append(f"En la lista dice «{visible(ta)}» y en Magnus «{visible(tb)}»")
    texto = "; ".join(partes[:4]) + ("…" if len(partes) > 4 else "") + "."
    if a.strip() != a:
        texto = "La lista tiene espacios al principio o al final del código. " + texto
    if b.strip() != b:
        texto = "El código de Magnus tiene espacios al principio o al final. " + texto
    return texto, seg_a, seg_b
