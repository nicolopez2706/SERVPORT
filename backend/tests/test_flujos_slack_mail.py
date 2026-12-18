"""Flujos de n8n de avisos (Slack + correo) y de envío a Producción: estructura, credenciales por nombre y, sobre todo, que el JS de los nodos «Code» ande de verdad."""
import json
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "n8n_agentes"))
import generar_flujos as GF  # noqa: E402

NODE = shutil.which("node")


def cargar(nombre):
    return json.loads((RAIZ / "workflows" / nombre).read_text(encoding="utf-8"))


def por_nombre(f):
    return {n["name"]: n for n in f["nodes"]}


def test_los_json_del_repo_son_los_que_genera_el_script():
    for nombre, txt in GF.generar().items():
        assert (RAIZ / "workflows" / nombre).read_text(encoding="utf-8") == txt, f"{nombre}: correr python n8n_agentes/generar_flujos.py"


def test_credenciales_solo_por_nombre_y_sin_valores():
    permitidas = {"slackApi": "Slack SERVPORT", "gmailOAuth2": "Gmail SERVPORT", "httpHeaderAuth": {"SERVPORT entrada eventos", "SERVPORT n8n"}}
    for nombre in GF.SALIDAS:
        for n in cargar(nombre)["nodes"]:
            for tipo, c in n.get("credentials", {}).items():
                assert set(c) == {"id", "name"} and c["id"] == ""
                ok = permitidas[tipo]
                assert c["name"] in (ok if isinstance(ok, set) else {ok})
    txt = "".join((RAIZ / "workflows" / n).read_text(encoding="utf-8") for n in GF.SALIDAS)
    for malo in ("xoxb-", "xapp-", "Bearer ey", "client_secret", "refresh_token"):
        assert malo not in txt


def test_avisos_webhook_con_clave_y_respuesta_inmediata():
    f = cargar("servport-avisos.json"); n = por_nombre(f)
    w = n["Aviso del portal"]
    assert w["parameters"]["authentication"] == "headerAuth" and w["parameters"]["responseMode"] == "onReceived" and w["parameters"]["path"] == "servport-eventos"
    assert n["Avisar en Slack"]["onError"] == "continueRegularOutput" and n["Enviar correo"]["onError"] == "continueRegularOutput"   # un Slack caído no frena el mail
    assert n["Avisar en Slack"]["parameters"]["messageType"] == "block" and n["Avisar en Slack"]["parameters"]["authentication"] == "accessToken"
    assert f["connections"]["Armar avisos"]["main"][0] == [{"node": "¿Va por Slack?", "type": "main", "index": 0}, {"node": "¿Va por correo?", "type": "main", "index": 0}]
    assert f["connections"]["¿Va por Slack?"]["main"][0][0]["node"] == "Avisar en Slack"
    assert n["Enviar correo"]["parameters"]["options"]["replyTo"] == "={{ $json.responder_a }}"          # «responder» le contesta a quien preguntó


def test_produccion_orden_correcto_y_nada_se_marca_si_el_mail_falla():
    f = cargar("servport-azul-produccion.json"); n = por_nombre(f); c = f["connections"]
    assert n["Cada 30 minutos (lunes a viernes)"]["parameters"]["rule"]["interval"][0]["expression"] == "*/30 7-18 * * 1-5"
    assert n["Enviar mail a Producción"]["onError"] == "continueErrorOutput"
    gmail = c["Enviar mail a Producción"]["main"]
    assert gmail[0][0]["node"] == "Marcar como enviados en el portal"          # salida OK → marca
    assert gmail[1][0]["node"] == "Texto del aviso (error)"                    # salida error → solo avisa, NO marca
    assert "Marcar como enviados en el portal" not in json.dumps(gmail[1])
    assert n["Marcar como enviados en el portal"]["parameters"]["url"].endswith("/api/produccion/marcar")
    assert n["Pedir pendientes al portal"]["parameters"]["url"].endswith("/api/produccion/pendientes")
    assert n["Pedir pendientes al portal"]["credentials"]["httpHeaderAuth"]["name"] == "SERVPORT n8n"
    assert c["¿Hay pedidos para avisar?"]["main"][0][0]["node"] == "Armar el mail" and len(c["¿Hay pedidos para avisar?"]["main"]) == 1


