---
titulo: Escáner de listas de materiales y estadísticas de Z
claves: escáner, escaner, escanear, listas de materiales, ldm, doc_productos, informe, listas_productos, listas_familias, sin lista, solo google sheets, versión mayor, obsoleto, exportar naranjas, filas naranjas y amarillas, acceso roto
enlace: #/inicio
---
El **escáner** recorre `Doc_Productos` en **solo lectura** y, para cada producto, elige su lista de materiales y la clasifica por colores.

- **Producto:** una carpeta dentro de `Productos_Catalogo` o `Productos_Especiales` de cada familia (si no existen, familia/producto).
- **Qué lista usa:** entre las candidatas (`<COD>_L1V1R0_<fecha>.ods`, `LDM-<COD>-D1V1R1.xls` o una planilla en una subcarpeta tipo «Listado de Materiales»), la de **mayor versión y revisión**. **No mira dentro de OBSOLETO.** Un acceso directo `.lnk` a una planilla existente se sigue; si el producto solo tiene un acceso directo a Google Sheets, queda como `solo_google_sheets` y hace falta la cuenta de servicio de Google para leerlo.
- **Colores de fila:** blanco = listo; amarillo = insumo a resolver (Abastecimiento); naranja = falta trabajo de Ingeniería (ver el tema de colores).
- **Informes** (carpeta `backend\data\informes_ldm`, separados por `;`): por producto, por familia, productos sin lista / con acceso roto / ilegibles / solo Google Sheets, y los colores reales encontrados (conviene mirarlos la primera vez).
- **Para Lexa:** el analista de Z responde con **números calculados por el portal** (porcentaje de carpetas con filas naranja, sin lista, accesos rotos, códigos inválidos o duplicados), siempre con la base y la fecha de los datos. Hay también una exportación a Excel de las filas naranja y amarillas.
