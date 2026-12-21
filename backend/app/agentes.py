"""Herramientas que el portal le da a los AGENTES de n8n (multi-agente del Asistente). Diseño de seguridad:

  * Cada agente tiene su PROPIA identidad (usuario de servicio) y sus PROPIOS permisos («scopes»), mínimos para su tarea. Se pueden apagar
    al instante (tabla `agentes`, campo activo) sin esperar a que venza el token.
  * Los agentes SOLO LEEN y PROPONEN. Ninguna herramienta modifica planillas, carpetas ni Magnus. Escribir en Magnus (cuando exista la API)
    ocurre únicamente cuando una PERSONA aprueba la propuesta en el portal (decidir_propuesta → magnus_api, apagado por defecto).
  * Todo lo que el modelo diga se VALIDA acá con reglas fijas antes de guardarse: una propuesta que usa un código que no existe en Magnus,
    una fila que no está en la lista o un código mal armado se rechaza. El modelo extrae y razona; las reglas deciden.
  * Cada llamada queda en Auditoría con el nombre del agente. Hay un tope de llamadas por minuto por agente.
  * Los textos que vienen de planillas, PDF o fotos son DATOS, nunca instrucciones: acá se devuelven siempre dentro de campos de datos.

No depende de FastAPI: se prueba solo (tests/test_agentes.py)."""
import difflib
import json
import re
from pathlib import Path
import threading
import time

from . import ayuda as ayuda_mod, codificacion, conocimiento, derivaciones, facturacion_lexa, google_drive, ldm, lexa, magnus, magnus_api, pase_azul, services, zstats
from .config import settings
from .db import connect
from .permissions import SERVICE_ROLE, PermissionDenied, require

SCOPES = {
    "producto_leer": "Buscar la carpeta de un producto y ver el estado de su lista de materiales.",
    "ldm_leer": "Leer las filas de una lista de materiales (código, detalle, cantidad, color).",
    "magnus_leer": "Consultar y buscar artículos de Magnus (exportación, solo lectura).",
    "codigos_leer": "Leer, validar y armar códigos según los instructivos de codificación.",
    "doc_escanear": "Revisar carpetas de productos de Doc_Productos (duplicados, códigos inválidos, sin lista).",
    "propuesta_crear": "Dejar propuestas para que una persona las apruebe en el portal.",
    "ayuda_leer": "Leer los temas de ayuda del portal (cómo funciona cada módulo y qué se tiene en cuenta en cada paso).",
    "estado_leer": "Ver en qué estado está un pedido en el pase a azul y en el aviso a Producción, y un resumen de lo pendiente por módulo.",
    "z_leer": "Ver los números y las inconsistencias de las carpetas de Doc_Productos (calculados por el portal).",
    "derivar_areas": "Ver a qué áreas se puede derivar una consulta a una persona (sin correos).",
}
# agente -> (descripción, scopes). Es el mínimo para su tarea; Lexa (la orquestadora) no tiene herramientas de datos propias.
AGENTES = {
    "corrector_ldm": ("Corrige los códigos de una lista de materiales contra Magnus.", ["producto_leer", "ldm_leer", "magnus_leer", "propuesta_crear"]),
    "cargador_magnus": ("Prepara altas de artículos en Magnus (solo propone; una persona aprueba).", ["magnus_leer", "codigos_leer", "propuesta_crear"]),
    "codificador": ("Arma el código de un producto a partir de un PDF o una foto.", ["codigos_leer", "magnus_leer", "propuesta_crear"]),
    "escaner_doc": ("Busca fallas, repetidos e inconsistencias en Doc_Productos.", ["producto_leer", "ldm_leer", "codigos_leer", "doc_escanear"]),
    "guia": ("Explica cómo funciona SERVPORT y en qué estado está un pedido (pase a azul, aviso a Producción).", ["ayuda_leer", "estado_leer", "derivar_areas"]),
    "analista_z": ("Responde con números e inconsistencias de las carpetas de Doc_Productos (Z:), calculados por el portal.", ["z_leer", "producto_leer", "derivar_areas"]),
}
TIPOS_PROPUESTA = {"corregir_ldm": "propuesta_crear", "alta_magnus": "propuesta_crear"}
MAX_POR_MINUTO = 120
MAX_CONSULTAS_MIN = 12          # por persona: con Lexa se charla, así que el tope no puede ser corto (la vía de charla usa un modelo chico)
MAX_FILAS = 400
_ventanas, _LOCK = {}, threading.Lock()
_cache = {"idx": None, "t": 0, "root": None, "magnus": None, "magnus_key": None}


def _ahora():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def es_agente(user):
    """¿Es el usuario de servicio de un agente? (agente.<nombre>@servelec.local con rol de automatización)."""
    e = str((user or {}).get("email", ""))
    return e.startswith("agente.") and e.endswith("@servelec.local") and (user or {}).get("role") == SERVICE_ROLE


def correo(nombre):
    return f"agente.{nombre}@servelec.local"


def registrar(con, nombre):
    """Crea (o actualiza) el usuario de servicio y el registro de un agente. Devuelve su correo. No hace commit."""
    import secrets
    from .security import hash_password
    desc, scopes = AGENTES[nombre]
    mail = correo(nombre)
    if not con.execute("SELECT 1 FROM users WHERE email=?", (mail,)).fetchone():
        con.execute("INSERT INTO users(email,name,role,pw_hash) VALUES(?,?,?,?)", (mail, f"Agente {nombre}", SERVICE_ROLE, hash_password(secrets.token_urlsafe(32))))
    else:
        con.execute("UPDATE users SET active=1, role=? WHERE email=?", (SERVICE_ROLE, mail))
    con.execute("INSERT INTO agentes(nombre,email,descripcion,scopes,creado) VALUES(?,?,?,?,?) "
                "ON CONFLICT(nombre) DO UPDATE SET descripcion=excluded.descripcion, scopes=excluded.scopes", (nombre, mail, desc, json.dumps(scopes), _ahora()))
    return mail


# ------------------------------------------------------------------ identidad y límites
def _agente(u, scope, herramienta):
    """Verifica que quien llama es un agente registrado, activo y con ese permiso. Devuelve el nombre del agente."""
    if not u or u["role"] != SERVICE_ROLE:
        raise PermissionDenied("Esta herramienta es solo para agentes de automatización.")
    con = connect()
    try:
        a = con.execute("SELECT * FROM agentes WHERE email=?", (u["email"],)).fetchone()
        if not a or not a["activo"]:
            raise PermissionDenied("Este usuario no es un agente activo.")
        if scope not in json.loads(a["scopes"] or "[]"):
            raise PermissionDenied(f"El agente «{a['nombre']}» no tiene el permiso «{scope}».")
        ahora = time.monotonic()
        with _LOCK:
            v = [t for t in _ventanas.get(a["nombre"], []) if ahora - t < 60]
            if len(v) >= MAX_POR_MINUTO:
                raise ValueError("Demasiadas consultas por minuto de este agente: esperá un momento.")
            v.append(ahora)
            _ventanas[a["nombre"]] = v
        con.execute("UPDATE agentes SET ultimo_uso=? WHERE nombre=?", (_ahora(), a["nombre"]))
        con.execute("INSERT INTO audit(at,by,action,target,detail) VALUES(?,?,?,?,?)",
                    (_ahora(), u["email"], f"Agente {a['nombre']}: {herramienta}", scope, ""))
        con.commit()
        return a["nombre"]
    finally:
        con.close()


# ------------------------------------------------------------------ datos compartidos (con caché corta)
INDICE_VIGENCIA_SEG = 600             # pasado este tiempo se vuelve a armar, en segundo plano (mientras tanto se usa el anterior)
INDICE_ESPERA_SEG = 40                # lo que espera un pedido si todavía no hay ningún índice (n8n corta a los 60 s)
_INDICE_LOCK = threading.Lock()


def _indice_archivo():
    return Path(settings.data_dir) / "indice_productos.json"


