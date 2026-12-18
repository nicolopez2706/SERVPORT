---
titulo: Aviso a Producción de los pedidos que pasan a azul
claves: producción, produccion, aviso, mail, correo, slack, azul, línea de base, modo prueba, n8n
enlace: #/produccion
---
Cuando un pedido pasa a **azul en Magnus**, n8n le manda un **mail a Producción** y lo avisa por **Slack**. El portal decide qué falta avisar; n8n solo manda.

- **Línea de base**: la primera vez, una persona marca los pedidos que *ya* están en azul como «ya conocidos», para que Producción no los reciba como nuevos.
- **Modo prueba** (el de arranque): el mail va solo a la dirección de prueba y no se marca nada como enviado. Modo actual: **{{modo_produccion}}**. Para avisar de verdad se pasa a modo real y se carga el destinatario.
- **Una sola vez**: un pedido avisado no vuelve a salir (salvo que una persona use «Volver a avisar»). Si el mail falla, no se marca y se reintenta en la próxima corrida.
- Cada mail lleva como máximo {{max_por_envio}} pedidos; el resto sale en el siguiente.
- Estado(s) de Magnus que se toman como azul: **{{estados_azul}}**. Si el nombre real es otro, se corrige en `MAGNUS_ESTADOS_AZUL` (la pantalla *Aviso a Producción* lista los estados que ve el portal).
