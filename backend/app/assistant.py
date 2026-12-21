"""Asistente del portal: entiende pedidos escritos en lenguaje natural y los convierte en acciones del portal.

Cómo está pensado (importante para quien lo mantenga):
  1. interpretar(texto)  -> decide QUÉ quiso decir la persona ("cambiar X por Y", "buscar...", "mis pedidos"...).
                            Hoy lo hace con reglas: gratis, funciona sin internet y NINGÚN dato sale de la computadora.
                            Es la única pieza que se cambiaría si algún día se conecta un modelo de lenguaje (Gemini,
                            Claude...): el modelo solo devolvería la misma "intención" estructurada.
  2. responder(...)      -> ejecuta esa intención con las MISMAS funciones y permisos que usa la pantalla del portal.
  3. El asistente solo puede: buscar, mostrar información, simular un cambio, crear un pedido (que después aprueba otra
     persona), avisar que falta un código y contar el estado de los pedidos. NO existe ninguna ruta de este archivo que
     apruebe, rechace, revierta, limpie ni administre: eso lo hace siempre una persona desde Pedidos.
  4. Crear un pedido o un aviso nunca ocurre por lo que "entendió" el asistente: siempre hace falta que la persona apriete
     el botón de confirmar (la acción llega como {"do": ..., "params": ...} y se valida de nuevo en el portal)."""
import re
import unicodedata

from . import ayuda as ayuda_mod, derivaciones, facturacion_lexa, pase_azul, services, zstats
from .permissions import can, require

MAX_TEXTO = 600

# Las únicas acciones que el asistente puede ejecutar cuando la persona confirma con un botón.
ACCIONES = ("create_order", "request_code", "derivar_elegir", "derivar")

_CODIGO = r"[A-Za-z0-9][A-Za-z0-9._/\-]*"           # DIS206AA, X-1, TOR-M8
_NO_ES_CODIGO = {"EL", "LA", "LOS", "LAS", "UN", "UNA", "CODIGO", "POR", "A", "CON", "DE", "DEL", "X", "Y", "O", "QUE", "CUAL",
                 "PEDIDO", "PEDIDOS", "AZUL", "VERDE", "PRODUCCION", "PRODUCCIÓN", "MAGNUS", "LISTA", "LISTAS", "CARPETA", "CARPETAS", "PRODUCTO", "PRODUCTOS", "NARANJA",
                 "AMARILLO", "BLANCO", "PORTAL", "SISTEMA", "ESTADO", "OBSOLETO", "REVISION", "REVISIÓN", "VERSION", "VERSIÓN", "EQUIPO", "EQUIPOS"}
_ARTICULO = r"(?:(?:el|la|al|del|un|una)\s+)?(?:(?:codigo|insumo|material|item|producto)\s+)?"
_CAMBIO = re.compile(
    rf"\b(?:cambi\w*|reemplaz\w*|sustitu\w*|pas(?:ar|a|alo|ame)|actualiz\w*)\s+(?:de\s+)?{_ARTICULO}(?P<a>{_CODIGO})\s+(?:por|a|con|x|->|=>)\s+{_ARTICULO}(?P<b>{_CODIGO})")
_INFO = re.compile(
    rf"\b(?:donde\s+(?:esta|se\s+usa|aparece|figura)|en\s+que\s+(?:carpetas?|planillas?|archivos?)\s+(?:esta|se\s+usa|aparece)|info\w*(?:\s+(?:de|sobre))?|que\s+es|descripcion\s+de|datos\s+de|mostr\w+|ver|detalle\s+de)\s+{_ARTICULO}(?P<c>{_CODIGO})")
_FALTA = re.compile(r"\b(?:avis\w+|falta\w*|no\s+existe\w*|no\s+hay\s+codigo|nuevo\s+codigo|dar\s+de\s+alta|alta\s+de)\b")
_DERIVAR = re.compile(r"\b(?:deriv\w+|pasame\s+con|pasalo\s+a|pasarlo\s+a|hablar\s+con|contactar\w*|consultar\s+con|comunicar\w*\s+con|"
                      r"(?:una|un)\s+(?:persona|humano|responsable)|alguien\s+de\s+(?:ingenieria|abastecimiento|administracion|gerencia|sistemas|produccion))\b")
_AYUDA = re.compile(r"\b(?:como\s+(?:funciona|es|se\s+\w+|hago|puedo)|que\s+(?:significa|es|son|hace|se\s+tiene|tienen|reglas?|pasa|criterios?)|para\s+que\s+sirve|por\s+que|"
                    r"cuando\s+(?:se|pasa|puedo)|quien\s+(?:puede|aprueba|autoriza|decide)|explic\w+|tienen?\s+en\s+cuenta|se\s+tiene\s+en\s+cuenta|flujo|paso\s+a\s+paso)\b")
