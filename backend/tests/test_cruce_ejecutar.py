"""Botones del «Cruce con Magnus» que cambian las listas de materiales: quitar el amarillo y corregir el código según Magnus.
Siempre como pedido: se aprueba por otra persona, se respalda, se guarda con el mismo nombre, se anota en «Control de cambios» y se puede revertir."""
import zipfile

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.styles import PatternFill

from app import bom_colores as bc
from app import cruce_amarillos as ca
from app import cruce_ejecutar as ce
from app.permissions import PermissionDenied

AMARILLO = PatternFill("solid", fgColor="FFFF00")
NARANJA = PatternFill("solid", fgColor="FFC000")
CAB = ["Item", "Código Magnus", "Detalle", "Cantidad"]
MAGNUS = {"ACA 70 MTC": "Terminal aluminio 70mm2", "AX-M 1R": "Auxiliar NXM", "CP050": "Caja de paso IP56", "GUA-1A": "Guardamotor 1A"}


def lista_xlsx(p, filas):
    """filas = [(item, código, detalle, cantidad, relleno o None)]. El encabezado va en la fila 1: la fila de datos k está en la fila k+1."""
    p.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Lista de materiales"
    ws.append(CAB)
    for item, cod, det, cant, fill in filas:
        ws.append([item, cod, det, cant])
        if fill is not None:
            for c in ws[ws.max_row]:
                c.fill = fill
    wb.save(p)
    return p


def colores_fila(p, n):
    hoja, filas = (bc._leer_ods(p) if str(p).endswith(".ods") else bc._leer_xlsx(p))
    return [bc.hex_a_clase(c) for t, c in filas[n - 1] if t]


@pytest.fixture()
def env(tmp_path, monkeypatch):
    docs, data = tmp_path / "docs", tmp_path / "data"
    monkeypatch.setenv("DOCS_ROOT", str(docs))
    monkeypatch.setenv("DATA_DIR", str(data))
    from app import db, services
    from app.security import hash_password
    db.init_db()
    con = db.connect()
    for e, n, r in [("ing@x", "Luca", "Ingeniería"), ("abas@x", "Ana", "Abastecimiento"), ("sis@x", "Nico", "Sistemas"), ("bot@x", "n8n", "Automatización")]:
        con.execute("INSERT INTO users(email,name,role,pw_hash) VALUES(?,?,?,?)", (e, n, r, hash_password("clave1234")))
    con.commit()
    con.close()
    ca.guardar_indice({c: {"codigo": c, "detalle": d} for c, d in MAGNUS.items()}, {"fuente": "exportaciones", "guardado": "21/12/2026 10:00"})
    a = lista_xlsx(docs / "TABLEROS/TAB100/TAB100_L1V1R0_01-01-25.xlsx", [
        ("1", "ACA 70 MTC", "Terminal 70", 2, AMARILLO),       # fila 2: existe tal cual -> quitar amarillo
        ("2", "AX-M1R", "Auxiliar", 1, AMARILLO),              # fila 3: escrito distinto -> cambiar a AX-M 1R
        ("3", "K5", "Contactor", 1, NARANJA),                  # fila 4: naranja (Ingeniería): nunca se toca
        ("4", "CP50", "Caja", 1, AMARILLO),                    # fila 5
    ])
    return services, {k: services.get_user(k) for k in ("ing@x", "abas@x", "sis@x", "bot@x")}, docs, a


def item(tipo, ruta, fila, codigo, nuevo="", detalle=""):
    return {"tipo": tipo, "ruta": str(ruta), "fila": fila, "codigo": codigo, "codigo_nuevo": nuevo, "detalle": detalle, "producto": "TAB100"}