def codigo(f, nombre):
    return por_nombre(f)[nombre]["parameters"]["jsCode"]


def correr_js(js, entrada, extra=""):
    """Ejecuta el cuerpo de un nodo «Code» con node, simulando $input y $(). Devuelve el JSON de salida."""
    prog = textwrap.dedent("""
        const ENTRADA = { json: %s };
        const $input = { first: () => ENTRADA, all: () => [ENTRADA] };
        const $ = (nombre) => ({ first: () => (%s)[nombre] });
        const cuerpo = async () => { %s };
        cuerpo().then((r) => console.log(JSON.stringify(r)), (e) => { console.log(JSON.stringify({ error: String(e.message) })); });
    """) % (json.dumps(entrada), extra or "{}", js)
    r = subprocess.run([NODE, "-e", prog], capture_output=True, encoding="utf-8", errors="replace", timeout=20)   # node siempre escribe UTF-8; en Windows, text=True lo leería como cp1252 y estropearía los acentos
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.skipif(not NODE, reason="node no está instalado")
def test_js_avisos_pase_azul_y_escape():
    f = cargar("servport-avisos.json")
    ej = correr_js(codigo(f, "Evento de ejemplo"), {})
    out = correr_js(codigo(f, "Armar avisos"), ej[0]["json"])[0]["json"]
    assert out["canal"] == "#servport-pase-azul" and out["correo"] is True and "CLIENTE DE PRUEBA SA" in out["html"]
    bl = json.loads(out["blocks"])["blocks"]
    assert bl[0]["type"] == "header" and any(b["type"] == "actions" and b["elements"][0]["url"].startswith("http") for b in bl)
    sucio = {"body": {"event": "otro", "action": "<script>x</script> & \"q\"", "detail": "<b>", "by": "<i>"}}
    o2 = correr_js(codigo(f, "Armar avisos"), sucio)[0]["json"]
    assert "<script>" not in o2["html"] and "&lt;script&gt;" in o2["html"] and o2["correo"] is False and o2["canal"] == "#servport-control"
    assert "<" not in json.loads(o2["blocks"])["blocks"][1]["text"]["text"].replace("&lt;", "")
    assert "error" in correr_js(codigo(f, "Armar avisos"), {"body": {"nada": 1}})                  # entrada que no es del portal: falla explícito, no manda basura


@pytest.mark.skipif(not NODE, reason="node no está instalado")
def test_js_mail_a_produccion_modo_prueba_y_real():
    f = cargar("servport-azul-produccion.json")
    ped = [{"interno": 8003, "numero": "42", "cliente": "NUEVO <SA>", "entrega": "2026-12-20", "equipos": [{"codigo": "RDT4X1MA", "descripcion": "Rectificador", "cantidad": 3}],
            "pase": {"autorizado_por": "ing@x", "fecha": "2026-12-10", "tareas_abastecimiento": ["RDT4X1MA"]}, "observaciones": "urgente"}]
    base = {"pedidos": ped, "para": ["produccion@x", "jefe@x"], "lote": "L1", "pendientes_total": 3}
    real = correr_js(codigo(f, "Armar el mail"), dict(base, modo="real"))[0]["json"]
    assert real["para"] == "produccion@x,jefe@x" and real["internos"] == [8003] and real["lote"] == "L1" and not real["asunto"].startswith("[PRUEBA]")
    assert "NUEVO &lt;SA&gt;" in real["html"] and "20/12/2026" in real["html"] and "MODO PRUEBA" not in real["html"] and "Quedan 2 pedido(s) más" in real["html"]
    prueba = correr_js(codigo(f, "Armar el mail"), dict(base, modo="prueba"))[0]["json"]
    assert prueba["asunto"].startswith("[PRUEBA]") and "MODO PRUEBA" in prueba["html"]


