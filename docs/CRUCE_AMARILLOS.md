# Cruce de amarillos con Magnus (18/12/2026)

Pantalla **Control → Cruce de amarillos con Magnus** (`/api/cruce-amarillos`). Solo **lee**: no cambia planillas ni escribe en Magnus. Requiere el permiso `magnus`.

## Para qué sirve
Para cada fila de color de las listas de materiales dice qué hacer, usando el catálogo real de Magnus. **La decisión sale solo del COLOR de la fila y de Magnus; nunca de anotaciones de nadie.**

| Acción | Cuándo |
|---|---|
| Quitar el amarillo | El código ya existe tal cual en Magnus |
| Cambiar el código en la lista | Existe, pero escrito distinto (espacios, `-`, `_`, ceros: `AX-M1R` → `AX-M 1R`, `CP50` → `CP050`). Se marca el carácter que difiere y se explica |
| Confirmar si ya existe | Hay un código parecido en Magnus o varios candidatos. **No es un recuadro aparte:** va en «Dar de alta», marcado «A confirmar» y primero en la lista, con el código de Magnus que podría ser y por qué se parece. Lo decide una persona |
| Dar de alta en Magnus (codificar) | No existe, **o la fila no trae código** (aunque la descripción diga «a definir»: en ese caso se avisa). Se lista **una sola vez** por artículo aunque esté en varias listas, y si hay uno parecido en Magnus también se muestra (columnas «Código parecido en Magnus» y «Cómo se parece») |
| Derivar a Ingeniería | La fila está **pintada de naranja** (no depende del contenido: un `K5` amarillo se trata como amarillo) |

## Color limpio
Antes de decidir, el cruce vuelve a abrir cada lista original (solo lectura, solo dentro de la carpeta de documentos) y lee el color real de la fila con la misma regla del portal: la fila toma el color más grave de sus celdas con texto (naranja > amarillo > otro > blanco). Si una fila de la exportación de amarillos resulta naranja (o al revés) se avisa en «Todas las filas» del Excel. Se puede desmarcar la casilla «Comprobar el color…» si se quiere más velocidad.

## De dónde sale el código de cada fila
El código sale **siempre de la columna «Código Magnus»** (o de una columna llamada exactamente «Código»); **nunca de «Referencia»** (K5, Q1, F1…: referencias del circuito, no códigos). Si una fila llega con «código» igual a la descripción (la referencia leída como código), el cruce vuelve a abrir la lista original, toma la descripción de la columna «Detalle» y deja el código vacío si «Código Magnus» está vacío. Esa fila va a «Dar de alta» con el aviso «no tiene código en la columna Código Magnus».
Para ver cómo lee el portal una lista concreta: `scripts/revisar_lectura_lista.py` (solo lee).

## Código sugerido según los instructivos (apagado)
Se probó proponer un código con los instructivos (`sugerir_codigo.py`), pero en la práctica ninguna propuesta servía, así que **ya no se muestra** ni en «Dar de alta» ni en el Excel. El módulo y sus pruebas quedan en el repositorio, sin usarse, por si se retoma.

## Recuadro de color
Se sacó el recuadro «Revisar el color de la fila». Queda reservado para más adelante: mostrar las filas con colores que no sean ni naranja ni amarillo. El aviso de color de cada fila se sigue calculando y aparece en «Todas las filas» del Excel.

## Anotaciones
Si la planilla trae una columna de Observación, el cruce solo **compara** lo anotado contra su propio resultado (recuadro aparte «Anotaciones»). Nunca cambia la acción.

## Recuadros y Excel
Cada análisis es un recuadro (corregir, altas, confirmar, quitar, ingeniería, revisar color, anotaciones y hallazgos del catálogo) con su explicación y su botón **Exportar este recuadro a Excel**. El Excel general trae un Resumen, todas las filas y una hoja por recuadro.

## De dónde salen los artículos
1. **Exportaciones** (completas). Las 4 «Inventario de artículo valorizado»: productos (líneas 1–499) e insumos (500–999), cada uno con enfoque compra y enfoque venta (Magnus no deja exportar costo y precio juntos: se cruzan por código). Se guarda la última subida (`data/magnus_indice.json`) para no volver a cargarlas; es una foto de ese día.
2. **API de Magnus** (objetivo de SERVPORT). Se enchufa con `magnus_api.leer_articulos()` (lo hace el chat «Magnus API»). Hasta que exista, la opción da error claro. **Cobertura parcial**: la API solo ve lo marcado «mostrar en web» (1.317 de 2.368 en la medición de Maxi), así que con ella un código no visto no se declara inexistente: queda como «Confirmar con la exportación».
3. Midió cuánto ve la API: `scripts/cobertura_api_magnus.py` (credenciales solo desde `backend\.env`).

## Cómo busca un código (en orden)
exacto → recortado (espacios de los bordes) → formato (ignora espacios, `-`, `_`) → ceros (ignora ceros a la izquierda) → dentro de la descripción → parecido (solo si coinciden los valores numéricos/modelo).
El `.` y la `/` **no** se ignoran: `ACC 2.5/1 MTC` y `ACC 25/1 MTC` son artículos distintos. Una diferencia de un solo carácter es solo una pista en el Excel, nunca decide (`NXB-63 1P C32` ≠ `NXB-63 2P C32`).

