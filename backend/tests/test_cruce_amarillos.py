"""Cruce de amarillos con Magnus: lectura de las exportaciones reales (compra + venta), búsqueda de códigos escritos distinto, clasificación de cada fila
amarilla, comprobación de las anotaciones de quien revisó la lista, altas sin repetir y la exportación a Excel."""
import base64
import io
import re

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
FILAS_FABRI = [fila("EN AMARILLO PERO EXISTE", "ACA 70 MTC", "Terminal"),
               fila("NO LO ENCONTRE EN MG", "AX-M1R", "Auxiliar para ICM Chint NXM hasta 125A"),
               fila("EN AMARILLO PERO EXISTE", "CP50", "Caja de paso"),
               fila("PONER EN LA LISTA DE MATERIALES", "ACA 70 MTC", "Terminal"),
               fila("PONER EN LA LISTA DE MATERIALES", "NXC-330AC/DC", "Contactor 330A 3P"),
               fila("NO LO ENCONTRE EN MG", "TF60-IP20-W", "Tira LED 60 unid por metro, 12Vcc 4,5W", "P1", 5, 2),
               fila("NO LO ENCONTRE EN MG", "TF60-IP20-W", "Tira LED 60 unid por metro, 12Vcc 4,5W", "P2", 7, 3),
               fila("ENTIENDO QUE ES UN NARANJA PARA INGENIERIA", "K5", "K5"),
               fila("ENTIENDO QUE ES UN NARANJA PARA INGENIERIA", "", "PdS V1 (Falta definir valores)"),
               fila("NO LO ENCONTRE EN MG", "", "Rele con modelo ABC-123 de 12V")]


def test_cruce_completo_decide_sin_mirar_las_anotaciones():
    r = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exports(), "lista": lista(FILAS_FABRI), "comprobar_colores": False})
    acc = [x["accion"] for x in r["filas"]]
    # «ACA 70 MTC» existe igual: se quita el amarillo aunque la anotación diga «poner en la lista». K5 y «falta definir» NO se mandan a Ingeniería por su aspecto: se cruzan como amarillas
    assert acc == [ca.A_QUITAR, ca.A_CAMBIAR, ca.A_CAMBIAR, ca.A_QUITAR, ca.A_ALTA, ca.A_ALTA, ca.A_ALTA, ca.A_ALTA, ca.A_ALTA, ca.A_ALTA]     # sin código -> dar de alta (21/12: sin «confirmar» por parecido)
    assert r["filas"][1]["codigo_a_usar"] == "AX-M 1R" and r["filas"][2]["codigo_a_usar"] == "CP050"
    assert r["totales"]["por_accion"].get(ca.A_ING, 0) == 0
    sin_obs = [[""] + f[1:] for f in FILAS_FABRI]
    r2 = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exports(), "lista": lista(sin_obs), "comprobar_colores": False})
    assert [x["accion"] for x in r2["filas"]] == acc            # las anotaciones no cambian nada
    assert r2["verificacion"] is None


def test_las_anotaciones_solo_se_comparan():
    r = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exports(), "lista": lista(FILAS_FABRI), "comprobar_colores": False})
    ver = [x["veredicto"] for x in r["filas"]]
    assert ver[:7] == ["Coincide", "No coincide", "Coincide a medias", "Coincide", "No coincide", "Coincide", "Coincide"]
    assert r["verificacion"]["con_anotacion"] == 10 and r["verificacion"]["no_coincide"] >= 2
    # el recuadro de anotaciones existe y es aparte
    assert "verificacion" in [t["clave"] for t in r["tablas"]]


