"""Facturación · lector de facturas (PDF con texto, PDF escaneado o foto). SOLO LEE y todo se hace en esta computadora: ninguna factura sale de la oficina.

De cada archivo se saca, en este orden de confianza:
  1. «qr»    el código QR de ARCA (obligatorio en las facturas electrónicas): CUIT, tipo, punto de venta, número, fecha, total y a nombre de quién. Es un dato
             exacto, no una lectura: sirve aunque la factura esté escaneada.
  2. «barra» el código de barras viejo de AFIP: CUIT, tipo y punto de venta.
  3. «texto» el texto del PDF: neto, IVA por alícuota, percepciones con su jurisdicción, vencimiento.
  4. «ocr»   si la hoja es una imagen, el texto lo reconoce Tesseract (programa gratuito instalado en la PC). Puede confundir un número, así que lo que sale de acá se
             marca, y solo se da por bueno si la cuenta cierra (neto + IVA + percepciones = total).

Las librerías (pypdfium2, zxing-cpp) y Tesseract son optativas para el resto del portal: si faltan, esta pantalla lo avisa y todo lo demás sigue igual."""
import base64
import binascii
import datetime as dt
import io
import json
import os
import re
import shutil
import subprocess  # nosec B404
import threading
import unicodedata
from pathlib import Path
from urllib.parse import parse_qs, urlparse

VERSION = 1                              # subir cuando cambie la lectura: lo ya leído con otra versión se vuelve a leer
EXTS_IMAGEN = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
EXTS = {".pdf"} | EXTS_IMAGEN
MAX_BYTES = 40 * 1024 * 1024
MAX_PAGINAS = 40
MIN_TEXTO = 60                           # con menos letras que esto la hoja se toma como imagen
TEXTO_GUARDADO = 9000
DPI_OCR = 300
_PDFIUM = threading.RLock()              # pdfium no admite dos hilos a la vez


class LecturaError(ValueError):
    """No se pudo leer el archivo: el mensaje se le muestra a la persona."""


# ------------------------------------------------------------------ tablas de ARCA
# código de comprobante -> (clase, letra). Clase: F factura, ND nota de débito, NC nota de crédito, REC recibo.
TIPOS = {1: ("F", "A"), 2: ("ND", "A"), 3: ("NC", "A"), 4: ("REC", "A"), 6: ("F", "B"), 7: ("ND", "B"), 8: ("NC", "B"), 9: ("REC", "B"),
         11: ("F", "C"), 12: ("ND", "C"), 13: ("NC", "C"), 15: ("REC", "C"), 19: ("F", "E"), 20: ("ND", "E"), 21: ("NC", "E"),
         51: ("F", "M"), 52: ("ND", "M"), 53: ("NC", "M"), 54: ("REC", "M"), 81: ("F", "A"), 82: ("F", "B"), 111: ("F", "C"), 118: ("F", "M"),
         112: ("NC", "A"), 113: ("NC", "B"), 114: ("NC", "C"), 115: ("ND", "A"), 116: ("ND", "B"), 117: ("ND", "C"),
         201: ("F", "A"), 202: ("ND", "A"), 203: ("NC", "A"), 206: ("F", "B"), 207: ("ND", "B"), 208: ("NC", "B"), 211: ("F", "C"), 212: ("ND", "C"), 213: ("NC", "C")}
CLASES = {"F": "Factura", "ND": "Nota de débito", "NC": "Nota de crédito", "REC": "Recibo", "OTRO": "Otro documento"}
# Jurisdicciones de Ingresos Brutos (numeración del Convenio Multilateral)
JURISDICCIONES = {901: "CABA", 902: "Buenos Aires", 903: "Catamarca", 904: "Córdoba", 905: "Corrientes", 906: "Chaco", 907: "Chubut", 908: "Entre Ríos", 909: "Formosa",
                  910: "Jujuy", 911: "La Pampa", 912: "La Rioja", 913: "Mendoza", 914: "Misiones", 915: "Neuquén", 916: "Río Negro", 917: "Salta", 918: "San Juan",
                  919: "San Luis", 920: "Santa Cruz", 921: "Santa Fe", 922: "Santiago del Estero", 923: "Tierra del Fuego", 924: "Tucumán"}
_JUR_RX = [(901, r"C\.?\s?A\.?\s?B\.?\s?A\b|CIUDAD\s+(?:AUTONOMA\s+)?(?:DE\s+)?B(?:UENO)?S\.?\s*A(?:IRE)?S|CDAD\.?\s*(?:AUT\w*\.?)?\s*(?:DE\s+)?B(?:UENO)?S\.?\s*A(?:IRE)?S|CAP(?:ITAL|\.)?\s*FED(?:ERAL|\.)?|AGIP"),
           (902, r"ARBA|BUENOS\s+AIRES|B(?:UENO)?S\.?\s*A(?:IRE)?S\b\.?|PBA|P\.\s?B\.\s?A"), (904, r"CORDOBA|CBA\b|C\.B\.A\b"), (921, r"SANTA\s+FE|STA\.?\s*FE|S\.\s?FE\b"),
           (908, r"ENTRE\s+RIOS|E\.\s?RIOS|ATER\b"), (913, r"MENDOZA|MZA\b"), (924, r"TUCUMAN|TUC\b"), (922, r"SANTIAGO\s+DEL\s+ESTERO|SGO\.?\s*(?:DEL\s*)?EST\w*"),
           (903, r"CATAMARCA"), (905, r"CORRIENTES"), (906, r"CHACO"), (907, r"CHUBUT"), (909, r"FORMOSA"), (910, r"JUJUY"), (911, r"LA\s+PAMPA"), (912, r"LA\s+RIOJA"),
           (914, r"MISIONES"), (915, r"NEUQUEN|NQN\b"), (916, r"RIO\s+NEGRO"), (917, r"SALTA"), (918, r"SAN\s+JUAN"), (919, r"SAN\s+LUIS"), (920, r"SANTA\s+CRUZ|STA\.?\s*CRUZ"),
           (923, r"TIERRA\s+DEL\s+FUEGO|T\.?\s?D\.?\s?F\b")]
_JUR_RX = [(c, re.compile(r"(?<![A-Z])(?:" + p + r")(?![A-Z])")) for c, p in _JUR_RX]
_JUR_ALT = "|".join(rx.pattern for _c, rx in _JUR_RX)
_JUR_COD = re.compile(r"(?<![\d.,\-])9(?:0[1-9]|1\d|2[0-4])(?![\d.,]*\d)(?!\s*-\s*\d)")


def llano(s):
    """Mayúsculas y sin acentos, letra por letra (mantiene las posiciones del texto original)."""
    out = []
    for ch in str(s if s is not None else ""):
        b = unicodedata.normalize("NFD", ch)[0].upper()
        out.append(b if len(b) == 1 else ch)
    return "".join(out)


