"""Lexa en Facturación: responde sobre las facturas con lo que ya se leyó y con el último control de cada mes.

Trabaja con reglas escritas acá, DENTRO del portal: ninguna pregunta ni dato de facturas sale hacia n8n ni hacia un modelo de inteligencia artificial.
Por eso también se fija si una consulta hecha en el Asistente general habla de facturas de proveedores (es_de_facturas) y, si es así, la contesta ella:
el agente externo nunca la recibe. Lexa busca, lee y controla; no carga en Magnus, no corrige y no cambia nombres: eso lo hace una persona."""
import re

from . import facturacion as F
from . import facturacion_control as C
from . import facturacion_leer as L
from .db import connect
from .permissions import can, require

MAX_TEXTO = 500
MUESTRA = 12
_FACT = re.compile(r"\bFACTURAS?\b|\bFACTURACION\b|\bFCS?\b|\bNOTAS? DE (?:CREDITO|DEBITO)\b|\bPUNTEO\b|\bIIBB\b|\bINGRESOS BRUTOS\b|\bPERCEPCION(?:ES)?\b")
_CRONOS = re.compile(r"\bVALOR(?:ES)? HORA\b|\bCRONOS\b|\bHORAS\b|\bCRONOMETRO\b|\bTARIFA\b")
_MESES = {m[:3].upper(): n for n, m in enumerate(F._MES_LARGO, 1)} | {"SET": 9}
_ESTADO_TXT = {"falta_cargar": "falta cargarla en Magnus", "mal_cargada": "está mal cargada", "revisar": "hay algo para revisar", "sin_archivo": "está cargada en Magnus pero no está su archivo",
               "ok": "está bien cargada", "ilegible": "el archivo no se pudo leer", "sin_control": "está en la carpeta; todavía no se controló contra Magnus"}
SUGERENCIAS = ["¿Qué facturas faltan cargar?", "¿Cuáles están mal cargadas?", "¿Cuáles están en Magnus sin archivo?", "Percepciones de IIBB por jurisdicción"]


def _t(s):
    return re.sub(r"\s+", " ", L.llano(str(s or ""))).strip()


def _r(text, bullets=None, links=None, suggest=None, facturas=None):
    out = {"text": text}
    for k, v in (("bullets", bullets), ("links", links), ("suggest", suggest), ("facturas", facturas)):
        if v:
            out[k] = v
    return out


def es_de_facturas(texto):
    """¿La consulta es sobre facturas de proveedores? (la «facturación» por horas de Cronos no cuenta)."""
    t = _t(texto)
    return bool(_FACT.search(t)) and not _CRONOS.search(t)


def periodo_en(texto, hoy=None):
    """«noviembre», «11/2026», «noviembre 2026» -> 'AAAA-MM' (o '-MM' si no dijo el año)."""
    t = _t(texto)
    m = re.search(r"(?<![\d-])(0?[1-9]|1[0-2])\s?[/-]\s?(20\d{2})(?!\d)", t)
    if m:
        return f"{m.group(2)}-{int(m.group(1)):02d}"
    m = re.search(r"(?<!\d)(20\d{2})-(0[1-9]|1[0-2])(?!\d)", t)
    if m:
        return m.group(0)
    m = re.search(r"\b(ENE|FEB|MAR|ABR|MAY|JUN|JUL|AGO|SEP|SET|OCT|NOV|DIC)(?:ERO|RERO|ZO|IL|O|IO|OSTO|T?IEMBRE|UBRE|IEMBRE)?\b(?:\s+(?:DE[L]?\s+)?(20\d{2}))?", t)
    return f"{m.group(2) or ''}-{_MESES[m.group(1)]:02d}" if m else None


