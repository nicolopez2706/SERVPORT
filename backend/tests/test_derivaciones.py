"""Derivar una consulta a una persona (Slack / mail): catálogo, confirmación, permisos, límites y aviso a n8n. Datos inventados."""
import json

import pytest

from test_core import env  # noqa: F401
from app import assistant, derivaciones as D, events
from app.db import connect
from app.permissions import PermissionDenied
from app.router import dispatch
from app.security import make_token


@pytest.fixture()
def dv(env):
    services, u, docs, data = env
    con = connect()
    con.execute("INSERT INTO users(email,name,role,pw_hash) VALUES('adm@x','Adri','Administración','x')")
    con.commit(); con.close()
    u["adm@x"] = services.get_user("adm@x")
    D._recientes.clear()
    return services, u, data


def _mails(data, **por_area):
    (data / "derivaciones.json").write_text(json.dumps({"areas": [{"id": k, "correos": v} for k, v in por_area.items()]}), encoding="utf-8")


def test_catalogo_trae_las_areas_pedidas_y_no_inventa_correos(dv):
    _, u, data = dv
    cat = D.catalogo()
    assert {"ingenieria", "abastecimiento", "administracion", "gerencia", "sistemas", "produccion"} <= set(cat)
    assert all(a["correos"] == [] for a in cat.values())            # el repo no trae ningún correo real
    assert cat["ingenieria"]["slack"] == "#servport-ingenieria"


def test_los_correos_reales_vienen_del_archivo_de_data_y_se_validan(dv):
    _, u, data = dv
    _mails(data, ingenieria=["luca@servelec.com.ar", "no-es-un-mail", "otro@servelec.com.ar"], inventada=["x@y.com"])
    cat = D.catalogo()
    assert cat["ingenieria"]["correos"] == ["luca@servelec.com.ar", "otro@servelec.com.ar"]
    assert "inventada" in cat and cat["inventada"]["correos"] == ["x@y.com"]      # una área nueva se puede agregar solo con el archivo


def test_areas_no_muestra_correos(dv):
    _, u, data = dv
    _mails(data, ingenieria=["luca@servelec.com.ar"])
    r = D.areas(u["ab@x"])
    ing = next(a for a in r["areas"] if a["id"] == "ingenieria")
    assert ing["vias"] == {"slack": True, "mail": True}
    assert "luca@servelec.com.ar" not in json.dumps(r)


def test_crear_guarda_audita_y_resuelve_destinos(dv):
    _, u, data = dv
    _mails(data, ingenieria=["luca@servelec.com.ar"])
    r = D.crear(u["ab@x"], "ingenieria", "ambos", "El código TOR-M8 inox no aparece y lo necesito para el pedido 4450", "el asistente no encontró nada")
    assert r["via"] == "ambos" and r["id"] == 1 and "Ingeniería" in r["aviso"]
    ev = D.resumen_evento(r["id"])
    assert ev["slack_canal"] == "#servport-ingenieria" and ev["correos"] == ["luca@servelec.com.ar"] and ev["de_email"] == "ab@x"
    con = connect()
    assert con.execute("SELECT COUNT(*) FROM audit WHERE action='Derivó una consulta' AND target='deriv#1'").fetchone()[0] == 1
    con.close()


def test_sin_correo_cargado_sale_solo_por_slack_y_lo_dice(dv):
    _, u, data = dv
    r = D.crear(u["ab@x"], "gerencia", "ambos", "Necesito una excepción de prioridad para un pedido")
    assert r["via"] == "slack" and "mail" in r["sin_la_otra_via"].lower() or "correo" in r["sin_la_otra_via"].lower()
    with pytest.raises(ValueError, match="correo"):
        D.crear(u["ab@x"], "gerencia", "mail", "Necesito una excepción de prioridad para un pedido")


def test_validaciones(dv):
    _, u, data = dv
    with pytest.raises(ValueError, match="área"):
        D.crear(u["ab@x"], "marketing", "slack", "Hola, una consulta de prueba")
    with pytest.raises(ValueError, match="Slack"):
        D.crear(u["ab@x"], "ingenieria", "telegrama", "Hola, una consulta de prueba")
    with pytest.raises(ValueError, match="Escribí"):
        D.crear(u["ab@x"], "ingenieria", "slack", "  ")


def test_limite_por_hora(dv):
    _, u, data = dv
    for i in range(D.MAX_POR_HORA):
        D.crear(u["ab@x"], "sistemas", "slack", f"Consulta de prueba número {i}")
    with pytest.raises(ValueError, match="muchas"):
        D.crear(u["ab@x"], "sistemas", "slack", "Una más de prueba")
    D.crear(u["ing@x"], "sistemas", "slack", "Otra persona sí puede derivar")


def test_un_agente_no_puede_derivar_ni_con_su_token(dv):
    services, u, data = dv
    from app import agentes
    con = connect()
    for n in agentes.AGENTES:
        agentes.registrar(con, n)
    con.commit(); con.close()
    tok = make_token(agentes.correo("guia"))
    st, r = dispatch("POST", "/api/derivaciones", {}, {"area": "sistemas", "via": "slack", "mensaje": "Hola, una consulta de prueba"}, tok)
    assert st == 403
    st, r = dispatch("GET", "/api/agente/derivar/areas", {}, {}, tok)
    assert st == 200 and len(r["areas"]) >= 6 and "correos" not in json.dumps(r)


