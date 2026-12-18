"""Arma la base de conocimiento de Lexa a partir de los documentos de la unidad Z: (instructivos, procedimientos, fichas de proceso, manuales…).

SOLO LEE de Z:. Nunca escribe ni borra nada ahí: los resultados van a `DATA_DIR\\conocimiento` (por defecto backend\\data\\conocimiento), que NO se sube a GitHub.

Qué entra: los documentos de las carpetas de la lista RAICES (texto de .docx, .pdf con texto, .odt, .pptx, .txt y .md; los .doc solo si hay LibreOffice).
Qué NO entra, nunca:
  * archivos o carpetas con nombre de claves, contraseñas, tarjetas, sueldos, haberes, liquidaciones, bancos o personal (ver BLOQUEADO);
  * lo que está en carpetas OBSOLETO y archivos temporales;
  * dentro de lo que entra, cada línea con una clave, un usuario con su contraseña, un sueldo o una cuenta se descarta, y se tapan correos, teléfonos,
    CUIT, CBU, DNI, números largos e importes. Al final se vuelve a revisar todo y, si queda algo con forma de dato sensible, el documento no se guarda.

Uso (PowerShell, en la carpeta backend, con el entorno virtual activado):
    python construir_conocimiento.py --z Z:\\                 arma todo (puede tardar: Z: es una unidad de red)
    python construir_conocimiento.py --z Z:\\ --tiempo 900    corta a los 15 minutos y guarda lo hecho; al repetirlo sigue donde quedó
    python construir_conocimiento.py --z Z:\\ --solo "Calidad" solo las raíces cuyo nombre contenga ese texto
    python construir_conocimiento.py --listar                 muestra qué hay ya armado
Para leer PDF hace falta `pip install pypdf` (o tener `pdftotext`); para leer los .doc viejos, `pip install olefile` (o tener LibreOffice). Imprime un reporte y lo guarda en `_reporte.txt`."""
import argparse
import bisect
import hashlib
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from app import links  # noqa: E402
from app import xml_seguro  # noqa: E402

# (carpeta dentro de Z, tipo de documento). Todo lo que no esté acá no se lee.
RAICES = [
    ("Calidad/CALIDAD/INSTRUCTIVOS", "instructivo"),
    ("Calidad/CALIDAD/FICHAS DE PROCESO", "ficha de proceso"),
    ("Calidad/CALIDAD/PROCEDIMIENTOS GENERALES", "procedimiento general"),
    ("Calidad/CALIDAD/MANUAL DE CALIDAD", "manual de calidad"),
    ("Calidad/CALIDAD/Manual de Calidad y Mapa de proceso", "manual de calidad"),
    ("Calidad/CALIDAD/Política de Calidad", "política de calidad"),
    ("Doc_Productos/PROTOCOLOS_PROCEDIMIENTOS", "protocolo o procedimiento de producto"),
    ("Doc_Productos/INSTRUCTIVOS", "instructivo"),
    ("Capacitaciones/Productos", "capacitación"),
    ("Capacitaciones/Comercial", "capacitación"),
    ("Ingenieria/DOCUMENTOS de INGENIERIA", "documento de ingeniería"),
    ("Ingenieria/CAPACITACION", "capacitación"),
    ("Inspecciones y Ensayos/Procedimientos", "procedimiento de ensayo"),
    ("Comercial/Instructivos Tienda Virtual", "instructivo"),
    ("Administracion/INSTRUCTIVOS", "instructivo de administración"),
    ("Administracion/CALIDAD", "calidad de administración"),
    ("Administracion/AUTOMATIZACION CODIGOS", "automatización de códigos"),
]
EXTENSIONES = {".docx", ".pdf", ".odt", ".pptx", ".txt", ".md", ".doc"}
MAX_BYTES_ARCHIVO = 40 * 1024 * 1024
MAX_TEXTO = 80_000            # caracteres por documento
MIN_TEXTO = 200
LIMITE_LECTURA_SEG = 120      # un archivo que tarda más que esto se saltea (la red de Z: a veces se cuelga con un archivo)
LIMITE_SIN_NOVEDAD_SEG = 240  # si la búsqueda de documentos no avanza en este tiempo (carpeta de red colgada), se corta limpio y se guarda lo hecho

