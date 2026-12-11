"""Genera los flujos de n8n de avisos (Slack + correo) y de envío a Producción de los pedidos en azul.
Uso:  python n8n_agentes/generar_flujos.py            (reescribe workflows/servport-avisos.json y workflows/servport-azul-produccion.json)
      python n8n_agentes/generar_flujos.py --verificar (falla si lo del repo no coincide con lo que se generaría)
Los flujos vienen APAGADOS y sin credenciales cargadas; ver docs/GUIA_OPERATIVA.md (qué credencial va en cada nodo)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from generar import RAIZ, nid, nodo  # noqa: E402

PORTAL = "http://127.0.0.1:8000"
SALIDAS = {"servport-avisos.json": "avisos", "servport-azul-produccion.json": "produccion"}

# ------------------------------------------------------------------ JS de los nodos «Code»
JS_AVISOS = r"""// ===================== CONFIGURACIÓN (es lo único que hace falta editar) =====================
const CANALES = { pedidos: '#servport-pedidos', pase: '#servport-pase-azul', agentes: '#servport-agentes', control: '#servport-control' };
const CORREO_PARA = 'cobranzas@servelec.com.ar';          // quién recibe los correos de aviso (separar con comas)
const POR_CORREO = ['pedido_creado', 'pase_azul_pendiente', 'pase_azul_revisar', 'pase_azul_bloqueado', 'codigo_faltante', 'magnus_control', 'agente_propuesta'];
// ===============================================================================================
const entrada = $input.first().json;
const b = entrada.body ?? entrada;
if (!b || typeof b.event !== 'string') throw new Error('El aviso no tiene el formato del portal.');
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const mk = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');   // Slack mrkdwn
const o = b.order || {}, pz = b.pase_azul || null, ap = b.agente_propuesta || null, dv = b.derivacion || null;
let titulo = b.action || b.event, emoji = ':information_source:', canal = 'control', lineas = [], url = b.portal_url || '';
const L = (k, v) => { if (v !== undefined && v !== null && String(v) !== '') lineas.push([k, v]); };
if (b.event.startsWith('pedido') && o.id) {
  canal = 'pedidos'; emoji = ':clipboard:'; url = o.url || url;
  const cambio = o.type === 'codigo' ? `${o.from} → ${o.to}` : `Reemplazos de ${o.code}`;
  L('Pedido', `#${o.id}`); L('Cambio', cambio); L('Estado', o.status); L('Lo pidió', o.requested_by); L('Decidió', o.decided_by); L('Motivo', o.reason);
  if (o.planned) L('Alcance', `${o.planned.cells} celdas en ${o.planned.files} archivos`);
  if (o.result) L('Resultado', `${o.result.changes} cambios en ${o.result.files} archivos` + (o.result.failed ? ` · ${o.result.failed} con error` : ''));
} else if (b.event.startsWith('pase_azul') && pz) {
  canal = 'pase'; url = pz.url || url;
  emoji = { pase_azul_pendiente: ':large_blue_circle:', pase_azul_bloqueado: ':no_entry:', pase_azul_revisar: ':warning:', pase_azul_autorizado: ':white_check_mark:', pase_azul_rechazado: ':x:' }[b.event] || ':large_blue_circle:';
  L('Pedido', pz.pedido || pz.interno); L('Cliente', pz.cliente); L('Entrega', pz.entrega); L('Resultado', pz.motivo);
  (pz.equipos || []).slice(0, 8).forEach((e) => L(e.codigo, `${e.pase} · blanco ${e.blanco} / amarillo ${e.amarillo} / naranja ${e.naranja}`));
  if ((pz.tareas_abastecimiento || []).length) L('Para Abastecimiento', pz.tareas_abastecimiento.map((t) => `${t.codigo} (${t.filas_amarillas} filas, plazo ${t.plazo_dias} días)`).join('; '));
  L('Decidió', pz.decidido_por); L('Nota', pz.nota);
} else if (b.event === 'derivacion_consulta' && dv) {
  // Consulta que una persona derivó a otra área: va al canal y a los correos DEL ÁREA (los resuelve el portal, no se configuran acá).
  canal = 'derivacion'; emoji = ':speech_balloon:'; url = dv.url || url; titulo = `Consulta derivada a ${dv.area_nombre}`;
  L('Para', dv.area_nombre); L('De', `${dv.de_nombre || dv.de_email} (${dv.de_email})`); L('Consulta', dv.mensaje); L('Lo que se intentó antes', dv.contexto);
  L('Cómo responder', 'Respondele directamente a la persona (por mail o por Slack) y después marcá la consulta como atendida en SERVPORT.');
} else if (b.event.startsWith('agente_propuesta') && ap) {
  canal = 'agentes'; emoji = ':robot_face:'; url = ap.url || url;
  L('Agente', ap.agente); L('Propuesta', ap.resumen); L('Estado', ap.estado); L('Resultado', ap.resultado);
} else {
  if (b.event.startsWith('produccion') || b.event.startsWith('google')) emoji = ':factory:';
  L('Qué pasó', b.action); L('Detalle', b.detail); L('Quién', b.by);
}
const blocks = [
  { type: 'header', text: { type: 'plain_text', text: `${emoji} ${titulo}`.slice(0, 150), emoji: true } },
  { type: 'section', text: { type: 'mrkdwn', text: (lineas.map(([k, v]) => `*${mk(k)}:* ${mk(v)}`).join('\n') || mk(b.detail || ' ')).slice(0, 2900) } },
];
if (url) blocks.push({ type: 'actions', elements: [{ type: 'button', text: { type: 'plain_text', text: 'Abrir en SERVPORT' }, url, style: 'primary' }] });
blocks.push({ type: 'context', elements: [{ type: 'mrkdwn', text: `SERVPORT · ${mk(b.at || '')} · ${mk(b.by || 'sistema')}` }] });
const filas = lineas.map(([k, v]) => `<tr><td style="padding:6px 0;color:#6b7280;font-size:13px;width:140px;vertical-align:top">${esc(k)}</td><td style="padding:6px 0;font-size:14px">${esc(v)}</td></tr>`).join('');
const html = `<div style="font-family:Segoe UI,Arial,sans-serif;max-width:580px;margin:0 auto;color:#111827">
<div style="background:#1e3a5f;color:#fff;padding:16px 22px;border-radius:10px 10px 0 0"><div style="font-size:12px;opacity:.8;letter-spacing:.04em">SERVPORT · SERVELEC</div><div style="font-size:19px;font-weight:600;margin-top:4px">${esc(titulo)}</div></div>
<div style="border:1px solid #e5e7eb;border-top:0;padding:16px 22px 20px;border-radius:0 0 10px 10px"><table style="border-collapse:collapse;width:100%">${filas}</table>
${url ? `<p style="margin:18px 0 0"><a href="${esc(url)}" style="background:#1e3a5f;color:#fff;text-decoration:none;padding:10px 18px;border-radius:6px;font-size:14px;display:inline-block">Abrir en SERVPORT</a></p>` : ''}</div></div>`;
const texto = `${titulo}` + lineas.map(([k, v]) => ` · ${k}: ${v}`).join('') + (url ? ` ${url}` : '');
const deriva = canal === 'derivacion';
return [{ json: { evento: b.event, titulo, canal: deriva ? dv.slack_canal : CANALES[canal], slack: deriva ? !!dv.slack_canal : true,
  correo: deriva ? (dv.correos || []).length > 0 : POR_CORREO.includes(b.event), correo_para: deriva ? (dv.correos || []).join(',') : CORREO_PARA,
  responder_a: deriva ? dv.de_email : '', asunto: `SERVPORT: ${titulo}`.slice(0, 150), texto, html, blocks: JSON.stringify({ blocks }) } }];
