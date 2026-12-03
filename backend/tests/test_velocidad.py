"""Velocidad de la busqueda con la unidad Z: en la red: menos consultas al servidor por archivo, planillas que no
abren que no se reintentan, y recorrido en segundo plano."""
import os
from pathlib import Path

from test_core import env  # noqa: F401
from app import engine
from app.config import settings


def test_el_recorrido_trae_la_firma_de_cada_planilla(env):
    services, u, docs, _ = env
    idx, _ = engine._walk(docs)
    assert idx.files
    for k, p in idx.files.items():
        assert idx.sigs[k] == engine._sig(p)                     # igual que preguntarle al archivo: el indice guardado sirve


def test_buscar_no_pregunta_al_servidor_archivo_por_archivo(env, monkeypatch):
    services, u, docs, _ = env
    engine.reset_cache()
    engine.search_full(docs, "DIS206AA")                         # primera vez: lee y guarda el indice
    engine.invalidate_scan()
    consultas = []
    monkeypatch.setattr(engine, "_sig", lambda p: consultas.append(p) or (_ for _ in ()).throw(AssertionError(p)))
    monkeypatch.setattr(engine, "is_locked", lambda p: (_ for _ in ()).throw(AssertionError(p)))
    real_islink = os.path.islink
    monkeypatch.setattr(engine.os.path, "islink", lambda p: consultas.append(p) or real_islink(p))
    assert engine.search_full(docs, "DIS206AA")["items"]
    assert consultas == []


def test_marca_de_bloqueo_se_detecta_sin_consultar(env):
    services, u, docs, _ = env
    engine.reset_cache()
    (docs / "MODULOS/MDA100/~$MDA100_L1V1R0_14-07-22.xlsx").write_text("x")
    (docs / "MODULOS/MDA200/.~lock.MDA200_L1V1R0_01-02-25.xlsx#").write_text("x")
    data, skipped = engine.scan(docs)
    abiertos = {s["file"] for s in skipped if s["why"] == "abierto por otra persona"}
    assert abiertos == {"MODULOS/MDA100/MDA100_L1V1R0_14-07-22.xlsx", "MODULOS/MDA200/MDA200_L1V1R0_01-02-25.xlsx"}
    assert all(engine.is_locked(docs / f) for f in abiertos)    # da lo mismo que la comprobacion de antes


def test_planilla_que_no_abre_no_se_reintenta_hasta_que_cambie(env, monkeypatch):
    services, u, docs, _ = env
    engine.reset_cache()
    roto = docs / "MODULOS/MDA600/roto_L1V1R0.xlsx"
    roto.parent.mkdir(parents=True)
    roto.write_text("no es un excel")
    intentos = []
    real = engine._read_xlsx_cells
    monkeypatch.setattr(engine, "_read_xlsx_cells", lambda p: (intentos.append(Path(p).name), real(p))[1])
    for _ in range(3):
        engine.invalidate_scan()
        _, skipped = engine.scan(docs)
        assert any(s["file"].endswith("roto_L1V1R0.xlsx") and "no se pudo abrir" in s["why"] for s in skipped)
    assert intentos.count("roto_L1V1R0.xlsx") == 1
    st = roto.stat()                                             # cambia el archivo: se vuelve a intentar
    os.utime(roto, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    engine.invalidate_scan()
    engine.scan(docs)
    assert intentos.count("roto_L1V1R0.xlsx") == 2


def test_refresco_en_segundo_plano_deja_la_busqueda_lista(env, monkeypatch):
    services, u, docs, _ = env
    monkeypatch.setenv("SCAN_TTL", "300")
    engine.reset_cache()
    assert engine.refresh_scan(docs) >= 4
    llamadas = []
    real = engine.discover
    monkeypatch.setattr(engine, "discover", lambda root: (llamadas.append(1), real(root))[1])
    assert engine.search_full(docs, "DIS206AA")["items"]
    assert not llamadas                                          # la busqueda no tuvo que recorrer


def test_refresco_que_empezo_antes_de_un_cambio_no_se_guarda(env, monkeypatch):
    services, u, docs, _ = env
    engine.reset_cache()
    real = engine.discover

    def con_cambio_en_el_medio(root):
        d = real(root)
        engine.invalidate_scan()                                 # alguien aplico un pedido mientras se recorria
        return d
    monkeypatch.setattr(engine, "discover", con_cambio_en_el_medio)
    engine.refresh_scan(docs)
    assert str(docs) not in engine._SNAP
    monkeypatch.setenv("SCAN_TTL", "300")
    engine.scan(docs, settings.scan_ttl)
    assert str(docs) not in engine._SNAP


def test_scan_ttl_con_refresco(monkeypatch):
    monkeypatch.setenv("SCAN_REFRESH", "300")
    monkeypatch.setenv("SCAN_TTL", "30")
    assert settings.scan_ttl == 600                              # al menos el doble del refresco
    monkeypatch.setenv("SCAN_TTL", "0")
    assert settings.scan_ttl == 0                                # 0 sigue siendo «recorrer siempre»
    monkeypatch.setenv("SCAN_REFRESH", "x")
    monkeypatch.setenv("SCAN_TTL", "30")
    assert settings.scan_refresh == 0 and settings.scan_ttl == 30


def test_los_avisos_reusan_el_ultimo_recorrido(env, monkeypatch):
    services, u, docs, _ = env
    engine.reset_cache()
    engine._WARN.clear()
    engine.scan(docs)
    monkeypatch.setattr(engine, "discover", lambda root: (_ for _ in ()).throw(AssertionError("no debia recorrer")))
    assert engine.system_warnings(docs, wait=True) is not None
