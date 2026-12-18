---
titulo: Lista de materiales, lista de costos y lista de precios (LM, LC y LP)
claves: lm, lc, lp, lista de materiales, lista de costos, listado de costos, lista de precios, costo, precio, costeo, bom, dueño, valorizar, costo de compra, flujo de listas, abastecimiento, comercial, horas de ingeniería, costo fijo indirecto
enlace: #/inicio
---
**Son tres documentos distintos, cada uno con su dueño** (esquema definido por Gerencia):

| Documento | Dueño | Qué es |
|---|---|---|
| **LM · Lista de materiales** | Ingeniería | Receta del equipo: qué insumos y cantidades lleva. Vive en la carpeta del producto en Doc_Productos. |
| **LC · Lista de costos** | Abastecimiento | Copia de la LM (renombrada «listado de costos») con cada insumo valorizado. |
| **LP · Lista de precios** | Comercial | Precio de venta del producto en sus variantes según el tipo de cliente. |

**Regla de fondo:** quien genera la lista de costos **no toca la lista de materiales**. La LC es una copia en la misma carpeta del producto.

**Cómo se calcula el costo (diseño acordado):** una automatización busca los códigos de insumos de la LC en Magnus, multiplica **cantidad × precio unitario** y suma el **costo total de insumos**. A eso se le suman **horas de ingeniería, de producción y de ensayo y puesta en marcha**; esa suma de horas compone las **horas de costo fijo indirecto** que se asignan. Los ítems que no se encuentran en Magnus le llegan como alerta (mail o Slack) a Abastecimiento para que cotice, busque precios y dé de alta el insumo.

**Flujo propuesto por Gerencia para cada código nuevo de producto en Magnus:**
1. Se dispara una automatización que le pide a **Ingeniería** la lista de materiales.
2. Terminada la LM, se carga en Magnus el **link de acceso** a ella.
3. La misma automatización le pide a **Abastecimiento** la lista de costos.
4. El costo resultante se carga en Magnus como **costo de compra**.
5. Terminada la LC, se le pide a **Comercial** el precio por tipo de cliente.
6. El precio generado se carga en Magnus.

**Estado hoy (importante, no inventar):** esto es un **diseño, no está implementado en SERVPORT**. Hoy SERVPORT cubre solo la **lista de materiales**: lee sus colores, revisa sus códigos contra Magnus, propone correcciones y decide si un pedido puede pasar a azul. No calcula costos ni precios, no tiene un rol «Comercial» y escribir en Magnus (costo de compra, precio, links) requiere la API de Softech y la aprobación de una persona. Para sumarlo habría que definir antes los roles de Abastecimiento y Comercial en el portal.