# Palabras (ya sin tildes ni mayúsculas) que, en el nombre de un archivo o carpeta, lo dejan afuera.
# Además: recursos humanos y sus registros, currículums, antecedentes y certificados de personas, y las carpetas de «registros» (formularios ya completados: calibraciones,
# auditorías con antecedentes de auditores, etc.). Los instructivos que explican cómo se llena un registro están en la carpeta del instructivo, no en «Registros».
BLOQUEADO = ("recursos humanos", "rrhh", "descripciones de puestos", "curriculum", "curriculo", "antecedentes", "descartados", "datasheet", "data sheet", "queja ", "cv-", "cv ", " cv.",
             "clave", "contrasena", "password", "tarjeta", "sueldo", "salario", "haberes", "liquidacion de", "recibo de", "aguinaldo", "laboral",
             "legajo", "listado de personal", "finanzas", "cuenta bancaria", "cuentas bancarias", "cbu", "credencial", "token", "obsoleto", "thumbs", "copia de seguridad", ".bak", "papelera",
             # basura técnica que no son instructivos de la empresa: entornos de Python, copias de Mac, WAMP/phpMyAdmin, software de simulación y licencias de programas
             ".venv", "site-packages", "dist-info", "__macosx", "node_modules", "wamp", "phpmyadmin", "programa de especializacion", "slackbot", "software_simulation", "licencias_software", "license", "licence")
# En una línea: palabras que marcan un dato de acceso o de sueldo. Se descartan si traen además un valor.
_ACCESO = re.compile(r"\b(clave|contrase[nñ]a|password|passwd|pin|token|usuario|user|login|cuenta|alias|cbu|cvu|iban|swift)\b[^\n]{0,40}?[:=\-]\s*\S+", re.I)
_SUELDO = re.compile(r"\b(sueldos?|salarios?|haberes|remuneraci[oó]n(es)?|aguinaldo|recibos? de (sueldo|haberes))\b", re.I)
_CLAVE_Y_VALOR = re.compile(r"\b(clave|contrase[nñ]a|password)\b", re.I)
_TOKEN_CLAVE = re.compile(r"\S*\d\S*[A-Za-z]\S*|\S*[A-Za-z]\S*\d\S*")

_SUSTITUCIONES = [
    (re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+"), "[correo]"),
    (re.compile(r"\b\d{2}-?\d{8}-?\d\b"), "[CUIT]"),
    (re.compile(r"\b\d{22}\b"), "[CBU]"),
    (re.compile(r"\b\d{1,2}\.\d{3}\.\d{3}\b"), "[DNI]"),
    (re.compile(r"\$\s?\d[\d.,]*"), "[importe]"),
    (re.compile(r"(?<![\w\-./‐])(?:\+\d{1,3}[ .-]?)?\(?\d{2,5}\)?[ .-](?:\d{3,4}[ .-]\d{3,4}|\d{6,8})(?![\w\-/])"), "[número]"),   # teléfonos: 351 444 5566, 0351-444-5566, +54 9 351…
    (re.compile(r"\b\d{9,}\b"), "[número]"),
    (re.compile(r"(https?://[^\s?#]+)[?#]\S*"), r"\1"),
]
# Control final: si después de todo esto el texto todavía tiene algo así, el documento no se guarda.
_RESIDUO = [re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), re.compile(r"\b\d{9,}\b"), re.compile(r"(clave|contrase[nñ]a|password)\s*[:=]\s*\S+", re.I),
            re.compile(r"\b(sueldo|salario|haberes)\b[^\n]{0,60}\d", re.I)]


def _sin_lineas_con_residuo(texto):
    """Quita las líneas que abarca cada coincidencia con forma de dato sensible (un correo, un número largo, «clave: …»…). Una coincidencia puede
    cruzar de un renglón al siguiente («Contraseña:» al final y el valor abajo): se quitan todos los renglones que toca. Devuelve (texto, quitadas, total)."""
    lineas = texto.split("\n")
    inicio, pos = [], 0
    for x in lineas:
        inicio.append(pos)
        pos += len(x) + 1
    malas = set()
    for rx in _RESIDUO:
        for m in rx.finditer(texto):
            primera = bisect.bisect_right(inicio, m.start()) - 1
            ultima = bisect.bisect_right(inicio, max(m.start(), m.end() - 1)) - 1
            malas.update(range(primera, ultima + 1))
    buenas = [x for i, x in enumerate(lineas) if i not in malas]
    return "\n".join(buenas), len(lineas) - len(buenas), len(lineas)


_NOMBRES_RESIDUO = ["correo", "número largo (9+ dígitos)", "clave/contraseña con valor", "sueldo con cifra"]


