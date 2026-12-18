# Multi-agente en n8n (Lexa, la asistente de SERVPORT)

> **Lexa** (el 16/12/2026) reemplazó al «orquestador». Su personalidad, su memoria por persona, la vía rápida de charla y la cara están en [`LEXA.md`](LEXA.md). Este documento sigue siendo la referencia de los subagentes, los modelos, los topes y las defensas.

Flujo: `workflows/servport-agentes.json` (se **genera** con `python n8n_agentes/generar.py` desde los prompts de `n8n_agentes/prompts/`; no editar el JSON a mano).
Los system prompts están **completos** (ya no quedan marcas `[COMPLETAR]`). Lo que cada agente no sabe lo pregunta o lo deriva a una persona.

## Arquitectura
```
Asistente (portal) ─POST /api/assistant/agentes─> n8n webhook «servport-agentes» (clave en el encabezado)
   Validar entrada (tamaños, tipos, sesión) ─> [adjunto: lector SIN herramientas, extrae datos como JSON]
   ─> «¿Es charla?» (reglas fijas, sin IA): saludo, gracias, «¿qué podés hacer?», preguntas frecuentes
        ├─ sí ─> Lexa charla (modelo chico, sin datos; si duda contesta ESCALAR) ─> Verificar salida
        └─ no ─> Lexa (AI Agent grande + memoria por sesión; decide a quién llamar)
        ├─ corrector_ldm    : compara los códigos de la lista de materiales con Magnus y propone correcciones
        ├─ cargador_magnus  : prepara altas de artículos en Magnus (propuesta; no escribe)
        ├─ codificador      : arma el código desde PDF/foto/descripción con las reglas de los instructivos
        ├─ escaner_doc      : revisa Doc_Productos al momento (solo lectura)
        ├─ guia             : explica cómo funciona SERVPORT y dice en qué estado está un pedido (pase a azul, Producción)
        └─ analista_z       : números e inconsistencias de las carpetas de Z (los calcula el portal; el agente solo los copia)
   ─> Verificar salida (JSON válido, sin claves, derivación validada) ─> respuesta al portal
        └─ si algo falla o se agota el tope de pasos: «Respuesta de error» ofrece derivar a una persona (nunca queda sin salida)
```
Cada subagente es un nodo «AI Agent Tool» con **su propio modelo, su propio prompt, su propio tope de pasos y sus propias herramientas**; cada
herramienta es una llamada HTTP a `/api/agente/...` del portal con la credencial **de ese agente**.

**Lexa es el punto de unión de los módulos.** Sin agentes (modo común, gratis y sin que ningún dato salga de la oficina) contesta con reglas:
buscar y cambiar códigos, estado de pedidos, **cómo funciona el sistema** (ayuda curada), **números e inconsistencias de Z**, **estado de un pedido
en el pase a azul** y **derivar a una persona**. Con **Lexa (IA)** activada, ella reparte lo que necesite razonar o leer adjuntos.

## Modelos y consumo (por agente)
**Proveedor: Mistral (todo unificado, decisión del 14/12/2026).** Una sola credencial en n8n (`Mistral SERVPORT`, tipo *Mistral Cloud API*) para Lexa, Lexa charla, los 6 subagentes y el lector de adjuntos.
Datos de la documentación de Mistral consultada el 14/12/2026 (USD por millón de tokens): **Mistral Large 4** (`mistral-large-4`, *Public Preview* desde el 06/10/2026, contexto de 1 M, texto + imagen,
herramientas y salidas estructuradas) **0,7 entrada / 0,07 entrada en caché / 2,1 salida**. Los modelos anteriores (Large 3 `mistral-large-2512` y Medium 3.5) figuran como *deprecados*
(se retiran el 30/04/2027). **Mistral Small 4** (`mistral-small-latest`) es el modelo chico: texto + visión, con herramientas. Verificá siempre los precios en la consola de Mistral: cambian.

| Agente | Modelo | Tope de pasos | Máx. tokens | Por qué |
|---|---|---|---|---|
| Lexa | Large 4 | 6 | 4000 | Entiende el pedido, elige a quién llamar y arma una respuesta honesta; si se equivoca arrastra a todos. Temperatura 0,3. |
| Lexa charla | Small | 3 | 1200 | Vía rápida: charla, quién es, qué puede hacer y preguntas frecuentes. Sin datos ni herramientas útiles (lleva solo una calculadora por si n8n exige una). Temperatura 0,6. |
| corrector_ldm | Large 4 | 8 | 10000 | Cruza listas con Magnus y propone cambios: hay que razonar con datos. |
| cargador_magnus | Large 4 | 7 | 8000 | Trabaja con datos estructurados; el portal valida todo lo que propone. |
| codificador | Large 4 | 7 | 10000 | Mapea atributos técnicos a opciones de un instructivo; una confusión da un código equivocado. |
| escaner_doc | Small | 6 | 8000 | Resume hallazgos que ya calculó el portal. |
| guia | Small | 4 | 5000 | Explica textos curados y estados que ya salen del portal. |
| analista_z | Small | 5 | 6000 | Copia cifras que calculó el portal (nunca calcula). |
| lector de adjuntos | Large 4 | — | 6000 | Lee PDF/fotos con herramientas apagadas y contesta en JSON (`response_format: json_object`). |

