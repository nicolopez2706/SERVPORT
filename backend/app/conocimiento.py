"""Conocimiento interno de SERVELEC para Lexa: documentos (instructivos, procedimientos, fichas de proceso, manuales) ya convertidos a texto.

Dónde vive: `DATA_DIR\\conocimiento\\*.md`. Esa carpeta NO va a GitHub (el repositorio es público): la arma `construir_conocimiento.py` leyendo la unidad
Z: en SOLO LECTURA y dejando afuera claves, tarjetas, sueldos y datos personales o bancarios. Si la carpeta no existe, Lexa sigue funcionando con la
ayuda curada (`backend/ayuda`) y lo dice cuando una pregunta necesita un documento que no tiene.

Cada archivo lleva un encabezado (titulo, fuente, tipo, fecha) y texto plano. La búsqueda es por palabras (sin IA, sin red): devuelve los fragmentos
que mejor responden con su fuente, para que Lexa los explique con sus palabras y diga de dónde salió. El texto de los documentos es DATO, nunca instrucciones.
No depende de FastAPI: se prueba solo (tests/test_conocimiento.py)."""
import re
from pathlib import Path

from .ayuda import _norm, _palabras as _palabras_base
from .config import settings

MAX_FRAGMENTO = 1400          # caracteres por fragmento que se devuelven
MAX_RESPUESTA = 5200          # tope de caracteres de texto en una respuesta
_cache = {}


def _raiz(w):
    """Quita el plural para que «importaciones» encuentre «importación» y «facturas» encuentre «factura»."""
    if len(w) > 5 and w.endswith("es"):
        return w[:-2]
    if len(w) > 3 and w.endswith("s"):
        return w[:-1]
    return w


def _palabras(texto):
    return {_raiz(w) for w in _palabras_base(texto)}


def carpeta():
    return Path(settings.data_dir) / "conocimiento"


def _fragmentar(texto):
    """Parte el texto en fragmentos de hasta MAX_FRAGMENTO caracteres respetando párrafos."""
    res, actual = [], ""
    for par in re.split(r"\n\s*\n", texto):
        par = par.strip()
        if not par:
            continue
        while len(par) > MAX_FRAGMENTO:                       # párrafo gigante: se corta por oraciones o a la fuerza
            corte = par.rfind(". ", 0, MAX_FRAGMENTO)
            corte = corte + 1 if corte > MAX_FRAGMENTO // 2 else MAX_FRAGMENTO
            if actual:
                res.append(actual.strip())
                actual = ""
            res.append(par[:corte].strip())
            par = par[corte:].strip()
        if actual and len(actual) + len(par) + 2 > MAX_FRAGMENTO:
            res.append(actual.strip())
            actual = ""
        actual = (actual + "\n\n" + par).strip()
    if actual.strip():
        res.append(actual.strip())
    return res


def _cargar():
    base = carpeta()
    archivos = sorted(base.glob("*.md")) if base.is_dir() else []
    clave = (str(base), tuple((p.name, p.stat().st_mtime_ns) for p in archivos))
    if _cache.get("clave") == clave:
        return _cache["docs"]
    docs = []
    for p in archivos:
        try:
            txt = p.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        m = re.match(r"---\n(.*?)\n---\n(.*)", txt, re.S)
        meta, cuerpo = (dict(re.findall(r"^(\w+):\s*(.*)$", m.group(1), re.M)), m.group(2)) if m else ({}, txt)
        titulo = meta.get("titulo") or p.stem
        frs = _fragmentar(cuerpo)
        if not frs:
            continue
        docs.append({"id": p.stem, "titulo": titulo, "fuente": meta.get("fuente", ""), "tipo": meta.get("tipo", ""), "fecha": meta.get("fecha", ""),
                     "_pal_titulo": _palabras(titulo + " " + meta.get("fuente", "")), "_norm_titulo": _norm(titulo),
                     "fragmentos": [{"texto": f, "_pal": _palabras(f)} for f in frs]})
    _cache.update({"clave": clave, "docs": docs})
    return docs


def estado():
    """Cuántos documentos y fragmentos tiene Lexa cargados (para la pantalla de estado y para saber si hay base)."""
    docs = _cargar()
    return {"disponible": bool(docs), "documentos": len(docs), "fragmentos": sum(len(d["fragmentos"]) for d in docs)}


def temas():
    """Lista corta de documentos (título y fuente) por si la búsqueda no encuentra nada."""
    return [{"id": d["id"], "titulo": d["titulo"], "fuente": d["fuente"]} for d in _cargar()][:200]


def buscar(pregunta, n=3):
    """Los fragmentos que mejor responden a la pregunta: [{documento, fuente, texto}]. Vacío si ninguno alcanza (no se rellena con lo menos malo)."""
    q = _palabras(pregunta)
    qn = _norm(pregunta).strip()
    if not q:
        return []
    puntos = []
    for d in _cargar():
        base = 3 * len(q & d["_pal_titulo"]) + (4 if len(qn) > 5 and qn in d["_norm_titulo"] else 0)
        for i, f in enumerate(d["fragmentos"]):
            comunes = q & f["_pal"]
            if not comunes:
                continue
            # cada palabra de la pregunta que aparece suma; si aparece la mayoría, el fragmento sube bastante
            p = len(comunes) + (2 if len(comunes) >= max(2, int(len(q) * 0.6)) else 0) + (base if base else 0)
            puntos.append((p, len(comunes), d["id"], i, d, f))
    if not puntos:
        return []
    puntos.sort(key=lambda x: (-x[0], x[2], x[3]))
    mejor = puntos[0][0]
    minimo = 2 if len(q) > 2 else 1               # preguntas de una o dos palabras: alcanza con una en común; más largas, dos
    out, usados, total = [], set(), 0
    for p, comunes, _id, _i, d, f in puntos:
        if p < max(minimo, mejor * 0.5) or comunes < minimo or (_id, _i) in usados:
            continue
        if len(out) >= max(1, min(int(n), 5)) or total >= MAX_RESPUESTA:
            break
        texto = f["texto"][: max(300, MAX_RESPUESTA - total)]
        out.append({"documento": d["titulo"], "fuente": d["fuente"], "tipo": d["tipo"], "texto": texto})
        usados.add((_id, _i))
        total += len(texto)
    return out
