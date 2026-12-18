"""Tareas en curso de SERVPORT (recorrido de Z:, índice de planillas, …) con avance, para mostrarlas en la barra de progreso del portal.

Cómo se usa desde cualquier módulo lento:
    from . import progreso
    progreso.iniciar("zstats", "Recorrido de Doc_Productos", total=0, etapa="Buscando carpetas", vista="listas-colores")
    progreso.avanzar("zstats", hecho=10, total=828, etapa="Leyendo listas de materiales")
    progreso.terminar("zstats", "398 listas leídas")          # o progreso.fallar("zstats", "motivo")
o, para que nunca quede colgada si algo falla:   with progreso.tarea("id", "Título", total=100) as t: ...; t.avanzar(hecho=5)

Cancelación: una tarea que se puede parar se registra con cancelable=True y permiso="<permiso que hace falta para cancelarla>". La persona aprieta la X; el portal
llama a pedir_cancelar() y marca la tarea. QUIEN TRABAJA tiene que mirar progreso.cancelada(id) cada tanto y, si es True, parar y llamar a
progreso.marcar_cancelado(id) (o lanzar progreso.Cancelada(): el «with progreso.tarea(...)» la deja como cancelada, no como error).

Todo vive en memoria (se pierde al reiniciar el portal, que también corta la tarea) y no guarda datos de nadie: solo títulos y números.
El portal lo consulta con GET /api/progreso. Sin total (total=0) la barra es «indeterminada»: se ve que trabaja, sin porcentaje."""
import threading
import time
from contextlib import contextmanager

CONSERVAR_LISTO = 20          # segundos que se sigue mostrando «Listo» después de terminar
CONSERVAR_ERROR = 300         # segundos que se sigue mostrando un error
_LOCK = threading.Lock()
_T = {}


class Cancelada(Exception):
    """Se lanza dentro de una tarea que la persona pidió cancelar."""


def _ahora():
    return time.time()


def iniciar(id, titulo, total=0, etapa="", vista="", cancelable=False, permiso=""):
    """Registra (o reinicia) una tarea. «vista» = ruta de la pantalla del portal que muestra su resultado (se recarga sola al terminar).
    «cancelable»/«permiso»: si se puede parar desde la barra y qué permiso hace falta (ver pedir_cancelar)."""
    with _LOCK:
        _T[id] = {"id": id, "titulo": str(titulo), "etapa": str(etapa), "hecho": 0, "total": max(0, int(total or 0)), "inicio": _ahora(),
                  "fin": None, "estado": "en_curso", "mensaje": "", "vista": str(vista or ""), "cancelable": bool(cancelable),
                  "permiso": str(permiso or ""), "cancelar": False, "quien": "", "fase": None}


def avanzar(id, hecho=None, total=None, etapa=None):
    with _LOCK:
        t = _T.get(id)
        if not t or t["estado"] != "en_curso":
            return
        if hecho is not None:
            t["hecho"] = max(0, int(hecho))
        if total is not None:
            t["total"] = max(0, int(total))
        if etapa is not None:
            t["etapa"] = str(etapa)


def fase(id, desde, hasta):
    """La tarea tiene varias etapas seguidas (carpetas, accesos directos, planillas…): la etapa actual ocupa del «desde» al «hasta» por ciento del total.
    Así el % que se muestra es el de TODA la tarea y no vuelve a cero cuando empieza la etapa siguiente. Los «hecho de total» siguen siendo los de la etapa actual."""
    with _LOCK:
        t = _T.get(id)
        if t and t["estado"] == "en_curso":
            t["fase"] = (float(desde), float(max(desde, hasta)))


def terminar(id, mensaje=""):
    with _LOCK:
        t = _T.get(id)
        if t and t["estado"] == "en_curso":
            t.update(estado="listo", fin=_ahora(), mensaje=str(mensaje))
            if t["total"]:
                t["hecho"] = t["total"]


def fallar(id, mensaje=""):
    with _LOCK:
        t = _T.get(id)
        if t and t["estado"] == "en_curso":
            t.update(estado="error", fin=_ahora(), mensaje=str(mensaje)[:200])


