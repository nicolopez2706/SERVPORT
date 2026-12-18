"""Servidor del portal. Desde la carpeta backend:   uvicorn app.main:app --reload
Abre http://localhost:8000  (la pantalla del portal). Toda la logica esta en router.py y services.py."""
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from . import engine, progreso, services
from .cabeceras import CabecerasSeguras
from .config import settings
from .db import init_db
from .router import dispatch

STATIC = Path(__file__).resolve().parent / "static"


def _calentar():
    """Al arrancar, lee el indice y recorre las carpetas en segundo plano: asi la primera busqueda ya es rapida."""
    import time
    t0 = time.monotonic()
    try:
        if settings.docs_root.exists():
            progreso.iniciar("indice", "Preparando el índice de planillas", etapa="Leyendo las carpetas de documentos")
            engine.system_warnings(settings.docs_root, wait=False)
            data, _ = engine.scan(settings.docs_root, settings.scan_ttl or 30)
            print(f"[portal] indice listo: {len(data)} planillas en {time.monotonic() - t0:.1f}s", flush=True)
            progreso.terminar("indice", f"{len(data)} planillas")
    except Exception as e:
        print(f"[portal] no se pudo preparar el indice: {e!r}", flush=True)
        progreso.fallar("indice", f"{type(e).__name__}")
    cada = settings.scan_refresh
    if not cada:
        return
    print(f"[portal] actualizacion en segundo plano: cada {cada}s", flush=True)
    while True:                                          # mantiene el recorrido al dia: las busquedas no esperan
        time.sleep(cada)
        t1 = time.monotonic()
        try:
            if settings.docs_root.exists():
                n = engine.refresh_scan(settings.docs_root)
                print(f"[portal] indice actualizado en segundo plano: {n} planillas en {time.monotonic() - t1:.1f}s", flush=True)
        except Exception as e:
            print(f"[portal] no se pudo actualizar el indice en segundo plano: {e!r}", flush=True)


def _leer_magnus_programado():
    """MAGNUS_REFRESH=minutos: el portal lee los pedidos de Magnus solo (siempre en solo lectura). Un fallo se anota y se reintenta
    en el próximo turno: nunca frena el portal."""
    cada = settings.magnus_refresh
    if not cada:
        return
    from . import cronos_equipos
    sistema = {"email": "Portal (automático)", "name": "Portal (automático)", "role": "Sistemas"}
    print(f"[portal] lectura de pedidos de Magnus en segundo plano: cada {cada} min", flush=True)
    while True:
        time.sleep(cada * 60)
        try:
            r = cronos_equipos.sincronizar(sistema)
            if r["proyectos_nuevos"] or r["equipos_nuevos"] or r["proyectos_actualizados"]:
                print(f"[portal] Magnus: {r['proyectos_nuevos']} proyecto(s) nuevo(s), {r['equipos_nuevos']} equipo(s), "
                      f"{r['proyectos_actualizados']} actualizado(s)", flush=True)
        except Exception as e:
            print(f"[portal] no se pudieron leer los pedidos de Magnus: {e}", flush=True)


@asynccontextmanager
async def lifespan(app):
    init_db()
    settings.secret_key                                  # la crea ahora si hace falta (y no en el primer ingreso)
    if settings.secret_key_origin == "archivo":
        print(f"[portal] SECRET_KEY no esta en .env: se usa la clave propia guardada en {settings.data_dir / 'secret.key'}", flush=True)
    try:
        for oid in services.recover_interrupted():
            print(f"[portal] el pedido #{oid} había quedado a medias y se recuperó", flush=True)
    except Exception as e:
        print(f"[portal] no se pudo revisar pedidos interrumpidos: {e!r}", flush=True)
    try:
        from . import cronos_fijas
        n = cronos_fijas.generar_meses()
        if n:
            print(f"[portal] tareas del mes listas en {n} grupo(s)", flush=True)
    except Exception as e:
        print(f"[portal] no se pudieron armar las tareas del mes: {e!r}", flush=True)
    threading.Thread(target=_calentar, daemon=True, name="calentar-indice").start()
    threading.Thread(target=_leer_magnus_programado, daemon=True, name="leer-magnus").start()
    yield


app = FastAPI(title="SERVPORT", version="0.3", lifespan=lifespan)
app.add_middleware(CabecerasSeguras)


@app.api_route("/api/{rest:path}", methods=["GET", "POST", "PATCH", "DELETE"])
async def api(rest: str, request: Request):
    body = {}
    if request.method in ("POST", "PATCH"):
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):                   # un cuerpo que no es un objeto JSON se ignora (no debe romper nada)
            body = {}
    auth = request.headers.get("authorization", "")
    token = auth[7:] if auth.lower().startswith("bearer ") else None
    # En un hilo aparte: si un pedido tarda (recorrer carpetas, LibreOffice), el resto del portal sigue respondiendo.
    t0 = time.monotonic()
    status, data = await run_in_threadpool(dispatch, request.method, "/api/" + rest, dict(request.query_params), body, token)
    if time.monotonic() - t0 > 2:
        print(f"[portal] pedido lento: {request.method} /api/{rest} tardo {time.monotonic() - t0:.1f}s", flush=True)
    return JSONResponse(data, status_code=status)


def _pantalla(request: Request, f: Path):
    """Pantalla html: el navegador la revalida en cada visita; si no cambió, el portal responde 304 (sin cuerpo) y no se baja nada.
    Así, tras actualizar el portal nadie se queda con la pantalla vieja (que podía pedir archivos que ya no existen, como la cara anterior de Lexa)."""
    st = f.stat()
    etag = '"%x-%x"' % (st.st_mtime_ns, st.st_size)
    cab = {"Cache-Control": "no-cache", "ETag": etag}
    previos = [(v.strip()[2:] if v.strip().startswith("W/") else v.strip()) for v in request.headers.get("if-none-match", "").split(",")]
    if etag in previos:
        return Response(status_code=304, headers=cab)
    return FileResponse(f, headers=cab)


@app.get("/")
def index(request: Request):
    return _pantalla(request, STATIC / "index.html")


@app.get("/reloj")
def reloj(request: Request):
    """Reloj de escritorio de Cronos (pantalla chica, estilo display): la abre el programa de escritorio o cualquier navegador."""
    return _pantalla(request, STATIC / "reloj.html")


@app.get("/static/{name}")
def static_file(name: str, request: Request):
    f = STATIC / Path(name).name
    if not f.is_file():                                                  # también cubre «.» y «..» (carpetas): antes daban error 500
        return JSONResponse({"detail": "No existe."}, status_code=404)
    if f.suffix == ".html":
        return _pantalla(request, f)
    if f.suffix == ".webp":
        return FileResponse(f, media_type="image/webp")                 # no depender de la tabla de tipos de Windows
    return FileResponse(f)
