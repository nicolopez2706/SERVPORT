"""Escaner de listas de materiales: solo lectura, colores por fila, regla de pase y recorrido de carpetas (con archivos inventados)."""
import hashlib
import shutil
import subprocess
from pathlib import Path

import openpyxl
import pytest
from openpyxl.styles import PatternFill

import escanear_listas_materiales as esc
from app import bom_colores

P = "Productos_Catalogo"


def _ldm(path, colores):
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Listado de Materiales"
    ws["A1"] = "Listado de Materiales"
    ws.append([])
    ws.append(["Item", "Referencia", "Detalle", "Código Magnus", "Fabricante", "Proveedor", "Cantidad"])
    for i, c in enumerate(colores, 1):
        ws.append([i, f"R{i}", f"Insumo {i}", f"COD{i:04d}", "F", "P", 1])
        if c:
            for celda in ws[ws.max_row]:
                celda.fill = PatternFill("solid", fgColor=c)
    ws.append(["Total", "", "", "", "", "", 9])
    wb.save(path)


def _hashes(raiz):
    return {str(p): hashlib.md5(p.read_bytes()).hexdigest() for p in Path(raiz).rglob("*") if p.is_file()}


def test_clases_de_color():
    h = bom_colores.hex_a_clase
    assert h(None) == "blanco" and h("#FFFFFF") == "blanco"
    assert h("#FFFF00") == "amarillo" and h("#FFF2CC") == "amarillo"
    assert h("#FFC000") == "naranja" and h("#F79646") == "naranja"
    assert h("#00B050") == "otro" and h("#000000") == "otro"


def test_decision_regla_nueva():
    base = {"filas": 10, "blanco": 10, "amarillo": 0, "naranja": 0, "otro": 0}
    assert esc.decision(base)[0] == "pasa"
    assert esc.decision({**base, "blanco": 8, "amarillo": 2})[0] == "pasa_con_tarea"
    assert esc.decision({**base, "blanco": 7, "amarillo": 2, "naranja": 1})[0] == "bloquea"
    assert esc.decision({**base, "filas": 0})[0] == "sin_filas"


def test_escaner_recorre_y_no_modifica(tmp_path):
    z = tmp_path / "Doc"
    _ldm(z / "RC" / P / "A1" / "02 - Listado de Materiales" / "A1_L1V1R3_x.xlsx", [None, "FFFFFFFF"])
    _ldm(z / "RC" / P / "A1" / "02 - Listado de Materiales" / "A1_L1V1R2_x.xlsx", ["FFFFC000"])        # vieja: no cuenta
    _ldm(z / "RC" / P / "A1" / "OBSOLETO" / "A1_L1V1R9_x.xlsx", ["FFFFC000"])                            # obsoleto: se ignora
    _ldm(z / "RC" / P / "B2" / "B2_L1V1R0_x.xlsx", [None, "FFFFFF00", "FFFFC000"])
    (z / "RC" / P / "C3" / "01 - Documentos").mkdir(parents=True)
    g = z / "EH" / "Productos_Especiales" / "D4"
    g.mkdir(parents=True)
    (g / "LDM-D4.gsheet").write_text('{"doc_id":"1AbCdEfGhIjKlMnOpQrStUv"}')
    (z / "EH" / "Productos_Especiales" / "E5").mkdir()
    (z / "EH" / "Productos_Especiales" / "E5" / "E5_L1V1R0_x.xlsx").write_bytes(b"no es un xlsx")
    antes = _hashes(z)

    prods, con_marca = esc._productos(z)
    assert con_marca and len(prods) == 5
    r = {n: esc.escanear_producto(f, n, c) for f, n, c in prods}

    assert r["A1"]["estado"] == "leida" and r["A1"]["pase"] == "pasa" and r["A1"]["filas"] == 2 and "R3" in r["A1"]["archivo"]
    assert r["A1"]["otras_listas"] == 1
    assert (r["B2"]["blanco"], r["B2"]["amarillo"], r["B2"]["naranja"]) == (1, 1, 1) and r["B2"]["pase"] == "bloquea"
    assert r["B2"]["pct_naranja"] == 33.3
    assert r["C3"]["estado"] == "sin_lista"
    assert r["D4"]["estado"] == "solo_google_sheets"
    assert r["E5"]["estado"] == "ilegible"
    assert _hashes(z) == antes                                                                          # SOLO LECTURA


def test_informes_csv(tmp_path):
    z = tmp_path / "Doc"
    _ldm(z / "RC" / P / "A1" / "A1_L1V1R0_x.xlsx", [None, "FFFFFF00"])
    _ldm(z / "RC" / P / "B2" / "B2_L1V1R0_x.xlsx", ["FFFFC000"])
    out = tmp_path / "salida"
    assert esc.main([str(z), "--salida", str(out)]) == 0
    for n in ("productos", "familias", "sin_lista", "colores"):
        assert (out / f"listas_{n}.csv").exists()
    fam = (out / "listas_familias.csv").read_text(encoding="utf-8-sig").splitlines()
    assert fam[1].startswith("RC;2;2;")


@pytest.mark.skipif(not shutil.which("soffice"), reason="LibreOffice no está instalado")
def test_lee_ods_y_xls(tmp_path):
    base = tmp_path / "base"
    _ldm(base / "X_L1V1R0_x.xlsx", [None, "FFFFFF00", "FFFFC000"])
    for ext in ("ods", "xls"):
        subprocess.run(["soffice", "--headless", "--convert-to", ext, "--outdir", str(tmp_path / ext), str(base / "X_L1V1R0_x.xlsx")],
                       capture_output=True, timeout=120)
        r = bom_colores.analizar(tmp_path / ext / f"X_L1V1R0_x.{ext}")
        assert (r["blanco"], r["amarillo"], r["naranja"]) == (1, 1, 1), ext


