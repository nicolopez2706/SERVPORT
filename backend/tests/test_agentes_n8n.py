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
            "/api/agente/codigo/armar": "codigos_leer", "/api/agente/doc/escanear": "doc_escanear", "/api/agente/propuestas": "propuesta_crear",
            "/api/agente/ayuda": "ayuda_leer", "/api/agente/pedido/estado": "estado_leer", "/api/agente/resumen": "estado_leer", "/api/agente/z/resumen": "z_leer",
            "/api/agente/z/inconsistencias": "z_leer", "/api/agente/derivar/areas": "derivar_areas"}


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
               "escaner_doc": {"escanear_doc", "producto", "lista", "codigo_leer"},
               "guia": {"ayuda", "estado_pedido", "resumen", "derivar_areas"},
               "analista_z": {"z_resumen", "z_inconsistencias", "producto", "derivar_areas"}}
    for a, tools in nombres.items():
        texto = (RAIZ / "n8n_agentes" / "prompts" / f"{a}.md").read_text(encoding="utf-8")
        assert "[COMPLETAR" not in texto, a
        reales = {n["name"].split("__")[1] for n in F["nodes"] if n["type"] == "n8n-nodes-base.httpRequestTool" and n["name"].startswith(a + "__")}
        assert reales == tools, (a, reales ^ tools)
        for t in tools:
            assert f"`{t}" in texto, f"el prompt de {a} no explica la herramienta {t}"
    assert "[COMPLETAR" not in (RAIZ / "n8n_agentes" / "prompts" / "orquestador.md").read_text(encoding="utf-8")
    orq = (RAIZ / "n8n_agentes" / "prompts" / "orquestador.md").read_text(encoding="utf-8")
    for a in agentes.AGENTES:
        assert f"**{a}**" in orq, f"el orquestador no describe al subagente {a}"


def test_regla_de_ultima_revision_en_todos_los_prompts():
    for a in ("orquestador", "corrector_ldm", "cargador_magnus", "codificador", "escaner_doc", "guia", "analista_z", "_comunes"):
        texto = (RAIZ / "n8n_agentes" / "prompts" / f"{a}.md").read_text(encoding="utf-8").lower()
        assert "última" in texto and "revisi" in texto, a


def test_los_campos_json_de_las_propuestas_se_piden_como_json():
    prop = {n["name"]: n for n in F["nodes"] if n["name"].endswith("__crear_propuesta")}
    for n in prop.values():
        cuerpo = n["parameters"]["jsonBody"]
        assert "'json')" in cuerpo, n["name"]                # cambios / fuentes / campos: estructuras, no texto


# ------------------------------------------------------------------ modelos, consumo, tope de pasos y derivación a una persona
MODELOS_VALIDOS = {"claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"}


def test_ningun_nodo_manda_parametros_de_muestreo():
    """Los modelos 5.5 rechazan temperature / top_p / top_k con error 400: no puede quedar ninguno, ni en el nodo ni en la llamada directa."""
    txt = json.dumps(F)
    assert not re.search(r"temperature|top_p|topP|top_k|topK", txt)
    for n in F["nodes"]:
        if n["type"].endswith("lmChatAnthropic"):
            assert set(n["parameters"]["options"]) <= {"maxTokensToSample", "thinkingMode", "effort", "promptCaching"}, n["name"]


def test_modelo_esfuerzo_y_tope_de_cada_agente():
    from importlib import util
    spec = util.spec_from_file_location("generar", RAIZ / "n8n_agentes" / "generar.py")
    g = util.module_from_spec(spec); spec.loader.exec_module(g)
    assert set(g.AGENTES_CFG) == {"orquestador", *agentes.AGENTES}
    for nombre, c in g.AGENTES_CFG.items():
        assert c["modelo"] in MODELOS_VALIDOS and c["esfuerzo"] in ("low", "medium", "high") and 3 <= c["iter"] <= 8 and c["tokens"] >= 3000, nombre
        nodo = NODOS["Claude " + nombre]
        assert nodo["parameters"]["model"]["value"] == c["modelo"]
        o = nodo["parameters"]["options"]
        assert o["thinkingMode"] == "adaptive" and o["effort"] == c["esfuerzo"] and o["promptCaching"] == "5m" and o["maxTokensToSample"] == c["tokens"]
        assert NODOS["Orquestador" if nombre == "orquestador" else nombre]["parameters"]["options"]["maxIterations"] == c["iter"]
    # consumo: lo que solo consulta y explica va con el modelo chico; lo que razona y propone, con el mediano
    assert all(g.AGENTES_CFG[a]["modelo"] == g.HAIKU for a in ("guia", "analista_z", "escaner_doc"))
    assert all(g.AGENTES_CFG[a]["modelo"] == g.SONNET for a in ("orquestador", "corrector_ldm", "cargador_magnus", "codificador"))
    cuerpo = NODOS["Leer adjunto (sin herramientas)"]["parameters"]["jsonBody"]
    assert g.EXTRACTOR["modelo"] in cuerpo and "adaptive" in cuerpo and "output_config" in cuerpo


