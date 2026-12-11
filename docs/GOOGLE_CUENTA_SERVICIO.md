# Conectar Google (cuenta de servicio) — leer y editar las listas de materiales de los accesos directos

**Para qué sirve.** La versión vigente de muchas listas de materiales vive en Google Sheets (en `Z:\Doc_Productos` hay accesos directos
`…gsheet - Acceso directo.lnk` que apuntan a la unidad compartida `Doc_Productos` de Google Drive). Para que el portal las lea (colores
blanco/amarillo/naranja, códigos) y, con aprobación de una persona, corrija códigos, necesita una **cuenta de servicio**: un "usuario robot"
de Google con permisos propios y revocables.

**Qué va a poder y qué no**

| | Lectura | Edición |
|---|---|---|
| Planillas de Google Sheets (las de los accesos directos) | Sí | Sí, **solo** la columna «Código Magnus», **solo** tras aprobar una persona una propuesta, con el interruptor `GOOGLE_ESCRIBIR=1`, verificando antes que la celda no haya cambiado, y registrando el valor anterior (Drive además guarda el historial de versiones) |
| Archivos locales en `Z:` / `S:` | Sí | **No**: el portal nunca modifica `Z:` ni `S:` (si querés cambiar esa regla lo hablamos aparte) |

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
pegar el mail del robot (paso 4) → rol **Colaborador** (puede leer y editar archivos, no puede borrar ni mover) → *Enviar*.
Si Drive dice que no se puede agregar a alguien de fuera de la organización, el administrador de Workspace tiene que permitir compartir
con externos para esa unidad (la cuenta de servicio cuenta como externa). Si en algún caso hay planillas fuera de esa unidad (en "Mi unidad" de alguien),
compartir esa carpeta o archivo con el mismo mail.

**Paso 7 — Decirle al portal dónde está la clave.** En el `.env` del portal (en el servidor) agregar (poniendo tu ruta real):

```
GOOGLE_CREDENCIALES=C:\servport_secretos\google-servport.json
GOOGLE_ESCRIBIR=0
```
`GOOGLE_ESCRIBIR=0` deja todo en **solo lectura**. Reiniciar el portal después de cambiar el `.env`.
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

## Seguridad
- La clave es de **solo este robot**: si se filtra, en Google Cloud → la cuenta → *Claves* → eliminar la clave, y crear otra. O quitar al robot de los miembros de la unidad: pierde el acceso al instante.
- El robot solo ve lo que se le compartió (la unidad `Doc_Productos`), no todo el Drive de la empresa.
- El portal guarda en la auditoría quién aprobó cada edición y qué valor tenía antes cada celda.
- El archivo de la clave no está en el repositorio (`scripts/revisar_secretos.py` además frena claves privadas).
