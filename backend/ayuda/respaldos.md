---
titulo: Dónde se guardan los respaldos
claves: respaldo, respaldos, backup, copia de seguridad, dónde se guarda, donde se guarda, carpeta de respaldos, restaurar, volver atrás, revertir
enlace: #/pedidos
---
Hay **tres tipos de respaldo**, y cada uno vive en un lugar distinto:

- **Respaldo de cada pedido de cambio de código.** Antes de tocar una planilla, el portal guarda una copia de cada archivo en la carpeta de datos del portal, en `respaldos\pedido_<número del pedido>` (por ejemplo `respaldos\pedido_12`). De ahí sale el **revertir** de la pantalla *Pedidos* (Gerencia y Sistemas). Si un pedido falla a mitad de camino, el aviso del pedido dice en qué carpeta quedaron las copias.
- **Respaldo al arreglar accesos directos.** Se guarda en `respaldos\accesos_<fecha y hora>`, en la misma carpeta de datos.
- **Respaldo general del portal** (base de datos, claves y configuración de n8n). Lo hace una tarea programada todos los días a las 02:00 y también se puede hacer a mano con `respaldo.py`. Va a una carpeta de destino que elige Sistemas, preferentemente en otro disco o en la red, porque contiene claves y tiene que tener acceso restringido. Restaurarlo lo hace Sistemas, con el portal apagado.

La **carpeta de datos** es la que figura en el archivo de configuración del portal (`DATA_DIR`); no es la carpeta compartida de documentación, que el portal solo lee. Quien necesite la ruta exacta en esta instalación la tiene Sistemas.