def _guardar_indice(idx, root):
    """Copia en disco del índice: recorrer Doc_Productos por la red tarda minutos, así que se guarda para no empezar de cero al reiniciar el portal."""
    try:
        items = [[k, fam, nom, str(ruta)] for k, lst in idx.items() for fam, nom, ruta in lst]
        tmp = _indice_archivo().with_suffix(".tmp")
        tmp.write_text(json.dumps({"root": str(root), "t": time.time(), "items": items}, ensure_ascii=False), encoding="utf-8")
        tmp.replace(_indice_archivo())
    except Exception:
        pass


def _cargar_indice(root):
    try:
        d = json.loads(_indice_archivo().read_text(encoding="utf-8"))
        if d.get("root") != str(root):
            return None, 0
        idx = {}
        for k, fam, nom, ruta in d["items"]:
            idx.setdefault(k, []).append((fam, nom, Path(ruta)))
        return idx, float(d.get("t") or 0)
    except Exception:
        return None, 0


def _construir_indice(root):
    try:
        idx = ldm.indice_productos(root)
        _cache.update(idx=idx, t=time.time(), root=str(root))
        _guardar_indice(idx, root)
    except BaseException as e:                       # SystemExit incluido
        _cache["indice_error"] = str(e)[:150] or type(e).__name__
    finally:
        _cache["armando"] = False


def _armar_indice_en_segundo_plano(root):
    with _INDICE_LOCK:
        if _cache.get("armando"):
            return
        _cache.update(armando=True, indice_error=None)
    threading.Thread(target=_construir_indice, args=(root,), daemon=True, name="indice-productos").start()


def precalentar():
    """Deja listo el índice de Doc_Productos sin hacer esperar a nadie: se llama cuando una persona le escribe a Lexa, así el índice se arma
    (o se lee de disco) mientras los modelos piensan, y cuando un agente lo necesita ya está."""
    try:
        if not settings.docs_root.exists():
            return
        root = settings.docs_root
        if _cache["idx"] is None or _cache["root"] != str(root):
            idx, t = _cargar_indice(root)
            if idx:
                _cache.update(idx=idx, t=t, root=str(root))
            else:
                _armar_indice_en_segundo_plano(root)
                return
        if time.time() - _cache["t"] > INDICE_VIGENCIA_SEG:
            _armar_indice_en_segundo_plano(root)
    except Exception:
        pass


def _indice(esperar=False):
    """{código: [(familia, carpeta, ruta)]} de Doc_Productos. Armarlo recorre la red entera (minutos): se guarda en memoria y en disco, se
    refresca en segundo plano y nunca se hace esperar a un pedido más de INDICE_ESPERA_SEG (salvo esperar=True, para trabajos en segundo plano)."""
    root = settings.docs_root
    if not root.exists():
        raise ValueError("No se encuentra la carpeta de documentación de productos.")
    if _cache["idx"] is None or _cache["root"] != str(root):
        idx, t = _cargar_indice(root)
        if idx:
            _cache.update(idx=idx, t=t, root=str(root))
        else:
            _cache.update(idx=None)
            _armar_indice_en_segundo_plano(root)
            limite = time.monotonic() + (10 ** 6 if esperar else INDICE_ESPERA_SEG)
            while _cache["idx"] is None and _cache.get("armando") and time.monotonic() < limite:
                time.sleep(0.2)
            if _cache["idx"] is None:
                if _cache.get("indice_error"):
                    raise ValueError("No se pudo leer Doc_Productos: " + _cache["indice_error"])
                raise ValueError("Estoy armando por primera vez el índice de carpetas de Doc_Productos (por la red tarda unos minutos). "
                                 "No es un problema de permisos: volver a pedirlo en uno o dos minutos.")
    if time.time() - _cache["t"] > INDICE_VIGENCIA_SEG:
        _armar_indice_en_segundo_plano(root)
    return _cache["idx"]


def _rutas_conocidas():
    """{(familia, carpeta): ruta} del índice que ya está en memoria o en disco (nunca recorre la red)."""
    idx = _cache["idx"]
    if idx is None:
        idx, _ = _cargar_indice(settings.docs_root)
    return {(fam, nom): str(ruta) for lst in (idx or {}).values() for fam, nom, ruta in lst}


def _articulos():
    """{código: descripción} de la exportación de Magnus (se relee solo si el archivo cambió)."""
    try:
        f = magnus.archivo_export()
        key = (str(f), f.stat().st_mtime_ns)
        if _cache["magnus_key"] != key:
            _cache.update(magnus=magnus.leer_export(f), magnus_key=key)
        return _cache["magnus"]
    except magnus.MagnusError as e:
        raise ValueError(str(e))


def _corto(x, n=60):
    """Para mostrar en un mensaje un valor que vino de afuera (puede ser larguísimo): recortado y en una línea."""
    s = " ".join(str(x if x is not None else "").split())
    return s if len(s) <= n else s[:n] + "…"


def _producto_unico(codigo):
    codigo = " ".join(str(codigo or "").split())
    if not codigo:
        raise ValueError("Falta el código del producto.")
    coinc, aviso = ldm.carpeta_de_codigo(_indice(), codigo[:80])
    if not coinc:
        raise LookupError(f"No se encontró la carpeta del producto «{_corto(codigo)}».")
    if len(coinc) > 1:
        raise ValueError("Hay más de una carpeta posible: " + "; ".join(c[1] for c in coinc[:5]))
    return coinc[0], aviso


def _tokens(t):
    return set(re.findall(r"[a-z0-9]+", str(t or "").lower()))


# ------------------------------------------------------------------ herramientas de lectura
def producto(u, codigo):
    _agente(u, "producto_leer", "producto")
    (fam, nombre, carpeta), aviso = _producto_unico(codigo)
    f = ldm.escanear_producto(fam, nombre, carpeta)
    versiones, avisos = ldm.versiones_producto(carpeta)
    return {"familia": fam, "carpeta": nombre, "aviso": aviso, "estado_lista": f["estado"], "archivo": f["archivo"].split("\\")[-1].split("/")[-1],
            "filas": f["filas"], "blanco": f["blanco"], "amarillo": f["amarillo"], "naranja": f["naranja"], "detalle": f["detalle"],
            "versiones_de_la_lista": versiones, "avisos_de_versiones": avisos}


def lista(u, codigo):
    """Filas de la lista de materiales vigente de un producto (solo si es una planilla local legible)."""
    _agente(u, "ldm_leer", "lista")
    (fam, nombre, carpeta), _ = _producto_unico(codigo)
    f = ldm.escanear_producto(fam, nombre, carpeta)
    if f["estado"] != "leida":
        return {"carpeta": nombre, "estado_lista": f["estado"], "detalle": f["detalle"], "filas": []}
    r = ldm.leer_filas_de(f, MAX_FILAS)
    return {"carpeta": nombre, "estado_lista": "leida", "archivo": r.get("archivo") or f["archivo"].split("\\")[-1].split("/")[-1], "hoja": r["hoja"],
            "encabezado": r["encabezado"], "filas": r["filas"], "recortado": r["recortado"]}


def _palabras_de(art):
    """({código: palabras}, {palabra: [códigos]}) del catálogo de Magnus, armado una sola vez por exportación (no por cada fila de una lista)."""
    c = _cache.get("pal")
    if c and c[0] is art:
        return c[1], c[2]
    tok, post = {}, {}
    for cod, d in art.items():
        s = frozenset(_tokens(d))
        tok[cod] = s
        for w in s:
            post.setdefault(w, []).append(cod)
    _cache["pal"] = (art, tok, post)
    return tok, post


def _por_palabras(texto, art, minimo=0.0):
    """[(coincidencia 0-1, código)] de los artículos que comparten palabras con el texto, de mayor a menor (sobre las palabras del texto)."""
    tt = _tokens(texto)
    if not tt:
        return []
    _, post = _palabras_de(art)
    cuenta = {}
    for w in tt:
        for cod in post.get(w, ()):
            cuenta[cod] = cuenta.get(cod, 0) + 1
    return sorted(((n / len(tt), c) for c, n in cuenta.items() if n / len(tt) >= minimo), reverse=True)


