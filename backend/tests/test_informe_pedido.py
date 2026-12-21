"""Exportar el detalle de un pedido a Excel: quién pidió, quién autorizó/rechazó, fechas, cambios por archivo con rutas completas,
errores, accesos directos e historial. Solo lee: no toca pedidos ni planillas."""
import base64
import io
import os
import time

import pytest
from openpyxl import Workbook, load_workbook

from app import engine, informe_pedido

T0 = time.time() - 40 * 86400


def hacer(path, filas):
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Items"
    ws.append(["Codigo", "Descripcion", "Cantidad"])
    for r in filas:
        ws.append(r)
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
    for e, n, rol in [("ing@x", "Luca", "Ingeniería"), ("ger@x", "Priscila", "Gerencia")]:
        con.execute("INSERT INTO users(email,name,role,pw_hash) VALUES(?,?,?,?)", (e, n, rol, hash_password("clave1234")))
    con.commit()
    con.close()
    for c in ("MDA100", "MDA200"):
        hacer(docs / "MODULOS" / c / f"{c}_L1V1R0_01-01-25.xlsx", [["DIS206AA", "x", 1]])
    return services, {k: services.get_user(k) for k in ("ing@x", "ger@x")}, docs


def libro(r):
    return load_workbook(io.BytesIO(base64.b64decode(r["base64"])))


def kv(ws):
    """La hoja Resumen como diccionario etiqueta -> valor."""
    return {a.value: b.value for a, b in ws.iter_rows(min_row=1, max_col=2) if a.value}


def tabla(ws):
    cab = [c.value for c in ws[1]]
    return [dict(zip(cab, [c.value for c in fila])) for fila in ws.iter_rows(min_row=2)]


def test_pedido_aprobado_detalla_quien_cuando_y_rutas(pedidos):
    services, u, docs = pedidos
    o = services.create_order(u["ing@x"], "codigo", {"from": "DIS206AA", "to": "DIS206ZZ", "rev_mode": "rev", "reason": "cambio de norma"})
    o = services.approve(u["ger@x"], o["id"], "ok, adelante")
    assert o["status"] == "completado"
    r = informe_pedido.exportar(u["ing@x"], o["id"])
    assert r["name"] == f"Pedido_{o['id']}_DIS206AA_a_DIS206ZZ.xlsx"
    wb = libro(r)
    assert wb.sheetnames[:2] == ["Resumen", "Cambios por archivo"] and "Historial" in wb.sheetnames
    res = kv(wb["Resumen"])
    assert res["Lo pidió"] == "Luca (ing@x)" and res["Área de quien lo pidió"] == "Ingeniería"
    assert res["Lo autorizó (aprobó)"] == "Priscila (ger@x)" and res["Comentario al aprobar"] == "ok, adelante"
    assert res["Fecha y hora del pedido"] and res["Fecha y hora de la autorización"] and res["Terminó de aplicarse"]
    assert res["Estado actual"] == "Completado" and res["Motivo del pedido"] == "cambio de norma"
    assert res["Archivos modificados"] == 2 and res["Celdas cambiadas"] == 2 and res["Archivos con error"] == 0
    filas = tabla(wb["Cambios por archivo"])
    assert len(filas) == 2 and {f["Qué pasó"] for f in filas} == {"Aplicado"}
    f = next(x for x in filas if "MDA100" in x["Archivo original (ruta completa)"])
    # rutas COMPLETAS (empiezan en la carpeta de documentos) del original, del resultante, del obsoleto y del respaldo
    assert f["Archivo original (ruta completa)"].startswith(str(docs))
    assert f["Archivo resultante (ruta completa)"].startswith(str(docs)) and "R1" in f["Archivo resultante (ruta completa)"]
    assert "OBSOLETO" in f["Revisión anterior movida a (OBSOLETO)"] and "pedido_" in f["Respaldo guardado en"]
    assert f["Celdas"] == 1 and f["Carpeta (ruta)"] == str(docs / "MODULOS" / "MDA100")
    celdas = tabla(wb["Celdas"])
    assert {c["Celda"] for c in celdas} == {"A2"} and celdas[0]["Cambio"] == "DIS206AA → DIS206ZZ" and celdas[0]["Hoja"] == "Items"
    hist = tabla(wb["Historial"])
    assert [h["Quién"] for h in hist][:2] == ["Luca (ing@x)", "Priscila (ger@x)"] and any("Aprobó" in h["Qué pasó"] for h in hist)


