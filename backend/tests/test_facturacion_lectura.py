"""Facturación: leer facturas de distintos formatos, el listado de Magnus en distintas formas y la comparación campo por campo. Datos inventados."""
import io
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
pytest.importorskip("pypdfium2")
pytest.importorskip("zxingcpp")

import crear_facturas_prueba as P  # noqa: E402

from app import facturacion_control as C, facturacion_leer as L, facturacion_magnus as M  # noqa: E402

HAY_OCR = bool(L.buscar_tesseract())
con_ocr = pytest.mark.skipif(not HAY_OCR, reason="falta Tesseract (el lector de escaneos)")
AJ = dict(C.AJUSTES, cuit_propio=P.EMPRESA["cuit"])


# ------------------------------------------------------------------ piezas
@pytest.mark.parametrize("t,v", [("1.234,56", 1234.56), ("1,234.56", 1234.56), ("$ 1.234", 1234), ("1234.5", 1234.5), ("-500,00", -500), ("(500,00)", -500), ("500,00-", -500), ("0,00", 0), ("abc", None), ("", None), (None, None), (12.5, 12.5),
                                 ("12.345.678,90", 12345678.90), ("1.000.000", 1000000)])
def test_numeros(t, v):
    assert L.numero(t) == v


@pytest.mark.parametrize("t,v", [("03/11/2026", "2026-11-03"), ("3/11/26", "2026-11-03"), ("2026-11-03", "2026-11-03"), ("03-11-2026", "2026-11-03"), ("03.11.2026", "2026-11-03"), ("31/02/2026", None), ("hola", None), ("", None)])
def test_fechas(t, v):
    assert L.fecha(t) == v


def test_cuit_verifica_el_digito():
    c = P.EMPRESA["cuit"]
    assert L.cuit(c) == L.cuit(L.cuit_lindo(c)) == c
    assert L.cuit(c[:-1] + str((int(c[-1]) + 1) % 10)) is None and L.cuit("123") is None


@pytest.mark.parametrize("t,j", [("902 - Buenos Aires", 902), ("Perc. IIBB CABA", 901), ("Capital Federal", 901), ("Córdoba", 904), ("SANTA FE", 921), ("Pcia. de Bs. As.", 902), ("Santiago del Estero", 922), ("904", 904), ("nada", None)])
def test_jurisdicciones(t, j):
    assert L.jurisdiccion(t) == j


# ------------------------------------------------------------------ facturas
def una(datos, ext=".pdf"):
    return L.leer(datos, ext)["docs"]


@pytest.mark.parametrize("hoja", [P.hoja_arca, P.hoja_sistema])
@pytest.mark.parametrize("qr", [True, False])
def test_lee_todo_de_un_pdf(hoja, qr):
    f = P.factura("bobinas", 1, 5, 880, "2026-11-04", 250000, iibb=("Buenos Aires", 6250), vto="2026-11-19", perc_iva=7500)
    ds = una(P.pdf(f, hoja, qr=qr))
    assert len(ds) == 1
    d = ds[0]
    assert (d["clase"], d["letra"], d["pv"], d["nro"], d["fecha"], d["vto"]) == ("F", "A", 5, 880, "2026-11-04", "2026-11-19")
    assert (d["neto"], d["iva_total"], d["perc_iva"], d["total"]) == (250000, 52500, 7500, 316250) and d["iibb"] == [{"jur": 902, "importe": 6250}] and d["cierra"]
    assert C.completar(d, AJ)["cuit"] == P.PROV["bobinas"][0] and C.a_nombre_de(d, AJ)[0] == "propio"


def test_original_duplicado_y_triplicado_son_una_sola():
    f = P.factura("cables", 1, 3, 1, "2026-11-03", 100)
    ds = una(P.pdf(f, copias=3))
    assert len(ds) == 1 and ds[0]["paginas"] == [1, 2, 3]


@con_ocr
def test_escaneo_torcido_y_sin_qr():
    f = P.factura("limpieza", 1, 1, 612, "2026-11-28", 90000)
    d = una(P.escanear(P.pdf(f, P.hoja_sistema, qr=False), giro=-0.4))[0]
    assert (d["nro"], d["fecha"], d["total"]) == (612, "2026-11-28", 108900) and d["ocr"]