def jurisdiccion(texto):
    """Código 901–924 de la jurisdicción que nombra un texto («Perc. IIBB Cba», «ARBA», «904»). None si no nombra ninguna (o nombra más de una)."""
    t = llano(texto)
    vistos = set()
    for cod, rx in _JUR_RX:
        if rx.search(t):
            vistos.add(cod)
            t = rx.sub(" ", t)                       # «Ciudad de Buenos Aires» ya se tomó como CABA: no contarla otra vez como provincia
    if len(vistos) == 1:
        return vistos.pop()
    if not vistos:
        cods = {int(m.group(0)) for m in _JUR_COD.finditer(t)}
        if len(cods) == 1:
            return cods.pop()
    return None


def nombre_jur(cod):
    return f"{cod} {JURISDICCIONES[cod]}" if cod in JURISDICCIONES else "sin jurisdicción"


# ------------------------------------------------------------------ números, fechas, CUIT, número de comprobante
def numero(x, coma=None):
    """Importe como número (float) o None. Acepta «1.234,56», «1,234.56», «$ 1234,5», «(12,00)», «-3». `coma`: True si en esa columna la coma es el decimal, False si es
    el punto; None = se deduce de cada valor."""
    if x is None or isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        return float(x)
    t = re.sub(r"[^\d,.\-()]", "", str(x))
    if not re.search(r"\d", t):
        return None
    neg = t.startswith("(") or "-" in t
    t = re.sub(r"[()\-]", "", t).strip(".,")
    if "," in t and "." in t:
        t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
    elif "," in t or "." in t:
        s = "," if "," in t else "."
        dec = coma if s == "," else (None if coma is None else not coma)
        if t.count(s) > 1 or dec is False:
            t = t.replace(s, "")
        elif dec is None and len(t.rsplit(s, 1)[1]) == 3 and len(t.split(s)[0]) <= 3 and t.split(s)[0] != "0":
            t = t.replace(s, "")                     # «1.234» sin más pistas: miles
        else:
            t = t.replace(s, ".")
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


_MESES = {"ENE": 1, "JAN": 1, "FEB": 2, "MAR": 3, "ABR": 4, "APR": 4, "MAY": 5, "JUN": 6, "JUL": 7, "AGO": 8, "AUG": 8, "SEP": 9, "SET": 9, "OCT": 10, "NOV": 11, "DIC": 12, "DEC": 12}
FECHA_RX = (r"(?:\d{1,2}\s?[/.\-]\s?\d{1,2}\s?[/.\-]\s?(?:20\d{2}|\d{2})(?!\d)|20\d{2}[/\-]\d{1,2}[/\-]\d{1,2}(?!\d)|"
            r"\d{1,2}\s*(?:DE\s+|[/\-\s])\s*(?:ENE|FEB|MAR|ABR|MAY|JUN|JUL|AGO|SEP|SET|OCT|NOV|DIC)[A-Z]*\.?\s*(?:DE\s+|DEL\s+|[/\-\s])\s*(?:20\d{2}|\d{2})(?!\d))")
_FECHA = re.compile(r"(?<![\d])" + FECHA_RX)


def fecha(x):
    """Fecha en AAAA-MM-DD o None. Acepta fechas de Excel, «05/11/2026», «5-11-26», «2026-11-05», «5 de noviembre de 2026»."""
    if x is None or isinstance(x, bool):
        return None
    if isinstance(x, dt.datetime):
        return x.date().isoformat()
    if isinstance(x, dt.date):
        return x.isoformat()
    if isinstance(x, (int, float)):
        if 36000 < x < 80000:                        # número de serie de Excel (1998 a 2119)
            return (dt.date(1899, 12, 30) + dt.timedelta(days=int(x))).isoformat()
        if 20000101 <= x <= 21001231 and float(x).is_integer():
            x = str(int(x))
        else:
            return None
    t = llano(x).strip()
    m = re.match(r"(20\d{2})(\d{2})(\d{2})$", t) or re.search(r"(?<!\d)(20\d{2})[/\-](\d{1,2})[/\-](\d{1,2})", t)
    if m:
        a, me, d = (int(v) for v in m.groups())
    else:
        m = re.search(r"(?<!\d)(\d{1,2})\s?[/.\-]\s?(\d{1,2})\s?[/.\-]\s?(20\d{2}|\d{2})(?!\d)", t)
        if m:
            d, me, a = (int(v) for v in m.groups())
        else:
            m = re.search(r"(?<!\d)(\d{1,2})\s*(?:DE\s+|[/\-\s])\s*([A-Z]{3})[A-Z]*\.?\s*(?:DE\s+|DEL\s+|[/\-\s])\s*(20\d{2}|\d{2})(?!\d)", t)
            if not m or m.group(2) not in _MESES:
                return None
            d, me, a = int(m.group(1)), _MESES[m.group(2)], int(m.group(3))
    a += 2000 if a < 100 else 0
    try:
        return dt.date(a, me, d).isoformat() if 2000 <= a <= 2100 else None
    except ValueError:
        return None


def cuit(x):
    """11 dígitos si es un CUIT/CUIL con dígito verificador correcto; None si no."""
    if isinstance(x, float) and x.is_integer():
        x = int(x)
    d = re.sub(r"\D", "", str(x if x is not None else ""))
    if len(d) != 11 or d[:2] not in ("20", "23", "24", "25", "26", "27", "30", "33", "34"):
        return None
    r = 11 - sum(int(a) * b for a, b in zip(d, (5, 4, 3, 2, 7, 6, 5, 4, 3, 2))) % 11
    return d if (0 if r == 11 else 9 if r == 10 else r) == int(d[10]) else None


def cuit_lindo(c):
    return f"{c[:2]}-{c[2:10]}-{c[10]}" if c and len(c) == 11 else (c or "")


_COMPLETO = re.compile(r"(?<![\dA-Z])(?:([ABCEM])\s*[-\s]?\s*)?(\d{1,5})\s*[-–/]\s*(\d{1,8})(?!\d)")


def comprobante(x):
    """(letra, punto de venta, número) de «A 0001-00001234», «FC A 00001-00001234», «A000100001234» o un número suelto (punto de venta None)."""
    if isinstance(x, float) and x.is_integer():
        x = int(x)
    t = llano(x).strip()
    m = _COMPLETO.search(t)
    if m:
        return m.group(1), int(m.group(2)), int(m.group(3))
    m = re.search(r"(?:^|[^A-Z])([ABCEM])?\s*(\d{12,13})$", t)
    if m:
        return m.group(1), int(m.group(2)[:-8]), int(m.group(2)[-8:])
    m = re.search(r"(?:^|[^A-Z])([ABCEM])?\s*(\d{1,8})$", t)
    return (m.group(1), None, int(m.group(2))) if m else (None, None, None)


def numero_lindo(pv, nro):
    if nro is None:
        return "sin número"
    return (f"{pv:04d}-" if pv is not None else "") + f"{nro:08d}"


