"""Omitir los pendientes: un pedido «con pendientes» se da por terminado (queda «completado») sin tocar los archivos que faltaban."""
import base64
import io
import os
import time

import pytest
from openpyxl import Workbook, load_workbook

from app import engine, informe_pedido

T0 = time.time() - 40 * 86400


def hacer(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Items"
    ws.append(["Codigo", "Descripcion", "Cantidad"])
    ws.append(["DIS206AA", "x", 1])
    wb.save(path)
    os.utime(path, (T0, T0))


@pytest.fixture()
def pedidos(tmp_path, monkeypatch):
    docs = tmp_path / "docs"
    docs.mkdir()
    monkeypatch.setenv("DOCS_ROOT", str(docs))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("EXTRA_ROOTS", "")
    from app import db, services
    from app.security import hash_password
    db.init_db()
    con = db.connect()
    for e, n, rol in [("ing@x", "Luca", "Ingeniería"), ("ger@x", "Priscila", "Gerencia"), ("com@x", "Marta", "Comercial")]:
        con.execute("INSERT INTO users(email,name,role,pw_hash) VALUES(?,?,?,?)", (e, n, rol, hash_password("clave1234")))
    con.commit()
    con.close()
    for c in ("MDA100", "MDA200"):
        hacer(docs / "MODULOS" / c / f"{c}_L1V1R0_01-01-25.xlsx")
    return services, {k: services.get_user(k) for k in ("ing@x", "ger@x", "com@x")}, docs


def parcial(services, u, monkeypatch):
    """Un pedido donde MDA100 se aplica y MDA200 falla."""
    o = services.create_order(u["ing@x"], "codigo", {"from": "DIS206AA", "to": "DIS206ZZ", "rev_mode": "rev"})
    real = engine.backup_file

    def falla(root, path, bdir):
        if "MDA200" in str(path):
            raise PermissionError(13, "denegado")
        return real(root, path, bdir)

    with monkeypatch.context() as m:
        m.setattr(engine, "backup_file", falla)
        o = services.approve(u["ger@x"], o["id"], "ok")
    assert o["status"] == "parcial"
    return o


def test_omitir_pendientes_deja_el_pedido_completado_y_no_toca_nada(pedidos, monkeypatch):
    services, u, docs = pedidos
    o = parcial(services, u, monkeypatch)
    antes = sorted(str(p.relative_to(docs)) for p in docs.rglob("*.xlsx"))
    o = services.omitir_pendientes(u["ger@x"], o["id"], "esa planilla está en desuso")
    assert o["status"] == "completado"
    om = o["result"]["omitido_a_mano"]
    assert om["by"] == "ger@x" and om["con_error"] == 1 and om["omitidos"] == 0 and om["comment"] == "esa planilla está en desuso" and om["at"]
    assert len(o["result"]["failed"]) == 1 and len(o["result"]["done"]) == 1           # la lista de lo que no se pudo sigue a la vista
    assert sorted(str(p.relative_to(docs)) for p in docs.rglob("*.xlsx")) == antes     # no se cambió ningún archivo
    assert any("Omitió los pendientes" in e["text"] and "desuso" in e["text"] for e in o["events"])
    from app import db
    con = db.connect()
    a = con.execute("SELECT action, detail FROM audit WHERE action='Omitió pendientes de un pedido'").fetchone()
    con.close()
    assert a and "1 con error" in a["detail"]


def test_solo_en_pedidos_con_pendientes_y_con_permiso(pedidos, monkeypatch):
    services, u, docs = pedidos
    o = parcial(services, u, monkeypatch)
    with pytest.raises(services.PermissionDenied):
        services.omitir_pendientes(u["com@x"], o["id"])                    # quien no puede aprobar, no puede cerrar pendientes
    nuevo = services.create_order(u["ing@x"], "codigo", {"from": "DIS206AA", "to": "DIS206YY", "rev_mode": "rev"})
    with pytest.raises(ValueError, match="con pendientes"):
        services.omitir_pendientes(u["ger@x"], nuevo["id"])                # todavía espera decisión
    services.omitir_pendientes(u["ger@x"], o["id"])
    with pytest.raises(ValueError, match="con pendientes"):
        services.omitir_pendientes(u["ger@x"], o["id"])                    # ya completado: no se repite
    with pytest.raises(ValueError):
        services.reintentar(u["ger@x"], o["id"])                           # y ya no se reintenta


def test_un_pedido_que_fallo_del_todo_no_se_puede_dar_por_completado(pedidos, monkeypatch):
    services, u, docs = pedidos
    o = services.create_order(u["ing@x"], "codigo", {"from": "DIS206AA", "to": "DIS206ZZ", "rev_mode": "rev"})
    with monkeypatch.context() as m:
        m.setattr(engine, "backup_file", lambda *a, **k: (_ for _ in ()).throw(PermissionError(13, "denegado")))
        o = services.approve(u["ger@x"], o["id"], "ok")
    assert o["status"] == "falló"
    with pytest.raises(ValueError, match="con pendientes"):
        services.omitir_pendientes(u["ger@x"], o["id"])


def test_despues_de_omitir_se_puede_revertir_y_el_excel_lo_cuenta(pedidos, monkeypatch):
    services, u, docs = pedidos
    antes = {str(p): p.read_bytes() for p in docs.rglob("*.xlsx")}
    o = parcial(services, u, monkeypatch)
    o = services.omitir_pendientes(u["ger@x"], o["id"], "en desuso")
    r = informe_pedido.exportar(u["ing@x"], o["id"])
    wb = load_workbook(io.BytesIO(base64.b64decode(r["base64"])))
    res = {a.value: b.value for a, b in wb["Resumen"].iter_rows(min_row=1, max_col=2) if a.value}
    assert res["Estado actual"] == "Completado (con pendientes omitidos a mano)"
    assert res["Pendientes omitidos a mano por"] == "Priscila (ger@x)" and res["Motivo para omitirlos"] == "en desuso"
    assert res["Archivos con error que NO se cambiaron"] == 1 and res["Fecha y hora en que se omitieron"]
    hoja = wb["Cambios por archivo"]
    cab = [c.value for c in hoja[1]]
    est = {f[cab.index("Archivo original (ruta completa)")].split(os.sep)[-1][:6]: f[0] for f in (tuple(c.value for c in fila) for fila in hoja.iter_rows(min_row=2))}
    assert est == {"MDA100": "Aplicado", "MDA200": "Omitido a mano"}
    assert [c.value for c in wb["Errores y omitidos"]["A"]][1] == "Falló, omitido a mano"
    services.revert(u["ger@x"], o["id"])                                    # lo que sí se aplicó se puede deshacer igual
    assert {str(p): p.read_bytes() for p in docs.rglob("*.xlsx")} == antes


def test_ruta_de_la_api():
    from app import router
    assert ("POST", r"/api/orders/(\d+)/skip-pending") in [(m, p) for m, p, _ in router.ROUTES]
