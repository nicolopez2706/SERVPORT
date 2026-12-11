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