@con_ocr
@pytest.mark.parametrize("vuelta", [90, 180, 270])
def test_escaneo_girado(vuelta):
    f = P.factura("cables", 1, 3, 15240, "2026-11-10", 80000)
    d = una(P.escanear(P.pdf(f), vuelta=vuelta))[0]
    assert (d["nro"], d["total"], d["cuit"]) == (15240, 96800, P.PROV["cables"][0])


@pytest.mark.parametrize("datos,ext", [(b"", ".pdf"), (b"no soy un pdf", ".pdf"), (b"%PDF-1.4\nroto", ".pdf"), (b"xx", ".png"), (b"MZ", ".exe")])
def test_archivos_rotos_avisan_claro(datos, ext):
    with pytest.raises(L.LecturaError):
        L.leer(datos, ext)


def texto(*lineas):
    """Interpreta renglones de texto sueltos (como los daría cualquier PDF): «||» separa columnas."""
    pal = []
    for i, r in enumerate(lineas):
        x = 40.0
        for col in r.split("||"):
            for w in col.split():
                pal.append((w, x, 40.0 + i * 14, x + 5 * len(w), 9))
                x += 5 * len(w) + 4
            x += 60
    return L.interpretar(L.renglones(pal))


PROV, PROPIO = L.cuit_lindo(P.PROV["cables"][0]), L.cuit_lindo(P.EMPRESA["cuit"])


def test_factura_de_sistema_con_otros_titulos():
    d = texto("CABLES DEL CENTRO S.A. || A || FACTURA N° 0003-00015201", "Av. Siempreviva 742 || COD. 01 || Fecha: 03/11/2026", f"C.U.I.T.: {PROV}", "Ing. Brutos: 904-123456-1 || Inicio de actividades: 01/03/1998",
              "Señor(es): SERVELEC S.R.L.", f"C.U.I.T.: {PROPIO} || I.V.A.: Responsable Inscripto", "Cond. de venta: 30 días || Vencimiento: 03/12/2026", "Cable 3x2,5 || 10 || 10.000,00 || 100.000,00",
              "Subtotal || 100.000,00", "I.V.A. 21,00% || 21.000,00", "Perc. IIBB Cba. 3% || 3.000,00", "TOTAL || 124.000,00", "CAE N°: 76451234567890 || Vto. CAE: 13/11/2026")
    assert (d["letra"], d["pv"], d["nro"], d["fecha"], d["vto"]) == ("A", 3, 15201, "2026-11-03", "2026-12-03")
    assert d["cuit"] == P.PROV["cables"][0] and (d["neto"], d["iva_total"], d["total"]) == (100000, 21000, 124000)
    assert d["iibb"] == [{"jur": 904, "importe": 3000}] and d["cierra"]
    assert C.a_nombre_de(d, AJ)[0] == "propio"


def test_vencimiento_del_cae_no_es_el_de_la_factura():
    d = texto("CABLES DEL CENTRO S.A. || A || FACTURA 0003-00015201", f"CUIT: {PROV} || Fecha de Emisión: 03/11/2026", f"Cliente: SERVELEC S.R.L. || CUIT: {PROPIO}", "Importe Neto Gravado: $ || 100,00", "IVA 21%: $ || 21,00", "Importe Total: $ || 121,00",
              "CAE N°: 76451234567890", "Fecha de Vto. de CAE: 13/11/2026")
    assert d["vto"] is None and d["fecha"] == "2026-11-03"


def test_dos_alicuotas_y_dos_percepciones():
    d = texto("CABLES DEL CENTRO S.A. || A || FACTURA 0003-00015299", f"CUIT: {PROV} || Fecha de Emisión: 03/11/2026", f"Cliente: SERVELEC S.R.L. || CUIT: {PROPIO}", "Importe Neto Gravado: $ || 2.000,00", "IVA 21%: $ || 210,00", "IVA 10.5%: $ || 105,00",
              "Percepción IIBB Buenos Aires || 40,00", "Percepción IIBB CABA || 30,00", "Percepción IVA RG 2408 || 60,00", "Importe Total: $ || 2.445,00")
    assert d["iva"] == {"21": 210, "10.5": 105} and d["perc_iva"] == 60 and {x["jur"]: x["importe"] for x in d["iibb"]} == {902: 40, 901: 30} and d["cierra"]


