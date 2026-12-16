# SERVPORT — Guía operativa por módulos (11/12/2026)

Para quien tenga que dejar SERVPORT funcionando en SERVELECFIN01: **qué hay, qué credencial va en cada lugar, cómo seguir en cada caso, qué pedidos hacer y qué NO está verificado**.
Cada bloque de comandos dice si va en **PowerShell COMÚN** o **PowerShell ADMIN**. Las claves se escriben **solo** en el `.env` del portal o en las credenciales de n8n: nunca en el chat, en el repositorio ni en un documento.

Estado de cada módulo, con honestidad:

| Módulo | Qué hace | Estado |
|---|---|---|
| Códigos y documentación | Cambiar códigos en planillas, armar códigos, revisiones, accesos directos | En uso (probado) |
| Cronos | Tiempos, tareas del mes, grupos | En uso (probado) |
| Pase a azul | Propone pasar pedidos de verde a azul según los colores de la lista; una persona autoriza | Hecho y con tests; **no probado con datos reales de Magnus** |
| Aviso a Producción | Cuando un pedido pasa a azul en Magnus, mail a Producción + Slack | Hecho y con tests; **falta n8n real, Gmail y Slack** |
| Lexa + agentes (n8n) | Lexa (asistente con personalidad y memoria por persona) + 6 subagentes, todo con Mistral | Hecho y con tests; **el flujo anterior respondió en el n8n real; lo nuevo de Lexa (charla rápida, memoria, contexto) todavía no se probó ahí** |
| Asistente | Punto de unión: ayuda, estado de pedidos, números de Z, derivación | Hecho y con tests |
| Derivar consultas | Mandar una consulta a una persona por Slack/mail | Hecho y con tests; **falta cargar correos y crear canales** |
| Google (cuenta de servicio) | Leer/editar las listas que son accesos directos a Google Sheets | Hecho contra un Google simulado; **falta crear la cuenta de servicio** |
| Magnus (lectura) | Pedidos y artículos por SQL / exportación | Hecho; **sin probar con la base real de este desarrollo** |
| Magnus (escritura / API) | Pasar a azul y dar de alta artículos | **No existe todavía**: espera la documentación de Softech |
| Magnus oculto en SERVELECFIN01 | Mantener Magnus abierto sin ventanas | Script hecho; **sin probar en Windows ni con Magnus** |

---

## 0. Mapa de credenciales (qué es cada clave y dónde vive)

| Nombre | Qué es | Quién la crea | Dónde se guarda |
|---|---|---|---|
| `SECRET_KEY` | Firma las sesiones del portal | Ya existe | `.env` del portal |
| `MAGNUS_SQL_CONN` | Conexión de **solo lectura** a la base de Magnus | Softech/Airsat | `.env` |
| `MAGNUS_API_TOKEN` / `MAGNUS_API_URL` | API de Magnus (cuando exista) | Softech | `.env` |
| Clave JSON de la cuenta de servicio de Google | Leer/editar las listas de Google Sheets | Nico (Google Cloud) | Archivo fuera del repo; `GOOGLE_CREDENCIALES` en `.env` apunta a él |
| `Mistral SERVPORT` | API key de Mistral (la de la **API**, no la de Le Chat) | Nico (consola de Mistral) | **Credencial de n8n** (tipo *Mistral Cloud API*) |
| `SERVPORT entrada agentes` | Clave que el portal manda al webhook de agentes | Inventarla (larga) | n8n (*Header Auth*, encabezado `X-Portal-Token`) y `N8N_AGENTES_SECRET` en `.env` |
| `SERVPORT agente <nombre>` (6) | Token de cada agente para llamar al portal | `python servicio_agentes.py` | n8n (*Header Auth*, `Authorization` = `Bearer <token>`) |
| `SERVPORT entrada eventos` | Clave que el portal manda al webhook de avisos | Inventarla (larga) | n8n (*Header Auth*, `X-Portal-Token`) y `N8N_WEBHOOK_SECRET` en `.env` |
| `SERVPORT n8n` | Token del usuario de servicio «Automatización» para el flujo de Producción | `python servicio_n8n.py` | n8n (*Header Auth*, `Authorization` = `Bearer <token>`) |
| `Slack SERVPORT` | Token del bot de Slack (`xoxb-…`) | Admin de Slack | n8n (*Slack API*, acceso por token) |
| `Gmail SERVPORT` | Acceso OAuth2 al correo que envía | Admin de Google Workspace / Nico | n8n (*Gmail OAuth2 API*) |