def test_quitar_y_corregir_con_aprobacion_mismo_nombre_y_reversion(env):
    services, u, docs, a = env
    original = a.read_bytes()
    o = ce.crear_pedido(u["abas@x"], {"items": [item("quitar", a, 2, "ACA 70 MTC"), item("cambiar", a, 3, "AX-M1R", "AX-M 1R")], "motivo": "Cruce 21/12"})
    assert o["type"] == "cruce" and o["status"] == "pendiente" and o["summary"]["files"] == 1 and o["summary"]["cells"] == 2
    assert a.read_bytes() == original                                       # armar el pedido no cambia nada
    with pytest.raises(PermissionDenied):
        services.approve(u["abas@x"], o["id"])                              # nadie aprueba lo que pidió
    o = services.approve(u["ing@x"], o["id"], "ok")
    assert o["status"] == "completado", o["result"]
    d = o["result"]["done"][0]
    assert d["new"] == d["orig"] == str(a) and d["obsoleto"] is None        # mismo nombre, nada a OBSOLETO
    assert not (a.parent / "OBSOLETO").exists()
    wb = load_workbook(a)
    ws = wb["Lista de materiales"]
    assert ws["B3"].value == "AX-M 1R" and ws["B2"].value == "ACA 70 MTC"
    assert colores_fila(a, 2) == ["blanco"] * 4 and colores_fila(a, 3) == ["blanco"] * 4
    assert set(colores_fila(a, 4)) == {"naranja"} and set(colores_fila(a, 5)) == {"amarillo"}     # lo que no se eligió queda igual
    ctl = wb["Control de cambios"]
    fila = [c.value for c in ctl[2]]
    assert "Cruce con Magnus" in fila[1] and "AX-M1R→AX-M 1R" in fila[1] and fila[2] == "Cruce 21/12" and fila[3] == "Ana" and fila[4] == "Luca"
    o = services.revert(u["sis@x"], o["id"])
    assert o["status"] == "revertido" and a.read_bytes() == original


def test_fila_que_cambio_o_naranja_no_se_toca(env):
    services, u, docs, a = env
    original = a.read_bytes()
    o = ce.crear_pedido(u["abas@x"], {"items": [item("quitar", a, 5, "ACA 70 MTC"), item("quitar", a, 4, "GUA-1A")]})
    # la fila 5 dice CP50 (no ACA 70 MTC) y la 4 es naranja con otro código: ninguna se toca y el archivo queda «con error» para reintentar
    o = services.approve(u["ing@x"], o["id"])
    assert o["status"] == "falló" and a.read_bytes() == original
    assert "la fila cambió" in o["result"]["failed"][0]["why"]


def test_naranja_aunque_coincida_el_codigo(env):
    services, u, docs, a = env
    lista_xlsx(a, [("1", "ACA 70 MTC", "Terminal", 1, NARANJA)])
    o = ce.crear_pedido(u["abas@x"], {"items": [item("quitar", a, 2, "ACA 70 MTC")]})
    o = services.approve(u["ing@x"], o["id"])
    assert o["status"] == "falló" and "naranja" in o["result"]["failed"][0]["why"]
    assert set(colores_fila(a, 2)) == {"naranja"}


def test_parcial_anota_las_filas_que_no_se_tocaron(env):
    services, u, docs, a = env
    o = ce.crear_pedido(u["abas@x"], {"items": [item("quitar", a, 2, "ACA 70 MTC"), item("cambiar", a, 5, "CP050X", "CP050")]})
    o = services.approve(u["ing@x"], o["id"])
    assert o["status"] == "completado"
    om = o["result"]["done"][0]["filas_omitidas"]
    assert om and om[0]["fila"] == 5 and "la fila cambió" in om[0]["why"]
    assert set(colores_fila(a, 5)) == {"amarillo"} and load_workbook(a).active["B5"].value == "CP50"