# ------------------------------------------------------------------ código QR y código de barras
def leer_qr_arca(texto):
    """Datos del QR de ARCA a partir de la dirección que trae. None si no es un QR de factura."""
    u = str(texto or "").strip()
    if "qr" not in u.lower() or "p=" not in u:
        return None
    p = (parse_qs(urlparse(u).query).get("p") or [u.split("p=", 1)[1]])[0].replace(" ", "+")
    for dec in (base64.b64decode, base64.urlsafe_b64decode):
        try:
            d = json.loads(dec(p + "=" * (-len(p) % 4)).decode("utf-8", "replace"))
            break
        except (binascii.Error, ValueError):
            d = None
    if not isinstance(d, dict):
        return None
    d = {str(k).lower(): v for k, v in d.items()}

    def ent(k):
        try:
            return int(str(d.get(k)).split(".")[0])
        except (TypeError, ValueError):
            return None
    imp = d.get("importe")
    r = {"cuit": cuit(d.get("cuit")), "tipo": ent("tipocmp"), "pv": ent("ptovta"), "nro": ent("nrocmp"), "fecha": fecha(d.get("fecha")),
         "total": numero(imp, coma=False) if isinstance(imp, str) and "," not in imp else numero(imp), "moneda": str(d.get("moneda") or "PES").upper()[:5],
         "ctz": numero(d.get("ctz"), coma=False), "doc_tipo": ent("tipodocrec"), "doc_nro": re.sub(r"\D", "", str(d.get("nrodocrec") or "")), "cae": re.sub(r"\D", "", str(d.get("codaut") or ""))}
    return r if r["cuit"] and r["pv"] is not None and r["nro"] else None


def leer_barra_afip(texto):
    """Código de barras viejo de AFIP: CUIT(11) tipo(2 o 3) punto de venta(4 o 5) CAE(14) vencimiento(8) verificador."""
    d = re.sub(r"\D", "", str(texto or ""))
    for lt, lp in ((2, 4), (3, 5)):
        if len(d) in (11 + lt + lp + 14 + 8, 11 + lt + lp + 14 + 8 + 1):
            c, tipo, pv = cuit(d[:11]), int(d[11:11 + lt]), int(d[11 + lt:11 + lt + lp])
            if c and tipo in TIPOS and fecha(d[11 + lt + lp + 14:11 + lt + lp + 22]):
                return {"cuit": c, "tipo": tipo, "pv": pv, "cae": d[11 + lt + lp:11 + lt + lp + 14]}
    return None


def _barras(zx, img):
    F = zx.BarcodeFormat
    try:
        return zx.read_barcodes(img, formats=(F.QRCode, F.ITF))
    except TypeError:                                # versiones anteriores de zxing-cpp
        return zx.read_barcodes(img, formats=F.QRCode | F.ITF)


def _codigos(img):
    """(datos del QR, datos de la barra, giro de la hoja en grados) de una imagen."""
    try:
        import zxingcpp
    except ImportError:
        return None, None, 0
    qr = barra = None
    giro = 0
    try:
        F = zxingcpp.BarcodeFormat
        for b in _barras(zxingcpp, img):
            r = leer_qr_arca(b.text) if b.format == F.QRCode else None
            if r and not qr:
                qr = r
                giro = int(round(((b.rotation if hasattr(b, "rotation") else b.orientation) or 0) / 90.0)) * 90 % 360
            elif not r:
                barra = barra or leer_barra_afip(b.text)
    except Exception as e:                           # una imagen rara no tiene que frenar la lectura del resto
        print(f"[portal] facturas: no se pudieron buscar códigos en una hoja: {type(e).__name__}", flush=True)
    return qr, barra, giro


# ------------------------------------------------------------------ OCR (Tesseract, local)
def buscar_tesseract():
    """Ruta del programa Tesseract: TESSERACT_PATH, el PATH o las carpetas donde lo deja su instalador de Windows. None si no está."""
    p = os.getenv("TESSERACT_PATH", "").strip().strip('"')
    if p:
        return p if Path(p).is_file() else None
    enc = shutil.which("tesseract")
    if enc:
        return enc
    for base in (os.getenv("ProgramFiles"), os.getenv("ProgramFiles(x86)"), os.path.join(os.getenv("LOCALAPPDATA", ""), "Programs") if os.getenv("LOCALAPPDATA") else None):
        if base and (Path(base) / "Tesseract-OCR" / "tesseract.exe").is_file():
            return str(Path(base) / "Tesseract-OCR" / "tesseract.exe")
    return None


_IDIOMAS = {}


def _correr(cmd, datos=None, segundos=120):
    extra = {"creationflags": 0x08000000} if os.name == "nt" else {}          # en Windows, sin abrir una ventana negra por cada hoja
    env = dict(os.environ, OMP_THREAD_LIMIT="1")                              # una hoja por hilo: el portal reparte las hojas y no traba la PC
    return subprocess.run(cmd, input=datos, capture_output=True, timeout=segundos, env=env, **extra)  # nosec B603


def idioma_ocr(exe):
    """«spa» si está instalado el español; si no, lo que haya."""
    if exe not in _IDIOMAS:
        try:
            r = _correr([exe, "--list-langs"], segundos=20)
            hay = {x.strip() for x in (r.stdout + b"\n" + r.stderr).decode("utf-8", "replace").splitlines()}
        except (OSError, subprocess.SubprocessError):
            return "eng"
        _IDIOMAS[exe] = "spa" if "spa" in hay else "eng"
    return _IDIOMAS[exe]


def estado_lectores():
    """Qué hay instalado para leer facturas (para mostrarlo en la pantalla)."""
    def hay(m):
        try:
            __import__(m)
            return True
        except Exception:
            return False
    exe = buscar_tesseract()
    return {"pdf": hay("pypdfium2"), "qr": hay("zxingcpp"), "ocr": bool(exe), "ocr_ruta": exe or "", "ocr_idioma": idioma_ocr(exe) if exe else ""}


def _ocr(img, exe):
    """Palabras [(texto, x0, y_base, x1, alto)] de una imagen, con la confianza media."""
    buf = io.BytesIO()
    img.save(buf, "PNG", compress_level=1)
    r = _correr([exe, "stdin", "stdout", "-l", idioma_ocr(exe), "--dpi", str(DPI_OCR), "--psm", "4", "tsv"], buf.getvalue())
    if r.returncode != 0:
        raise LecturaError("El programa de OCR (Tesseract) falló: " + r.stderr.decode("utf-8", "replace").strip()[-160:])
    pal, conf = [], []
    k = 72.0 / DPI_OCR                               # todo se mide en puntos, igual que el texto del PDF
    for li in r.stdout.decode("utf-8", "replace").splitlines()[1:]:
        c = li.split("\t")
        if len(c) < 12 or c[0] != "5" or not c[11].strip():
            continue
        cf = float(c[10])
        if cf < 10:
            continue
        x, y, w, h = (int(v) for v in c[6:10])
        pal.append((c[11].strip(), x * k, (y + h) * k, (x + w) * k, h * k))
        conf.append(cf)
    return pal, (sum(conf) / len(conf) if conf else 0.0)


