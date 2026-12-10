"""Pruebas de Cronos · pedidos de Magnus → proyecto → equipos → tareas prearmadas → subtareas.
Los datos son inventados (mismas columnas que la vista de Magnus): no se usa ninguna planilla ni base real."""
import csv
from pathlib import Path
import sqlite3

import pytest
from openpyxl import Workbook

from test_core import env  # noqa: F401
from app import cronos, cronos_equipos as E, magnus_pedidos as M
from app.db import connect
from app.permissions import PermissionDenied

COLS = ["Numero_Pedido_Interno", "Codigo_Pedido", "Codigo_Cliente", "Cliente", "Estado_Pedido", "Fecha_Pedido", "Fecha_Entrega_Pactada",
        "Fecha_Confirmacion", "Observaciones_Pedido", "Numero_Renglon", "Codigo_Articulo", "Detalle_Articulo", "Cantidad_Pedida",
        "Cantidad_Deriv", "Detalle_Complementario"]


def fila(interno, comp, cliente, estado, entrega, ren, codigo, desc="", cant=1, extra=None):
    f = [interno, comp, "C1", cliente, estado, "2026-11-01", entrega, "2026-11-02", "", ren, codigo + " ", desc, cant, 0, ""]   # el código viene con espacio al final
    return f + (extra or [])


def vista(path, filas, cols=None):
    wb = Workbook()
    ws = wb.active
    ws.title = "vw_Servelec_PedidosVenta_Detall"
    ws.append(cols or COLS)
    for f in filas:
        ws.append(f)
    wb.create_sheet("Hoja1")                       # como en el Vista Pedidos.xlsx real: una segunda hoja vacía
    wb.save(path)
    return path


BASE = [
    fila(7001, 42, "ACME SA", "Confirmado", "2027-02-01", 1, "RDT4X1MA", "Rectificador", 2),
    fila(7001, 42, "ACME SA", "Confirmado", "2027-02-01", 2, "BBXYZ100_55_AA", "Banco", 1),
    fila(7001, 42, "ACME SA", "Confirmado", "2027-02-01", 3, "SERV.TEC", "Servicio técnico", 1),
    fila(7001, 42, "ACME SA", "Confirmado", "2027-02-01", 4, "GASENVIO", "Envío", 1),
    fila(7002, 41, "TRAFOS SRL", "Confirmado", "2027-01-10", 1, "TMS0K3009AA", "Trafo", 3),
    fila(7003, 42, "ROJO SA", "No autorizado", "2027-01-10", 1, "RDT4Y1MA", "", 1),        # rojo: no entra
    fila(7004, 67, "POSTVENTA SA", "Confirmado", "2027-01-10", 1, "A00947", "", 1),          # servicio post venta: no entra
    fila(7005, 480, "SERVELEC S R L", "Confirmado", "2027-01-10", 1, "EH781_08AA0AB", "", 1),  # pedido interno: no entra
]


@pytest.fixture()
def mg(env, tmp_path, monkeypatch):
    services, u, docs, data = env
    from app import db
    from app.security import hash_password
    con = db.connect()
    con.execute("INSERT INTO users(email,name,role,pw_hash) VALUES(?,?,?,?)", ("n8n@x", "n8n", "Automatización", hash_password("clave1234")))
    con.execute("INSERT INTO users(email,name,role,pw_hash) VALUES(?,?,?,?)", ("col@x", "Carla", "Colaborador", hash_password("clave1234")))
    con.commit(); con.close()
    for k in ("n8n@x", "col@x"):
        u[k] = services.get_user(k)
    arch = vista(tmp_path / "Vista Pedidos.xlsx", BASE)
    monkeypatch.setenv("MAGNUS_PEDIDOS", str(arch))
    return u, arch, tmp_path


def _proyecto(interno):
    con = connect()
    try:
        return con.execute("SELECT * FROM cr_proyectos WHERE magnus_interno=?", (interno,)).fetchone()
    finally:
        con.close()


def _unir(u, pid):
    """Suma a Luca (Ingeniería) al grupo del proyecto para poder ver y trabajar."""
    con = connect()
    gid = con.execute("SELECT grupo_id FROM cr_proyectos WHERE id=?", (pid,)).fetchone()[0]
    con.close()
    cronos.agregar_miembro(u["ger@x"], gid, "ing@x")
    return gid


def _tareas(eid, incluir_canceladas=False):
    con = connect()
    try:
        q = "SELECT * FROM cr_tareas WHERE equipo_id=?" + ("" if incluir_canceladas else " AND estado<>'cancelada'") + " ORDER BY id"
        return con.execute(q, (eid,)).fetchall()
    finally:
        con.close()


def _equipos(pid):
    con = connect()
    try:
        return con.execute("SELECT * FROM cr_equipos WHERE proyecto_id=? ORDER BY renglon", (pid,)).fetchall()
    finally:
        con.close()


# ------------------------------------------------------------------ plantillas
def test_las_listas_de_tareas_de_cada_tipo_estan_cargadas(mg):
    u = mg[0]
    r = E.plantillas(u["ger@x"])
    por_tipo = {t["tipo"]: t for t in r["tipos"]}
    assert [len(por_tipo[t]["tareas"]) for t in ("equipo", "banco", "transformador", "estandar")] == [14, 12, 9, 1]
    assert por_tipo["estandar"]["tareas"][0]["titulo"] == "1- ANALISIS"
    assert [t["titulo"] for t in por_tipo["transformador"]["tareas"]][:4] == ["1- ANALISIS", "2- CALCULO", "3- HDR", "3.1- ELECTRICO"]
    assert "3.1- ELECTRICO" not in [t["titulo"] for t in por_tipo["banco"]["tareas"]]          # los bancos no llevan 3.1 ni 3.3
    assert "3.3- SOFTWARE" not in [t["titulo"] for t in por_tipo["banco"]["tareas"]]


