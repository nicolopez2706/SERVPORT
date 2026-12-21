"""Conexión con Google Drive / Google Sheets mediante una CUENTA DE SERVICIO (para las listas de materiales que viven en Google Sheets
y a las que apuntan los accesos directos «….gsheet - Acceso directo.lnk» de Z:\\Doc_Productos).

  * Lectura: siempre que haya credenciales (GOOGLE_CREDENCIALES = ruta del .json, fuera del repo).
  * Edición: SOLO con GOOGLE_ESCRIBIR=1 y SOLO desde una aprobación humana (agentes.decidir_propuesta). Antes de escribir se verifica que
    la celda siga diciendo lo que el agente vio (si alguien la cambió en el medio, no se toca nada) y se guardan los valores anteriores.
  * El archivo de credenciales lo crea y guarda Nico; este código lo lee del disco y nunca lo imprime ni lo guarda en la base.
Sin dependencias nuevas de red: usa urllib; la firma del pedido usa PyJWT + cryptography."""
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import bom_colores
from .config import settings

URL_OAUTH = "https://oauth2.googleapis.com/token"
DRIVE = "https://www.googleapis.com/drive/v3"
SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"
ALCANCE = "https://www.googleapis.com/auth/drive https://www.googleapis.com/auth/spreadsheets"
MAX_FILAS_HOJA = 600

_lock = threading.Lock()
_tok = {"valor": "", "vence": 0.0}
_cache_ids = {}


class NoConfigurado(RuntimeError):
    pass


class ConflictoEdicion(RuntimeError):
    pass


# ------------------------------------------------------------------ credenciales y token
def _credenciales():
    ruta = settings.google_credenciales
    if not ruta:
        raise NoConfigurado("falta GOOGLE_CREDENCIALES en el archivo .env (ruta del .json de la cuenta de servicio)")
    try:
        with open(ruta, encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        raise NoConfigurado("GOOGLE_CREDENCIALES apunta a un archivo que no existe")
    except ValueError:
        raise NoConfigurado("el archivo de credenciales de Google no es un .json válido")
    if d.get("type") != "service_account" or not d.get("private_key") or not d.get("client_email"):
        raise NoConfigurado("el archivo no es de una cuenta de servicio (tiene que tener type=service_account, client_email y private_key)")
    return d


def configurado():
    try:
        _credenciales()
        return True
    except NoConfigurado:
        return False


def escritura_habilitada():
    return configurado() and settings.google_escribir


def _pedir_http(metodo, url, cuerpo=None, cabeceras=None):
    """Una sola puerta de red (los tests la reemplazan). Devuelve (código, bytes)."""
    req = urllib.request.Request(url, data=cuerpo, method=metodo, headers=cabeceras or {})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:  # nosec B310
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def _token():
    with _lock:
        if _tok["valor"] and time.time() < _tok["vence"] - 60:
            return _tok["valor"]
        d = _credenciales()
        import jwt                                   # PyJWT (RS256 necesita «cryptography»)
        ahora = int(time.time())
        firma = jwt.encode({"iss": d["client_email"], "scope": ALCANCE, "aud": URL_OAUTH, "iat": ahora, "exp": ahora + 3300},
                           d["private_key"], algorithm="RS256")
        cod, raw = _pedir_http("POST", URL_OAUTH, urllib.parse.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": firma}).encode(),
                               {"Content-Type": "application/x-www-form-urlencoded"})
        if cod != 200:
            raise RuntimeError(f"Google no dio acceso (código {cod}): " + _msg_error(raw))
        r = json.loads(raw)
        _tok["valor"], _tok["vence"] = r["access_token"], time.time() + int(r.get("expires_in", 3300))
        return _tok["valor"]


def _msg_error(raw):
    try:
        e = json.loads(raw).get("error")
        return (e.get("message") if isinstance(e, dict) else str(e))[:200]
    except Exception:
        return "sin detalle"


ESPERAS_REINTENTO = (2, 5, 10, 20, 40)         # segundos: Google contesta 429 si se pasa del cupo por minuto, y 5xx si está ocupado


def _dormir(seg):                              # los tests lo reemplazan para no esperar
    time.sleep(seg)


CONSULTAS_SHEETS_POR_MINUTO = 55               # Google Sheets admite unas 60 consultas por minuto por cuenta: se va un poco más despacio para no llegar al límite
_ritmo = {"ultimo": 0.0}
_ritmo_lock = threading.Lock()


def _esperar_turno():
    """Espacia las consultas a Google Sheets (todas: lecturas y escrituras, de todos los módulos y hilos a la vez)."""
    with _ritmo_lock:
        falta = _ritmo["ultimo"] + 60.0 / CONSULTAS_SHEETS_POR_MINUTO - time.monotonic()
        if falta > 0:
            _dormir(falta)
        _ritmo["ultimo"] = time.monotonic()


def _api(metodo, url, params=None, cuerpo=None):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params, doseq=True)
    datos = None
    if cuerpo is not None:
        datos = json.dumps(cuerpo).encode("utf-8")
    for espera in ESPERAS_REINTENTO + (None,):
        if url.startswith(SHEETS):
            _esperar_turno()
        cab = {"Authorization": "Bearer " + _token()}
        if datos is not None:
            cab["Content-Type"] = "application/json"
        cod, raw = _pedir_http(metodo, url, datos, cab)
        if cod not in (429, 500, 502, 503, 504) or espera is None or (metodo != "GET" and cod != 429):
            break                              # una escritura solo se repite ante 429 (Google no la hizo); ante 5xx no se sabe y no se repite
        _dormir(espera)
    if cod == 404:
        raise LookupError("Google no encuentra ese archivo, o la cuenta de servicio no tiene acceso (hay que compartírselo).")
    if cod == 403:
        raise PermissionError("Google rechazó el acceso: " + _msg_error(raw))
    if cod >= 400:
        raise RuntimeError(f"Google respondió {cod}: " + _msg_error(raw))
    return json.loads(raw) if raw else {}