# ------------------------------------------------------------------ hoja -> renglones
class Renglon:
    """Un renglón de la hoja: su texto y dónde está cada palabra (para saber qué importe corresponde a qué título)."""
    __slots__ = ("texto", "llano", "pal", "y")

    def __init__(self, palabras, y):
        self.y, self.pal, partes, n = y, [], [], 0
        for t, x0, x1 in palabras:
            self.pal.append((n, n + len(t), x0, x1))
            partes.append(t)
            n += len(t) + 1
        self.texto = " ".join(partes)
        self.llano = llano(self.texto)

    def x_de(self, a, b):
        xs = [(p[2], p[3]) for p in self.pal if p[0] < b and p[1] > a]
        return (min(x[0] for x in xs), max(x[1] for x in xs)) if xs else (0, 0)

    def x_titulo(self, a, b):
        """Como x_de, pero si entre las palabras hay un hueco grande son títulos de dos columnas («FECHA      VENCIMIENTO»): vale el último."""
        ps = [p for p in self.pal if p[0] < b and p[1] > a]
        k = len(ps) - 1
        while k > 0 and ps[k][2] - ps[k - 1][3] < 12:
            k -= 1
        return (ps[k][2], ps[-1][3]) if ps else (0, 0)


def renglones(palabras, tol=3.2):
    """Junta las palabras (texto, x0, y_base, x1, alto) que están a la misma altura."""
    grupos = []
    for p in sorted(palabras, key=lambda p: p[2]):
        t = max(tol, min(p[4], 14) * 0.45) if p[4] else tol
        if grupos and abs(p[2] - grupos[-1]["y"]) <= t:
            g = grupos[-1]
            g["p"].append(p)
            g["y"] += (p[2] - g["y"]) / len(g["p"])
        else:
            grupos.append({"y": p[2], "p": [p]})
    return [Renglon([(p[0], p[1], p[3]) for p in sorted(g["p"], key=lambda p: p[1])], g["y"]) for g in grupos]


def _palabras_pdf(page):
    """Palabras con su lugar, leídas letra por letra del PDF (se usa la línea de base, así un punto o un guion no cambian de renglón)."""
    import ctypes

    import pypdfium2.raw as C
    tp = page.get_textpage()
    alto = page.get_height()
    try:
        n = C.FPDFText_CountChars(tp)
        out, act = [], None
        ox, oy, l, r, b, t = (ctypes.c_double() for _ in range(6))
        for i in range(max(0, min(n, 40000))):
            u = C.FPDFText_GetUnicode(tp, i)
            ch = chr(u) if 0 < u < 0x110000 and not 0xD800 <= u < 0xE000 else " "
            if ch.isspace() or ch in "\x02\ufffe\xad":
                if act:
                    out.append(act)
                    act = None
                continue
            if not C.FPDFText_GetCharOrigin(tp, i, ox, oy) or not C.FPDFText_GetCharBox(tp, i, l, r, b, t):
                continue
            y = alto - oy.value
            if act and abs(act[2] - y) < 1.5 and -2 <= l.value - act[3] < 3.0:
                act[0] += ch
                act[3] = max(act[3], r.value)
                act[4] = max(act[4], t.value - b.value)
            else:
                if act:
                    out.append(act)
                act = [ch, l.value, y, r.value, t.value - b.value]
        if act:
            out.append(act)
        return [tuple(p) for p in out]
    finally:
        tp.close()


def _hoja_es_imagen(page):
    """¿Hay una imagen que ocupa casi toda la hoja? (escaneo, con o sin texto reconocido por el propio escáner)"""
    try:
        import pypdfium2.raw as C
        area = max(1.0, page.get_width() * page.get_height())
        for o in page.get_objects(filter=[C.FPDF_PAGEOBJ_IMAGE], max_depth=3):
            x0, y0, x1, y1 = o.get_bounds() if hasattr(o, "get_bounds") else o.get_pos()
            if (x1 - x0) * (y1 - y0) > 0.7 * area:
                return True
    except Exception:
        return False
    return False


def _hojas(datos, ext):
    """[{palabras, img (función que da la imagen a cierta resolución), escaneada}] de un archivo."""
    if ext in EXTS_IMAGEN:
        from PIL import Image, ImageOps, ImageSequence
        try:
            im = Image.open(io.BytesIO(datos))
            cuadros = [ImageOps.exif_transpose(f.copy()).convert("L") for f in ImageSequence.Iterator(im)][:MAX_PAGINAS]
        except Exception as e:
            raise LecturaError(f"No se pudo abrir la imagen ({type(e).__name__}): ¿está dañada?")

        def escala(q):
            def f(dpi):
                k = dpi / 300 * 2480 / max(1, min(q.size))              # se lleva a tamaño A4 a la resolución pedida
                return q.resize((max(1, int(q.width * k)), max(1, int(q.height * k)))) if abs(k - 1) > 0.15 else q
            return f
        return [{"palabras": [], "img": escala(q), "escaneada": True} for q in cuadros], None
    try:
        import pypdfium2 as pdfium
    except ImportError:
        raise LecturaError("Falta la librería para leer PDF: en la carpeta backend, .\\.venv\\Scripts\\python.exe -m pip install -r requirements.txt")
    with _PDFIUM:
        try:
            pdf = pdfium.PdfDocument(datos)
        except Exception as e:
            m = str(e).lower()
            raise LecturaError("El PDF está protegido con clave." if "password" in m else "El PDF está dañado o no es un PDF.")
        out = []
        for i in range(min(len(pdf), MAX_PAGINAS)):
            page = pdf[i]
            pal = _palabras_pdf(page)

            def img(dpi, page=page):
                with _PDFIUM:
                    return page.render(scale=dpi / 72, grayscale=True).to_pil().convert("L")
            out.append({"palabras": pal, "img": img, "escaneada": _hoja_es_imagen(page)})
        return out, pdf


