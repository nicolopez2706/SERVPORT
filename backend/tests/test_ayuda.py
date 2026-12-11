"""Ayuda del portal (temas escritos a mano), agente Guía y respuestas del Asistente sobre cómo funciona el sistema. Datos inventados."""
import pytest

from test_core import env  # noqa: F401
from test_pase_azul import pz  # noqa: F401
from app import agentes as A, ayuda, assistant, pase_azul as PZ
from app.db import connect
from app.permissions import PermissionDenied
from app.router import dispatch
from app.security import make_token


def test_todos_los_temas_cargan_con_titulo_y_texto():
    t = ayuda.temas()
    assert len(t) >= 13 and all(x["titulo"] for x in t)
    for x in t:
        d = ayuda.tema(x["id"])
        assert d["texto"].strip() and "{{" not in d["texto"], x["id"]          # ninguna marca sin reemplazar


def test_preguntas_tipicas_encuentran_su_tema():
    casos = {"como funciona el pase a azul": "pase-azul", "que se tiene en cuenta para pasar un pedido a azul": "pase-azul",
             "que significa el color naranja": "colores-lista", "quien puede aprobar pedidos": "roles-permisos",
             "como se arma un codigo nuevo": "codigos"}
    for q, esperado in casos.items():
        r = ayuda.buscar(q)
        assert r and r[0]["id"] == esperado, (q, [x["id"] for x in r])


def test_pregunta_ajena_no_devuelve_nada():
    assert ayuda.buscar("hola que tal") == []
    assert ayuda.buscar("receta de milanesas") == []
    assert ayuda.buscar("") == []


def test_los_numeros_de_la_ayuda_salen_de_la_configuracion(monkeypatch):
    monkeypatch.setenv("PASE_AZUL_PLAZO_DIAS", "9")
    assert "9" in ayuda.tema("pase-azul")["texto"]


def test_el_asistente_explica_sin_inventar(env):
    _, u, *_ = env
    r = assistant.responder(u["ab@x"], "¿qué se tiene en cuenta para pasar un pedido a azul?")
    assert "naranja" in (r["text"] + " ".join(r.get("bullets", []))).lower() and r["links"]
    r = assistant.responder(u["ab@x"], "como funciona el cronograma de los marcianos")
    assert "no tengo" in r["text"].lower() or "no encontr" in r["text"].lower()
    assert any(a["do"] == "derivar_elegir" for a in r["actions"])                # si no sabe, ofrece derivarlo a una persona


def test_el_asistente_no_pisa_lo_anterior(env):
    _, u, *_ = env
    assert assistant.interpretar("dónde está DIS206AA")[0] == "info"
    assert assistant.interpretar("cambiar DIS206AA por DIS206BA")[0] == "cambio"
    assert assistant.interpretar("mis pedidos")[0] == "pedidos"
    assert assistant.interpretar("pedido 12")[0] == "pedido"
    assert assistant.interpretar("hola")[0] == "saludo"
    assert assistant.interpretar("como funciona el pase a azul")[0] == "ayuda"
    assert assistant.interpretar("que porcentaje de carpetas tiene filas en naranja")[0] == "z_resumen"
    assert assistant.interpretar("hay incoherencias en el z")[0] == "z_inconsistencias"


# ------------------------------------------------------------------ agente Guía
@pytest.fixture()
def guia(pz):
    u, docs, arch, filas = pz
    con = connect()
    for n in A.AGENTES:
        A.registrar(con, n)
    con.commit(); con.close()
    from app import services
    for n in A.AGENTES:
        u[n] = services.get_user(A.correo(n))
    PZ.evaluar(u["ing@x"])
    return u


def test_guia_lee_ayuda_y_no_inventa(guia):
    u = guia
    r = A.ayuda(u["guia"], pregunta="que se tiene en cuenta para pasar a azul")
    assert r["encontrado"] and r["temas"][0]["id"] == "pase-azul"
    r = A.ayuda(u["guia"], pregunta="receta de milanesas")
    assert r["encontrado"] is False and "derivarla" in r["mensaje"]
    assert A.ayuda(u["guia"], tema="inventado")["encontrado"] is False


def test_guia_ve_el_estado_de_un_pedido_con_su_motivo(guia):
    u = guia
    r = A.estado_pedido(u["guia"], "7004")                       # tiene un equipo sin carpeta: bloquea
    assert r["encontrado"] and r["pase_a_azul"][0]["resultado_de_la_revision"] == "bloquea" and r["pase_a_azul"][0]["motivo"]
    r = A.estado_pedido(u["guia"], "9999")
    assert r["encontrado"] is False and "no tiene registro" in r["mensaje"]
    with pytest.raises(ValueError):
        A.estado_pedido(u["guia"], "")


def test_resumen_no_incluye_nada_de_cronos(guia):
    u = guia
    r = A.resumen(u["guia"])
    assert r["pases_a_azul_pendientes"] >= 1 and "consultas_derivadas_pendientes" in r
    texto = str(r).lower()
    assert "valor" not in texto and "importe" not in texto and "hora" not in texto


def test_permisos_del_guia_y_del_analista(guia):
    u = guia
    with pytest.raises(PermissionDenied):
        A.estado_pedido(u["analista_z"], "7004")                 # el analista no ve pedidos
    with pytest.raises(PermissionDenied):
        A.z_resumen(u["guia"])                                   # la guía no hace números de Z
    with pytest.raises(PermissionDenied):
        A.crear_propuesta(u["guia"], "corregir_ldm", {}, "x")    # ni la guía ni el analista proponen cambios
    assert A.derivar_areas(u["guia"])["areas"] and A.derivar_areas(u["analista_z"])["areas"]


def test_ninguna_herramienta_de_la_guia_escribe(guia):
    u = guia
    con = connect()
    antes = [con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("pase_azul", "agente_propuestas", "orders", "derivaciones", "produccion_envios")]
    con.close()
    A.ayuda(u["guia"], pregunta="pase a azul"); A.estado_pedido(u["guia"], "7001"); A.resumen(u["guia"]); A.derivar_areas(u["guia"])
    con = connect()
    despues = [con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("pase_azul", "agente_propuestas", "orders", "derivaciones", "produccion_envios")]
    con.close()
    assert antes == despues


def test_derivacion_validada():
    assert A.derivacion_validada({"area": "Ingeniería"})["area"] == ""                    # no es un id del catálogo: que elija la persona
    d = A.derivacion_validada({"area": "INGENIERIA", "motivo": "x" * 900, "mensaje": "y" * 5000})
    assert d["area"] == "ingenieria" and len(d["motivo"]) == 300 and len(d["mensaje"]) <= 1500
    assert A.derivacion_validada("hola") is None and A.derivacion_validada(None) is None
