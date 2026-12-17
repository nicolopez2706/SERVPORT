"""El chat dibuja el texto de Lexa (párrafos, listas, negritas, código) sin dejar pasar HTML. Se prueba con Node si está instalado."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

HTML = (Path(__file__).resolve().parents[1] / "app" / "static" / "index.html").read_text(encoding="utf-8")


@pytest.mark.skipif(not shutil.which("node"), reason="hace falta Node para probar el render del front")
def test_lexa_texto_arma_listas_y_escapa_el_html(tmp_path):
    esc = re.search(r"const esc = (\(v\) => [^\n]+);\n", HTML).group(1)
    fn = re.search(r"function lexaTexto[\s\S]*?\n}\n", HTML).group(0)
    js = tmp_path / "t.js"
    js.write_text("const esc=" + esc + ";\n" + fn + """
const a = lexaTexto("Panorama de **RC**:\\n\\n- Naranja: 1\\n- Amarillas: 20\\n\\nRuta: `Z:\\\\Doc\\\\RC`");
const b = lexaTexto("1. Uno\\n2. Dos\\n<script>alert(1)</script>");
console.log(JSON.stringify([a, b, lexaTexto('')]));""", encoding="utf-8")
    import json
    a, b, vacio = json.loads(subprocess.run(["node", str(js)], capture_output=True, encoding="utf-8", errors="replace", check=True).stdout)
    assert "<ul><li>Naranja: 1</li><li>Amarillas: 20</li></ul>" in a and "<b>RC</b>" in a and '<code class="mono">Z:\\Doc\\RC</code>' in a
    assert "<ol><li>Uno</li><li>Dos</li></ol>" in b and "<script>" not in b and "&lt;script&gt;" in b
    assert vacio == ""


@pytest.mark.skipif(not shutil.which("node"), reason="hace falta Node para probar el render del front")
def test_lexa_texto_una_lista_con_lineas_en_blanco_sigue_siendo_una(tmp_path):
    esc = re.search(r"const esc = (\(v\) => [^\n]+);\n", HTML).group(1)
    fn = re.search(r"function lexaTexto[\s\S]*?\n}\n", HTML).group(0)
    js = tmp_path / "t.js"
    js.write_text("const esc=" + esc + ";\n" + fn + """
console.log(JSON.stringify(lexaTexto("Hola\\n\\n- Uno\\n\\n- Dos\\n- Tres\\n\\nChau")));""", encoding="utf-8")
    import json
    out = json.loads(subprocess.run(["node", str(js)], capture_output=True, encoding="utf-8", errors="replace", check=True).stdout)
    assert out.count("<ul>") == 1 and "<li>Uno</li><li>Dos</li><li>Tres</li>" in out and out.endswith("<p>Chau</p>")


def test_la_burbuja_de_lexa_usa_el_render():
    assert 'lexaTexto(r.text)' in HTML and 'class="lxt"' in HTML


def test_lexa_muestra_de_cuando_son_sus_datos_y_tiene_boton_para_actualizarlos():
    assert 'id="lxdatos"' in HTML and "async function lxDatos" in HTML and "lxDatos();" in HTML
    assert "data-act=\"lxdatosref\"" in HTML and "a === 'lxdatosref'" in HTML and "/api/zstats/refrescar" in HTML
    # solo se pide un recorrido automático por apertura y solo a quien puede refrescar
    assert "S.lxAuto" in HTML and "can('zstats_refrescar')" in HTML and "m.antiguedad_horas > 6" in HTML


def test_la_pantalla_de_revisiones_explica_que_regla_usa():
    assert "no se revisan: ahí es válido todo" in HTML and "misma</b> versión" in HTML


def test_el_recorrido_anterior_al_ajuste_de_reglas_se_rehace_solo():
    html = (Path(__file__).resolve().parents[1] / "app" / "static" / "index.html").read_text(encoding="utf-8")
    assert "REGLAS_DE_AVISOS_DESDE = '2026-12-17T11:50:00'" in html
    assert "String(m.actualizado || '') < REGLAS_DE_AVISOS_DESDE" in html