_Z_PALABRA = re.compile(r"\b(?:z|carpetas?|doc[_ ]?productos|documentacion|listas?\s+de\s+(?:materiales|productos)|productos?)\b")
_Z_NUMEROS = re.compile(r"\b(?:porcentaje|porciento|cuantas?|cuantos|cantidad\s+de|que\s+porcentaje|%)|%")
_Z_COLOR = re.compile(r"\b(?:naranjas?|amarill\w+|blancas?|blancos?|filas?)\b")
_Z_INCONS = re.compile(r"\b(?:incoherenc\w+|inconsistenc\w+|inconsistente\w*|incongruenc\w+|problemas?|errores?|fallas?|rotos?|duplicad\w+|repetid\w+|sin\s+lista|revisar)\b")
_PASE_PALABRA = re.compile(r"\b(?:azul|verde|pase|produccion|autoriz\w+|magnus)\b")
_PASE_N = re.compile(r"\b(?:pedido|ped|nro|numero|n[°º])\.?\s*(?:n[°º.]*\s*)?#?\s*(\d{3,})")
_PEDIDO_N = re.compile(r"\bpedido\s*(?:n[°ºo.]*\s*)?#?\s*(\d+)")
_PEDIDOS = re.compile(r"\b(?:mis\s+pedidos|pedidos|pendientes|por\s+aprobar)\b")
_PROHIBIDO = re.compile(r"\b(?:aprob(?:ar|a|ame|alo|ado)|aprueb(?:a|ame|alo)|rechaz(?:ar|a|alo)|revert(?:ir|i|ilo|ime)|deshac(?:er|e|elo)|"
                        r"limpi(?:ar|a|e|ame)|borr(?:ar|a|alo)|cancel(?:ar|a|alo)|ejecut(?:ar|a|alo)|elimin(?:ar|a|alo))\b")
_SALUDO = re.compile(r"^(?:hola|buenas|buenos|buen dia|ayuda|help|que podes|que puedes|que haces|que sabes|como te uso|como funciona|\?)")
_BUSCAR = re.compile(r"\b(?:busc\w+|necesit\w+|quier\w+|hay|existe\w*|tenemos|cual\s+es\s+el\s+codigo|codigos?\s+(?:de|del|para)|encontr\w+)\b")
_PARRAFO_FACTOR = (
    re.compile(r"\bpor\s+cada\s+(?:1|un|una|uno)\s+(?:\w+\s+){0,3}?(?:van|son|hay|equivale\w*|corresponde\w*)\s+(\d+(?:[.,]\d+)?)"),
    re.compile(r"\b(?:factor|multiplic\w*|cantidades?\s+x|cantidades?\s+por)\s*(?:de\s*)?x?\s*(\d+(?:[.,]\d+)?)"),
    re.compile(r"(?<![a-z0-9])x\s*(\d+(?:[.,]\d+)?)\b"),
)
_STOP = {"de", "del", "la", "el", "los", "las", "un", "una", "unos", "unas", "para", "que", "codigo", "codigos", "algo", "alguno",
         "algun", "hay", "existe", "tenemos", "necesito", "quiero", "busco", "buscar", "busca", "con", "y", "en", "por", "se", "me",
         "mi", "mis", "lo", "al", "es", "cual", "como", "esta", "estan", "insumo", "material", "item", "producto"}
ESTADOS = {"pendiente": "espera aprobación", "ejecutando": "se está ejecutando", "completado": "completado", "parcial": "completado con pendientes",
           "rechazado": "rechazado", "cancelado": "cancelado", "revertido": "revertido", "falló": "falló"}