# ------------------------------------------------------------------ del texto a los datos
_IMP = r"-?\(?\$?\s*(?:\d{1,3}(?:[.,']\s?\d{3})+|\d+)[.,]\s?\d{2}\)?(?!\d)(?!\s*%)(?![.,/]\d)"
_IMPORTE = re.compile(r"(?<![\d.,/\-])" + _IMP)
_PCT = re.compile(r"\d{1,2}(?:[.,]\d{1,4})?\s*%")
_IB = r"(?:I\s?\.?\s?I\s?\.?\s?B\s?\.?\s?B\b\.?|ING\w*\.?\s*(?:DE\s+)?B(?:RUTOS?|R\w*\.?|\.)|I\.\s?B\.|\bIB\b|IIBB)"
_PER = r"\bPER(?:C\w*|\.|(?=\s*/))\s*\.?(?:\s*[/Y]\s*RET\w*\.?)?"
_ALIC = r"(?:27|21|10[.,]50?|2[.,]50?|5|0)(?:[.,]0+)?"
_ROT = [                                             # el orden importa: lo más específico primero
    ("iva_contenido", r"I\.?V\.?A\.?\s+CONTENIDO|OTROS\s+IMP\w*\.?\s+NAC\w*\.?\s+INDIRECTOS"),
    ("perc_iva", _PER + r"\s*(?:DE\s+)?(?:R\.?G\.?\s*\d+\s*)?I\.?V\.?A\b\.?|I\.?V\.?A\.?\s+PERC\w*\.?|R\.?G\.?\s*(?:3337|2408)\b"),
    ("perc_gan", _PER + r"[^\d$]{0,22}?GANANCIAS|" + _PER + r"\s*(?:IMP\w*\.?\s*)?GAN\b\.?"),
    ("iibb", _PER + r"[^\d$]{0,28}?" + _IB + r"|" + _PER + r"\s*(?:DE\s+)?(?:RENTAS\s+)?(?:" + _JUR_ALT + r")|\b" + _IB + r"(?=[^\d]{0,30}(?:PERC|" + _JUR_ALT + r"))"),
    ("internos", r"IMP\w*\.?\s+INT(?:ERNOS?|\.)"),
    ("municipal", r"IMP\w*\.?\s+MUNICIPALES?|TASA\s+MUNICIPAL|" + _PER + r"[^\d$]{0,12}?MUNICIPAL\w*"),
    ("otros", r"(?:IMP\w*\.?\s+|TOTAL\s+)?OTROS\s+TRIBUTOS|TOTAL\s+(?:DE\s+)?" + _PER + r"(?:CIONES)?"),
    ("nogravado", r"(?:IMP\w*\.?\s+)?(?:NETO\s+|CONC\w*\.?\s+|TOTAL\s+)?NO\s+GRAV\w*\.?"),
    ("exento", r"(?:IMP\w*\.?\s+)?(?:OP\w*\.?\s+|NETO\s+|TOTAL\s+)?EXENT[OA]S?\b"),
    ("iva_total", r"(?:TOTAL|IMPORTE|MONTO)\s+(?:DE\s+)?I\.?V\.?A\b\.?(?!\s*[:(]?\s*" + _ALIC + r"\s*%)"),
    ("iva_alic", r"(?:ALIC\w*\.?\s+)?I\.?V\.?A\.?\s*(?:RESP\w*\.?\s*)?(?:INSC\w*\.?|R\.?I\.?)?\s*[:(]?\s*(?:AL\s+)?" + _ALIC + r"\s*%?\s*\)?|" + _ALIC + r"\s*%\s*(?:DE\s+)?I\.?V\.?A\b\.?"),
    ("neto", r"(?:IMP\w*\.?\s+|TOTAL\s+|SUB\s?-?TOTAL\s+)?NETO(?:\s+GRAV\w*\.?)?(?!\s+(?:A\s+PAGAR|NO))|SUB\s?-?TOTAL\s+GRAV\w*|(?:IMP\w*\.?\s+|TOTAL\s+)GRAVADO|\bGRAVADO\b"),
    ("subtotal", r"SUB\s?-?TOTAL"),
    ("iva_suelto", r"\bI\.?V\.?A\.?\s*(?:RESP\w*\.?\s*)?(?:INSC\w*\.?)?(?=\s*[:$\d]|\s*$|\s{2})"),
    ("_no", r"TOTAL\s+(?:DE\s+)?(?:UNID\w*|BULTOS|ITEMS|CANT\w*|KG\w*|PAGINAS|HOJAS|DESC\w*|BONIF\w*)"),
    ("total", r"\bTOTAL\b(?:\s+(?:A\s+PAGAR|FACTURA|GENERAL|COMPROBANTE|FINAL|EN\s+PESOS|PESOS|ARS|U\$S|USD))*"),
]
_ROTULOS = re.compile("|".join(f"(?P<{k}>{v})" for k, v in _ROT))
_CLAVE_ALIC = {"27": "27", "21": "21", "10.5": "10.5", "5": "5", "2.5": "2.5", "0": "0"}


def _alicuota(t):
    m = re.search(r"(?<!\d)(" + _ALIC + r")(?!\d)", t)
    return _CLAVE_ALIC.get(f"{float(m.group(1).replace(',', '.')):g}") if m else None


def _importes(texto):
    out = []
    for m in _IMPORTE.finditer(_PCT.sub(lambda m: "·" * len(m.group(0)), texto)):
        v = numero(re.sub(r"\s", "", m.group(0)))
        if v is not None:
            out.append((m.end() - len(m.group(0).lstrip()), m.end(), v))       # sin los espacios de adelante: «IVA 21% 21.000,00»
    return out


def _montos(rens):
    """[(rótulo, importe, texto del renglón, número de renglón)]: cada título con el importe que le corresponde, a su derecha o debajo."""
    out = []
    for i, r in enumerate(rens):
        ms = list(_ROTULOS.finditer(r.llano))
        if not ms:
            continue
        imps = _importes(r.llano)
        sueltos = []
        for j, m in enumerate(ms):
            hasta = ms[j + 1].start() if j + 1 < len(ms) else len(r.llano)
            propios = [v for a, _b, v in imps if a >= m.end() and a < hasta]
            seg = r.llano[m.start():hasta]
            if propios:
                out.append((m.lastgroup, propios[-1], seg, i))
            elif m.lastgroup != "_no" and not (m.lastgroup == "iva_suelto" and len(ms) == 1):      # «I.V.A.: Responsable Inscripto» es la condición del cliente, no un importe
                sueltos.append((m, seg))
        if sueltos and len(sueltos) == len(ms) and i + 1 < len(rens):                   # títulos en un renglón e importes en el de abajo
            for d in rens[i + 1:i + 4]:
                vals = [(v, d.x_de(a, b)) for a, b, v in _importes(d.llano)]
                if not vals or (len(vals) < len(sueltos) and len(sueltos) > 2 and len(vals) < 2):
                    if _ROTULOS.search(d.llano):
                        break
                    continue
                for m, seg in sueltos:
                    x0, x1 = r.x_de(m.start(), m.end())
                    cx = (x0 + x1) / 2
                    v, (a, b) = min(vals, key=lambda z: 0 if z[1][0] <= cx <= z[1][1] else min(abs(z[1][0] - cx), abs(z[1][1] - cx)))
                    if a - 32 <= cx <= b + 32:
                        out.append((m.lastgroup, v, seg, i))
                break
    return out


