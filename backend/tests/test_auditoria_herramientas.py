"""Auditoría de las herramientas que usan los agentes de n8n: cada una se llama con entradas buenas, vacías, larguísimas y raras, como las
mandaría un modelo de lenguaje. Nunca debe haber un error 500 ni un traceback, la respuesta tiene que ser JSON razonable y rápida."""
import json
import re
import time

import pytest

from test_agentes import ag, P                                   # noqa: F401  (fixture con datos inventados)
from test_core import env                                       # noqa: F401
from app.security import make_token
from app import agentes as A
from app.router import dispatch
from test_agentes_n8n import F

RARAS = ["", " ", "   ", "RIT4H2MA", "rit4h2ma", "RIT4H2MA 110 50 CD L", "GABRCI4HMA", "x" * 5000, "../../etc/passwd", "..\\..\\Windows\\win.ini",
         "'; DROP TABLE agentes;--", "<script>alert(1)</script>", "%00%27", "\u0000", "null", "None", "undefined", "NaN", "-1", "0", "99999999999999999999",
         "ej. 100", "todas", "todo", "🙂", "Ñandú ÁÉÍÓÚ", "RC", "rc", "version", "sin_lista", "fila_naranja", "fila_amarilla", "{}", "[]", "true", "1e999", "\n\n", "a\tb"]
TOOLS = [n for n in F["nodes"] if n["type"] == "n8n-nodes-base.httpRequestTool"]


def _params(n):
    return [p["name"] for p in n["parameters"].get("queryParameters", {}).get("parameters", [])]


def _ok(st, r, seg):
    assert st in (200, 400, 404, 429), (st, r)                              # nunca 500 ni 403 inesperado
    texto = json.dumps(r, ensure_ascii=False, default=str)
    assert "Traceback" not in texto and 'File "' not in texto
    assert len(texto) < 120_000, f"respuesta enorme ({len(texto)} caracteres)"
    assert seg < 8, f"tardó {seg:.1f} s"
    if st != 200:
        assert isinstance(r, dict) and r.get("detail"), r
        assert len(r["detail"]) < 500


@pytest.mark.parametrize("nodo", [n for n in TOOLS if n["parameters"]["method"] == "GET"], ids=lambda n: n["name"])
def test_herramientas_get_con_entradas_raras(ag, nodo):
    u, _ = ag
    agente = nodo["name"].split("__")[0]
    tok = make_token(A.correo(agente))
    ruta = nodo["parameters"]["url"].replace("http://127.0.0.1:8000", "")
    A._ventanas.clear()
    nombres = _params(nodo)
    casos = [dict()] + [{n: v for n in nombres} for v in RARAS] + [{n: RARAS[i % len(RARAS)] for i, n in enumerate(nombres)} for _ in range(3)]
    for q in casos:
        A._ventanas.clear()
        t0 = time.time()
        st, r = dispatch("GET", ruta, q, {}, tok)
        _ok(st, r, time.time() - t0)


def test_codigo_armar_con_valores_raros(ag):
    u, _ = ag
    tok = make_token(A.correo("codificador"))
    cuerpos = [{}, {"familia": ""}, {"familia": "RC"}, {"familia": "RC", "valores": ""}, {"familia": "RC", "valores": None}, {"familia": "RC", "valores": []},
               {"familia": "RC", "valores": "no es json"}, {"familia": "RC", "valores": '{"modelo": "RIT"}'}, {"familia": "RC", "valores": "{'modelo': 'RIT'}"},
               {"familia": "RC", "valores": {"modelo": "RIT", "tension": 4, "corriente": "H", "cadenas": 2, "version": "M"}},
               {"familia": "RC", "valores": {"modelo": ["RIT"], "tension": {"a": 1}}}, {"familia": 5, "valores": {"x": "y"}}, {"familia": "ZZ", "valores": {}},
               {"familia": "RC", "valores": {"modelo": "x" * 5000}}]
    for b in cuerpos:
        A._ventanas.clear()
        t0 = time.time()
        st, r = dispatch("POST", "/api/agente/codigo/armar", {}, b, tok)
        _ok(st, r, time.time() - t0)


def test_crear_propuesta_con_datos_raros(ag):
    u, _ = ag
    tok = make_token(A.correo("corrector_ldm"))
    cuerpos = [{}, {"tipo": ""}, {"tipo": "inventado", "datos": {}}, {"tipo": "corregir_ldm"}, {"tipo": "corregir_ldm", "datos": "texto"}, {"tipo": "corregir_ldm", "datos": []},
               {"tipo": "corregir_ldm", "datos": {"codigo_producto": "x" * 5000}, "clave": "k"}, {"tipo": "corregir_ldm", "datos": {"codigo_producto": ["a"]}, "clave": 5},
               {"tipo": 5, "datos": {}}, {"tipo": "corregir_ldm", "datos": {"codigo_producto": "RIT4H2MA", "cambios": "no es lista"}, "clave": "k2"}]
    for b in cuerpos:
        A._ventanas.clear()
        t0 = time.time()
        st, r = dispatch("POST", "/api/agente/propuestas", {}, b, tok)
        _ok(st, r, time.time() - t0)


def test_llamadas_en_paralelo_no_se_pisan(ag):
    """n8n puede pedir varias herramientas a la vez (subagentes en paralelo): ninguna falla por la base de datos ocupada."""
    import concurrent.futures as cf
    u, _ = ag
    A._ventanas.clear()
    pedidos = []
    for agente, ruta, q in [("corrector_ldm", "/api/agente/producto", {"codigo": "RIT4H2MA"}), ("corrector_ldm", "/api/agente/lista/comparar", {"codigo": "RIT4H2MA"}),
                            ("codificador", "/api/agente/codigo/leer", {"codigo": "RIT4H2MA"}), ("guia", "/api/agente/ayuda", {"pregunta": "colores de la lista"}),
                            ("guia", "/api/agente/resumen", {}), ("escaner_doc", "/api/agente/doc/escanear", {"familia": "RC"})] * 6:
        pedidos.append((make_token(A.correo(agente)), ruta, q))
    with cf.ThreadPoolExecutor(max_workers=12) as ex:
        res = list(ex.map(lambda p: dispatch("GET", p[1], p[2], {}, p[0]), pedidos))
    malos = [(st, r) for st, r in res if st != 200]
    assert not malos, malos[:3]