def diagnosticar(raiz_z, texto_ruta, log=print, maximo=6):
    """Para los documentos cuya ruta contiene `texto_ruta`: cuántos renglones tienen forma de dato sensible y de qué tipo, SIN mostrar el dato
    (correos, números y valores de claves se reemplazan por una marca). Sirve para entender por qué se omite un documento."""
    n = 0
    for real, rel, tipo in candidatos(Path(raiz_z), ""):
        if sin_tildes(texto_ruta) not in sin_tildes(rel):
            continue
        n += 1
        if n > maximo:
            log(f"… hay más documentos que coinciden; afiná el texto (se muestran {maximo}).")
            break
        try:
            crudo = LECTORES[real.suffix.lower()](real)
        except Exception as e:
            log(f"\n{rel}\n  no se pudo leer: {type(e).__name__}")
            continue
        texto, desc, tap = limpiar(crudo)
        nuevo, quitadas, total = _sin_lineas_con_residuo(texto)
        log(f"\n{rel}\n  {len(texto)} caracteres, {total} renglones; con forma de dato sensible: {quitadas} renglones "
            f"({'se guardaría sin ellos' if quitadas <= max(3, total * 0.1) and not residuo_sensible(nuevo) and len(nuevo) >= MIN_TEXTO else 'se OMITIRÍA'})")
        for k, rx in enumerate(_RESIDUO):
            ms = list(rx.finditer(texto))
            if not ms:
                continue
            log(f"  · {_NOMBRES_RESIDUO[k]}: {len(ms)} coincidencia(s). Ejemplos (tapados):")
            for m in ms[:3]:
                ini = texto.rfind("\n", 0, m.start()) + 1
                fin = texto.find("\n", m.end())
                fin = len(texto) if fin < 0 else fin
                linea = texto[ini:fin]                                   # se tapan TODAS las coincidencias del renglón, no solo la del ejemplo
                for j, rx2 in enumerate(_RESIDUO):
                    linea = rx2.sub(["<correo>", "<número>", "<clave:valor>", "<sueldo cifra>"][j], linea)
                log("      " + re.sub(r"\d", "#", " ".join(linea.split()))[:140])
    if not n:
        log("No encontré ningún documento con ese texto en la ruta.")


def sin_tildes(s):
    return "".join(c for c in unicodedata.normalize("NFD", str(s)) if unicodedata.category(c) != "Mn").lower()


def bloqueado(nombre, es_carpeta=False):
    n = sin_tildes(nombre)
    if es_carpeta and re.search(r"\bregistros\b|\bseguimiento\b|diseno_historial|^(reclamo|queja)(?![a-z])|\bantecedentes\b", n):
        # «Registros»: formularios ya completados · «seguimiento»: no conformidades y reclamos con datos de clientes y proveedores ·
        # DISEÑO_HISTORIAL: historial de proyectos de diseño (planos, hojas de datos, correos), no instructivos
        return True
    if es_carpeta and re.search(r"productos[_ ](especiales|catalogo)|^modulos\b|^mcd_", n):
        # carpetas de PRODUCTO (planos, software de los equipos, serigrafías, manuales de cada modelo): no son procedimientos y son enormes y lentas por la red;
        # las listas de materiales y los datos de producto los lee Lexa con sus propias herramientas
        return True
    return any(p in n for p in BLOQUEADO)


# ---------------------------------------------------------------- extracción de texto
def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _texto_nodo(nodo, odt):
    """Todo el texto de un nodo (párrafo, celda…): en .odt el texto va suelto en los elementos; en .docx/.pptx solo en <t>."""
    partes = []
    if odt and nodo.text:
        partes.append(nodo.text)
    for h in nodo:
        tag = _local(h.tag)
        if tag == "t" and not odt:
            partes.append(h.text or "")
        elif tag == "tab":
            partes.append(" ")
        elif tag in ("br", "line-break"):
            partes.append(" ")
        elif tag == "s":
            partes.append(" ")
        else:
            partes.append(_texto_nodo(h, odt))
        if odt and h.tail:
            partes.append(h.tail)
    return "".join(partes)


def _texto_xml(datos, parrafos, odt=False):
    """Texto de un XML de documento: un renglón por párrafo; las celdas de una fila de tabla se separan con « | »."""
    lineas = []

    def recorrer(nodo):
        for h in nodo:
            tag = _local(h.tag)
            if tag in parrafos:
                t = re.sub(r"\s+", " ", _texto_nodo(h, odt)).strip()
                if t:
                    lineas.append(t)
            elif tag in ("tr", "table-row"):
                celdas = []
                for c in h:
                    if _local(c.tag) in ("tc", "table-cell"):
                        celdas.append(re.sub(r"\s+", " ", _texto_nodo(c, odt)).strip())
                if any(celdas):
                    lineas.append(" | ".join(celdas))
            else:
                recorrer(h)

    recorrer(xml_seguro.fromstring(datos))
    return "\n".join(lineas)