## Hallazgos sobre el catálogo (hoja «Magnus - …» del Excel)
Duplicados probables (`PMT_PDDTAB` / `PMT PDDTAB`), códigos con espacios o caracteres invisibles, artículos con stock y sin costo, y costo de venta MENOR que el de compra (solo se marca cuando la venta queda por debajo del costo; que sea más cara es lo normal).

## Pendiente
- Conectar `leer_articulos()` cuando el chat de la API tenga el cliente de solo lectura (campos de `getproductsv2` sin documentar: no se inventaron).
- Las altas siguen siendo a mano en Magnus (la API no documenta alta de artículos en el ERP).

## Cómo se lee cada recuadro
- **Celdas vacías**: nunca quedan en blanco. Llevan `∅` y la razón (por ejemplo «Sin parecido en Magnus: es un alta nueva»). Las columnas para completar a mano («Código definitivo…», «Hecho») sí quedan en blanco a propósito.
- **Espacios**: todo espacio que sobra (al principio, al final o repetido) o espacio duro se ve como un espacio REAL resaltado en fluor (sin puntos); lo que falta en un código se marca con una barrita fluor; solo la tabulación (`→`) y los caracteres invisibles (`▯`) se dibujan, porque de otro modo no se verían. En el Excel la celda va con fondo fluor y lo que cambia en negrita roja subrayada. Un espacio suelto en el medio de un código es normal y no se marca.
- **Copiar ruta**: cada fila con archivo trae el botón «Copiar ruta» (en «Dar de alta», «Copiar rutas» con la ruta de cada lista donde está el artículo).
- **Filtro**: los recuadros de más de 6 filas tienen un filtro de texto.
- **Sin IA**: el cruce es código fijo; las anotaciones solo se leen por palabras clave y se comparan en su recuadro, nunca cambian el resultado.
- **Velocidad**: el color de cada fila se comprueba abriendo cada lista una sola vez y en paralelo (`Z_HILOS`, por defecto 8).

## Una sola pantalla: «Cruce con Magnus»
Antes había dos: «Cruce con Magnus (prueba)» y «Cruce de amarillos con Magnus». Ahora es una (`#/cruce-amarillos`; la dirección vieja `#/cruce-magnus` redirige) y sirve para dos cosas:
- **Filas amarillas** (último recorrido de Z: o planilla bajada del portal): qué hacer con cada fila.
- **Lista de códigos suelta** (`lista_tipo: "codigos"`; una columna alcanza, con o sin encabezado; columnas a mano con `columnas: {codigo, detalle}`, y al indicarlas la primera fila es el encabezado): mismos recuadros (ya están, corregir, no están, confirmar) más «Descripción distinta a la de Magnus», «De tu lista: sin costo en Magnus» y «Códigos de Magnus que no están en tu lista». No hay color, anotaciones ni rutas de lista.
- `cruce_magnus.py` queda solo como lector de archivos (`_leer_filas`, `_col`, `_guardar_tmp`); ya no tiene ruta propia en la API.

Pantalla: las tarjetas del resumen llevan al recuadro; los encabezados de cada recuadro ordenan al hacer clic; clic en un código lo copia.

## Botones que cambian las listas (21/12/2026)
En los recuadros **«Código para corregir en la lista»**, **«Quitar el amarillo»** y **«Dar de alta en Magnus, o confirmar si ya existe»** cada fila trae una casilla y el recuadro un botón. Código: `backend/app/cruce_ejecutar.py`; ruta `POST /api/cruce-amarillos/pedido`; pedido de tipo `cruce`.

| Recuadro | Qué hace en la lista |
|---|---|
| Quitar el amarillo | Saca el relleno amarillo de las celdas de esa fila (una celda naranja o de otro color no se toca) |
| Código para corregir | Escribe el código de Magnus en la columna «Código Magnus» (o «Código») de esa fila y le saca el amarillo |
| Dar de alta / confirmar | Escribe el código de Magnus en **todas** las listas donde está el artículo y les saca el amarillo. Si es «A confirmar» viene el código propuesto (se puede cambiar); si es un alta nueva, se escribe el código que Abastecimiento creó en Magnus (antes hay que volver a subir las exportaciones) |

- **Nada se cambia en el momento:** el botón arma un pedido en «Pedidos». Lo aprueba otra persona (salvo Sistemas, nadie aprueba lo que pidió) y puede sacar carpetas. Con `READ_ONLY=1` se arma pero no se ejecuta. Lo pide una persona: el usuario «Automatización» no puede.
- **Mismo nombre:** el archivo se guarda con el mismo nombre (no cambia versión ni revisión), con respaldo, anotado en la hoja «Control de cambios», y el pedido se puede **revertir**.
- **Comprobaciones:** el código nuevo tiene que estar tal cual en la última exportación de Magnus guardada; para quitar el amarillo, el código de la fila también. Al ejecutar se vuelve a leer cada lista: si la fila ya no tiene el código que vio el cruce, o está pintada de naranja, **no se toca** y queda anotado por qué («Filas que no se tocaron»).
- **No se puede (por ahora):** listas `.xls` (para guardarlas con el mismo nombre habría que convertirlas y cambiaría el formato: pasarlas a `.xlsx` a mano) y listas que están solo en Google Sheets (se enchufa en `cruce_ejecutar.aplicar` cuando el portal escriba en Google). La casilla aparece apagada con el motivo.
- En `.ods` el amarillo se saca con un estilo nuevo, copia del que tenía la celda pero sin fondo: las demás celdas que usaban ese estilo no cambian.
