---
titulo: Qué significa cada color de fila de la lista de materiales
claves: colores, blanco, amarillo, naranja, filas, lista de materiales, ldm, verde, otro color
enlace: #/pase-azul
---
Cada fila de la lista de materiales (LDM) tiene un color de relleno que dice en qué estado está ese ítem:

- **Blanco** (sin relleno): ítem definido y comprable.
- **Amarillo**: insumo comercial ya definido que **Abastecimiento tiene que codificar en Magnus**.
- **Naranja**: ítem **sin definir**; es trabajo de Ingeniería y tiene prioridad.
- **Otro color** (por ejemplo verde): el portal no sabe interpretarlo; el producto queda «a revisar» y lo mira una persona.

El portal lee el color real de las celdas (.xlsx, .xls y .ods). Los colores encontrados se pueden revisar en el informe `listas_colores.csv` del escáner.