def test_una_referencia_leida_como_codigo_es_una_fila_sin_codigo_para_codificar():
    """K5 es la REFERENCIA del circuito, no un código: la fila no tiene código, va con las demás a «Dar de alta» y NO a «Revisar el color»."""
    r = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exports(), "lista": lista([fila("", "K5", "K5")]), "comprobar_colores": False})
    x = r["filas"][0]
    assert x["accion"] == ca.A_ALTA and x["aviso_color"] == "" and x["codigo"] == ""
    assert x["aviso_alta"] == ""                                                   # (21/12) no se explica la referencia: sin código va a dar de alta y listo
    claves = [t["clave"] for t in r["tablas"]]
    assert "revisar_color" not in claves and "confirmar" not in claves          # no hay recuadro de color ni de «confirmar»: todo va a «Dar de alta»
    altas = [t for t in r["tablas"] if t["clave"] == "altas"][0]
    assert altas["total"] == 1 and "Código sugerido (instructivos)" not in altas["cols"] and "Qué dicen los instructivos" not in altas["cols"]


def test_una_fila_sin_codigo_que_dice_a_definir_va_a_codificar_no_a_revisar_el_color():
    r = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exports(),
                     "lista": lista([fila("", "", "PdS V1 (Falta definir Valores de Resistencia y Capacidad)")]), "comprobar_colores": False})
    x = r["filas"][0]
    assert x["accion"] == ca.A_ALTA and x["aviso_color"] == ""
    altas = [t for t in r["tablas"] if t["clave"] == "altas"][0]
    assert altas["total"] == 1 and "a definir" in " ".join(str(c) for c in altas["filas"][0])
    assert "revisar_color" not in [t["clave"] for t in r["tablas"]]


def test_el_codigo_sale_de_codigo_magnus_y_no_de_la_referencia():
    """Lista con columnas Item | Referencia | Detalle | Código Magnus: la fila K5 está pintada de amarillo y no tiene código; el recorrido la había leído como K5 / K5."""
    from openpyxl.styles import PatternFill
    from app.config import settings
    wb = Workbook()
    ws = wb.active
    ws.title = "Lista de materiales"
    ws.append(["Listado de Materiales"])
    ws.append(["Item", "Referencia", "Detalle", "Código Magnus", "Fabricante", "Proveedor", "Cantidad"])
    ws.append([21, "K1", "Pulsador 15mm ACE 1NA verde", "ACA 70 MTC", "ACE", "-", 1])
    ws.append([22, "K5", "Choque 1,3mH 40A", "", "BAW", "-", 1])
    ws.append([23, "K6", "Algo de otra cosa", "CP050", "BAW", "-", 1])
    for fila_ in (3, 4, 5):
        for c in ws[fila_]:
            c.fill = PatternFill("solid", fgColor="FFFFFF00")
    carpeta = settings.docs_root / "FAM" / "P9"
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / "LISTA_L1V1R0.xlsx"
    wb.save(ruta)
    f1, f2, f3 = fila("", "K1", "K1", "P9", 3), fila("", "K5", "K5", "P9", 4), fila("", "K6", "K6", "P9", 5)
    for f in (f1, f2, f3):
        f[9] = str(ruta)
    r = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exports(), "lista": lista([f1, f2, f3])})
    k1, k5, k6 = r["filas"]
    assert (k1["codigo"], k1["accion"]) == ("ACA 70 MTC", ca.A_QUITAR)          # el código sale de «Código Magnus»
    assert (k5["codigo"], k5["detalle"], k5["accion"]) == ("", "Choque 1,3mH 40A", ca.A_ALTA)
    assert (k6["codigo"], k6["accion"]) == ("CP050", ca.A_QUITAR)
    altas = [t for t in r["tablas"] if t["clave"] == "altas"][0]
    cols = altas["cols"]
    fila_alta = dict(zip(cols, altas["filas"][0]))
    assert fila_alta["Código de la lista"].startswith("∅") and fila_alta["Descripción"] == "Choque 1,3mH 40A"     # sin código en la lista: se busca por la descripción
    assert "¿Ya existe en Magnus?" not in fila_alta and "Código parecido en Magnus" not in fila_alta


