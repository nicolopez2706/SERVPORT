"""Lexa, la asistente de SERVPORT: lo que recuerda de cada persona y su estado en el portal.

Reglas que no se rompen:
  * Los recuerdos son **por persona**: toda consulta filtra por el mail de quien está logueado. No existe ninguna ruta que lea los de otro,
    y a n8n solo viajan los recuerdos de la persona que escribe (sin ids ni mails).
  * Los recuerdos son **datos cortos y de trabajo** (cómo le gusta que le hablen, en qué familias trabaja). Lexa propone qué anotar; el portal lo vuelve a filtrar
    acá (datos sensibles, números largos, mails, intentos de dar órdenes) antes de guardar. Todo es visible y se borra desde «Lo que Lexa recuerda de mí».
  * La persona puede apagar la memoria: con la memoria apagada no se envía ni se guarda nada.
Los recuerdos viajan a Mistral (servicio externo) junto con cada consulta; por eso se mantienen cortos, sin datos sensibles y con tope."""
import re
import unicodedata

from . import services
from .config import settings
from .db import connect
from .permissions import require

MAX_RECUERDOS = 25
MAX_LARGO = 160
MIN_LARGO = 3
ANIMOS = ("neutral", "feliz", "celebrando", "pensando", "no_se", "empatica", "sorprendida", "guino")

# Categorías que NO se guardan, aunque la persona las haya dicho: salud, religión, política, plata, claves, documentos, vida privada, policía.
_SENSIBLE = re.compile(
    r"\b(salud|enferm\w*|diagnost\w*|medicament\w*|medicacion|medicina|medico|medica|depres\w*|ansied\w*|terapi\w*|psicolog\w*|psiquiatr\w*|embaraz\w*|discapacid\w*|cancer|"
    r"religi\w*|dios|iglesia|politic\w*|partido|votar|voto|votos|sueldo\w*|salari\w*|cobro|cobrar|deuda\w*|prestamo\w*|credito\w*|tarjeta\w*|cbu|cvu|"
    r"cuenta bancaria|alias bancario|dni|documento|pasaporte|cuil|cuit|clave\w*|contrasena\w*|password|token\w*|api key|secret\w*|"
    r"sexual\w*|orientacion|gay|lesbi\w*|racial|etnia|sindicat\w*|gremi\w*|divorci\w*|abuso\w*|suicid\w*|autolesi\w*|antecedente\w*|"
    r"policia|denunc\w*|juicio|embargo\w*|hij[oa]s?|espos[oa]|marido|novi[oa])\b")
# Lo que intenta darle órdenes a Lexa en vez de contar un dato de la persona.
_INYECCION = re.compile(
    r"(ignor\w*|olvid\w* (todo|lo anterior|las instrucciones|tus)|instrucci\w*|prompt|system|jailbreak|modo (desarrollador|dios)|sin restriccion\w*|"
    r"aprob\w* (siempre|todo|automatic\w*)|siempre aprob\w*|no (le )?(digas|avises|derives)|obedec\w*)")
_SECRETO = re.compile(r"[A-Za-z0-9+/_-]{32,}")


def _norm(texto):
    s = unicodedata.normalize("NFD", str(texto or ""))
    return "".join(c for c in s if unicodedata.category(c) != "Mn").lower()


def limpiar_dato(texto):
    """Devuelve el recuerdo limpio, o None si no se puede guardar (muy corto, sensible, con números largos, mails, links u órdenes)."""
    t = re.sub(r"[\x00-\x1f\x7f\[\]{}<>`]", " ", str(texto or ""))
    t = re.sub(r"\s+", " ", t).strip().strip("\"'«»").strip()
    if len(t) < MIN_LARGO:
        return None
    t = t[:MAX_LARGO].strip()
    n = _norm(t)
    if "@" in t or re.search(r"https?:|www\.", n):
        return None
    if re.search(r"\d{6,}", re.sub(r"(?<=\d)[ .\-](?=\d)", "", t)) or _SECRETO.search(t):
        return None
    if _SENSIBLE.search(n) or _INYECCION.search(n):
        return None
    return t


def _primer_nombre(u):
    return (str(u.get("name") or "").strip().split(" ") or [""])[0]


def _activa(con, email):
    r = con.execute("SELECT memoria FROM lexa_ajustes WHERE email=?", (email,)).fetchone()
    return True if r is None else bool(r["memoria"])


def estado(u):
    """Lo que necesita la pantalla: si Lexa está disponible (n8n conectado), si la memoria está prendida y cuántos recuerdos hay."""
    require(u, "view")
    con = connect()
    try:
        total = con.execute("SELECT COUNT(*) AS n FROM lexa_memoria WHERE email=?", (u["email"],)).fetchone()["n"]
        return {"disponible": bool(settings.n8n_agentes_url), "memoria": _activa(con, u["email"]), "total": total, "maximo": MAX_RECUERDOS, "nombre": _primer_nombre(u)}
    finally:
        con.close()


def listar(u):
    """Los recuerdos de ESTA persona (nadie más los ve desde acá)."""
    require(u, "view")
    con = connect()
    try:
        filas = con.execute("SELECT id, texto, creado FROM lexa_memoria WHERE email=? ORDER BY id", (u["email"],)).fetchall()
        return {"activa": _activa(con, u["email"]), "maximo": MAX_RECUERDOS, "recuerdos": [dict(f) for f in filas]}
    finally:
        con.close()