Reglas que valen para todos:
- **Temperatura baja (0,2)** en los agentes y **0** en el lector de adjuntos: queremos respuestas estables, no creativas. El nodo de n8n expone `maxTokens`, `temperature` y `maxRetries` (2); **no** expone esfuerzo de razonamiento ni caché de prompt (Mistral cobra la entrada en caché más barata, pero se aplica del lado del proveedor).
- **Los nombres de los modelos se verifican en tu cuenta antes de importar el flujo**: `backend\probar_mistral.py` (PowerShell COMÚN, en `backend`) lista los modelos que ve tu cuenta, muestra a qué modelo real apunta un alias como `mistral-small-latest`, comprueba que cada modelo **llama herramientas** (lo que hacen los agentes) y que el modelo grande **lee una foto y un PDF**. La clave la pide en pantalla (no se ve, no se guarda, no se imprime). Si tu cuenta no ve `mistral-large-4` (es *Public Preview*), cambiá `GRANDE` en `n8n_agentes/generar.py` por `mistral-large-2512` y regenerá el flujo.
- **Alias `-latest`**: `mistral-small-latest` siempre apunta al modelo chico vigente; si querés que no cambie solo, reemplazalo por el nombre fechado que muestre `probar_mistral.py`.
- **Adjuntos**: el PDF va como `document_url` y las fotos como `image_url` (ambos en base64, hasta 10 MB y 8 imágenes por llamada). Cualquier modelo de chat de Mistral con visión los acepta.
- **Elegí el modelo por la tarea, no por costumbre.** Para cambiar: editar `GRANDE`, `CHICO` o `AGENTES_CFG` en `n8n_agentes/generar.py`, correr `python n8n_agentes/generar.py` y reimportar. La versión anterior (Anthropic) quedó en el historial de git (commit `c23d057`).

**Orden de magnitud por consulta** (estimación con el tamaño real de los prompts: 4,5 K a 7 K tokens cada uno; **no es una medición**): una consulta de la guía en el modelo chico cuesta una fracción de centavo
(menos de USD 0,002); una consulta completa (Lexa + un subagente grande, con 2 a 4 vueltas) ronda **USD 0,02 a 0,06** con Large 4; con 1.000 consultas al mes serían pocas decenas de dólares como máximo.
**Cómo medirlo de verdad**: consola de Mistral → uso por modelo y día y, en n8n, la ejecución → cada nodo de modelo muestra los tokens usados. Si el gasto sube, las palancas son: bajar el tope de pasos,
achicar los prompts o pasar un agente al modelo chico.

## Tope de pasos y derivación a una persona
- **Cada agente tiene un tope duro de iteraciones** (Lexa 6; Lexa charla 3; corrector 8; cargador y codificador 7; escáner 6; analista de Z 5; guía 4) y Lexa además no hace más de 3 llamadas a subagentes ni repite una llamada idéntica. El tope se aplica en el nodo (`maxIterations`) y **el prompt de cada agente lo dice** (un test comprueba que coincidan).
- Al llegar a la mitad sin avanzar, el agente **frena** y devuelve lo verificado con `estado: "incompleto"` y, si una persona lo resuelve, `derivar`.
- Si se agota el tope o hay una falla técnica, el flujo **no devuelve un error pelado**: responde con una explicación honesta y una **derivación sugerida**.
- **Derivar a una persona** (Slack o mail): el agente (o el Asistente de reglas) *sugiere un área*; el **portal** le muestra a quien preguntó botones («Derivar a Ingeniería por Slack / por mail / por ambos»); recién al apretarlos se registra la consulta (pantalla *Consultas derivadas*), queda en Auditoría y n8n avisa al canal de Slack y/o a los correos del área, con «responder a» = la persona que preguntó. **Ningún agente manda nada por su cuenta.**
- Áreas: `ingenieria`, `abastecimiento`, `administracion`, `gerencia`, `sistemas`, `produccion` (catálogo en `backend/catalogos/derivaciones.json`: canales de Slack y temas). Los **correos reales no van al repositorio**: se cargan en `backend/data/derivaciones.json` (ver `docs/GUIA_OPERATIVA.md`, módulo «Derivar consultas»).

