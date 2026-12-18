# API de Magnus — resumen de la guía de Bpup (14/12/2026)

Fuente: «Guía de conexión a la API de Magnus» de Maximiliano Yañez (**Bpup**, no Softech), entregada a Nico el 14/12/2026 con autorización de Victoria.
Es un **resumen con palabras propias** para decidir qué hacer en SERVPORT; el PDF original queda con Nico. **Aquí no hay claves ni credenciales** y no deben agregarse.
Cada dato dice si Maxi lo **midió** con una llamada real o si sale del **código** de su integración con Salesforce (no probado).

## 1. Qué es y dónde está
- La API es la de **Glowix** (la tienda de Softech) y corre en `tienda.servelec.com.ar`. Documentación pública: `developer.glowix.biz` (versión de Servelec: 25.2.2 según Softech).
- URL de datos: `https://tienda.servelec.com.ar/developer/api/v2`. **URL para pedir el acceso -> `https://tienda.servelec.com.ar/oauth/` + el nombre del recurso de emisión que figura en la guía de Maxi (termina en «_token»)** (en la raíz del host; bajo la ruta de la API da 404).
- La v1 (sin token) se da de baja el **01/01/2027**: usar solo la v2.
- **No hay entorno de prueba de Magnus.** Las tres orgs de Salesforce (dev, UAT, prod) escriben en el mismo Magnus productivo.

## 2. Autenticación (medido 25/08/2026)
- OAuth2 con *grant password*: `POST` al URL del token, `application/x-www-form-urlencoded`, 7 campos obligatorios: `client_id`, `client_secret`, `grant_type=password`, `scope=gam_user_data`, `username`, `password`, `authentication_type_name=local`.
- Respuesta 200 con `access_token` (opaco, no JWT), `token_type: Bearer`, `expires_in: 3600`. No hay `refresh_token`: al vencer se pide otro con las mismas credenciales. Cada emisión da un token distinto.
- La primera emisión del día tardó 8,9 s (arranque en frío): **timeout de 30 s**. Softech no confirmó un límite de emisiones.
- En cada llamada: `Authorization: Bearer <token>`. Sin token o inválido: 401.
- Las **credenciales las entrega Victoria o Softech**; no van en documentos, en el repositorio ni en el chat.

## 3. Qué se puede leer (todos GET)
| Endpoint | Sirve para | Paginación / tope | Filtros | Estado de la medición |
|---|---|---|---|---|
| `/getproductsv2` | Catálogo y precios por lista | `Pagenumber`, `Pagesize` (tope **20**; informa `total_pages`) | `Product_Id`, `Search`, `Status`, `Pricelist_Id`, … | medido en v2 |
| `/getcustomers` | Clientes | tope **50**, no informa total | `Id`, `Id_Number` (CUIT), … | medido en v2 |
| `/getcurrentaccount` | Cuenta corriente de un cliente | tope no medido (usa 10) | `Customer_Id`, `Date_From`, `Date_To`, … | medido en v2 |
| `/getorders` | **Pedidos con sus líneas** | tope de v2 no medido (v1: 50) | `Order_Id`, `Customer_Id`, `Status`, `Fromdate`, `Todate`, … | v2 solo con `Order_Id`; listado completo medido en v1 |
| `/getparameter` | Parámetros del ERP (cotización del dólar) | `Pagenumber`, `Pagesize` | `Parameter_Name` | código + medición 08/09 |

Pedidos: la respuesta es un **arreglo plano**; cada pedido trae `order_id` (texto), `status` (número), `external_reference`, `invoice_number`, `payment_status`, `type`, `total_payment`, un bloque `Customer` y `Items[]` con las líneas (`product_id`, `name`, `quantity`, `price`, …). En el barrido de la v1 había 139 pedidos y 16 sin líneas.

**Estados del pedido** (lectura de Maxi, **no hay tabla oficial de Softech**): 1 recibido sin enviar al ERP · 2 confirmado sin ingresar · 3 ingresado · 4 en proceso · 10 en preparación · 5 facturado · 6 cancelado. Hay códigos que no sabe interpretar (7, 30, 99). **La API no informa cuándo cambió el estado.** El pedido 793 figura cancelado aunque entró al ERP (no investigado).

## 4. Qué escribe la API (y por qué casi no sirve para SERVPORT)
Solo hay tres escrituras, **todas reales y sin forma de distinguir una prueba**:
- `POST /orders`: crea un pedido real en Magnus. Un pedido cancelado deja tomada su `external_reference`.
- `POST /customers`: alta de cliente en Glowix (pasa al ERP con el primer pedido).
- `POST /products`: escribe **solo en Glowix, no llega al ERP** (medido 02/10).

**Consecuencia para SERVPORT:** esta guía **no documenta ninguna operación para cambiar el estado de un pedido (verde → azul) ni para dar de alta un artículo en el ERP.** Lo que se pensó para el cargador Magnus y el pase a azul por API **no tiene endpoint conocido**. Hasta que Bpup/Softech digan lo contrario: el pase a azul y el alta de artículos **se hacen a mano en Magnus**, y los agentes solo proponen.

