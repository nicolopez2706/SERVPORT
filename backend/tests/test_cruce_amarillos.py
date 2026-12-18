"""Cruce de amarillos con Magnus: lectura de las exportaciones reales (compra + venta), búsqueda de códigos escritos distinto, clasificación de cada fila
amarilla, comprobación de las anotaciones de quien revisó la lista, altas sin repetir y la exportación a Excel."""
import base64
import io

import pytest
from openpyxl import Workbook, load_workbook

from app import cruce_amarillos as ca
from app import magnus_articulos as ma
from app.permissions import PermissionDenied

U = {"role": "Sistemas", "name": "Prueba", "email": "p@servelec.test"}
CAB = ["", "Linea", "Sub Linea", "Sub Rubro", "Rubro", "Cod. Artículo", "Detalle Artículo", "Cod. Prov. Habitual", "Razón Social Prov. Habitual", "Estado Proveed",
       "Existencia", "Real", "Moneda", "Cotización"]


def export(tipo, arts, fecha="18/12/2026 - 13:31"):
    """Una exportación con el aspecto de la real: empresa y fecha arriba, título, encabezado en la fila 6, después los artículos."""
    ws_rows = [["Servelec SRL", fecha], [], [], ["", "", "INVENTARIO DE ARTÍCULOS VALORIZADO"], [], CAB + [f"Costo Unitario {tipo}", "Empaque"]]
    for cod, det, linea, costo, stock in arts:
        ws_rows.append(["", linea, "", "", "", cod, det, 0, "", "Habilitado", stock, stock, "$", 1, costo, ""])
    return ws_rows


def adj(nombre, filas):
    wb = Workbook()
    ws = wb.active
    for f in filas:
        ws.append(f)
    b = io.BytesIO()
    wb.save(b)
    return {"name": nombre, "base64": base64.b64encode(b.getvalue()).decode()}


ARTS = [("ACA 70 MTC", "Terminal a compresión de aluminio 70mm2", "TERMINALES", 100, 5), ("CP050", "Caja de paso estanca IP56 100x150x80", "CAJAS", 50, 0),
        ("AX-M 1R", "Auxiliar para ICM Chint NXM hasta 125A", "AUXILIARES", 0, 3), ("ACC 2.5/1 MTC", "Terminal compresión cobre 2,50 MM2", "TERMINALES", 10, 0),
        ("ACC 25/1 MTC", "Terminal compresión cobre 25 MM2", "TERMINALES", 30, 0), ("GUA-0,63-1A", "GUARDAMOTOR - Reg: 0,63 - 1A - Icu: 100kA, Cod.NS2-25X 0,63-1A", "GUARDAMOTORES", 80, 1),
        ("FIN-777", "Rele con modelo ABC-123 de 12V", "RELES", 40, 0), ("TAM0K9001AA", "Transformador de Aislacion 220/95Vca", "TRAFOS", 900, 0)]


def exports():
    compra = [(c, d, l, p, s) for c, d, l, p, s in ARTS]
    venta = [(c, d, l, round(p * 1.02, 4), s) for c, d, l, p, s in ARTS]
    return [adj("compra.xlsx", export("Compra", compra)), adj("venta.xlsx", export("Venta", venta))]


def lista(filas):
    cab = ["Observacion", "Familia", "Producto", "Fila en la planilla", "Código", "Detalle", "Cantidad", "Archivo", "Carpeta del producto (ruta completa)", "Archivo (ruta completa)"]
    return adj("amarillos.xlsx", [cab] + [list(f) + [""] * (10 - len(f)) for f in filas])


def fila(obs, cod, det, prod="P1", n=1, cant=1):
    return [obs, "FAM", prod, n, cod, det, cant, "lista.ods", "Z:\\carpeta", "Z:\\carpeta\\lista.ods"]


def fichas():
    lecturas = [ma.leer_exportacion(ma.filas_de_archivo_prueba(e), e["name"]) if False else None for e in []]
    return lecturas


