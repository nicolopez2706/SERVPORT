# Escáner de listas de materiales (solo lectura)

Recorre la carpeta de documentos de productos (`Z:\Doc_Productos`), lee la lista de materiales (LDM) más nueva de cada producto
y cuenta cuántas filas están en **blanco**, **amarillo** o **naranja**. **No modifica nada** en Z: ni en S:; solo escribe informes `.csv`.

## Qué significa cada color de fila (reunión del 11/12)
- **Blanco** (sin relleno o relleno blanco): ítem definido y comprable.
- **Amarillo**: insumo comercial definido que Abastecimiento tiene que codificar en Magnus.
- **Naranja**: ítem sin definir; es trabajo de Ingeniería y tiene prioridad.

Regla de pase de verde a azul que aplica el informe (columna `pase_a_azul`):
| Resultado | Qué significa |
| --- | --- |
| `pasa` | Todo blanco: puede pasar. |
| `pasa_con_tarea` | Blanco + amarillo: puede pasar y se genera una tarea a Abastecimiento (48 h a 1 semana). |
| `bloquea` | Hay alguna fila naranja: no pasa y se avisa a Ingeniería. |
| `revisar` | Hay un color que no es ninguno de los tres (por ejemplo verde): lo mira una persona. |

El pase en Magnus **no se hace** desde el escáner: solo propone.

## Cómo elige la lista de cada producto
- Producto = carpeta dentro de `Productos_Catalogo` o `Productos_Especiales` de cada familia (si no existen, familia/producto).
- Candidatas: `<COD>_L1V1R0_<fecha>.ods`, `LDM-<COD>-D1V1R1.xls` o cualquier planilla dentro de una subcarpeta tipo «Listado de Materiales». Se usa la de **mayor versión y revisión**.
- **No mira dentro de OBSOLETO** (si hay un `v1r1` repetido ahí, no importa).
- Si el producto tiene solo un acceso directo a Google Sheets, queda como `solo_google_sheets`: hace falta la cuenta de servicio de Google para leerla.
- Un acceso directo `.lnk` a una planilla que existe se sigue y se lee la planilla destino.

## Informes (carpeta `backend\data\informes_ldm`, separados por `;`)
- `listas_productos.csv`: un renglón por producto (archivo usado, filas, % de cada color, pase a azul).
- `listas_familias.csv`: por familia, cuántos productos hay, cuántos tienen lista, % de filas por color y cuántos pasan/bloquean.
- `listas_sin_lista.csv`: productos sin lista, con acceso roto, ilegibles o solo en Google Sheets.
- `listas_colores.csv`: colores reales encontrados y cómo se interpretó cada uno. **Conviene mirarlo la primera vez** para confirmar que el criterio es el correcto.

## Cómo correrlo (en la PC con acceso a Z:)
PowerShell COMÚN (no admin: la ventana de administrador no ve Z:):
```powershell
cd C:\servport\backend
.\.venv\Scripts\Activate.ps1
python escanear_listas_materiales.py "Z:\Doc_Productos" --limite 30     # prueba rápida
python escanear_listas_materiales.py "Z:\Doc_Productos"                  # completo
```
Opciones: `--familia RIT` (solo familias que contengan ese texto), `--salida C:\informes`.

## Estadísticas de Z para el Asistente (agregado el 11/12)
El portal repite este recorrido **en segundo plano** (`backend/app/zstats.py`, solo lectura) para poder contestar desde el Asistente o el agente *Analista de Z*:
- **Porcentajes con su base**: `pct_sobre_con_lista` (sobre las carpetas que tienen lista) y `pct_sobre_total_carpetas` (sobre todas). El Asistente siempre dice cuál usa y de cuándo son los datos.
- **Inconsistencias** por tipo: `sin_lista`, `acceso_roto`, `ilegible`, `solo_google`, `codigo_invalido`, `codigo_sin_regla`, `duplicado`, `version`, `varias_listas`. Para cada producto elige la **última revisión**.
- Se refresca solo si tiene más de `Z_RESUMEN_HORAS` (24 h); `Z_RESUMEN_AUTO=0` lo apaga. Entra Ingeniería, Sistemas, Gerencia y Abastecimiento a verlo; lo refrescan Ingeniería, Sistemas y el usuario de servicio.
- Pantalla/API: `GET /api/zstats`, `GET /api/zstats/inconsistencias`, `POST /api/zstats/refrescar`.

## Exportar a Excel las filas naranja y amarillas (agregado el 15/12)
Para que **Ingeniería** vea solo lo naranja y **Abastecimiento** solo lo amarillo (que tiene que codificar en Magnus):
- **Pantalla:** menú «Control» → **Listas: naranja y amarillo** (`#/listas-colores`). Tres botones: *los dos*, *solo naranjas · Ingeniería*, *solo amarillos · Abastecimiento*. Lo ven Abastecimiento, Ingeniería, Gerencia y Sistemas (permiso `zstats_exportar`), **solo en la PC que tenga `EXPORTAR_LISTAS=1` en `backend\.env`** (apagado por defecto: en SERVELECFIN01 no aparece hasta que se prenda).
- **API:** `GET /api/zstats/exportar?color=todos|naranja|amarillo[&familia=RIT]` devuelve `{name, base64, resumen}` (igual que el Excel de Cronos).
- **Qué trae el Excel:** una hoja por color con familia, producto, **fila en la planilla**, código, detalle, cantidad y archivo; una hoja «Productos» (cuántas filas naranja y amarillas tiene cada producto) y una hoja «Info» (fecha de los datos, cuántas carpetas no se pudieron leer, cómo se cuenta).
- **De dónde salen los datos:** del último recorrido de `zstats.py` (no abre Z: al descargar, es inmediato). Desde esta versión el recorrido guarda también las filas amarillas y naranjas (`version: 2` en `z_resumen.json`). **La primera vez hay que apretar «Actualizar recorrido»** (tarda unos minutos); mientras tanto el botón avisa que el recorrido guardado es anterior.
- **Qué no incluye:** productos sin lista, con acceso roto o ilegibles, y los que están **solo en Google Sheets** si todavía no está configurada la cuenta de servicio (la hoja «Info» dice cuántos son). Una fila con celdas de los dos colores se cuenta una sola vez, como naranja.
- Es **solo lectura**: no modifica nada en Z: ni en S:.
