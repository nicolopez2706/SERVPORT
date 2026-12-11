"""Pase de verde a azul con autorización humana: regla de colores, propuestas, autorización y avisos. Datos inventados."""
import json

import openpyxl
import pytest
from openpyxl.styles import PatternFill

from test_core import env  # noqa: F401
from test_cronos_equipos import fila, vista
from app import events, pase_azul as PZ
from app.db import connect
from app.permissions import PermissionDenied

P = "Productos_Catalogo"


def _ldm(path, colores):
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Listado de Materiales"
    ws.append(["Item", "Referencia", "Detalle", "Código Magnus", "Fabricante", "Proveedor", "Cantidad"])
    for i, c in enumerate(colores, 1):
        ws.append([i, f"R{i}", f"Insumo {i}", f"COD{i:04d}", "F", "P", 1])
        if c:
            for celda in ws[ws.max_row]:
                celda.fill = PatternFill("solid", fgColor=c)
    wb.save(path)


BLANCO, AMAR, NARA = None, "FFFFFF00", "FFFFC000"


@pytest.fixture()
def pz(env, tmp_path, monkeypatch):
    services, u, docs, data = env
    from app import db
    from app.security import hash_password
    con = db.connect()
    con.execute("INSERT INTO users(email,name,role,pw_hash) VALUES(?,?,?,?)", ("n8n@x", "n8n", "Automatización", hash_password("clave1234")))
    con.commit(); con.close()
    u["n8n@x"] = services.get_user("n8n@x")
    _ldm(docs / "RD" / P / "RDT4X1MA" / "RDT4X1MA_L1V1R0_x.xlsx", [BLANCO, "FFFFFFFF"])                 # todo blanco
    _ldm(docs / "BB" / P / "BBXYZ100_55_AA" / "02 - Listado de Materiales" / "BBXYZ100_55_AA_L1V1R0_x.xlsx", [BLANCO, AMAR])   # amarillo
    _ldm(docs / "TR" / P / "TMS0K3009AA" / "TMS0K3009AA_L1V1R0_x.xlsx", [BLANCO, NARA, AMAR])             # naranja
    (docs / "EH" / P / "EH999_01AA").mkdir(parents=True)
    (docs / "EH" / P / "EH999_01AA" / "LDM-EH999_01AA.gsheet").write_text('{"doc_id":"1AbCdEfGhIjKlMnOpQrStUv"}')
    filas = [
        fila(7001, 42, "ACME SA", "Confirmado", "2027-02-01", 1, "RDT4X1MA", "Rectificador", 2),
        fila(7001, 42, "ACME SA", "Confirmado", "2027-02-01", 2, "BBXYZ100_55_AA", "Banco", 1),
        fila(7001, 42, "ACME SA", "Confirmado", "2027-02-01", 3, "SERV.TEC", "Servicio técnico", 1),
        fila(7002, 41, "TRAFOS SRL", "Confirmado", "2027-01-10", 1, "TMS0K3009AA", "Trafo", 3),
        fila(7003, 42, "BLANCO SA", "Confirmado", "2027-01-10", 1, "RDT4X1MA", "", 1),
        fila(7004, 42, "SIN CARPETA SA", "Confirmado", "2027-01-10", 1, "ZZZ9Z9ZZ", "", 1),
        fila(7005, 42, "GOOGLE SA", "Confirmado", "2027-01-10", 1, "EH999_01AA", "", 1),
        fila(7006, 42, "ROJO SA", "No autorizado", "2027-01-10", 1, "RDT4X1MA", "", 1),           # no está en verde
    ]
    arch = vista(tmp_path / "Vista Pedidos.xlsx", filas)
    monkeypatch.setenv("MAGNUS_PEDIDOS", str(arch))
    return u, docs, arch, filas


def _por_interno():
    con = connect()
    try:
        return {r["interno"]: r for r in con.execute("SELECT * FROM pase_azul WHERE estado!='reemplazado' ORDER BY id")}
    finally:
        con.close()


def test_regla_de_colores_por_pedido(pz):
    u, *_ = pz
    r = PZ.evaluar(u["ing@x"])
    assert len(r["nuevas"]) == 5 and r["en_verde"] == 5
    d = _por_interno()
    assert (d[7001]["pase"], d[7001]["estado"]) == ("pasa_con_tarea", "pendiente")        # blanco + amarillo
    assert (d[7002]["pase"], d[7002]["estado"]) == ("bloquea", "bloqueado")                # hay naranja
    assert (d[7003]["pase"], d[7003]["estado"]) == ("pasa", "pendiente")                   # todo blanco
    assert (d[7004]["pase"], d[7004]["estado"]) == ("bloquea", "bloqueado")                # sin carpeta
    assert (d[7005]["pase"], d[7005]["estado"]) == ("revisar", "revisar")                  # Google Sheets
    assert 7006 not in d                                                                     # no estaba en verde
    prop = json.loads(d[7001]["propuesta"])
    assert [e["codigo"] for e in prop["equipos"]] == ["RDT4X1MA", "BBXYZ100_55_AA"] and prop["ignorados"] == ["SERV.TEC"]
    assert prop["tareas_abastecimiento"][0]["para"] == "Abastecimiento" and prop["tareas_abastecimiento"][0]["plazo_dias"] == 7


