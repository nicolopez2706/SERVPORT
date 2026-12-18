"""Cruce con Magnus (fase de prueba): faltantes, códigos de Magnus sin precio, columnas detectadas o indicadas a mano."""
import base64
import io

import pytest
from openpyxl import Workbook, load_workbook

from app import cruce_magnus
from app.cruce_magnus import CruceError, _precio, cruzar


def adj(nombre, filas):
    wb = Workbook()
    ws = wb.active
    for f in filas:
        ws.append(f)
    b = io.BytesIO()
    wb.save(b)
    return {"name": nombre, "base64": base64.b64encode(b.getvalue()).decode()}


def csv_adj(nombre, texto):
    return {"name": nombre, "base64": base64.b64encode(texto.encode("cp1252")).decode()}


MAG = adj("magnus.xlsx", [["Exportación de artículos vigentes"], [], ["Código", "Descripción", "Precio", "Estado"],
                          ["AA1", "uno", 10.5, "Vigente"], ["AA2", "dos", None, "Vigente"], ["AA3", "tres", "0,00", "Vigente"],
                          ["AA4", "cuatro", "1.234,56", "Vigente"], ["AA5", "viejo", 5, "Baja"], ["  aa6 ", "seis", 7, "Vigente"], ["AA1", "repetido", 1, "Vigente"]])
MIO = adj("mios.xlsx", [["Código", "Descripción"], ["AA1", "uno"], ["AA2", "dos distinta"], ["ZZ9", "no está"], ["AA6", "seis"], ["AA6", "dup"]])


def test_cruce_basico():
    r = cruzar(MAG, MIO)
    t = r["totales"]
    assert [x["codigo"] for x in r["faltan_en_magnus"]] == ["ZZ9"]
    assert sorted(x["codigo"] for x in r["solo_en_magnus"]) == ["AA3", "AA4"]
    assert sorted(x["codigo"] for x in r["sin_precio"]) == ["AA2", "AA3"]
    assert {x["codigo"]: x["en_mi_lista"] for x in r["sin_precio"]} == {"AA2": True, "AA3": False}
    assert t["no_vigentes_descartados"] == 1 and t["repetidos_magnus"] == 1 and t["repetidos_mios"] == 1
    assert [x["codigo"] for x in r["descripcion_distinta"]] == ["AA2"]
    assert r["prueba"] is True and r["fila_encabezado_magnus"] == 3
    assert r["columnas"]["magnus_precio"].startswith("C")


def test_lista_propia_sin_encabezado_usa_la_primera_columna():
    r = cruzar(MAG, adj("l.xlsx", [["AA1"], ["QQ1"], ["QQ2"]]))
    assert sorted(x["codigo"] for x in r["faltan_en_magnus"]) == ["QQ1", "QQ2"]
    assert "sin encabezado" in r["columnas"]["mio_codigo"]


def test_csv_con_punto_y_coma_y_columnas_a_mano():
    magnus = csv_adj("m.csv", "Artículo;Importe neto;Lo que sea\nAA1;12,5;x\nAA2;;y\nAA3;0;z\n")
    mio = csv_adj("p.csv", "mis\nAA1\nAA9\n")
    with pytest.raises(CruceError, match="columna de codigo|columna de código|columna de"):
        cruzar(csv_adj("m.csv", "uno;dos\n1;2\n"), mio)
    r = cruzar(magnus, mio, {"magnus_precio": "B"})
    assert sorted(x["codigo"] for x in r["sin_precio"]) == ["AA2", "AA3"]
    assert [x["codigo"] for x in r["faltan_en_magnus"]] == ["AA9"]


def test_sin_columna_de_precio_avisa_y_no_inventa():
    r = cruzar(adj("m.xlsx", [["Código", "Descripción"], ["AA1", "uno"]]), adj("p.xlsx", [["Código"], ["AA1"]]))
    assert r["sin_precio"] == [] and any("precio" in a for a in r["avisos"])


@pytest.mark.parametrize("v,esperado", [("1.234,56", 1234.56), ("1,234.56", 1234.56), ("$ 12,5", 12.5), (0, None), ("0,00", None), ("", None), ("sin precio", None), (7, 7.0), ("1,234", 1234.0)])
def test_precios(v, esperado):
    assert _precio(v) == esperado


def test_archivos_malos():
    with pytest.raises(CruceError, match="Falta el archivo"):
        cruzar(None, MIO)
    with pytest.raises(CruceError, match="no es una planilla"):
        cruzar({"name": "x.exe", "base64": "AAAA"}, MIO)
    with pytest.raises(CruceError, match="dañado|no se pudo|No se pudo"):
        cruzar({"name": "x.xlsx", "base64": base64.b64encode(b"esto no es un excel").decode()}, MIO)


def test_cruce_devuelve_excel_y_exige_permiso(monkeypatch):
    from app.permissions import PermissionDenied
    with pytest.raises(PermissionDenied):
        cruce_magnus.cruce({"role": "Producción", "email": "p@x"}, {"magnus": MAG, "mio": MIO})
    r = cruce_magnus.cruce({"role": "Ingeniería", "email": "i@x"}, {"magnus": MAG, "mio": MIO})
    wb = load_workbook(io.BytesIO(base64.b64decode(r["informe"]["base64"])))
    assert wb.sheetnames == ["Resumen", "Faltan en Magnus", "Solo en Magnus", "Sin precio", "Descripción distinta", "Repetidos"]
    assert [c.value for c in wb["Sin precio"]["A"]][1:] == ["AA2", "AA3"]
    assert "_completo" not in r


def test_el_cruce_viejo_ya_no_tiene_ruta_propia():
    """«Cruce con Magnus (prueba)» se unificó con «Cruce con Magnus» (cruce_amarillos): una sola pantalla y una sola ruta. Este módulo queda como lector de archivos."""
    from app import router
    rutas = [rt[1] for rt in router.ROUTES]
    assert r"/api/cruce-magnus" not in rutas and r"/api/cruce-amarillos" in rutas