def leer_docx(ruta):
    with zipfile.ZipFile(ruta) as z:
        return _texto_xml(z.read("word/document.xml"), {"p"})


def leer_odt(ruta):
    with zipfile.ZipFile(ruta) as z:
        return _texto_xml(z.read("content.xml"), {"p", "h"}, odt=True)


def leer_pptx(ruta):
    with zipfile.ZipFile(ruta) as z:
        diapos = sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)), key=lambda n: int(re.findall(r"\d+", n)[-1]))
        return "\n\n".join(_texto_xml(z.read(n), {"p"}) for n in diapos)


def leer_pdf(ruta):
    try:
        import logging
        import pypdf  # type: ignore
        logging.getLogger("pypdf").setLevel(logging.CRITICAL)       # PDF con fuentes raras: los avisos de pypdf no sirven de nada acá
        r = pypdf.PdfReader(str(ruta))
        return "\n\n".join((p.extract_text() or "") for p in r.pages[:120])
    except ImportError:
        pass
    exe = shutil.which("pdftotext")
    if not exe:
        raise RuntimeError("sin lector de PDF (instalá pypdf: pip install pypdf)")
    r = subprocess.run([exe, "-layout", "-l", "120", str(ruta), "-"], capture_output=True, timeout=90)
    return r.stdout.decode("utf-8", "replace")


def leer_texto(ruta):
    datos = Path(ruta).read_bytes()
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return datos.decode(enc)
        except UnicodeDecodeError:
            continue
    return datos.decode("latin-1")


def _texto_doc_binario(ruta):
    """Texto de un .doc (Word 97-2003) sin LibreOffice: lee las «piezas» de texto del documento principal. Necesita `pip install olefile`."""
    import struct
    try:
        import olefile  # type: ignore
    except ImportError:
        raise RuntimeError("falta olefile (pip install olefile) o LibreOffice para leer .doc")
    ole = olefile.OleFileIO(str(ruta))
    try:
        wd = ole.openstream("WordDocument").read()
        if len(wd) < 0x1A6 or struct.unpack_from("<H", wd, 0)[0] != 0xA5EC:
            raise RuntimeError("formato .doc no soportado")
        flags = struct.unpack_from("<H", wd, 0x0A)[0]
        if flags & 0x0100:
            raise RuntimeError("documento .doc con contraseña")
        tabla = ole.openstream("1Table" if flags & 0x0200 else "0Table").read()
    finally:
        ole.close()
    ccp_text = struct.unpack_from("<i", wd, 0x4C)[0]
    fc_clx, lcb_clx = struct.unpack_from("<II", wd, 0x1A2)
    clx = tabla[fc_clx:fc_clx + lcb_clx]
    pos = 0
    while pos < len(clx) and clx[pos] == 1:                       # Prc: se saltea
        pos += 3 + struct.unpack_from("<H", clx, pos + 1)[0]
    if pos >= len(clx) or clx[pos] != 2:
        raise RuntimeError("no se encontró la tabla de texto del .doc")
    lcb = struct.unpack_from("<I", clx, pos + 1)[0]
    plc = clx[pos + 5:pos + 5 + lcb]
    n = (lcb - 4) // 12
    cps = struct.unpack_from(f"<{n + 1}I", plc, 0)
    trozos = []
    for k in range(n):
        fc = struct.unpack_from("<I", plc, (n + 1) * 4 + k * 8 + 2)[0]
        desde, hasta = cps[k], min(cps[k + 1], ccp_text)
        if hasta <= desde:
            break
        largo = hasta - desde
        if fc & 0x40000000:                                       # texto comprimido (cp1252)
            ini = (fc & 0x3FFFFFFF) // 2
            trozos.append(wd[ini:ini + largo].decode("cp1252", "replace"))
        else:
            ini = fc
            trozos.append(wd[ini:ini + largo * 2].decode("utf-16-le", "replace"))
    return "".join(trozos)


def _limpiar_marcas_word(texto):
    """Marcas de control de Word: fin de párrafo, de celda, saltos y códigos de campo (se queda con el resultado del campo, no con el código)."""
    texto = texto.replace("\x07\x07", "\n")                       # fin de fila de tabla
    sal, campo = [], []                                           # campo: pila de estados («codigo» o «resultado»)
    for c in texto:
        if c == "\x13":
            campo.append("codigo")
        elif c == "\x14":
            if campo:
                campo[-1] = "resultado"
        elif c == "\x15":
            if campo:
                campo.pop()
        elif "codigo" in campo:
            continue
        elif c == "\r":
            sal.append("\n")
        elif c == "\x07":
            sal.append(" | ")
        elif c in ("\x0b", "\x0c"):
            sal.append("\n")
        elif c == "\x1e" or c == "\x1f":
            sal.append("-")
        elif c < " " and c not in "\n\t":
            continue
        else:
            sal.append(c)
    t = "".join(sal)
    t = re.sub(r" \| (?=\n)", "", t)                              # el último « | » de cada fila
    t = re.sub(r"(?:\s*\|\s*){3,}", " | ", t)
    return t


