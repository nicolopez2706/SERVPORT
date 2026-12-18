---
titulo: API de Magnus (guía de Bpup): qué se puede leer y qué no
claves: api de magnus, api, glowix, softech, bpup, token, getorders, getproducts, oauth, endpoints, solo lectura, salesforce, v1, v2, escribir en magnus, pase a azul por api, alta de artículos por api
enlace: #/magnus
---
Resumen de la guía de la API de Magnus entregada por Bpup (14/12/2026). **Lo medido es de agosto a octubre de 2026; puede haber cambiado.**

- Es la API de **Glowix** (la tienda de Softech) en `tienda.servelec.com.ar`. Se usa **solo la v2** (la v1 sin token se da de baja el 01/01/2027). **No hay entorno de prueba**: Salesforce (dev, UAT y producción) escribe en el mismo Magnus productivo.
- **Acceso:** OAuth2 (usuario y clave de integración); el token dura 1 hora y no se renueva: se pide otro. Las credenciales las entregan Victoria o Softech y **solo viven en el `.env` del portal o en n8n**; nunca en documentos, prompts ni chat.
- **Se puede leer (GET):** catálogo y precios por lista (tope 20 por página), clientes, cuenta corriente de un cliente (desde el 16/06/2026, sin saldo), **pedidos con sus líneas** y parámetros del ERP (cotización del dólar).
- **Escribe solo tres cosas, todas reales y sin forma de probar:** crear un pedido, crear un cliente y crear un producto (este último solo en Glowix, no llega al ERP). **No hay operación documentada para pasar un pedido de verde a azul ni para dar de alta un artículo en el ERP**: ambas cosas **se hacen a mano en Magnus** y los agentes solo proponen.
- **Trampas medidas:** un filtro mal escrito se ignora en silencio y devuelve todo; pasarse del tope de página devuelve lista vacía; los nombres vienen en latin-1 aunque diga utf-8; el catálogo de la API es **incompleto** (1.317 productos contra 2.368 del ERP: un código que existe en Magnus puede figurar como inexistente en la API).
- **Estados de pedido** (lectura de Maxi, no hay tabla oficial): 1 recibido sin enviar al ERP · 2 confirmado sin ingresar · 3 ingresado · 4 en proceso · 10 en preparación · 5 facturado · 6 cancelado.
- **Decisión pendiente (Nico, Victoria y Maxi):** leer pedidos y estados por API (solo GET) y mantener la lectura por SQL de solo lectura o exportaciones para validar códigos. **Hoy SERVPORT no usa la API**: lee Magnus por la Vista Pedidos (archivo o SQL de solo lectura).