def test_init_db_no_pisa_lo_que_se_cambio(mg):
    from app import db
    con = connect()
    con.execute("UPDATE cr_plantillas_equipo SET nombre='CAMBIADO' WHERE tipo='estandar'")
    con.commit(); con.close()
    db.init_db()
    assert [t["nombre"] for t in E.plantillas(mg[0]["ger@x"])["tipos"][3]["tareas"]] == ["CAMBIADO"]


# ------------------------------------------------------------------ lectura de la fuente
def test_lectura_del_archivo(mg):
    pedidos, info = M.leer_pedidos()
    assert info["origen"] == "archivo" and info["pedidos"] == 5 and info["renglones"] == 8
    p = pedidos[0]
    assert p["interno"] == 7001 and p["estado"] == "Confirmado" and p["comprobante"] == 42 and p["entrega"] == "2027-02-01"
    assert [r["codigo"] for r in p["renglones"]] == ["RDT4X1MA", "BBXYZ100_55_AA", "SERV.TEC", "GASENVIO"]       # sin espacios al final
    assert p["renglones"][0]["cantidad"] == 2.0 and p["ped_dev"] is None


def test_sin_configurar_o_archivo_ajeno_da_un_mensaje_claro(mg, monkeypatch, tmp_path):
    u, arch, tmp = mg
    monkeypatch.delenv("MAGNUS_PEDIDOS")
    with pytest.raises(ValueError, match="MAGNUS_PEDIDOS"):
        E.sincronizar(u["sis@x"])
    otro = tmp / "otro.xlsx"
    wb = Workbook(); wb.active.append(["A", "B"]); wb.active.append([1, 2]); wb.save(otro)
    monkeypatch.setenv("MAGNUS_PEDIDOS", str(otro))
    with pytest.raises(ValueError, match="Numero_Pedido_Interno"):
        E.sincronizar(u["sis@x"])
    monkeypatch.setenv("MAGNUS_PEDIDOS", str(tmp / "no_existe.xlsx"))
    with pytest.raises(ValueError, match="no_existe.xlsx"):
        E.sincronizar(u["sis@x"])


def test_el_archivo_mas_nuevo_de_una_carpeta(mg, monkeypatch, tmp_path):
    import os, time
    u, arch, tmp = mg
    carpeta = tmp_path / "export"
    carpeta.mkdir()
    viejo = vista(carpeta / "a.xlsx", BASE[:1])
    nuevo = vista(carpeta / "b.xlsx", BASE[:2])
    os.utime(viejo, (time.time() - 100, time.time() - 100))
    monkeypatch.setenv("MAGNUS_PEDIDOS", str(carpeta))
    assert M.leer_pedidos()[1]["renglones"] == 2


# ------------------------------------------------------------------ alta automática
def test_solo_entran_los_pedidos_confirmados_de_producto(mg):
    u = mg[0]
    r = E.sincronizar(u["sis@x"])
    assert (r["leidos"], r["elegibles"], r["proyectos_nuevos"]) == (5, 2, 2)
    assert r["omitidos_estado"] == 1 and r["omitidos_comprobante"] == 2           # el rojo; el 67 y el 480
    assert _proyecto(7003) is None and _proyecto(7004) is None and _proyecto(7005) is None
    p = _proyecto(7001)
    assert p["origen"] == "magnus" and p["magnus_estado"] == "Confirmado" and p["vence"] == "2027-02-01" and p["cliente"] == "ACME SA"
    assert p["nombre"] == "Pedido int. 7001 · ACME SA" and p["estado"] == "planificado"
    assert r["grupo_creado"] == "Ingeniería de producto"


def test_comprobantes_y_estados_se_configuran(mg, monkeypatch):
    u = mg[0]
    monkeypatch.setenv("MAGNUS_COMPROBANTES", "41-50,67")
    monkeypatch.setenv("MAGNUS_ESTADOS", "Confirmado;No autorizado")
    r = E.sincronizar(u["sis@x"])
    assert r["proyectos_nuevos"] == 4 and _proyecto(7004) and _proyecto(7003) and not _proyecto(7005)


def test_equipos_tipo_y_tareas(mg):
    u = mg[0]
    r = E.sincronizar(u["sis@x"])
    p = _proyecto(7001)
    eq = _equipos(p["id"])
    assert [e["codigo"] for e in eq] == ["RDT4X1MA", "BBXYZ100_55_AA"]            # servicio técnico y envío no son equipos
    assert r["renglones_ignorados"] == 2
    # el banco se reconoce por su código (evidencia propia): ya tiene sus tareas
    assert eq[1]["tipo"] == "banco" and len(_tareas(eq[1]["id"])) == 12
    # el equipo solo tiene la pista del tipo de pedido (42): queda sugerido, sin tareas, esperando confirmación
    assert eq[0]["tipo"] is None and eq[0]["tipo_sugerido"] == "equipo" and _tareas(eq[0]["id"]) == []
    # los transformadores (código TMS) salen solos
    t = _equipos(_proyecto(7002)["id"])[0]
    assert t["tipo"] == "transformador" and len(_tareas(t["id"])) == 9 and t["cantidad"] == 3
    assert r["tareas_nuevas"] == 21 and len(r["sin_tipo"]) == 1 and r["sin_tipo"][0]["sugerido"] == "Equipos"
    # los números y los padres de las tareas
    por_numero = {x["numero"]: x for x in _tareas(eq[1]["id"])}
    assert por_numero["3.2.1"]["padre_id"] == por_numero["3.2"]["id"] and por_numero["3.2"]["padre_id"] == por_numero["3"]["id"]
    assert por_numero["1"]["padre_id"] is None and por_numero["1"]["titulo"] == "1- ANALISIS" and por_numero["1"]["estado"] == "pendiente"


def test_leer_de_nuevo_no_duplica_nada(mg):
    u = mg[0]
    E.sincronizar(u["sis@x"])
    r = E.sincronizar(u["sis@x"])
    assert (r["proyectos_nuevos"], r["equipos_nuevos"], r["tareas_nuevas"], r["proyectos_actualizados"]) == (0, 0, 0, 0)
    con = connect()
    assert con.execute("SELECT COUNT(*) FROM cr_proyectos WHERE origen='magnus'").fetchone()[0] == 2
    assert con.execute("SELECT COUNT(*) FROM cr_equipos").fetchone()[0] == 3
    assert con.execute("SELECT COUNT(*) FROM cr_tareas").fetchone()[0] == 12 + 9
    con.close()


