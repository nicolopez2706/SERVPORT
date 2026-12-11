# Pendientes y dudas — 11/12/2026 (para retomar)

Rama: `cronos/magnus-reloj-administracion` (todo lo hecho está subido). Los bloques de comandos dicen si van en **PowerShell COMÚN** o **ADMIN**.

## A. Ya hecho (en el repo, con tests: ~335 pasan)
- **Pase verde → azul**: el portal lee los pedidos «Confirmado» de Magnus (solo lectura), mira el color de las filas de la lista de materiales y propone: pasa / pasa con tarea a Abastecimiento / bloquea (naranja) / revisar. Una persona autoriza en `#/pase-azul`. El portal **no escribe en Magnus** (`magnus_api.py` listo pero apagado). → `docs/PASE_AZUL.md`
- **Escáner de listas de materiales de todo Z:** con porcentajes de blanco/amarillo/naranja por producto y familia, y detección de los casos donde la versión vigente está en Google Sheets. → `docs/ESCANER_LISTAS_MATERIALES.md`
- **Multi-agente en n8n** (orquestador + 4 subagentes: corrector de LDM, cargador Magnus, codificador, escáner de Doc_Productos), generado en `workflows/servport-agentes.json` desde los prompts de `n8n_agentes/prompts/`. API de herramientas para agentes en el portal con permisos por agente, límites, auditoría y propuestas que aprueba una persona. → `docs/AGENTES_N8N.md`
- **Asistente**: casilla «Agentes» y adjunto (PDF/foto) en la pestaña; pantalla **Propuestas de agentes** (`#/propuestas-agentes`).
- **Google (cuenta de servicio)**: módulo de lectura y edición controlada de las planillas de los accesos directos, `probar_google.py` y `auditar_accesos_google.py`. → `docs/GOOGLE_CUENTA_SERVICIO.md`

## B. Qué NO está verificado todavía (decirlo con honestidad)
- El flujo de n8n **no se corrió en una n8n real** (solo contra las definiciones oficiales de los nodos y tests estructurales). La primera ejecución puede pedir ajustes menores.
- Google: probado contra un Google simulado, **no contra el real** (falta crear la cuenta de servicio).
- Magnus: lectura por SQL en el servidor de oficina sin probar con datos reales de este desarrollo; API de escritura sin documentación.
- Lectura de colores de `.xls` reales de Z: no se validó (sí `.xlsx`, `.ods` real y `.xls` convertidos de prueba).
- Migración a SERVELECFIN01 y renombre a `servport`: **sin hacer**.

## C. Paso a paso para vos (en orden)
**1. Cuenta de servicio de Google** (la clave la manejás solo vos): seguir `docs/GOOGLE_CUENTA_SERVICIO.md`, pasos 1 a 9. Al final mandame (o pegá en el chat) solo el **resultado de `python auditar_accesos_google.py`** (el resumen de pantalla, no el archivo de clave).
**2. n8n**: seguir `docs/AGENTES_N8N.md`, «Puesta en marcha», pasos 1 a 7 (credencial de Anthropic, 4 credenciales Header Auth por agente, importar el JSON, probar). Si algún nodo falla, copiá el mensaje de error de n8n y lo corrijo en el generador.
**3. Completar los system prompts** marcados `[COMPLETAR n]` (lista en la sección E). Con tus respuestas los completo y regenero el flujo.
**4. Migrar SERVELECFIN01 (una sola vez, todo junto)**, con la guía de `docs/RENOMBRE_SERVPORT.md` (8 pasos). Conviene hacerlo **después** de los puntos 1 y 2 en tu PC, así llegás a la oficina con todo probado.
**5. Probar `permitir_reloj_flotante.ps1`** en una PC de la oficina.

## D. Pendientes míos (próxima sesión)
1. **Revisiones y obsoletos / accesos directos**: medir velocidad, no entrar a carpetas OBSOLETO, análisis más fiel e integral.
2. **Documento para Luca**: qué necesita aportar para codificar UPS, conversores, filtros de armónicos, RG y RGSC.
3. **Tareas de Cronos para Abastecimiento** cuando el pase a azul detecta amarillos (hoy solo se propone en el aviso).
4. Reintentos con firma (outbox + HMAC) para los eventos que el portal manda a n8n.
5. Completar `magnus_api.py` cuando llegue la documentación de Softech (pase a azul y alta de artículos).
6. Actualizar la guía de oficina cuando migremos (`C:\proyecto-servelec` → `C:\servport`).

## E. Dudas para transmitir (a Airsat/Softech/Abastecimiento/Ingeniería)
**A Maxi / Softech (Magnus):**
1. ¿Hay documentación de la API de Magnus? Necesito: dirección y método de autenticación; cómo **cambiar el estado de un pedido de «Confirmado» (verde) a «azul»**; cómo **dar de alta un artículo** (campos obligatorios: rubro/línea, unidad, tipo, depósito…); qué devuelve ante errores.
2. La API hoy **no tiene firewall**: ¿se puede restringir por IP (solo el servidor de la oficina) o poner un token? Hasta entonces el portal solo lee.
3. ¿Se puede crear un **usuario de SQL de solo lectura** para el portal? ¿Y probar en un entorno de prueba antes de producción?
4. ¿La empresa es Softech o «Airsat/Softage»? (mis notas dicen cosas distintas: confirmá el nombre correcto.)
**A Abastecimiento:** ¿qué datos son obligatorios para dar de alta un artículo comercial (amarillo)? ¿Qué plazo real usan (48 h–1 semana)?
**A Ingeniería:** ¿qué regla se usa para elegir entre revisiones de una lista? ¿Querés más criterios de inconsistencia en el escáner (por ejemplo, código dentro de la planilla distinto del de la carpeta)?
**A Luca:** manuales/instructivos de codificación para UPS, conversores, filtros de armónicos, RG y RGSC.
**Tuyas:** tu mensaje con el resumen de NotebookLM quedó cortado en «y además.» → ¿qué faltaba?

### Lista de `[COMPLETAR]` en los prompts (`n8n_agentes/prompts/`)
- `orquestador.md` (1): a quién derivar cada tema (ej.: codificación de familias sin instructivo → Luca).
- `corrector_ldm.md` (1): regla para elegir entre revisiones de una lista.
- `cargador_magnus.md` (2): convención de descripciones de artículos en Magnus; campos obligatorios del alta (según Softech/Abastecimiento).
- `codificador.md` (2): cómo elegir versión/revisión si el adjunto no la trae; equivalencias nombre comercial → opción del código.
- `escaner_doc.md` (1): criterios extra de inconsistencia.

## F. Sobre Magnus y tu incertidumbre
Que Salesforce ya haya conectado es buena señal: el patrón es el mismo (usuario técnico con permisos mínimos + clave en el servidor + prueba en solo lectura). Con Magnus el orden más seguro es: (1) usuario SQL de solo lectura → el portal ya lo usa para leer pedidos y artículos; (2) cuando llegue la documentación de la API, probar **primero en un entorno de prueba**, y recién después habilitar la escritura con `MAGNUS_API_ESCRIBIR=1`; (3) siempre con aprobación humana. Nada de esto escribe en Magnus hoy.

## G. Reglas que se mantienen
Z: y S: solo lectura; no leo claves ni credenciales (`CLAVES*.xlsx`, `.ini`, `.mdf`); las claves van solo en `.env` / n8n; nada se mergea a `main` sin tu OK; los agentes leen y proponen, las personas aprueban.