def test_pedido_rechazado_dice_quien_y_por_que_y_que_no_se_toco(pedidos):
    services, u, docs = pedidos
    antes = {str(p): p.read_bytes() for p in docs.rglob("*.xlsx")}
    o = services.create_order(u["ing@x"], "codigo", {"from": "DIS206AA", "to": "DIS206ZZ", "rev_mode": "rev"})
    services.reject(u["ger@x"], o["id"], "falta el visto bueno de Calidad")
    r = informe_pedido.exportar(u["ger@x"], o["id"])
    wb = libro(r)
    res = kv(wb["Resumen"])
    assert res["Estado actual"] == "Rechazado" and res["Lo rechazó"] == "Priscila (ger@x)"
    assert res["Motivo del rechazo"] == "falta el visto bueno de Calidad" and res["Fecha y hora del rechazo"]
    assert "Lo autorizó (aprobó)" not in res and res["Resultado"] == "No se tocó ningún archivo."
    filas = tabla(wb["Cambios por archivo"])
    assert len(filas) == 2 and {f["Qué pasó"] for f in filas} == {"No se aplicó"}      # igual se lista lo que se iba a cambiar, con sus rutas
    assert all(f["Archivo original (ruta completa)"].startswith(str(docs)) for f in filas)
    assert {str(p): p.read_bytes() for p in docs.rglob("*.xlsx")} == antes             # exportar no modifica nada


def test_carpeta_sacada_al_aprobar_y_errores_con_motivo(pedidos, monkeypatch):
    services, u, docs = pedidos
    o = services.create_order(u["ing@x"], "codigo", {"from": "DIS206AA", "to": "DIS206ZZ", "rev_mode": "rev"})
    real = engine.backup_file

    def falla(root, path, bdir):
        if "MDA200" in str(path):
            raise PermissionError(13, "denegado")
        return real(root, path, bdir)

    with monkeypatch.context() as m:
        m.setattr(engine, "backup_file", falla)
        o = services.approve(u["ger@x"], o["id"], "", folders=["MODULOS/MDA100", "MODULOS/MDA200"])
    assert o["status"] == "parcial"
    wb = libro(informe_pedido.exportar(u["ing@x"], o["id"]))
    est = {f["Archivo original (ruta completa)"].split(os.sep)[-1][:6]: f["Qué pasó"] for f in tabla(wb["Cambios por archivo"])}
    assert est == {"MDA100": "Aplicado", "MDA200": "Falló"}
    err = tabla(wb["Errores y omitidos"])
    assert len(err) == 1 and err[0]["Qué pasó"] == "Falló" and "MDA200" in err[0]["Archivo (ruta completa)"]
    assert err[0]["Motivo"] and err[0]["Detalle técnico"].startswith("PermissionError")
    assert kv(wb["Resumen"])["Archivos con error"] == 1


def test_carpetas_sacadas_se_marcan(pedidos):
    services, u, docs = pedidos
    o = services.create_order(u["ing@x"], "codigo", {"from": "DIS206AA", "to": "DIS206ZZ", "rev_mode": "rev"})
    o = services.approve(u["ger@x"], o["id"], "", folders=["MODULOS/MDA100"])
    wb = libro(informe_pedido.exportar(u["ing@x"], o["id"]))
    est = {f["Archivo original (ruta completa)"].split(os.sep)[-1][:6]: f["Qué pasó"] for f in tabla(wb["Cambios por archivo"])}
    assert est == {"MDA100": "Aplicado", "MDA200": "Sacada al aprobar"}
    assert "1 de 2" in kv(wb["Resumen"])["Carpetas que se aplicaron"]


