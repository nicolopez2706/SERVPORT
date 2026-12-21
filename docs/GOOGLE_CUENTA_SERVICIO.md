# Conectar Google (cuenta de servicio) — leer y editar las listas de materiales de los accesos directos

**Para qué sirve.** La versión vigente de muchas listas de materiales vive en Google Sheets (en `Z:\Doc_Productos` hay accesos directos
`…gsheet - Acceso directo.lnk` que apuntan a la unidad compartida `Doc_Productos` de Google Drive). Para que el portal las lea (colores
blanco/amarillo/naranja, códigos) y, con aprobación de una persona, corrija códigos, necesita una **cuenta de servicio**: un "usuario robot"
de Google con permisos propios y revocables.

**Qué va a poder y qué no**

| | Lectura | Edición |
|---|---|---|
| Planillas de Google Sheets (las de los accesos directos) | Sí: colores (listas naranja/amarillo, pase a azul) y, desde la fase 1, también el **índice**: búsqueda, catálogo de códigos, control contra Magnus, Lexa y simulación de pedidos | **Solo** la columna «Código Magnus», **solo** tras aprobar una persona una propuesta de agente, con el interruptor `GOOGLE_ESCRIBIR=1`, verificando antes que la celda no haya cambiado y registrando el valor anterior (Drive además guarda el historial de versiones). Desde la fase 2, también los **pedidos** aprobados (cambio de código y sugerencias), con la misma regla que los archivos locales (ver abajo) |
| Archivos locales en `Z:` / `S:` | Sí | `S:` nunca. `Z:` solo lo que ya hacían los pedidos aprobados y la limpieza (con respaldo y deshacer), según los permisos de la cuenta de Windows |

## Paso a paso (lo hace Nico; yo no veo ni toco la clave)

**Paso 1 — Entrar a Google Cloud.** En el navegador: `console.cloud.google.com`, con la cuenta de Google de la empresa que administra Drive.
Si pide aceptar términos, aceptar.

**Paso 2 — Crear un proyecto.** Arriba a la izquierda, selector de proyectos → *Proyecto nuevo* → nombre `SERVPORT` → *Crear*. Esperar y seleccionarlo.

**Paso 3 — Activar las dos APIs.** Menú ☰ → *APIs y servicios* → *Biblioteca*. Buscar **Google Drive API** → *Habilitar*. Volver a la biblioteca,
buscar **Google Sheets API** → *Habilitar*.

**Paso 4 — Crear la cuenta de servicio.** Menú ☰ → *IAM y administración* → *Cuentas de servicio* → *Crear cuenta de servicio*.
Nombre: `servport-listas`. *Crear y continuar*. En "Otorgar acceso al proyecto" **no hace falta elegir ningún rol** → *Continuar* → *Listo*.
Se ve una dirección parecida a `servport-listas@servport-123456.iam.gserviceaccount.com`: **copiala** (es el "mail" del robot).

**Paso 5 — Descargar la clave.** Entrar a la cuenta de servicio → pestaña *Claves* → *Agregar clave* → *Crear clave nueva* → **JSON** → *Crear*.
Se descarga un `.json`. Es una **contraseña**: 
- guardarla en el servidor en una carpeta fuera del proyecto, por ejemplo `C:\servport_secretos\google-servport.json`;
- **no** subirla a GitHub, a Drive, a `Z:` ni mandármela por el chat (yo no la necesito ni debo leerla).
Si Google dice que la creación de claves está bloqueada por una política de la organización, hay que pedirle al administrador de Google Workspace
que la permita para este proyecto (política `iam.disableServiceAccountKeyCreation`).

**Paso 6 — Darle acceso a la unidad compartida `Doc_Productos`.** En Google Drive → *Unidades compartidas* → `Doc_Productos` → *Administrar miembros* →
pegar el mail del robot (paso 4) → rol **Gestor de contenido** (puede leer, editar, mover y mandar a la papelera; no administra la unidad ni sus miembros) → *Enviar*. Decisión del 16/12: el robot tiene que poder hacer en Drive lo mismo que el portal hace con los archivos locales.
Si Drive dice que no se puede agregar a alguien de fuera de la organización, el administrador de Workspace tiene que permitir compartir
con externos para esa unidad (la cuenta de servicio cuenta como externa). Si en algún caso hay planillas fuera de esa unidad (en "Mi unidad" de alguien),
compartir esa carpeta o archivo con el mismo mail.

**Paso 7 — Decirle al portal dónde está la clave.** En el `.env` del portal (en el servidor) agregar (poniendo tu ruta real):