def test_validaciones_al_armar(env):
    services, u, docs, a = env
    xls = docs / "TABLEROS/TAB200/TAB200_L1V1R0.xls"
    xls.parent.mkdir(parents=True)
    xls.write_bytes(b"x")
    afuera = lista_xlsx(docs.parent / "afuera.xlsx", [("1", "ACA 70 MTC", "x", 1, AMARILLO)])
    o = ce.crear_pedido(u["abas@x"], {"items": [
        item("quitar", a, 2, "ACA 70 MTC"),
        item("cambiar", a, 3, "AX-M1R", "NO-EXISTE"),          # el código nuevo tiene que estar tal cual en Magnus
        item("quitar", xls, 2, "ACA 70 MTC"),                  # .xls: no se guarda con el mismo nombre
        item("quitar", afuera, 2, "ACA 70 MTC"),               # fuera de la carpeta de documentos
        item("quitar", "google:abc123", 2, "ACA 70 MTC"),      # Google Sheets: todavía no
        item("quitar", a, 5, "CP50"),                           # CP50 no está tal cual en Magnus: no se le saca el amarillo
    ]})
    motivos = " | ".join(s["why"] for s in o["sim"]["skipped"])
    assert o["summary"]["cells"] == 1 and len(o["sim"]["skipped"]) == 5
    assert "NO-EXISTE" in motivos and ".xls" in motivos and "carpeta de documentos" in motivos and "Google Sheets" in motivos and "CP50" in motivos
    with pytest.raises(ValueError, match="dos veces"):
        ce.crear_pedido(u["abas@x"], {"items": [item("cambiar", a, 3, "AX-M1R", "AX-M 1R"), item("cambiar", a, 3, "AX-M1R", "ACA 70 MTC")]})
    with pytest.raises(ValueError, match="Ninguna"):
        ce.crear_pedido(u["abas@x"], {"items": [item("cambiar", a, 3, "AX-M1R", "NO-EXISTE")]})
    with pytest.raises(ValueError, match="ninguna fila"):
        ce.crear_pedido(u["abas@x"], {"items": []})
    with pytest.raises(PermissionDenied):
        ce.crear_pedido(u["bot@x"], {"items": [item("quitar", a, 2, "ACA 70 MTC")]})


def test_cambiar_al_mismo_codigo_es_solo_quitar(env):
    services, u, docs, a = env
    o = ce.crear_pedido(u["abas@x"], {"items": [item("cambiar", a, 2, "ACA 70 MTC", "ACA 70 MTC")]})
    assert o["params"]["items"][0]["tipo"] == "quitar"


def test_sin_exportacion_guardada(env, tmp_path):
    services, u, docs, a = env
    (tmp_path / "data" / "magnus_indice.json").unlink()
    with pytest.raises(ValueError, match="exportación de Magnus"):
        ce.crear_pedido(u["abas@x"], {"items": [item("quitar", a, 2, "ACA 70 MTC")]})


def test_solo_lectura_arma_pero_no_ejecuta(env, monkeypatch):
    services, u, docs, a = env
    o = ce.crear_pedido(u["abas@x"], {"items": [item("quitar", a, 2, "ACA 70 MTC")]})
    monkeypatch.setenv("READ_ONLY", "1")
    with pytest.raises(Exception):
        services.approve(u["ing@x"], o["id"])
    assert set(colores_fila(a, 2)) == {"amarillo"}


def test_por_la_api(env):
    services, u, docs, a = env
    from app import router
    from app.security import make_token
    st, body = router.dispatch("POST", "/api/cruce-amarillos/pedido", body={"items": [item("quitar", a, 2, "ACA 70 MTC")], "motivo": "x"},
                               token=make_token("abas@x"))
    assert st == 200 and body["type"] == "cruce"


# ---------------------------------------------------------------------------------------------------- .ods
ODS_CONTENT = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"
 xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
 xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" office:version="1.2">
<office:automatic-styles>
 <style:style style:name="ce1" style:family="table-cell" style:parent-style-name="Default"><style:table-cell-properties fo:background-color="#ffff00" fo:border="0.5pt solid #000000"/></style:style>
 <style:style style:name="ce2" style:family="table-cell" style:parent-style-name="Default"><style:table-cell-properties fo:background-color="#ffc000"/></style:style>