Los seis agentes son: `corrector_ldm`, `cargador_magnus`, `codificador`, `escaner_doc`, `guia`, `analista_z`. Si un nombre no coincide **exactamente**, n8n no encuentra la credencial.

---

## 1. n8n: instalar y cargar los tres flujos
Hay tres flujos en `workflows\` (todos vienen **apagados** y sin credenciales):
- `servport-agentes.json` — multi-agente (webhook `servport-agentes`).
- `servport-avisos.json` — avisos a Slack y mail: pedidos, pase a azul, propuestas de agentes, **consultas derivadas** (webhook `servport-eventos`).
- `servport-azul-produccion.json` — cada 30 min (lun–vie 7 a 18) mira los pedidos que pasaron a azul y manda el mail a Producción.

Hay además un flujo viejo, `portal-avisos.json` (solo mail, webhook `portal-eventos`): **usá uno solo de los dos** de avisos.

Pasos (en n8n, en el navegador):
1. *Credentials* → crear, con los **nombres exactos** de la tabla: `Mistral SERVPORT`, `SERVPORT entrada agentes`, `SERVPORT agente …` (6), `SERVPORT entrada eventos`, `SERVPORT n8n`, `Slack SERVPORT`, `Gmail SERVPORT`.
2. *Workflows* → *Import from file* → los tres JSON. Abrir cada nodo con ⚠ y elegir la credencial.
3. Probar cada flujo con *Test workflow* (los de avisos tienen un solo botón, «Probar a mano», que manda **dos avisos de prueba**: un pase a azul y una consulta derivada), recién después **activarlos**.
4. En el `.env` del portal (ver sección 9) poner las direcciones de los webhooks de **producción** y las claves; reiniciar el portal.

Requisito: n8n reciente. **Verificado con n8n 2.47.7** (Node.js 24): trae el nodo «Mistral Cloud Chat Model» (credencial *Mistral Cloud API*), que es el que usan los flujos. Antes de importar, probá tu cuenta con `backend\probar_mistral.py` (PowerShell COMÚN; ver `docs/AGENTES_N8N.md`).

## 2. Slack
1. En `api.slack.com/apps` → *Create New App* → *From scratch* → nombre `SERVPORT` → el espacio de trabajo de SERVELEC. (Si no sos administrador del espacio, pedile a quien lo sea que cree la app o apruebe la instalación: ver el pedido en la sección 11.)
2. *OAuth & Permissions* → *Bot Token Scopes*: `chat:write`, `chat:write.public`, `channels:read`, `groups:read`. *Install to Workspace* → copiar el **Bot User OAuth Token** (`xoxb-…`).
3. En n8n: credencial *Slack API* → nombre `Slack SERVPORT` → pegar el token.
4. Crear los canales y, en los **privados**, invitar al bot con `/invite @SERVPORT`:
   - Avisos del sistema: `#servport-pedidos`, `#servport-pase-azul`, `#servport-agentes`, `#servport-control`, `#servport-produccion`.
   - **Consultas derivadas por área**: `#servport-ingenieria`, `#servport-abastecimiento`, `#servport-administracion`, `#servport-gerencia`, `#servport-sistemas`, `#servport-produccion` (el mismo de arriba sirve para Producción).
   Si preferís otros nombres: los de avisos se cambian arriba del nodo «Armar avisos» (flujo `servport-avisos`) y los de las áreas en `backend\catalogos\derivaciones.json`.
5. Prueba: flujo de avisos → *Probar a mano* → tienen que llegar **dos** mensajes: uno a `#servport-pase-azul` y otro (la consulta derivada de prueba) a `#servport-sistemas`.
Si n8n dice `missing_scope`, agregar el permiso que nombra el error en la app de Slack y reinstalarla. **Limitación**: los botones de Slack son enlaces al portal; los botones interactivos (aprobar desde Slack) necesitarían una dirección pública con HTTPS y **no se hacen**: aprobar es siempre desde el portal.

