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
    a, b, vacio = json.loads(subprocess.run(["node", str(js)], capture_output=True, text=True, check=True).stdout)
    assert "<ul><li>Naranja: 1</li><li>Amarillas: 20</li></ul>" in a and "<b>RC</b>" in a and '<code class="mono">Z:\\Doc\\RC</code>' in a
    assert "<ol><li>Uno</li><li>Dos</li></ol>" in b and "<script>" not in b and "&lt;script&gt;" in b
    assert vacio == ""


def test_la_burbuja_de_lexa_usa_el_render():
    assert 'lexaTexto(r.text)' in HTML and 'class="lxt"' in HTML
