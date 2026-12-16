---
titulo: Flujo documental de Ingeniería (revisión, aprobación y cambios)
claves: pdm, plm, flujo documental, release, aprobación, revisión técnica, technical review, solicitud de cambio, sr, cr, retrabajo, change request, check out, vault, congelar, publicar a producción, documentos de ingeniería
enlace: #/revisiones
---
**Objetivo (definido en reuniones con Ingeniería):** unir la gestión de **tareas y pedidos** con la gestión **documental** (PDM/PLM) y dejar de depender de la planilla manual de solicitudes de cambio (SR/CR). Es un **diseño en discusión: SERVPORT todavía no lo implementa completo**.

**Ciclo de un documento (modelos 3D, planos, esquemas, listas de materiales, software, manuales):**
1. El responsable termina la tarea y la **envía a revisión**; el sistema **congela** las versiones enviadas.
2. **Revisión técnica** (la hace un revisor designado, por ejemplo Luca): si **acepta**, pasa a aprobación de *release*; si **rechaza**, vuelve a edición con comentarios.
3. **Aprobación de release:** se emite una **revisión formal** y se **publican a Producción** los planos y la lista de materiales aprobados, con aviso automático (Slack o mail). Si hay observaciones, vuelve al autor.
4. **Solicitud de cambio** (SR/CR, ante un pedido de Comercial, Compras o Producción): Ingeniería analiza la factibilidad; si se aprueba, se abre una **nueva revisión de trabajo** que vuelve al ciclo.

**Retrabajo:** una corrección posterior a la entrega genera una **tarea paralela**; así las horas del *primer release* quedan separadas de las de retrabajo y se mide qué proporción es desarrollo y cuál corrección.

**Revisión vs. versión:** una **revisión** es una iteración del mismo documento o producto (A, B, …); una **versión** es algo sustancialmente distinto (un producto hermano o variante). El ideal es que la letra de revisión suba sola según el hito, sin renombrar a mano.

**Lo que SERVPORT ya hace hoy:** elegir siempre la última revisión, detectar versiones fuera de OBSOLETO, proponer la limpieza de obsoletos (la ejecuta una persona) y registrar propuestas con aprobación humana. **No hace todavía:** congelar documentos, circuito de aprobación de releases ni notificaciones de revisión técnica.