def test_una_fila_naranja_va_a_ingenieria_solo_por_su_color():
    fo = fila("", "K5", "K5")
    fo.extend([""] * 0)
    pl = lista([fo])
    # planilla con una columna «Color»: la fila naranja no se busca en Magnus
    wb = Workbook()
    ws = wb.active
    ws.append(["Producto", "Fila en la planilla", "Código", "Detalle", "Color", "Archivo (ruta completa)"])
    ws.append(["P1", 4, "ACA 70 MTC", "Terminal", "naranja", ""])
    ws.append(["P1", 5, "ACA 70 MTC", "Terminal", "amarillo", ""])
    b = io.BytesIO()
    wb.save(b)
    pl = {"name": "c.xlsx", "base64": base64.b64encode(b.getvalue()).decode()}
    r = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exports(), "lista": pl, "comprobar_colores": False})
    assert [x["accion"] for x in r["filas"]] == [ca.A_ING, ca.A_QUITAR]


def _lista_con_colores(carpeta, filas_color):
    """Una lista de materiales real (xlsx) con filas pintadas: filas_color = [(código, detalle, color_hex)]."""
    from openpyxl.styles import PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = "Lista de materiales"
    ws.append(["Item", "Código", "Detalle", "Cantidad"])
    for i, (cod, det, hexa) in enumerate(filas_color, 1):
        ws.append([i, cod, det, 1])
        if hexa:
            for c in ws[ws.max_row]:
                c.fill = PatternFill("solid", fgColor=hexa)
    carpeta.mkdir(parents=True, exist_ok=True)
    p = carpeta / "LISTA_L1V1R0.xlsx"
    wb.save(p)
    return p


def test_se_vuelve_a_comprobar_el_color_en_la_lista_original(tmp_path):
    from app.config import settings
    p = _lista_con_colores(settings.docs_root / "FAM" / "P1", [("K5", "K5", "FFFFFF00"), ("Q3", "Q3", "FFFFC000"), ("ACA 70 MTC", "Terminal", "FFFFFF00"), ("BLANCO-1", "Algo", None)])
    filas = [fila("", "K5", "K5", "P1", 2), fila("", "Q3", "Q3", "P1", 3), fila("", "ACA 70 MTC", "Terminal", "P1", 4), fila("", "BLANCO-1", "Algo", "P1", 5)]
    for f in filas:
        f[9] = str(p)
    r = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exports(), "lista": lista(filas)})
    assert r["totales"]["colores"] == {"amarillo": 2, "naranja": 1, "blanco": 1}
    acc = [x["accion"] for x in r["filas"]]
    # K5 está pintada de AMARILLO de verdad: se cruza como amarilla; Q3 es naranja de verdad: Ingeniería
    assert acc == [ca.A_ALTA, ca.A_ING, ca.A_QUITAR, ca.A_ALTA]
    assert any("NARANJA" in a for a in r["avisos"])
    assert "ya está en blanco" in r["filas"][3]["aviso_color"]


def test_no_se_abren_listas_fuera_de_la_carpeta_de_documentos(tmp_path):
    p = _lista_con_colores(tmp_path / "afuera", [("K5", "K5", "FFFFC000")])
    f = fila("", "K5", "K5", "P1", 2)
    f[9] = str(p)
    r = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exports(), "lista": lista([f])})
    assert r["totales"]["colores"] == {"lista que no se pudo abrir": 1}
    assert r["filas"][0]["accion"] == ca.A_ALTA and any("No se pudo comprobar el color" in a for a in r["avisos"])


def test_la_fila_cambio_en_la_lista_original(tmp_path):
    from app.config import settings
    p = _lista_con_colores(settings.docs_root / "FAM" / "P2", [("OTRA-COSA", "Distinta", "FFFFFF00")])
    f = fila("", "K5", "Algo que no está", "P2", 2)
    f[9] = str(p)
    r = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exports(), "lista": lista([f])})
    assert r["totales"]["colores"] == {"la fila cambió": 1}
    assert "cambió en la lista original" in r["filas"][0]["aviso_color"]