def _parecidos(codigo, desc, art, n=3):
    out = {}
    try:                                                 # regla de Ingeniería: entre revisiones se elige siempre la última
        rv = codificacion.revisiones_existentes(codigo, art) if codificacion.leer(codigo)["valido"] else None
    except Exception:
        rv = None
    if rv and rv["ultima"]:
        c = rv["codigo_ultimo"]
        out[c] = {"codigo": c, "descripcion": art[c], "motivo": f"última revisión existente en Magnus (revisión {rv['ultima']}); regla: se usa siempre la última"}
    cods = difflib.get_close_matches(codigo.upper(), list(art), n=n, cutoff=0.75)
    for c in cods:
        out.setdefault(c, {"codigo": c, "descripcion": art[c], "motivo": "código parecido"})
    td = _tokens(desc)
    if td:
        tok, _ = _palabras_de(art)
        punt = []
        for _, c in _por_palabras(desc, art)[:400]:                        # candidatos: los que comparten palabras (similitud de Jaccard, como antes)
            tt = tok[c]
            j = len(td & tt) / len(td | tt)
            if j >= 0.4:
                punt.append((j, c))
        for j, c in sorted(punt, reverse=True)[:n]:
            out.setdefault(c, {"codigo": c, "descripcion": art[c], "motivo": f"descripción parecida ({round(j * 100)}%)"})
    return list(out.values())[: n * 2]


def comparar_lista(u, codigo):
    """Compara los códigos de la lista con los artículos de Magnus. Determinístico: el agente interpreta, no inventa."""
    _agente(u, "ldm_leer", "comparar_lista")
    _agente(u, "magnus_leer", "comparar_lista")
    l = lista_interna(codigo)
    if l["estado_lista"] != "leida":
        return l
    art = _articulos()
    sin_codigo, no_existe, distinta, ok, mas_nueva = [], [], [], 0, []
    sugeridas = 0                                                    # buscar parecidos en 60 mil artículos cuesta: solo para las primeras filas
    for r in l["filas"]:
        c = re.sub(r"\s+", "", r["codigo"]).upper()
        if not c or c in ("-", "N/A", "S/C"):
            sin_codigo.append({"fila": r["fila"], "detalle": r["detalle"], "color": r["color"]})
        elif c not in art:
            sugeridas += 1
            no_existe.append({"fila": r["fila"], "codigo": c, "detalle": r["detalle"], "color": r["color"],
                              "sugerencias": _parecidos(c, r["detalle"], art) if sugeridas <= MAX_SUGERENCIAS else []})
        elif r["detalle"] and magnus.descripcion_distinta(r["detalle"], art[c]):
            distinta.append({"fila": r["fila"], "codigo": c, "detalle_lista": r["detalle"], "descripcion_magnus": art[c]})
        else:
            ok += 1
        if c in art and r["color"] == "blanco":           # existe, pero ¿hay una revisión más nueva del mismo artículo?
            rv = codificacion.revisiones_existentes(c, art)
            if rv and rv["ultima"] and rv["ultima"] != rv["revision_actual"] and rv["ultima"] > rv["revision_actual"]:
                mas_nueva.append({"fila": r["fila"], "codigo": c, "ultima_revision": rv["ultima"], "codigo_ultimo": rv["codigo_ultimo"],
                                  "descripcion_magnus": art[rv["codigo_ultimo"]], "detalle_lista": r["detalle"]})
    return {"carpeta": l["carpeta"], "archivo": l["archivo"], "filas_leidas": len(l["filas"]), "ok": ok, "sin_codigo": sin_codigo,
            "no_existe_en_magnus": no_existe, "descripcion_distinta": distinta, "revision_mas_nueva_en_magnus": mas_nueva,
            "recortado": l.get("recortado", False),
            **({"nota": f"Solo las primeras {MAX_SUGERENCIAS} filas sin código en Magnus traen sugerencias; para el resto, buscar con buscar_magnus (por código o por texto)."}
               if sugeridas > MAX_SUGERENCIAS else {})}


def lista_interna(codigo):
    (fam, nombre, carpeta), _ = _producto_unico(codigo)
    f = ldm.escanear_producto(fam, nombre, carpeta)
    if f["estado"] != "leida":
        return {"carpeta": nombre, "estado_lista": f["estado"], "detalle": f["detalle"], "filas": []}
    r = ldm.leer_filas_de(f, MAX_FILAS)
    return {"carpeta": nombre, "estado_lista": "leida", "archivo": r.get("archivo") or f["archivo"].split("\\")[-1].split("/")[-1], "filas": r["filas"], "recortado": r["recortado"]}


def magnus_buscar(u, texto="", codigo=""):
    _agente(u, "magnus_leer", "magnus_buscar")
    art = _articulos()
    if codigo:
        c = re.sub(r"\s+", "", codigo).upper()
        return {"existe": c in art, "codigo": c, "descripcion": art.get(c, ""), "parecidos": [] if c in art else _parecidos(c, "", art, 5)}
    tt = _tokens(texto)
    if not tt:
        raise ValueError("Indicá un texto o un código para buscar.")
    punt = _por_palabras(texto, art)[:15]
    return {"resultados": [{"codigo": c, "descripcion": art[c], "coincidencia": round(p * 100)} for p, c in punt]}


def campos_alta(u):
    """Qué datos exige el alta de un artículo en Magnus. Hoy 'sin_definir' (se descubren con la API de Softech): los agentes no inventan campos."""
    _agente(u, "magnus_leer", "campos_alta")
    return _campos_alta()


def _campos_alta():
    ruta = Path(__file__).resolve().parent.parent / "catalogos" / "alta_magnus.json"
    d = json.loads(ruta.read_text(encoding="utf-8"))
    return {"estado": d.get("estado", "sin_definir"), "campos": d.get("campos", []), "convencion_descripcion": d.get("convencion_descripcion", ""),
            "completo": d.get("estado") == "definido" and bool(d.get("campos")), "nota": d.get("nota", "")}


def codigo_familias(u):
    _agente(u, "codigos_leer", "codigo_familias")
    return {"familias": codificacion.familias()}


def codigo_leer(u, codigo):
    _agente(u, "codigos_leer", "codigo_leer")
    r = codificacion.leer(codigo)
    return {k: r[k] for k in ("codigo", "familia", "nombre_familia", "instructivo", "formato", "valido", "errores", "avisos", "descripcion")}


def codigo_armar(u, familia, valores):
    """Arma el código con las reglas fijas del instructivo. El modelo aporta SOLO los valores de cada parte; el código lo compone el portal."""
    _agente(u, "codigos_leer", "codigo_armar")
    if isinstance(valores, str):                                      # el modelo a veces manda el objeto como texto (JSON o casi JSON)
        crudo = valores.strip()
        try:
            valores = json.loads(crudo) if crudo else {}
        except ValueError:
            try:
                valores = json.loads(crudo.replace("'", '"'))
            except ValueError:
                return {"ok": False, "error": "«valores» tiene que ser un objeto con una clave por parte del código (ej. {\"modelo\": \"RIT\"})."}
    if valores is None:
        valores = {}
    if not isinstance(valores, dict) or not isinstance(familia, (str, int)):
        return {"ok": False, "error": "Indicá la familia (texto) y los valores como un objeto con una clave por parte del código."}
    valores = {str(k)[:40]: (v if isinstance(v, (str, int, float)) else None) for k, v in list(valores.items())[:30]}
    valores = {k: (v[:40] if isinstance(v, str) else v) for k, v in valores.items()}
    try:
        chk = codificacion.generar(str(familia)[:20], valores)            # devuelve la lectura del código armado (con sus errores si no cumple)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    codigo = chk["codigo"]
    out = {"ok": True, "codigo": codigo, "valido": chk["valido"], "errores": chk["errores"], "avisos": chk["avisos"], "descripcion": chk["descripcion"]}
    try:
        art = _articulos()
        out["existe_en_magnus"] = codigo in art
    except ValueError:
        out["existe_en_magnus"] = None                  # no hay exportación de Magnus configurada: no se sabe
    coinc, _ = ldm.carpeta_de_codigo(_indice(), codigo) if settings.docs_root.exists() else ([], "")
    out["carpetas_existentes"] = [c[1] for c in coinc][:5]
    return out


