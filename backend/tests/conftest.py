"""Las pruebas NUNCA deben usar la configuración real (.env): si el .env tiene N8N_WEBHOOK_URL, cada pedido de prueba
mandaría un aviso (y un correo) de verdad. Antes de cada prueba se limpia todo lo que viene del entorno."""
import atexit
import os
import queue
import shutil
import tempfile

import pytest

# Red de seguridad: ANTES de que corra cualquier prueba, DATA_DIR y DOCS_ROOT ya apuntan a una carpeta temporal de toda la sesión. Así, aunque una prueba
# deshaga su aislamiento (monkeypatch.undo) o un hilo de fondo termine después de ella, NUNCA se escribe en backend/data ni en las planillas reales.
_SESION = tempfile.mkdtemp(prefix="servport_pruebas_")
atexit.register(shutil.rmtree, _SESION, ignore_errors=True)
os.environ["DATA_DIR"] = os.path.join(_SESION, "data")
os.environ["DOCS_ROOT"] = os.path.join(_SESION, "docs")

# configuración que, si está en el .env real, cambiaría el resultado de las pruebas o tocaría cosas de verdad
_LIMPIAR = ("N8N_WEBHOOK_URL", "N8N_WEBHOOK_SECRET", "N8N_DELAY", "PORTAL_URL", "SECRET_KEY", "MAGNUS_EXPORT", "MAGNUS_COL_CODIGO",
            "MAGNUS_COL_DESC", "MAGNUS_PEDIDOS", "MAGNUS_LISTADO", "MAGNUS_SQL_CONN", "MAGNUS_SQL_VISTA", "MAGNUS_API_URL", "N8N_AGENTES_URL", "GOOGLE_CREDENCIALES", "GOOGLE_ESCRIBIR", "GOOGLE_UNIDAD", "GOOGLE_INDICE", "GOOGLE_DRIVE_COMPLETO", "N8N_AGENTES_SECRET", "MAGNUS_API_TOKEN", "MAGNUS_API_ESCRIBIR", "MAGNUS_ESTADOS",
            "MAGNUS_COMPROBANTES", "MAGNUS_IGNORAR", "MAGNUS_GRUPO", "MAGNUS_LINEAS_TIPO", "MAGNUS_DESDE", "MAGNUS_LINEAS_IGNORAR", "MAGNUS_REFRESH", "READ_ONLY", "IGNORE_LOCKS", "PERMITIR_PERDIDA_XLSX", "LINK_MAP", "EXTRA_ROOTS", "EXCLUDE_DIRS",
            "EXPORTAR_LISTAS", "SCAN_TTL", "SCAN_REFRESH", "SCAN_STALE", "PEDIDO_HILOS", "APROBAR_SEGUNDO_PLANO", "LOGIN_MAX_FAILS", "LOGIN_LOCK_MINUTES", "SOFFICE_PATH", "TOKEN_HOURS",
            "FACTURAS_ROOT", "FACT_HILOS", "FACT_SEGUNDO_PLANO", "TESSERACT_PATH")


@pytest.fixture(autouse=True)
def entorno_aislado(monkeypatch, tmp_path_factory):
    for k in _LIMPIAR:
        monkeypatch.delenv(k, raising=False)
    # las pruebas esperan resultados al momento: «usar lo último que se sabe» y «aprobar en segundo plano» se prueban aparte, activándolos a propósito
    monkeypatch.setenv("SCAN_STALE", "0")
    monkeypatch.setenv("APROBAR_SEGUNDO_PLANO", "0")
    # carpetas por defecto en un lugar temporal: ninguna prueba puede tocar los datos ni las planillas reales
    base = tmp_path_factory.mktemp("aislado")
    monkeypatch.setenv("DATA_DIR", str(base / "data"))
    monkeypatch.setenv("DOCS_ROOT", str(base / "docs"))
    yield
    import threading                              # un análisis que quedó en un hilo de fondo tiene que terminar ANTES de deshacer el aislamiento de DATA_DIR
    for h in threading.enumerate():                # (si no, guardaría su resultado en la carpeta data REAL del portal)
        if h.name == "limpieza-analisis":
            h.join(15)
    # si una prueba hizo monkeypatch.undo() (o borró DATA_DIR), lo que siga escribiría en los datos REALES del portal: que falle a la vista
    if not os.environ.get("DATA_DIR"):
        pytest.fail("La prueba dejó sin aislar DATA_DIR (¿usó monkeypatch.undo()?): escribiría en los datos reales. Usá «with monkeypatch.context() as m:».", pytrace=False)
    from app import events
    while True:                                   # avisos que hayan quedado en cola no deben salir después de la prueba
        try:
            events._Q.get_nowait()
        except queue.Empty:
            break


@pytest.fixture(autouse=True)
def google_sin_esperas(monkeypatch):
    """El portal espacia las consultas a Google Sheets (límite por minuto de Google) y espera antes de reintentar: en las pruebas, sin esperas reales."""
    from app import google_drive
    monkeypatch.setattr(google_drive, "_dormir", lambda s: None)