</office:automatic-styles>
<office:body><office:spreadsheet>
<table:table table:name="Lista de materiales">
 <table:table-column table:number-columns-repeated="4"/>
 <table:table-row><table:table-cell office:value-type="string"><text:p>Item</text:p></table:table-cell><table:table-cell office:value-type="string"><text:p>Código Magnus</text:p></table:table-cell><table:table-cell office:value-type="string"><text:p>Detalle</text:p></table:table-cell><table:table-cell office:value-type="string"><text:p>Cantidad</text:p></table:table-cell></table:table-row>
 <table:table-row><table:table-cell table:style-name="ce1" office:value-type="string"><text:p>1</text:p></table:table-cell><table:table-cell table:style-name="ce1" office:value-type="string"><text:p>AX-M1R</text:p></table:table-cell><table:table-cell table:style-name="ce1" office:value-type="string"><text:p>Auxiliar</text:p></table:table-cell><table:table-cell table:style-name="ce1" office:value-type="float" office:value="1"><text:p>1</text:p></table:table-cell></table:table-row>
 <table:table-row><table:table-cell table:style-name="ce1" office:value-type="string"><text:p>2</text:p></table:table-cell><table:table-cell table:style-name="ce1" office:value-type="string"><text:p>ACA 70 MTC</text:p></table:table-cell><table:table-cell table:style-name="ce1" table:number-columns-repeated="2" office:value-type="string"><text:p>Terminal</text:p></table:table-cell></table:table-row>
 <table:table-row><table:table-cell table:style-name="ce2" office:value-type="string"><text:p>3</text:p></table:table-cell><table:table-cell table:style-name="ce2" office:value-type="string"><text:p>K5</text:p></table:table-cell><table:table-cell table:style-name="ce2" office:value-type="string"><text:p>Contactor</text:p></table:table-cell></table:table-row>