def _control(texto):
    """El control que corresponde a la pregunta: el del mes nombrado o el último hecho."""
    con = connect()
    try:
        todos, p = F._ultimos(con), periodo_en(texto)
        if p:
            hay = [c for c in todos if c["periodo"] == p or (p.startswith("-") and c["periodo"].endswith(p))]
            mes = F.nombre_mes(p) if not p.startswith("-") else F._MES_LARGO[int(p[1:]) - 1].lower()
            if not hay:
                return None, None, f"Todavía no hay un control terminado de {mes}." + (f" El último es de {F.nombre_mes(todos[0]['periodo'])}." if todos else "")
            c = hay[0]
        elif todos:
            c = todos[0]
        else:
            return None, None, "Todavía no se hizo ningún control del mes, así que no tengo contra qué comparar."
        return F._control(c), F._items(con, c["id"]), ""
    finally:
        con.close()


def _linea(x):
    return f"{x['proveedor']} · {x['comprobante']}" + (f" · {C.dia(x['fecha'])}" if x["fecha"] else "") + (f" · {C.pesos(x['total'])}" if x["total"] is not None else "")


def _que(x):
    return "; ".join(f"{c['que']}: en Magnus {c['magnus']}, en la factura {c['factura']}" for c in x["campos"] if c["estado"] in ("mal", "revisar"))


def _hecho(c):
    return f"control de {c['mes']}, hecho el {C.dia(str(c['terminado'])[:10])}"


def _lista(c, items, estados, titulo, nada, detalle=None):
    xs = [x for x in items if x["estado"] in estados]
    abiertas = [x for x in xs if not x["revisado_por"]]
    links = [{"label": f"Abrir el control de {c['mes']}", "href": f"#/fact-control/{c['id']}"}]
    if not xs:
        return _r(f"{nada} ({_hecho(c)}).", links=links, suggest=SUGERENCIAS)
    ya = len(xs) - len(abiertas)
    if not abiertas:
        return _r("No queda ninguna pendiente: " + (f"las {len(xs)} que había ya se marcaron como resueltas" if len(xs) > 1 else "la única que había ya se marcó como resuelta") + f" ({_hecho(c)}).", links=links)
    b = [_linea(x) + (f". {detalle(x)}" if detalle and detalle(x) else "") for x in abiertas[:MUESTRA]]
    if len(abiertas) > MUESTRA:
        b.append(f"… y {len(abiertas) - MUESTRA} más: están todas en el control.")
    return _r(f"{titulo.format(n=len(abiertas))} ({_hecho(c)})" + (f". Otras {ya} ya se marcaron como resueltas." if ya else "."), b, links,
              facturas=[{"archivo": x["archivo"], "nombre": x["archivo"].rsplit("/", 1)[-1]} for x in abiertas[:MUESTRA] if x["archivo"]])


def _ayuda():
    return _r("Puedo rastrear facturas y decirte si están bien cargadas. Contesto con el último control del mes y con las facturas que ya se leyeron de la carpeta.",
              ["Qué falta cargar, qué está mal cargado o qué está en Magnus sin su archivo (de un mes en particular, si lo nombrás).",
               "Buscar una factura por número, proveedor, CUIT o importe: «buscá la 0003-00015201», «facturas de Cables del Centro».",
               "Percepciones de IIBB por jurisdicción: lo cargado contra lo que dicen las facturas.",
               "No cargo ni corrijo nada en Magnus: eso lo hace una persona."], suggest=SUGERENCIAS)


def _jurisdicciones(c, items, t):
    js = c["resumen"].get("jurisdicciones") or []
    links = [{"label": f"Abrir el control de {c['mes']}", "href": f"#/fact-control/{c['id']}"}]
    mal = [x for x in items if x["estado"] in ("mal_cargada", "revisar") and any(k["campo"] == "iibb" and k["estado"] in ("mal", "revisar") for k in x["campos"])]
    if not js and not mal:
        return _r(f"No hay percepciones de IIBB en las facturas comparadas ({_hecho(c)}).", links=links)
    b = [f"{j['nombre']}: {C.pesos(j['magnus'])} en Magnus, {C.pesos(j['factura'])} en las facturas" + (f" (diferencia {C.pesos(j['diferencia'])})" if abs(j["diferencia"]) > 1 else "") for j in js]
    b += [f"Para corregir o revisar: {_linea(x)}. " + "; ".join(k["detalle"] for k in x["campos"] if k["campo"] == "iibb" and k["detalle"]) for x in mal[:MUESTRA]]
    return _r(f"Percepciones de IIBB por jurisdicción, de las facturas que están en los dos lados ({_hecho(c)}):", b, links)