# ----------------------------------------------------------------------------------------------- diferencias y recuadros
def test_la_diferencia_se_ve_y_se_explica():
    txt, a, b = ma.diferencia("AX-M1R", "AX-M 1R")
    assert "falta un espacio" in txt and b == [["AX-M", False], [" ", True], ["1R", False]] and a == [["AX-M", False], ["", True], ["1R", False]]
    txt, a, b = ma.diferencia("CP50", "CP050")
    assert "falta un cero" in txt
    txt, a, b = ma.diferencia("ACA 70 MTC ", "ACA 70 MTC")
    assert "espacios al principio o al final" in txt and a[-1] == [" ", True]
    txt, _, _ = ma.diferencia("ACA  70 MTC", "ACA 70 MTC")
    assert "sobra un espacio" in txt
    txt, _, _ = ma.diferencia("aca 70 mtc", "ACA 70 MTC")
    assert "Mayúsculas" in txt
    assert ma.diferencia("X", "X")[0] == "Son idénticos."
    assert ma.visible("A\u00a0B C\x1f") == "A⍽B·C▯"


def test_un_codigo_igual_nunca_se_ofrece_como_correccion():
    """El caso de la pantalla: «ACA 70 MTC» en la lista y en Magnus es lo mismo: no hay nada que corregir."""
    r = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exports(), "lista": lista([fila("poner en la lista", "ACA 70 MTC", "Terminal")]), "comprobar_colores": False})
    assert r["filas"][0]["accion"] == ca.A_QUITAR
    assert [t for t in r["tablas"] if t["clave"] == "corregir"][0]["total"] == 0


def test_sin_parecidos_ni_confirmar_todo_lo_que_no_esta_va_a_dar_de_alta():
    """(21/12) Nico: simple. Si el código no está en Magnus (o la fila no tiene código) se da de alta: no se proponen códigos parecidos ni hay «A confirmar»."""
    ar = ARTS + [("TAM0K9001AA", "Transformador de Aislacion 220/95Vca", "TRAFOS", 900, 0)]
    lec = adj("c.xlsx", export("Compra", ar))
    r = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": [lec], "comprobar_colores": False,
                     "lista": lista([fila("", "TAM0K90001AA", "Transformador distinto texto", "P1", 3), fila("", "XX-2", "Rele con modelo ABC-123 de 12V", "P1", 4),
                                     fila("", "", "Rele con modelo ABC-123 de 12V", "P1", 5)])})
    assert [x["accion"] for x in r["filas"]] == [ca.A_ALTA, ca.A_ALTA, ca.A_ALTA]
    assert not any(x["propuesto"] for x in r["filas"])
    assert all("propuesto" not in a and "parecidos" not in a and "a_confirmar" not in a for a in r["altas"])
    altas_t = [t for t in r["tablas"] if t["clave"] == "altas"][0]
    assert altas_t["cols"] == ["Código de la lista", "Descripción", "En cuántas listas", "Aviso", "Rutas de las listas"]
    assert altas_t["titulo"] == "Dar de alta en Magnus (sin repetir)"