## 3. Mail (Gmail)
1. En `console.cloud.google.com` (proyecto `SERVPORT`, el mismo de la cuenta de servicio sirve): habilitar **Gmail API**; *Pantalla de consentimiento de OAuth* → tipo **Interno** si la cuenta es de Google Workspace (así el permiso **no vence a los 7 días**, cosa que sí pasa en modo «Prueba» de una app externa).
2. *Credenciales* → *Crear credenciales* → *ID de cliente de OAuth* → *Aplicación web* → en «URI de redireccionamiento» pegar la que muestra n8n al crear la credencial *Gmail OAuth2 API*.
3. En n8n: credencial *Gmail OAuth2 API* → nombre `Gmail SERVPORT` → ID y secreto del cliente → *Sign in with Google* con la **cuenta que va a enviar** (hoy se usa `cobranzas@servelec.com.ar`; conviene una cuenta propia tipo `servport@…`).
4. Prueba: *Probar a mano* en los flujos de avisos y de Producción (en modo prueba el mail del flujo de Producción va solo a `PRODUCCION_EMAIL_PRUEBA`).
Alternativa si el administrador no habilita OAuth: usar el nodo *Send Email* (SMTP) con una clave de aplicación; es un cambio chico en `n8n_agentes/generar_flujos.py`.

## 4. Agentes y modelos
Ver `docs/AGENTES_N8N.md` (arquitectura, **modelo por agente y consumo**, tope de pasos, defensas, puesta en marcha). Resumen operativo:
1. `python servicio_agentes.py` (PowerShell COMÚN, en `backend`) → 6 tokens; cada uno va a su credencial `SERVPORT agente <nombre>`.
2. `.env`: `N8N_AGENTES_URL` y `N8N_AGENTES_SECRET`.
3. Preguntas de prueba en el Asistente (con «Agentes»): «¿qué se tiene en cuenta para pasar un pedido a azul?», «¿qué porcentaje de las carpetas con lista tiene filas naranja?», «revisá la lista de RIT4H2MA», y una pregunta sin sentido para ver la **derivación**.
4. Para apagar un agente al instante: `python servicio_agentes.py --apagar <agente>`.

## 5. Derivar consultas a una persona
**Cómo lo vive el usuario.** En el Asistente, si no resuelve algo (o los agentes llegan al tope de pasos), aparecen botones «Derivar a Ingeniería por Slack / por mail / por ambos». También hay un botón fijo **«Derivar a una persona»** debajo del chat y la pantalla **Consultas derivadas** (menú de todas las áreas, incluida Administración). Nada sale hasta que la persona aprieta el botón; queda registrado, auditado, y n8n avisa al área con «responder a» la persona que preguntó. Quien la atiende la marca como *Atendida*.

**Qué hay que configurar (una vez):**
1. Canales de Slack de cada área (sección 2).
2. **Correos de cada área** — no van al repositorio. Crear `backend\data\derivaciones.json` (esa carpeta no se sube a git):

       {"areas": [
         {"id": "ingenieria",     "correos": ["luca@servelec.com.ar"]},
         {"id": "abastecimiento", "correos": ["..."]},
         {"id": "administracion", "correos": ["..."]},
         {"id": "gerencia",       "correos": ["..."]},
         {"id": "sistemas",       "correos": ["..."]},
         {"id": "produccion",     "correos": ["..."]}
       ]}

   (Se pueden cambiar también `slack` y `nombre`, o agregar un área nueva con otro `id`.) Se lee en cada consulta: **no hace falta reiniciar**. Un correo mal escrito se descarta. Si un área no tiene correo, sale solo por Slack (y se lo dice a la persona); sin ninguna de las dos vías, el portal no ofrece derivarle.
3. Probar: Asistente → «derivar a Sistemas» → botón → tiene que llegar a `#servport-sistemas` y al correo.