# ------------------------------------------------------------------ de un acceso directo al archivo de Google
_ID = re.compile(r"/d/([A-Za-z0-9_-]{20,})|[?&]id=([A-Za-z0-9_-]{20,})")


def id_desde_texto(texto):
    m = _ID.search(texto or "")
    return (m.group(1) or m.group(2)) if m else ""


def id_desde_gsheet(ruta):
    """Los «.gsheet» que crea Drive para escritorio son un JSON chiquito con el id del documento (no tienen claves)."""
    try:
        with open(ruta, encoding="utf-8") as f:
            raw = f.read(4000)
        d = json.loads(raw)
        return str(d.get("doc_id") or id_desde_texto(d.get("url", "")) or "")
    except Exception:
        return ""


def _q(texto):
    return texto.replace("\\", "\\\\").replace("'", "\\'")


def id_desde_ruta(ruta):
    """'G:\\Unidades compartidas\\Doc_Productos\\04 - …\\archivo.gsheet' -> id en Drive, recorriendo la misma estructura de carpetas."""
    partes = [x for x in re.split(r"[\\/]+", str(ruta)) if x]
    if partes and re.fullmatch(r"[A-Za-z]:", partes[0]):
        partes = partes[1:]
    if not partes:
        return ""
    clave = "|".join(partes)
    if clave in _cache_ids:
        return _cache_ids[clave]
    if partes[0].lower() in ("unidades compartidas", "shared drives"):
        if len(partes) < 3:
            return ""
        r = _api("GET", DRIVE + "/drives", {"pageSize": 100, "fields": "drives(id,name)"})
        unidad = next((d["id"] for d in r.get("drives", []) if d["name"].lower() == partes[1].lower()), "")
        if not unidad:
            raise LookupError(f"La cuenta de servicio no ve la unidad compartida «{partes[1]}»: hay que agregarla como miembro de esa unidad.")
        padre, resto = unidad, partes[2:]
        extra = {"corpora": "drive", "driveId": unidad}
    else:
        padre, resto, extra = "root", partes[1:] if partes[0].lower() in ("mi unidad", "my drive") else partes, {}
    for k, nombre in enumerate(resto):
        ultimo = k == len(resto) - 1
        buscado = re.sub(r"\.(gsheet|gdoc|gslides)$", "", nombre, flags=re.I) if ultimo else nombre
        r = _api("GET", DRIVE + "/files", {"q": f"name = '{_q(buscado)}' and '{padre}' in parents and trashed = false",
                                           "fields": "files(id,name,mimeType)", "supportsAllDrives": "true", "includeItemsFromAllDrives": "true", **extra})
        hallados = r.get("files", [])
        if not hallados:
            raise LookupError(f"No se encontró «{buscado}» en Drive (carpeta anterior id {padre[:6]}…).")
        padre = hallados[0]["id"]
    _cache_ids[clave] = padre
    return padre