def test_los_prompts_dicen_el_tope_real_de_cada_agente():
    for a in agentes.AGENTES:
        texto = (RAIZ / "n8n_agentes" / "prompts" / f"{a}.md").read_text(encoding="utf-8")
        n = NODOS[a]["parameters"]["options"]["maxIterations"]
        assert f"**{n} iteraciones**" in texto, f"{a}: el prompt no dice su tope real ({n})"
    orq = (RAIZ / "n8n_agentes" / "prompts" / "orquestador.md").read_text(encoding="utf-8")
    assert f"**{NODOS['Orquestador']['parameters']['options']['maxIterations']} iteraciones**" in orq and "Máximo 4 llamadas a subagentes" in orq


def test_la_derivacion_esta_en_los_prompts_con_las_areas_del_catalogo():
    from app import derivaciones
    comunes = (RAIZ / "n8n_agentes" / "prompts" / "_comunes.md").read_text(encoding="utf-8")
    orq = (RAIZ / "n8n_agentes" / "prompts" / "orquestador.md").read_text(encoding="utf-8")
    for area in derivaciones.catalogo():
        if area in ("ingenieria", "abastecimiento", "administracion", "gerencia", "sistemas", "produccion"):
            assert f"`{area}`" in comunes and f"`{area}`" in orq, area
    assert "Siguiente paso" in orq and '"derivar"' in comunes and "limite_alcanzado" in orq


NODE = __import__("shutil").which("node")


def _js(nombre, entrada):
    import textwrap
    js = NODOS[nombre]["parameters"]["jsCode"]
    prog = textwrap.dedent("""
        const ENTRADA = { json: %s };
        const $input = { first: () => ENTRADA, all: () => [ENTRADA] };
        const cuerpo = async () => { %s };
        cuerpo().then((r) => console.log(JSON.stringify(r)), (e) => console.log(JSON.stringify({ error: String(e.message) })));
    """) % (json.dumps(entrada), js)
    r = subprocess.run([NODE, "-e", prog], capture_output=True, encoding="utf-8", errors="replace", timeout=20)   # node siempre escribe UTF-8; en Windows, text=True lo leería como cp1252 y estropearía los acentos
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.skipif(not NODE, reason="node no está instalado")
def test_verificar_salida_valida_la_derivacion():
    ok = {"respuesta": "Listo. **Siguiente paso:** derivar.", "acciones": [], "pendientes": [], "agentes_usados": ["guia"],
          "derivacion": {"area": "Ingenieria ", "motivo": "x" * 900, "mensaje": "consulta " + "y" * 4000}, "limite_alcanzado": True}
    o = _js("Verificar salida", {"output": json.dumps(ok)})[0]["json"]
    assert o["derivacion"]["area"] == "ingenieria" and len(o["derivacion"]["motivo"]) == 300 and len(o["derivacion"]["mensaje"]) == 1500 and o["limite_alcanzado"] is True
    malo = dict(ok, derivacion={"area": "marketing", "motivo": "Bearer abcdefghijklmnopqrstuvwxyz0123", "mensaje": ""})
    o = _js("Verificar salida", {"output": json.dumps(malo)})[0]["json"]
    assert o["derivacion"]["area"] == "" and "[oculto]" in o["derivacion"]["motivo"]                 # área inventada: que elija la persona; secretos fuera
    sin = _js("Verificar salida", {"output": json.dumps({"respuesta": "ok"})})[0]["json"]
    assert sin["derivacion"] is None and sin["limite_alcanzado"] is False
    crudo = _js("Verificar salida", {"output": "no soy json"})[0]["json"]
    assert crudo["formato_invalido"] and crudo["derivacion"]["area"] == ""                            # respuesta rara: igual se ofrece derivar


@pytest.mark.skipif(not NODE, reason="node no está instalado")
def test_respuesta_de_error_ofrece_derivar_en_vez_de_dejar_sin_salida():
    tope = _js("Respuesta de error", {"error": "Max iterations (8) reached. The agent could not complete the task within the allowed number of iterations."})[0]["json"]
    assert tope["ok"] is True and tope["limite_alcanzado"] is True and tope["derivacion"]["area"] == "" and "límite" in tope["respuesta"]
    falla = _js("Respuesta de error", {"error": "connect ECONNREFUSED"})[0]["json"]
    assert falla["limite_alcanzado"] is False and falla["derivacion"]["area"] == "sistemas"
    assert NODOS["Responder error"]["parameters"]["options"]["responseCode"] == 200                  # el portal recibe una respuesta normal con la derivación