def indice():
    import tempfile
    from pathlib import Path
    lecs = []
    for e in exports():
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.xlsx"
            p.write_bytes(base64.b64decode(e["base64"]))
            lecs.append(ma.leer_exportacion(ma.filas_de_archivo(p), e["name"]))
    f, _ = ma.juntar(lecs)
    return ma.Indice(f)


# ---------------------------------------------------------------------------------------------------------------- lectura
def test_exportacion_real_compra_y_venta_se_juntan():
    ix = indice()
    f = ix.fichas["ACA 70 MTC"]
    assert f["costo_compra"] == 100 and f["costo_venta"] == 102 and f["existencia"] == 5 and f["linea"] == "TERMINALES"
    assert len(ix) == len(ARTS)


def test_exportacion_sin_encabezado_conocido_da_error_claro():
    with pytest.raises(ma.ExportError, match="Cod. Artículo"):
        ma.leer_exportacion([["a", "b"], [1, 2]], "raro.xls")


def test_fecha_y_tipo_de_la_exportacion():
    lec = ma.leer_exportacion(export("Venta", ARTS[:1]), "v.xlsx")
    assert lec["tipo"] == "venta" and lec["fecha"].startswith("18/12/2026")


# --------------------------------------------------------------------------------------------------------------- búsqueda
def test_niveles_de_busqueda():
    ix = indice()
    assert ix.buscar("ACA 70 MTC")["nivel"] == "exacto"
    assert ix.buscar("  aca  70 mtc ")["nivel"] == "recortado"
    b = ix.buscar("ACA70MTC")
    assert b["nivel"] == "formato" and b["codigos"] == ["ACA 70 MTC"]
    assert ix.buscar("AX-M1R")["codigos"] == ["AX-M 1R"]
    b = ix.buscar("CP50")
    assert b["nivel"] == "ceros" and b["codigos"] == ["CP050"]
    assert ix.buscar("NO-EXISTE-999")["nivel"] == "none"


def test_el_punto_y_la_barra_distinguen_articulos():
    """«ACC 2.5/1 MTC» y «ACC 25/1 MTC» son artículos distintos: no se confunden ni se marcan como duplicados."""
    ix = indice()
    assert ix.buscar("ACC 2.5/1 MTC")["codigos"] == ["ACC 2.5/1 MTC"]
    assert ix.buscar("ACC2.5/1MTC")["codigos"] == ["ACC 2.5/1 MTC"]
    assert not ix.calidad()["duplicados"]


def test_codigo_dentro_de_la_descripcion():
    ix = indice()
    b = ix.buscar("NS2-25X 0,63-1A")
    assert b["nivel"] == "en_detalle" and b["codigos"] == ["GUA-0,63-1A"]


def test_parecido_exige_los_mismos_valores():
    """Un guardamotor de 4-6,3 A NO es el de 0,63-1 A aunque la descripción se parezca casi toda."""
    ix = indice()
    b = ix.buscar("XX-1", "GUARDAMOTOR - Reg: 4 - 6,3A - Icu: 100kA, Cod. NS2-25X 4-6,3A")
    assert b["nivel"] == "none"
    b = ix.buscar("XX-2", "Rele con modelo ABC-123 de 12V")
    assert b["nivel"] == "parecido" and b["codigos"] == ["FIN-777"]


def test_casi_es_solo_una_pista():
    ix = indice()
    assert ix.casi("TAM0K90001AA") == ["TAM0K9001AA"]
    assert ix.buscar("TAM0K90001AA")["nivel"] == "none"       # no decide por sí solo


def test_calidad_del_catalogo():
    arts = [("AB-1 X", "Algo 10mm", "L", 5, 0), ("AB1X", "Algo 10mm", "L", 5, 0), ("SINCOSTO", "Algo", "L", 0, 7), ("  ESPACIO", "Otro", "L", 1, 0)]
    lec = ma.leer_exportacion(export("Compra", arts), "c.xlsx")
    ix = ma.Indice(ma.juntar([lec])[0])
    q = ix.calidad()
    assert [(d["codigo_a"], d["codigo_b"]) for d in q["duplicados"]] == [("AB-1 X", "AB1X")]
    assert [d["codigo"] for d in q["stock_sin_costo"]] == ["SINCOSTO"]
    assert [d["codigo"] for d in q["espacios_extremos"]] == ["  ESPACIO"]


