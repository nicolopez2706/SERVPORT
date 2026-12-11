"""Derivar una consulta a una PERSONA cuando el Asistente (o un agente) no la puede resolver.

Cómo funciona:
  1. El Asistente sugiere un área (o la persona elige una) y muestra un botón «Derivar a Ingeniería por Slack / mail».
  2. NADA se manda por lo que «entendió» el modelo: la derivación se crea solo cuando la persona aprieta el botón (acción confirmada).
  3. El portal guarda la consulta (pantalla «Consultas derivadas»), la deja en Auditoría y avisa a n8n (evento derivacion_consulta); n8n la manda
     al canal de Slack y/o a los correos del área. La respuesta se da directamente a quien preguntó (el mail lleva «responder a»).
  4. Si n8n no está configurado, la consulta igual queda registrada y visible en el portal; el aviso lo dice con franqueza.

Las áreas y sus canales/correos salen de catalogos/derivaciones.json, con un archivo propio en DATA_DIR/derivaciones.json que pisa lo que
cambie (ahí van los correos reales, que no se suben a git). No depende de FastAPI: se prueba solo (tests/test_derivaciones.py)."""
import json
import re
import threading
import time
from pathlib import Path

from . import services
from .config import settings
from .db import connect
from .permissions import PermissionDenied, can, require

BASE = Path(__file__).resolve().parents[1] / "catalogos" / "derivaciones.json"
VIAS = ("slack", "mail", "ambos")
MAX_MENSAJE, MAX_CONTEXTO, MAX_POR_HORA = 1500, 1500, 10
AREA_DE_ROL = {"Ingeniería": "ingenieria", "Abastecimiento": "abastecimiento", "Gerencia": "gerencia", "Sistemas": "sistemas", "Administración": "administracion"}
_LOCK, _recientes = threading.Lock(), {}
_ID = re.compile(r"[a-z][a-z0-9_]{1,30}")
_MAIL = re.compile(r"[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+")


def _ahora():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _leer(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (ValueError, OSError):
        return {}


def catalogo():
    """Áreas con su configuración vigente: catálogo del repo + lo que cambie el archivo de DATA_DIR. Valida todo (lo inválido se descarta)."""
    areas = {}
    for fuente in (_leer(BASE), _leer(settings.data_dir / "derivaciones.json")):
        for a in fuente.get("areas", []) if isinstance(fuente, dict) else []:
            if not isinstance(a, dict) or not _ID.fullmatch(str(a.get("id", ""))):
                continue
            actual = areas.setdefault(a["id"], {"id": a["id"], "nombre": a["id"].title(), "temas": [], "slack": "", "correos": []})
            if isinstance(a.get("nombre"), str) and a["nombre"].strip():
                actual["nombre"] = a["nombre"].strip()[:60]
            if isinstance(a.get("temas"), list):
                actual["temas"] = [str(t)[:200] for t in a["temas"] if str(t).strip()][:12]
            if isinstance(a.get("slack"), str):
                actual["slack"] = a["slack"].strip() if re.fullmatch(r"#[a-z0-9._-]{1,79}", a["slack"].strip()) else ""
            if isinstance(a.get("correos"), list):
                actual["correos"] = [c.strip() for c in a["correos"] if isinstance(c, str) and _MAIL.fullmatch(c.strip())][:8]
    return areas


def _vias_posibles(a):
    return {"slack": bool(a["slack"]), "mail": bool(a["correos"])}


def areas(u):
    """Áreas disponibles para derivar y por qué vías se puede (sin mostrar los correos)."""
    require(u, "derivar_crear")
    return {"areas": [{"id": a["id"], "nombre": a["nombre"], "temas": a["temas"], "vias": _vias_posibles(a)} for a in catalogo().values()],
            "como_se_deriva": "La persona confirma con un botón; el portal registra la consulta y avisa por Slack y/o mail al área."}


def ids_validos():
    return sorted(catalogo())


def _limpiar(t, maximo):
    t = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(t or "")).strip()
    return t[:maximo]