def _cerca(rens, rotulo, valor, tope=None, excluir=None):
    """Primer valor que está a la derecha de un título, o justo debajo."""
    for i, r in enumerate(rens[:tope]):
        for m in rotulo.finditer(r.llano):
            antes = r.llano[max(0, m.start() - 22):m.end() + 14]
            if excluir and excluir.search(antes):
                continue
            v = valor.search(r.llano, m.end())
            if v and v.start() - m.end() < 45:
                return r.texto[v.start():v.end()], i
            x0, x1 = r.x_titulo(m.start(), m.end())
            for d in rens[i + 1:i + 3]:
                cand = [(abs(a + b - x0 - x1), v) for v in valor.finditer(d.llano) for a, b in (d.x_de(v.start(), v.end()),) if a <= x1 + 6 and b >= x0 - 6]
                if cand:                             # si hay dos fechas abajo, la que está más centrada con el título
                    v = min(cand, key=lambda z: z[0])[1]
                    return d.texto[v.start():v.end()], i
    return None, None


_R_EMISION = re.compile(r"FECHA\s+(?:DE\s+)?(?:EMISION|FACTURA|COMPROBANTE|CBTE)|\bEMISION\b|F\.?\s*EMISION")
_R_FECHA = re.compile(r"\bFECHA\b\s*:?")
_X_FECHA = re.compile(r"VTO|VENC|INICIO|ACTIV|C\.?A\.?E|C\.?A\.?I|REMITO|PEDIDO|ENTREGA|DESDE|HASTA|IMPRE")
_R_VTO = re.compile(r"(?:FECHA (?:DE )?)?(?:1(?:ER|RO|º|°)?\.?\s*)?(?:VTO\b\.?|VENC(?:IMIENTO|\.|E)?\b)(?:\s*(?:PARA\s+EL|DEL?|DE\s+LA|P/)?\s*(?:PAGO|FACTURA))?")
_X_VTO = re.compile(r"C\s?\.?\s?A\s?\.?\s?[EI]\b|CAEA|AUTORIZ|2(?:DO|º|°)")
_RX_FECHA = re.compile(r"(?<!\d)" + FECHA_RX)
_RX_CUIT = re.compile(r"(?<!\d)(?:20|2[3-7]|3[034])\s?-?\s?\d{8}\s?-?\s?\d(?!\d)")
_RX_NRO = re.compile(r"(?<![\d])(\d{4,5})\s?[-–]\s?(\d{8})(?!\d)")
_X_NRO = re.compile(r"REMITO|RECIBO|ORDEN|PEDIDO|ASOCIAD|C\.?B\.?U|C\.?A\.?I|PRESUPUESTO|INGRESOS")
_RX_COD = re.compile(r"\bCOD(?:IGO)?\s*\.?\s*(?:N\s?[º°O.]*\s*)?:?\s*0{0,2}(\d{1,3})\b")
_RX_LETRA = re.compile(r"\b(FACTURA|NOTA\s+DE\s+CREDITO|NOTA\s+DE\s+DEBITO|TIQUE\s+FACTURA)\s+[\"'«]?([ABCEM])\b(?![.\w])")
_SOCIEDAD = re.compile(r"\b(?:S\.?\s?R\.?\s?L|S\.?\s?A\.?\s?S|S\.?\s?A\.?\s?I\.?\s?C\w*|S\.?\s?A|S\.?\s?H|COOP\w*|LTDA)\b\.?")
_R_RAZON = re.compile(r"(?:APELLIDO\s+Y\s+NOMBRE\s*/\s*)?RAZON\s+SOCIAL\s*:?")
_R_RECEPTOR = re.compile(r"\b(?:SE[ÑN]OR(?:ES)?|SR(?:ES)?\.?|CLIENTE|APELLIDO\s+Y\s+NOMBRE\s*/\s*RAZON\s+SOCIAL)\b\s*(?:\([A-Z]*\))?\s*:?")
_COPIA = re.compile(r"\b(?:DUPLICADO|TRIPLICADO|CUADRUPLICADO)\b")


def _recorta(t):
    t = re.split(r"\s{3,}|\s+(?=(?:C\.?U\.?I\.?T|FECHA|DOMICILIO|CONDICION|PUNTO DE VENTA|COMP\. NRO|TEL|IVA|INGRESOS|LOCALIDAD)\b)", str(t or ""), maxsplit=1, flags=re.I)[0]
    t = re.sub(r"\s+", " ", t).strip(" :-_|\"'").lstrip(".")[:90].strip()
    return t if re.search(r"\b[A-Za-z]\.\s?[A-Za-z]\.$", t) else t.rstrip(". ")          # «S.R.L.» conserva su último punto


