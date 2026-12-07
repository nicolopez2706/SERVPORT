"""Los .ods que arma el portal tienen que abrirse (en LibreOffice y en Excel)."""
import shutil
import subprocess
import zipfile
import xml.etree.ElementTree as ET

import pytest

from app import ods

OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
CONTENT = b'''<?xml version="1.0" encoding="UTF-8"?>
<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" office:version="1.2"><office:body><office:spreadsheet><table:calculation-settings/><table:table table:name="Hoja1"><table:table-row><table:table-cell office:value-type="string"><text:p>DIS206AA</text:p></table:table-cell><table:table-cell xmlns:foo="urn:ejemplo:foo" foo:attr="1" office:value-type="string"><text:p>x</text:p></table:table-cell></table:table-row></table:table><table:named-expressions/></office:spreadsheet></office:body></office:document-content>'''
ENTRY = {"rev": "R1", "what": "x", "by": "a", "auth": "b", "date": "03/12/2026", "order": "#1"}


def _ods(path, content=CONTENT):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), b"application/vnd.oasis.opendocument.spreadsheet")
        z.writestr("content.xml", content, compress_type=zipfile.ZIP_DEFLATED)
    return path


def _hijos(path):
    r = ET.fromstring(zipfile.ZipFile(path).read("content.xml"))
    sp = r.find(".//{%s}spreadsheet" % OFFICE)
    return [c.tag.split("}")[1] + (":" + c.get("{urn:oasis:names:tc:opendocument:xmlns:table:1.0}name", "") if c.tag.endswith("}table") else "") for c in sp]


def test_declaracion_en_etiqueta_interna_no_rompe_el_archivo(tmp_path):
    """Archivos de Excel, Google Sheets y otros declaran espacios de nombres dentro del documento: antes se perdian
    y el XML quedaba con prefijos sin declarar."""
    d = ods.OdsDoc(_ods(tmp_path / "a.ods"))
    assert d.apply_change("DIS206AA", "DIS206BA")
    d.write_control(ENTRY)
    d.save(tmp_path / "b.ods")
    ods.verificar(tmp_path / "b.ods")                                  # no lanza: XML bien formado
    assert ods.OdsDoc(tmp_path / "b.ods").cells()[0][2] == "DIS206BA"


def test_hoja_de_control_va_despues_de_las_hojas_y_antes_de_los_rangos(tmp_path):
    d = ods.OdsDoc(_ods(tmp_path / "a.ods"))
    d.write_control(ENTRY)
    d.save(tmp_path / "b.ods")
    assert _hijos(tmp_path / "b.ods") == ["calculation-settings", "table:Hoja1", "table:Control de cambios", "named-expressions"]
    d2 = ods.OdsDoc(tmp_path / "b.ods")                                # segunda revision: suma una fila, no otra hoja
    d2.write_control(dict(ENTRY, rev="R2"))
    d2.save(tmp_path / "c.ods")
    assert _hijos(tmp_path / "c.ods") == _hijos(tmp_path / "b.ods")


def test_verificar_detecta_un_archivo_roto(tmp_path):
    roto = _ods(tmp_path / "roto.ods", CONTENT.replace(b'xmlns:foo="urn:ejemplo:foo" ', b""))
    with pytest.raises(ValueError, match="dañado"):
        ods.verificar(roto)
    (tmp_path / "x.ods").write_bytes(b"no es un zip")
    with pytest.raises(ValueError):
        ods.verificar(tmp_path / "x.ods")


def test_un_ods_roto_no_reemplaza_la_planilla(tmp_path, monkeypatch):
    """Si el archivo nuevo saliera dañado, el original queda como estaba y no se crea nada."""
    from app import engine
    src = _ods(tmp_path / "PLAN_L1V1R0.ods")
    antes = src.read_bytes()
    d = ods.OdsDoc(src)
    d.apply_change("DIS206AA", "DIS206BA")
    monkeypatch.setattr(ods, "verificar", lambda *a, **k: (_ for _ in ()).throw(ValueError("el archivo nuevo salió dañado")))
    with pytest.raises(ValueError, match="dañado"):
        engine.revise_and_save(src, d, "rev", dict(ENTRY))
    assert src.read_bytes() == antes
    assert sorted(p.name for p in tmp_path.iterdir()) == ["PLAN_L1V1R0.ods"]


@pytest.mark.skipif(not shutil.which("soffice"), reason="sin LibreOffice")
def test_libreoffice_abre_el_ods_modificado(tmp_path):
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active; ws.title = "Items"
    ws.append(["Codigo", "Cantidad", "Total"]); ws.append(["DIS206AA", 4, "=B2*2"])
    wb.save(tmp_path / "base.xlsx")
    subprocess.run(["soffice", "--headless", "--convert-to", "ods", "--outdir", str(tmp_path), str(tmp_path / "base.xlsx")],
                   check=True, capture_output=True, timeout=120)
    d = ods.OdsDoc(tmp_path / "base.ods")
    d.apply_change("DIS206AA", "DIS206BA")
    d.write_control(ENTRY)
    d.save(tmp_path / "nuevo.ods")
    ods.verificar(tmp_path / "nuevo.ods")
    assert _hijos(tmp_path / "nuevo.ods").index("table:Control de cambios") < _hijos(tmp_path / "nuevo.ods").index("named-expressions")
    subprocess.run(["soffice", "--headless", "--convert-to", "csv", "--outdir", str(tmp_path), str(tmp_path / "nuevo.ods")],
                   check=True, capture_output=True, timeout=120)
    assert (tmp_path / "nuevo.csv").read_text().splitlines()[1].startswith("DIS206BA,4,8")