def test_reemplazos_en_catalogo_y_en_planillas_y_revertido(pedidos):
    services, u, docs = pedidos
    o = services.create_order(u["ing@x"], "reemplazos", {"code": "DIS206AA", "alts": "DIS206BA", "planillas": True, "reason": "sugeridos"})
    o = services.approve(u["ger@x"], o["id"])
    wb = libro(informe_pedido.exportar(u["ing@x"], o["id"]))
    res = kv(wb["Resumen"])
    assert res["Tipo"] == "Reemplazos posibles" and res["Reemplazos posibles"] == "DIS206BA"
    f = tabla(wb["Cambios por archivo"])[0]
    assert f["Archivo resultante (ruta completa)"] == "(el mismo archivo)" and f["Revisión anterior movida a (OBSOLETO)"] in (None, "")
    services.revert(u["ger@x"], o["id"])
    res2 = kv(libro(informe_pedido.exportar(u["ing@x"], o["id"]))["Resumen"])
    assert res2["Estado actual"] == "Revertido" and res2["Lo revirtió"] == "Priscila (ger@x)"
    # solo catálogo: sin planillas
    o2 = services.create_order(u["ing@x"], "reemplazos", {"code": "DIS206AA", "alts": "DIS206CA"})
    o2 = services.approve(u["ger@x"], o2["id"])
    wb2 = libro(informe_pedido.exportar(u["ing@x"], o2["id"]))
    assert kv(wb2["Resumen"])["Reemplazos agregados al catálogo"] == "DIS206CA" and tabla(wb2["Cambios por archivo"]) == []


def test_pendiente_se_exporta_y_ejecutando_no(pedidos):
    services, u, docs = pedidos
    o = services.create_order(u["ing@x"], "codigo", {"from": "DIS206AA", "to": "DIS206ZZ", "rev_mode": "rev"})
    res = kv(libro(informe_pedido.exportar(u["ing@x"], o["id"]))["Resumen"])
    assert res["Estado actual"] == "Espera aprobación" and res["Decisión"] == "Todavía no se decidió"
    from app import db
    con = db.connect()
    con.execute("UPDATE orders SET status='ejecutando' WHERE id=?", (o["id"],))
    con.commit()
    con.close()
    with pytest.raises(ValueError, match="se está aplicando"):
        informe_pedido.exportar(u["ing@x"], o["id"])


def test_el_informe_no_trae_claves(pedidos):
    services, u, docs = pedidos
    o = services.create_order(u["ing@x"], "codigo", {"from": "DIS206AA", "to": "DIS206ZZ", "rev_mode": "rev"})
    services.reject(u["ger@x"], o["id"], "no")
    r = informe_pedido.exportar(u["ing@x"], o["id"])
    wb = libro(r)
    todo = " ".join(str(c.value) for ws in wb for fila in ws.iter_rows() for c in fila if c.value is not None)
    assert "pbkdf2" not in todo and "clave1234" not in todo and "pw_hash" not in todo


def test_ruta_de_la_api_y_permiso(pedidos):
    services, u, docs = pedidos
    from app import router
    o = services.create_order(u["ing@x"], "codigo", {"from": "DIS206AA", "to": "DIS206ZZ", "rev_mode": "rev"})
    services.reject(u["ger@x"], o["id"], "no")
    rutas = [(m, p) for m, p, _ in router.ROUTES]
    assert ("GET", r"/api/orders/(\d+)/export") in rutas
    # el nombre del archivo no lleva caracteres raros
    assert informe_pedido._nombre_archivo({"id": 7, "type": "codigo", "params": {"from": "A/B", "to": "C D"}}) == "Pedido_7_A_B_a_C_D.xlsx"
