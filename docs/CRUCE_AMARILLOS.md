# Cruce de amarillos con Magnus (18/12/2026)

Pantalla **Control → Cruce de amarillos con Magnus** (`/api/cruce-amarillos`). Solo **lee**: no cambia planillas ni escribe en Magnus. Requiere el permiso `magnus`.

## Para qué sirve
Para cada fila amarilla de las listas de materiales dice qué hacer, usando el catálogo real de Magnus:

| Acción | Cuándo |
|---|---|
| Quitar el amarillo | El código ya existe tal cual en Magnus |
| Poner / cambiar el código en la lista | Existe, pero escrito distinto (espacios, `-`, `_`, ceros: `AX-M1R` → `AX-M 1R`, `CP50` → `CP050`) |
| Confirmar si ya existe | Hay un candidato dudoso (otro valor, otra variante): lo decide una persona |
| Dar de alta en Magnus | No existe. Se lista **una sola vez** por artículo aunque esté en varias listas, con línea sugerida y cercanos |
| Derivar a Ingeniería | Es un designador (`K5`, `Q3`…) o «falta definir»: es naranja |

Si la planilla trae una columna de **Observación** (como la de Fabri), también compara lo que anotó la persona contra lo que dice Magnus (Coincide / a medias / No coincide / A confirmar).

## De dónde salen los artículos
1. **Exportaciones** (completas). Las 4 «Inventario de artículo valorizado»: productos (líneas 1–499) e insumos (500–999), cada uno con enfoque compra y enfoque venta (Magnus no deja exportar costo y precio juntos: se cruzan por código). Se guarda la última subida (`data/magnus_indice.json`) para no volver a cargarlas; es una foto de ese día.
2. **API de Magnus** (objetivo de SERVPORT). Se enchufa con `magnus_api.leer_articulos()` (lo hace el chat «Magnus API»). Hasta que exista, la opción da error claro. **Cobertura parcial**: la API solo ve lo marcado «mostrar en web» (1.317 de 2.368 en la medición de Maxi), así que con ella un código no visto no se declara inexistente: queda como «Confirmar con la exportación».
3. Midió cuánto ve la API: `scripts/cobertura_api_magnus.py` (credenciales solo desde `backend\.env`).

## Cómo busca un código (en orden)
exacto → recortado (espacios de los bordes) → formato (ignora espacios, `-`, `_`) → ceros (ignora ceros a la izquierda) → dentro de la descripción → parecido (solo si coinciden los valores numéricos/modelo).
El `.` y la `/` **no** se ignoran: `ACC 2.5/1 MTC` y `ACC 25/1 MTC` son artículos distintos. Una diferencia de un solo carácter es solo una pista en el Excel, nunca decide (`NXB-63 1P C32` ≠ `NXB-63 2P C32`).

## Hallazgos sobre el catálogo (hoja «Magnus - …» del Excel)
Duplicados probables (`PMT_PDDTAB` / `PMT PDDTAB`), códigos con espacios o caracteres invisibles, artículos con stock y sin costo, y costo de venta muy distinto al de compra.

## Pendiente
- Conectar `leer_articulos()` cuando el chat de la API tenga el cliente de solo lectura (campos de `getproductsv2` sin documentar: no se inventaron).
- Las altas siguen siendo a mano en Magnus (la API no documenta alta de artículos en el ERP).