def resolver(dato):
    """«dato» = lo que devolvió ldm._resolver_acceso: URL de Google, ruta de un .gsheet local o ruta G:\\… dentro de Drive para escritorio."""
    dato = str(dato or "")
    i = id_desde_texto(dato)
    if i:
        return i
    if re.search(r"\.(gsheet|gdoc)$", dato, re.I):
        i = id_desde_gsheet(dato)
        if i:
            return i
        if re.match(r"^[A-Za-z]:[\\/]", dato) or dato.startswith(("\\\\", "/")):
            return id_desde_ruta(dato)
    return id_desde_ruta(dato) if re.search(r"[\\/]", dato) else ""


# ------------------------------------------------------------------ mapa de la unidad compartida (para resolver accesos directos sin una consulta por carpeta)
MIME_HOJA = "application/vnd.google-apps.spreadsheet"
MIME_CARPETA = "application/vnd.google-apps.folder"
SUBIDAS = {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx", "application/vnd.ms-excel.sheet.macroEnabled.12": ".xlsm",
           "application/vnd.ms-excel": ".xls", "application/vnd.oasis.opendocument.spreadsheet": ".ods"}     # planillas subidas a Drive como archivo
ARBOL_TTL = 300
_arbol = {"momento": 0.0, "datos": None}


def _norm_nombre(n):
    return re.sub(r"\s+", " ", str(n or "")).strip().lower()


def arbol(forzar=False):
    """Todas las carpetas y planillas de Google de la unidad compartida (GOOGLE_UNIDAD), en una sola lista paginada. SOLO LECTURA.
    -> {"unidad": id, "nombre": nombre, "items": {id: {"name", "mime", "parents", "modified"}}, "hijos": {(id_padre, nombre): [ids]}}"""
    with _lock:
        if not forzar and _arbol["datos"] and time.time() - _arbol["momento"] < ARBOL_TTL:
            return _arbol["datos"]
    nombre = settings.google_unidad
    r = _api("GET", DRIVE + "/drives", {"pageSize": 100, "fields": "drives(id,name)"})
    unidad = next((d["id"] for d in r.get("drives", []) if _norm_nombre(d["name"]) == _norm_nombre(nombre)), "")
    if not unidad:
        vistas = ", ".join(d["name"] for d in r.get("drives", [])) or "ninguna"
        raise LookupError(f"La cuenta de servicio no ve la unidad compartida «{nombre}» (ve: {vistas}). "
                          "Revisá que sea miembro de la unidad o el nombre en GOOGLE_UNIDAD.")
    items, token = {}, ""
    while True:
        params = {"corpora": "drive", "driveId": unidad, "includeItemsFromAllDrives": "true", "supportsAllDrives": "true", "pageSize": 1000,
                  "q": "trashed = false and (" + " or ".join(f"mimeType = '{m}'" for m in (MIME_CARPETA, MIME_HOJA, *SUBIDAS)) + ")",
                  "fields": "nextPageToken,files(id,name,mimeType,parents,modifiedTime)"}
        if token:
            params["pageToken"] = token
        r = _api("GET", DRIVE + "/files", params)
        for f in r.get("files", []):
            items[f["id"]] = {"name": f.get("name", ""), "mime": f.get("mimeType", ""), "parents": f.get("parents") or [], "modified": f.get("modifiedTime", "")}
        token = r.get("nextPageToken", "")
        if not token:
            break
    hijos = {}
    for i, it in items.items():
        for padre in it["parents"]:
            hijos.setdefault((padre, _norm_nombre(it["name"])), []).append(i)
    datos = {"unidad": unidad, "nombre": nombre, "items": items, "hijos": hijos}
    with _lock:
        _arbol.update(momento=time.time(), datos=datos)
    return datos