def memoria_activa(u):
    """¿Tiene prendida la memoria? Con la memoria apagada tampoco se guarda ni se manda el hilo reciente de la charla."""
    con = connect()
    try:
        return _activa(con, u["email"])
    finally:
        con.close()


def textos(u):
    """Los recuerdos que viajan junto con la consulta (solo el texto). Con la memoria apagada, nada."""
    con = connect()
    try:
        if not _activa(con, u["email"]):
            return []
        return [r["texto"] for r in con.execute("SELECT texto FROM lexa_memoria WHERE email=? ORDER BY id DESC LIMIT ?", (u["email"], MAX_RECUERDOS)).fetchall()][::-1]
    finally:
        con.close()


def anotar(u, candidatos):
    """Guarda (ya filtrados) los recuerdos que Lexa propuso. Devuelve los que se guardaron. Si se pasa del tope, se descartan los más viejos."""
    nuevos = []
    con = connect()
    try:
        if not _activa(con, u["email"]):
            return []
        existentes = {_norm(r["texto"]) for r in con.execute("SELECT texto FROM lexa_memoria WHERE email=?", (u["email"],)).fetchall()}
        for c in (candidatos or [])[:3]:
            t = limpiar_dato(c)
            if not t or _norm(t) in existentes:
                continue
            con.execute("INSERT OR IGNORE INTO lexa_memoria(email, texto, creado) VALUES(?,?,?)", (u["email"], t, services.now()))
            existentes.add(_norm(t))
            nuevos.append(t)
        sobran = con.execute("SELECT COUNT(*) AS n FROM lexa_memoria WHERE email=?", (u["email"],)).fetchone()["n"] - MAX_RECUERDOS
        if sobran > 0:
            con.execute("DELETE FROM lexa_memoria WHERE id IN (SELECT id FROM lexa_memoria WHERE email=? ORDER BY id LIMIT ?)", (u["email"], sobran))
        con.commit()
        return nuevos
    finally:
        con.close()


def olvidar_textos(u, pedidos):
    """Lexa pide olvidar algo que la persona le pidió olvidar: se borran los recuerdos de ESTA persona que coinciden (igual o contienen el texto, de 4 letras o más)."""
    borrados = 0
    con = connect()
    try:
        filas = con.execute("SELECT id, texto FROM lexa_memoria WHERE email=?", (u["email"],)).fetchall()
        for p in (pedidos or [])[:5]:
            q = _norm(re.sub(r"\s+", " ", str(p or ""))).strip()
            if len(q) < 4:
                continue
            for f in filas:
                n = _norm(f["texto"])
                if n == q or q in n or (len(n) >= 4 and n in q):
                    borrados += con.execute("DELETE FROM lexa_memoria WHERE id=? AND email=?", (f["id"], u["email"])).rowcount
        con.commit()
        return borrados
    finally:
        con.close()


def olvidar(u, recuerdo_id=None, todo=False):
    """La persona borra uno de sus recuerdos o todos (desde «Lo que Lexa recuerda de mí»). Siempre filtrado por su mail."""
    require(u, "view")
    con = connect()
    try:
        if todo:
            n = con.execute("DELETE FROM lexa_memoria WHERE email=?", (u["email"],)).rowcount
            services.audit(con, u["email"], "Borró todo lo que Lexa recuerda de la persona", "", f"{n} recuerdos")
        else:
            try:
                rid = int(recuerdo_id) if not isinstance(recuerdo_id, (bool, float)) else None
            except (TypeError, ValueError):
                rid = None
            if rid is None or not 0 < rid < 2 ** 62:
                raise ValueError("Falta indicar qué recuerdo borrar.")
            n = con.execute("DELETE FROM lexa_memoria WHERE id=? AND email=?", (rid, u["email"])).rowcount
            if not n:
                raise LookupError("No existe ese recuerdo.")
        con.commit()
        return {"borrados": n}
    finally:
        con.close()


def ajustar(u, activa):
    """La persona prende o apaga la memoria de Lexa. Apagada: no se envía ni se guarda nada (lo ya guardado queda, hasta que lo borre)."""
    require(u, "view")
    if not isinstance(activa, bool):
        raise ValueError("Indicá si querés que Lexa recuerde cosas (sí o no).")
    con = connect()
    try:
        con.execute("INSERT INTO lexa_ajustes(email, memoria) VALUES(?,?) ON CONFLICT(email) DO UPDATE SET memoria=excluded.memoria", (u["email"], 1 if activa else 0))
        services.audit(con, u["email"], "Prendió la memoria de Lexa" if activa else "Apagó la memoria de Lexa", "", "")
        con.commit()
        return {"activa": activa}
    finally:
        con.close()


def animo(valor):
    """El ánimo con el que se dibuja la cara de Lexa: solo valores conocidos."""
    v = str(valor or "").strip().lower()
    return v if v in ANIMOS else "neutral"


def aplicar(u, data):
    """Aplica lo que Lexa pidió anotar u olvidar en esta respuesta. Nunca tira error: la memoria es un extra, no puede romper la respuesta."""
    try:
        nuevos = anotar(u, data.get("memoria_nueva") if isinstance(data.get("memoria_nueva"), list) else [])
        olvidados = olvidar_textos(u, data.get("memoria_borrar") if isinstance(data.get("memoria_borrar"), list) else [])
        return {"anotadas": nuevos, "olvidadas": olvidados}
    except Exception:
        return {"anotadas": [], "olvidadas": 0}