def interpretar(rens, qr=None, barra=None, ocr=False):
    """Arma los datos de UNA factura con sus renglones de texto y, si los hay, su QR o su código de barras."""
    src = "ocr" if ocr else "texto"
    d = {"clase": None, "letra": None, "cod_arca": None, "pv": None, "nro": None, "fecha": None, "vto": None, "cuit": None, "razon": None,
         "receptor": {"doc_tipo": None, "doc_nro": "", "nombre": "", "cf": False}, "moneda": "PES", "ctz": None, "neto": None, "iva": {}, "iva_total": None, "nogravado": None,
         "exento": None, "iibb": [], "perc_iva": None, "perc_gan": None, "internos": None, "municipal": None, "otros": None, "total": None, "cae": "", "fuentes": {}, "cierra": None,
         "diferencia": None, "avisos": [], "cuits": [], "ocr": bool(ocr)}
    f = d["fuentes"]

    def pon(k, v, s):
        if v not in (None, "") and d[k] in (None, ""):
            d[k] = v
            f[k] = s
    todo = "\n".join(r.llano for r in rens)
    # 1. QR y código de barras: exactos
    if qr:
        cl = TIPOS.get(qr["tipo"], ("OTRO", None))
        for k, v in (("cuit", qr["cuit"]), ("cod_arca", qr["tipo"]), ("clase", cl[0]), ("letra", cl[1]), ("pv", qr["pv"]), ("nro", qr["nro"]), ("fecha", qr["fecha"]), ("total", qr["total"]), ("cae", qr["cae"])):
            pon(k, v, "qr")
        d["moneda"], d["ctz"] = qr["moneda"], qr["ctz"]
        d["receptor"].update(doc_tipo=qr["doc_tipo"], doc_nro=qr["doc_nro"])
    if barra:
        cl = TIPOS[barra["tipo"]]
        for k, v in (("cuit", barra["cuit"]), ("cod_arca", barra["tipo"]), ("clase", cl[0]), ("letra", cl[1]), ("pv", barra["pv"]), ("cae", barra["cae"])):
            pon(k, v, "barra")
    # 2. tipo y letra
    arriba = "\n".join(r.llano for r in rens[:max(12, len(rens) // 3)])
    if d["clase"] is None:
        m = next((m for m in _RX_COD.finditer(arriba) if int(m.group(1)) in TIPOS), None)
        if m:
            pon("cod_arca", int(m.group(1)), src)
            pon("clase", TIPOS[int(m.group(1))][0], src)
            pon("letra", TIPOS[int(m.group(1))][1], src)
        else:
            m = _RX_LETRA.search(arriba)
            if m:
                pon("letra", m.group(2), src)
            if re.search(r"\bNOTA\s+DE\s+CREDITO\b", arriba):
                pon("clase", "NC", src)
            elif re.search(r"\bNOTA\s+DE\s+DEBITO\b", arriba):
                pon("clase", "ND", src)
            elif re.search(r"\bFACTURA\b", arriba):
                pon("clase", "F", src)
            elif re.search(r"\b(?:REMITO|ORDEN\s+DE\s+COMPRA|PRESUPUESTO|RECIBO|COTIZACION|TRANSFERENCIA|EXTRACTO|RESUMEN\s+DE\s+CUENTA)\b", arriba):
                pon("clase", "OTRO", src)
            if d["letra"] is None:
                m = next((r for r in rens[:14] if re.fullmatch(r"[ABCEM]", r.llano.strip())), None)
                if m:
                    pon("letra", m.llano.strip(), src)
                else:                                # la letra en su recuadro, en el mismo renglón que el nombre: una A, B, C o M sola, lejos de lo que tiene a los costados
                    solas = {r.llano[p[0]:p[1]] for r in rens[:14] for k, p in enumerate(r.pal) if r.llano[p[0]:p[1]] in ("A", "B", "C", "M")
                             and (k == 0 or p[2] - r.pal[k - 1][3] >= 14) and (k + 1 == len(r.pal) or r.pal[k + 1][2] - p[3] >= 14)}
                    if len(solas) == 1:
                        pon("letra", solas.pop(), "ocr")          # no es del todo segura: si no coincide se manda a revisar, no se acusa
    # 3. número
    if d["nro"] is None or d["pv"] is None:
        m = re.search(r"P(?:UNTO|TO|\.)\s*\.?\s*(?:DE\s+)?V(?:EN)?TA\s*\.?:?\s*(\d{1,5})\D{1,40}?(?:COMP\w*\.?\s*)?N(?:RO|UMERO|[º°.])\s*\.?:?\s*(\d{1,8})(?!\d)", todo)
        if m:
            pon("pv", int(m.group(1)), src)
            pon("nro", int(m.group(2)), src)
        else:
            for r in rens[:max(20, len(rens) // 2)]:
                m = next((m for m in _RX_NRO.finditer(r.llano) if not _X_NRO.search(r.llano[max(0, m.start() - 24):m.start()])), None)
                if m and (d["pv"] is None or d["pv"] == int(m.group(1))):
                    pon("pv", int(m.group(1)), src)
                    pon("nro", int(m.group(2)), src)
                    if d["letra"] is None:
                        lm = re.search(r"\b([ABCEM])\s*[-\s]?\s*$", r.llano[:m.start()])
                        if lm:
                            pon("letra", lm.group(1), src)
                    break
    # 4. CUIT que aparecen
    vistos = []
    for m in _RX_CUIT.finditer(todo):
        c = cuit(m.group(0))
        if c and c not in vistos:
            vistos.append(c)
    d["cuits"] = vistos[:12]
    corte = next((i for i, r in enumerate(rens) if _R_RECEPTOR.search(r.llano)), None)
    if d["cuit"] is None and vistos and corte is not None:         # el CUIT del que emite está arriba de los datos del cliente
        for r in rens[:corte]:
            c = next((c for m in _RX_CUIT.finditer(r.llano) if (c := cuit(m.group(0)))), None)
            if c:
                pon("cuit", c, src)
                break
    # 5. fechas
    if d["fecha"] is None:
        v, _i = _cerca(rens, _R_EMISION, _RX_FECHA, excluir=_X_VTO)
        if not v:
            v, _i = _cerca(rens, _R_FECHA, _RX_FECHA, excluir=_X_FECHA)
        pon("fecha", fecha(v), src)
        if d["fecha"] is None:                       # sin título («Córdoba, 5 de noviembre de 2026»): la primera fecha de arriba que no sea de otra cosa
            for r in rens[:18]:
                m = _RX_FECHA.search(r.llano)
                if m and not _X_FECHA.search(r.llano[:m.start()]):
                    pon("fecha", fecha(m.group(0)), src)
                    break
    v, _i = _cerca(rens, _R_VTO, _RX_FECHA, excluir=_X_VTO)
    v = fecha(v)
    if v and (not d["fecha"] or v >= d["fecha"]):
        pon("vto", v, src)
    if not d["cae"]:
        m = re.search(r"C\s?\.?\s?A\s?\.?\s?E\s?\.?\s*(?:N\s?[º°RO.]*)?\s*:?\s*(\d{14})(?!\d)", todo)
        pon("cae", m.group(1) if m else None, src)
    # 6. a nombre de quién
    d["receptor"]["cf"] = bool(re.search(r"CONSUMIDOR\s+FINAL", todo)) or d["receptor"]["doc_tipo"] == 99
    # 7. razón social del emisor: la primera que no esté en los datos del cliente
    for i, r in enumerate(rens):
        m = _R_RAZON.search(r.llano)
        if not m:
            continue
        nom = _recorta(r.texto[m.end():])
        if not nom:
            continue
        if "APELLIDO" in m.group(0) or (corte is not None and i >= corte):
            d["receptor"]["nombre"] = d["receptor"]["nombre"] or nom
        else:
            pon("razon", nom, src)
    if corte is not None and not d["receptor"]["nombre"]:
        m = _R_RECEPTOR.search(rens[corte].llano)
        d["receptor"]["nombre"] = _recorta(rens[corte].texto[m.end():])
    if d["razon"] is None:
        for r in rens[:min(corte if corte is not None else 14, 14)]:
            m = _SOCIEDAD.search(r.llano)
            if m and m.start() > 2:
                pon("razon", _recorta(r.texto[:m.end()]), src)
                break
    # 8. importes
    if not qr and re.search(r"\b(?:U\$S|USD|DOLARES?)\b", todo) and re.search(r"MONEDA\s*:?\s*(?:DOLAR|USD|U\$S)|TOTAL\s*:?\s*(?:U\$S|USD)", todo):
        d["moneda"] = "DOL"
    totales, subt, sueltos, alics = [], None, [], {}
    for rot, v, seg, _i in _montos(rens):
        v = abs(v)
        if rot == "total":
            totales.append(v)
        elif rot == "iva_alic":
            a = _alicuota(seg)
            if a and v:
                alics[a] = v
        elif rot == "iva_suelto":
            sueltos.append(v)
        elif rot == "subtotal":
            subt = v
        elif rot == "iibb":
            if v:
                j = jurisdiccion(seg)
                if not any(x["jur"] == j and abs(x["importe"] - v) < 0.005 for x in d["iibb"]):
                    d["iibb"].append({"jur": j, "importe": v})
        elif rot in ("iva_contenido", "_no"):
            continue
        else:
            d[rot] = v                               # los totales están al final: vale el último
            f[rot] = src
    if d["letra"] in ("B", "C") or (d["letra"] is None and d["clase"] is None):
        if d["letra"] in ("B", "C"):                 # B y C no discriminan IVA (lo que figure es «contenido», a título informativo)
            alics, sueltos = {}, []
            d["iva_total"] = None
            f.pop("iva_total", None)
    if alics:
        d["iva"] = {k: alics[k] for k in sorted(alics, key=float, reverse=True)}
        f["iva"] = src
    suma_iva = round(sum(d["iva"].values()), 2)
    if d["iva"]:
        if d["iva_total"] is None or abs(d["iva_total"] - suma_iva) > 1:
            d["iva_total"] = suma_iva
        f["iva_total"] = src
    elif d["iva_total"] is None and sueltos and d["letra"] not in ("B", "C"):
        pon("iva_total", max(sueltos), src)
    if d["neto"] is None and subt is not None and d["letra"] not in ("B", "C"):
        pon("neto", subt, src)
    partes = round(sum(x or 0 for x in (d["neto"], d["iva_total"], d["nogravado"], d["exento"], d["perc_iva"], d["perc_gan"], d["internos"], d["municipal"]))
                   + sum(x["importe"] for x in d["iibb"]), 2)
    if d["total"] is None and totales:
        pon("total", next((t for t in reversed(totales) if partes and abs(t - partes) <= 1), None) or max(totales), src)
    if d["iibb"]:
        f["iibb"] = src
    # 9. ¿la cuenta cierra?
    if d["total"] is not None and (d["letra"] in ("A", "M") or (d["letra"] is None and d["iva_total"])) and d["neto"] is not None:
        d["diferencia"] = round(d["total"] - partes, 2)
        d["cierra"] = abs(d["diferencia"]) <= max(1.0, d["total"] * 0.0002)
        if not d["cierra"] and d["otros"] and abs(partes + d["otros"] - d["total"]) <= 1:
            d["avisos"].append("La factura tiene «otros tributos» que no dicen de qué impuesto o jurisdicción son.")
    return d


def hay_factura(d):
    """¿Se pudo identificar el comprobante? (número y emisor, o al menos número y total)"""
    return bool(d.get("nro") and (d.get("cuit") or d.get("total") or d.get("cuits")) and d.get("clase") != "OTRO")


# ------------------------------------------------------------------ archivo -> facturas
def leer(datos, ext, cancelado=lambda: False):
    """Lee un archivo y devuelve {"docs": [factura…], "paginas": n, "ocr": hojas reconocidas, "sin_ocr": hojas que quedaron sin leer por falta de OCR, "avisos": […]}.
    Un PDF puede traer varias facturas (un escaneo de varias hojas): cada QR distinto es una factura aparte."""
    ext = ext.lower()
    if not datos:
        raise LecturaError("El archivo está vacío.")
    if len(datos) > MAX_BYTES:
        raise LecturaError(f"El archivo pesa más de {MAX_BYTES // 1048576} MB.")
    exe = buscar_tesseract()
    hojas, pdf = _hojas(datos, ext)
    n_ocr = sin_ocr = 0
    avisos = []
    try:
        listas = []
        for h in hojas:
            if cancelado():
                raise InterruptedError
            letras = sum(len(p[0]) for p in h["palabras"])
            es_ocr = h["escaneada"]                  # también si el escáner ya le puso texto: es un reconocimiento, no el dato original
            qr = barra = None
            giro = 0
            for dpi in (170, 300):
                qr, barra, giro = _codigos(h["img"](dpi))
                if qr:
                    break
                if not h["escaneada"] and barra:
                    break
            pal = h["palabras"]
            if letras < MIN_TEXTO:
                es_ocr = True
                if exe:
                    img = h["img"](DPI_OCR)
                    pal, conf = _ocr(img.rotate(giro, expand=True) if giro else img, exe)
                    if not giro and not qr and (conf < 55 or len(pal) < 15):        # ¿hoja escaneada de costado o al revés?
                        mejor = (conf * min(len(pal), 60), pal)
                        for g in (90, 180, 270):
                            p2, c2 = _ocr(img.rotate(g, expand=True), exe)
                            if c2 * min(len(p2), 60) > mejor[0] * 1.15:
                                mejor = (c2 * min(len(p2), 60), p2)
                        pal = mejor[1]
                    n_ocr += 1
                else:
                    sin_ocr += 1
            listas.append({"rens": renglones(pal), "qr": qr, "barra": barra, "ocr": es_ocr})
    finally:
        if pdf is not None:
            with _PDFIUM:
                pdf.close()
    # agrupar hojas por factura: las hojas sin QR van con la factura cuyo QR viene después (el QR está en la última hoja) o, si no hay más, con la anterior
    def clave(h):
        q = h["qr"]
        return (q["cuit"], q["tipo"], q["pv"], q["nro"]) if q else None
    distintas = [k for k in dict.fromkeys(clave(h) for h in listas) if k]
    grupos = []
    if len(distintas) <= 1:
        grupos = [(list(range(len(listas))), next((h["qr"] for h in listas if h["qr"]), None))]
    else:
        pend = []
        for i, h in enumerate(listas):
            pend.append(i)
            k = clave(h)
            if not k:
                continue
            ya = next((g for g in grupos if (g[1]["cuit"], g[1]["tipo"], g[1]["pv"], g[1]["nro"]) == k), None)
            if ya:
                ya[0].extend(pend)
            else:
                grupos.append((pend, h["qr"]))
            pend = []
        grupos[-1][0].extend(pend)
        avisos.append(f"El archivo trae {len(distintas)} facturas distintas.")
    docs = []
    for idx, qr in grupos:
        propias = []
        for n, i in enumerate(idx):                  # original, duplicado y triplicado son la misma factura: alcanza con la primera copia
            cab = "\n".join(r.llano for r in listas[i]["rens"][:8])
            if n and _COPIA.search(cab):
                break
            propias.append(i)
            if listas[i]["qr"]:
                break
        rens = [r for i in propias for r in listas[i]["rens"]]
        d = interpretar(rens, qr, next((listas[i]["barra"] for i in idx if listas[i]["barra"]), None), any(listas[i]["ocr"] for i in propias))
        d["paginas"] = [i + 1 for i in idx]
        d["texto"] = "\n".join(r.texto for r in rens)[:TEXTO_GUARDADO]
        docs.append(d)
    return {"docs": docs, "paginas": len(hojas), "ocr": n_ocr, "sin_ocr": sin_ocr, "avisos": avisos}