def _resumen(c, items):
    e = c["resumen"]["estados"]
    ab = sum(1 for x in items if x["estado"] not in ("ok", "no_factura") and not x["revisado_por"])
    b = [f"Bien cargadas: {e['ok']}", f"Faltan cargar en Magnus: {e['falta_cargar']}", f"Mal cargadas: {e['mal_cargada']}", f"Para revisar a mano: {e['revisar']}", f"En Magnus sin archivo: {e['sin_archivo']}"]
    if e.get("ilegible"):
        b.append(f"Archivos que no se pudieron leer: {e['ilegible']}")
    return _r(f"Así está {c['mes']} ({_hecho(c)}). Quedan {ab} sin resolver.", b, [{"label": f"Abrir el control de {c['mes']}", "href": f"#/fact-control/{c['id']}"}], SUGERENCIAS)


def _buscar(u, texto):
    limpio = re.sub(r"\b(?:busca\w*|rastrea\w*|encontra\w*|mostra\w*|decime|fijate|revisa\w*|esta\w*|bien|mal|cargad[ao]s?|cargar|en|magnus|si|me|que|cual|cuales|hay|la|las|el|los|de|del|numero|nro|tiene|tenes|tenemos|quiero|ver|dame|"
                    r"carpetas?|archivos?|donde|por|favor|mes|importe|total|proveedor|a|con|cuit|facturas?|fcs?|notas?|credito|debito|control\w*|lexa|hola|sobre|una?|es|son|todas?|todos?)\b", " ", L.llano(texto).lower())
    p = periodo_en(texto)
    if p:
        limpio = re.sub(r"\b(?:ene|feb|mar|abr|may|jun|jul|ago|sep|set|oct|nov|dic)(?:ero|rero|zo|il|o|io|osto|t?iembre|ubre|iembre)?\b(?:\s+20\d{2})?|(?<![\d-])\d{1,2}\s?/\s?20\d{2}", " ", limpio)
    limpio = re.sub(r"[¿?¡!:;]", " ", limpio)
    if not re.sub(r"[\W_]", "", limpio):
        return None
    r = F.buscar(u, limpio)
    fs = [x for x in r["facturas"] if not p or x["periodo"] == p or (p.startswith("-") and x["periodo"].endswith(p))]
    if not fs:
        if not r["leidas"]:
            return _r("Todavía no se leyó ninguna factura: hacé un control del mes o leé una carpeta desde «Buscar facturas».", links=[{"label": "Buscar facturas", "href": "#/fact-buscar"}])
        return _r(f"No encontré ninguna factura que coincida con «{limpio.strip()}»" + (" en ese mes" if p else "") + f". Miré las {r['leidas']} que ya se leyeron y los controles hechos. "
                  "Si es de otra carpeta, primero hay que leerla.", links=[{"label": "Buscar facturas", "href": "#/fact-buscar"}])
    b = []
    for x in fs[:MUESTRA]:
        t = _linea(x) + ": " + (_ESTADO_TXT.get(x["estado"], x["estado"]) + (", ya marcada como resuelta" if x["resuelto"] else ""))
        b.append(t + (". " + " ".join(x["detalle"]) if x["detalle"] else "") + ("" if x["archivo"] else ". No está el archivo en la carpeta"))
    if r["total"] > len(b):
        b.append(f"… y {r['total'] - len(b)} más: están en «Buscar facturas».") if not p else None
    return _r(f"Encontré {len(fs)}:" if len(fs) > 1 else "La encontré:", b, [{"label": "Ver en Buscar facturas", "href": "#/fact-buscar"}],
              facturas=[{"archivo": x["archivo"], "nombre": x["archivo"].rsplit("/", 1)[-1]} for x in fs[:MUESTRA] if x["archivo"]])