## 6. Aviso a Producción (pedidos que pasan a azul)
1. El pase **real** a azul se hace en Magnus. El portal detecta los pedidos que pasaron (estados que cuentan como azul: `MAGNUS_ESTADOS_AZUL`, hoy «Abierto» por defecto: **confirmar con Softech el nombre exacto**) y n8n manda el mail + Slack.
2. `.env`: `PRODUCCION_MODO=prueba` (por defecto), `PRODUCCION_EMAIL_PRUEBA=<tu mail>`, y para el modo real `PRODUCCION_EMAIL_DESTINO=<mail de Producción>` (**pedírselo a Gerencia/Priscila**).
3. **Línea de base** (una sola vez): pantalla *Aviso a Producción* → «Marcar como ya conocidos» los pedidos que **hoy** ya están en azul. Si no, Producción recibe como nuevos todos los viejos.
4. En modo prueba el mail va solo a `PRODUCCION_EMAIL_PRUEBA`, el asunto dice `[PRUEBA]` y **no se marca nada como enviado**. Cuando los avisos de prueba salgan bien por varios días, pasar a `PRODUCCION_MODO=real`.
5. Si el mail falla, el pedido **no se marca** y se reintenta en la próxima corrida; además se avisa por Slack.

## 7. Números e inconsistencias de Z
El portal recorre todas las carpetas de Doc_Productos (solo lectura) en **segundo plano** y guarda el resultado; el Asistente y el agente `analista_z` responden con esas cifras (siempre diciendo la base del porcentaje y de cuándo son los datos).
- La primera pregunta dispara el primer recorrido (tarda unos minutos; mientras tanto el Asistente lo dice). Se refresca solo si tiene más de `Z_RESUMEN_HORAS` (24).
- `Z_RESUMEN_AUTO=0` lo apaga: entonces una persona de Ingeniería/Sistemas lo pide a mano o se programa con n8n (`POST /api/zstats/refrescar`).
- Preguntas que entiende el Asistente (sin agentes): «¿qué porcentaje de carpetas tiene filas en naranja?», «¿cuántas carpetas de la familia RC tienen amarillo?», «¿hay incoherencias en Z?», «carpetas sin lista».

## 8. Google (accesos directos a planillas)
Seguir `docs/GOOGLE_CUENTA_SERVICIO.md` (pasos 1 a 9: la clave la maneja solo Nico). Al terminar, correr `python auditar_accesos_google.py` y pasar **solo el resumen de pantalla**. Hasta entonces las listas que son accesos directos aparecen como «Google Sheets sin poder leerse» y el pase a azul las manda **a revisar** (no las da por buenas).

## 9. `.env` del portal — resumen de lo nuevo
(Los nombres están documentados en `backend\.env.example`; los valores reales los completás vos.)

    N8N_WEBHOOK_URL=http://localhost:5678/webhook/servport-eventos
    N8N_WEBHOOK_SECRET=<la misma de la credencial «SERVPORT entrada eventos»>
    N8N_AGENTES_URL=http://localhost:5678/webhook/servport-agentes
    N8N_AGENTES_SECRET=<la misma de la credencial «SERVPORT entrada agentes»>
    PRODUCCION_MODO=prueba
    PRODUCCION_EMAIL_PRUEBA=<mail de prueba>
    Z_RESUMEN_HORAS=24

## 10. Magnus: cómo se conecta y Magnus oculto en SERVELECFIN01
**Quién es quién.** *Softech* es la dueña de Magnus (da la API, el usuario de SQL y los permisos). *Airsat* maneja el servidor donde está la base. La base está en el servidor de la empresa. Lo que la API de Magnus devuelve **se descubre cuando se use**: ni los agentes ni el portal inventan campos (el alta de artículos muestra «sin definir» hasta que se conozcan).

**Lectura hoy**: el portal lee pedidos y artículos por SQL de solo lectura (`MAGNUS_SQL_CONN`) o por las exportaciones. **Escritura**: apagada (`MAGNUS_API_ESCRIBIR=0`); solo se habilitaría con la documentación de Softech, probando primero en un entorno de prueba y siempre con aprobación humana.