def test_simular_no_guarda_y_repetir_no_duplica(pz):
    u, *_ = pz
    s = PZ.evaluar(u["ing@x"], simular=True)
    assert len(s["nuevas"]) == 5 and not _por_interno()
    PZ.evaluar(u["ing@x"])
    r = PZ.evaluar(u["ing@x"])
    assert r["sin_cambios"] == 5 and not r["nuevas"] and len(_por_interno()) == 5


def test_permisos(pz):
    u, *_ = pz
    with pytest.raises(PermissionDenied):
        PZ.evaluar(u["ab@x"])                                    # Abastecimiento mira, no evalúa
    PZ.evaluar(u["n8n@x"])                                       # el usuario de servicio sí evalúa (n8n)
    pid = _por_interno()[7003]["id"]
    with pytest.raises(PermissionDenied):
        PZ.autorizar(u["n8n@x"], pid)                            # pero NUNCA autoriza
    with pytest.raises(PermissionDenied):
        PZ.autorizar(u["ab@x"], pid)
    assert PZ.listar(u["ab@x"])["propuestas"]
    assert PZ.listar(u["ab@x"])["escribe_magnus"] is False


def test_autorizar_y_rechazar(pz):
    u, *_ = pz
    PZ.evaluar(u["ing@x"])
    d = _por_interno()
    r = PZ.autorizar(u["ing@x"], d[7003]["id"], "ok Luca")
    assert r["estado"] == "autorizado" and r["decidido_por"] == "ing@x" and r["nota"] == "ok Luca"
    with pytest.raises(ValueError):
        PZ.autorizar(u["ing@x"], d[7003]["id"])                  # ya autorizada
    with pytest.raises(ValueError):
        PZ.autorizar(u["ing@x"], d[7002]["id"])                  # bloqueada: no se puede autorizar
    with pytest.raises(ValueError):
        PZ.rechazar(u["ing@x"], d[7001]["id"], "")               # el motivo es obligatorio
    assert PZ.rechazar(u["ger@x"], d[7001]["id"], "falta el esquema")["estado"] == "rechazado"
    assert PZ.evaluar(u["ing@x"])["sin_cambios"] == 5            # rechazada y sin cambios: no se vuelve a pedir


def test_no_autoriza_si_la_documentacion_cambio(pz):
    u, docs, *_ = pz
    PZ.evaluar(u["ing@x"])
    pid = _por_interno()[7003]["id"]
    _ldm(docs / "RD" / P / "RDT4X1MA" / "RDT4X1MA_L1V1R0_x.xlsx", [BLANCO, NARA])        # alguien pintó una fila de naranja
    with pytest.raises(ValueError, match="cambiaron"):
        PZ.autorizar(u["ing@x"], pid)
    assert _por_interno()[7003]["estado"] == "pendiente"
    PZ.evaluar(u["ing@x"])                                                                  # se arma una propuesta nueva (bloqueada)
    assert _por_interno()[7003]["estado"] == "bloqueado"


def test_pedido_que_deja_de_estar_en_verde(pz, tmp_path, monkeypatch):
    u, docs, arch, filas = pz
    PZ.evaluar(u["ing@x"])
    PZ.autorizar(u["ing@x"], _por_interno()[7003]["id"])
    pasados = [f for f in filas if f[0] not in (7003, 7001)]                                # Magnus los pasó a azul
    (tmp_path / "otra").mkdir()
    monkeypatch.setenv("MAGNUS_PEDIDOS", str(vista(tmp_path / "otra" / "Vista Pedidos.xlsx", pasados)))
    r = PZ.evaluar(u["ing@x"])
    d = _por_interno()
    assert d[7003]["estado"] == "aplicada" and d[7001]["estado"] == "cerrada" and r["aplicadas"] == 1 and r["cerradas"] == 1


def test_avisos_a_n8n_con_el_detalle(pz):
    u, *_ = pz
    assert events.KINDS["Propuso pase a azul"] == "pase_azul_pendiente" and events.KINDS["Autorizó pase a azul"] == "pase_azul_autorizado"
    PZ.evaluar(u["ing@x"])
    d = _por_interno()
    s = events._pase_summary(f"pase#{d[7002]['id']}")
    assert s["pase"] == "bloquea" and s["url"].endswith(f"/#/pase-azul/{d[7002]['id']}")
    assert s["equipos"][0]["naranja"] == 1 and s["equipos"][0]["detalle_naranja"]
    s1 = events._pase_summary(f"pase#{d[7001]['id']}")
    assert s1["tareas_abastecimiento"] and "Magnus" not in json.dumps(s1["equipos"][0].get("motivo", ""))
    con = connect()
    try:
        acciones = {r["action"] for r in con.execute("SELECT action FROM audit")}
    finally:
        con.close()
    assert {"Propuso pase a azul", "Pase a azul bloqueado", "Pase a azul requiere revisión"} <= acciones