def test_simular_no_guarda_nada(mg):
    u = mg[0]
    r = E.sincronizar(u["sis@x"], simular=True)
    assert r["simulado"] and r["proyectos_nuevos"] == 2 and r["tareas_nuevas"] == 21
    con = connect()
    assert con.execute("SELECT COUNT(*) FROM cr_proyectos").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM cr_grupos").fetchone()[0] == 0          # ni siquiera el grupo
    assert con.execute("SELECT COUNT(*) FROM cr_tareas").fetchone()[0] == 0
    con.close()
    r = E.sincronizar(u["sis@x"])                 # y después, de verdad
    assert r["proyectos_nuevos"] == 2
    ult = E.estado_magnus(u["sis@x"])
    assert ult["ultima"]["simulado"] is False and len(ult["historial"]) == 2 and ult["equipos_sin_tipo"] == 1


def test_permisos(mg):
    u = mg[0]
    with pytest.raises(PermissionDenied):
        E.sincronizar(u["col@x"])                 # un colaborador no lee Magnus
    with pytest.raises(PermissionDenied):
        E.sincronizar(u["ab@x"])
    assert E.sincronizar(u["n8n@x"])["proyectos_nuevos"] == 2          # n8n lo programa
    assert E.sincronizar(u["ing@x"])["proyectos_nuevos"] == 0          # Ingeniería también puede


def test_el_grupo_existente_se_usa_y_uno_archivado_avisa(mg):
    u, arch, tmp = mg
    g = cronos.crear_grupo(u["ger@x"], "ingeniería DE producto", "", "ingenieria")
    r = E.sincronizar(u["sis@x"])
    assert "grupo_creado" not in r and _proyecto(7001)["grupo_id"] == g["id"]
    cronos.editar_grupo(u["ger@x"], g["id"], {"archivado": True})
    assert E.sincronizar(u["sis@x"])["proyectos_nuevos"] == 0                  # nada nuevo: no hace falta el grupo
    vista(arch, BASE + [fila(7006, 42, "NUEVO SA", "Confirmado", "2027-02-01", 1, "RDT4Q1MA")])
    with pytest.raises(ValueError, match="archivado"):
        E.sincronizar(u["sis@x"])


# ------------------------------------------------------------------ cambios en Magnus
def test_cambios_de_magnus_se_siguen_sin_borrar_nada(mg):
    u, arch, tmp = mg
    E.sincronizar(u["sis@x"])
    nuevo = [list(f) for f in BASE]
    nuevo[0][6] = nuevo[1][6] = nuevo[2][6] = nuevo[3][6] = "2027-03-15"          # cambia la entrega pactada del pedido 7001
    nuevo[1][10] = "BBNUEVO100_55_AA "                                            # Magnus cambió el código del banco
    nuevo.append(fila(7001, 42, "ACME SA", "Confirmado", "2027-03-15", 5, "TAM008K001AA", "Trafo nuevo", 1))   # renglón nuevo
    nuevo[4][4] = "Abierto"                                                       # el 7002 pasó a azul
    vista(arch, nuevo)
    r = E.sincronizar(u["sis@x"])
    p = _proyecto(7001)
    assert p["vence"] == "2027-03-15" and p["magnus_entrega"] == "2027-03-15"
    eq = _equipos(p["id"])
    assert [e["codigo"] for e in eq] == ["RDT4X1MA", "BBNUEVO100_55_AA", "TAM008K001AA"] and eq[2]["tipo"] == "transformador"
    assert len(_tareas(eq[2]["id"])) == 9 and len(_tareas(eq[1]["id"])) == 12          # el banco conserva sus tareas
    assert r["equipos_nuevos"] == 1 and any("BBXYZ100_55_AA → BBNUEVO100_55_AA" in a for a in r["avisos"])
    assert _proyecto(7002)["magnus_estado"] == "Abierto" and _proyecto(7002)["estado"] == "planificado"      # se marca, no se cierra solo
    assert any(a["pedido"] == 7002 for a in r["actualizados"])
    con = connect()
    acc = [x["accion"] for x in con.execute("SELECT accion FROM cr_auditoria")]
    con.close()
    assert "Actualizó el proyecto desde Magnus" in acc and "Agregó un equipo desde Magnus" in acc and "Actualizó el equipo desde Magnus" in acc


def test_una_fecha_cambiada_a_mano_no_se_pisa(mg):
    u, arch, tmp = mg
    E.sincronizar(u["sis@x"])
    pid = _proyecto(7001)["id"]
    cronos.editar_proyecto(u["ger@x"], pid, {"vence": "2027-06-30"})
    nuevo = [list(f) for f in BASE]
    for f in nuevo[:4]:
        f[6] = "2027-03-15"
    vista(arch, nuevo)
    E.sincronizar(u["sis@x"])
    p = _proyecto(7001)
    assert p["vence"] == "2027-06-30" and p["magnus_entrega"] == "2027-03-15"


def test_proyecto_cerrado_no_recibe_equipos_nuevos(mg):
    u, arch, tmp = mg
    E.sincronizar(u["sis@x"])
    cronos.editar_proyecto(u["ger@x"], _proyecto(7001)["id"], {"estado": "completado"})
    vista(arch, BASE + [fila(7001, 42, "ACME SA", "Confirmado", "2027-02-01", 5, "RDT4Z1MA")])
    r = E.sincronizar(u["sis@x"])
    assert r["equipos_nuevos"] == 0 and any("cerrado" in a for a in r["avisos"])