```
GOOGLE_CREDENCIALES=C:\servport_secretos\google-servport.json
GOOGLE_ESCRIBIR=0
```
`GOOGLE_ESCRIBIR=0` deja todo en **solo lectura**. Opcionales: `GOOGLE_UNIDAD=Doc_Productos` (nombre exacto de la unidad, si fuera otro) y
`GOOGLE_INDICE=0` (saca las planillas de Google del índice de búsqueda si algo anduviera mal; por defecto entran). Reiniciar el portal después de cambiar el `.env`.
Después de cambiar `requirements.txt` (se agregó `cryptography`) instalar dependencias (PowerShell COMÚN, dentro de `backend`): `pip install -r requirements.txt`.

**Paso 8 — Probar la conexión** (PowerShell COMÚN, dentro de `backend`):

```
python probar_google.py
```
Tiene que decir: credenciales leídas, el mail de la cuenta y `Doc_Productos` entre las unidades compartidas. Si dice que no ve ninguna: falta el paso 6.

**Paso 9 — Revisar TODOS los accesos directos** (PowerShell COMÚN, dentro de `backend`):

```
python auditar_accesos_google.py Z:\Doc_Productos
```
Genera `backend\data\informes_ldm\accesos_google.csv`: por cada acceso directo dice si apunta a Google / a un archivo local / está roto, y para los de Google
si la cuenta puede **leer** y **editar**. Los que dicen "no" tienen el motivo en la última columna (típico: archivo fuera de `Doc_Productos` que no se compartió con el robot).
No recorre las carpetas OBSOLETO.

**Paso 10 — Habilitar la edición (cuando todo lo anterior esté bien).** En el `.env`: `GOOGLE_ESCRIBIR=1` y reiniciar el portal.
Aun así el portal **no edita solo**: un agente deja una *propuesta de corrección*; una persona de Ingeniería/Gerencia/Sistemas la **aprueba** en
«Propuestas de agentes»; recién ahí se escribe, y solo si la celda sigue diciendo lo que el agente vio.

## Qué hace el índice con Google (fase 1)
- Cada acceso directo de `Z:\Doc_Productos` que apunta a un Google Sheets entra al índice como una planilla más, en la carpeta del acceso
  directo y con el nombre del archivo de Drive terminado en `.gsheet` (por ejemplo `MODULOS/MDA100/LDM-MDA100.gsheet`). Esa ruta no existe en el disco:
  el portal sabe a qué planilla de Google corresponde.
- Se leen **todas las hojas** (menos «Control de cambios»), igual que con los archivos locales. Si dos accesos directos apuntan a la misma planilla, entra una vez.
- Para no gastar el cupo de Google, primero se baja en una sola lista el mapa de carpetas y planillas de la unidad (con la fecha de modificación) y
  solo se vuelven a leer las planillas que cambiaron en Drive. Si Google responde «demasiadas consultas» (429), se espera y se reintenta.
- Una planilla que no se pudo leer aparece en «omitidos» con el motivo, empezando por «Google Sheets:».
- En un pedido, las planillas de Google que tienen el código se muestran con la etiqueta «Google Sheets» (enlace para abrirla).

### Toda la unidad de Drive (carpeta virtual «@Drive»)
- Además de las planillas con acceso directo en `Z:`, el índice suma **todas** las planillas de la unidad: las Google Sheets y las planillas subidas como
  archivo (`.xlsx`, `.xlsm`, `.ods`, `.xls`; se bajan a una carpeta temporal para leerlas, y los `.xls` necesitan LibreOffice). Aparecen bajo `@Drive/…`
  con la misma estructura de carpetas que en Drive. Las que ya tienen acceso directo en `Z:` no se repiten. Las carpetas obsoletas no entran (igual que en `Z:`).
- Funciona aunque la PC no tenga `Z:`.
- `GOOGLE_DRIVE_COMPLETO=0` vuelve a dejar solo las planillas con acceso directo.
- **Limitación:** las planillas **subidas** a Drive se leen, pero un pedido todavía no las modifica (quedan como pendientes con el motivo). Las Google Sheets sí.

## Pedidos sobre Google Sheets (fase 2)
Con `GOOGLE_ESCRIBIR=1`, un pedido aprobado modifica las planillas de Google con la **misma regla** que los archivos locales (`backend/app/google_pedidos.py`):
- **Respaldo:** antes de tocar nada se baja una copia `.xlsx` a la carpeta de respaldos del pedido.
- **Revisión** (lo normal): una copia de la planilla tal como estaba va a la carpeta `OBSOLETO` de Drive (junto a la planilla; se crea si no existe) con el
  nombre viejo; la planilla se edita y se renombra con la revisión siguiente. Mantiene su enlace de Google y los accesos directos de `Z:` que guardan
  la ruta `G:\…\X.gsheet` se reapuntan al nombre nuevo (los que guardan la dirección web siguen andando solos). Si en `OBSOLETO` ya había una copia
  con ese nombre, va a la papelera de Drive (igual que con los locales, que se pisa).
