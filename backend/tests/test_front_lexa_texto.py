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
    assert "lo único que se controla es la antigüedad" in HTML and "misma</b> versión" in HTML


def test_el_recorrido_anterior_al_ajuste_de_reglas_se_rehace_solo():
    html = (Path(__file__).resolve().parents[1] / "app" / "static" / "index.html").read_text(encoding="utf-8")
    assert "REGLAS_DE_AVISOS_DESDE = '2026-12-17T12:16:00'" in html
    assert "String(m.actualizado || '') < REGLAS_DE_AVISOS_DESDE" in html


@pytest.mark.skipif(not shutil.which("node"), reason="hace falta Node para probar el chat guardado")
def test_el_chat_de_lexa_sobrevive_a_recargar_la_pagina(tmp_path):
    """Se guarda al dibujar el chat, se restaura al volver a entrar (misma persona, menos de 24 h) y se borra al cerrar sesión o con «Nueva conversación»."""
    partes = [re.search(pat, HTML).group(0) for pat in (r"const CHAT_HORAS[^\n]+\n", r"const chatClave[^\n]+\n", r"function chatGuardar[\s\S]*?\n}\n",
                                                          r"function chatRestaurar[\s\S]*?\n}\n", r"function chatNuevo[^\n]+\n")]
    js = tmp_path / "t.js"
    js.write_text("""
const store = {}; const localStorage = { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); }, removeItem: (k) => { delete store[k]; } };
const S = { user: { email: 'Nico@x.com', name: 'Nico' }, chat: [], agSes: null };
""" + "".join(partes) + """
const out = {};
S.chat = [{ role: 'bot', reply: { lexa: true, text: 'Hola', fresh: true } }, { role: 'me', text: 'Dame las rutas' }, { role: 'bot', pending: true, lexa: true },
          { role: 'bot', reply: { lexa: true, text: 'Z:\\\\Doc\\\\RC\\\\RIM', fresh: true } }];
S.agSes = 'cabc123'; chatGuardar();
out.clave = Object.keys(store);
S.chat = []; S.agSes = null; S.chatRestaurado = null;                      // «recarga»: el estado vuelve a vacío
chatRestaurar();
out.mensajes = S.chat.length; out.ultimo = S.chat[S.chat.length - 1].reply.text; out.fresh = S.chat[0].reply.fresh; out.ses = S.agSes;
// otra persona no ve la conversación
S.user = { email: 'otra@x.com', name: 'Otra' }; S.chat = []; S.chatRestaurado = null; chatRestaurar(); out.otra = S.chat.length;
// vencida (más de 24 h)
S.user = { email: 'Nico@x.com', name: 'Nico' }; const d = JSON.parse(store['sv_chat_nico@x.com']); d.t = Date.now() - 25 * 3600 * 1000; store['sv_chat_nico@x.com'] = JSON.stringify(d);
S.chat = []; S.chatRestaurado = null; chatRestaurar(); out.vencida = S.chat.length; out.borrada = !('sv_chat_nico@x.com' in store);
// guardado dañado: no rompe
store['sv_chat_nico@x.com'] = '{no es json'; S.chat = []; S.chatRestaurado = null; chatRestaurar(); out.danado = S.chat.length;
// nueva conversación
S.chat = [{ role: 'me', text: 'x' }]; chatGuardar(); chatNuevo(); out.nueva = [S.chat.length, 'sv_chat_nico@x.com' in store];
console.log(JSON.stringify(out));""", encoding="utf-8")
    import json
    o = json.loads(subprocess.run(["node", str(js)], capture_output=True, encoding="utf-8", errors="replace", check=True).stdout)
    assert o["clave"] == ["sv_chat_nico@x.com"] and o["mensajes"] == 3 and o["ultimo"] == "Z:\\Doc\\RC\\RIM" and o["fresh"] is False and o["ses"] == "cabc123"
    assert o["otra"] == 0 and o["vencida"] == 0 and o["borrada"] is True and o["danado"] == 0 and o["nueva"] == [0, False]


def test_el_chat_se_restaura_al_entrar_y_se_borra_al_salir():
    assert "if (!S.chat.length) chatRestaurar();" in HTML and "chatGuardar();" in HTML.split("function drawChat()")[1].split("\n")[0]
    assert "removeItem(chatClave())" in HTML.split("function logout()")[1].split("\n")[0]
    assert 'data-act="chatnuevo"' in HTML and "a === 'chatnuevo'" in HTML


def test_lexa_esta_integrada_al_portal_cara_fija_ritmo_de_pagina_y_cuadro_pegado_abajo():
    h = (Path(__file__).resolve().parents[1] / "app" / "static" / "index.html").read_text(encoding="utf-8")
    assert 'class="lxstage"' in h and 'class="lxcol"' in h and 'class="chatdock"' in h and 'id="lxmoodtxt"' in h
    assert "chatbox" not in h                                                  # ya no hay un cuadro blanco con su propia barra de desplazamiento
    assert ".lxcol{position:sticky" in h and ".chatdock{position:sticky;bottom:0" in h
    assert "xl: { cx: 150, cy: 136, R: 132 }" in h and "(xs|sm|md|lg|xl)" in h   # el motor de la cara conoce el tamaño grande
    assert "LX_ANIMO_TXT" in h and "lxMoodTxt(mm)" in h                           # el ánimo se escribe debajo de la cara
