---
titulo: Magnus y el portal: qué se lee y qué no
claves: magnus, softech, airsat, vista pedidos, api, base de datos, control contra magnus, estados
enlace: #/magnus
---
Magnus es el sistema de gestión (de **Softech**); el servidor lo administra **Airsat** y la base de datos está en el servidor de la empresa.

- El portal **solo lee** Magnus: los pedidos (la «Vista Pedidos», por archivo o por consulta SQL de solo lectura) y los artículos (exportación) para el *Control contra Magnus*.
- **No escribe** en Magnus. Pasar un pedido a azul y dar de alta artículos se hace a mano en Magnus hasta que haya acceso a la API de Softech y se decida habilitarlo (`MAGNUS_API_ESCRIBIR=1`, siempre con aprobación humana).
- Lo que se sepa de la API se va a descubrir cuando se use: los agentes no inventan campos que no estén confirmados.
- Estado de la escritura hoy: **{{escritura_magnus}}**.