**Magnus oculto.** Para que los agentes y los avisos anden, Magnus en SERVELECFIN01 se tiene que poder abrir **sin ventanas a la vista**, igual que el portal. Lo que se sabe: el acceso directo «Magnus_f» de `S:\Softech\Soft` abre `Magnus_f.exe` sin argumentos. Lo que **no** se sabe y hay que preguntarle a Softech (sección 11): si Magnus necesita un cliente abierto para exportar/consultar o si el servicio `mgs_serv*` alcanza; si pide usuario y clave al abrir; y en qué servidor está realmente la unidad `S:`.

Para probarlo (en SERVELECFIN01, con la sesión de Windows iniciada):

PowerShell COMÚN, en la carpeta del proyecto:

    .\scripts\windows\configurar_magnus_oculto.ps1 -Probar

Guarda la configuración (`backend\data\magnus_oculto.json`: solo rutas, **ninguna contraseña**), prende Magnus y muestra qué ventanas abrió. Después el **vigilante** (tarea programada «SERVPORT vigilante», cada 5 minutos) hace tres cosas: si `Magnus_f` no está corriendo lo vuelve a abrir, **oculta sus ventanas visibles** y anota los títulos en `backend\data\vigilante.log`. Para revertir: `-Quitar`. Si `S:` no está conectada en esa computadora: `-RecursoS \\servidor\s` (el recurso exacto lo dice Airsat).

Limitaciones que hay que entender:
- Oculto **no** es lo mismo que «sin sesión»: Magnus abierto necesita una sesión de Windows iniciada. Si la PC se reinicia y nadie inició sesión, no hay Magnus (solución: inicio de sesión automático en esa PC; lo decide Airsat por seguridad).
- Si Magnus pide usuario y clave al arrancar, **el script no los escribe** (regla de seguridad): lo escribe una persona una vez, o Softech ofrece otra forma (servicio, inicio automático).
- Si Softech confirma que no hace falta tener Magnus abierto, **no se usa**: `-Quitar`.
- No se probó en Windows real: la primera corrida es la prueba.

## 11. Pedidos listos para mandar
**A Airsat** (primera persona del singular):
> Hola, soy Nico de SERVELEC. Estoy dejando SERVPORT funcionando en SERVELECFIN01 y necesito confirmar tres cosas del servidor: (1) ¿la unidad S: de esa PC apunta a 192.168.1.8 o a Cba01-srv-db02? Necesito la ruta de red exacta para reconectarla sola al iniciar. (2) ¿Puedo dejar SERVELECFIN01 con inicio de sesión automático, o preferís otra forma para que Magnus y n8n queden abiertos sin ventanas a la vista cuando se reinicie? (3) Para n8n necesito que el firewall no bloquee la salida a Mistral (api.mistral.ai), Slack (slack.com y *.slack.com) y Google (gmail.googleapis.com, www.googleapis.com, accounts.google.com). ¿Me confirmás o me decís qué hace falta pedir? Gracias.

**A Bpup (Maxi) / Softech** — Maxi (Bpup) ya entregó la guía de la API el 14/12/2026 (resumen en `docs/MAGNUS_API.md`); lo que falta preguntar (estado «azul», usuario de solo lectura, altas) está en la sección 10 de ese resumen. Mensaje original a Softech:
> Hola Maxi, soy Nico de SERVELEC. Estamos integrando Magnus con un portal interno (SERVPORT) que, por ahora, **solo lee**. Necesito: (1) la documentación de la API de Magnus: dirección, forma de autenticarse, cómo **cambiar el estado de un pedido de «Confirmado» (verde) a «azul»** y cómo **dar de alta un artículo** (campos obligatorios: rubro/línea, unidad, tipo, depósito…), y qué devuelve ante errores; (2) cómo restringir la API por IP (solo la PC de la oficina) o con un token, porque hoy no tiene firewall; (3) un **usuario de SQL de solo lectura** para el portal y un **entorno de prueba** para probar antes de producción; (4) el **nombre exacto del estado «azul»** de un pedido en Magnus; (5) si para exportar o consultar datos hace falta tener el cliente `Magnus_f.exe` abierto o alcanza con el servicio (`mgs_serv*`), si se puede abrir sin ventana y si pide usuario y clave al iniciar; (6) en qué servidor está la unidad S: de la oficina. Muchas gracias.