def crear(u, area, via, mensaje, contexto="", origen="asistente"):
    require(u, "derivar_crear")
    if u["role"] == "Automatización":
        raise PermissionDenied("Derivar una consulta lo confirma siempre una persona.")
    cat = catalogo()
    if area not in cat:
        raise ValueError(f"No conozco el área «{str(area)[:30]}». Áreas: {', '.join(c['nombre'] for c in cat.values())}.")
    a = cat[area]
    posibles = _vias_posibles(a)
    if via not in VIAS:
        raise ValueError("Elegí cómo derivarla: Slack, mail o ambos.")
    pedidas = ["slack", "mail"] if via == "ambos" else [via]
    faltan = [v for v in pedidas if not posibles[v]]
    if faltan and len(faltan) == len(pedidas):
        raise ValueError(f"{a['nombre']} todavía no tiene {'canal de Slack' if faltan[0] == 'slack' else 'correo'} cargado; probá por la otra vía o avisale a Sistemas.")
    efectivas = [v for v in pedidas if posibles[v]]
    via_real = "ambos" if len(efectivas) == 2 else efectivas[0]
    mensaje, contexto = _limpiar(mensaje, MAX_MENSAJE), _limpiar(contexto, MAX_CONTEXTO)
    if len(mensaje) < 5:
        raise ValueError("Escribí la consulta que querés derivar (al menos unas palabras).")
    ahora = time.monotonic()
    with _LOCK:
        v = [t for t in _recientes.get(u["email"], []) if ahora - t < 3600]
        if len(v) >= MAX_POR_HORA:
            raise ValueError("Derivaste muchas consultas en la última hora: esperá un rato o hablalo directamente con el área.")
        v.append(ahora)
        _recientes[u["email"]] = v
    con = connect()
    try:
        cur = con.execute("INSERT INTO derivaciones(area,via,de_email,de_nombre,mensaje,contexto,origen,creado) VALUES(?,?,?,?,?,?,?,?)",
                          (area, via_real, u["email"], u.get("name", ""), mensaje, contexto, origen if origen in ("asistente", "agentes") else "asistente", _ahora()))
        did = cur.lastrowid
        services.audit(con, u["email"], "Derivó una consulta", f"deriv#{did}", f"{a['nombre']} ({via_real})")
        con.commit()
    finally:
        con.close()
    avisa = bool(settings.n8n_url)
    return {"id": did, "area": area, "nombre": a["nombre"], "via": via_real, "avisado_por_n8n": avisa,
            "aviso": (f"Listo: le llegó a {a['nombre']} por {'Slack y mail' if via_real == 'ambos' else via_real}. Te van a responder directamente."
                      if avisa else f"Quedó registrada para {a['nombre']} (pantalla «Consultas derivadas»), pero el aviso por Slack/mail todavía no está conectado: conviene avisarles aparte."),
            "sin_la_otra_via": (f"{a['nombre']} no tiene {'correo' if via == 'ambos' and not posibles['mail'] else 'canal de Slack'} cargado; salió solo por la otra vía.") if via == "ambos" and len(efectivas) == 1 else ""}


def resumen_evento(did):
    """Datos para el aviso a n8n (incluye destinos: los resuelve el portal, una sola fuente de verdad)."""
    con = connect()
    try:
        r = con.execute("SELECT * FROM derivaciones WHERE id=?", (did,)).fetchone()
    finally:
        con.close()
    if not r:
        return None
    a = catalogo().get(r["area"]) or {"nombre": r["area"], "slack": "", "correos": []}
    via = r["via"]
    return {"id": r["id"], "area": r["area"], "area_nombre": a["nombre"], "via": via,
            "slack_canal": a["slack"] if via in ("slack", "ambos") else "", "correos": a["correos"] if via in ("mail", "ambos") else [],
            "de_nombre": r["de_nombre"], "de_email": r["de_email"], "mensaje": r["mensaje"], "contexto": r["contexto"], "origen": r["origen"],
            "creado": r["creado"], "url": f"{settings.portal_url}/#/derivaciones"}


def _puede_atender(u, r):
    return u["role"] in ("Gerencia", "Sistemas") or AREA_DE_ROL.get(u["role"]) == r["area"] or r["de_email"] == u["email"]


def _fila(r, nombres, u=None):
    return {"puede_atender": bool(u and r["estado"] == "pendiente" and _puede_atender(u, r)), "id": r["id"], "area": r["area"], "area_nombre": nombres.get(r["area"], r["area"]), "via": r["via"], "de": r["de_nombre"] or r["de_email"],
            "de_email": r["de_email"], "mensaje": r["mensaje"], "contexto": r["contexto"], "origen": r["origen"], "estado": r["estado"],
            "creado": r["creado"], "atendido": r["atendido"], "atendido_por": r["atendido_por"], "nota": r["nota"]}


def listar(u, estado=None):
    """Gerencia y Sistemas ven todas; el resto ve las de su área y las que derivó él."""
    require(u, "derivar_ver")
    nombres = {k: v["nombre"] for k, v in catalogo().items()}
    con = connect()
    try:
        filas = con.execute("SELECT * FROM derivaciones ORDER BY id DESC LIMIT 300").fetchall()
    finally:
        con.close()
    todas = u["role"] in ("Gerencia", "Sistemas")
    propia = AREA_DE_ROL.get(u["role"])
    out = [_fila(r, nombres, u) for r in filas if todas or r["area"] == propia or r["de_email"] == u["email"]]
    if estado:
        out = [x for x in out if x["estado"] == estado]
    return {"consultas": out, "pendientes": sum(1 for x in out if x["estado"] == "pendiente")}


def atender(u, did, nota=""):
    """Marca una consulta como atendida: quien la hizo, alguien del área destino, Gerencia o Sistemas."""
    require(u, "derivar_ver")
    con = connect()
    try:
        r = con.execute("SELECT * FROM derivaciones WHERE id=?", (did,)).fetchone()
        if not r:
            raise LookupError("No existe esa consulta.")
        if not _puede_atender(u, r):
            raise PermissionDenied("Solo la puede cerrar quien la hizo, alguien del área a la que se derivó, Gerencia o Sistemas.")
        if r["estado"] != "pendiente":
            raise ValueError("Esa consulta ya estaba atendida.")
        con.execute("UPDATE derivaciones SET estado='atendida', atendido=?, atendido_por=?, nota=? WHERE id=?", (_ahora(), u["email"], _limpiar(nota, 300), did))
        services.audit(con, u["email"], "Atendió una consulta derivada", f"deriv#{did}", r["area"])
        con.commit()
    finally:
        con.close()
    return {"ok": True}


def pendientes_por_area():
    """Conteo para el resumen entre módulos."""
    con = connect()
    try:
        return {r["area"]: r["n"] for r in con.execute("SELECT area, COUNT(*) n FROM derivaciones WHERE estado='pendiente' GROUP BY area")}
    finally:
        con.close()


def puede_derivar(u):
    return can(u["role"], "derivar_crear") and u["role"] != "Automatización"
