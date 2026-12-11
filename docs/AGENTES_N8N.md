# Multi-agente en n8n (Asistente de SERVPORT)

Flujo: `workflows/servport-agentes.json` (se **genera** con `python n8n_agentes/generar.py` desde los prompts de `n8n_agentes/prompts/`; no editar el JSON a mano).

## Arquitectura
```
Asistente (portal) ─POST /api/assistant/agentes─> n8n webhook «servport-agentes» (clave en el encabezado)
   Validar entrada (tamaños, tipos, sesión) ─> [adjunto: lector SIN herramientas, extrae datos como JSON]
   ─> Orquestador (AI Agent + memoria por sesión)
        ├─ corrector_ldm    : compara los códigos de la lista de materiales con Magnus y propone correcciones
        ├─ cargador_magnus  : prepara altas de artículos en Magnus (propuesta; no escribe)
        ├─ codificador      : arma el código desde PDF/foto/descripción con las reglas de los instructivos
        └─ escaner_doc      : revisa Doc_Productos (solo lectura)
   ─> Verificar salida (JSON válido, sin claves) ─> respuesta al portal
```
Cada subagente es un nodo «AI Agent Tool» con **su propio modelo, su propio prompt y sus propias herramientas**; cada herramienta es una
llamada HTTP a `/api/agente/...` del portal con la credencial **de ese agente**.

## Defensas
- **Mínimo privilegio**: cada agente tiene un usuario de servicio en el portal (`agente.<nombre>@servelec.local`) y una lista de permisos (`agentes.AGENTES`); se apaga al instante con `python servicio_agentes.py --apagar <agente>`. Los tests comprueban que cada herramienta del flujo use solo permisos que su agente tiene.
- **Solo leen y proponen**: ningún agente aprueba ni escribe. Las propuestas quedan en «Propuestas de agentes» y las aprueba una persona (Ingeniería/Gerencia/Sistemas). Magnus: solo lectura mientras la API esté apagada. Google Sheets: edición solo tras aprobación, con `GOOGLE_ESCRIBIR=1`.
- **Inyección de instrucciones**: el contenido de PDFs/fotos/Excel es *dato*. El adjunto lo lee un paso aparte **sin herramientas**; el texto extraído entra entre marcas `[DATOS_DEL_ADJUNTO]`; los prompts lo repiten. Las propuestas pasan por reglas fijas del portal (el código tiene que existir en Magnus, la fila coincidir con la lista, el alta cumplir el instructivo), no por lo que "opine" el modelo.
- **Idempotencia**: cada propuesta lleva una `clave` (id de ejecución + producto): un reintento de n8n no duplica.
- **Límites**: 120 llamadas/min por agente, 6 consultas/min por persona, mensaje ≤ 2000 caracteres, adjunto ≤ 6 MB (PDF/PNG/JPG/WEBP), máximo de iteraciones por agente, tiempo máximo del flujo 300 s.
- **Siempre responde**: si falla un agente o el lector de adjuntos, el webhook devuelve un error ordenado.

## Puesta en marcha (paso a paso)
1. **Credencial de Anthropic en n8n**: Credentials → *Anthropic* → nombre exacto `Anthropic SERVPORT` → pegar la API key (en n8n, nunca en el portal ni en el chat).
2. **Tokens de los agentes** (PowerShell COMÚN, en `backend`): `python servicio_agentes.py` → imprime **un token por agente** (una sola vez; no los pegues en el chat).
3. **Credenciales en n8n**, tipo *Header Auth* (nombre del encabezado `Authorization`, valor `Bearer <token>`), una por agente, con **estos nombres exactos**: `SERVPORT agente corrector_ldm`, `SERVPORT agente cargador_magnus`, `SERVPORT agente codificador`, `SERVPORT agente escaner_doc`.
4. **Credencial de entrada**: *Header Auth* llamada `SERVPORT entrada agentes`, encabezado `X-Portal-Token`, valor = un secreto largo inventado.
5. **Importar** `workflows/servport-agentes.json` en n8n; abrir cada nodo con ⚠ y elegir la credencial correspondiente; **no activarlo todavía**.
6. En el `.env` del portal: `N8N_AGENTES_URL=<URL de producción del webhook>` y `N8N_AGENTES_SECRET=<el mismo secreto del paso 4>`; reiniciar el portal.
7. Probar con *Test workflow* en n8n y luego activarlo. En el portal: Asistente → tildar «Agentes».
8. Completar los system prompts marcados `[COMPLETAR n]` (ver lista abajo), correr `python n8n_agentes/generar.py` y reimportar.

## Pendiente de completar en los prompts (los marcamos juntos)
Buscar `[COMPLETAR` en `n8n_agentes/prompts/`: orquestador (a quién derivar cada tema), corrector (regla para elegir entre revisiones), cargador (convención de descripción en Magnus y campos obligatorios del alta según la API de Softech/Abastecimiento), codificador (versión/revisión cuando el adjunto no la trae; equivalencias nombre comercial → opción), escáner (criterios extra de inconsistencia).

## Nota
Este flujo se validó contra las definiciones oficiales de los nodos (paquetes de n8n) y con tests estructurales; **todavía no se ejecutó en una instancia real de n8n**: la primera corrida (paso 7) es la prueba de verdad.