- **Versión:** se crea una copia con la versión siguiente en la misma carpeta y se edita la copia; la anterior sigue vigente.
- **Sugerencias:** se escriben en la misma planilla, sin cambiarle el nombre.
- Siempre se anota la fila en la hoja «Control de cambios» (se crea si no existe) y se verifica antes de escribir que cada celda siga diciendo lo
  que se leyó. Las fórmulas no se tocan (igual que en un `.xlsx`).
- **Revertir:** cada celda vuelve a su valor, se saca la fila de «Control de cambios», vuelve el nombre y las copias creadas van a la papelera de Drive.
- Con `GOOGLE_ESCRIBIR=0`, las planillas de Google del pedido quedan como pendientes (estado «parcial») con el motivo, y se pueden aplicar después con «Reintentar».
- **Diferencia conocida con los locales:** la columna «Sugerencias» nueva no copia el formato del encabezado vecino.

## Cruce con Magnus y accesos directos (fase 3a)
- **Cruce con Magnus:** las filas de listas que viven en Google Sheets ahora se comprueban (se relee el color real en Google) y, con `GOOGLE_ESCRIBIR=1`,
  se puede **quitar el amarillo** y **corregir el código** igual que en las locales: mismas comprobaciones por fila (si la fila cambió o es naranja no se toca),
  mismo nombre, respaldo `.xlsx`, fila en «Control de cambios» y revertir (vuelven el código y el relleno amarillo). En el Excel de las listas, la ruta de una lista de
  Google se muestra como su dirección web.
- **Accesos directos:** con la cuenta conectada, los que apuntan a Google Sheets dejan de figurar «sin revisar»: dicen **Funciona**, **Roto** (la planilla ya no está)
  o **Apunta a una revisión vieja** (hay una revisión más nueva de la misma versión en la misma carpeta de Drive). «Reparar» los reapunta igual que a los locales
  (solo los que guardan la ruta `G:\…\X.gsheet`; los que guardan la dirección web se cambian a mano).

## Revisiones y obsoletos en Drive (fase 3b) y listas de materiales
Con `GOOGLE_DRIVE_COMPLETO=1`:
- **Revisiones y obsoletos** recorre también la unidad (rutas `@Drive/…`) con las **mismas reglas que Z:**: revisión anterior a OBSOLETO, copias comparadas por
  contenido (iguales: queda la última modificada; distintas: decide una persona, con «Ver diferencias» y «Abrir» en Google), más de 10 años y más de 5 revisiones
  dentro de las carpetas de obsoletos. Analizar no cambia nada.
- **Ejecutar en Drive** exige además `GOOGLE_ESCRIBIR=1`. El archivo se **mueve** (mismo id: los accesos directos con la dirección web siguen andando) a la carpeta
  OBSOLETO de su carpeta (se crea si no hay) o, si sale de una carpeta de obsoletos, a la carpeta **«Papelera SERVPORT»** de la unidad (nunca a la papelera de Google).
  Antes de mover se vuelve a preguntar a Drive si cambió. Nunca se pisa un nombre: se agrega « (2)». **Deshacer** devuelve cada archivo a su carpeta con su nombre.
  Sin `GOOGLE_ESCRIBIR=1`, lo de Drive se muestra y la vista previa avisa que no se va a mover.
- **Listas de materiales** (colores, pase a azul, Lexa): una lista de Drive cuenta aunque no tenga acceso directo en Z: (misma regla de versión y revisión; a igual
  versión gana el acceso directo de Z:). La carpeta de Drive se asocia al producto de Z: por el **nombre completo** o, si una de las dos se llama exactamente como el
  código («RIT4H2MA»), por el código. Los productos que tienen lista en Drive y **ninguna carpeta en Z:** aparecen aparte, con familia «Drive/…».
- Google limita las consultas a Sheets (unas 60 por minuto por cuenta): el portal las espacia solo (55 por minuto) y recuerda lo leído por fecha de modificación,
  así que solo la primera lectura completa es lenta.
- **Limitación conocida:** las planillas **subidas** a Drive como archivo (.xlsx, .ods, .xls) se leen (búsqueda, códigos, revisiones), pero el portal no las edita
  y las listas de materiales solo toman Google Sheets.

## Seguridad
- La clave es de **solo este robot**: si se filtra, en Google Cloud → la cuenta → *Claves* → eliminar la clave, y crear otra. O quitar al robot de los miembros de la unidad: pierde el acceso al instante.
- El robot solo ve lo que se le compartió (la unidad `Doc_Productos`), no todo el Drive de la empresa.
- El portal guarda en la auditoría quién aprobó cada edición y qué valor tenía antes cada celda.
- El archivo de la clave no está en el repositorio (`scripts/revisar_secretos.py` además frena claves privadas).