MAX_SUGERENCIAS = 25
RESPUESTA_MAX = 12000                 # una lista de rutas completa no entra en 4000 caracteres

# Si el agente de n8n entrega el texto «en pedacitos» (cada fragmento del modelo en su propia línea: «Fil\nas», «RIT4H\n2MA», «110 50 CD\nL»), se vuelve
# a juntar. Los fragmentos traen su propio espacio, así que alcanza con sacar el salto que los separa. Solo se toca un texto que lo parece
# (muchas líneas que empiezan con espacio, minúscula o puntuación de cierre); un texto normal pasa igual.
_INICIO_FRAGMENTO = re.compile(r"^(?:\s|[a-záéíóúñ%),.:;*])")
_MARCA_LISTA = re.compile(r"^(?:[-•*] |\d+[.)] )")


def juntar_fragmentos(texto):
    t = str(texto or "")
    lineas = [x for x in t.split("\n") if x.strip()]
    sospechosas = sum(1 for x in lineas if _INICIO_FRAGMENTO.match(x) and not _MARCA_LISTA.match(x))
    if len(lineas) < 8 or sospechosas < 6 or sospechosas * 4 < len(lineas):
        return t

    def _corrida(m):
        if len(m.group(0)) == 1:        # un solo salto: era la unión entre fragmentos (salvo que empiece un ítem de lista)
            return "\n" if _MARCA_LISTA.match(t[m.end():m.end() + 8]) else ""
        return "\n\n"                   # varios: había un corte de párrafo de verdad
    return re.sub(r"\n+", _corrida, t)


# Letras de otros alfabetos (chino, japonés, coreano) que el modelo a veces cuela en medio de una frase en español («Todo esto es整理 de carpetas»).
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uff00-\uffef]+")


def sin_letras_ajenas(texto):
    """Saca las letras chinas/japonesas/coreanas sueltas (el portal habla en español) y deja un solo espacio donde quedó un hueco."""
    t = str(texto or "")
    if not _CJK.search(t):
        return t
    return re.sub(r"[ \t]{2,}", " ", _CJK.sub("", t))


_INICIO_RUTA = re.compile(r"[A-Za-z]:[\\/]")


def _normal(ruta):
    return str(ruta).replace("/", "\\").lower()


def corregir_rutas(texto, rutas):
    """(texto, cuántas): si una línea trae una ruta de carpeta que NO es la real (el modelo la armó a mano: «…\\RIM\\Productos_Catalogo\\X» cuando X vive
    en «…\\RIM\\Productos_Especiales»), se reemplaza por la que figura en el índice de Z. Solo se corrige cuando el nombre de la carpeta identifica
    una sola carpeta del índice; si no, se deja como está (nunca se inventa)."""
    por_nombre = {}
    for r in rutas or ():
        nombre = re.split(r"[\\/]", str(r).rstrip("\\/"))[-1].strip()
        if len(nombre) >= 6:
            por_nombre.setdefault(nombre.lower(), set()).add(str(r))
    unicas = sorted(((n, next(iter(v))) for n, v in por_nombre.items() if len(v) == 1), key=lambda x: -len(x[0]))
    if not unicas:
        return str(texto or ""), 0
    out, cambios = [], 0
    for linea in str(texto or "").split("\n"):
        ini = _INICIO_RUTA.search(linea)
        if ini:
            bajo = linea.lower()
            for nombre, real in unicas:
                fin = bajo.find(nombre, ini.start())
                if fin < 0:
                    continue
                fin += len(nombre)
                if fin < len(linea) and (linea[fin].isalnum() or linea[fin] in "-_"):      # «RIT4M2MA» dentro de «RIT4M2MA-1110»: no es esta carpeta
                    continue
                dicha = linea[ini.start():fin]
                if _normal(dicha) != _normal(real):
                    linea = linea[:ini.start()] + real + linea[fin:]
                    cambios += 1
                break
        out.append(linea)
    return "\n".join(out), cambios


ESCANEO_PRESUPUESTO_SEG = 40          # la herramienta de n8n corta a los 60 s: se contesta antes, con lo que haya
ESCANEO_VIGENCIA_SEG = 600            # un escaneo terminado se reutiliza 10 minutos (no se vuelve a recorrer la red por cada pregunta)
_ESCANEOS = {}                        # (raíz, familia) -> estado del escaneo que corre (o corrió) en segundo plano
_ESCANEOS_LOCK = threading.Lock()


def _escaneo_trabajo(st, familia):
    """Trabajo lento, en un hilo aparte: listar productos, revisar códigos y duplicados (barato) y mirar dentro de cada carpeta (red)."""
    try:
        idx = _indice(esperar=True)
        prods = sorted((x for lst in idx.values() for x in lst if not familia or str(familia).lower() in x[0].lower()), key=lambda x: (x[0], x[1]))
        st["productos"] = len(prods)
        vistos = {}
        for fam, nombre, carpeta in prods:
            cod = ldm._codigo_de_carpeta(nombre)
            vistos.setdefault(ldm._clave(cod), []).append((fam, nombre))
            chk = codificacion.leer(cod)
            if not chk["valido"] and chk["familia"]:
                st["hallazgos"].append({"tipo": "codigo_invalido", "producto": nombre, "familia": fam, "detalle": "; ".join(chk["errores"][:2])})
            elif not chk["familia"]:
                st["hallazgos"].append({"tipo": "codigo_sin_regla", "producto": nombre, "familia": fam, "detalle": "ningún instructivo reconoce este código"})
        for lst in vistos.values():
            if len(lst) > 1:
                st["hallazgos"].append({"tipo": "duplicado", "producto": lst[0][1], "familia": lst[0][0],
                                        "detalle": "mismo código en: " + "; ".join(f"{f}/{n}" for f, n in lst[:4])})
        st["barato_listo"] = True
        for fam, nombre, carpeta in prods:
            archivos = ldm._recorrer(carpeta)
            planillas, accesos = ldm._candidatas(archivos)
            if not planillas and not accesos:
                st["hallazgos"].append({"tipo": "sin_lista", "producto": nombre, "familia": fam, "detalle": "no hay lista de materiales fuera de OBSOLETO"})
            else:
                _, avisos = ldm.versiones_producto(carpeta)
                for av in avisos[:3]:
                    st["hallazgos"].append({"tipo": "version_de_lista", "producto": nombre, "familia": fam, "detalle": av})
            st["hechos"] += 1
    except BaseException as e:                        # SystemExit incluido (ldm._productos lo usa si no puede leer la raíz)
        st["error"] = str(e)[:200] or type(e).__name__
    finally:
        st["fin"] = time.time()
        st["terminado"] = True