@pytest.mark.parametrize("renglon,campo,valor", [
    ("I.V.A. 21,00% || 21.000,00", "iva", {"21": 21000}), ("IVA 21% 21.000,00", "iva", {"21": 21000}), ("I.V.A. Inscripto 21,00 % || 210,00", "iva", {"21": 210}), ("IVA (21%) || 1.000,00", "iva", {"21": 1000}), ("IVA 10,5 % 100,00", "iva", {"10.5": 100}),
    ("21% IVA || 1.000,00", "iva", {"21": 1000}), ("I.V.A.: Responsable Inscripto", "iva_total", None), ("Perc.IIBB Pcia.Bs.As. 2,5% || 40,00", "iibb", [{"jur": 902, "importe": 40}]),
    ("PERCEPCION ING. BRUTOS CBA 3% 40,00", "iibb", [{"jur": 904, "importe": 40}]), ("Percep. I.I.B.B. C.A.B.A. || 40,00", "iibb", [{"jur": 901, "importe": 40}]), ("Per/Ret Ingresos Brutos Córdoba 40,00", "iibb", [{"jur": 904, "importe": 40}]),
    ("Percepción IIBB 40,00", "iibb", [{"jur": None, "importe": 40}]), ("Perc. IVA 3% || 90,00", "perc_iva", 90), ("Neto Gravado 21% || 100,00", "neto", 100), ("TOTAL $ 1.200,00", "total", 1200), ("TOTAL A PAGAR || $1,234.56", "total", 1234.56),
    ("Total unidades 12,00", "total", None)])
def test_titulos_de_importes_de_distintos_sistemas(renglon, campo, valor):
    assert texto("EMPRESA S.A. || A || FACTURA 0003-00015201", renglon, "10 || 5,55")[campo] == valor


def test_fechas_e_importes_debajo_de_sus_titulos():
    d = texto("CABLES DEL CENTRO S.A. || A || FACTURA", f"CUIT {PROV} || N° 0003-00015201", f"Señores: SERVELEC S.R.L. || CUIT: {PROPIO} || IVA: RI", "FECHA || VENCIMIENTO || COND. VENTA", "03/11/2026 || 03/12/2026 || 30 DIAS",
              "NETO GRAVADO || IVA 21% || PERC. IIBB CBA || TOTAL", "100.000,00 || 21.000,00 || 3.000,00 || 124.000,00")
    assert (d["letra"], d["fecha"], d["vto"], d["neto"], d["iva_total"], d["total"], d["iibb"], d["cierra"]) == ("A", "2026-11-03", "2026-12-03", 100000, 21000, 124000, [{"jur": 904, "importe": 3000}], True)


def test_servicios_con_dos_vencimientos_toman_el_primero():
    d = texto("ENERGIA SA || Liquidación de servicios", "Factura B 0040-00990001", f"CUIT: {PROV}", "Fecha de emisión 01/11/2026", "Cliente: SERVELEC S.R.L.", "1er Vencimiento 15/11/2026 || $ 142.780,00", "2do Vencimiento 25/11/2026 || $ 144.000,00", "TOTAL A PAGAR || $ 142.780,00")
    assert (d["letra"], d["nro"], d["vto"], d["total"]) == ("B", 990001, "2026-11-15", 142780)


def test_factura_en_dolares():
    d = texto("CABLES DEL CENTRO S.A. || A || FACTURA N° 0003-00015201 || Fecha 03/11/2026", f"CUIT {PROV}", "Cliente: SERVELEC S.R.L.", "Moneda: DOLAR ESTADOUNIDENSE || Tipo de cambio: 1.450,50", "Subtotal U$S || 100,00", "IVA 21% || 21,00", "TOTAL U$S || 121,00")
    assert d["moneda"] == "DOL" and d["total"] == 121


def test_remito_y_recibo_no_son_facturas():
    d = texto("CABLES DEL CENTRO S.A. || X || RECIBO 0001-00000033", f"CUIT: {PROV} || Fecha: 03/11/2026", "Recibí de SERVELEC S.R.L. la suma de $ 1.000,00")
    assert d["clase"] != "F"


# ------------------------------------------------------------------ listado de Magnus
def csv(*filas, sep=";"):
    return ("\r\n".join(sep.join(f) for f in filas)).encode("cp1252")