def _t(s):
    """Minúsculas, sin acentos y con espacios simples: para reconocer lo que se quiso decir."""
    s = unicodedata.normalize("NFD", str(s or "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s.lower()).strip()


def _r(text, bullets=None, codes=None, actions=None, links=None, suggest=None, error=False):
    out = {"text": text}
    for k, v in (("bullets", bullets), ("codes", codes), ("actions", actions), ("links", links), ("suggest", suggest)):
        if v:
            out[k] = v
    if error:
        out["error"] = True
    return out


def _codigo_ok(c):
    return c and c.upper() not in _NO_ES_CODIGO


def _titulo(o):
    p = o["params"]
    return f"Agregar reemplazos posibles de {p.get('code')}" if o["type"] == "reemplazos" else f"Cambiar {p.get('from')} por {p.get('to')}"


def _num(txt):
    return float(txt.replace(",", "."))


# --------------------------------------------------------------------------- interpretar
def interpretar(texto):
    """Devuelve (intención, datos). Intenciones: saludo, cambio, derivar, pase_estado, z_inconsistencias, z_resumen, ayuda, info, falta, pedido, pedidos, prohibido, buscar, nada."""
    orig = (texto or "").strip()
    t = _t(orig)
    if not t:
        return "nada", {}
    m = _CAMBIO.search(t)
    if m and _codigo_ok(m["a"]) and _codigo_ok(m["b"]):
        d = {"from": m["a"].upper(), "to": m["b"].upper(), "rev_mode": "ver" if re.search(r"version nueva|nueva version|\bv\s*\+\s*1\b|subir de version", t) else "rev"}
        for rx in _PARRAFO_FACTOR:
            f = rx.search(t[m.end():] if rx is _PARRAFO_FACTOR[2] else t)
            if f:
                d["factor"] = _num(f.group(1))
                break
        d["pide_cantidades"] = bool(re.search(r"cantidad", t))
        mm = re.search(r"\b(?:porque|motivo|razon)\s*:?\s*(.+)$", orig, re.I)
        d["reason"] = mm.group(1).strip() if mm else ""
        d["quiere_aprobar"] = bool(_PROHIBIDO.search(t))
        return "cambio", d
    if _PROHIBIDO.search(t):
        return "prohibido", {}
    if _SALUDO.match(t) and len(t.split()) <= 3:
        return "saludo", {}
    if _DERIVAR.search(t):
        return "derivar", {"texto": orig}
    pn = _PASE_N.search(t)
    if pn and _PASE_PALABRA.search(t):
        return "pase_estado", {"pedido": pn.group(1)}                # «¿pasó a azul el pedido 4450?» (número de Magnus, no del portal)
    if _Z_PALABRA.search(t) and _Z_INCONS.search(t):
        return "z_inconsistencias", {"texto": t}
    if _Z_PALABRA.search(t) and _Z_NUMEROS.search(t) and (_Z_COLOR.search(t) or re.search(r"\bcarpetas?\b|\blistas?\b", t)):
        return "z_resumen", {"texto": t}
    if _AYUDA.search(t) and not _INFO.search(t):
        return "ayuda", {"texto": orig}
    n = _PEDIDO_N.search(t)
    if n:
        return "pedido", {"id": int(n.group(1))}
    if _FALTA.search(t):
        return "falta", {"what": orig}
    if _PEDIDOS.search(t):
        return "pedidos", {"solo_pendientes": bool(re.search(r"pendiente|por aprobar", t)), "mios": bool(re.search(r"\bmis\b|\bmio", t))}
    i = _INFO.search(t)
    if i and _codigo_ok(i["c"]):
        return "info", {"code": i["c"].upper(), "resto": t[i.start("c"):]}
    return "buscar", {"texto": orig}


# --------------------------------------------------------------------------- respuestas
def _ayuda(user):
    puede = ["buscar códigos por nombre o descripción («busco disipador»)",
             "decirte en cuántas planillas y carpetas se usa un código («dónde está DIS206AA»)",
             "preparar un cambio de código: te muestro qué se modificaría y, si querés, lo mando a aprobación («cambiar DIS206AA por DIS206BA»)"]
    if can(user["role"], "request"):
        puede.append("avisar a Ingeniería que falta un código («avisar que falta el tornillo M8 inox»)")
    puede.append("contarte cómo van tus pedidos («mis pedidos», «pedido 12»)")
    puede.append("derivar tu consulta a una persona de Ingeniería, Abastecimiento, Administración, Gerencia, Sistemas o Producción, por Slack o mail («derivar a Ingeniería»)")
    return _r("Hola, soy el asistente del portal. Puedo ayudarte con esto:", bullets=puede + [
        "Lo que no hago: aprobar, rechazar ni revertir pedidos, ni ejecutar la limpieza. Eso lo decide siempre una persona desde Pedidos."],
        suggest=["cambiar CODIGO-ACTUAL por CODIGO-NUEVO", "dónde está CODIGO", "busco ", "mis pedidos"])


def _cambio(user, d):
    params = {"from": d["from"], "to": d["to"], "rev_mode": d["rev_mode"], "reason": d["reason"]}
    if d.get("factor"):
        params["qty"] = {"on": True, "factor": d["factor"]}
    try:
        pv = services.preview(user, params)
    except ValueError as e:
        similares = _buscar_descripcion(user, d["from"])[:5]
        return _r(str(e), codes=_chips(similares) if similares else None,
                  bullets=["¿Quisiste decir alguno de estos códigos?"] if similares else None, error=True)
    s, p = pv["sim"], pv["params"]
    cel, arc, car = s["total_cells"], s["total_files"], len(s["folders"])
    lineas = [f"Se cambia {p['from']} por {p['to']} en {services._pl(cel, 'celda')} de {services._pl(arc, 'archivo')} en {services._pl(car, 'carpeta')}.",
              ("Cada archivo pasa a una versión nueva (V+1) y la anterior sigue vigente." if p["rev_mode"] == "ver"
               else "Cada archivo pasa a la revisión siguiente (R+1) y la anterior va a OBSOLETO.")]
    if p["qty"]["on"]:
        lineas.append(f"Cambian las cantidades: por cada 1 de {p['from']} van {p['qty']['factor']:g} de {p['to']}.")
    elif d.get("pide_cantidades"):
        lineas.append("Mencionaste cantidades, pero no entendí el factor. Decime por ejemplo «cantidades x2» o cargalo en el formulario.")
    elif pv.get("conv"):
        lineas.append(f"Ya hay una conversión guardada para este cambio (por cada 1 van {pv['conv']['factor']:g}); no la apliqué. "
                      "Si corresponde, decime «con cantidades x" + f"{pv['conv']['factor']:g}" + "».")
    lineas += pv["warnings"]
    lineas.append("Nada se modifica hasta que lo apruebe otra persona.")
    if d.get("quiere_aprobar"):
        lineas.append("Yo no apruebo pedidos: eso lo hace Ingeniería o Gerencia desde Pedidos.")
    acciones, enlaces = [], [{"label": "Abrir en el formulario completo", "href": "#/nuevo?from=" + p["from"]}]
    if can(user["role"], "create"):
        acciones.append({"label": "Enviar a aprobación", "do": "create_order", "params": p, "style": "primary"})
    return _r("Esto es lo que va a pasar:", bullets=lineas, actions=acciones, links=enlaces)


def _chips(filas):
    return [{"code": f["code"], "desc": f["desc"], "cells": f.get("cells", 0), "folders": f.get("folders", 0)} for f in filas]


def _buscar_descripcion(user, texto):
    palabras = [w for w in re.findall(r"[a-z0-9][a-z0-9._/\-]*", _t(texto)) if w not in _STOP and len(w) > 1]
    if not palabras:
        return []
    out = []
    for f in services.catalog_list(user, "", limit=1_000_000):
        h = _t(f["code"] + " " + f["desc"])
        if all(w in h for w in palabras):
            out.append(f)
    exacto = " ".join(palabras).upper()
    out.sort(key=lambda f: (f["code"] != exacto, -f["cells"], f["code"]))
    return out


def _info(user, d):
    try:
        c = services.code_info(user, d["code"])
    except LookupError:
        return _buscar(user, {"texto": d["resto"]})
    lineas = [("Aparece en " + services._pl(c["cells"], "celda") + " de " + services._pl(c["folders"], "carpeta") + ".") if c["cells"] else "No aparece en ninguna planilla."]
    if c["alts"]:
        lineas.append("Reemplazos posibles: " + ", ".join(c["alts"]) + ".")
    desc = c["desc"] or "sin descripción cargada"
    return _r(f"{c['code']}: {desc}.", bullets=lineas, codes=_chips([c]),
              links=[{"label": "Cambiar este código", "href": "#/nuevo?from=" + c["code"]}])


def _buscar(user, d):
    texto = d["texto"]
    filas = _buscar_descripcion(user, texto)
    if filas:
        n = len(filas)
        return _r(f"Encontré {services._pl(n, 'código')}" + (f". Te muestro los primeros {8}:" if n > 8 else ":"), codes=_chips(filas[:8]),
                  bullets=["Tocá un código para ver dónde se usa."])
    acciones = []
    msg = "No encontré códigos que coincidan. Probá con menos palabras o con parte del código."
    if can(user["role"], "request") and len(_t(texto)) >= 5:
        msg += " Si el código todavía no existe, puedo avisarle a Ingeniería."
        acciones.append({"label": "Avisar que falta", "do": "request_code", "params": {"what": texto.strip()}, "style": "primary"})
    return _r(msg, actions=acciones)


def _falta(user, d):
    what = re.sub(r"^\s*(?:por favor,?\s*)?(?:quiero\s+|necesito\s+|podes\s+|podés\s+)?avis\w+\s+(?:que\s+)?", "", d["what"], flags=re.I).strip() or d["what"]
    if not can(user["role"], "request"):
        return _r("Los avisos de códigos que faltan los hace Abastecimiento. Como Ingeniería, podés generar el código directamente desde Códigos.",
                  links=[{"label": "Ir a Códigos que faltan", "href": "#/solicitudes"}])
    if len(what) < 5:
        return _r("Contame qué código o insumo falta (por ejemplo: «falta el tornillo M8 inox»).")
    similares = _buscar_descripcion(user, what)[:5]
    return _r(f"Voy a avisarle a Ingeniería: «{what}».",
              bullets=["Ya hay códigos parecidos. Fijate antes de avisar:"] if similares else None, codes=_chips(similares) if similares else None,
              actions=[{"label": "Enviar el aviso", "do": "request_code", "params": {"what": what}, "style": "primary"}])


# --------------------------------------------------------------------------- ayuda del sistema, números de Z y estado de un pedido
def _md_plano(texto, maximo=6):
    """El texto de ayuda está escrito en markdown; el chat muestra texto plano: párrafos → renglones, tablas → «a → b»."""
    out, tabla = [], 0
    for ln in texto.splitlines():
        ln = ln.strip()
        if not ln:
            continue
        if ln.startswith("|"):
            celdas = [c.strip() for c in ln.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c) for c in celdas):
                continue
            tabla += 1
            if tabla == 1:                                       # encabezado de la tabla
                continue
            ln = " → ".join(celdas)
        else:
            tabla = 0
        ln = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", ln)
        ln = re.sub(r"[*_`]+", "", ln).lstrip("-• ").strip()
        if ln:
            out.append(ln)
    return out[:maximo]


def _ayuda_tema(user, d):
    r = ayuda_mod.buscar(d["texto"], n=2)
    if not r:
        return opciones_derivacion(user, "", d["texto"], "El Asistente no tenía una explicación escrita para esta pregunta.",
                                   intro="No tengo una explicación escrita para eso y prefiero no inventarla. Si querés, derivo la pregunta a una persona.")
    t = r[0]
    bullets = _md_plano(t["texto"])
    links = [{"label": "Ir a la pantalla", "href": t["enlace"]}] if t["enlace"].startswith("#/") else []
    otros = [x["titulo"] for x in r[1:]]
    if otros:
        bullets.append("También puede servirte: " + "; ".join(otros) + ".")
    return _r(t["titulo"], bullets=bullets, links=links or None, suggest=["¿qué significa el color naranja?", "¿quién puede aprobar pedidos?"] if t["id"] == "pase-azul" else None)


def _hace(z):
    h = z.get("antiguedad_horas")
    return "recién" if h is None or h < 1 else (f"hace {round(h)} h" if h < 48 else f"hace {round(h / 24)} días")


def _z_meta(z):
    if z.get("disponible") is False:
        return _r(z["mensaje"], bullets=[f"Avance del recorrido: {z['progreso']}."] if z.get("progreso") else None)
    return None


def _z_resumen(user, d):
    if not can(user["role"], "zstats_ver"):
        return _r("No tenés permiso para ver los números de Doc_Productos.", error=True)
    t = d["texto"]
    fam = next((f for f in zstats.familias() if re.search(r"(?<![a-z0-9_])" + re.escape(f.lower()) + r"(?![a-z0-9_])", t)), "")
    z = zstats.resumen(user, fam)
    falta = _z_meta(z)
    if falta:
        return falta
    if not z.get("carpetas"):
        return _r(z.get("mensaje", "No hay carpetas para esa familia."))
    clave, nombre = ("con_amarillo", "amarillo") if "amarill" in t else (("solo_blanco", "todo blanco") if "blanc" in t else ("con_naranja", "naranja"))
    x = z[clave]
    donde = f" de la familia {fam}" if fam else ""
    if clave == "solo_blanco":
        head = f"{x['cantidad']} de las {z['con_lista_leida']} carpetas{donde} con lista leída tienen todas las filas en blanco ({x['pct_sobre_con_lista']} %)."
    else:
        head = (f"{x['cantidad']} de las {z['con_lista_leida']} carpetas{donde} con lista leída tienen al menos una fila en {nombre} ({x['pct_sobre_con_lista']} %). "
                f"Sobre las {z['carpetas']} carpetas revisadas son el {x['pct_sobre_total_carpetas']} %.")
    f = z["filas"]
    b = [f"Carpetas revisadas: {z['carpetas']}; con lista leída: {z['con_lista_leida']}; sin lista o que no se pudieron leer: {z['sin_lista_o_no_leida']['cantidad']}.",
         f"Filas: {f['total']} en total (blanco {f['blanco']}, amarillo {f['amarillo']}, naranja {f['naranja']}).",
         f"Datos actualizados {_hace(z)} ({z['actualizado'].replace('T', ' ')})" + ("; el recorrido quedó incompleto." if z.get("incompleto") else ".") + (" Se está actualizando ahora." if z.get("actualizando") else "")]
    if not fam and z.get("familias_con_mas_naranja") and z["con_naranja"]["cantidad"]:
        b.append("Familias con más carpetas con naranja: " + ", ".join(f"{r['familia']} ({r['con_naranja']})" for r in z["familias_con_mas_naranja"][:4] if r["con_naranja"]) + ".")
    return _r(head, bullets=b, links=[{"label": "Cómo se calculan estos números", "href": "#/asistente"}], suggest=["¿hay inconsistencias en Z?", "¿qué significa el color naranja?"])


def _z_inconsistencias(user, d):
    if not can(user["role"], "zstats_ver"):
        return _r("No tenés permiso para ver los números de Doc_Productos.", error=True)
    t = d["texto"]
    tipo = next((v for k, v in (("sin lista", "sin_lista"), ("roto", "acceso_roto"), ("duplicad", "duplicado"), ("repetid", "duplicado"), ("invalid", "codigo_invalido"),
                                ("version", "version"), ("revision", "version"), ("ilegible", "ilegible"), ("google", "solo_google")) if k in t), "")
    z = zstats.inconsistencias(user, tipo, "", 8)
    falta = _z_meta(z)
    if falta:
        return falta
    if z.get("error"):
        return _r(z["error"], error=True)
    pt = z["cantidad_por_tipo"]
    if not z["total_filtrado"]:
        return _r("No encontré inconsistencias de ese tipo en las carpetas revisadas." if tipo else "No encontré inconsistencias en las carpetas revisadas.",
                  bullets=[f"Datos actualizados {_hace(z)}."])
    resumen = [f"{n} · {z['descripcion_de_tipos'][k]}" for k, n in sorted(pt.items(), key=lambda kv: -kv[1]) if not tipo or k == tipo]
    ejemplos = [f"{h['familia']}/{h['producto']}: {h['detalle']}" for h in z["hallazgos"][:6]]
    return _r(f"Encontré {z['total_filtrado']} inconsistencias{' de ese tipo' if tipo else ''} en {z['carpetas_revisadas']} carpetas.",
              bullets=resumen + ["Primeras:"] + ejemplos + [f"Datos actualizados {_hace(z)}."],
              suggest=["inconsistencias sin lista", "inconsistencias duplicados"] if not tipo else None,
              actions=[a for a in opciones_derivacion(user, "ingenieria", f"Revisar inconsistencias de Z ({z['total_filtrado']} {tipo or 'en total'})").get("actions", [])[:1]])


def _pase_estado(user, d):
    if not can(user["role"], "pase_ver"):
        return _r("El estado del pase a azul lo ven Abastecimiento, Ingeniería, Gerencia y Sistemas.", error=True)
    z = pase_azul.estado_de_pedido(d["pedido"])
    if not z["encontrado"]:
        return _r(z["mensaje"], links=[{"label": "Ir a Pase a azul", "href": "#/pase-azul"}])
    b = []
    for p in z["pase_a_azul"][:2]:
        est = {"pendiente": "espera que una persona lo autorice", "autorizado": "una persona ya lo autorizó", "aplicada": "se autorizó y se aplicó", "rechazado": "una persona lo rechazó"}.get(p["estado_en_el_portal"], p["estado_en_el_portal"])
        b.append(f"Pedido {p['pedido'] or p['interno']} ({p['cliente'] or 'sin cliente'}): {est}. Revisión: {p['resultado_de_la_revision'] or '—'}. {p['motivo']}".strip())
        if p["filas_naranja"] or p["filas_amarillo"]:
            b.append(f"Filas de las listas: {p['filas_naranja']} naranja, {p['filas_amarillo']} amarillo.")
        if p["decidido_por"]:
            b.append(f"Lo decidió {p['decidido_por']} el {str(p['decidido'])[:10]}.")
    for e in z["aviso_a_produccion"][:2]:
        b.append("Aviso a Producción: " + ("ya se avisó" if e["estado"] == "enviado" else "pedido que ya estaba en azul al empezar (no se avisa)" if e["estado"] == "base" else e["estado"]) + ".")
    b.append("El pase real a azul se hace en Magnus: el portal propone y una persona autoriza.")
    return _r(f"Estado del pedido {d['pedido']}:", bullets=b, links=[{"label": "Abrir Pase a azul", "href": "#/pase-azul"}])


# --------------------------------------------------------------------------- derivar a una persona
def _area_en(t):
    """Área que se nombra en el texto (ya normalizado) o '' si ninguna / más de una."""
    hall = [a["id"] for a in derivaciones.catalogo().values() if re.search(r"\b" + re.escape(_t(a["nombre"])) + r"\b|\b" + re.escape(a["id"]) + r"\b", t)]
    return hall[0] if len(hall) == 1 else ""


def opciones_derivacion(user, area="", mensaje="", contexto="", motivo="", intro=""):
    """Respuesta con botones para derivar la consulta a una PERSONA. Nada se manda hasta que apriete uno (por Slack o por mail).
    Sin área: un botón por área. Con área: un botón por vía disponible. La usan el Asistente y, vía /api/assistant/agentes, los agentes."""
    cat = derivaciones.catalogo()
    mensaje, contexto = (mensaje or "").strip()[:derivaciones.MAX_MENSAJE], (contexto or "").strip()[:derivaciones.MAX_CONTEXTO]
    base = {"mensaje": mensaje, "contexto": contexto}
    if not can(user["role"], "derivar_crear") or user["role"] == "Automatización":
        return _r("No tenés permiso para derivar consultas desde acá.", error=True)
    if area in cat:
        a = cat[area]
        acts = []
        if a["slack"]:
            acts.append({"label": f"Derivar a {a['nombre']} por Slack", "do": "derivar", "params": base | {"area": area, "via": "slack"}, "style": "primary"})
        if a["correos"]:
            acts.append({"label": f"Derivar a {a['nombre']} por mail", "do": "derivar", "params": base | {"area": area, "via": "mail"}})
        if a["slack"] and a["correos"]:
            acts.append({"label": "Por Slack y mail", "do": "derivar", "params": base | {"area": area, "via": "ambos"}})
        acts.append({"label": "Elegir otra área", "do": "derivar_elegir", "params": base})
        if not (a["slack"] or a["correos"]):
            return _r(f"{a['nombre']} todavía no tiene canal de Slack ni correo cargados, así que no puedo avisarle desde acá. Probá con otra área o avisale a Sistemas.",
                      actions=[acts[-1]], bullets=[motivo] if motivo else None)
        return _r(intro or f"Si querés, derivo tu consulta a {a['nombre']}. Te va a responder una persona directamente, no yo.", bullets=([motivo] if motivo else []) + ["Sale solo si apretás uno de los botones."], actions=acts)
    acts = [{"label": c["nombre"], "do": "derivar_elegir", "params": base | {"area": k}} for k, c in cat.items() if c["slack"] or c["correos"]]
    if not acts:
        return _r("Todavía no hay canales de Slack ni correos cargados para derivar consultas. Avisale a Sistemas (ver docs/GUIA_OPERATIVA.md).", error=True)
    lineas = [f"{c['nombre']}: {'; '.join(c['temas'][:2])}" for c in cat.values() if c["slack"] or c["correos"]]
    return _r(intro or "¿A qué área querés derivar la consulta? Te va a responder una persona.", bullets=([motivo] if motivo else []) + lineas, actions=acts)


def _derivar(user, d):
    t = _t(d["texto"])
    area = _area_en(t)
    resto = re.sub(r"\b(?:deriv\w+|pasame\s+con|pasalo\s+a|pasarlo\s+a|hablar\s+con|consultar\s+con|por\s+favor|a|con)\b", " ", t)
    resto = re.sub(r"\s+", " ", resto).strip(" :,.-")
    mensaje = d["texto"].strip() if len(resto) >= 25 else ""
    r = opciones_derivacion(user, area, mensaje)
    if not mensaje:
        r.setdefault("bullets", []).append("Para que no tengas que repetirlo, escribí tu consulta en la pantalla «Consultas derivadas» o en el botón «Derivar a una persona» debajo del chat: ahí podés redactarla completa antes de mandarla.")
        r.setdefault("links", []).append({"label": "Derivar una consulta", "href": "#/derivaciones"})
    return r


def _resumen_pedido(o):
    s = o.get("summary")
    det = f" ({services._pl(s['cells'], 'celda')} en {services._pl(s['folders'], 'carpeta')})" if s else ""
    return f"#{o['id']} · {_titulo(o)} · {ESTADOS.get(o['status'], o['status'])}{det}"


def _pedido(user, d):
    try:
        o = services.get_order(user, d["id"])
    except LookupError:
        return _r(f"No existe el pedido #{d['id']}.", error=True)
    lineas = [f"Lo pidió {o['created_by']} el {o['created_at'][:10]}."]
    if o.get("decided_by"):
        lineas.append(f"Lo resolvió {o['decided_by']}.")
    if o["status"] == "pendiente":
        lineas.append("Espera que lo apruebe una persona de Ingeniería o Gerencia (quien lo pidió no puede aprobarlo).")
    return _r(_resumen_pedido(o), bullets=lineas, links=[{"label": f"Abrir el pedido #{o['id']}", "href": f"#/pedidos/{o['id']}"}])


def _pedidos(user, d):
    if d["solo_pendientes"] and can(user["role"], "approve") and not d["mios"]:
        # quien aprueba: los pendientes de otras personas (Sistemas puede aprobar los propios)
        lista = [o for o in services.list_orders(user, "pendiente") if o["created_by"] != user["email"] or user["role"] == "Sistemas"]
        titulo, vacio = "Pedidos que esperan tu aprobación", "No hay pedidos esperando tu aprobación."
    else:
        lista = [o for o in services.list_orders(user, "pendiente" if d["solo_pendientes"] else None) if o["created_by"] == user["email"]]
        titulo, vacio = ("Tus pedidos pendientes", "No tenés pedidos pendientes.") if d["solo_pendientes"] else ("Tus últimos pedidos", "Todavía no hiciste pedidos.")
    if not lista:
        return _r(vacio, links=[{"label": "Ir a Pedidos", "href": "#/pedidos"}])
    return _r(f"{titulo} ({min(len(lista), 5)} de {len(lista)}):", bullets=[_resumen_pedido(o) for o in lista[:5]],
              links=[{"label": "Ver todos los pedidos", "href": "#/pedidos"}])


def responder(user, texto):
    texto = (texto or "").strip()[:MAX_TEXTO]
    if not texto:
        raise ValueError("Escribí tu consulta.")
    de_facturas = facturacion_lexa.desde_asistente(user, texto)
    if de_facturas:
        return de_facturas
    intencion, d = interpretar(texto)
    if intencion == "saludo" or intencion == "nada":
        return _ayuda(user)
    if intencion == "cambio":
        return _cambio(user, d)
    if intencion == "derivar":
        return _derivar(user, d)
    if intencion == "pase_estado":
        return _pase_estado(user, d)
    if intencion == "z_resumen":
        return _z_resumen(user, d)
    if intencion == "z_inconsistencias":
        return _z_inconsistencias(user, d)
    if intencion == "ayuda":
        return _ayuda_tema(user, d)
    if intencion == "prohibido":
        return _r("Eso no lo hago yo: aprobar, rechazar, cancelar, revertir o ejecutar la limpieza lo decide siempre una persona, desde Pedidos. "
                  "Yo puedo dejarte el pedido listo y avisarte cómo va.", links=[{"label": "Ir a Pedidos", "href": "#/pedidos"}])
    if intencion == "pedido":
        return _pedido(user, d)
    if intencion == "pedidos":
        return _pedidos(user, d)
    if intencion == "falta":
        return _falta(user, d)
    if intencion == "info":
        return _info(user, d)
    return _buscar(user, d)


def ejecutar(user, accion, params):
    """Acciones que la persona confirmó con un botón. Se validan con las mismas reglas y permisos que el formulario."""
    if accion not in ACCIONES:
        raise ValueError("El asistente no puede hacer esa acción.")
    params = params or {}
    if not isinstance(params, dict):
        raise ValueError("Los datos de la acción no son válidos.")
    if accion == "derivar_elegir":
        return opciones_derivacion(user, str(params.get("area") or ""), str(params.get("mensaje") or ""), str(params.get("contexto") or ""))
    if accion == "derivar":
        if len(str(params.get("mensaje") or "").strip()) < 5:
            return _r("Para derivar necesito la consulta escrita: usá el botón «Derivar a una persona» debajo del chat y redactala.", links=[{"label": "Derivar una consulta", "href": "#/derivaciones"}])
        r = derivaciones.crear(user, str(params.get("area") or ""), str(params.get("via") or ""), str(params.get("mensaje") or ""), str(params.get("contexto") or ""))
        return _r(r["aviso"], bullets=[r["sin_la_otra_via"]] if r["sin_la_otra_via"] else None, links=[{"label": "Ver mis consultas derivadas", "href": "#/derivaciones"}])
    if accion == "create_order":
        o = services.create_order(user, "codigo", params)
        return _r(f"Listo: el pedido #{o['id']} quedó enviado a aprobación ({o['params']['from']} → {o['params']['to']}).",
                  bullets=["Lo revisa y aprueba una persona de Ingeniería o Gerencia; yo no puedo aprobarlo."],
                  links=[{"label": f"Abrir el pedido #{o['id']}", "href": f"#/pedidos/{o['id']}"}])
    r = services.request_code(user, params.get("what", ""), params.get("kind", ""))
    return _r("Listo: le avisé a Ingeniería que falta ese código.", links=[{"label": "Ver los avisos", "href": "#/solicitudes"}]) if r else _r("No se pudo enviar el aviso.", error=True)


def handle(user, body):
    """Punto de entrada de la API: {"message": "..."} o {"do": "create_order", "params": {...}}."""
    require(user, "view")
    if body.get("do"):
        return ejecutar(user, body["do"], body.get("params"))
    return responder(user, body.get("message", ""))
