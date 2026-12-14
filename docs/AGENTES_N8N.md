# Multi-agente en n8n (Asistente de SERVPORT)

Flujo: `workflows/servport-agentes.json` (se **genera** con `python n8n_agentes/generar.py` desde los prompts de `n8n_agentes/prompts/`; no editar el JSON a mano).
Los system prompts están **completos** (ya no quedan marcas `[COMPLETAR]`). Lo que cada agente no sabe lo pregunta o lo deriva a una persona.

## Arquitectura
```
Asistente (portal) ─POST /api/assistant/agentes─> n8n webhook «servport-agentes» (clave en el encabezado)
   Validar entrada (tamaños, tipos, sesión) ─> [adjunto: lector SIN herramientas, extrae datos como JSON]
   ─> Orquestador (AI Agent + memoria por sesión; decide a quién llamar)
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

**El Asistente es el punto de unión de los módulos.** Sin agentes (modo común, gratis y sin que ningún dato salga de la oficina) contesta con reglas:
buscar y cambiar códigos, estado de pedidos, **cómo funciona el sistema** (ayuda curada), **números e inconsistencias de Z**, **estado de un pedido
en el pase a azul** y **derivar a una persona**. Con «Agentes» activado, el orquestador reparte lo que necesite razonar o leer adjuntos.

## Modelos y consumo (por agente)
Precios de la API de Anthropic consultados en diciembre de 2026 (USD por millón de tokens, prompts hasta 100 K): **Haiku 5.5** 0,10 entrada / 0,50 salida;
**Sonnet 5.5** 2 / 10; **Opus 5.5** 4 / 20; **Fable 5.2** 8 / 40. La lectura de caché cuesta una fracción de la entrada (0,05× en Sonnet y Opus; 0,1× en Haiku) y
escribirla 1,25× (5 minutos). Verificá siempre en la consola de Anthropic: los precios cambian.

| Agente | Modelo | Esfuerzo | Tope de pasos | Máx. tokens | Por qué |
|---|---|---|---|---|---|
| orquestador | Sonnet 5.5 | medio | 8 | 6000 | Entiende el pedido, elige a quién llamar y arma una respuesta honesta; si se equivoca arrastra a todos. |
| corrector_ldm | Sonnet 5.5 | medio | 8 | 8000 | Cruza listas con Magnus y propone cambios: hay que razonar con datos. |
| cargador_magnus | Sonnet 5.5 | bajo | 7 | 6000 | Trabaja con datos estructurados; el portal valida todo lo que propone. |
| codificador | Sonnet 5.5 | medio | 7 | 8000 | Mapea atributos técnicos a opciones de un instructivo; una confusión da un código equivocado. |
| escaner_doc | Haiku 5.5 | bajo | 6 | 6000 | Resume hallazgos que ya calculó el portal. |
| guia | Haiku 5.5 | bajo | 4 | 4000 | Explica textos curados y estados que ya salen del portal. |
| analista_z | Haiku 5.5 | bajo | 5 | 5000 | Copia cifras que calculó el portal (nunca calcula). |
| lector de adjuntos | Sonnet 5.5 | bajo | — | 6000 | Lee PDF/fotos con herramientas apagadas. |

Reglas que valen para todos:
- **No se manda `temperature`, `top_p` ni `top_k`**: los modelos 5.5 los rechazan con error 400. Un test del repo lo vigila. **Versión de n8n**: verificado el 14/12/2026 contra el paquete real que trae **n8n 2.47.7** (nodos de IA 2.47.5): el nodo «Anthropic Chat Model» versión 1.6 ya tiene *Thinking Mode* (adaptativo), *Effort* y caché de prompt, y en modo adaptativo **anula** `temperature`, `top_p` y `top_k`; para Sonnet 5 en adelante también los ignora si están puestos. Con una n8n más vieja, si el nodo no muestra *Thinking Mode*, actualizá n8n.
- **Pensamiento adaptativo con esfuerzo fijo**: el modelo decide cuánto pensar. Los tokens de pensamiento **se cobran como salida y cuentan dentro del máximo**, por eso los topes son más altos que lo que mide la respuesta. No se usa «desactivado»: Sonnet 5.5 lo rechaza.
- **Caché de 5 minutos**: cada vuelta del agente (herramienta → respuesta) reutiliza las instrucciones y herramientas a una fracción del costo.
- **Elegí el modelo por la tarea, no por costumbre.** Subir un agente a Opus 5.5 conviene solo para PDF escaneados difíciles (codificador/lector) o si ves errores de razonamiento sostenidos; bajar la guía o el analista a Haiku ya está hecho. Para cambiar: editar `AGENTES_CFG` en `n8n_agentes/generar.py`, correr `python n8n_agentes/generar.py` y reimportar.

**Orden de magnitud por consulta** (estimación con el tamaño real de los prompts: 4,5 K a 7 K tokens cada uno; **no es una medición**): una consulta de la guía en Haiku ronda
**USD 0,002**; la misma en Sonnet, USD 0,03 a 0,04 (unas 20 veces más). Una consulta completa (orquestador + un subagente de Sonnet) ronda **USD 0,05 a 0,15**; con 1.000 consultas
al mes serían decenas de dólares. **Cómo medirlo de verdad**: consola de Anthropic → *Usage* (por modelo y día) y, en n8n, la ejecución → cada nodo de modelo muestra los tokens usados.
Si el gasto sube, las palancas son: bajar el esfuerzo, bajar el tope de pasos, achicar los prompts, o pasar un agente a Haiku.

## Tope de pasos y derivación a una persona
- **Cada agente tiene un tope duro de iteraciones** (orquestador 8; corrector 8; cargador y codificador 7; escáner 6; analista de Z 5; guía 4) y el orquestador además no hace más de 4 llamadas a subagentes ni repite una llamada idéntica. El tope se aplica en el nodo (`maxIterations`) y **el prompt de cada agente lo dice** (un test comprueba que coincidan).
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
- **Idempotencia**: cada propuesta lleva una `clave` (id de ejecución + producto): un reintento de n8n no duplica.
- **Límites**: 120 llamadas/min por agente, 6 consultas/min por persona, 10 derivaciones/hora por persona, mensaje ≤ 2000 caracteres, adjunto ≤ 6 MB (PDF/PNG/JPG/WEBP), tiempo máximo del flujo 300 s.
- **Siempre responde**: si falla un agente o el lector de adjuntos, el webhook devuelve una respuesta ordenada con la opción de derivar.

## Puesta en marcha (paso a paso)
El detalle de cada credencial, de Slack y de Gmail está en `docs/GUIA_OPERATIVA.md`. En resumen:
1. **Credencial de Anthropic en n8n**: Credentials → *Anthropic* → nombre exacto `Anthropic SERVPORT` → pegar la API key (en n8n, nunca en el portal ni en el chat).
2. **Tokens de los agentes** (PowerShell COMÚN, en `backend`): `python servicio_agentes.py` → imprime **un token por agente (6)**, una sola vez; no los pegues en el chat.
3. **Credenciales en n8n**, tipo *Header Auth* (nombre del encabezado `Authorization`, valor `Bearer <token>`), una por agente, con **estos nombres exactos**: `SERVPORT agente corrector_ldm`, `SERVPORT agente cargador_magnus`, `SERVPORT agente codificador`, `SERVPORT agente escaner_doc`, `SERVPORT agente guia`, `SERVPORT agente analista_z`.
4. **Credencial de entrada**: *Header Auth* llamada `SERVPORT entrada agentes`, encabezado `X-Portal-Token`, valor = un secreto largo inventado.
5. **Importar** `workflows/servport-agentes.json` en n8n; abrir cada nodo con ⚠ y elegir la credencial correspondiente; **no activarlo todavía**.
6. En el `.env` del portal: `N8N_AGENTES_URL=<URL de producción del webhook>` y `N8N_AGENTES_SECRET=<el mismo secreto del paso 4>`; reiniciar el portal.
7. Probar con *Test workflow* en n8n y luego activarlo. En el portal: Asistente → tildar «Agentes». Preguntas de prueba: «¿qué se tiene en cuenta para pasar un pedido a azul?» (guía), «¿qué porcentaje de las carpetas con lista tiene filas naranja?» (analista de Z), «revisá la lista de RIT4H2MA» (corrector) y una pregunta absurda para ver la **derivación**.
8. Si cambiás un prompt o el modelo de un agente: `python n8n_agentes/generar.py` y reimportar el flujo.

## Nota
Este flujo se validó contra las definiciones oficiales de los nodos (paquetes de n8n) y con tests estructurales y de los nodos de código ejecutados con Node; **todavía no se ejecutó en una instancia real de n8n**: la primera corrida (paso 7) es la prueba de verdad. Los nombres de los parámetros del modelo (`thinking`, `output_config.effort`) en la llamada directa del lector de adjuntos se tomaron de la documentación de Anthropic de diciembre de 2026: si esa llamada falla con 400, copiá el mensaje de error.