## Defensas
- **Mínimo privilegio**: cada agente tiene un usuario de servicio en el portal (`agente.<nombre>@servelec.local`) y una lista de permisos (`agentes.AGENTES`); se apaga al instante con `python servicio_agentes.py --apagar <agente>`. Los tests comprueban que cada herramienta del flujo use solo permisos que su agente tiene. Un token de agente **solo sirve en `/api/agente/*`**.
- **Solo leen y proponen**: ningún agente aprueba, deriva ni escribe. Las propuestas quedan en «Propuestas de agentes» y las aprueba una persona (Ingeniería/Gerencia/Sistemas). Magnus: solo lectura mientras la API esté apagada. Google Sheets: edición solo tras aprobación, con `GOOGLE_ESCRIBIR=1`.
- **Nada de Administración ni de Cronos**: valores hora, importes y tiempos personales nunca llegan a un agente (no hay herramienta que los devuelva; un test lo vigila).
- **Inyección de instrucciones**: el contenido de PDFs/fotos/Excel es *dato*. El adjunto lo lee un paso aparte **sin herramientas**; el texto extraído entra entre marcas `[DATOS_DEL_ADJUNTO]`; los prompts lo repiten. Las propuestas pasan por reglas fijas del portal (el código tiene que existir en Magnus, la fila coincidir con la lista, el alta cumplir el instructivo), no por lo que «opine» el modelo.
- **Números sin alucinar**: porcentajes e inconsistencias de Z los calcula el portal con su base explícita; los agentes los copian. La ayuda del sistema sale de textos curados (`backend/ayuda/*.md`) con los valores reales de la configuración.
- **Nada de acciones fingidas**: ningún agente afirma haber hecho algo que no hizo. Si una acción en Magnus no se puede, dicen «no pude…» primero y recién después ofrecen derivar a una persona. Además, el nodo «Verificar salida» tiene una guarda fija (no es IA): si la respuesta afirma que se escribió/aplicó algo, agrega un aviso de que Lexa no escribe en Magnus ni en las planillas.
- **Memoria por persona**: los recuerdos de Lexa viven en el portal, filtrados por el correo de quien escribe; nunca se mezclan. Detalle en `LEXA.md`.
- **Idempotencia**: cada propuesta lleva una `clave` (id de ejecución + producto): un reintento de n8n no duplica.
- **Límites**: 120 llamadas/min por agente, 12 consultas/min por persona, 10 derivaciones/hora por persona, mensaje ≤ 2000 caracteres, adjunto ≤ 6 MB (PDF/PNG/JPG/WEBP), tiempo máximo del flujo 300 s.
- **Siempre responde**: si falla un agente o el lector de adjuntos, el webhook devuelve una respuesta ordenada con la opción de derivar.

## Puesta en marcha (paso a paso)
El detalle de cada credencial, de Slack y de Gmail está en `docs/GUIA_OPERATIVA.md`. En resumen:
0. **Probar la cuenta de Mistral** (PowerShell COMÚN, en `backend`): `.\.venv\Scripts\python.exe probar_mistral.py` → debe terminar con «Todo en orden».
1. **Credencial de Mistral en n8n**: Credentials → *Mistral Cloud API* → nombre exacto `Mistral SERVPORT` → pegar la API key de Mistral (en n8n, nunca en el portal ni en el chat). Tiene que ser una clave de la **API** (consola de Mistral), no el abono de Le Chat.
2. **Tokens de los agentes** (PowerShell COMÚN, en `backend`): `python servicio_agentes.py` → imprime **un token por agente (6)**, una sola vez; no los pegues en el chat.
3. **Credenciales en n8n**, tipo *Header Auth* (en n8n el campo **Name** es el nombre del *encabezado* y tiene que decir siempre `Authorization`, igual en todas; **no** es el nombre de la credencial, que se escribe arriba, aparte, y es el que va abajo; el campo **Value** es `Bearer <token>`), una por agente, con **estos nombres exactos**: `SERVPORT agente corrector_ldm`, `SERVPORT agente cargador_magnus`, `SERVPORT agente codificador`, `SERVPORT agente escaner_doc`, `SERVPORT agente guia`, `SERVPORT agente analista_z`.
4. **Credencial de entrada**: *Header Auth* llamada `SERVPORT entrada agentes`, encabezado `X-Portal-Token`, valor = un secreto largo inventado.
5. **Importar** `workflows/servport-agentes.json` en n8n; abrir cada nodo con ⚠ y elegir la credencial correspondiente; **no activarlo todavía**.
6. En el `.env` del portal: `N8N_AGENTES_URL=<URL de producción del webhook>` y `N8N_AGENTES_SECRET=<el mismo secreto del paso 4>`; reiniciar el portal.
7. Probar con *Test workflow* en n8n y luego activarlo. En el portal: Asistente → tildar «Agentes». Preguntas de prueba: «¿qué se tiene en cuenta para pasar un pedido a azul?» (guía), «¿qué porcentaje de las carpetas con lista tiene filas naranja?» (analista de Z), «revisá la lista de RIT4H2MA» (corrector) y una pregunta absurda para ver la **derivación**.
8. Si cambiás un prompt o el modelo de un agente: `python n8n_agentes/generar.py` y reimportar el flujo.

## Nota
Este flujo se validó contra las definiciones oficiales de los nodos (paquetes de n8n) y con tests estructurales y de los nodos de código ejecutados con Node; **todavía no se ejecutó en una instancia real de n8n**: la primera corrida (paso 7) es la prueba de verdad. La llamada directa del lector de adjuntos (`/v1/chat/completions` con `document_url` / `image_url` y `response_format`) sigue la documentación de Mistral de diciembre de 2026 y se comprueba contra tu cuenta con `probar_mistral.py`; que el nodo HTTP use la credencial `Mistral SERVPORT` (autenticación predefinida) **se verifica recién en n8n**: si falla con 401, copiá el mensaje de error.