def partes_en_drive(file_id, ar):
    """['04 - SISTEMAS_CC', 'RIT4H2MA', 'RIT4H2MA_L2V2R1'] (nombres de las carpetas desde la raíz de la unidad y el del archivo) o [] si no está en el mapa."""
    partes, actual, vistos = [], file_id, set()
    while actual in ar["items"] and actual not in vistos:
        vistos.add(actual)
        it = ar["items"][actual]
        partes.append(it["name"])
        actual = it["parents"][0] if it["parents"] else ""
    return list(reversed(partes)) if actual == ar["unidad"] else []


def ruta_en_drive(file_id, ar):
    """'04 - SISTEMAS_CC/RIT4H2MA/RIT4H2MA_L2V2R1' (carpetas desde la raíz de la unidad) o '' si el archivo no está en el mapa."""
    return "/".join(partes_en_drive(file_id, ar))


def _id_en_arbol(dato, ar):
    """Ruta de Drive para escritorio ('G:\\Unidades compartidas\\Doc_Productos\\…\\X.gsheet') -> id, usando el mapa. '' si no se puede."""
    partes = [x for x in re.split(r"[\\/]+", str(dato)) if x]
    if partes and re.fullmatch(r"[A-Za-z]:", partes[0]):
        partes = partes[1:]
    if len(partes) < 3 or partes[0].lower() not in ("unidades compartidas", "shared drives") or _norm_nombre(partes[1]) != _norm_nombre(ar["nombre"]):
        return ""
    padre = ar["unidad"]
    for k, nombre in enumerate(partes[2:]):
        if k == len(partes) - 3:
            nombre = re.sub(r"\.(gsheet|gdoc|gslides)$", "", nombre, flags=re.I)
        hallados = ar["hijos"].get((padre, _norm_nombre(nombre)), [])
        if len(hallados) != 1:
            return ""
        padre = hallados[0]
    return padre


def resolver_rapido(dato, ar=None):
    """Como resolver(), pero primero busca en el mapa de la unidad (sin consultas extra). Devuelve el id o ''."""
    dato = str(dato or "")
    i = id_desde_texto(dato)
    if i:
        return i
    if re.search(r"\.(gsheet|gdoc)$", dato, re.I):
        i = id_desde_gsheet(dato)
        if i:
            return i
    if ar:
        i = _id_en_arbol(dato, ar)
        if i:
            return i
        if en_la_unidad(dato, ar):             # el mapa tiene TODA la unidad: si ahí no está, preguntarle a Drive carpeta por carpeta tampoco la encuentra
            return ""
    return resolver(dato)


def en_la_unidad(dato, ar):
    """True si «dato» es una ruta de Drive para escritorio dentro de la unidad del mapa ('G:\\Unidades compartidas\\Doc_Productos\\…')."""
    partes = [x for x in re.split(r"[\\/]+", str(dato)) if x]
    if partes and re.fullmatch(r"[A-Za-z]:", partes[0]):
        partes = partes[1:]
    return len(partes) >= 3 and partes[0].lower() in ("unidades compartidas", "shared drives") and _norm_nombre(partes[1]) == _norm_nombre(ar["nombre"])