def test_quien_ve_que(dv):
    _, u, data = dv
    D.crear(u["ab@x"], "ingenieria", "slack", "Consulta de Abastecimiento a Ingeniería")
    D.crear(u["adm@x"], "gerencia", "slack", "Consulta de Administración a Gerencia")
    ver = lambda x: {c["de_email"] for c in D.listar(u[x])["consultas"]}
    assert ver("ab@x") == {"ab@x"}                          # ve la que hizo
    assert ver("ing@x") == {"ab@x"}                         # ve las dirigidas a su área
    assert ver("ger@x") == {"ab@x", "adm@x"}                # Gerencia y Sistemas ven todas
    assert ver("sis@x") == {"ab@x", "adm@x"}
    assert ver("adm@x") == {"adm@x"}                        # Administración puede derivar y ve las suyas


def test_atender(dv):
    _, u, data = dv
    r = D.crear(u["ab@x"], "ingenieria", "slack", "Consulta de Abastecimiento a Ingeniería")
    with pytest.raises(PermissionDenied):
        D.atender(u["adm@x"], r["id"])                      # no es de esa área ni la hizo
    D.atender(u["ing@x"], r["id"], "Ya hablamos")
    with pytest.raises(ValueError, match="ya estaba"):
        D.atender(u["ing@x"], r["id"])
    assert D.listar(u["ing@x"])["pendientes"] == 0


def test_el_evento_a_n8n_lleva_la_derivacion_con_sus_destinos(dv, monkeypatch):
    _, u, data = dv
    _mails(data, sistemas=["sistemas@servelec.com.ar"])
    r = D.crear(u["ab@x"], "sistemas", "ambos", "No me abre el portal desde la planta")
    item = {"kind": "derivacion_consulta", "action": "Derivó una consulta", "target": f"deriv#{r['id']}", "detail": "", "by": "ab@x", "at": "2026-12-11T10:00:00"}
    p = events._payload(item)
    assert p["derivacion"]["correos"] == ["sistemas@servelec.com.ar"] and p["derivacion"]["slack_canal"] == "#servport-sistemas"
    assert events.KINDS["Derivó una consulta"] == "derivacion_consulta"


# ------------------------------------------------------------------ Asistente
def test_asistente_entiende_derivar_y_pregunta_el_area(dv):
    _, u, data = dv
    assert assistant.interpretar("quiero hablar con una persona")[0] == "derivar"
    r = assistant.responder(u["ab@x"], "derivar a ingeniería")
    assert any("Ingeniería" in a["label"] for a in r["actions"])            # se nombró el área: botones por vía
    r2 = assistant.responder(u["ab@x"], "quiero hablar con alguien")
    assert len(r2["actions"]) >= 6 and all(a["do"] == "derivar_elegir" for a in r2["actions"])   # sin área: un botón por área


def test_el_boton_de_derivar_manda_solo_al_apretarlo(dv):
    _, u, data = dv
    r = assistant.responder(u["ab@x"], "derivar a Ingeniería: el código TOR-M8 inox no existe y lo necesito para el pedido 4450")
    con = connect(); assert con.execute("SELECT COUNT(*) FROM derivaciones").fetchone()[0] == 0; con.close()          # nada se mandó todavía
    boton = next(a for a in r["actions"] if a["do"] == "derivar")
    out = assistant.handle(u["ab@x"], {"do": boton["do"], "params": boton["params"]})
    assert "Ingeniería" in out["text"]
    con = connect(); assert con.execute("SELECT COUNT(*) FROM derivaciones").fetchone()[0] == 1; con.close()


def test_derivar_sin_texto_no_manda_nada(dv):
    _, u, data = dv
    out = assistant.handle(u["ab@x"], {"do": "derivar", "params": {"area": "ingenieria", "via": "slack", "mensaje": ""}})
    assert "necesito la consulta" in out["text"].lower()
    con = connect(); assert con.execute("SELECT COUNT(*) FROM derivaciones").fetchone()[0] == 0; con.close()


def test_rutas_de_derivacion(dv):
    _, u, data = dv
    tok = make_token("ab@x")
    st, r = dispatch("GET", "/api/derivaciones/areas", {}, {}, tok)
    assert st == 200 and any(a["id"] == "produccion" for a in r["areas"])
    st, r = dispatch("POST", "/api/derivaciones", {}, {"area": "abastecimiento", "via": "slack", "mensaje": "Falta el código de un tornillo especial"}, tok)
    assert st == 200 and r["id"] == 1
    st, r = dispatch("GET", "/api/derivaciones", {}, {}, tok)
    assert st == 200 and r["pendientes"] == 1
    st, r = dispatch("POST", "/api/derivaciones", {}, {"area": "nada", "via": "slack", "mensaje": "Una consulta cualquiera"}, tok)
    assert st == 400