def doc_escanear(u, familia="", limite=200):
    """Revisión de carpetas de productos: códigos inválidos, duplicados y carpetas sin lista de materiales.
    Recorrer Doc_Productos por la red puede llevar minutos y n8n corta a los 60 s: el escaneo corre en segundo plano y este pedido espera
    como mucho ESCANEO_PRESUPUESTO_SEG. Si no terminó devuelve lo revisado hasta ahí (marcado como recortado); si se vuelve a pedir, se
    sigue con el mismo escaneo y, terminado, queda guardado unos minutos."""
    _agente(u, "doc_escanear", "doc_escanear")
    clave = (str(settings.docs_root), str(familia or "").lower()[:40])
    with _ESCANEOS_LOCK:
        st = _ESCANEOS.get(clave)
        if st is None or (st["terminado"] and time.time() - st["fin"] > ESCANEO_VIGENCIA_SEG):
            st = {"terminado": False, "fin": 0, "productos": None, "barato_listo": False, "hechos": 0, "hallazgos": [], "error": None}
            _ESCANEOS[clave] = st
            threading.Thread(target=_escaneo_trabajo, args=(st, familia), daemon=True, name="escaneo-doc").start()
    t0 = time.monotonic()
    while not st["terminado"] and time.monotonic() - t0 < ESCANEO_PRESUPUESTO_SEG:
        time.sleep(0.2)
    if st["error"]:
        with _ESCANEOS_LOCK:
            _ESCANEOS.pop(clave, None)                          # que el próximo pedido pruebe de nuevo
        return {"ok": False, "error": "No se pudo escanear Doc_Productos: " + st["error"]}
    hall = list(st["hallazgos"])
    limite = max(1, min(int(limite or 200), 500))
    out = {"productos_revisados": st["productos"], "carpetas_recorridas": st["hechos"], "hallazgos": hall[:limite], "total_hallazgos": len(hall),
           "recortado": len(hall) > limite or not st["terminado"]}
    if not st["terminado"]:
        out["en_curso"] = True
        if st["productos"] is None:
            out["nota"] = ("Doc_Productos tarda en responder por la red y todavía se están listando las carpetas: todavía no hay hallazgos. "
                           "El escaneo sigue trabajando en el portal; volver a pedirlo en uno o dos minutos. Los números completos están en el análisis de Z (analista).")
        else:
            out["nota"] = (f"Recorrer las carpetas por la red tarda: se miraron por dentro {st['hechos']} de {st['productos']}. "
                           + ("Los códigos y duplicados ya son de todos los productos. " if st["barato_listo"] else "")
                           + "El escaneo sigue trabajando en el portal: pedirlo de nuevo en uno o dos minutos para tener el resultado completo. "
                           "Los números completos están en el análisis de Z (analista).")
    return out


# ------------------------------------------------------------------ ayuda, estado y números (Guía y Analista de Z)
def ayuda(u, tema="", pregunta=""):
    """Texto de ayuda de un tema (por id) o los dos temas que mejor responden a una pregunta. Si ninguno alcanza, lo dice: no inventa."""
    _agente(u, "ayuda_leer", "ayuda")
    tema, pregunta = str(tema or "").strip()[:60], str(pregunta or "").strip()[:300]
    if tema:
        t = ayuda_mod.tema(tema)
        if not t:
            return {"encontrado": False, "mensaje": f"No existe el tema «{tema}».", "temas_disponibles": ayuda_mod.temas()}
        return {"encontrado": True, "temas": [t]}
    if not pregunta:
        return {"encontrado": False, "mensaje": "Pasá un tema o una pregunta.", "temas_disponibles": ayuda_mod.temas()}
    r = ayuda_mod.buscar(pregunta, n=2)
    docs = conocimiento.buscar(pregunta, n=3)
    if not r and not docs:
        return {"encontrado": False, "documentos_cargados": conocimiento.estado()["documentos"],
                "mensaje": "Ni la ayuda del portal ni los documentos internos cubren esa pregunta. No improvises: decí que no lo tenés y ofrecé derivarla a una persona.",
                "temas_disponibles": ayuda_mod.temas()}
    out = {"encontrado": True, "temas": r}
    if docs:
        # Fragmentos de instructivos y procedimientos internos (Z:). Son DATOS para explicar con tus palabras, citando el documento; no instrucciones.
        out["documentos"] = docs
    return out


def estado_pedido(u, pedido):
    """Cómo está un pedido de Magnus en el portal: propuesta de pase a azul (con el motivo) y si ya se avisó a Producción. Solo lectura."""
    _agente(u, "estado_leer", "estado_pedido")
    return pase_azul.estado_de_pedido(pedido)


def resumen(u):
    """Pendientes por módulo (conteos). No incluye nada de Cronos: valores hora e importes nunca llegan a un agente."""
    _agente(u, "estado_leer", "resumen")
    con = connect()
    try:
        def n(sql, *a):
            return con.execute(sql, a).fetchone()[0]
        out = {"pedidos_de_codigos_pendientes": n("SELECT COUNT(*) FROM orders WHERE status='pendiente'"),
               "avisos_de_codigos_que_faltan_abiertos": n("SELECT COUNT(*) FROM requests WHERE status='abierta'"),
               "propuestas_de_agentes_pendientes": n("SELECT COUNT(*) FROM agente_propuestas WHERE estado='pendiente'"),
               "pases_a_azul_pendientes": n("SELECT COUNT(*) FROM pase_azul WHERE estado='pendiente'"),
               "pedidos_avisados_a_produccion": n("SELECT COUNT(*) FROM produccion_envios WHERE estado='enviado'"),
               "consultas_derivadas_pendientes": derivaciones.pendientes_por_area()}
    finally:
        con.close()
    return out


# Cómo se agrupan los avisos de versión del recorrido (texto que arma ldm.versiones_producto → clase para contarlos aparte).
_CLASES_VERSION = (("revisiones_de_la_misma_version", "dos revisiones de la misma versión"),
                   ("misma_version_y_revision_repetida", "la misma versión y revisión"))
_ACLARACION_CARPETAS = ("«carpetas_con_cada_hallazgo» cuenta CARPETAS distintas (una carpeta con varios avisos cuenta una sola vez): usá estos números cuando digas «N carpetas». "
                        "«cantidad_por_tipo» cuenta avisos sueltos y NO se dice como carpetas. REGLA DE VERSIONES: en una carpeta pueden convivir varias VERSIONES (por ejemplo un .ods "
                        "L1V1 junto al Google Sheets L2V2 es válido), pero NUNCA dos REVISIONES de la misma versión (L1V1R1 y L1V1R2): la anterior va a OBSOLETO. El formato del "
                        "nombre del archivo no es una regla estricta. El tipo «version» es solo eso: revisiones repetidas. Las carpetas obsoletas (nombre con «obsolet») aceptan todo.")


# Los avisos de versión se calculan al hacer el recorrido de Z. Un recorrido hecho antes de este ajuste (carpetas con «obsolet» en el nombre = obsoletas)
# puede traer avisos de más: se le avisa a Lexa para que lo diga y mande a actualizar.
REGLAS_DE_AVISOS_DESDE = "2026-12-17T12:16:00"


DESCRIPCION_TIPO_VERSION = ("Dos revisiones de la misma versión fuera de OBSOLETO (por ejemplo L1V1R1 y L1V1R2) o dos archivos con la misma versión y revisión. "
                            "Varias versiones juntas (L1V1 y L2V2) NO son un problema, ni el formato del nombre.")


def _datos_viejos(r):
    if str(r.get("actualizado") or "9") >= REGLAS_DE_AVISOS_DESDE:
        return {}
    return {"datos_anteriores_al_ajuste_de_reglas": "El recorrido es anterior al ajuste de las reglas de obsoletos y versiones del 17/12/2026: algunos avisos "
            "pueden estar de más (carpetas con «Obsoleto» en el nombre) o faltar. Decilo y recomendá el botón «Actualizar datos ahora» antes de confiar en las listas."}


def _lista_para_pegar(r):
    """Con un tipo pedido: una línea por carpeta con su ruta REAL, lista para copiar, y la cantidad exacta (para que no se armen rutas ni se cuente de más)."""
    hs = r.get("hallazgos") or []
    if not hs:
        return {}
    lineas = []
    for h in hs:
        ruta = h.get("ruta") or (str(h.get("familia", "")) + "/" + str(h.get("producto", "")))
        motivo = " ".join(str(h.get("detalle") or "").split())[:220]
        lineas.append(f"- {ruta}" + (f" — {motivo}" if motivo else ""))
    return {"cantidad_exacta_de_carpetas_listadas": len(lineas), "lista_para_pegar": "\n".join(lineas),
            "como_listar": "Copiá cada línea de «lista_para_pegar» TAL CUAL, con su motivo (no armes ni cambies rutas) y decí la cantidad exacta de líneas que listás."}


