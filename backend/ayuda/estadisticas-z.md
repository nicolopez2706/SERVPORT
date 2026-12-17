---
titulo: Cómo se calculan los números de las carpetas de Z
claves: estadísticas, porcentaje, naranja, carpetas, productos, inconsistencias, z, doc_productos, cuántas, cuantas, sin lista
enlace: #/asistente
---
Los números de Z salen de **revisar todas las carpetas de producto** de Doc_Productos (solo lectura): para cada una se toma la última revisión de la lista y se cuentan las filas por color. La revisión completa tarda unos minutos, así que el portal guarda el resultado y lo refresca en segundo plano cuando tiene más de un día.

Siempre conviene mirar **sobre qué base** es un porcentaje: «% de carpetas con alguna fila naranja» se calcula sobre las carpetas **con lista leída** (y se informa también sobre el total de carpetas). Las listas que están solo en Google Sheets sin cuenta de servicio, las ilegibles y las carpetas sin lista no entran en el porcentaje de colores.

Inconsistencias que se detectan: carpetas sin lista, accesos directos rotos, listas ilegibles, códigos inválidos o sin regla, códigos repetidos en más de una carpeta, dos revisiones de la misma versión fuera de OBSOLETO (o dos archivos con la misma versión y revisión). Varias versiones juntas (L1V1 y L2V2) y el formato del nombre no se cuentan como problema.