def test_estructura_real_anidada_y_google_mas_nuevo(tmp_path):
    """Como en Z:: SISTEMAS_CC/RC/RIT/Productos_Catalogo/<producto>; la lista vigente es un acceso directo a Google Sheets (más nuevo
    que la copia local); carpetas que no son productos («Topograficos genericos») y placas se saltean."""
    z = tmp_path / "Doc_Productos"
    base = z / "SISTEMAS_CC" / "RC" / "RIT" / "Productos_Catalogo"
    lista = base / "RIT4H2MA 110 50 CD L" / "02 - Listado de Materiales"
    _ldm(lista / "RIT4H2MA_L1V1R3_24-04-2025.xlsx", [None, None])
    (lista / "RIT4H2MA_L2V2R1_07-07-2026.gsheet - Acceso directo.lnk").write_bytes(b"x")
    _ldm(base / "RIT3F1MA 48 30 CS L" / "RIT3F1MA_L1V1R0_x.xlsx", [None, "FFFFC000"])
    (base / "Topograficos genericos").mkdir()
    (z / "PLACAS" / "Productos_Catalogo" / "PCB100").mkdir(parents=True)
    prods, con_marca = esc._productos(z)
    assert con_marca and sorted(n for _, n, _ in prods) == ["RIT3F1MA 48 30 CS L", "RIT4H2MA 110 50 CD L"]
    assert all(f == "SISTEMAS_CC/RC/RIT" for f, _, _ in prods)
    r = {n: esc.escanear_producto(f, n, c) for f, n, c in prods}
    g = r["RIT4H2MA 110 50 CD L"]
    assert g["estado"] == "solo_google_sheets" and "L2V2R1" in g["detalle"] and "desactualizada" in g["detalle"] and g["pase"] == ""
    assert r["RIT3F1MA 48 30 CS L"]["pase"] == "bloquea"


def test_google_mas_viejo_que_la_local_no_pisa(tmp_path):
    z = tmp_path / "Doc"
    p = z / "RC" / P / "A1"
    _ldm(p / "A1_L1V1R5_x.xlsx", [None])
    (p / "A1_L1V1R2_x.gsheet - Acceso directo.lnk").write_bytes(b"x")
    prods, _ = esc._productos(z)
    r = esc.escanear_producto(*prods[0])
    assert r["estado"] == "leida" and r["pase"] == "pasa"


def test_carpetas_de_codificacion_obsoleta_no_se_escanean(tmp_path):
    """«<código viejo> - codificacion OBSOLETA», «Obsoletos» y similares: sus naranjas/amarillos no cuentan, aunque la versión sea mayor."""
    from app import ldm
    z = tmp_path / "Doc"
    prod = z / "EH" / P / "EH731_08AA"
    _ldm(prod / "02 - Listado de Materiales" / "EH731_08AA_L1V1R1_x.xlsx", [None, "FFFFFFFF"])
    _ldm(prod / "EH731_08BB0AA - codificacion OBSOLETA" / "02 - Listado de Materiales" / "EH731_08BB0AA_L1V9R9_x.xlsx", ["FFFFC000", "FFFFFF00"])
    _ldm(prod / "Obsoletos" / "EH731_08AA_L1V8R0_x.xlsx", ["FFFFC000"])
    assert ldm._es_obsoleto("EH731_08BB0AA - codificacion OBSOLETA") and ldm._es_obsoleto("Obsoletos") and ldm._es_obsoleto("OBSOLETO")
    assert not ldm._es_obsoleto("02 - Listado de Materiales")
    prods, _ = ldm._productos(z)
    assert [p[1] for p in prods] == ["EH731_08AA"]
    f = ldm.escanear_producto("EH", "EH731_08AA", prod)
    assert f["estado"] == "leida" and f["naranja"] == 0 and f["amarillo"] == 0
    # una carpeta de producto entera marcada como obsoleta tampoco es un producto
    _ldm(z / "EH" / P / "EH999 - codificacion OBSOLETA" / "EH999_L1V1R0_x.xlsx", ["FFFFC000"])
    assert [p[1] for p in ldm._productos(z)[0]] == ["EH731_08AA"]


def test_acceso_llamado_lista_de_materiales_roto_se_informa_como_roto(tmp_path):
    """«02. Lista de Materiales.lnk» roto no es «sin lista»: es un acceso roto. Los accesos a planos o manuales siguen siendo «sin lista»."""
    from app import ldm
    prod = tmp_path / "Doc" / "RIT" / P / "RIT3K2NA"
    prod.mkdir(parents=True)
    (prod / "02. Lista de Materiales.lnk").write_bytes(b"no es un acceso valido")
    (prod / "04. Electrico ESTANDAR.lnk").write_bytes(b"no es un acceso valido")
    f = ldm.escanear_producto("RIT", "RIT3K2NA", prod)
    assert f["estado"] == "acceso_roto" and "Lista de Materiales" in f["detalle"]
    otro = tmp_path / "Doc" / "RIT" / P / "RIT9"
    otro.mkdir(parents=True)
    (otro / "04. Electrico ESTANDAR.lnk").write_bytes(b"x")
    assert ldm.escanear_producto("RIT", "RIT9", otro)["estado"] == "sin_lista"