def test_cada_recuadro_tiene_su_excel():
    r = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exports(), "lista": lista(FILAS_FABRI), "comprobar_colores": False})
    claves = [t["clave"] for t in r["tablas"]]
    assert {"corregir", "altas", "quitar", "ingenieria", "verificacion", "dup", "raros"} <= set(claves) and not {"confirmar", "revisar_color"} & set(claves)
    for t in r["tablas"]:
        wb = load_workbook(io.BytesIO(base64.b64decode(t["informe"]["base64"])))
        assert wb.sheetnames and t["informe"]["name"].endswith(".xlsx") and re.fullmatch(r"[A-Za-z0-9 ._-]+", t["informe"]["name"])
        assert wb.active.max_row == t["total"] + 1                       # el Excel trae todas las filas del recuadro
    corr = load_workbook(io.BytesIO(base64.b64decode([t for t in r["tablas"] if t["clave"] == "corregir"][0]["informe"]["base64"]))).active
    assert corr["C2"].value == "AX-M1R" and corr["D2"].value == "AX-M 1R" and "falta un espacio" in corr["E2"].value
    alta = load_workbook(io.BytesIO(base64.b64decode([t for t in r["tablas"] if t["clave"] == "altas"][0]["informe"]["base64"]))).active
    assert [c.value for c in alta[1]][-2:] == ["Código definitivo en Magnus (completar)", "Hecho"]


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
    assert {"Resumen", "Todas las filas", "Dar de alta", "Anotaciones", "Magnus - duplicados"} <= set(wb.sheetnames)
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


# ------------------------------------------------------------------------------------------------------------------ vacíos, espacios, costos, rutas
def _tabla(r, clave):
    return [t for t in r["tablas"] if t["clave"] == clave][0]


def test_toda_celda_vacia_dice_por_que_esta_vacia():
    r = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exports(), "lista": lista([fila("", "", "Algo sin codigo ni parecido XYZ"), fila("", "ZZZ-1", "")]), "comprobar_colores": False})
    celdas = 0
    for t in r["tablas"]:
        for f in t["filas"]:
            for c, v in zip(t["cols"], f):
                if "completar" in c or c == "Hecho":
                    continue
                assert not (v is None or (isinstance(v, str) and not v.strip())), (t["clave"], c)     # nunca en blanco
                if isinstance(v, str) and v.startswith(ca.VACIO):
                    celdas += 1
                    assert len(v) > len(ca.VACIO) + 10                                                 # trae la razón
    assert celdas
    alta = _tabla(r, "altas")
    assert any(v.startswith(ca.VACIO) and "Sin código" in v for f in alta["filas"] for v in f if isinstance(v, str))
    wb = load_workbook(io.BytesIO(base64.b64decode(alta["informe"]["base64"])))                          # el Excel también explica
    assert any(isinstance(c.value, str) and c.value.startswith(ca.VACIO) for row in wb.active.iter_rows(min_row=2) for c in row)


def test_marcar_espacios_solo_marca_lo_que_sobra():
    assert ca.marcar_espacios("ACA 70 MTC") == "ACA 70 MTC"                       # un espacio en el medio es normal
    assert ca.marcar_espacios(" AB") == [[" ", True], ["AB", False]]
    assert ca.marcar_espacios("AB ") == [["AB", False], [" ", True]]
    assert ca.marcar_espacios("A  B") == [["A", False], ["  ", True], ["B", False]]
    s = ca.marcar_espacios("A\u00a0B\u200b")
    assert [x for x in s if x[1]] == [["\u00a0", True], ["▯", True]]


def test_espacios_resaltados_en_pantalla_datos_y_en_excel():
    arts = ARTS + [("LEA  1", "Con dos espacios en el medio", "VARIOS", 5, 1), ("LEB   2", "Con tres espacios en el medio", "VARIOS", 5, 1)]
    exp = [adj("c.xlsx", export("Compra", arts)), adj("v.xlsx", export("Venta", [(c, d, l, p, s) for c, d, l, p, s in arts]))]
    r = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exp, "lista": lista([fila("", "AX-M1R", "Auxiliar")]), "comprobar_colores": False})
    raros = _tabla(r, "raros")
    assert raros["total"] >= 2
    assert all(isinstance(f[0], list) and any(m for _, m in f[0]) for f in raros["filas"])              # segmentos marcados
    wb = load_workbook(io.BytesIO(base64.b64decode(raros["informe"]["base64"])))
    assert all(wb.active.cell(row=i, column=1).fill.fgColor.rgb.endswith("FFFF00") for i in range(2, raros["total"] + 2))
    corr = _tabla(r, "corregir")
    assert any(m for f in corr["filas"] for c in f[2:4] if isinstance(c, list) for _, m in c)


