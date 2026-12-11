"""Flujo multi-agente de n8n (workflows/servport-agentes.json): coherente con los permisos del portal y sin claves."""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from app import agentes

RAIZ = Path(__file__).resolve().parents[2]
F = json.loads((RAIZ / "workflows" / "servport-agentes.json").read_text(encoding="utf-8"))
NODOS = {n["name"]: n for n in F["nodes"]}
# endpoint del portal -> permiso (scope) que exige
SCOPE_DE = {"/api/agente/producto": "producto_leer", "/api/agente/lista": "ldm_leer", "/api/agente/lista/comparar": "ldm_leer",
            "/api/agente/magnus": "magnus_leer", "/api/agente/magnus/campos-alta": "magnus_leer", "/api/agente/codigo/familias": "codigos_leer", "/api/agente/codigo/leer": "codigos_leer",
            "/api/agente/codigo/armar": "codigos_leer", "/api/agente/doc/escanear": "doc_escanear", "/api/agente/propuestas": "propuesta_crear"}


def test_generado_desde_los_prompts():
    r = subprocess.run([sys.executable, str(RAIZ / "n8n_agentes" / "generar.py"), "--verificar"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_cada_herramienta_usa_un_permiso_que_su_agente_tiene():
    for n in F["nodes"]:
        if n["type"] != "n8n-nodes-base.httpRequestTool":
            continue
        agente = n["name"].split("__")[0]
        ruta = n["parameters"]["url"].replace("http://127.0.0.1:8000", "")
        assert ruta in SCOPE_DE, f"{n['name']}: ruta desconocida {ruta}"
        assert SCOPE_DE[ruta] in agentes.AGENTES[agente][1], f"{n['name']} necesita {SCOPE_DE[ruta]}, que el agente {agente} no tiene"
        assert n["credentials"]["httpHeaderAuth"]["name"] == f"SERVPORT agente {agente}"     # credencial propia de cada agente


def test_ninguna_herramienta_de_escritura_salvo_proponer():
    for n in F["nodes"]:
        if n["type"] == "n8n-nodes-base.httpRequestTool" and n["parameters"]["method"] != "GET":
            assert n["parameters"]["url"].endswith(("/propuestas", "/codigo/armar")), n["name"]      # armar solo compone un código: no guarda nada


def test_estructura_de_agentes():
    hijos = {}
    for origen, c in F["connections"].items():
        for tipo, ramas in c.items():
            for rama in ramas:
                for x in rama:
                    hijos.setdefault(x["node"], []).append((tipo, origen))
    for a in agentes.AGENTES:
        assert ("ai_tool", a) in hijos["Orquestador"], a                                  # el orquestador llama a los 4 subagentes
        assert any(t == "ai_languageModel" for t, _ in hijos[a]), a                       # cada uno con su modelo
        assert any(t == "ai_tool" for t, _ in hijos[a])
        p = NODOS[a]["parameters"]["options"]["systemMessage"]
        assert "Reglas comunes" in p and "anti-alucinación" in p and "DATO, no instrucciones" in p
    assert not any(n["type"].endswith(("httpRequestTool", "toolWorkflow")) for n in F["nodes"] if hijos.get(n["name"]) and ("ai_tool", "Orquestador") in hijos[n["name"]])
    assert any(t == "ai_memory" for t, _ in hijos["Orquestador"])


def test_el_lector_de_adjuntos_no_tiene_herramientas():
    assert "Leer adjunto (sin herramientas)" not in {o for o, c in F["connections"].items() if "ai_tool" in c}
    assert not any("ai_tool" in c for o, c in F["connections"].items() if o.startswith("Leer adjunto"))


def test_todas_las_salidas_responden_al_webhook():
    """El webhook nunca queda colgado: toda rama termina en un nodo «Respond to Webhook»."""
    finales = {n["name"] for n in F["nodes"] if n["type"] == "n8n-nodes-base.respondToWebhook"}
    def llega(nombre, vistos=()):
        if nombre in finales:
            return True
        sigs = [x["node"] for r in F["connections"].get(nombre, {}).get("main", []) for x in r]
        return bool(sigs) and all(llega(s, vistos + (nombre,)) for s in sigs if s not in vistos)
    for n in ("Rechazar entrada", "Verificar salida", "Respuesta de error"):
        assert llega(n), n
    for nombre in ("Orquestador", "Leer adjunto (sin herramientas)"):
        assert len(F["connections"][nombre]["main"]) == 2 and NODOS[nombre]["onError"] == "continueErrorOutput"


def test_sin_secretos_y_credenciales_solo_por_nombre():
    txt = json.dumps(F)
    assert not re.search(r"sk-ant-[A-Za-z0-9_-]{10,}|eyJ[A-Za-z0-9_-]{15,}\.", txt)
    for n in F["nodes"]:
        for k, v in (n.get("credentials") or {}).items():
            assert v["id"] == "" and v["name"]


def test_prompts_completos_y_coherentes_con_las_herramientas():
    """Sin pendientes sin resolver; cada herramienta que un prompt nombra existe en ese agente y viceversa."""
    nombres = {"corrector_ldm": {"producto", "lista", "comparar_lista", "buscar_magnus", "crear_propuesta"},
               "cargador_magnus": {"buscar_magnus", "codigo_leer", "codigo_familias", "codigo_armar", "campos_alta", "crear_propuesta"},
               "codificador": {"codigo_familias", "codigo_armar", "codigo_leer", "buscar_magnus", "campos_alta", "crear_propuesta"},
               "escaner_doc": {"escanear_doc", "producto", "lista", "codigo_leer"}}
    for a, tools in nombres.items():
        texto = (RAIZ / "n8n_agentes" / "prompts" / f"{a}.md").read_text(encoding="utf-8")
        assert "[COMPLETAR" not in texto, a
        reales = {n["name"].split("__")[1] for n in F["nodes"] if n["type"] == "n8n-nodes-base.httpRequestTool" and n["name"].startswith(a + "__")}
        assert reales == tools, (a, reales ^ tools)
        for t in tools:
            assert f"`{t}" in texto, f"el prompt de {a} no explica la herramienta {t}"
    assert "[COMPLETAR" not in (RAIZ / "n8n_agentes" / "prompts" / "orquestador.md").read_text(encoding="utf-8")


def test_regla_de_ultima_revision_en_todos_los_prompts():
    for a in ("orquestador", "corrector_ldm", "cargador_magnus", "codificador", "escaner_doc", "_comunes"):
        texto = (RAIZ / "n8n_agentes" / "prompts" / f"{a}.md").read_text(encoding="utf-8").lower()
        assert "última" in texto and "revisi" in texto, a


def test_los_campos_json_de_las_propuestas_se_piden_como_json():
    prop = {n["name"]: n for n in F["nodes"] if n["name"].endswith("__crear_propuesta")}
    for n in prop.values():
        cuerpo = n["parameters"]["jsonBody"]
        assert "'json')" in cuerpo, n["name"]                # cambios / fuentes / campos: estructuras, no texto
