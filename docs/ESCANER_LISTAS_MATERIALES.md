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
