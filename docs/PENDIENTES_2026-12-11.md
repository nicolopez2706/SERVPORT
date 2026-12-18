# Pendientes y dudas — 11/12/2026 (para retomar)

Rama: `cronos/magnus-reloj-administracion` (todo lo hecho está subido). Los bloques de comandos dicen si van en **PowerShell COMÚN** o **ADMIN**.
El paso a paso detallado, módulo por módulo (credenciales, Slack, mail, derivaciones, Magnus oculto, mensajes listos para mandar) está en **`docs/GUIA_OPERATIVA.md`**: este archivo es el resumen para retomar.

## A. Ya hecho (en el repo, con tests: **410 pasan**)
- **Pase verde → azul**: el portal lee los pedidos «Confirmado» de Magnus (solo lectura), mira el color de las filas de la lista de materiales y propone: pasa / pasa con tarea a Abastecimiento / bloquea (naranja) / revisar. Una persona autoriza en `#/pase-azul`. El pase real se hace en Magnus: el portal **no escribe en Magnus** (`magnus_api.py` listo pero apagado). Siempre se elige **la última revisión**. → `docs/PASE_AZUL.md`
- **Aviso a Producción**: cuando un pedido pasa a azul en Magnus, flujo de n8n con mail + Slack (modo prueba por defecto, línea de base, reintento si falla). → `docs/GUIA_OPERATIVA.md` §6
- **Escáner de listas de materiales de todo Z** (porcentajes de blanco/amarillo/naranja) y **números e inconsistencias de Z** consultables desde el Asistente (se recalculan en segundo plano, con la base del porcentaje a la vista). → `docs/ESCANER_LISTAS_MATERIALES.md`
- **Multi-agente en n8n con 6 agentes** (corrector de LDM, cargador Magnus, codificador, escáner de Doc_Productos, **guía** y **analista de Z**), cada uno con su modelo, su **tope de pasos** y su credencial; system prompts **completos**; salida validada y derivación si falla. → `docs/AGENTES_N8N.md`
- **Asistente = punto de unión** de los módulos: explica cómo funciona el sistema (ayuda curada), dice el estado de un pedido, da números/incoherencias de Z, cambia/busca códigos y **deriva a una persona**.
- **Derivar a una persona** (Ingeniería, Abastecimiento, Administración, Gerencia, Sistemas, Producción) por **Slack y/o mail**, con registro, auditoría, pantalla «Consultas derivadas» y límites. Los agentes solo *sugieren* el área; la persona aprieta el botón.
- **Modelos y consumo**: todo en **Mistral** (decisión del 14/12/2026): Large 4 (*Public Preview*; alternativa `mistral-large-2512`) para razonar con datos y leer adjuntos, Small para explicar cifras ya calculadas (guía, analista, escáner); temperatura 0,2. Tabla y costos estimados en `docs/AGENTES_N8N.md`. **Los nombres de modelo se confirman en la cuenta de Nico con `backend/probar_mistral.py`** antes de importar el flujo.
- **Magnus oculto** en SERVELECFIN01: `scripts/windows/configurar_magnus_oculto.ps1` + el vigilante (hecho, **sin probar en Windows**; antes hay que confirmar con Softech si hace falta).
- **Google (cuenta de servicio)**: lectura y edición controlada de las planillas de los accesos directos. → `docs/GOOGLE_CUENTA_SERVICIO.md`
- **Endurecimiento**: XML seguro, claves con `usedforsecurity=False`, tokens de agente restringidos a `/api/agente/*`, límites por agente/persona, escaneo general (`scripts/escaneo_general.py`, informes en `docs/escaneo/`).

## B. Qué NO está verificado todavía (decirlo con honestidad)
- Los **tres flujos de n8n no se corrieron en una n8n real** (solo contra las definiciones oficiales de los nodos, tests estructurales y los nodos de código ejecutados con Node). La primera ejecución puede pedir ajustes menores.
- **Slack y Gmail**: ningún mensaje real se envió.
- La llamada directa del lector de adjuntos (`document_url`/`image_url` + `response_format`) sigue la documentación de Mistral y se prueba con `probar_mistral.py`; que el nodo HTTP use la credencial `Mistral SERVPORT` se verifica recién en n8n (si falla con 401/400, copiar el mensaje).
- **Costos por consulta**: son estimaciones con el tamaño real de los prompts; medir en la consola de Mistral y en n8n.
- Google: probado contra un Google simulado, **no contra el real** (falta crear la cuenta de servicio).
- Magnus: lectura por SQL sin probar con datos reales de este desarrollo; la API de escritura no tiene documentación (**los campos se descubren al usarla**); **Magnus oculto sin probar en Windows**.
- Lectura de colores de `.xls` reales de Z: no se validó (sí `.xlsx`, `.ods` real y `.xls` convertidos de prueba).
- Migración a SERVELECFIN01 y renombre a `servport` en la oficina: **sin hacer**.