# ---------------------------------------------------------------------------------------------------------- clasificación
def test_cruce_completo_acciones_y_verificacion():
    filas = [fila("EN AMARILLO PERO EXISTE", "ACA 70 MTC", "Terminal"),
             fila("NO LO ENCONTRE EN MG", "AX-M1R", "Auxiliar para ICM Chint NXM hasta 125A"),
             fila("EN AMARILLO PERO EXISTE", "CP50", "Caja de paso"),
             fila("PONER EN LA LISTA DE MATERIALES", "ACA 70 MTC", "Terminal"),
             fila("PONER EN LA LISTA DE MATERIALES", "NXC-330AC/DC", "Contactor 330A 3P"),
             fila("NO LO ENCONTRE EN MG", "TF60-IP20-W", "Tira LED 60 unid por metro, 12Vcc 4,5W", "P1", 5, 2),
             fila("NO LO ENCONTRE EN MG", "TF60-IP20-W", "Tira LED 60 unid por metro, 12Vcc 4,5W", "P2", 7, 3),
             fila("ENTIENDO QUE ES UN NARANJA PARA INGENIERIA", "K5", "K5"),
             fila("ENTIENDO QUE ES UN NARANJA PARA INGENIERIA", "", "PdS V1 (Falta definir valores)"),
             fila("NO LO ENCONTRE EN MG", "", "Rele con modelo ABC-123 de 12V")]
    r = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exports(), "lista": lista(filas)})
    acc = [x["accion"] for x in r["filas"]]
    assert acc == [ca.A_QUITAR, ca.A_CAMBIAR, ca.A_CAMBIAR, ca.A_PONER, ca.A_ALTA, ca.A_ALTA, ca.A_ALTA, ca.A_ING, ca.A_ING, ca.A_CONFIRMAR]
    assert r["filas"][1]["codigo_a_usar"] == "AX-M 1R" and r["filas"][2]["codigo_a_usar"] == "CP050"
    # lo que dijo Fabri contra lo que dice Magnus
    ver = [x["veredicto"] for x in r["filas"]]
    assert ver == ["Coincide", "No coincide", "Coincide a medias", "Coincide", "No coincide", "Coincide", "Coincide", "Coincide", "Coincide", "A confirmar"]
    assert r["verificacion"] == {"con_anotacion": 10, "coincide": 6, "a_medias": 1, "no_coincide": 2, "a_confirmar": 1}
    # el artículo que está en dos listas se da de alta una sola vez
    tira = [a for a in r["altas"] if a["codigo"] == "TF60-IP20-W"]
    assert len(tira) == 1 and tira[0]["en_listas"] == 2 and tira[0]["cantidad"] == 5 and tira[0]["productos"] == ["P1", "P2"]
    assert r["totales"]["altas"] == 2                         # la tira LED y NXC-330AC/DC


def test_sin_anotaciones_tambien_funciona_y_avisa_del_costo():
    filas = [fila("", "ACA 70 MTC", "Terminal"), fila("", "FIN-777", "Rele")]
    ar = [a for a in ARTS if a[0] != "FIN-777"] + [("FIN-777", "Rele con modelo ABC-123 de 12V", "RELES", 0, 0)]
    comp = adj("c.xlsx", export("Compra", ar))
    r = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": [comp], "lista": lista(filas)})
    assert [x["accion"] for x in r["filas"]] == [ca.A_QUITAR, ca.A_QUITAR]
    assert r["verificacion"] is None
    assert any("costo de venta" in a for a in r["avisos"])
    assert "Sin costo cargado en Magnus" in r["filas"][1]["avisos"]