"""

JS_EJEMPLO = r"""// Evento de ejemplo para probar los envíos sin esperar al portal (botón «Probar a mano»).
return [{ json: { body: { event: 'pase_azul_pendiente', action: 'Propuso pase a azul', target: 'pase#0', detail: 'Prueba de SERVPORT', by: 'Prueba', at: new Date().toISOString(),
  portal_url: 'http://localhost:8000', pase_azul: { id: 0, pedido: 'P-0000', cliente: 'CLIENTE DE PRUEBA SA', entrega: '2027-01-15', pase: 'pasa_con_tarea',
  motivo: 'Se puede pasar; hay insumos en amarillo que Abastecimiento tiene que codificar en Magnus.', equipos: [{ codigo: 'RIT4H2MA', pase: 'pasa_con_tarea', blanco: 26, amarillo: 2, naranja: 0 }],
  tareas_abastecimiento: [{ codigo: 'RIT4H2MA', filas_amarillas: 2, plazo_dias: 7 }], decidido_por: '', nota: '', url: 'http://localhost:8000/#/pase-azul/0' } } } }];
"""

JS_EJEMPLO_DERIVACION = r"""// Evento de ejemplo de una consulta derivada: sirve para probar el Slack y el correo de un área sin tocar el portal.
// Cambiá el canal y el correo de prueba por los tuyos (en el portal salen del catálogo de áreas).
return [{ json: { body: { event: 'derivacion_consulta', action: 'Derivó una consulta', target: 'deriv#0', detail: 'Prueba de SERVPORT', by: 'prueba@servelec.local', at: new Date().toISOString(),
  portal_url: 'http://localhost:8000', derivacion: { id: 0, area: 'sistemas', area_nombre: 'Sistemas', via: 'ambos', slack_canal: '#servport-sistemas', correos: ['cobranzas@servelec.com.ar'],
  de_nombre: 'Persona de prueba', de_email: 'prueba@servelec.local', mensaje: 'Consulta de prueba: ¿qué se tiene en cuenta para pasar un pedido a azul?',
  contexto: 'Los agentes no tenían una respuesta escrita para esto.', origen: 'asistente', creado: new Date().toISOString(), url: 'http://localhost:8000/#/derivaciones' } } } }];