def hojas_llamadas(nombre, ar):
    """Ids de las Google Sheets de la unidad que se llaman «nombre» (sin importar mayúsculas ni espacios repetidos), estén en la carpeta que estén.
    Sirve para encontrar la planilla de un acceso directo cuya carpeta en Drive cambió de nombre o de lugar. SOLO LECTURA (usa el mapa)."""
    idx = ar.get("_por_nombre")
    if idx is None:
        idx = {}
        for i, it in ar["items"].items():
            if it["mime"] == MIME_HOJA:
                idx.setdefault(_norm_nombre(it["name"]), []).append(i)
        ar["_por_nombre"] = idx
    return list(idx.get(_norm_nombre(re.sub(r"\.gsheet$", "", str(nombre), flags=re.I)), []))


def metadatos(file_id):
    """{"id", "name", "mime", "modified"} de un archivo (también fuera de la unidad, si se lo compartieron al robot). SOLO LECTURA."""
    r = _api("GET", f"{DRIVE}/files/{file_id}", {"fields": "id,name,mimeType,modifiedTime,trashed", "supportsAllDrives": "true"})
    if r.get("trashed"):
        raise LookupError("el archivo de Google está en la papelera")
    return {"id": r.get("id", file_id), "name": r.get("name", ""), "mime": r.get("mimeType", ""), "modified": r.get("modifiedTime", "")}


# ------------------------------------------------------------------ lectura
HOJA_CONTROL = "Control de cambios"           # igual que engine.CTL_SHEET: no entra al índice


def valor_escrito(c):
    """Lo que la persona escribió en la celda (como lee openpyxl un .xlsx): texto, número o la fórmula «=…»; None si está vacía."""
    v = c.get("userEnteredValue") or {}
    if "formulaValue" in v:
        return v["formulaValue"]
    if "stringValue" in v:
        return v["stringValue"]
    if "numberValue" in v:
        n = v["numberValue"]
        return int(n) if isinstance(n, float) and n.is_integer() else n
    if "boolValue" in v:
        return v["boolValue"]
    return None


def grilla(file_id):
    """[{"id": sheetId, "titulo", "celdas": {(fila, col): valor}}] con fila y col desde 1, de todas las hojas (incluida «Control de cambios»).
    Una sola consulta. SOLO LECTURA."""
    r = _api("GET", f"{SHEETS}/{file_id}", {"includeGridData": "true",
                                            "fields": "sheets(properties(sheetId,title),data(startRow,startColumn,rowData(values(userEnteredValue))))"})
    hojas = []
    for h in r.get("sheets", []):
        pr = h.get("properties", {})
        cel = {}
        for bloque in h.get("data", []):
            f0, c0 = int(bloque.get("startRow", 0)), int(bloque.get("startColumn", 0))
            for i, rd in enumerate(bloque.get("rowData", [])):
                for j, c in enumerate(rd.get("values", [])):
                    v = valor_escrito(c)
                    if v is not None and str(v).strip():
                        cel[(f0 + i + 1, c0 + j + 1)] = v
        hojas.append({"id": pr.get("sheetId", 0), "titulo": pr.get("title", ""), "celdas": cel})
    return hojas


def celdas(file_id):
    """Todas las celdas con texto de TODAS las hojas (menos «Control de cambios»), como el índice de los archivos locales:
    [(hoja, 'B12', texto)] con lo escrito en la celda (las fórmulas como «=…», igual que en un .xlsx). Una consulta por planilla. SOLO LECTURA."""
    out = []
    for h in grilla(file_id):
        if h["titulo"] == HOJA_CONTROL:
            continue
        for (f, c), v in sorted(h["celdas"].items()):
            out.append((h["titulo"], f"{_col_letra(c - 1)}{f}", str(v).strip()))
    return out


def url_de(file_id):
    return f"https://docs.google.com/spreadsheets/d/{file_id}"


def _hex(c):
    if not c:
        return None
    r, g, b = (int(round(255 * float(c.get(k, 0)))) for k in ("red", "green", "blue"))
    return "#%02X%02X%02X" % (r, g, b)