CAB = ("Cpbte", "Tipo", "Número", "F. Emisión", "F. Vto.", "C.U.I.T.", "Proveedor", "Neto", "IVA", "IIBB CABA", "IIBB Bs As", "Total")


def test_csv_con_una_columna_de_iibb_por_jurisdiccion():
    r = M.leer("e.csv", csv(("Listado de compras",), (), CAB, ("32", "FAC A", "0003-00015201", "03/11/2026", "03/12/2026", PROV, "Cables Ñandú", "100.000,00", "21.000,00", "0,00", "2.500,00", "123.500,00"), ("", "", "", "", "", "", "TOTAL", "", "", "", "", "123.500,00")))
    assert len(r["facturas"]) == 1
    f = r["facturas"][0]
    assert (f["codigo"], f["pv"], f["nro"], f["fecha"], f["vto"], f["razon"], f["neto"], f["total"]) == (32, 3, 15201, "2026-11-03", "2026-12-03", "Cables Ñandú", 100000, 123500)
    assert f["iibb"] == [{"jur": 902, "importe": 2500}] and "iibb" in r["tiene"]


@pytest.mark.parametrize("nombre", ["export.xls", "export.html", "export.htm"])
def test_export_que_en_realidad_es_una_pagina_web(nombre):
    def fila(tag, xs):
        return "<tr>" + "".join(f"<{tag}>{x}</{tag}>" for x in xs) + "</tr>"
    t = "<html><body><table>" + fila("th", CAB) + fila("td", ("32", "FAC A", "0003-00015201", "03/11/2026", "03/12/2026", PROV, "Cables", "100.000,00", "21.000,00", "0,00", "2.500,00", "123.500,00")) + "</table></body></html>"
    f = M.leer(nombre, t.encode("cp1252"))["facturas"][0]
    assert (f["codigo"], f["nro"], f["cuit"], f["total"], f["iibb"]) == (32, 15201, L.cuit(PROV), 123500, [{"jur": 902, "importe": 2500}])


def test_punto_de_venta_y_numero_en_columnas_separadas_y_numeros_de_excel():
    import datetime as dt
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Código Comprobante", "Letra", "Pto. Venta", "Nro", "Fecha", "CUIT", "Razón Social", "Neto Gravado", "IVA 21%", "Total"])
    ws.append([36, "B", 2, 7050, dt.datetime(2026, 11, 13), int(P.PROV["flete"][0]), "Transporte", 0, 0, 12100])
    b = io.BytesIO()
    wb.save(b)
    f = M.leer("e.xlsx", b.getvalue())["facturas"][0]
    assert (f["codigo"], f["letra"], f["pv"], f["nro"], f["fecha"], f["cuit"], f["total"]) == (36, "B", 2, 7050, "2026-11-13", P.PROV["flete"][0], 12100)


def test_una_factura_en_varios_renglones_se_junta_y_no_figura_repetida():
    base = ("32", "FAC A", "0003-00015201", "03/11/2026", "03/12/2026", PROV, "Cables")
    r = M.leer("e.csv", csv(CAB, base + ("60.000,00", "12.600,00", "0", "0", "72.600,00"), base + ("40.000,00", "8.400,00", "0", "0", "48.400,00")))
    assert len(r["facturas"]) == 1
    f = r["facturas"][0]
    assert (f["neto"], f["iva_total"], f["total"], f["veces"]) == (100000, 21000, 121000, 1)


def test_columnas_a_mano():
    c = csv(("A1", "B1", "C1", "D1", "E1"), ("32", "0003-00015201", "03/11/2026", PROV, "121,00"))
    r = M.leer("e.csv", c, {"codigo": "A", "nro": "B", "fecha": "C", "cuit": "d1", "total": "E"})
    f = r["facturas"][0]
    assert (f["codigo"], f["nro"], f["cuit"], f["total"]) == (32, 15201, P.PROV["cables"][0], 121)


@pytest.mark.parametrize("nombre,datos", [("e.xlsx", b""), ("e.xlsx", b"PK\x03\x04roto"), ("e.csv", b"\x00\x01\x02"), ("e.pdf", b"%PDF-1.4"), ("e.csv", b"hola")])
def test_listados_que_no_sirven(nombre, datos):
    with pytest.raises(ValueError):
        M.leer(nombre, datos)