def responder(u, texto):
    require(u, "fact_ver")
    texto = str(texto or "").strip()[:MAX_TEXTO]
    if not texto:
        raise ValueError("Escribí tu consulta.")
    t = _t(texto)
    if re.fullmatch(r"(?:HOLA|BUEN[AO]S?(?: DIAS| TARDES| NOCHES)?|AYUDA|QUE PODES HACER|QUE SABES HACER|[¿?!¡ ])+", t):
        return _ayuda()
    if re.search(r"\b(?:CARG[AÁ](?:LA|LAS|ME)?|CORREG[IÍ](?:LA|LAS|R|ME)?|MODIFIC\w+|BORR[AÁ]\w*|ELIMIN\w+|RENOMBR\w+)\b", t) and not re.search(r"\bFALTA\w*|\bSIN CARGAR|\bQUE HAY QUE\b", t):
        return _r("Eso lo hace una persona: yo busco y controlo, pero no cargo ni corrijo en Magnus ni cambio archivos. Los nombres se cambian desde «Nombres de archivos», con tu confirmación.",
                  links=[{"label": "Nombres de archivos", "href": "#/fact-nombres"}], suggest=SUGERENCIAS)
    # algo puntual (un número, un CUIT, un importe) se busca siempre, aunque la frase diga «mal cargada»
    q = F.filtro(re.sub(r"(?<![\d-])(?:0?[1-9]|1[0-2])\s?[/-]\s?20\d{2}(?!\d)|\b20\d{2}\b", " ", texto))
    if q["nro"] is not None or q["cuit"] or q["importe"] is not None:
        return _buscar(u, texto) or _ayuda()
    if re.search(r"\bCOMO (?:SE |HAGO|FUNCIONA|USO|CARGO|PUEDO)|\bQUE ES (?:LA |EL )?(?:FACTURACION|PUNTEO|CONTROL)|PARA QUE SIRVE|QUE HACE LA SECCION", t):
        r = _ayuda()
        r["links"] = [{"label": "Control del mes", "href": "#/fact-control"}, {"label": "Punteo de IVA e IIBB", "href": "#/fact-punteo"}, {"label": "Nombres de archivos", "href": "#/fact-nombres"}]
        return r
    pide = None
    if re.search(r"\bPUNTEO\b", t):
        return _r("El punteo se hace en su pantalla: subís la lista del período de IVA y comparo cada una con su factura.", links=[{"label": "Ir al punteo", "href": "#/fact-punteo"}])
    if re.search(r"SIN (?:EL |SU )?(?:ARCHIVO|PDF|FACTURA|CARPETA)|(?:PERO|QUE|Y) NO (?:ESTEN? |ESTAN? )?EN (?:LA |LAS )?CARPETAS?|NO (?:ESTAN?|TIENEN?|HAY)\b.{0,25}(?:CARPETA|ARCHIVO|PDF)|FALTAN? (?:EL |LOS )?(?:ARCHIVOS?|PDFS?)", t):
        pide = "sin_archivo"
    elif re.search(r"\bFALTAN?\b|SIN CARGAR|NO (?:ESTAN?|FUERON|FUE|SE)\b.{0,15}CARG|PENDIENTES? DE CARG|HAY QUE CARGAR", t):
        pide = "falta_cargar"
    elif re.search(r"\bMAL\b|ERROR\w*|DIFERENCIAS?|INCORRECT\w+|EQUIVOCAD\w+|BIEN O MAL", t) and not re.search(r"JURISDICCI|IIBB|INGRESOS BRUTOS", t):
        pide = "mal_cargada"
    elif re.search(r"JURISDICCI|\bIIBB\b|INGRESOS BRUTOS|PERCEPCION", t):
        pide = "iibb"
    elif re.search(r"\bRESUMEN\b|COMO (?:VIENE|VAMOS|ESTA|VA)\b|CUANTAS|ESTADO|\bREVISAR\b|ILEGIBLE", t):
        pide = "resumen"
    # «facturas mal cargadas de Cables del Centro»: con un proveedor nombrado, solo las de él
    prov = _proveedor(t)
    if pide is None or (prov and pide in ("resumen",)):
        return _buscar(u, texto) or _sin_datos(texto)
    c, items, falta = _control(texto)
    if not c:
        return _r(falta, links=[{"label": "Hacer un control del mes", "href": "#/fact-control"}] if can(u["role"], "fact_control") else None)
    if prov:
        items = [x for x in items if L.llano(x["proveedor"]) in prov]
    if pide == "sin_archivo":
        return _lista(c, items, ("sin_archivo",), "Hay {n} cargadas en Magnus que no tienen su archivo en la carpeta", "Todas las cargadas en Magnus tienen su archivo")
    if pide == "falta_cargar":
        return _lista(c, items, ("falta_cargar",), "Hay {n} en la carpeta que faltan cargar en Magnus", "No falta cargar ninguna")
    if pide == "mal_cargada":
        r = _lista(c, items, ("mal_cargada",), "Hay {n} mal cargadas", "No hay ninguna mal cargada", _que)
        n = sum(1 for x in items if x["estado"] == "revisar" and not x["revisado_por"])
        if n:
            r["text"] += f" Además hay {n} para revisar a mano (leídas de un escaneo o con algún dato que no se pudo confirmar)."
        return r
    if pide == "iibb":
        return _jurisdicciones(c, items, t)
    return _resumen(c, items)