</table:table>
</office:spreadsheet></office:body></office:document-content>"""


def lista_ods(p):
    p.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(p, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/vnd.oasis.opendocument.spreadsheet", compress_type=zipfile.ZIP_STORED)
        z.writestr("content.xml", ODS_CONTENT)
        z.writestr("styles.xml", '<office:document-styles xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"/>')
        z.writestr("META-INF/manifest.xml", "<manifest/>")
    return p


def test_ods_corrige_y_saca_el_amarillo_solo_de_esa_fila(env):
    services, u, docs, _ = env
    p = lista_ods(docs / "TABLEROS/TAB300/TAB300_L1V1R0_01-01-25.ods")
    original = p.read_bytes()
    o = ce.crear_pedido(u["abas@x"], {"items": [item("cambiar", p, 2, "AX-M1R", "AX-M 1R")]})
    o = services.approve(u["ing@x"], o["id"])
    assert o["status"] == "completado", o["result"]
    hoja, filas = bc._leer_ods(p)
    assert filas[1][1][0] == "AX-M 1R"
    assert colores_fila(p, 2) == ["blanco"] * 4                    # fila corregida: sin amarillo
    assert set(colores_fila(p, 3)) == {"amarillo"}                 # otra fila con el MISMO estilo: sigue amarilla
    assert set(colores_fila(p, 4)) == {"naranja"}
    with zipfile.ZipFile(p) as z:
        xml = z.read("content.xml").decode()
    assert "fo:border" in xml and xml.count('fo:background-color="transparent"') == 1     # el estilo nuevo conserva el borde
    o = services.revert(u["sis@x"], o["id"])
    assert p.read_bytes() == original


def test_ods_quitar_en_celdas_repetidas(env):
    services, u, docs, _ = env
    p = lista_ods(docs / "TABLEROS/TAB300/TAB300_L1V1R0_01-01-25.ods")
    o = ce.crear_pedido(u["abas@x"], {"items": [item("quitar", p, 3, "ACA 70 MTC")]})
    o = services.approve(u["ing@x"], o["id"])
    assert o["status"] == "completado", o["result"]
    assert colores_fila(p, 3) == ["blanco"] * 4 and set(colores_fila(p, 2)) == {"amarillo"}


# ---------------------------------------------------------------------------------------------------- lo que ofrece la pantalla
def test_los_recuadros_traen_la_accion_de_cada_fila(env):
    services, u, docs, a = env
    ix = ca.ma.Indice({c: {"codigo": c, "detalle": d} for c, d in MAGNUS.items()})
    filas = [{"obs": "", "familia": "TAB", "producto": "TAB100", "fila": n, "codigo": c, "detalle": d, "cantidad": 1, "archivo": a.name, "carpeta": "",
              "ruta": str(a), "color": "amarillo"} for n, c, d in [(2, "ACA 70 MTC", "Terminal"), (3, "AX-M1R", "Auxiliar"), (5, "CP50", "Caja")]]
    filas.append(dict(filas[0], fila=9, ruta="google:xyz", codigo="CP050"))
    res = ca.analizar(filas, ix)
    tablas = {t["clave"]: t for t in ca.construir_tablas(res["filas"], res["altas"], None, None)}
    q = tablas["quitar"]["acciones"]
    assert q[0]["tipo"] == "quitar" and q[0]["fila"] == 2 and "no" not in q[0]
    assert q[1]["ruta"] == "google:xyz" and "Google Sheets" in q[1]["no"]
    c = tablas["corregir"]["acciones"]
    assert {(x["fila"], x["codigo_nuevo"]) for x in c} == {(3, "AX-M 1R"), (5, "CP050")}
    assert "acciones" not in tablas["ingenieria"]


def test_alta_o_confirmar_escribe_el_codigo_en_todas_las_listas(env):
    services, u, docs, a = env
    b = lista_xlsx(docs / "TABLEROS/TAB200/TAB200_L1V1R0_01-01-25.xlsx", [("1", "", "Rele termico Siemens 3RU2116-1AB0 de 1A", 1, AMARILLO)])
    lista_xlsx(a, [("1", "", "Rele termico Siemens 3RU2116-1AB0 de 1A", 2, AMARILLO)])
    ix = ca.ma.Indice({c: {"codigo": c, "detalle": d} for c, d in MAGNUS.items()})
    filas = [{"obs": "", "familia": "TAB", "producto": p.parent.name, "fila": 2, "codigo": "", "detalle": "Rele termico Siemens 3RU2116-1AB0 de 1A", "cantidad": 1,
              "archivo": p.name, "carpeta": "", "ruta": str(p), "color": "amarillo"} for p in (a, b)]
    res = ca.analizar(filas, ix)
    t = {x["clave"]: x for x in ca.construir_tablas(res["filas"], res["altas"], None, None)}["altas"]
    acc = t["acciones"][0]
    assert acc["multi"] and acc["editable"] and acc["codigo_nuevo"] == "" and {i["ruta"] for i in acc["items"]} == {str(a), str(b)}
    # todavía no está en Magnus: no se puede escribir
    with pytest.raises(ValueError, match="Ninguna"):
        ce.crear_pedido(u["abas@x"], {"items": [dict(i, codigo_nuevo="RT-3RU-1A") for i in acc["items"]]})
    # Abastecimiento lo dio de alta a mano en Magnus y se volvieron a subir las exportaciones
    ca.guardar_indice({c: {"codigo": c, "detalle": d} for c, d in dict(MAGNUS, **{"RT-3RU-1A": "Rele termico 3RU2116-1AB0"}).items()}, {"fuente": "exportaciones"})
    o = ce.crear_pedido(u["abas@x"], {"items": [dict(i, codigo_nuevo="RT-3RU-1A") for i in acc["items"]]})
    assert o["summary"]["files"] == 2
    o = services.approve(u["ing@x"], o["id"])
    assert o["status"] == "completado", o["result"]
    for p in (a, b):
        assert load_workbook(p).active["B2"].value == "RT-3RU-1A" and colores_fila(p, 2) == ["blanco"] * 4


def test_el_detalle_del_pedido_se_exporta_a_excel(env):
    services, u, docs, a = env
    from app import informe_pedido
    o = ce.crear_pedido(u["abas@x"], {"items": [item("quitar", a, 2, "ACA 70 MTC")]})
    o = services.approve(u["ing@x"], o["id"])
    r = informe_pedido.exportar(u["ing@x"], o["id"])
    assert r["name"].endswith("_cruce_con_Magnus.xlsx") and r["base64"]


def test_la_pantalla_tiene_los_botones():
    from pathlib import Path
    html = (Path(__file__).resolve().parent.parent / "app" / "static" / "index.html").read_text(encoding="utf-8")
    assert "data-act=\"cruceamejec\"" in html and "'/api/cruce-amarillos/pedido'" in html and "data-camall" in html
    assert "o.type === 'cruce'" in html