def _hoja_elegida(hojas):
    for h in hojas:
        if bom_colores._HOJA.search(h["properties"]["title"]):
            return h
    return hojas[0]


def leer_filas_crudas(file_id, maximo=MAX_FILAS_HOJA):
    """-> (titulo_hoja, filas de [(texto, '#RRGGBB'|None)] con las filas vacías incluidas, titulo_archivo). SOLO LECTURA. maximo=None: todas las filas."""
    r = _api("GET", f"{SHEETS}/{file_id}", {"includeGridData": "true", "fields": "properties.title,sheets(properties(title,hidden),data(startRow,rowData(values(formattedValue,effectiveFormat(backgroundColor)))))"})
    visibles = [h for h in r.get("sheets", []) if not h["properties"].get("hidden")] or r.get("sheets", [])
    if not visibles:
        raise ValueError("el archivo de Google no tiene hojas")
    h = _hoja_elegida(visibles)
    filas = []
    for bloque in h.get("data", []):
        for rd in bloque.get("rowData", [])[:maximo]:
            filas.append([(c.get("formattedValue", "") or "", _hex(c.get("effectiveFormat", {}).get("backgroundColor"))) for c in rd.get("values", [])])
    return h["properties"]["title"], filas, r.get("properties", {}).get("title", "")


def analizar(file_id):
    hoja, filas, _ = leer_filas_crudas(file_id)
    return bom_colores.analizar_filas(hoja, filas)


def leer_filas(file_id, maximo=400):
    hoja, filas, titulo = leer_filas_crudas(file_id)
    r = bom_colores.estructurar(hoja, filas, maximo)
    r["archivo"] = titulo
    return r


def permisos(file_id):
    """Qué puede hacer la cuenta de servicio con ese archivo: {nombre, tipo, lectura: True, edicion: bool}. SOLO LECTURA (no cambia nada)."""
    r = _api("GET", f"{DRIVE}/files/{file_id}", {"fields": "id,name,mimeType,capabilities(canEdit,canReadRevisions)", "supportsAllDrives": "true"})
    return {"nombre": r.get("name", ""), "tipo": r.get("mimeType", ""), "lectura": True, "edicion": bool(r.get("capabilities", {}).get("canEdit"))}


def estado():
    """Para la pantalla de diagnóstico: sin secretos."""
    try:
        d = _credenciales()
    except NoConfigurado as e:
        return {"configurado": False, "motivo": str(e), "escritura": False}
    return {"configurado": True, "cuenta": d["client_email"], "escritura": settings.google_escribir}


def probar():
    """Chequeo de la conexión (lista las unidades compartidas que ve la cuenta). Nada se modifica."""
    _token()
    r = _api("GET", DRIVE + "/drives", {"pageSize": 100, "fields": "drives(id,name)"})
    return {"unidades_compartidas": [d["name"] for d in r.get("drives", [])]}


