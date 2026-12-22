"""Menú del portal: cada pantalla con un ícono propio y alusivo (sin repetir), todos dibujados, y las pantallas unificadas redirigen."""
import re
from pathlib import Path

HTML = (Path(__file__).resolve().parent.parent / "app" / "static" / "index.html").read_text(encoding="utf-8")


def _objeto(nombre):
    i = HTML.index(f"const {nombre} = {{")
    cuerpo = HTML[i:HTML.index("};", i)]
    return dict(re.findall(r"'?([\w-]+)'?: '([\w-]+)'", cuerpo))


def _menu():
    i = HTML.index("const MODS = {"); j = HTML.index("\n};", i)
    mods = HTML[i:j] + HTML[HTML.index("const ADMIN_NAV"):HTML.index("\n", HTML.index("const ADMIN_NAV"))]
    rutas = list(dict.fromkeys(re.findall(r"\['([\w-]+)', '[^']+'(?:, '[\w_]+')?\]", mods)))
    iconos_mod = re.findall(r"short: '[^']+', icon: '([\w-]+)'", mods)
    return rutas, iconos_mod


def test_cada_pantalla_del_menu_tiene_un_icono_propio():
    icon = _objeto("ICON")
    rutas, iconos_mod = _menu()
    assert "buscar" not in rutas and "magnus" not in rutas and "codigos" in rutas and "cruce-amarillos" in rutas
    sin = [r for r in rutas if r not in icon and r != "asistente"]
    assert not sin, f"pantallas sin ícono: {sin}"
    usados = [icon[r] for r in rutas if r != "asistente"] + iconos_mod + ["home"]     # Lexa se dibuja con su cara
    repetidos = sorted({i for i in usados if usados.count(i) > 1})
    assert not repetidos, f"íconos repetidos en el menú: {repetidos}"
    dibujados = set(re.findall(r'<symbol id="i-([\w-]+)"', HTML))
    assert set(icon.values()) <= dibujados and set(iconos_mod) <= dibujados


def test_las_pantallas_unificadas_redirigen():
    assert "route === 'buscar') { location.hash = '#/codigos'" in HTML
    assert "route === 'cruce-magnus' || route === 'magnus'" in HTML
    assert "V.buscar" not in HTML and "V.magnus" not in HTML
    assert 'value="todos"' in HTML and "body.lista_tipo = 'todos'" in HTML