def leer_doc(ruta):
    """.doc viejo: primero con el lector propio (rápido, sin instalar nada grande); si no puede, con LibreOffice si está."""
    try:
        return _limpiar_marcas_word(_texto_doc_binario(ruta))
    except Exception as e1:
        exe = shutil.which("soffice") or shutil.which("libreoffice")
        if not exe:
            raise RuntimeError(f"no se pudo leer el .doc ({str(e1)[:60]}) y no hay LibreOffice")
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([exe, "--headless", "--convert-to", "txt:Text", "--outdir", tmp, str(ruta)], capture_output=True, timeout=120)
            sal = next(Path(tmp).glob("*.txt"), None)
            if not sal:
                raise RuntimeError("LibreOffice no pudo convertir el .doc")
            return leer_texto(sal)


LECTORES = {".docx": leer_docx, ".odt": leer_odt, ".pptx": leer_pptx, ".pdf": leer_pdf, ".txt": leer_texto, ".md": leer_texto, ".doc": leer_doc}


# ---------------------------------------------------------------- limpieza de datos sensibles
def _sin_sustitutos(texto):
    """Algunos Word traen emojis cortados a la mitad (medio carácter UTF-16 suelto) que no se pueden guardar: se juntan las mitades si
    están completas y las sueltas se cambian por un espacio."""
    try:
        texto = texto.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    except Exception:
        pass
    return texto.replace("\ufffd", " ").encode("utf-8", "replace").decode("utf-8")


def limpiar(texto):
    """Devuelve (texto_limpio, cantidad_de_lineas_descartadas, cantidad_de_tapados)."""
    salida, descartadas, tapados = [], 0, 0
    texto = _sin_sustitutos(texto)
    for linea in texto.replace("\r", "\n").split("\n"):
        linea = re.sub(r"[ \t\u00a0]+", " ", linea).strip()
        if not linea:
            salida.append("")
            continue
        if _ACCESO.search(linea) or _SUELDO.search(linea) or (_CLAVE_Y_VALOR.search(linea) and _TOKEN_CLAVE.search(_CLAVE_Y_VALOR.split(linea, 1)[-1] or "")):
            descartadas += 1
            continue
        for rx, rep in _SUSTITUCIONES:
            linea, n = rx.subn(rep, linea)
            tapados += n
        salida.append(linea)
    t = re.sub(r"\n{3,}", "\n\n", "\n".join(salida)).strip()
    return t, descartadas, tapados


def residuo_sensible(texto):
    return next((rx.pattern for rx in _RESIDUO if rx.search(texto)), None)


# ---------------------------------------------------------------- recorrido de Z:
_TOPS = {}


def _carpetas_de_primer_nivel(raiz_z):
    """Las carpetas de la raíz, una sola vez. Una entrada que da error de red (por ejemplo Dropbox) se saltea: no frena a las demás."""
    clave = str(raiz_z)
    if clave not in _TOPS:
        tops = {}
        try:
            entradas = list(os.scandir(raiz_z))
        except OSError:
            entradas = []
        for e in entradas:
            try:
                if e.is_dir():
                    tops[e.name.lower()] = e.name
            except OSError:
                continue
        _TOPS[clave] = tops
    return _TOPS[clave]


def _resolver_destino(lnk, raiz_z):
    """Si un acceso directo (.lnk) apunta a un archivo de Z:, devuelve su ruta real (con la unidad de ESTA computadora); si no, None."""
    try:
        info = links.read_link(lnk)
    except Exception:
        return None
    tops = _carpetas_de_primer_nivel(raiz_z)
    for raw in list(info.get("raws", [])) + [info.get("rel", "")]:
        partes = [p for p in re.split(r"[\\/]+", str(raw)) if p and not re.fullmatch(r"[A-Za-z]:", p)]
        for i, p in enumerate(partes):
            if p.lower() in tops:
                cand = Path(raiz_z, tops[p.lower()], *partes[i + 1:])
                try:
                    if cand.is_file():
                        return cand
                except OSError:
                    continue
    return None


