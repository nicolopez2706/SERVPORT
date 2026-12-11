---
titulo: Pase de verde a azul: qué se tiene en cuenta
claves: pase a azul, verde, azul, producción, autorizar, naranja, amarillo, blanco, bloquea, pasa, pedido, lista de materiales
enlace: #/pase-azul
---
**Qué es.** Verde = pedido autorizado en Magnus. Azul = pedido abierto, o sea que pasa a producción. El pase **se hace en Magnus**; el portal propone y una persona autoriza, pero **no escribe en Magnus** (se activaría recién cuando Softech dé acceso a la API y se habilite).

**Qué se revisa.** Para cada equipo del pedido (se ignoran servicios, repuestos y similares) el portal busca su carpeta en Doc_Productos, toma la **última revisión** de la lista de materiales y cuenta los colores de las filas:

| Filas de la lista | Resultado |
|---|---|
| Todo blanco | Se puede pasar |
| Blanco + amarillo | Se puede pasar y se propone una tarea a Abastecimiento (plazo: {{plazo_dias}} días) |
| Alguna fila naranja | **No pasa**; es trabajo de Ingeniería |
| Sin carpeta o sin lista | **No pasa** |
| Lista en Google Sheets sin poder leerse, ilegible o carpeta ambigua | **A revisar** por una persona |

Si el pedido tiene varios equipos, vale el peor resultado de todos.

**Quién decide.** Ingeniería, Gerencia o Sistemas autorizan o rechazan en la pantalla *Pase a azul*. Al autorizar se **vuelve a leer** Magnus y la lista: si algo cambió desde la propuesta, no se autoriza. Todo queda en Auditoría. El usuario de automatización nunca autoriza.

**Después.** Cuando el pedido pasa a azul en Magnus, el portal lo detecta y n8n avisa a Producción por mail y Slack (ver el tema «aviso a producción»).