def _proveedor(t):
    """Nombres de proveedores conocidos que la pregunta nombra: por una palabra propia del nombre (de 4 letras o más) o por el nombre completo si es todo genérico."""
    con = connect()
    try:
        nombres = {L.llano(r["razon"]) for r in con.execute("SELECT razon FROM fact_proveedores")}
    finally:
        con.close()
    pal = set(re.findall(r"[A-Z0-9ÑÜ]{4,}", t))
    comunes = {"FACTURA", "FACTURAS", "CARGADA", "CARGADAS", "CARGAR", "MAGNUS", "CARPETA", "ARCHIVO", "FALTAN", "INGRESOS", "BRUTOS", "PARA", "TRANSPORTE", "TRANSPORTES", "SERVICIO", "SERVICIOS", "CENTRO", "COMERCIAL", "INDUSTRIAL",
               "INDUSTRIAS", "DISTRIBUIDORA", "ARGENTINA", "GRUPO", "HERMANOS", "HIJOS", "CORDOBA", "BUENOS", "AIRES", "SOCIEDAD", "ANONIMA", "MATERIALES", "ELECTRICIDAD", "METALURGICA", "CASA", *(m.upper() for m in F._MES_LARGO)}
    return {n for n in nombres if (p := set(re.findall(r"[A-Z0-9ÑÜ]{4,}", n))) and p & pal and (p <= pal or (p & pal) - comunes)}


def _sin_datos(texto):
    c, items, falta = _control(texto)
    return _resumen(c, items) if c else _r(falta, links=[{"label": "Control del mes", "href": "#/fact-control"}], suggest=SUGERENCIAS)


def consultar(u, b):
    return responder(u, b.get("message"))


def desde_asistente(u, texto):
    """Para el Asistente general: si la consulta es de facturas la contesta este módulo (y no sale del portal). None = no es de facturas."""
    if not es_de_facturas(texto):
        return None
    if not can(u["role"], "fact_ver"):
        return _r("Las facturas de proveedores son de la sección Facturación, que usan Administración, Abastecimiento, Gerencia y Sistemas.")
    return responder(u, texto)