# ------------------------------------------------------------------ comparación
def magnus(f, **c):
    d = {"clase": "NC" if f["cod"] in (3, 8, 13) else "F", "letra": f["letra"], "pv": f["pv"], "nro": f["nro"], "codigo": 32, "fecha": f["fecha"], "vto": f["vto"], "cuit": f["cuit"], "razon": f["razon"], "neto": f["neto"], "iva": {"21": f["iva"]} if f["iva"] else {},
         "iva_total": f["iva"], "iibb": [{"jur": L.jurisdiccion(f["iibb"][0]), "importe": f["iibb"][1]}] if f["iibb"] else [], "perc_iva": f["perc_iva"], "total": f["total"], "veces": 1, "filas": [2], "moneda": "PES"}
    d.update(c)
    return d


def cruce(ms, fs, **aj):
    tiene = {"codigo", "fecha", "vto", "cuit", "neto", "iva_total", "iva", "iibb", "jur", "total", "perc_iva"}
    ar = [{"rel": f"{i}.pdf", "nombre": f"{i}.pdf", "docs": una(P.pdf(f)), "error": "", "sin_ocr": 0} for i, f in enumerate(fs)]
    return C.cruzar({"facturas": ms, "tiene": tiene, "avisos": []}, ar, dict(AJ, **aj), "2026-11")["items"]


F1 = P.factura("cables", 1, 3, 15201, "2026-11-03", 100000, iibb=("Córdoba", 3000), vto="2026-12-03")


@pytest.mark.parametrize("cambio,campo", [({"fecha": "2026-11-04"}, "fecha"), ({"vto": None}, "vto"), ({"codigo": 36}, "codigo"), ({"iibb": []}, "iibb"), ({"iibb": [{"jur": 904, "importe": 300}]}, "iibb"), ({"neto": 90000}, "neto"),
                                          ({"iva": {"10.5": 21000}}, "iva"), ({"iva": {"21": 20000}, "iva_total": 20000}, "iva"), ({"total": 1000}, "total"), ({"pv": 4}, "numero"), ({"perc_iva": 500}, "perc_iva")])
def test_cada_error_de_carga_se_detecta(cambio, campo):
    x = cruce([magnus(F1, **cambio)], [F1])
    assert len(x) == 1 and x[0]["estado"] == "mal_cargada" and campo in x[0]["mal"]


def test_bien_cargada_y_redondeo():
    assert cruce([magnus(F1)], [F1])[0]["estado"] == "ok"
    assert cruce([magnus(F1, iva={"21": 21000.4}, iva_total=21000.4, total=124000.4)], [F1])[0]["estado"] == "ok"


def test_numero_mal_tipeado_se_reconoce_como_la_misma():
    x = cruce([magnus(F1, nro=15210)], [F1])
    assert [(i["estado"], i["mal"]) for i in x] == [("mal_cargada", ["numero"])]


def test_nota_de_credito_y_factura_con_el_mismo_numero_no_se_mezclan():
    n = P.factura("cables", 3, 3, 15201, "2026-11-22", 10000)
    x = cruce([magnus(F1), magnus(n, total=-n["total"], neto=-n["neto"], iva={"21": -n["iva"]}, iva_total=-n["iva"], codigo=40)], [n, F1])
    assert [i["estado"] for i in x] == ["ok", "ok"]


def test_a_nombre_de_otra_empresa_corresponde_36():
    d = una(P.pdf(F1))[0]
    d["receptor"].update(doc_tipo=80, doc_nro=P.PROV["luz"][0], cf=False)
    assert C.a_nombre_de(d, AJ)[0] == "otro"
    c = next(x for x in C.comparar(magnus(F1), d, AJ) if x["campo"] == "codigo")
    assert c["estado"] == "mal" and c["factura"] == "36"


def test_repetida_en_la_carpeta_se_avisa_una_sola_vez():
    x = cruce([magnus(F1)], [F1, F1])
    assert len(x) == 1 and x[0]["estado"] == "ok" and len(x[0]["otras_copias"]) == 1


def test_mismo_numero_de_distintos_proveedores():
    otra = P.factura("chapa", 1, 3, 15201, "2026-11-08", 5000)
    x = cruce([magnus(F1)], [F1, otra])
    assert sorted(i["estado"] for i in x) == ["falta_cargar", "ok"]
