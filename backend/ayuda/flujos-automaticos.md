---
titulo: Automatizaciones y flujos de n8n que hay (o se planean) en SERVPORT
claves: automatizaciones, flujos, n8n, filtro z, auditoría semanal, obsoletos, depuración, codificación automática, código f, salesforce, corrector masivo, aviso a producción, pase a azul automático, api de magnus
enlace: #/agentes
---
**Funcionando (con aprobación humana donde corresponde):**
- **Lexa y sus agentes** (corrector de listas, cargador de altas, codificador, escáner de Doc_Productos, guía, analista de Z): leen y proponen; una persona aprueba.
- **Pase de verde a azul:** el portal propone según los colores de la lista de materiales; autoriza una persona.
- **Aviso a Producción** de los pedidos que pasan a azul (mail y Slack, una sola vez por pedido).
- **Números de las carpetas de Z** (filas naranja y amarillas, carpetas sin lista, inconsistencias).
- **Depuración de obsoletos:** detecta revisiones viejas y propone moverlas a OBSOLETO conservando la estructura de carpetas; la limpieza la ejecuta una persona (Ingeniería o Sistemas). No se borra información histórica.

**Ideas definidas pero NO implementadas todavía (no decir que existen):**
- **Control semanal del «Filtro Z»:** un informe automático con los ítems amarillos (para controlar los plazos de Abastecimiento) y los naranjos (prioridad de Ingeniería).
- **Codificación automática desde Comercial:** cuando Comercial gana una oportunidad con un código temporal («F») en Salesforce, un agente lee la descripción técnica, usa los instructivos y sugiere el código definitivo; hoy no hay conexión con Salesforce y el alta en Magnus es manual.
- **Conexión por API con Magnus:** hoy el portal lee por archivo o por consulta SQL de solo lectura; la API de Softech está pendiente y cualquier escritura necesitará aprobación humana.
- **Listas de costos y de precios** y **flujo documental PDM** (ver esos temas).
