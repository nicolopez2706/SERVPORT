"""Base de ayuda de SERVPORT: respuestas cortas y CURADAS sobre cómo funciona el sistema (backend/ayuda/*.md).

La usan dos cosas, con la misma fuente:
  * el Asistente SIN inteligencia artificial: contesta «¿cómo funciona el pase a azul?» buscando el tema por palabras clave (gratis, offline);
  * el agente «guia» de n8n: pide el tema y lo explica con sus palabras (así no inventa: parte siempre de este texto).

Cada tema es un .md con encabezado (titulo, claves, enlace). El texto puede llevar {{marcas}} que se completan con la configuración REAL del
portal (plazo del pase, modo de Producción, etc.), así la ayuda nunca queda desactualizada respecto del .env.
No depende de FastAPI: se prueba solo (tests/test_ayuda.py)."""
import re
import unicodedata
from pathlib import Path

from . import codificacion, magnus_api
from .config import settings

CARPETA = Path(__file__).resolve().parents[1] / "ayuda"
_cache = {}


def _norm(s):
    s = unicodedata.normalize("NFD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9 ]+", " ", s)


_STOP = set("de del la el los las un una unos unas y o a en por para con que es se como cual cuales me mi mis te tu al lo le les si no ya hay "
            "esta este eso esto son ser sobre cuando donde porque quien quienes explica explicame decime contame dame".split())


def _palabras(s):
    return {w for w in _norm(s).split() if len(w) > 2 and w not in _STOP}


def _cargar():
    clave = tuple(sorted((p.name, p.stat().st_mtime_ns) for p in CARPETA.glob("*.md")))
    if _cache.get("clave") == clave:
        return _cache["temas"]
    temas = {}
    for p in sorted(CARPETA.glob("*.md")):
        txt = p.read_text(encoding="utf-8")
        m = re.match(r"---\n(.*?)\n---\n(.*)", txt, re.S)
        if not m:
            continue
        meta = dict(re.findall(r"^(\w+):\s*(.*)$", m.group(1), re.M))
        claves = [c.strip() for c in meta.get("claves", "").split(",") if c.strip()]
        temas[p.stem] = {"id": p.stem, "titulo": meta.get("titulo", p.stem), "claves": claves, "enlace": meta.get("enlace", ""),
                         "texto": m.group(2).strip(), "_pal_claves": set().union(*[_palabras(c) for c in claves]) if claves else set(),
                         "_frases": [_norm(c).strip() for c in claves], "_pal_titulo": _palabras(meta.get("titulo", ""))}
    _cache.update({"clave": clave, "temas": temas})
    return temas


def parametros():
    """Valores reales de la configuración que la ayuda cita."""
    try:
        fams = ", ".join(f"{f['id']} ({f['nombre']})" for f in codificacion.familias())
    except Exception:
        fams = "(no se pudo leer la lista de familias)"
    return {"plazo_dias": settings.pase_plazo_dias, "modo_produccion": settings.produccion_modo, "max_por_envio": settings.produccion_max_por_envio,
            "estados_azul": "; ".join(settings.magnus_estados_azul), "familias_codificacion": fams,
            "escritura_magnus": "habilitada" if magnus_api.escritura_habilitada() else "apagada (el portal solo lee Magnus)"}


def _completar(texto):
    p = parametros()
    return re.sub(r"\{\{(\w+)\}\}", lambda m: str(p.get(m.group(1), m.group(0))), texto)


def temas():
    """Lista de temas disponibles (id y título)."""
    return [{"id": t["id"], "titulo": t["titulo"]} for t in _cargar().values()]


def tema(id_):
    t = _cargar().get(id_)
    if not t:
        return None
    return {"id": t["id"], "titulo": t["titulo"], "enlace": t["enlace"], "texto": _completar(t["texto"])}


def buscar(consulta, n=2, minimo=3):
    """Temas que mejor responden a una pregunta, de mayor a menor puntaje. Cada coincidencia con una frase clave vale más que una palabra suelta.
    Devuelve [] si nada alcanza el puntaje mínimo (mejor no contestar que contestar cualquier cosa)."""
    q = _norm(consulta)
    pal = _palabras(consulta)
    if not pal:
        return []
    out = []
    for t in _cargar().values():
        pts = 0
        for fr in t["_frases"]:
            if fr and re.search(rf"(?<![a-z0-9]){re.escape(fr)}(?![a-z0-9])", q):
                pts += 3 if " " in fr else 2
        pts += len(pal & t["_pal_claves"]) + len(pal & t["_pal_titulo"])
        if pts >= minimo:
            out.append((pts, t["id"]))
    out.sort(key=lambda x: (-x[0], x[1]))
    return [tema(i) | {"puntaje": p} for p, i in out[:n]]