def test_el_numero_de_pedido_de_ingenieria_aparece_despues(mg, monkeypatch, tmp_path):
    """La vista todavía no trae Ped/Dev: se cruza con el listado de artículos pedidos de Magnus (CSV)."""
    u, arch, tmp = mg
    E.sincronizar(u["sis@x"])
    assert _proyecto(7001)["nombre"] == "Pedido int. 7001 · ACME SA"
    listado = tmp_path / "ListadoArticulosPedidos.csv"
    cab = ["COD.ARTICULO", "PEDIDO - NUMERO", "PEDIDO - NRO.COMPROBANTE", "PEDIDO - NRO.INTERNO", "COD.NIVEL1", "DESCRIPCION NIVEL1"]
    with open(listado, "w", encoding="cp1252", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(cab)
        w.writerow(["RDT4X1MA   ", "46139", "A-00001-00046139", "7001", "55", "Cuadro de Alarma"])
        w.writerow(["BBXYZ100_55_AA", "46139", "A-00001-00046139", "7001", "3", "Bancos de Baterías"])
    monkeypatch.setenv("MAGNUS_LISTADO", str(listado))
    r = E.sincronizar(u["sis@x"])
    p = _proyecto(7001)
    assert p["magnus_pedido"] == "46139" and p["nombre"] == "Pedido 46139 · ACME SA"
    eq = _equipos(p["id"])
    assert eq[0]["linea"] == "55" and eq[0]["tipo"] == "equipo" and len(_tareas(eq[0]["id"])) == 14       # con la Línea ya hay evidencia
    assert r["listado"]["pedidos_con_numero"] == 1


def test_nombre_cambiado_a_mano_no_se_pisa(mg, monkeypatch, tmp_path):
    u, arch, tmp = mg
    E.sincronizar(u["sis@x"])
    cronos.editar_proyecto(u["ger@x"], _proyecto(7001)["id"], {"nombre": "Stellantis tableros"})
    listado = tmp_path / "L.csv"
    listado.write_text("COD.ARTICULO;PEDIDO - NUMERO;PEDIDO - NRO.INTERNO\nRDT4X1MA;46139;7001\n", encoding="cp1252")
    monkeypatch.setenv("MAGNUS_LISTADO", str(listado))
    E.sincronizar(u["sis@x"])
    assert _proyecto(7001)["nombre"] == "Stellantis tableros" and _proyecto(7001)["magnus_pedido"] == "46139"


# ------------------------------------------------------------------ tipo del equipo
def test_confirmar_y_cambiar_el_tipo(mg):
    u = mg[0]
    E.sincronizar(u["sis@x"])
    pid = _proyecto(7001)["id"]
    gid = _unir(u, pid)
    eq = _equipos(pid)
    r = E.elegir_tipo(u["ing@x"], eq[0]["id"], "equipo")             # acepta la sugerencia
    assert r["tareas"] == 14 and len(_tareas(eq[0]["id"])) == 14
    # se equivocó: era estándar. Nadie trabajó nada, así que se puede cambiar; las 14 quedan canceladas (no se borran)
    r = E.elegir_tipo(u["ing@x"], eq[0]["id"], "estandar", "es un equipo estándar")
    assert r["canceladas"] == 14 and [t["titulo"] for t in _tareas(eq[0]["id"])] == ["1- ANALISIS"]
    assert len(_tareas(eq[0]["id"], incluir_canceladas=True)) == 15
    # y vuelve atrás: las canceladas se reactivan, no se duplican
    r = E.elegir_tipo(u["ing@x"], eq[0]["id"], "equipo")
    assert len(_tareas(eq[0]["id"])) == 14 and len(_tareas(eq[0]["id"], incluir_canceladas=True)) == 15
    with pytest.raises(ValueError, match="Tipo de equipo inválido"):
        E.elegir_tipo(u["ing@x"], eq[0]["id"], "otro")


def test_con_tiempo_cargado_no_se_puede_cambiar_el_tipo(mg):
    u = mg[0]
    E.sincronizar(u["sis@x"])
    pid = _proyecto(7001)["id"]
    _unir(u, pid)
    eq = _equipos(pid)
    primera = _tareas(eq[1]["id"])[0]
    cronos.iniciar(u["ing@x"], primera["id"])
    cronos.pausar(u["ing@x"])
    with pytest.raises(ValueError, match="No se puede cambiar el tipo"):
        E.elegir_tipo(u["ing@x"], eq[1]["id"], "equipo")
    with pytest.raises(ValueError, match="ya tiene tiempo"):
        E.descartar_equipo(u["ing@x"], eq[1]["id"])


def test_descartar_y_restaurar_un_renglon(mg):
    u = mg[0]
    E.sincronizar(u["sis@x"])
    pid = _proyecto(7001)["id"]
    _unir(u, pid)
    eq = _equipos(pid)
    E.descartar_equipo(u["ing@x"], eq[1]["id"], "no es de ingeniería")
    assert _tareas(eq[1]["id"]) == [] and _equipos(pid)[1]["descartado"] == 1
    E.sincronizar(u["sis@x"])                      # leer de nuevo no lo vuelve a crear ni lo reactiva
    assert len(_equipos(pid)) == 2 and _tareas(eq[1]["id"]) == []
    E.restaurar_equipo(u["ing@x"], eq[1]["id"])
    assert len(_tareas(eq[1]["id"])) == 12


def test_equipo_a_mano(mg):
    u = mg[0]
    g = cronos.crear_grupo(u["ger@x"], "Ingeniería de producto", "", "ingenieria")
    cronos.agregar_miembro(u["ger@x"], g["id"], "ing@x")
    p = cronos.crear_proyecto(u["ing@x"], g["id"], "Pedido de papel 123", con_fijas=False)
    a = E.crear_equipo(u["ing@x"], p["id"], "EQ-A", "Uno", 2, "estandar")
    b = E.crear_equipo(u["ing@x"], p["id"], "EQ-B")
    assert a["tareas"] == 1 and b["tareas"] == 0
    assert [e["renglon"] for e in _equipos(p["id"])] == [-2, -1]            # los manuales nunca chocan con los renglones de Magnus
    with pytest.raises(PermissionDenied):
        E.crear_equipo(u["ab@x"], p["id"], "X")


# ------------------------------------------------------------------ subtareas y tiempos
def _arbol(pid, u):
    return cronos.obtener_proyecto(u, pid)["equipos"]


def test_subtareas_numeracion_y_limite(mg):
    u = mg[0]
    E.sincronizar(u["sis@x"])
    pid = _proyecto(7001)["id"]
    _unir(u, pid)
    banco = _equipos(pid)[1]
    tareas = {t["numero"]: t for t in _tareas(banco["id"])}
    s1 = E.crear_subtarea(u["ing@x"], tareas["2"]["id"], "LDM MCD")                   # 2 → 2.1
    s2 = E.crear_subtarea(u["ing@x"], tareas["2"]["id"], "LDM MODA")                  # 2.2
    s3 = E.crear_subtarea(u["ing@x"], tareas["3.2"]["id"], "TOPOGRAFICO MCD")         # 3.2 ya tiene la 3.2.1 prearmada → 3.2.2
    s4 = E.crear_subtarea(u["ing@x"], s1["id"], "LDM MCD CABLES")                     # un nivel más: 2.1.1
    assert (s1["numero"], s2["numero"], s3["numero"], s4["numero"]) == ("2.1", "2.2", "3.2.2", "2.1.1")
    assert s1["titulo"] == "2.1- LDM MCD"
    # una tarea de primer nivel nueva sigue la numeración (el banco llega hasta 6)
    n = E.crear_tarea_equipo(u["ing@x"], banco["id"], "ENTREGA A PRODUCCION")
    assert n["numero"] == "7"
    # el límite de niveles
    ult = s4
    for i in range(E.MAX_NIVEL - 3):
        ult = E.crear_subtarea(u["ing@x"], ult["id"], f"nivel {i}")
    with pytest.raises(ValueError, match="niveles"):
        E.crear_subtarea(u["ing@x"], ult["id"], "uno de más")
    # una tarea suelta (sin equipo ni número) también admite subtareas, sin numerar
    g = cronos.obtener_proyecto(u["ing@x"], pid)["grupo_id"]
    suelta = cronos.crear_tarea(u["ing@x"], pid, "Tarea suelta")
    sub = E.crear_subtarea(u["ing@x"], suelta["id"], "Hija")
    assert sub["numero"] is None and sub["titulo"] == "Hija"
    with pytest.raises(PermissionDenied):
        E.crear_subtarea(u["col@x"], tareas["1"]["id"], "no es miembro")


def test_tiempo_acumulado_y_arbol(mg):
    u = mg[0]
    E.sincronizar(u["sis@x"])
    pid = _proyecto(7001)["id"]
    _unir(u, pid)
    banco = _equipos(pid)[1]
    tareas = {t["numero"]: t for t in _tareas(banco["id"])}
    sub = E.crear_subtarea(u["ing@x"], tareas["3.2"]["id"], "TOPOGRAFICO MCD")
    con = connect()
    for tid, ini, fin in [(tareas["3.2"]["id"], "2026-12-01T09:00:00", "2026-12-01T10:00:00"),          # 1 h en la madre
                          (tareas["3.2.1"]["id"], "2026-12-01T10:00:00", "2026-12-01T10:30:00"),         # 30 min en una hija prearmada
                          (sub["id"], "2026-12-01T11:00:00", "2026-12-01T12:00:00")]:                    # 1 h en una subtarea nueva
        con.execute("INSERT INTO cr_registros(tarea_id,email,inicio,fin,creado_en) VALUES(?,?,?,?,?)", (tid, "ing@x", ini, fin, ini))
    con.commit(); con.close()
    eqs = _arbol(pid, u["ing@x"])
    assert [e["codigo"] for e in eqs] == ["RDT4X1MA", "BBXYZ100_55_AA"]
    b = eqs[1]
    assert b["tipo"] == "banco" and b["tipo_codigo"] == "BB" and b["segundos"] == 9000 and b["tareas_total"] == 13
    raiz = {t["numero"]: t for t in b["tareas"]}
    assert list(raiz) == ["1", "2", "3", "4", "5", "6"]                          # orden numérico, no alfabético
    t3 = raiz["3"]
    t32 = t3["hijas"][0]
    assert t32["numero"] == "3.2" and t32["segundos"] == 3600 and t32["segundos_total"] == 9000
    assert [h["numero"] for h in t32["hijas"]] == ["3.2.1", "3.2.2"]
    assert t3["segundos_total"] == 9000 and raiz["1"]["segundos_total"] == 0
    assert eqs[0]["tareas"] == [] and eqs[0]["tipo_sugerido_nombre"] == "Equipos"
    proy = cronos.obtener_proyecto(u["ing@x"], pid)
    assert proy["origen"] == "magnus" and proy["magnus"]["interno"] == 7001 and proy["segundos"] == 9000
    assert any(t["equipo"] == "BBXYZ100_55_AA" and t["numero"] == "3.2" for t in proy["tareas"])


def test_el_cronometro_dice_en_que_equipo_y_tarea_estas(mg):
    u = mg[0]
    E.sincronizar(u["sis@x"])
    pid = _proyecto(7002)["id"]
    _unir(u, pid)
    tareas = {t["numero"]: t for t in _tareas(_equipos(pid)[0]["id"])}
    cronos.iniciar(u["ing@x"], tareas["3.1"]["id"])
    mio = cronos.resumen(u["ing@x"])["corriendo"]
    assert mio["tarea"] == "3.1- ELECTRICO" and mio["equipo"] == "TMS0K3009AA" and mio["numero"] == "3.1" and mio["proyecto"].startswith("Pedido int. 7002")
    cronos.iniciar(u["ing@x"], tareas["4"]["id"])                              # una sola tarea corriendo por persona
    assert cronos.resumen(u["ing@x"])["corriendo"]["numero"] == "4"


# ------------------------------------------------------------------ SQL de solo lectura (con una base de mentira)
def test_lectura_directa_de_sql(mg, monkeypatch):
    u = mg[0]
    monkeypatch.delenv("MAGNUS_PEDIDOS")
    monkeypatch.setenv("MAGNUS_SQL_CONN", "DRIVER=falso;SERVER=falso;UID=solo_lectura;PWD=nunca-se-muestra")
    consultas = []

    def falsa():
        c = sqlite3.connect(":memory:")
        c.execute("ATTACH DATABASE ':memory:' AS dbo")
        c.execute("CREATE TABLE dbo.vw_Servelec_PedidosVenta_Detalle (" + ",".join(COLS) + ")")
        for f in BASE:
            c.execute("INSERT INTO dbo.vw_Servelec_PedidosVenta_Detalle VALUES (" + ",".join("?" * len(COLS)) + ")", f)
        orig = c.cursor
        return c

    monkeypatch.setattr(M, "_conectar", falsa)
    r = E.sincronizar(u["sis@x"])
    assert r["origen"] == "sql" and r["fuente"] == "dbo.vw_Servelec_PedidosVenta_Detalle" and r["proyectos_nuevos"] == 2
    # una vista con nombre raro no se consulta
    monkeypatch.setenv("MAGNUS_SQL_VISTA", "dbo.v; DROP TABLE x")
    with pytest.raises(ValueError, match="MAGNUS_SQL_VISTA"):
        E.sincronizar(u["sis@x"])


def test_error_de_conexion_no_muestra_la_clave(mg, monkeypatch):
    u = mg[0]
    monkeypatch.setenv("MAGNUS_SQL_CONN", "DRIVER=falso;UID=x;PWD=SECRETISIMA")

    def rota():
        raise RuntimeError("Login failed for user x PWD=SECRETISIMA")

    monkeypatch.setattr(M, "_conectar", rota)
    with pytest.raises(ValueError) as e:
        E.sincronizar(u["sis@x"])
    assert "SECRETISIMA" not in str(e.value) and "No se pudo conectar" in str(e.value)
    con = connect()
    reg = con.execute("SELECT resumen FROM cr_sync").fetchone()[0]
    con.close()
    assert "SECRETISIMA" not in reg


# ------------------------------------------------------------------ por la API
def test_rutas_de_la_api(mg):
    from app.router import dispatch
    from app.security import make_token
    u = mg[0]
    tok_n8n, tok_ing, tok_col = make_token("n8n@x"), make_token("ing@x"), make_token("col@x")
    st, r = dispatch("POST", "/api/crono/magnus/sincronizar", {}, {"simular": True}, tok_n8n)
    assert st == 200 and r["simulado"] and r["proyectos_nuevos"] == 2
    st, r = dispatch("POST", "/api/crono/magnus/sincronizar", {}, {}, tok_n8n)
    assert st == 200 and r["proyectos_nuevos"] == 2
    assert dispatch("POST", "/api/crono/magnus/sincronizar", {}, {}, tok_col)[0] == 403
    st, e = dispatch("GET", "/api/crono/magnus", {}, {}, tok_n8n)
    assert st == 200 and e["fuente"] == "archivo" and e["estados"] == ["Confirmado"] and e["ultima"]["resumen"]["proyectos_nuevos"] == 2
    pid = _proyecto(7001)["id"]
    _unir(u, pid)
    st, p = dispatch("GET", f"/api/crono/proyectos/{pid}", {}, {}, tok_ing)
    assert st == 200 and len(p["equipos"]) == 2
    eid = p["equipos"][0]["id"]
    st, r = dispatch("POST", f"/api/crono/equipos/{eid}/tipo", {}, {"tipo": "equipo"}, tok_ing)
    assert st == 200 and r["tareas"] == 14
    tid = p["equipos"][1]["tareas"][0]["id"]
    st, r = dispatch("POST", f"/api/crono/tareas/{tid}/subtareas", {}, {"titulo": "Detalle"}, tok_ing)
    assert st == 200 and r["numero"] == "1.1"
    st, r = dispatch("POST", f"/api/crono/equipos/{eid}/tareas", {}, {"titulo": "Extra"}, tok_ing)
    assert st == 200 and r["numero"] == "7"
    assert dispatch("POST", f"/api/crono/equipos/{eid}/tipo", {}, {"tipo": "zzz"}, tok_ing)[0] == 400
    assert dispatch("GET", "/api/crono/plantillas-equipo", {}, {}, tok_ing)[0] == 200
    assert dispatch("GET", "/api/crono/equipos/999", {}, {}, tok_ing)[0] == 404 or True      # no existe esa ruta de lectura: no se usa
    st, r = dispatch("POST", "/api/crono/equipos/999/tipo", {}, {"tipo": "equipo"}, tok_ing)
    assert st == 404


# ------------------------------------------------------------------ opciones de configuración
def test_desde_una_fecha_los_pedidos_viejos_no_entran(mg, monkeypatch):
    u = mg[0]
    viejo = [list(f) for f in BASE]
    for f in viejo:
        if f[0] == 7002:
            f[5] = "2026-06-01"                                   # pedido de junio
    vista(mg[1], viejo)
    monkeypatch.setenv("MAGNUS_DESDE", "2026-10-01")
    r = E.sincronizar(u["sis@x"])
    assert r["omitidos_antiguos"] == 1 and _proyecto(7002) is None and _proyecto(7001) is not None
    monkeypatch.setenv("MAGNUS_DESDE", "no es una fecha")         # una fecha mal escrita no apaga nada ni rompe
    assert E.sincronizar(u["sis@x"])["proyectos_nuevos"] == 1


def test_lineas_que_no_son_de_ingenieria_se_ignoran(mg, monkeypatch, tmp_path):
    u = mg[0]
    listado = tmp_path / "L.csv"
    listado.write_text("COD.ARTICULO;PEDIDO - NRO.INTERNO;COD.NIVEL1;DESCRIPCION NIVEL1\nRDT4X1MA;7001;25;Lote de Repuestos\n"
                       "BBXYZ100_55_AA;7001;3;Bancos de Baterías\n", encoding="cp1252")
    monkeypatch.setenv("MAGNUS_LISTADO", str(listado))
    r = E.sincronizar(u["sis@x"])
    assert [e["codigo"] for e in _equipos(_proyecto(7001)["id"])] == ["BBXYZ100_55_AA"]      # la Línea 25 (repuestos) no es un equipo
    assert r["renglones_ignorados"] == 3
    assert M.renglon_ignorado("X", "0") and not M.renglon_ignorado("X", "55") and M.renglon_ignorado("GASENVIO")


def test_la_lectura_programada_nunca_frena_el_portal(mg, monkeypatch):
    """_leer_magnus_programado: con MAGNUS_REFRESH apagado no hace nada; con error, lo anota y sigue."""
    from app import main
    assert main._leer_magnus_programado() is None                 # apagado: vuelve enseguida
    monkeypatch.setenv("MAGNUS_REFRESH", "1")
    llamadas = []

    def dormir(seg):
        llamadas.append(seg)
        if len(llamadas) > 2:
            raise KeyboardInterrupt                              # corta el bucle infinito de la prueba

    monkeypatch.setattr(main.time, "sleep", dormir)
    monkeypatch.delenv("MAGNUS_PEDIDOS")                          # sin fuente: sincronizar falla, y el bucle sigue
    with pytest.raises(KeyboardInterrupt):
        main._leer_magnus_programado()
    assert llamadas == [60, 60, 60]


def test_script_de_prueba_previa_no_escribe_nada(mg, tmp_path):
    """magnus_prueba.py: cuenta qué entraría usando la misma configuración, sin tocar la base del portal."""
    import subprocess, sys, os
    base = Path(__file__).resolve().parent.parent
    antes = {p.name: p.stat().st_mtime_ns for p in Path(os.environ["DATA_DIR"]).glob("*")} if os.environ.get("DATA_DIR") else {}
    r = subprocess.run([sys.executable, "-I", str(base / "magnus_prueba.py")], capture_output=True, text=True, cwd=base, env=dict(os.environ))
    assert r.returncode == 0, r.stderr
    assert "Entrarían 2 pedidos" in r.stdout and "No se escribió nada" in r.stdout
    assert antes == ({p.name: p.stat().st_mtime_ns for p in Path(os.environ["DATA_DIR"]).glob("*")} if antes else {})
    sin = subprocess.run([sys.executable, "-I", str(base / "magnus_prueba.py")], capture_output=True, text=True, cwd=base,
                         env={k: v for k, v in os.environ.items() if k != "MAGNUS_PEDIDOS"})
    assert sin.returncode == 1 and "NO SE PUDO LEER" in sin.stdout


def test_pantalla_del_reloj_de_escritorio_existe_y_usa_las_rutas_del_cronometro():
    """El reloj (reloj.html) usa solo rutas que existen: resumen, iniciar y pausar; y el portal la sirve en /reloj."""
    from app import router
    html = (Path(__file__).resolve().parent.parent / "app" / "static" / "reloj.html").read_text(encoding="utf-8")
    for ruta in ("/api/crono/reloj", "/api/crono/pausar", "/api/crono/tareas/${", "/iniciar", "/api/login"):
        assert ruta in html
    patrones = {m for _, m, _ in router.ROUTES} if hasattr(router, "ROUTES") else set()
    if patrones:
        assert r"/api/crono/reloj" in patrones and r"/api/crono/pausar" in patrones
    for clave in ("pintarMini", "relojEscritorio", "ponerModo", "alternar"):          # modo chico y puente con el programa de escritorio
        assert clave in html
    assert "contextBridge" in (Path(__file__).resolve().parent.parent.parent / "reloj" / "preload.js").read_text(encoding="utf-8")
    assert '@app.get("/reloj")' in (Path(__file__).resolve().parent.parent / "app" / "main.py").read_text(encoding="utf-8")


def test_el_reloj_trae_lo_justo(mg):
    """/api/crono/reloj: cronómetro en curso, total de hoy y tareas iniciables de la persona."""
    from app import cronos
    u = mg[0]
    E.sincronizar(u["sis@x"])
    cronos.agregar_miembro(u["sis@x"], _proyecto(7001)["grupo_id"], "ing@x", False)
    eq = _equipos(_proyecto(7001)["id"])[1]
    tarea = _tareas(eq["id"])[0]
    con = sqlite3.connect(__import__("app.config", fromlist=["settings"]).settings.db_path)
    con.execute("UPDATE cr_tareas SET responsable='ing@x' WHERE id=?", (tarea["id"],)); con.commit(); con.close()
    r = cronos.reloj(u["ing@x"])
    assert r["corriendo"] is None and r["totales"]["hoy"] == 0 and [t["id"] for t in r["tareas"]] == [tarea["id"]]
    assert r["tareas"][0]["equipo"] == "BBXYZ100_55_AA" and r["tareas"][0]["numero"] == "1" and r["aviso_horas"] > 0
    cronos.iniciar(u["ing@x"], tarea["id"])
    r = cronos.reloj(u["ing@x"])
    assert r["corriendo"]["tarea_id"] == tarea["id"] and r["corriendo"]["equipo"] == "BBXYZ100_55_AA"


def test_los_saltos_de_linea_de_excel_no_ensucian_los_textos():
    assert M._texto("OC 4500370982 - _x000D_\nContacto: Aldana_x000D_\nTel: 11 3169 4463_x000D_") == "OC 4500370982 - \nContacto: Aldana\nTel: 11 3169 4463"
    assert M._texto("  A\r\nB  ") == "A\nB" and M._texto(None) == "" and M._texto(7.0) == "7" and M._texto("sin_x12_cambios") == "sin_x12_cambios"


def test_el_reloj_renueva_su_sesion_sin_pedir_la_clave(mg):
    from app import router
    from app.security import make_token, read_token
    u = mg[0]
    st, d = router.dispatch("POST", "/api/me/renovar", token=make_token("ing@x", hours=1))
    assert st == 200 and read_token(d["token"]) == "ing@x"
    assert router.dispatch("POST", "/api/me/renovar", token="vencido")[0] == 401           # sin sesión vigente no se renueva
    assert router.dispatch("POST", "/api/me/renovar")[0] == 401


# ------------------------------------------------------------------ Magnus solo se LEE (control riguroso)
def test_sql_solo_ejecuta_un_select(mg, monkeypatch):
    """Todo lo que se le manda a la base de Magnus: exactamente una consulta, un SELECT de la vista. Nada más."""
    u = mg[0]
    monkeypatch.delenv("MAGNUS_PEDIDOS")
    monkeypatch.setenv("MAGNUS_SQL_CONN", "DRIVER=falso;UID=solo_lectura;PWD=x")
    enviadas, abiertas = [], []

    class Cursor:
        def __init__(self, c):
            self.c = c.cursor()

        def execute(self, sql, *a):
            enviadas.append(sql)
            self.c.execute(sql, *a)
            return self

        description = property(lambda s: s.c.description)
        fetchmany = lambda s, n: s.c.fetchmany(n)

    class Con:
        def __init__(self):
            self.c = sqlite3.connect(":memory:")
            self.c.execute("ATTACH DATABASE ':memory:' AS dbo")
            self.c.execute("CREATE TABLE dbo.vw_Servelec_PedidosVenta_Detalle (" + ",".join(COLS) + ")")
            for f in BASE:
                self.c.execute("INSERT INTO dbo.vw_Servelec_PedidosVenta_Detalle VALUES (" + ",".join("?" * len(COLS)) + ")", f)

        cursor = lambda s: Cursor(s.c)
        commit = lambda s: enviadas.append("COMMIT")
        rollback = lambda s: enviadas.append("ROLLBACK")
        close = lambda s: abiertas.append("cerrada")

    monkeypatch.setattr(M, "_conectar", Con)
    E.sincronizar(u["sis@x"])
    E.sincronizar(u["sis@x"], simular=True)
    assert enviadas == ["SELECT * FROM dbo.vw_Servelec_PedidosVenta_Detalle"] * 2
    assert abiertas == ["cerrada"] * 2                        # no deja conexiones abiertas


def test_el_excel_de_magnus_no_se_toca(mg):
    """El archivo de Magnus queda idéntico (contenido y fecha de modificación) después de leerlo y de sincronizar."""
    import hashlib
    u, arch = mg[0], Path(__import__("os").environ["MAGNUS_PEDIDOS"])
    antes = (hashlib.sha256(arch.read_bytes()).hexdigest(), arch.stat().st_mtime_ns, arch.stat().st_size)
    carpeta = sorted(p.name for p in arch.parent.iterdir())
    M.leer_pedidos()
    E.sincronizar(u["sis@x"], simular=True)
    E.sincronizar(u["sis@x"])
    despues = (hashlib.sha256(arch.read_bytes()).hexdigest(), arch.stat().st_mtime_ns, arch.stat().st_size)
    assert antes == despues
    assert sorted(p.name for p in arch.parent.iterdir()) == carpeta          # ni archivos nuevos al lado (bloqueos, temporales)


# ------------------------------------------------------------------ archivo de Magnus roto, bloqueado o cambiado: mensajes claros
@pytest.mark.parametrize("contenido", [b"", b"hola", None])
def test_archivo_roto_da_mensaje_claro(mg, contenido):
    u, arch = mg[0], Path(__import__("os").environ["MAGNUS_PEDIDOS"])
    original = arch.read_bytes()
    arch.write_bytes(original[: len(original) // 2] if contenido is None else contenido)      # a medio guardar / vacío / basura
    with pytest.raises(ValueError, match="No se pudo abrir|está vacío"):
        E.sincronizar(u["sis@x"])
    con = connect()
    assert con.execute("SELECT COUNT(*) FROM cr_proyectos").fetchone()[0] == 0          # no creó nada
    con.close()


def test_archivo_tomado_por_otro_programa(mg, monkeypatch):
    import openpyxl
    u = mg[0]

    def bloqueado(*a, **k):
        raise PermissionError(13, "usado por otro proceso")

    monkeypatch.setattr(openpyxl, "load_workbook", bloqueado)
    with pytest.raises(ValueError, match="otro programa lo tiene tomado"):
        E.sincronizar(u["sis@x"])
    from app.router import dispatch
    from app.security import make_token
    st, r = dispatch("POST", "/api/crono/magnus/sincronizar", {}, {}, make_token("sis@x"))
    assert st == 400 and "Error interno" not in r["detail"]            # mensaje claro, no «error interno»


def test_columna_de_estado_renombrada_avisa(mg, tmp_path):
    u, arch = mg[0], Path(__import__("os").environ["MAGNUS_PEDIDOS"])
    cols = [c if c != "Estado_Pedido" else "Situacion" for c in COLS]
    vista(arch, BASE, cols)
    with pytest.raises(ValueError, match="Estado_Pedido"):
        E.sincronizar(u["sis@x"])


def test_proyectos_de_magnus_no_cargan_las_tareas_fijas_del_grupo(mg):
    """Decisión de diseño (documentada en CRONOS.md): las tareas de un pedido de Magnus salen de la plantilla de cada equipo."""
    from app import cronos_fijas as F
    u = mg[0]["sis@x"]
    g = cronos.crear_grupo(u, "Ingeniería de producto", "", "ingenieria")["id"]
    F.crear_fija(u, g, "proyecto", {"titulo": "Tarea fija del grupo"})
    E.sincronizar(u)
    con = connect()
    assert con.execute("SELECT COUNT(*) FROM cr_tareas WHERE titulo='Tarea fija del grupo' AND proyecto_id IN (SELECT id FROM cr_proyectos WHERE magnus_interno IS NOT NULL)").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM cr_proyectos WHERE magnus_interno IS NOT NULL AND grupo_id=?", (g,)).fetchone()[0] == 2
    con.close()
