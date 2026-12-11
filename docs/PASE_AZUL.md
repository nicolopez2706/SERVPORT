# Pase de verde a azul con autorización humana

Verde = pedido autorizado en Magnus. Azul = pedido abierto (producción). Pasarlo impacta en Magnus, por eso **no es automático**.

## Qué hace el portal
1. Lee los pedidos en verde de Magnus (solo lectura).
2. Para cada equipo busca su carpeta en `Doc_Productos` y lee los colores de las filas de su lista de materiales (`docs/ESCANER_LISTAS_MATERIALES.md`).
3. Aplica la regla del 11/12:

| Filas de la lista | Resultado |
| --- | --- |
| Todo blanco | Se puede pasar |
| Blanco + amarillo | Se puede pasar y se propone una tarea a Abastecimiento (plazo `PASE_AZUL_PLAZO_DIAS`, por defecto 7) |
| Alguna fila naranja | **No pasa**; se avisa a Ingeniería |
| Sin carpeta / sin lista | **No pasa** |
| Lista en Google Sheets o ilegible, carpeta ambigua | **A revisar** por una persona |

4. Guarda una propuesta (pantalla **Pase a azul**) y manda un aviso a n8n (`pase_azul_pendiente`, `pase_azul_bloqueado`, `pase_azul_revisar`, `pase_azul_autorizado`, `pase_azul_rechazado`) con el detalle completo y la dirección de la pantalla.
5. Una persona de Ingeniería, Gerencia o Sistemas autoriza o rechaza. **Al autorizar se vuelve a leer Magnus y la lista**: si algo cambió desde la propuesta, no se autoriza. Todo queda en Auditoría.
6. **El portal no escribe en Magnus.** Pasarlo a azul sigue siendo manual hasta que Softech/Airsat dé acceso a su API y se decida activarlo. Cuando el pedido deja de estar en verde en Magnus, la propuesta autorizada pasa a «Aplicada».

## Para Slack
Slack con botones que ejecutan una acción necesita una dirección pública con HTTPS; el servidor de la oficina no la tiene. Por eso el mensaje de Slack lleva un **botón-enlace** que abre la pantalla del portal (hay que iniciar sesión): ahí se autoriza. El flujo de n8n recibe el evento y arma el mensaje con el detalle (pedido, cliente, equipos, filas naranja/amarillas).

## Permisos
- Ver: Abastecimiento, Ingeniería, Gerencia, Sistemas y el usuario de servicio.
- Leer Magnus y actualizar propuestas: Ingeniería, Sistemas y el usuario de servicio (n8n lo programa).
- Autorizar o rechazar: Ingeniería, Gerencia, Sistemas. **Nunca el usuario de servicio.**

## Desde el Asistente (agregado el 11/12)
- **Estado de un pedido**: en el Asistente (o con el agente *Guía*), «¿en qué estado está el pedido 12345?» muestra si hay propuesta de pase a azul, quién la autorizó y si ya se mandó el aviso a Producción. Es de **solo lectura** (`pase_azul.estado_de_pedido`).
- **Qué se tiene en cuenta**: «¿qué se tiene en cuenta para pasar un pedido a azul?» se contesta con el texto de ayuda curado (`backend/ayuda/`), con los valores reales de la configuración (plazo de Abastecimiento, estados que cuentan como azul). Siempre se elige **la última revisión** de la lista.
- **Números de Z** (por ejemplo, el porcentaje de carpetas con lista que tienen filas naranja) y **inconsistencias**: salen de `zstats.py` (ver `docs/ESCANER_LISTAS_MATERIALES.md`).
- Si el Asistente no sabe algo, ofrece **derivar a una persona** (Ingeniería, Abastecimiento, Administración, Gerencia, Sistemas, Producción) por Slack o mail: `docs/GUIA_OPERATIVA.md` §5.