"""

JS_MAIL_PRODUCCION = r"""// Arma el mail para Producción con los pedidos que pasaron a azul. En modo prueba el asunto lo dice y va solo a la dirección de prueba.
const r = $input.first().json;
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const prueba = r.modo !== 'real';
const ped = r.pedidos || [];
const fecha = (f) => (f ? String(f).slice(0, 10).split('-').reverse().join('/') : '—');
const bloques = ped.map((p) => {
  const eq = (p.equipos || []).map((e) => `<tr><td style="padding:4px 8px;border-top:1px solid #e5e7eb;font-family:Consolas,monospace">${esc(e.codigo)}</td><td style="padding:4px 8px;border-top:1px solid #e5e7eb">${esc(e.descripcion)}</td><td style="padding:4px 8px;border-top:1px solid #e5e7eb;text-align:right">${esc(e.cantidad ?? '')}</td></tr>`).join('');
  const pase = p.pase ? `<div style="font-size:12px;color:#6b7280;margin-top:6px">Pase autorizado por ${esc(p.pase.autorizado_por)} el ${esc(fecha(p.pase.fecha))}${(p.pase.tareas_abastecimiento || []).length ? ' · con insumos pendientes de Abastecimiento: ' + esc(p.pase.tareas_abastecimiento.join(', ')) : ''}</div>` : '';
  const obs = p.observaciones ? `<div style="font-size:13px;margin-top:6px"><b>Observaciones:</b> ${esc(p.observaciones)}</div>` : '';
  return `<div style="border:1px solid #d1d5db;border-radius:8px;padding:12px 14px;margin:12px 0">
<div style="font-size:15px"><b>Pedido ${esc(p.numero || p.interno)}</b> · ${esc(p.cliente)}</div>
<div style="font-size:13px;color:#374151">Nº interno Magnus ${esc(p.interno)} · Entrega pactada: <b>${esc(fecha(p.entrega))}</b></div>
<table style="border-collapse:collapse;width:100%;margin-top:8px;font-size:13px"><tr style="background:#f3f4f6;text-align:left"><th style="padding:4px 8px">Código</th><th style="padding:4px 8px">Descripción</th><th style="padding:4px 8px;text-align:right">Cant.</th></tr>${eq}</table>${obs}${pase}</div>`;
}).join('');
const aviso = prueba ? `<div style="background:#fef3c7;border:1px solid #f59e0b;padding:8px 12px;border-radius:6px;font-size:13px;margin-bottom:10px"><b>MODO PRUEBA.</b> Este mail es de control: no se marcó nada como enviado y no llegó a Producción.</div>` : '';
const resto = r.pendientes_total > ped.length ? `<p style="font-size:13px;color:#6b7280">Quedan ${r.pendientes_total - ped.length} pedido(s) más para el próximo aviso.</p>` : '';
const html = `<div style="font-family:Segoe UI,Arial,sans-serif;max-width:680px;margin:0 auto;color:#111827">
<div style="background:#1e3a5f;color:#fff;padding:16px 22px;border-radius:10px 10px 0 0"><div style="font-size:12px;opacity:.8;letter-spacing:.04em">SERVPORT · SERVELEC</div><div style="font-size:19px;font-weight:600;margin-top:4px">${ped.length} pedido(s) pasaron a azul</div></div>
<div style="border:1px solid #e5e7eb;border-top:0;padding:14px 22px 20px;border-radius:0 0 10px 10px">${aviso}<p style="margin:0 0 4px;font-size:14px">Ya están abiertos en Magnus y listos para producción:</p>${bloques}${resto}
<p style="font-size:12px;color:#6b7280;margin-top:16px">Aviso automático de SERVPORT. Si algo no coincide con Magnus, avisar a Sistemas.</p></div></div>`;
const texto = ped.map((p) => `Pedido ${p.numero || p.interno} · ${p.cliente} · entrega ${fecha(p.entrega)} · ${(p.equipos || []).length} equipo(s)`).join('\n');
return [{ json: { para: (r.para || []).join(','), asunto: `${prueba ? '[PRUEBA] ' : ''}SERVPORT: ${ped.length} pedido(s) pasaron a azul`, html, texto,
  internos: ped.map((p) => p.interno), lote: r.lote, modo: r.modo, cantidad: ped.length,
  resumen: ped.map((p) => `• ${p.numero || p.interno} — ${p.cliente} (entrega ${fecha(p.entrega)})`).join('\n') } }];