def test_costo_solo_se_marca_cuando_la_venta_es_menor_que_la_compra():
    arts = [("OK-1", "Venta 50% mayor", "X", 100, 1), ("BAJO-1", "Venta menor", "X", 100, 1), ("IGUAL-1", "Venta igual", "X", 100, 1)]
    comp = adj("c.xlsx", export("Compra", arts))
    ven = adj("v.xlsx", export("Venta", [("OK-1", "Venta 50% mayor", "X", 150, 1), ("BAJO-1", "Venta menor", "X", 80, 1), ("IGUAL-1", "Venta igual", "X", 100, 1)]))
    r = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": [comp, ven], "lista": lista([fila("", "OK-1", "x")]), "comprobar_colores": False})
    t = _tabla(r, "ventamenor")
    assert [f[0] for f in t["filas"]] == ["BAJO-1"]
    assert t["filas"][0][4] == 20.0
    assert "ventadist" not in [x["clave"] for x in r["tablas"]]


def test_cada_fila_trae_la_ruta_para_copiarla():
    r = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exports(), "lista": lista([fila("", "ZZZ-1", "Nuevo", prod="P1"), fila("", "ZZZ-1", "Nuevo", prod="P2")]), "comprobar_colores": False})
    alta = _tabla(r, "altas")
    i = alta["cols"].index("Rutas de las listas")
    assert alta["filas"][0][i] == "Z:\\carpeta\\lista.ods"
    assert alta["cols"][-1] == "Rutas de las listas" and "Hecho" not in alta["cols"]              # las columnas para completar quedan solo en el Excel
    q = _tabla(r, "quitar")
    assert q["cols"][-1] == "Archivo (ruta completa)"                                              # la ruta se ve en pantalla (botón «Copiar ruta»)


def test_comprobar_colores_lee_las_listas_en_paralelo(tmp_path, monkeypatch):
    llamadas = []

    def falso(ruta):
        llamadas.append(ruta)
        return [[("Código", None)], [("AB-1", "#FFFF00"), ("algo", None)]]
    monkeypatch.setattr(ca, "_leer_lista", falso)
    monkeypatch.setattr(ca.Path, "is_file", lambda self: True)
    filas = [{"ruta": f"Z:\\p{i % 3}.ods", "fila": 2, "codigo": "AB-1", "detalle": "x"} for i in range(9)]
    res = ca.comprobar_colores(filas)
    assert sorted(set(llamadas)) == ["Z:\\p0.ods", "Z:\\p1.ods", "Z:\\p2.ods"] and len(llamadas) == 3          # cada lista se abre una sola vez
    assert res == {"amarillo": 9} and all(f["color_real"] == "amarillo" for f in filas)


# ------------------------------------------------------------------------------------------------------------------ lista de códigos suelta (reemplaza al viejo «Cruce con Magnus (prueba)»)
def _lista_codigos(filas, cab=True):
    return adj("mis_codigos.xlsx", ([["Código", "Descripción"]] if cab else []) + filas)