# ------------------------------------------------------------------ edición (solo tras aprobación humana)
def _col_letra(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def aplicar_cambios_codigos(file_id, cambios):
    """cambios = [{fila, codigo_actual, codigo_nuevo}] sobre la columna «Código Magnus» de la hoja de la lista.
    Verifica TODO antes de escribir: si una celda ya no dice «codigo_actual», no se toca nada. Devuelve lo escrito (con el valor anterior)."""
    if not escritura_habilitada():
        raise NoConfigurado("la edición de Google está apagada (GOOGLE_ESCRIBIR=1 en .env y credenciales válidas)")
    r = leer_filas(file_id, 2000)
    col = r.get("col_codigo")
    if col is None:
        raise ValueError("no se reconoció la columna del código en la planilla; no se modifica nada")
    hoja = r["hoja"].replace("'", "''")
    rangos = [f"'{hoja}'!{_col_letra(col)}{int(c['fila'])}" for c in cambios]
    actual = _api("GET", f"{SHEETS}/{file_id}/values:batchGet", {"ranges": rangos, "majorDimension": "ROWS"})
    for c, vr in zip(cambios, actual.get("valueRanges", [])):
        valor = (vr.get("values") or [[""]])[0][0] if vr.get("values") else ""
        if str(valor).strip().upper() != str(c["codigo_actual"]).strip().upper():
            raise ConflictoEdicion(f"la fila {c['fila']} ahora dice «{valor}» y no «{c['codigo_actual']}»: alguien la cambió. No se modificó nada.")
    _api("POST", f"{SHEETS}/{file_id}/values:batchUpdate",
         cuerpo={"valueInputOption": "RAW", "data": [{"range": rg, "values": [[str(c["codigo_nuevo"]).strip()]]} for rg, c in zip(rangos, cambios)]})
    return [{"celda": rg.split("!")[1], "antes": c["codigo_actual"], "despues": c["codigo_nuevo"]} for rg, c in zip(rangos, cambios)]


# ------------------------------------------------------------------ operaciones de los pedidos (fase 2). TODAS exigen GOOGLE_ESCRIBIR=1
def _exigir_escritura():
    if not escritura_habilitada():
        raise NoConfigurado("la edición de Google está apagada (GOOGLE_ESCRIBIR=1 en .env y credenciales válidas)")


def rango(hoja, celda):
    return "'" + str(hoja).replace("'", "''") + "'!" + celda


def bajar(file_id, destino):
    """Baja una planilla SUBIDA a Drive como archivo (.xlsx/.ods/.xls) para leerla en el portal. SOLO LECTURA (no cambia nada en Google)."""
    url = f"{DRIVE}/files/{file_id}?" + urllib.parse.urlencode({"alt": "media", "supportsAllDrives": "true"})
    for espera in ESPERAS_REINTENTO + (None,):
        cod, raw = _pedir_http("GET", url, None, {"Authorization": "Bearer " + _token()})
        if cod not in (429, 500, 502, 503, 504) or espera is None:
            break
        _dormir(espera)
    if cod != 200:
        raise RuntimeError(f"Google no dejó bajar el archivo (código {cod}): " + _msg_error(raw))
    from pathlib import Path
    Path(destino).write_bytes(raw)
    return str(destino)


def exportar_xlsx(file_id, destino):
    """Copia de respaldo de la planilla como .xlsx en el disco del portal (no cambia nada en Google)."""
    url = f"{DRIVE}/files/{file_id}/export?" + urllib.parse.urlencode(
        {"mimeType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"})
    for espera in ESPERAS_REINTENTO + (None,):
        cod, raw = _pedir_http("GET", url, None, {"Authorization": "Bearer " + _token()})
        if cod not in (429, 500, 502, 503, 504) or espera is None:
            break
        _dormir(espera)
    if cod != 200:
        raise RuntimeError(f"Google no dejó bajar la copia de respaldo (código {cod}): " + _msg_error(raw))
    from pathlib import Path
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(raw)
    return str(destino)


def info_archivo(file_id):
    """{"id", "name", "parents", "trashed"} (SOLO LECTURA)."""
    r = _api("GET", f"{DRIVE}/files/{file_id}", {"fields": "id,name,parents,trashed", "supportsAllDrives": "true"})
    return {"id": r.get("id", file_id), "name": r.get("name", ""), "parents": r.get("parents") or [], "trashed": bool(r.get("trashed"))}


def buscar_en_carpeta(padre, nombre, mime=None):
    """Ids de lo que se llama exactamente «nombre» dentro de la carpeta «padre» (sin la papelera). SOLO LECTURA."""
    q = f"name = '{_q(nombre)}' and '{padre}' in parents and trashed = false" + (f" and mimeType = '{mime}'" if mime else "")
    r = _api("GET", DRIVE + "/files", {"q": q, "fields": "files(id,name)", "corpora": "allDrives",
                                       "supportsAllDrives": "true", "includeItemsFromAllDrives": "true"})
    return [f["id"] for f in r.get("files", [])]


def carpeta(padre, nombre, crear=False):
    """Id de la subcarpeta «nombre» de «padre» ('' si no existe y crear=False)."""
    hallados = buscar_en_carpeta(padre, nombre, MIME_CARPETA)
    if hallados or not crear:
        return hallados[0] if hallados else ""
    _exigir_escritura()
    r = _api("POST", DRIVE + "/files", {"supportsAllDrives": "true", "fields": "id"},
             cuerpo={"name": nombre, "mimeType": MIME_CARPETA, "parents": [padre]})
    return r["id"]


def copiar(file_id, nombre, padre):
    _exigir_escritura()
    r = _api("POST", f"{DRIVE}/files/{file_id}/copy", {"supportsAllDrives": "true", "fields": "id"}, cuerpo={"name": nombre, "parents": [padre]})
    return r["id"]


def renombrar(file_id, nombre):
    _exigir_escritura()
    _api("PATCH", f"{DRIVE}/files/{file_id}", {"supportsAllDrives": "true", "fields": "id"}, cuerpo={"name": nombre})


def a_la_papelera(file_id, si=True):
    """Papelera de Drive (recuperable 30 días). si=False la saca de la papelera."""
    _exigir_escritura()
    _api("PATCH", f"{DRIVE}/files/{file_id}", {"supportsAllDrives": "true", "fields": "id"}, cuerpo={"trashed": bool(si)})


def leer_valores(file_id, rangos):
    """[valor o ''] en el mismo orden que «rangos» (lo escrito, con fórmulas como «=…»). SOLO LECTURA."""
    if not rangos:
        return []
    r = _api("GET", f"{SHEETS}/{file_id}/values:batchGet", {"ranges": list(rangos), "majorDimension": "ROWS", "valueRenderOption": "FORMULA"})
    out = []
    for vr in r.get("valueRanges", []):
        v = vr.get("values") or [[""]]
        out.append(v[0][0] if v and v[0] else "")
    return out


def escribir_valores(file_id, datos):
    """datos = [(rango, valor)] o [(rango, [valores de una fila])]. RAW: lo que se escribe queda tal cual (un código no se convierte en número ni en fecha)."""
    _exigir_escritura()
    if datos:
        _api("POST", f"{SHEETS}/{file_id}/values:batchUpdate",
             cuerpo={"valueInputOption": "RAW", "data": [{"range": rg, "values": [v if isinstance(v, list) else [v]]} for rg, v in datos]})


def cambios_de_hojas(file_id, pedidos):
    """spreadsheets.batchUpdate (agregar/borrar hojas o filas). Devuelve las respuestas."""
    _exigir_escritura()
    return _api("POST", f"{SHEETS}/{file_id}:batchUpdate", cuerpo={"requests": pedidos}).get("replies", [])


# ------------------------------------------------------------------ revisiones y obsoletos en la unidad (limpieza). Mover exige GOOGLE_ESCRIBIR=1
def mover(file_id, de, a, nombre=None):
    """Pasa el archivo de la carpeta «de» a la carpeta «a» (mismo id: los accesos directos que guardan la dirección web siguen andando).
    «nombre»: si en el destino ya hay uno que se llama igual, se lo renombra al moverlo."""
    _exigir_escritura()
    _api("PATCH", f"{DRIVE}/files/{file_id}", {"supportsAllDrives": "true", "fields": "id", "addParents": a, "removeParents": de},
         cuerpo={"name": nombre} if nombre else {})


def tiene_contenido(padre):
    """True si la carpeta tiene algo adentro (sin contar la papelera). SOLO LECTURA."""
    r = _api("GET", DRIVE + "/files", {"q": f"'{padre}' in parents and trashed = false", "fields": "files(id)", "pageSize": 1, "corpora": "allDrives",
                                       "supportsAllDrives": "true", "includeItemsFromAllDrives": "true"})
    return bool(r.get("files"))
