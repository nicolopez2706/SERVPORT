"""Envío a Producción de los pedidos en azul: línea de base, modo prueba, idempotencia, permisos y tokens de agentes. Datos inventados."""
import pytest

from test_core import env  # noqa: F401
from test_cronos_equipos import fila, vista
from app import agentes, produccion as PR
from app.db import connect
from app.permissions import PermissionDenied
from app.router import dispatch
from app.security import make_token


@pytest.fixture()
def prod(env, tmp_path, monkeypatch):
    services, u, docs, data = env
    from app.security import hash_password
    con = connect()
    con.execute("INSERT INTO users(email,name,role,pw_hash) VALUES(?,?,?,?)", ("n8n@x", "n8n", "Automatización", hash_password("clave1234")))
    con.commit(); con.close()
    u["n8n@x"] = services.get_user("n8n@x")
    filas = [fila(8001, 42, "VIEJO SA", "Abierto", "2026-10-01", 1, "RDT4X1MA", "Rectificador", 2),          # ya estaba en azul al inicializar
             fila(8002, 42, "VERDE SA", "Confirmado", "2026-12-01", 1, "RDT4X1MA", "Rectificador", 1)]       # todavía verde
    arch = vista(tmp_path / "Vista Pedidos.xlsx", filas)
    monkeypatch.setenv("MAGNUS_PEDIDOS", str(arch))
    monkeypatch.setenv("PRODUCCION_EMAIL_PRUEBA", "sistemas@x")
    monkeypatch.setenv("PRODUCCION_EMAIL_DESTINO", "produccion@x;jefe@x")

    def pasar_a_azul(interno_cliente):
        nuevas = filas + [fila(8003, 42, "NUEVO SA", "Abierto", "2026-12-10", 1, "RDT4X1MA", "Rectificador", 3),
                          fila(8003, 42, "NUEVO SA", "Abierto", "2026-12-10", 2, "SERV.TEC", "Servicio técnico", 1)]
        vista(arch, nuevas)
    return u, pasar_a_azul


def test_sin_linea_de_base_no_sale_nada(prod):
    u, _ = prod
    r = PR.pendientes(u["n8n@x"])
    assert r["necesita_inicializar"] and r["pedidos"] == [] and "línea de base" in r["aviso"]
    assert r["azules_en_magnus"] == 1                               # ve el azul de Magnus pero no lo manda
    with pytest.raises(PermissionDenied):
        PR.inicializar(u["n8n@x"])                                  # la línea de base la hace una PERSONA
    assert PR.inicializar(u["ing@x"])["base"] == 1
    with pytest.raises(ValueError, match="ya está hecha"):
        PR.inicializar(u["ing@x"])


def test_solo_se_manda_lo_nuevo_y_una_sola_vez(prod, monkeypatch):
    u, pasar = prod
    PR.inicializar(u["ing@x"])
    assert PR.pendientes(u["n8n@x"])["pedidos"] == []              # lo que ya estaba en azul no se manda
    pasar(8003)
    monkeypatch.setenv("PRODUCCION_MODO", "real")
    r = PR.pendientes(u["n8n@x"])
    assert r["para"] == ["produccion@x", "jefe@x"] and [p["interno"] for p in r["pedidos"]] == [8003]
    assert [e["codigo"] for e in r["pedidos"][0]["equipos"]] == ["RDT4X1MA"] and r["pedidos"][0]["renglones_ignorados"] == 1      # el servicio técnico no va
    assert PR.marcar(u["n8n@x"], [8003, 9999], r["lote"]) == {"marcados": 1, "ya_marcados": 1}      # 9999 no está en azul: no se marca
    assert PR.marcar(u["n8n@x"], [8003], r["lote"])["marcados"] == 0                                # reintento: no duplica
    assert PR.pendientes(u["n8n@x"])["pedidos"] == []
    PR.reenviar(u["ing@x"], 8003)                                                                      # una persona lo vuelve a poner en cola
    assert [p["interno"] for p in PR.pendientes(u["n8n@x"])["pedidos"]] == [8003]


def test_modo_prueba_no_marca_y_va_al_mail_de_prueba(prod):
    u, pasar = prod
    PR.inicializar(u["ing@x"]); pasar(8003)
    r = PR.pendientes(u["n8n@x"])
    assert r["modo"] == "prueba" and r["para"] == ["sistemas@x"] and len(r["pedidos"]) == 1
    assert PR.marcar(u["n8n@x"], [8003], "l")["marcados"] == 0
    assert len(PR.pendientes(u["n8n@x"])["pedidos"]) == 1        # sigue pendiente: en prueba se puede repetir sin consecuencias


def test_sin_destinatario_no_manda(prod, monkeypatch):
    u, pasar = prod
    PR.inicializar(u["ing@x"]); pasar(8003)
    monkeypatch.setenv("PRODUCCION_MODO", "real"); monkeypatch.delenv("PRODUCCION_EMAIL_DESTINO")
    r = PR.pendientes(u["n8n@x"])
    assert r["pedidos"] == [] and "PRODUCCION_EMAIL_DESTINO" in r["aviso"]


def test_estado_muestra_los_estados_que_ve_el_portal(prod):
    u, _ = prod
    e = PR.estado(u["ing@x"])
    assert e["estados_vistos"] == {"Abierto": 1, "Confirmado": 1} and e["inicializado"] is False and e["azules_en_magnus"] == 1
    with pytest.raises(PermissionDenied):
        PR.estado({"role": "Administración", "email": "a@x"})


def test_un_token_de_agente_solo_sirve_para_las_herramientas_del_agente(env):
    services, u, docs, data = env
    con = connect()
    for n in agentes.AGENTES:
        agentes.registrar(con, n)
    con.commit(); con.close()
    tok = make_token(agentes.correo("codificador"))
    st, r = dispatch("GET", "/api/agente/codigo/leer", {"codigo": "RIT4H2MA"}, {}, tok)
    assert st == 200 and r["familia"] == "RC"
    for ruta in ("/api/produccion", "/api/pase-azul", "/api/orders", "/api/me"):
        st, r = dispatch("GET", ruta, {}, {}, tok)
        assert st == 403 and "agente" in r["detail"].lower(), ruta
    for ruta in ("/api/orders", "/api/magnus/run", "/api/pase-azul/evaluar", "/api/produccion/marcar"):
        st, _ = dispatch("POST", ruta, {}, {"x": 1}, tok)
        assert st == 403, ruta