**Al administrador de Google Workspace** (si no es Nico):
> Necesito: (1) permiso para crear en Google Cloud un proyecto «SERVPORT» con la **Google Drive API, la Google Sheets API y la Gmail API**; (2) que la unidad compartida «Doc_Productos» se comparta con una cuenta de servicio (`servport-listas@…`) como **Editor** (o Lector, si preferís); (3) que la app de OAuth para Gmail sea **interna** a la organización.

**Al administrador de Slack:**
> Necesito crear (o que aprueben) una app «SERVPORT» con los permisos `chat:write`, `chat:write.public`, `channels:read` y `groups:read`, y estos canales: #servport-pedidos, #servport-pase-azul, #servport-agentes, #servport-control, #servport-produccion, #servport-ingenieria, #servport-abastecimiento, #servport-administracion, #servport-gerencia y #servport-sistemas, con el bot invitado en los privados.

**A Abastecimiento:** ¿qué datos son obligatorios para dar de alta un artículo comercial (amarillo)? ¿Qué plazo real usan (48 h a 1 semana)? ¿A qué mail/canal van las consultas derivadas a Abastecimiento?
**A Ingeniería (Luca):** manuales o instructivos de codificación para **UPS, conversores, filtros de armónicos, RG, RGSC** y las subfamilias de transformadores que faltan; ¿a qué mail/canal van las consultas derivadas?
**A Gerencia (Priscila):** el mail al que debe llegar el aviso de «pedidos pasados a azul» (Producción) y a qué mail/canal van las consultas derivadas a Gerencia.
**A Administración y Sistemas:** el mail/canal de cada área para las consultas derivadas.
**Para confirmar el nombre:** mis notas dicen «Softech», «Airsat» y «Softage»: confirmar cómo se llama exactamente cada empresa antes de mandar los mensajes.

## 12. Migración a SERVELECFIN01 (una sola vez, todo junto)
Seguir `docs/RENOMBRE_SERVPORT.md` (8 pasos). Recomendación: hacerla **después** de probar n8n, Slack y Gmail en tu PC, para llegar a la oficina con todo probado. Al migrar: actualizar `C:\proyecto-servelec` → `C:\servport`, correr `tarea_vigilante.ps1` (PowerShell ADMIN) y `configurar_magnus_oculto.ps1` (PowerShell COMÚN).

## 13. Cronos
Sin cambios operativos. Pendiente: tareas de Cronos para Abastecimiento cuando el pase a azul detecta amarillos (hoy solo se propone en el aviso). Los valores hora e importes **nunca** se exponen a agentes ni al Asistente.

## 14. Lista de verificación (en orden)
1. ☐ n8n reciente (2.47.7 o más nuevo) y `probar_mistral.py` terminando con «Todo en orden».
2. ☐ Credenciales creadas con los nombres exactos (sección 0).
3. ☐ Slack: app, canales, bot invitado; prueba «Probar a mano».
4. ☐ Gmail: OAuth interno; prueba de mail.
5. ☐ `.env` con las URL y claves; portal reiniciado.
6. ☐ Importar y probar los 3 flujos; activarlos.
7. ☐ `backend\data\derivaciones.json` con los correos de cada área; prueba «derivar a Sistemas».
8. ☐ Aviso a Producción: modo prueba, línea de base, varios días sin errores, recién ahí `real`.
9. ☐ Cuenta de servicio de Google (sección 8) y auditoría de accesos.
10. ☐ Respuestas de Softech y Airsat (sección 11) → Magnus oculto y API.
11. ☐ Migración a SERVELECFIN01.

**Reglas que se mantienen:** Z: y S: **solo lectura**; no se leen claves ni credenciales de las carpetas (`CLAVES*.xlsx`, `.ini`, `.mdf`); los agentes **leen y proponen, las personas aprueban**; nada se mergea a `main` sin OK; Magnus no se escribe hasta tener la API, un entorno de prueba y aprobación humana.