@pytest.mark.skipif(not NODE, reason="node no está instalado")
def test_js_avisos_de_slack_de_produccion():
    f = cargar("servport-azul-produccion.json")
    m = {"modo": "real", "cantidad": 1, "resumen": "• 42 — X (entrega 20/12/2026)"}
    extra = "{'Armar el mail': { json: %s }}" % json.dumps(m)
    ok = correr_js(codigo(f, "Texto del aviso (ok)"), {"marcados": 1}, extra=extra)
    assert "Se avisó a Producción" in ok[0]["json"]["texto"] and "marcados en el portal: 1" in ok[0]["json"]["texto"] and ok[0]["json"]["canal"] == "#servport-produccion"
    err = correr_js(codigo(f, "Texto del aviso (error)"), {}, extra=extra)
    assert "No se pudo enviar" in err[0]["json"]["texto"] and "No se marcó nada" in err[0]["json"]["texto"]


@pytest.mark.skipif(not NODE, reason="node no está instalado")
def test_js_consulta_derivada_va_al_canal_y_correos_del_area():
    f = cargar("servport-avisos.json")
    ej = correr_js(codigo(f, "Evento de ejemplo (consulta derivada)"), {})
    out = correr_js(codigo(f, "Armar avisos"), ej[0]["json"])[0]["json"]
    assert out["canal"] == "#servport-sistemas" and out["slack"] is True and out["correo"] is True
    assert out["correo_para"] == "cobranzas@servelec.com.ar" and out["responder_a"] == "prueba@servelec.local"
    assert out["titulo"] == "Consulta derivada a Sistemas" and "Persona de prueba" in out["html"]
    assert "Respondele directamente" in out["texto"]
    # solo por Slack (el área no tiene correo cargado): no sale correo
    ev = ej[0]["json"]
    ev["body"]["derivacion"]["correos"] = []
    o2 = correr_js(codigo(f, "Armar avisos"), ev)[0]["json"]
    assert o2["correo"] is False and o2["slack"] is True
    # solo por mail (sin canal de Slack): no sale Slack
    ev["body"]["derivacion"].update(correos=["x@servelec.com.ar"], slack_canal="")
    o3 = correr_js(codigo(f, "Armar avisos"), ev)[0]["json"]
    assert o3["slack"] is False and o3["correo"] is True
    # lo que escribe la persona no puede inyectar HTML en el correo ni formato en Slack
    ev["body"]["derivacion"].update(mensaje="<script>alert(1)</script> & <b>x</b>", slack_canal="#servport-sistemas")
    o4 = correr_js(codigo(f, "Armar avisos"), ev)[0]["json"]
    assert "<script>" not in o4["html"] and "&lt;script&gt;" in o4["html"]
    assert "<script>" not in json.loads(o4["blocks"])["blocks"][1]["text"]["text"]


def test_cada_flujo_tiene_a_lo_sumo_un_manual_trigger():
    """n8n (2.x) rechaza un segundo «Manual Trigger» en el mismo flujo ('Only one Manual Trigger node is allowed'): al importar se pierde y la prueba no arranca."""
    for f in sorted((RAIZ / "workflows").glob("*.json")):
        nodos = json.loads(f.read_text(encoding="utf-8"))["nodes"]
        assert sum(1 for n in nodos if n["type"].endswith("manualTrigger")) <= 1, f.name


def test_un_solo_clic_de_prueba_manda_pase_azul_y_consulta_derivada():
    d = cargar("servport-avisos.json")
    destinos = {c["node"] for c in d["connections"]["Probar a mano"]["main"][0]}
    assert destinos == {"Evento de ejemplo", "Evento de ejemplo (consulta derivada)"}