def candidatos(raiz_z, solo=""):
    """Rutas de documentos a leer: (ruta_real, ruta_mostrada_relativa_a_Z, tipo). Sigue los accesos directos hacia archivos que estén en Z:.
    Cualquier error de red o de permisos en una carpeta o archivo se saltea (queda sin leer) y sigue con el resto."""
    raiz_z = Path(raiz_z)
    vistos = set()
    for rel, tipo in RAICES:
        if solo and sin_tildes(solo) not in sin_tildes(rel):
            continue
        base = raiz_z.joinpath(*rel.split("/"))
        try:
            if not base.is_dir():
                continue
        except OSError:
            continue
        for dirpath, dirnames, archivos in os.walk(base, onerror=lambda e: None):
            dirnames[:] = sorted(d for d in dirnames if not bloqueado(d, True))
            for nombre in sorted(archivos):
                try:
                    if bloqueado(nombre) or nombre.startswith("~$"):
                        continue
                    p = Path(dirpath, nombre)
                    real = p
                    if p.suffix.lower() == ".lnk":
                        real = _resolver_destino(p, raiz_z)
                        if real is None or bloqueado(real.name) or any(bloqueado(x, True) for x in real.relative_to(raiz_z).parts[:-1]):
                            continue
                    if real.suffix.lower() not in EXTENSIONES:
                        continue
                    try:
                        clave = str(real.resolve()).lower()
                    except OSError:
                        clave = str(real).lower()
                    if clave in vistos:
                        continue
                    vistos.add(clave)
                    rel_mostrada = str(real.relative_to(raiz_z)).replace("\\", "/")
                except (OSError, ValueError):
                    continue
                yield real, rel_mostrada, tipo


def _con_limite(fn, arg, segundos):
    """Corre fn(arg) con un tope de tiempo. Si se pasa, levanta TimeoutError (el hilo queda colgado pero ya no frena el recorrido)."""
    res = {}

    def trabajo():
        try:
            res["v"] = fn(arg)
        except BaseException as e:           # se devuelve al que llamó
            res["e"] = e
    th = threading.Thread(target=trabajo, daemon=True, name="lector")
    th.start()
    th.join(segundos)
    if th.is_alive():
        raise TimeoutError(f"tardó más de {segundos} s")
    if "e" in res:
        raise res["e"]
    return res["v"]


def _vigilado(gen, segundos):
    """Entrega lo que produce `gen` (que recorre carpetas de red) con un vigía: si pasan `segundos` sin que salga nada nuevo, levanta TimeoutError."""
    cola = queue.Queue(maxsize=16)
    fin = object()

    def produce():
        try:
            for x in gen:
                cola.put(x)
        except BaseException as e:
            cola.put(e)
        cola.put(fin)
    threading.Thread(target=produce, daemon=True, name="buscador").start()
    while True:
        try:
            x = cola.get(timeout=segundos)
        except queue.Empty:
            raise TimeoutError(f"la red no respondió en {segundos} s")
        if x is fin:
            return
        if isinstance(x, BaseException):
            raise x
        yield x


def _ruta_bloqueada(rel):
    """¿Esta ruta relativa a Z: hoy está bloqueada (por nombre de archivo o de cualquiera de sus carpetas)?"""
    partes = [p for p in re.split(r"[\\/]+", rel) if p]
    if partes and partes[0].lower() == "z:":
        partes = partes[1:]
    return any(bloqueado(x, True) for x in partes[:-1]) or (bool(partes) and bloqueado(partes[-1]))


def purgar(salida):
    """Borra de la carpeta de salida (solo de ESA carpeta, que arma este mismo programa) los documentos que hoy ya no se permitirían.
    Así, si se agrega un bloqueo nuevo, no queda nada viejo guardado. Z: no se toca."""
    n = 0
    for p in Path(salida).glob("*.md"):
        if p.name.startswith("00-"):
            continue
        try:
            cab = p.read_text(encoding="utf-8", errors="replace")[:900]
        except OSError:
            continue
        m = re.search(r"^fuente:\s*(.+)$", cab, re.M)
        if m and _ruta_bloqueada(m.group(1).strip()):
            try:
                p.unlink()
                n += 1
            except OSError:
                pass
    return n


def _slug(rel):
    base = sin_tildes(Path(rel).stem)
    base = re.sub(r"[^a-z0-9]+", "-", base).strip("-")[:60] or "documento"
    return f"{base}-{hashlib.sha1(rel.encode('utf-8'), usedforsecurity=False).hexdigest()[:8]}"


