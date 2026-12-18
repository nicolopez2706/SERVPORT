"""La barra de «tareas en curso» del front: la tarjeta se actualiza en el lugar (no se recrea), el % es real o claramente estimado, y no tapa a Lexa."""
from pathlib import Path

HTML = (Path(__file__).resolve().parent.parent / "app" / "static" / "index.html").read_text(encoding="utf-8")


def _funcion(nombre):
    i = HTML.index(f"function {nombre}(")
    return HTML[i:HTML.index("\nfunction ", i + 10)]


def test_las_tarjetas_se_actualizan_en_el_lugar_y_no_se_vuelven_a_crear_cada_segundo():
    dib = _funcion("pgDibujar")
    assert "box.innerHTML" not in dib and "tab.innerHTML = tabHtml" in dib and "PG.tabHtml !== tabHtml" in dib      # la pestaña solo se rehace si cambió
    assert "pgCrear(t)" in dib and "pgActualizar(el, t)" in dib and "box.querySelector(`.pg[data-id=" in dib         # una tarjeta por tarea, buscada por id
    assert "function pgCrear(" in HTML and "function pgActualizar(" in HTML
    assert "@keyframes pgin{from{opacity:0;transform:translateY(8px)}}" in HTML                                     # la entrada ya no viene desde la derecha
    assert ".pg{pointer-events:auto;" in HTML and "animation:pgin" in HTML


def test_el_porcentaje_es_real_o_esta_marcado_como_estimado_y_solo_sube():
    cli = _funcion("pgCliTareas")
    assert "adopta: v.tarea" in cli and "fuente: 'real'" in cli and "estimado: true" in cli and "Math.min(95," in cli    # nunca llega a 100 % por estimación
    assert "function pgAprender(" in HTML and "sv_pg_hist" in HTML                                                      # aprende cuánto tarda cada pedido
    assert "PG.maxp[k] = Math.max(PG.maxp[k] || 0, t.porcentaje)" in HTML
    assert "≈ " in _funcion("pgActualizar") and "calculando…" in _funcion("pgActualizar")                              # sin dato: no inventa un %
    assert ".pg .pgb.ind i{width:100%!important" in HTML                                                                # sin total: franja de espera, no media barra


def test_las_tarjetas_no_tapan_a_lexa_y_el_avance_de_su_consulta_va_en_su_columna():
    assert "body[data-ruta=\"asistente\"] #progreso" in HTML and "document.body.dataset.ruta = route" in HTML
    assert 'id="lxprog"' in HTML and "function pgLexa(" in HTML and "pgLexa(ts)" in _funcion("pgDibujar")
    assert "#toast{position:fixed;right:20px;top:70px" in HTML                                                          # los avisos pasajeros ya no caen sobre el «Enviar»
    assert "#progreso{position:fixed;right:16px;bottom:16px;" in HTML and "pointer-events:none" in HTML.split("#progreso{position:fixed;")[1].split("}")[0]


def test_las_tarjetas_no_se_salen_de_la_pantalla_aunque_el_texto_sea_largo_y_el_boton_de_minimizar_siempre_se_ve():
    """Una columna de grilla «auto» se agranda hasta el texto más largo (la etapa «Recorriendo las carpetas: 1400 revisadas de unas 22644»):
    las tarjetas pasaban de 340 px, se cortaban en el borde derecho y el «–» quedaba fuera de la pantalla. La columna debe ser minmax(0,1fr)."""
    caja = HTML.split("#progreso{position:fixed;")[1].split("}")[0]
    assert "grid-template-columns:minmax(0,1fr)" in caja and "width:min(340px,calc(100vw - 32px))" in caja
    assert ".pg{pointer-events:auto;min-width:0;" in HTML
    assert 'data-act="pgmin"' in _funcion("pgCrear") and "if (a === 'pgmin') return pgMin(true);" in HTML and 'data-act="pgmax"' in HTML    # minimizar y volver a abrir