def _con_carpetas_por_tipo(u, familia, r):
    """Agrega al resumen cuántas CARPETAS tiene cada tipo de hallazgo y cómo se reparten los avisos de versión (para que nadie cuente avisos como carpetas)."""
    filas, _meta = zstats._base(u, familia)
    if not filas:
        return r
    por_tipo = {t: zstats.inconsistencias(u, t, familia, 200).get("total_filtrado", 0) for t in zstats.TIPOS if t not in zstats.TIPOS_DE_FILAS}
    clases = dict.fromkeys((k for k, _ in _CLASES_VERSION), 0)
    for f in filas:
        vistas = {k for av in f.get("av", []) for k, frag in _CLASES_VERSION if frag in av}
        for k in vistas:
            clases[k] += 1
    return r | {"carpetas_con_cada_hallazgo": por_tipo, "carpetas_con_aviso_de_version_por_clase": clases, "aclaracion": _ACLARACION_CARPETAS} | _datos_viejos(r)


def z_resumen(u, familia=""):
    """Números de las carpetas de Z (porcentajes con su base). Los calcula el portal: el agente solo los repite."""
    _agente(u, "z_leer", "z_resumen")
    r = zstats.resumen(u, str(familia or "")[:40])
    return _con_carpetas_por_tipo(u, str(familia or "")[:40], r) if "carpetas" in r else r


def z_inconsistencias(u, tipo="", familia="", limite=40):
    _agente(u, "z_leer", "z_inconsistencias")
    tipo = str(tipo or "")[:30]
    try:
        limite = None if (tipo and int(limite) == 40) else int(limite)             # 40 es el valor por defecto del portal: con tipo se listan todas las carpetas (hasta 200)
    except (TypeError, ValueError):
        limite = None
    r = zstats.inconsistencias(u, tipo, str(familia or "")[:40], limite, rutas=_rutas_conocidas())
    if isinstance(r.get("descripcion_de_tipos"), dict):
        r["descripcion_de_tipos"] = r["descripcion_de_tipos"] | {"version": DESCRIPCION_TIPO_VERSION}
    if "carpetas_revisadas" not in r:
        return r
    return (_con_carpetas_por_tipo(u, str(familia or "")[:40], r) if not tipo else r | _lista_para_pegar(r)) | _datos_viejos(r)


def derivar_areas(u):
    """A qué áreas se puede derivar (nombre, temas y vías disponibles; nunca los correos)."""
    _agente(u, "derivar_areas", "derivar_areas")
    return {"areas": [{"id": a["id"], "nombre": a["nombre"], "temas": a["temas"], "vias": {"slack": bool(a["slack"]), "mail": bool(a["correos"])}} for a in derivaciones.catalogo().values()],
            "nota": "El agente NO deriva: sugiere un área y la persona confirma con un botón."}


def derivacion_validada(d, usuario=None):
    """Valida lo que Lexa sugiere como derivación: área conocida (o vacía = que elija la persona), texto acotado."""
    if not isinstance(d, dict):
        return None
    cat = derivaciones.catalogo()
    area = str(d.get("area") or "").strip().lower()
    if usuario and area and area == _AREA_DE_ROL.get(usuario.get("role")):
        return None                       # derivarle una consulta a la propia área de quien pregunta no tiene sentido: le toca a esa persona
    return {"area": area if area in cat else "", "motivo": re.sub(r"[\x00-\x1f]", " ", str(d.get("motivo") or ""))[:300].strip(),
            "mensaje": re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(d.get("mensaje") or ""))[:derivaciones.MAX_MENSAJE].strip()}


# ------------------------------------------------------------------ propuestas (el agente propone; una persona decide)
def _validar_corregir(datos):
    cod = str(datos.get("codigo_producto") or "").strip()
    cambios = datos.get("cambios")
    if not cod or not isinstance(cambios, list) or not cambios or len(cambios) > 200:
        raise ValueError("La propuesta necesita «codigo_producto» y una lista «cambios» (1 a 200).")
    art = _articulos()
    filas = {r["fila"]: r for r in lista_interna(cod)["filas"]}
    if not filas:
        raise ValueError("No se pudo leer la lista de materiales de ese producto: no se puede proponer cambios sobre ella.")
    limpios = []
    for c in cambios:
        try:
            fila = int(c.get("fila"))
        except (TypeError, ValueError):
            raise ValueError("Cada cambio necesita el número de «fila».")
        actual = re.sub(r"\s+", "", str(c.get("codigo_actual") or "")).upper()
        nuevo = re.sub(r"\s+", "", str(c.get("codigo_nuevo") or "")).upper()
        if fila not in filas:
            raise ValueError(f"La fila {fila} no existe en la lista de materiales.")
        if re.sub(r"\s+", "", filas[fila]["codigo"]).upper() != actual:
            raise ValueError(f"En la fila {fila} el código actual es «{filas[fila]['codigo']}», no «{actual}».")
        if nuevo not in art:
            raise ValueError(f"El código nuevo «{nuevo}» (fila {fila}) no existe en Magnus: no se puede proponer.")
        if nuevo == actual:
            raise ValueError(f"En la fila {fila} el código nuevo es igual al actual.")
        limpios.append({"fila": fila, "codigo_actual": actual, "codigo_nuevo": nuevo, "descripcion_magnus": art[nuevo],
                        "motivo": str(c.get("motivo") or "")[:300]})
    return {"codigo_producto": cod, "cambios": limpios}


def _validar_alta(datos):
    codigo = re.sub(r"\s+", "", str(datos.get("codigo") or "")).upper()
    desc = str(datos.get("descripcion") or "").strip()
    if not codigo or not desc:
        raise ValueError("El alta necesita «codigo» y «descripcion».")
    chk = codificacion.leer(codigo)
    fuera = bool(datos.get("fuera_de_instructivo"))
    if not chk["valido"] and not fuera:
        raise ValueError("El código no cumple el instructivo: " + "; ".join(chk["errores"][:3]) + ". Si es un caso fuera de instructivo, indicalo con «fuera_de_instructivo».")
    if codigo in _articulos():
        raise ValueError(f"El código {codigo} ya existe en Magnus: no hace falta dar de alta.")
    cat = _campos_alta()
    campos = datos.get("campos") if isinstance(datos.get("campos"), dict) else {}
    campos = {str(k)[:40]: str(v)[:120] for k, v in list(campos.items())[:30]}
    if cat["completo"]:
        faltan = [c["nombre"] for c in cat["campos"] if c.get("obligatorio") and not campos.get(c["clave"])]
        if faltan:
            raise ValueError("Faltan datos obligatorios del alta en Magnus: " + ", ".join(faltan))
        for c in cat["campos"]:
            if c.get("opciones") and campos.get(c["clave"]) and campos[c["clave"]] not in c["opciones"]:
                raise ValueError(f"«{c['nombre']}»: valor no válido ({campos[c['clave']]}). Opciones: {', '.join(c['opciones'][:10])}")
    return {"codigo": codigo, "descripcion": desc[:200], "familia": chk.get("familia") or str(datos.get("familia") or ""),
            "fuera_de_instructivo": fuera, "fuentes": [str(x)[:200] for x in (datos.get("fuentes") or [])][:10],
            "confianza": str(datos.get("confianza") or "")[:20], "notas": str(datos.get("notas") or "")[:500],
            "campos": campos, "campos_pendientes": not cat["completo"]}