def _latido(log, rep, estado, cada):
    """Avisa cada `cada` segundos qué está haciendo (y desde cuándo), para que un recorrido silencioso no parezca trabado. Devuelve el Event que lo para."""
    alto = threading.Event()

    def avisar():
        while not alto.wait(cada):
            seg = int(time.monotonic() - estado["desde"])
            log(f"  … sigue vivo: {rep['leidos']} leídos · {rep['guardados']} guardados · {rep['sin_cambios']} sin cambios · "
                f"{estado['fase']}: {estado['rel'][:90]} (hace {seg} s en este paso)")
    threading.Thread(target=avisar, daemon=True, name="latido").start()
    return alto


def construir(raiz_z, salida, tiempo=0, solo="", log=print, latido=30):
    """Lee los documentos y arma los .md. Devuelve un reporte (dict). Repetirlo continúa: no vuelve a leer lo que no cambió."""
    raiz_z, salida = Path(raiz_z), Path(salida)
    if not raiz_z.is_dir():
        raise SystemExit(f"No encuentro la carpeta {raiz_z}")
    salida.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    rep = {"leidos": 0, "guardados": 0, "sin_cambios": 0, "omitidos": {}, "lineas_descartadas": 0, "datos_tapados": 0, "cortado_por_tiempo": False, "errores": []}

    def omitir(motivo, rel):
        rep["omitidos"].setdefault(motivo, []).append(rel)

    estado = {"fase": "buscando documentos en Z: (la unidad de red es lenta)", "rel": "", "desde": time.monotonic()}
    alto = _latido(log, rep, estado, latido) if latido else None
    try:
        return _construir(raiz_z, salida, tiempo, solo, log, t0, rep, omitir, estado)
    finally:
        if alto:
            alto.set()


def _construir(raiz_z, salida, tiempo, solo, log, t0, rep, omitir, estado):
    rep["purgados"] = purgar(salida)
    hashes, indice = {}, []
    try:
        for real, rel, tipo in _vigilado(candidatos(raiz_z, solo), LIMITE_SIN_NOVEDAD_SEG):
            if not _procesar(real, rel, tipo, raiz_z, salida, tiempo, t0, rep, omitir, estado, hashes, indice, log):
                break
    except TimeoutError as e:
        rep["red_colgada"] = f"{estado.get('rel', '')} ({e})"
    _escribir_indice(salida)
    return rep


def _procesar(real, rel, tipo, raiz_z, salida, tiempo, t0, rep, omitir, estado, hashes, indice, log):
    """Lee un documento y lo guarda. Devuelve False si hay que cortar el recorrido (se acabó el tiempo)."""
    estado.update(fase="revisando", rel=rel, desde=time.monotonic())
    if tiempo and time.monotonic() - t0 > tiempo:
        rep["cortado_por_tiempo"] = True
        return False
    destino = salida / (_slug(rel) + ".md")
    try:
        st = real.stat()
    except OSError:
        omitir("no se pudo abrir", rel)
        return True
    if st.st_size > MAX_BYTES_ARCHIVO:
        omitir("archivo muy grande", rel)
        return True
    marca = f"{int(st.st_mtime)}-{st.st_size}"
    if destino.exists() and f"origen: {marca}" in destino.read_text(encoding="utf-8", errors="replace")[:600]:
        rep["sin_cambios"] += 1
        indice.append((tipo, destino))
        return True
    rep["leidos"] += 1
    estado.update(fase="leyendo", desde=time.monotonic())
    try:
        crudo = _con_limite(LECTORES[real.suffix.lower()], real, LIMITE_LECTURA_SEG)
    except Exception as e:  # un archivo roto o colgado no frena a los demás
        omitir(f"no se pudo leer ({type(e).__name__}: {str(e)[:70]})", rel)
        return True
    texto, desc, tap = limpiar(crudo)
    rep["lineas_descartadas"] += desc
    rep["datos_tapados"] += tap
    if len(texto) < MIN_TEXTO:
        omitir("sin texto útil (escaneado o vacío)", rel)
        return True
    if residuo_sensible(texto):
        # una línea suelta con algo raro no tira un instructivo entero: se la saca. Si son muchas (una lista de contactos, por ejemplo) o no queda texto, se omite el documento.
        texto, quitadas, total = _sin_lineas_con_residuo(texto)
        rep["lineas_descartadas"] += quitadas
        if residuo_sensible(texto) or len(texto) < MIN_TEXTO or quitadas > max(3, total * 0.1):
            omitir("quedó algo con forma de dato sensible", rel)
            return True
    h = hashlib.sha1(texto.encode("utf-8"), usedforsecurity=False).hexdigest()
    if h in hashes:
        omitir("repetido", rel)
        return True
    hashes[h] = rel
    recortado = len(texto) > MAX_TEXTO
    titulo = real.stem.replace("_", " ").strip()
    encabezado = (f"---\ntitulo: {titulo}\nfuente: Z:/{rel}\ntipo: {tipo}\nfecha: {time.strftime('%Y-%m-%d', time.localtime(st.st_mtime))}\n"
                  f"origen: {marca}\n---\n")
    destino.write_text(encabezado + texto[:MAX_TEXTO] + ("\n\n[documento recortado]" if recortado else "") + "\n", encoding="utf-8")
    rep["guardados"] += 1
    indice.append((tipo, destino))
    if rep["guardados"] % 25 == 0:
        log(f"  {rep['guardados']} guardados…")
    return True