## 5. Solo lectura
Maxi **no tiene confirmado** si el usuario de integración (o su `scope`) distingue lectura de escritura, ni si Softech puede crear un usuario de solo lectura. Recomienda pedir uno aparte; si no existe, usar un usuario propio para las automatizaciones y **solo GET**, con un único punto que obtiene el token (disciplina, no restricción técnica).

## 6. Trampas medidas
- **Un filtro mal escrito se ignora en silencio**: devuelve el listado desde el principio con 200. Los nombres no son parejos (`Id` en clientes, `Customer_Id` en cuenta corriente y pedidos). Siempre verificar que lo devuelto coincide con lo pedido.
- **Pasarse del tope de `Pagesize` devuelve lista vacía con 200** (se confunde con «no hay más»). Softech ya bajó el tope de productos de 50 a 20 sin avisar.
- **Codificación**: `getproductsv2` dice `utf-8` en el encabezado pero los bytes vienen en **latin-1**. 284 nombres están dañados en la base de Softech.
- **Catálogo incompleto**: la API solo devuelve lo marcado «mostrar en web»: 1.317 productos contra 2.368 del ERP; 191 códigos de la lista de precios de Servelec no aparecen. **Un código que existe en Magnus puede figurar como inexistente.**
- La cuenta corriente solo trae movimientos desde el 16/06/2026 y no expone saldo ni límite de crédito. `credit_risk`, `vendor_id` y `transport_id` no los carga nadie.
- No hay límite estricto de pedidos por segundo, pero conviene **paginar en secuencia y no paralelizar**. Si el token es inválido: 401.
- Los reclamos a Softech van **por un único caso abierto**: coordinar con Victoria antes de escribirles. No usar ejemplos viejos sin `Bearer`.
- El spec dice cosas que no son ciertas (token JWT, `Footer[]` en pedidos): manda la respuesta real.

## 7. Buenas prácticas que adopta SERVPORT
Usuario propio (no el de Salesforce) · token cacheado ~59 min · paginación secuencial dentro del tope · **ninguna escritura sin aprobación humana** · registrar cada llamada (endpoint, filtros, fecha, cantidad) y validar que el resultado coincide con el filtro · credenciales solo en el `.env` del portal o en el gestor de n8n, nunca en un flujo ni en un prompt.

## 8. Opciones y qué conviene para SERVPORT
(a) Directo a la API · (b) leer desde Salesforce (solo lectura controlada por Servelec/Bpup, con desfase de sincronización; el estado de pedidos solo está para los que nacen en Salesforce) · (c) mixta.
**Propuesta (a confirmar con Nico/Victoria/Maxi):** el portal lee **por la API (solo GET)** los pedidos y sus estados (lo que necesita el pase a azul y el aviso a Producción) y mantiene la lectura por **SQL de solo lectura / exportaciones** para validar la existencia de códigos, porque el catálogo de la API es incompleto. Nada de escribir.

## 9. Qué cambia en el código (para aplicar después, con la credencial a mano)
1. **Cliente de solo lectura nuevo** en `backend/app/magnus_api.py` (la parte de escritura actual, `pasar_a_azul` y `alta_articulo`, queda **no disponible** con un mensaje claro): pedir token por `grant password`, cachearlo 59 min, timeout 30 s, GET secuenciales, `Pagesize` dentro de los topes (20 / 50), lectura de `getproductsv2` como latin-1, y **verificación de que el filtro se respetó** (p. ej. que todos los pedidos devueltos tienen el `Status` pedido; si no, error en vez de datos).
2. **Configuración en `.env`** (nombres, sin valores): URL base, URL del token, `client_id`, `client_secret`, usuario y clave. El `MAGNUS_API_TOKEN` fijo de la versión anterior deja de tener sentido.
3. **Estados**: mapear los números de la tabla de Maxi a los nombres del portal, **marcando que no es oficial**, y **confirmar con Softech cuál número corresponde a «azul»** antes de usarlo en el aviso a Producción.
4. **Detección de cambios**: la API no dice cuándo cambió un estado: se mantiene la línea de base y la comparación entre corridas (ya existente).
5. **Tests con un Magnus simulado** (token, paginación, filtro ignorado, pasarse del tope, latin-1, 401). Ninguna prueba contra el Magnus real hasta que Nico tenga la credencial.
6. Registro de cada llamada (endpoint, filtros, cantidad) en la auditoría del portal.

## 10. Preguntas abiertas para Maxi / Softech (por un único canal, coordinado con Victoria)
1. ¿Existe **alguna operación** (en la API o fuera de ella) para **cambiar el estado de un pedido** o **dar de alta un artículo en el ERP**?
2. ¿Qué número de `status` es **«azul»** (o el estado que Producción ve como confirmado para fabricar)? ¿Qué significan 7, 30 y 99?
3. ¿Se puede crear un **usuario de solo lectura** para SERVPORT?
4. ¿`/getorders` en v2 devuelve **todos** los pedidos de Magnus o solo los que nacen en la tienda/Salesforce? ¿Cuál es su tope de `Pagesize`? ¿Filtra bien `Status`?
5. ¿Pueden incluir en la API los artículos **sin «mostrar en web»**, o hay otra vía de solo lectura para validar códigos?