def test_lista_de_codigos_suelta_se_cruza_con_los_mismos_recuadros():
    mis = _lista_codigos([["ACA 70 MTC", "Terminal a compresión de aluminio 70mm2"], ["CP50", "Caja de paso"], ["ZZZ-9", "Algo nuevo que no existe"], ["FIN-777", "Ropa de bebé"]])
    r = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exports(), "lista": mis, "lista_tipo": "codigos"})
    assert r["modo"] == "codigos" and r["totales"]["colores"] == {}
    claves = [t["clave"] for t in r["tablas"]]
    assert "ingenieria" not in claves and "revisar_color" not in claves and "verificacion" not in claves
    assert {"quitar", "corregir", "altas", "descdist", "sincosto_lista", "fuera"} <= set(claves)
    assert [x["texto"] for x in r["tarjetas"]][0] == "Ya están en Magnus (nada que hacer)"
    assert "amarillo" not in " ".join(t["titulo"] for t in r["tablas"]).lower()
    for t in r["tablas"]:                                                          # sin columnas de producto ni de ruta de la lista del portal
        assert not {"Producto", "Archivo (ruta completa)", "Rutas de las listas"} & set(t["cols"])
    alta = load_workbook(io.BytesIO(base64.b64decode(_tabla(r, "altas")["informe"]["base64"]))).active
    assert [c.value for c in alta[1]][-2:] == ["Código definitivo en Magnus (completar)", "Hecho"]
    assert _tabla(r, "descdist")["filas"][0][0] == "FIN-777"                  # existe, pero la descripción no se parece
    assert _tabla(r, "altas")["filas"][0][0] == "ZZZ-9"
    fuera = {f[0] for f in _tabla(r, "fuera")["filas"]}
    assert "ACA 70 MTC" not in fuera and "TAM0K9001AA" in fuera                # los de Magnus que tu lista no tiene
    wb = load_workbook(io.BytesIO(base64.b64decode(r["informe"]["base64"])))
    assert wb["Resumen"]["A1"].value.startswith("Cruce con Magnus (lista de códigos)")


def test_lista_de_codigos_sin_encabezado_y_columna_a_mano():
    sin = adj("x.xlsx", [["ACA 70 MTC"], ["ZZZ-9"]])
    r = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exports(), "lista": sin, "lista_tipo": "codigos", "comprobar_colores": True})
    assert r["totales"]["filas"] == 2 and r["totales"]["altas"] == 1
    b = adj("y.xlsx", [["Nº", "Mi artículo"], [1, "ACA 70 MTC"], [2, "ZZZ-9"]])
    r = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exports(), "lista": b, "lista_tipo": "codigos", "columnas": {"codigo": "B"}})
    assert r["totales"]["filas"] == 2 and r["totales"]["altas"] == 1
    with pytest.raises(ValueError):                                              # sin datos (el mensaje se le muestra a la persona)
        ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exports(), "lista": adj("z.xlsx", [["", ""]]), "lista_tipo": "codigos"})


def test_todos_los_codigos_de_las_planillas_reemplazan_al_control_contra_magnus(tmp_path, monkeypatch):
    """La vieja pantalla «Control contra Magnus» comparaba todos los códigos de las planillas y del catálogo: ahora es una opción del Cruce."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    from app import db, engine
    db.init_db()
    con = db.connect()
    con.execute("INSERT INTO catalog(code, desc) VALUES('ZZZ-9', 'Solo en el catálogo del portal')")
    con.commit(); con.close()
    monkeypatch.setattr(engine, "code_usage", lambda root: {"ACA 70 MTC": {"cells": 3, "folders": 2, "desc": "Terminal a compresión de aluminio 70mm2"},
                                                            "CP50": {"cells": 1, "folders": 1, "desc": "Caja de paso"}})
    r = ca.cruce(U, {"fuente": "exportaciones", "exportaciones": exports(), "lista_tipo": "todos"})
    assert r["modo"] == "codigos" and r["origen"] == "todos los códigos de las planillas y del catálogo" and r["totales"]["filas"] == 3
    assert _tabla(r, "altas")["filas"][0][0] == "ZZZ-9"                       # falta en Magnus
    assert _tabla(r, "corregir")["total"] == 1 and "CP50" not in {f[0] for f in _tabla(r, "altas")["filas"]}   # escrito distinto que en Magnus (CP050)
    assert "TAM0K9001AA" in {f[0] for f in _tabla(r, "fuera")["filas"]}       # solo en Magnus, como el viejo control
    assert not any(a for t in r["tablas"] for a in (t["acciones"] or []))     # no hay listas que tocar: solo informa