"""

JS_SLACK_OK = r"""// Texto del aviso a Slack cuando el mail a Producción salió bien.
const m = $('Armar el mail').first().json;
const r = $input.first().json || {};
const prueba = m.modo !== 'real';
const marc = prueba ? ' (modo prueba: no se marcó nada como enviado)' : ` (marcados en el portal: ${r.marcados ?? '?'})`;
return [{ json: { canal: '#servport-produccion', texto: `${prueba ? ':test_tube: [PRUEBA] ' : ':factory: '}Se avisó a Producción de ${m.cantidad} pedido(s) que pasaron a azul${marc}:\n${m.resumen}` } }];
"""

JS_SLACK_ERROR = r"""// Aviso a Slack cuando NO se pudo mandar el mail a Producción (los pedidos NO se marcan: se reintenta en la próxima corrida).
const m = $('Armar el mail').first().json;
return [{ json: { canal: '#servport-produccion', texto: `:rotating_light: No se pudo enviar el mail a Producción (${m.cantidad} pedido(s)). No se marcó nada: se reintenta solo en la próxima corrida. Revisar la credencial de Gmail en n8n.\n${m.resumen}` } }];
"""


def _cred(tipo, nombre):
    return {tipo: {"id": "", "name": nombre}}


def _if_true(nombre, izquierda, pos):
    return nodo(nombre, "n8n-nodes-base.if", 2.2,
                {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                                "conditions": [{"id": nid("cond-" + nombre), "leftValue": izquierda, "rightValue": True,
                                                "operator": {"type": "boolean", "operation": "true", "singleValue": True}}], "combinator": "and"}, "options": {}}, pos)


def _slack(nombre, canal_expr, texto_expr, pos, blocks_expr=None):
    p = {"authentication": "accessToken", "resource": "message", "operation": "post", "select": "channel",
         "channelId": {"__rl": True, "mode": "name", "value": canal_expr}, "otherOptions": {"unfurl_links": False, "includeLinkToWorkflow": False}}
    if blocks_expr:
        p.update({"messageType": "block", "blocksUi": blocks_expr, "text": texto_expr})
    else:
        p.update({"messageType": "text", "text": texto_expr})
    return nodo(nombre, "n8n-nodes-base.slack", 2.3, p, pos, _cred("slackApi", "Slack SERVPORT"), onError="continueRegularOutput")


def _gmail(nombre, para, asunto, html, pos, **extra):
    return nodo(nombre, "n8n-nodes-base.gmail", 2.1,
                {"sendTo": para, "subject": asunto, "emailType": "html", "message": html, "options": {"appendAttribution": False}},
                pos, _cred("gmailOAuth2", "Gmail SERVPORT"), **extra)


def _conectar(C, origen, destino, tipo="main", salida=0):
    C.setdefault(origen, {}).setdefault(tipo, [])
    while len(C[origen][tipo]) <= salida:
        C[origen][tipo].append([])
    C[origen][tipo][salida].append({"node": destino, "type": tipo, "index": 0})


def avisos():
    N, C = [], {}
    N.append(nodo("Aviso del portal", "n8n-nodes-base.webhook", 2,
                  {"httpMethod": "POST", "path": "servport-eventos", "authentication": "headerAuth", "responseMode": "onReceived", "options": {}},
                  (0, 200), _cred("httpHeaderAuth", "SERVPORT entrada eventos"), webhookId=nid("webhook-servport-eventos")))
    N.append(nodo("Probar a mano", "n8n-nodes-base.manualTrigger", 1, {}, (0, 420)))
    N.append(nodo("Evento de ejemplo", "n8n-nodes-base.code", 2, {"jsCode": JS_EJEMPLO}, (220, 420)))
    N.append(nodo("Probar derivación a mano", "n8n-nodes-base.manualTrigger", 1, {}, (0, 600)))
    N.append(nodo("Evento de ejemplo (consulta derivada)", "n8n-nodes-base.code", 2, {"jsCode": JS_EJEMPLO_DERIVACION}, (220, 600)))
    N.append(nodo("Armar avisos", "n8n-nodes-base.code", 2, {"jsCode": JS_AVISOS}, (440, 300)))
    N.append(_if_true("¿Va por Slack?", "={{ $json.slack }}", (680, 160)))
    N.append(_if_true("¿Va por correo?", "={{ $json.correo }}", (680, 420)))
    N.append(_slack("Avisar en Slack", "={{ $json.canal }}", "={{ $json.texto }}", (920, 120), "={{ $json.blocks }}"))
    g = _gmail("Enviar correo", "={{ $json.correo_para }}", "={{ $json.asunto }}", "={{ $json.html }}", (920, 420), onError="continueRegularOutput")
    g["parameters"]["options"]["replyTo"] = "={{ $json.responder_a }}"          # en una consulta derivada, «responder» le contesta a quien preguntó
    N.append(g)
    _conectar(C, "Aviso del portal", "Armar avisos")
    _conectar(C, "Probar a mano", "Evento de ejemplo")
    _conectar(C, "Evento de ejemplo", "Armar avisos")
    _conectar(C, "Probar derivación a mano", "Evento de ejemplo (consulta derivada)")
    _conectar(C, "Evento de ejemplo (consulta derivada)", "Armar avisos")
    _conectar(C, "Armar avisos", "¿Va por Slack?")
    _conectar(C, "Armar avisos", "¿Va por correo?")
    _conectar(C, "¿Va por Slack?", "Avisar en Slack", salida=0)
    _conectar(C, "¿Va por correo?", "Enviar correo", salida=0)
    return {"name": "SERVPORT · Avisos (Slack y correo)", "nodes": N, "connections": C, "active": False,
            "settings": {"executionOrder": "v1", "timezone": "America/Argentina/Cordoba", "saveDataErrorExecution": "all", "saveDataSuccessExecution": "none"},
            "pinData": {}, "meta": {"generadoPor": "n8n_agentes/generar_flujos.py"}}


def produccion():
    N, C = [], {}
    N.append(nodo("Cada 30 minutos (lunes a viernes)", "n8n-nodes-base.scheduleTrigger", 1.2,
                  {"rule": {"interval": [{"field": "cronExpression", "expression": "*/30 7-18 * * 1-5"}]}}, (0, 200)))
    N.append(nodo("Probar a mano", "n8n-nodes-base.manualTrigger", 1, {}, (0, 400)))
    N.append(nodo("Pedir pendientes al portal", "n8n-nodes-base.httpRequest", 4.2,
                  {"method": "GET", "url": PORTAL + "/api/produccion/pendientes", "authentication": "genericCredentialType", "genericAuthType": "httpHeaderAuth",
                   "options": {"timeout": 60000}}, (240, 300), _cred("httpHeaderAuth", "SERVPORT n8n"),
                  retryOnFail=True, maxTries=3, waitBetweenTries=5000))
    N.append(nodo("¿Hay pedidos para avisar?", "n8n-nodes-base.if", 2.2,
                  {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                                  "conditions": [{"id": nid("cond-hay-pedidos"), "leftValue": "={{ ($json.pedidos || []).length }}", "rightValue": 0,
                                                  "operator": {"type": "number", "operation": "gt"}}], "combinator": "and"}, "options": {}}, (480, 300)))
    N.append(nodo("Armar el mail", "n8n-nodes-base.code", 2, {"jsCode": JS_MAIL_PRODUCCION}, (720, 240)))
    N.append(_gmail("Enviar mail a Producción", "={{ $json.para }}", "={{ $json.asunto }}", "={{ $json.html }}", (960, 240), onError="continueErrorOutput"))
    N.append(nodo("Marcar como enviados en el portal", "n8n-nodes-base.httpRequest", 4.2,
                  {"method": "POST", "url": PORTAL + "/api/produccion/marcar", "authentication": "genericCredentialType", "genericAuthType": "httpHeaderAuth",
                   "sendBody": True, "specifyBody": "json",
                   "jsonBody": "={{ JSON.stringify({ internos: $('Armar el mail').first().json.internos, lote: $('Armar el mail').first().json.lote }) }}",
                   "options": {"timeout": 60000}}, (1200, 160), _cred("httpHeaderAuth", "SERVPORT n8n"), retryOnFail=True, maxTries=3, waitBetweenTries=5000))
    N.append(nodo("Texto del aviso (ok)", "n8n-nodes-base.code", 2, {"jsCode": JS_SLACK_OK}, (1440, 160)))
    N.append(_slack("Avisar en Slack (ok)", "={{ $json.canal }}", "={{ $json.texto }}", (1680, 160)))
    N.append(nodo("Texto del aviso (error)", "n8n-nodes-base.code", 2, {"jsCode": JS_SLACK_ERROR}, (1200, 380)))
    N.append(_slack("Avisar en Slack (error)", "={{ $json.canal }}", "={{ $json.texto }}", (1440, 380)))
    _conectar(C, "Cada 30 minutos (lunes a viernes)", "Pedir pendientes al portal")
    _conectar(C, "Probar a mano", "Pedir pendientes al portal")
    _conectar(C, "Pedir pendientes al portal", "¿Hay pedidos para avisar?")
    _conectar(C, "¿Hay pedidos para avisar?", "Armar el mail", salida=0)
    _conectar(C, "Armar el mail", "Enviar mail a Producción")
    _conectar(C, "Enviar mail a Producción", "Marcar como enviados en el portal", salida=0)
    _conectar(C, "Enviar mail a Producción", "Texto del aviso (error)", salida=1)
    _conectar(C, "Marcar como enviados en el portal", "Texto del aviso (ok)")
    _conectar(C, "Texto del aviso (ok)", "Avisar en Slack (ok)")
    _conectar(C, "Texto del aviso (error)", "Avisar en Slack (error)")
    return {"name": "SERVPORT · Pedidos en azul → Producción (mail)", "nodes": N, "connections": C, "active": False,
            "settings": {"executionOrder": "v1", "executionTimeout": 300, "timezone": "America/Argentina/Cordoba", "saveDataErrorExecution": "all", "saveDataSuccessExecution": "all"},
            "pinData": {}, "meta": {"generadoPor": "n8n_agentes/generar_flujos.py"}}


def generar():
    return {nombre: json.dumps(globals()[f](), ensure_ascii=False, indent=2) + "\n" for nombre, f in SALIDAS.items()}


if __name__ == "__main__":
    out = generar()
    if "--verificar" in sys.argv:
        for nombre, txt in out.items():
            ruta = RAIZ / "workflows" / nombre
            if not ruta.exists() or ruta.read_text(encoding="utf-8") != txt:
                raise SystemExit(f"workflows/{nombre} no coincide: correr  python n8n_agentes/generar_flujos.py")
        print("OK")
    else:
        for nombre, txt in out.items():
            (RAIZ / "workflows" / nombre).write_text(txt, encoding="utf-8")
            print("Escrito", nombre)
