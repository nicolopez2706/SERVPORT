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


def test_marca_de_bloqueo_se_detecta_sin_consultar(env, monkeypatch):
    services, u, docs, _ = env
    engine.reset_cache()
    monkeypatch.setattr(engine, "_tomado_ahora", lambda p: True)          # Excel lo tiene abierto de verdad (en Windows una marca sola ya no alcanza)
    (docs / "MODULOS/MDA100/~$MDA100_L1V1R0_14-07-22.xlsx").write_text("x")
    (docs / "MODULOS/MDA200/.~lock.MDA200_L1V1R0_01-02-25.xlsx#").write_text("x")
    data, skipped = engine.scan(docs)
    _, _, d = engine._scan_snap(docs)
    esperado = {"MODULOS/MDA100/MDA100_L1V1R0_14-07-22.xlsx", "MODULOS/MDA200/MDA200_L1V1R0_01-02-25.xlsx"}
    assert set(d["bloqueados"]) == {engine._nk(docs / f) for f in esperado}
    assert all(engine.is_locked(docs / f) for f in esperado)    # da lo mismo que la comprobacion de antes
    # abiertas se leen igual: la búsqueda las encuentra y no cuentan como «no se pudieron leer»
    assert {engine.to_rel(docs, p) for p in data} >= esperado and not [s for s in skipped if s["why"].startswith("abierto")]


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


def test_mandar_y_aprobar_un_pedido_no_recorre_todo_el_servidor(env, monkeypatch):
    """Ver qué se va a cambiar y mandar el pedido usan el recorrido reciente; al aprobar se releen solo las carpetas
    del pedido (los archivos de esas carpetas se revisan en el momento)."""
    services, u, docs, _ = env
    monkeypatch.setenv("SCAN_TTL", "300")
    engine.reset_cache()
    engine.scan(docs, settings.scan_ttl)                         # recorrido reciente (lo deja el segundo plano)
    llamadas = []
    real = engine.discover
    monkeypatch.setattr(engine, "discover", lambda root: (llamadas.append(1), real(root))[1])
    pv = services.preview(u["ing@x"], {"from": "DIS206AA", "to": "DIS206BA", "rev_mode": "rev"})
    o = services.create_order(u["ing@x"], "codigo", {"from": "DIS206AA", "to": "DIS206BA", "rev_mode": "rev"})
    assert pv["sim"]["total_cells"] == o["summary"]["cells"] == 4
    assert not llamadas
    r = services.approve(u["ger@x"], o["id"])
    assert not llamadas
    assert r["result"]["changes"] == 4 and r["status"] == "parcial"   # el .ods ilegible de otra carpeta sigue avisando
    assert engine.search_full(docs, "DIS206BA")["items"]       # despues del cambio se ve enseguida
    assert not engine.search_full(docs, "DIS206AA")["items"]


def test_al_aprobar_se_ve_un_cambio_hecho_a_mano_despues_del_pedido(env, monkeypatch):
    from openpyxl import load_workbook
    services, u, docs, _ = env
    monkeypatch.setenv("SCAN_TTL", "300")
    engine.reset_cache()
    o = services.create_order(u["ing@x"], "codigo", {"from": "DIS206AA", "to": "DIS206BA", "rev_mode": "rev"})
    f = docs / "MODULOS/MDA100/MDA100_L1V1R0_14-07-22.xlsx"     # alguien agrega otra fila a mano
    wb = load_workbook(f); wb.active.append(["DIS206AA", "otra", 1]); wb.save(f)
    st = f.stat(); os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    r = services.approve(u["ger@x"], o["id"])
    assert r["result"]["changes"] == 5