def test_excel_de_resultado():
    r = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exports(), "lista": lista([fila("NO LO ENCONTRE EN MG", "ZZZ-1", "Algo nuevo")])})
    wb = load_workbook(io.BytesIO(base64.b64decode(r["informe"]["base64"])))
    assert {"Resumen", "Todas las filas", "Dar de alta", "Verificación de anotaciones", "Magnus - duplicados"} <= set(wb.sheetnames)
    assert wb["Dar de alta"]["A2"].value == "ZZZ-1"
    assert "_filas" not in r and "_altas" not in r


# ------------------------------------------------------------------------------------------------------------------ fuentes
def test_la_ultima_exportacion_queda_guardada_y_se_puede_reusar():
    lst = lista([fila("", "ACA 70 MTC", "Terminal")])
    assert ca.estado(U)["guardado"] is None
    ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exports(), "lista": lst})
    assert ca.estado(U)["guardado"]["archivos"][0]["tipo"] in ("compra", "venta")
    r = ca.cruce(U, {"fuente": "guardado", "lista": lst})
    assert r["filas"][0]["accion"] == ca.A_QUITAR and any("foto" in a for a in r["avisos"])


def test_sin_nada_guardado_pide_las_exportaciones():
    with pytest.raises(ca.CruceAmarillosError, match="subí las exportaciones"):
        ca.cruce(U, {"fuente": "guardado", "lista": lista([fila("", "A", "B")])})


def test_la_api_todavia_no_esta_y_lo_dice():
    with pytest.raises(ca.CruceAmarillosError, match="API de Magnus todavía no está disponible"):
        ca.cruce(U, {"fuente": "api", "lista": lista([fila("", "A", "B")])})


def test_con_la_api_un_codigo_no_visto_nunca_se_declara_inexistente(monkeypatch):
    from app import magnus_api
    monkeypatch.setattr(magnus_api, "leer_articulos", lambda: {"ACA 70 MTC": {"codigo": "ACA 70 MTC", "detalle": "Terminal", "fuente": "api"}}, raising=False)
    r = ca.cruce(U, {"fuente": "api", "lista": lista([fila("", "ACA 70 MTC", "Terminal"), fila("", "NO-ESTA", "Cosa rara de 7mm")])})
    assert [x["accion"] for x in r["filas"]] == [ca.A_QUITAR, ca.A_NOVISTO]
    assert r["calidad"] is None and any("mostrar en web" in a for a in r["avisos"])


def test_exportacion_equivocada_da_error_claro():
    with pytest.raises(ca.CruceAmarillosError, match="no encontré el encabezado"):
        ca.cruce(U, {"fuente": "exportaciones", "exportaciones": [adj("otra.xlsx", [["Código", "Precio"], ["A", 1]])], "lista": lista([fila("", "A", "B")])})


def test_planilla_de_amarillos_equivocada():
    with pytest.raises(ca.CruceAmarillosError, match="«Código» y «Detalle»"):
        ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exports(), "lista": adj("x.xlsx", [["a", "b"], [1, 2]])})


def test_sin_permiso_no_cruza():
    with pytest.raises(PermissionDenied):
        ca.cruce({"role": "Administración", "name": "x", "email": "x"}, {"fuente": "guardado"})


def test_las_filas_del_portal_estan_apagadas_por_defecto():
    ex = exports()
    with pytest.raises(ca.CruceAmarillosError, match="EXPORTAR_LISTAS"):
        ca.cruce(U, {"fuente": "exportaciones", "exportaciones": ex})


def test_categoria_de_las_anotaciones_de_fabri():
    c = ca.categoria_obs
    assert c("EN AMARILLO PERO EXISTE") == "existe" and c("NO LO ENCONTRE EN MG") == "no_encontrado"
    assert c("ENTIENDO QUE ES UN NARANJA PARA INGENIERIA") == "naranja" and c("PONER EN LA LISTA DE MATERIALES") == "poner"
    assert c("ESTE TENIA ESPACIOS ENTRE MEDIO (AHORA EL CODIGO QUE DEJE PUESTO ES EL CORRECTO) HABRIA QUE PONERLE EN LA LISTA DE MATERIALES") == "espacios"
    assert c("") is None