def _escribir_indice(salida):
    """Un documento más con la lista de todo lo que hay (título, tipo y dónde está), para que Lexa pueda contestar «¿qué instructivos hay?»."""
    por_tipo = {}
    for p in sorted(Path(salida).glob("*.md")):
        if p.name.startswith("00-"):
            continue
        meta = dict(re.findall(r"^(\w+):\s*(.*)$", p.read_text(encoding="utf-8", errors="replace")[:700].split("---")[1], re.M)) if p.stat().st_size else {}
        por_tipo.setdefault(meta.get("tipo", "otro"), []).append((meta.get("titulo", p.stem), meta.get("fuente", ""), meta.get("fecha", "")))
    cuerpo = ["---", "titulo: Índice de documentos internos que Lexa conoce (instructivos, procedimientos, fichas de proceso, manuales)", "fuente: generado por construir_conocimiento.py",
              "tipo: índice", f"fecha: {time.strftime('%Y-%m-%d')}", "---"]
    for tipo in sorted(por_tipo):
        cuerpo.append(f"\n## {tipo.capitalize()} ({len(por_tipo[tipo])})\n")
        cuerpo += [f"- {t} · {f} · {fe}" for t, f, fe in sorted(por_tipo[tipo])]
    (Path(salida) / "00-indice-de-documentos.md").write_text("\n".join(cuerpo) + "\n", encoding="utf-8")


def texto_reporte(rep):
    l = [f"Leídos: {rep['leidos']} · guardados: {rep['guardados']} · sin cambios desde la vez anterior: {rep['sin_cambios']}",
         f"Líneas descartadas por ser claves, cuentas o sueldos: {rep['lineas_descartadas']} · datos tapados (correos, números, importes): {rep['datos_tapados']}"]
    if rep["cortado_por_tiempo"]:
        l.append("SE CORTÓ POR TIEMPO: volvé a correrlo para seguir.")
    if rep.get("red_colgada"):
        l.append(f"SE CORTÓ PORQUE LA RED DE Z: NO RESPONDIÓ en: {rep['red_colgada']}. Lo hecho quedó guardado; volvé a correrlo (suele pasar en la segunda).")
    if rep.get("purgados"):
        l.append(f"Borrados de la carpeta de salida por estar hoy bloqueados (RR.HH., registros, currículums…): {rep['purgados']}")
    for motivo, lista in sorted(rep["omitidos"].items()):
        l.append(f"Omitidos ({len(lista)}) · {motivo}")
        l += [f"    {x}" for x in lista[:15]] + ([f"    … y {len(lista) - 15} más"] if len(lista) > 15 else [])
    return "\n".join(l)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--z", default="Z:\\", help="raíz de la unidad con los documentos (solo lectura)")
    ap.add_argument("--salida", help="carpeta de destino (por defecto DATA_DIR\\conocimiento)")
    ap.add_argument("--tiempo", type=int, default=0, help="segundos máximos (0 = sin límite)")
    ap.add_argument("--solo", default="", help="solo las raíces cuyo nombre contenga este texto")
    ap.add_argument("--listar", action="store_true")
    ap.add_argument("--diagnosticar", metavar="TEXTO", help="muestra, sin datos sensibles, por qué se omitiría un documento cuya ruta contenga este texto")
    a = ap.parse_args()
    from app import conocimiento
    salida = Path(a.salida) if a.salida else conocimiento.carpeta()
    if a.listar:
        n = len(list(salida.glob("*.md"))) if salida.is_dir() else 0
        print(f"{n} documentos en {salida}")
        return
    if a.diagnosticar:
        diagnosticar(a.z, a.diagnosticar)
        return
    rep = construir(a.z, salida, a.tiempo, a.solo)
    txt = texto_reporte(rep)
    print(txt)
    (salida / "_reporte.txt").write_text(txt + "\n", encoding="utf-8")
    print(f"\nListo. Carpeta: {salida}. No hace falta reiniciar el portal.")


if __name__ == "__main__":
    main()
