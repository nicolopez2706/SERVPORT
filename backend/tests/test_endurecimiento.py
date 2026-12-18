"""Endurecimiento: XML con DOCTYPE/ENTITY rechazado, nombres de columna validados en los UPDATE."""
import pytest

from app import db, xml_seguro


def test_xml_normal_se_lee():
    r = xml_seguro.fromstring(b'<a xmlns:x="urn:x"><b x:k="1">hola</b></a>')
    assert r[0].text == "hola"
    ns = [p for _e, (p, _u) in xml_seguro.iterparse(b'<a xmlns:x="urn:x"/>', events=("start-ns",))]
    assert ns == ["x"]


@pytest.mark.parametrize("malo", [
    b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x "y">]><a>&x;</a>',
    b'<!doctype a><a/>',
    b'<a><!ENTITY x SYSTEM "file:///etc/passwd"></a>',
    '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE a><a/>'.encode("utf-16"),
])
def test_xml_con_doctype_o_entidades_se_rechaza(malo):
    with pytest.raises(xml_seguro.XMLNoSeguro):
        xml_seguro.fromstring(malo)
    with pytest.raises(xml_seguro.XMLNoSeguro):
        list(xml_seguro.iterparse(malo))


def test_ods_y_colores_rechazan_xml_malicioso(tmp_path):
    import zipfile
    from app import bom_colores
    p = tmp_path / "x.ods"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet")
        z.writestr("content.xml", '<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x "y">]><a>&x;</a>')
    with pytest.raises(Exception) as e:
        bom_colores._leer_ods(p)
    assert "DOCTYPE" in str(e.value)


def test_asignaciones_valida_los_nombres_de_columna():
    assert db.asignaciones({"estado": 1, "actualizado_en": 2}) == "estado=?, actualizado_en=?"
    for malo in ("estado=1; DROP TABLE x", "a b", "1a", "x--", "", 5):
        with pytest.raises(ValueError):
            db.asignaciones({malo: 1})