## C. Paso a paso para vos (en orden)
La lista de verificación completa está en `docs/GUIA_OPERATIVA.md` §14. Resumen:
1. **n8n reciente** (verificado con 2.47.7: trae el nodo de Mistral; no hace falta actualizar si ya la tenés) y **probar la cuenta de Mistral** con `backend/probar_mistral.py`.
2. **Credenciales de n8n** con los nombres exactos (tabla de `GUIA_OPERATIVA.md` §0): `Mistral SERVPORT`, `SERVPORT entrada agentes`, `SERVPORT agente <6 nombres>`, `SERVPORT entrada eventos`, `SERVPORT n8n`, `Slack SERVPORT`, `Gmail SERVPORT`.
3. **Slack**: crear la app y los canales (§2); **Gmail**: OAuth interno (§3).
4. **Importar y probar los 3 flujos** (`workflows/*.json`) con los botones de prueba; recién después activarlos. Si un nodo falla, copiá el mensaje de error de n8n.
5. **Cargar los correos de cada área** en `backend\data\derivaciones.json` (§5) y probar «derivar a Sistemas».
6. **Cuenta de servicio de Google** (la clave la manejás solo vos): `docs/GOOGLE_CUENTA_SERVICIO.md`, pasos 1 a 9; mandarme solo el resumen de `python auditar_accesos_google.py`.
7. **Mandar los pedidos** (§11): Airsat, Softech, administrador de Google y de Slack, Abastecimiento, Luca, Gerencia.
8. **Migrar SERVELECFIN01 (una sola vez, todo junto)**, con `docs/RENOMBRE_SERVPORT.md` (8 pasos), después de probar lo anterior en tu PC. Luego `configurar_magnus_oculto.ps1 -Probar` si Softech confirma que hace falta.
9. **Probar `permitir_reloj_flotante.ps1`** en una PC de la oficina.

## D. Pendientes míos (próxima sesión)
1. **Revisiones y obsoletos / accesos directos**: medir velocidad, no entrar a carpetas OBSOLETO, análisis más fiel e integral.
2. **Documento para Luca**: qué necesita aportar para codificar UPS, conversores, filtros de armónicos, RG y RGSC (el pedido corto está en `GUIA_OPERATIVA.md` §11).
3. **Tareas de Cronos para Abastecimiento** cuando el pase a azul detecta amarillos (hoy solo se propone en el aviso).
4. Reintentos con firma (outbox + HMAC) para los eventos que el portal manda a n8n.
5. Completar `magnus_api.py` cuando llegue la documentación de Softech (pase a azul y alta de artículos; mostrar `campos_pendientes` en «Propuestas de agentes»).
6. Actualizar la guía de oficina y la memoria cuando migremos (`C:\proyecto-servelec` → `C:\servport`).
7. Opcional: refresco semanal de las estadísticas de Z desde n8n; Administración/Colaborador no pueden usar el Asistente (piden `view`) pero sí «Consultas derivadas».

## E. Dudas para transmitir
Los mensajes están redactados en `docs/GUIA_OPERATIVA.md` §11. Las preguntas, en una línea cada una:
**A Bpup (Maxi) y Softech (dueña de Magnus)** — la guía de la API ya llegó (14/12/2026, `docs/MAGNUS_API.md`); queda lo de su sección 10:
1. Documentación de la API: dirección, autenticación, **cambiar un pedido de «Confirmado» (verde) a «azul»** y **dar de alta un artículo** (campos obligatorios), errores.
2. Restringir la API por IP o con token (hoy no tiene firewall) → hasta entonces el portal solo lee.
3. **Usuario de SQL de solo lectura** y un **entorno de prueba**.
4. **Nombre exacto del estado «azul»** de un pedido.
5. ¿Hace falta el cliente `Magnus_f.exe` abierto para exportar/consultar o alcanza con el servicio `mgs_serv*`? ¿Puede abrirse sin ventana? ¿Pide usuario y clave al iniciar?
6. ¿En qué servidor está la unidad S: (192.168.1.8 o Cba01-srv-db02)?
**A Airsat (administra el servidor):** ruta de red exacta de S:; inicio de sesión automático en SERVELECFIN01 (o alternativa); salida del firewall a Mistral (api.mistral.ai), Slack y Google.
**A Abastecimiento:** datos obligatorios del alta de un artículo comercial (amarillo), plazo real (48 h–1 semana) y mail/canal de derivación.
**A Ingeniería (Luca):** manuales de codificación para UPS, conversores, filtros de armónicos, RG, RGSC y las subfamilias de transformadores faltantes; mail/canal de derivación.
**A Gerencia (Priscila):** mail destino del aviso de «pasados a azul» y mail/canal de derivación.
**Administración y Sistemas:** mail/canal de derivación.
**Confirmar el nombre:** mis notas dicen «Softech», «Airsat» y «Softage».
**Tuyas:** tu mensaje con el resumen de NotebookLM quedó cortado en «y además.» → ¿qué faltaba?

## F. Sobre Magnus y tu incertidumbre
Que Salesforce ya haya conectado es buena señal: el patrón es el mismo (usuario técnico con permisos mínimos + clave en el servidor + prueba en solo lectura). Con Magnus el orden más seguro es: (1) usuario SQL de solo lectura → el portal ya lo usa para leer pedidos y artículos; (2) cuando llegue la documentación de la API, probar **primero en un entorno de prueba**, y recién después habilitar la escritura con `MAGNUS_API_ESCRIBIR=1`; (3) siempre con aprobación humana. Nada de esto escribe en Magnus hoy. Lo que la API devuelve **se descubre al usarla**: ni el portal ni los agentes inventan campos.

## G. Reglas que se mantienen
Z: y S: solo lectura; no leo claves ni credenciales (`CLAVES*.xlsx`, `.ini`, `.mdf`); las claves van solo en `.env` / n8n; nada se mergea a `main` sin tu OK; los agentes leen y proponen, las personas aprueban; los datos de Cronos (valores hora, importes) nunca llegan a un agente.