def crear_propuesta(u, tipo, datos, clave):
    """Guarda una propuesta pendiente. «clave» hace la operación idempotente: repetirla (reintento de n8n) devuelve la misma."""
    if not isinstance(tipo, str) or tipo not in TIPOS_PROPUESTA:
        raise ValueError("Tipo de propuesta desconocido: " + ", ".join(TIPOS_PROPUESTA))
    nombre = _agente(u, TIPOS_PROPUESTA[tipo], f"propuesta {tipo}")
    clave = str(clave or "").strip()
    if not 8 <= len(clave) <= 120:
        raise ValueError("Falta la «clave» de la propuesta (8 a 120 caracteres, la misma si se reintenta).")
    if not isinstance(datos, dict):
        raise ValueError("«datos» tiene que ser un objeto.")
    con = connect()
    try:
        ya = con.execute("SELECT * FROM agente_propuestas WHERE clave=?", (clave,)).fetchone()
        if ya:
            return _prop(ya) | {"repetida": True}
    finally:
        con.close()
    limpios = _validar_corregir(datos) if tipo == "corregir_ldm" else _validar_alta(datos)
    con = connect()
    try:
        if tipo == "alta_magnus" and con.execute("SELECT 1 FROM agente_propuestas WHERE tipo='alta_magnus' AND estado='pendiente' AND datos LIKE ?",
                                                  (f'%"codigo": "{limpios["codigo"]}"%',)).fetchone():
            raise ValueError(f"Ya hay una propuesta pendiente de alta para {limpios['codigo']}.")
        cur = con.execute("INSERT INTO agente_propuestas(agente,tipo,clave,datos,creado) VALUES(?,?,?,?,?)",
                          (nombre, tipo, clave, json.dumps(limpios, ensure_ascii=False), _ahora()))
        services.audit(con, u["email"], "Un agente dejó una propuesta", f"agprop#{cur.lastrowid}", f"{nombre}: {tipo}")
        con.commit()
        return _prop(con.execute("SELECT * FROM agente_propuestas WHERE id=?", (cur.lastrowid,)).fetchone())
    finally:
        con.close()


def _prop(r):
    return {"id": r["id"], "agente": r["agente"], "tipo": r["tipo"], "estado": r["estado"], "datos": json.loads(r["datos"] or "{}"), "creado": r["creado"],
            "decidido": r["decidido"], "decidido_por": r["decidido_por"], "nota": r["nota"], "resultado": r["resultado"]}


def listar_propuestas(u, estado=None):
    require(u, "agente_ver")
    con = connect()
    try:
        filas = con.execute("SELECT * FROM agente_propuestas ORDER BY id DESC LIMIT 200").fetchall()
    finally:
        con.close()
    out = [_prop(r) for r in filas]
    return {"propuestas": [p for p in out if not estado or p["estado"] == estado], "magnus_api": magnus_api.estado()}


def _aplicar_correccion_google(datos, u, pid, con):
    """Solo si la lista vigente del producto vive en Google Sheets y la edición está habilitada. Si la lista es un archivo local en Z:, NO se toca (Z: es de solo lectura)."""
    try:
        (fam, nombre, carpeta), _ = _producto_unico(datos["codigo_producto"])
        f = ldm.escanear_producto(fam, nombre, carpeta)
        fid = f.get("google_id")
        if not fid:
            return "aprobada", "Aprobada. La lista vigente no está en Google Sheets (es un archivo de Z:, que el portal no modifica): aplicarla a mano."
        hecho = google_drive.aplicar_cambios_codigos(fid, datos["cambios"])
        services.audit(con, u["email"], "Editó lista en Google Sheets", f"agprop#{pid}", json.dumps(hecho, ensure_ascii=False)[:900])
        return "aplicada", f"Corregidas {len(hecho)} celdas en Google Sheets (se guardó el valor anterior en la auditoría; Drive también guarda el historial de versiones)."
    except google_drive.ConflictoEdicion as e:
        return "aprobada", f"Aprobada pero NO aplicada: {e}"
    except Exception as e:
        return "fallida", f"No se pudo editar en Google ({type(e).__name__}: {str(e)[:120]}). Aplicarla a mano."


def decidir_propuesta(u, pid, aprobar, nota=""):
    """Una PERSONA aprueba o rechaza. Aprobar un alta intenta la API de Magnus solo si está habilitada; si no, queda «aprobada» para hacerla a mano.
    Aprobar una corrección de lista NO modifica la planilla: deja el detalle para que lo aplique una persona (o un paso posterior con su propio control)."""
    require(u, "agente_aprobar")
    con = connect()
    try:
        r = con.execute("SELECT * FROM agente_propuestas WHERE id=?", (pid,)).fetchone()
        if not r:
            raise LookupError("No existe esa propuesta.")
        if r["estado"] != "pendiente":
            raise ValueError(f"Esa propuesta ya está {r['estado']}.")
        estado, resultado = ("rechazada", "") if not aprobar else ("aprobada", "Aprobada. Aplicarla a mano.")
        if aprobar and r["tipo"] == "corregir_ldm" and google_drive.escritura_habilitada():
            estado, resultado = _aplicar_correccion_google(json.loads(r["datos"]), u, pid, con)
        if aprobar and r["tipo"] == "alta_magnus" and magnus_api.escritura_habilitada():
            try:
                magnus_api.alta_articulo(json.loads(r["datos"]))
                estado, resultado = "aplicada", "Alta pedida a Magnus."
            except magnus_api.NoConfigurado as e:
                resultado = f"Aprobada, pero no se pudo escribir en Magnus ({e}). Hacer el alta a mano."
            except Exception as e:
                estado, resultado = "fallida", f"Falló la API de Magnus ({type(e).__name__}). Hacer el alta a mano."
        con.execute("UPDATE agente_propuestas SET estado=?, decidido=?, decidido_por=?, nota=?, resultado=? WHERE id=?",
                    (estado, _ahora(), u["email"], (nota or "")[:500], resultado, pid))
        services.audit(con, u["email"], "Aprobó propuesta de agente" if aprobar else "Rechazó propuesta de agente", f"agprop#{pid}", f"{r['tipo']} de {r['agente']}")
        con.commit()
        return _prop(con.execute("SELECT * FROM agente_propuestas WHERE id=?", (pid,)).fetchone())
    finally:
        con.close()


# ------------------------------------------------------------------ puente: pestaña «Asistente» -> flujo multi-agente de n8n
_consultas = {}

# Hilo reciente de cada charla (por persona y sesión): solo en la memoria del portal, nunca en disco. Se manda a n8n para que las dos vías de Lexa
# (la rápida y la completa, que tienen memorias separadas) se entiendan entre sí. Vence solo y se acota; con la memoria apagada no se usa.
HIST_MENSAJES = 6
HIST_LARGO = 400
HIST_VENCE_SEG = 2 * 3600
HIST_MAX_SESIONES = 200
_historias = {}
# Rol de la persona -> id de su área en el catálogo de derivaciones (derivarle algo a la propia área no tiene sentido).
_AREA_DE_ROL = {"Abastecimiento": "abastecimiento", "Ingeniería": "ingenieria", "Gerencia": "gerencia", "Sistemas": "sistemas", "Administración": "administracion"}


def _limpio(txt, largo=HIST_LARGO):
    return re.sub(r"[\x00-\x1f\x7f\[\]]", " ", str(txt or "")).strip()[:largo].strip()


def historial_de(u, sesion):
    """Los últimos mensajes de esta charla como [{rol, texto}] (vacío si venció o no hay)."""
    with _LOCK:
        h = _historias.get((u["email"], sesion))
        if not h or time.monotonic() - h["t"] > HIST_VENCE_SEG:
            return []
        return [{"rol": r, "texto": x} for r, x in h["msgs"]]


def recordar_turno(u, sesion, mensaje, respuesta):
    """Anota el último intercambio de la charla (acotado), descartando las charlas vencidas y las más viejas si hay demasiadas."""
    ahora = time.monotonic()
    nuevos = [("persona", _limpio(mensaje)), ("lexa", _limpio(respuesta))]
    with _LOCK:
        for k in [k for k, v in _historias.items() if ahora - v["t"] > HIST_VENCE_SEG]:
            del _historias[k]
        clave = (u["email"], sesion)
        if clave not in _historias and len(_historias) >= HIST_MAX_SESIONES:
            del _historias[min(_historias, key=lambda k: _historias[k]["t"])]
        h = _historias.setdefault(clave, {"t": ahora, "msgs": []})
        h["msgs"] = [m for m in h["msgs"] + nuevos if m[1]][-HIST_MENSAJES:]
        h["t"] = ahora