def pedir_cancelar(usuario, id):
    """La persona apretó la X. Verifica el permiso y deja la tarea marcada: quien trabaja la ve con cancelada() y se detiene."""
    from .permissions import require
    with _LOCK:
        t = _T.get(id)
        if not t or t["estado"] != "en_curso":
            raise LookupError("Esa tarea ya terminó o no existe.")
        if not t["cancelable"]:
            raise ValueError("Esa tarea no se puede cancelar desde acá.")
        permiso = t["permiso"]
    if permiso:
        require(usuario, permiso)
    with _LOCK:
        t = _T.get(id)
        if t and t["estado"] == "en_curso":
            t["cancelar"], t["quien"] = True, str((usuario or {}).get("name") or (usuario or {}).get("email") or "")
    return {"ok": True}


def descartar(id):
    """Borra la tarjeta sin dejar rastro (para trabajos que resultaron instantáneos: no vale la pena mostrar «Listo»)."""
    with _LOCK:
        _T.pop(id, None)


def en_curso(id):
    with _LOCK:
        t = _T.get(id)
        return bool(t and t["estado"] == "en_curso")


def cancelada(id):
    with _LOCK:
        t = _T.get(id)
        return bool(t and t["cancelar"] and t["estado"] == "en_curso")


def marcar_cancelado(id, mensaje=""):
    with _LOCK:
        t = _T.get(id)
        if t and t["estado"] == "en_curso":
            quien = t["quien"]
            t.update(estado="cancelado", fin=_ahora(), mensaje=str(mensaje) or ("Cancelado" + (f" por {quien}" if quien else "")))


class _Tarea:
    def __init__(self, id):
        self.id = id

    def avanzar(self, hecho=None, total=None, etapa=None):
        avanzar(self.id, hecho, total, etapa)

    def cancelada(self):
        return cancelada(self.id)


@contextmanager
def tarea(id, titulo, total=0, etapa="", vista="", cancelable=False, permiso=""):
    iniciar(id, titulo, total, etapa, vista, cancelable, permiso)
    try:
        yield _Tarea(id)
    except Cancelada:
        marcar_cancelado(id)
    except BaseException as e:
        fallar(id, f"{type(e).__name__}: {e}")
        raise
    else:
        terminar(id)


def _vista(t, ahora):
    el = (t["fin"] or ahora) - t["inicio"]
    pct = restante = None
    f = t.get("fase")
    if t["total"]:
        frac = min(1.0, t["hecho"] / t["total"])
        pct = min(100.0, round(f[0] + (f[1] - f[0]) * frac if f else 100.0 * frac, 1))
    elif f and f[0] > 0:
        pct = round(f[0], 1)                       # etapa sin total todavía: se queda donde terminó la anterior (nunca vuelve atrás)
    if t["estado"] == "en_curso" and el >= 3:
        if f and pct:
            if pct >= 3:
                restante = int(el / pct * (100.0 - pct))      # aproximado: supone ritmo parejo
        elif t["total"] and t["hecho"] > 0:
            restante = int(el / t["hecho"] * max(0, t["total"] - t["hecho"]))       # aproximado: supone ritmo parejo
    if t["estado"] == "listo":
        pct = 100.0 if (t["total"] or f) else None
    return {"id": t["id"], "titulo": t["titulo"], "etapa": t["etapa"], "estado": t["estado"], "hecho": t["hecho"], "total": t["total"],
            "porcentaje": pct, "transcurrido": int(el), "restante": restante, "mensaje": t["mensaje"], "vista": t["vista"],
            "cancelable": t["cancelable"] and t["estado"] == "en_curso", "cancelando": t["cancelar"] and t["estado"] == "en_curso", "permiso": t["permiso"]}


def listar():
    """Tareas en curso y las que terminaron hace poco. Barato: se llama cada pocos segundos desde el navegador."""
    ahora = _ahora()
    with _LOCK:
        for k in [k for k, t in _T.items() if t["estado"] != "en_curso" and ahora - t["fin"] > (CONSERVAR_ERROR if t["estado"] == "error" else CONSERVAR_LISTO)]:
            del _T[k]
        tareas = sorted(_T.values(), key=lambda t: t["inicio"])
        return {"tareas": [_vista(t, ahora) for t in tareas], "en_curso": sum(1 for t in tareas if t["estado"] == "en_curso")}


def vaciar_para_pruebas():
    with _LOCK:
        _T.clear()