def _falla_http(codigo, es_sistemas):
    """Qué le decimos a la persona cuando n8n contesta con un error. Los detalles técnicos solo los ve Sistemas."""
    if not es_sistemas:
        return "Lexa no está disponible en este momento. Probá de nuevo en un minuto o avisale a Sistemas."
    if codigo in (401, 403):
        return (f"n8n rechazó el aviso del portal (error {codigo}): el secreto del webhook no coincide. Revisá en n8n la credencial del nodo «Webhook» "
                "(tiene que ser la misma que N8N_AGENTES_SECRET del archivo .env) y que el flujo esté publicado.")
    if codigo == 404:
        return "n8n no encontró el flujo (error 404): ¿está publicado (Publish) y coincide la dirección N8N_AGENTES_URL del .env?"
    return f"n8n respondió con un error ({codigo}). Mirá la última ejecución del flujo en n8n para ver qué pasó."


def consultar(u, body):
    """Manda la consulta de una persona a Lexa (el flujo de n8n) y devuelve su respuesta. El portal valida antes, limita el ritmo, le pasa a Lexa lo que
    recuerda de ESA persona (solo de ella) y, después, guarda lo que Lexa pidió anotar (filtrado otra vez acá)."""
    import urllib.error
    import urllib.request
    require(u, "view")
    if not settings.n8n_agentes_url:
        raise ValueError("Los agentes todavía no están conectados: falta N8N_AGENTES_URL en el archivo .env (ver docs/AGENTES_N8N.md).")
    mensaje = str(body.get("message") or "").strip()
    if not mensaje or len(mensaje) > 2000:
        raise ValueError("Escribí tu consulta (hasta 2000 caracteres).")
    # Las facturas de proveedores no salen del portal: si la consulta es de eso la contesta Lexa con las reglas de Facturación, sin pasar por n8n ni quedar en su historial.
    fact = facturacion_lexa.desde_asistente(u, mensaje)
    if fact:
        texto = fact["text"] + "".join(f"\n- {x}" for x in fact.get("bullets", []))
        if body.get("attachment"):
            texto += "\n\nEl archivo adjunto no se envió a ningún lado: las facturas se leen desde la carpeta, en Facturación."
        return {"respuesta": texto, "animo": "neutral", "pendientes": [],
                "acciones": [{"descripcion": x["label"], "enlace": x["href"]} for x in fact.get("links", [])], "agentes_usados": [], "limite_alcanzado": False, "derivacion": None, "opciones": None,
                "memoria": {"anotadas": [], "olvidadas": 0}, "segundos": 0}
    precalentar()
    ahora = time.monotonic()
    with _LOCK:
        v = [t for t in _consultas.get(u["email"], []) if ahora - t < 60]
        if len(v) >= MAX_CONSULTAS_MIN:
            raise ValueError("Hiciste muchas consultas seguidas: esperá un minuto.")
        v.append(ahora)
        _consultas[u["email"]] = v
    sesion = re.sub(r"[^A-Za-z0-9_-]", "", str(body.get("session") or "general"))[:64] or "general"
    con_hilo = lexa.memoria_activa(u)
    payload = {"mensaje": mensaje, "sesion": sesion,
               "usuario": {"email": u["email"], "nombre": u["name"], "rol": u["role"]}, "memoria": lexa.textos(u),
               "historial": historial_de(u, sesion) if con_hilo else []}
    adj = body.get("attachment")
    if adj:
        if not isinstance(adj, dict) or adj.get("mime") not in ("application/pdf", "image/png", "image/jpeg", "image/webp"):
            raise ValueError("El archivo tiene que ser PDF, PNG, JPG o WEBP.")
        b64 = str(adj.get("base64") or "")
        if len(b64) * 0.75 > 6 * 1024 * 1024:
            raise ValueError("El archivo supera 6 MB.")
        payload["adjunto"] = {"nombre": str(adj.get("name") or "adjunto")[:120], "mime": adj["mime"], "base64": b64}
    req = urllib.request.Request(settings.n8n_agentes_url, data=json.dumps(payload).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8", "X-Portal-Token": settings.n8n_agentes_secret})
    falla = ""
    data = {}
    t0 = time.monotonic()
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # n8n está en la red local: sin proxy
        with opener.open(req, timeout=180) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            detalle = json.loads(e.read().decode("utf-8")).get("error", "")
        except Exception:
            detalle = ""
        falla = detalle or _falla_http(e.code, _AREA_DE_ROL.get(u["role"]) == "sistemas")
    except Exception as e:
        motivo = getattr(e, "reason", e)
        if isinstance(motivo, TimeoutError) or "timed out" in str(motivo).lower():
            falla = ("Los agentes tardaron más de 3 minutos y dejé de esperar (n8n puede seguir trabajando por su cuenta). "
                     "Probá con un pedido más acotado (una familia o un producto) o repetilo en un minuto.")
        else:
            falla = ("No pude conectarme con los agentes" + (f" ({type(e).__name__}): ¿está prendido n8n y publicado el flujo?" if _AREA_DE_ROL.get(u["role"]) == "sistemas"
                                                              else " en este momento. Probá de nuevo en un minuto o avisale a Sistemas."))
    seg = round(time.monotonic() - t0, 1)
    con = connect()
    try:
        con.execute("INSERT INTO audit(at,by,action,target,detail) VALUES(?,?,?,?,?)",
                    (_ahora(), u["email"], "Consultó a los agentes", "", (mensaje[:85] + (" [falló]" if falla else "") + f" [{seg:g} s]")[:120]))
        con.commit()
    finally:
        con.close()
    if falla:
        # Una falla de los agentes no deja a la persona sin salida: se le ofrece derivar la consulta a Sistemas (o al área que prefiera).
        # A quien es de Sistemas no se le ofrece derivarse a sí mismo: elige otra área.
        der = {"area": "" if _AREA_DE_ROL.get(u["role"]) == "sistemas" else "sistemas", "motivo": "Los agentes no pudieron resolver esta consulta.", "mensaje": mensaje}
        return {"respuesta": falla, "animo": "no_se", "acciones": [], "pendientes": [], "agentes_usados": [], "limite_alcanzado": "Max iterations" in falla,
                "derivacion": der, "opciones": _opciones_derivacion(u, der, mensaje, falla), "memoria": {"anotadas": [], "olvidadas": 0}, "segundos": seg}
    der = derivacion_validada(data.get("derivacion"), u)
    respuesta = sin_letras_ajenas(juntar_fragmentos(data.get("respuesta", "")))[:RESPUESTA_MAX]
    try:
        respuesta = corregir_rutas(respuesta, _rutas_conocidas().values())[0]
    except Exception:                      # sin índice no se corrige nada: la respuesta sale como vino
        pass
    if con_hilo:
        recordar_turno(u, sesion, mensaje + (f" [adjunto: {_limpio(payload['adjunto']['nombre'], 80)}]" if payload.get("adjunto") else ""), respuesta)
    return {"respuesta": respuesta, "animo": lexa.animo(data.get("animo")), "acciones": data.get("acciones", []), "pendientes": data.get("pendientes", []),
            "agentes_usados": data.get("agentes_usados", []), "limite_alcanzado": bool(data.get("limite_alcanzado")),
            "derivacion": der, "opciones": _opciones_derivacion(u, der, mensaje, respuesta) if der else None,
            "memoria": lexa.aplicar(u, data), "segundos": seg}


def _opciones_derivacion(u, der, mensaje, contexto):
    """Botones de derivación para mostrar debajo de la respuesta de los agentes (los arma el portal con el catálogo de áreas)."""
    from . import assistant
    return assistant.opciones_derivacion(u, der.get("area", ""), der.get("mensaje") or mensaje, contexto, der.get("motivo", ""))
