---
titulo: Cronos: pedidos de Magnus, equipos y tareas por tipo de equipo
claves: cronos, pedido de magnus, equipo, tipo de equipo, banco de baterías, transformador, equipo hospitalario, plantilla de tareas, tareas automáticas, subtareas, cronómetro, análisis, ldm, doc producción, verificación, validación, vista pedidos, leer pedidos
enlace: #/cr-grupos
---
Cuando entra un pedido confirmado (verde) en Magnus, **Cronos lo lee (solo lectura) y arma solo** el proyecto, los equipos y sus tareas, para cronometrar el tiempo de cada una:

**Pedido de Magnus → Proyecto → Equipo (según su tipo) → Tareas de la plantilla → Subtareas** (a cualquier nivel, todas con cronómetro).

**Tipos de equipo y su plantilla de tareas** (son las de la planilla PSEG04-R05 de Ingeniería de Producto):
- **Equipos**: 1 ANALISIS · 2 LDM · 3 DOC PRODUCCION (3.1 ELECTRICO, 3.2 TOPOGRAFICO, 3.2.1 MECANICO, 3.3 SOFTWARE) · 4 DOC PRODUCTOS (4.1 ETIQUETAS, 4.2 MANUAL, 4.3 PEM PDE, 4.4 SERIGRAFIA) · 5 VERIFICACION · 6 VALIDACION.
- **Bancos** (de baterías): igual que Equipos pero sin 3.1 ELECTRICO ni 3.3 SOFTWARE.
- **Transformadores**: 1 ANALISIS · 2 CALCULO · 3 HDR (3.1 ELECTRICO, 3.2 MECANICO, 3.3 LDM) · 4 DOC PRODUCTOS · 5 VERIFICACION · 6 VALIDACION.
- **Estándar**: solo 1 ANALISIS (nunca se elige solo).

**Cómo se decide el tipo:** por la *Línea* del artículo o por el prefijo del código (BB → banco; TAT, TAM, TMM, TMS → transformador); si solo se conoce la familia del comprobante queda **sugerido** hasta que una persona lo acepta o lo cambia. El tipo se puede cambiar mientras el equipo no tenga tiempo cargado; «Descartar» oculta un renglón que no es equipo (por ejemplo servicios o repuestos).

**Qué pedidos entran:** estado confirmado y ciertos comprobantes (los de servicio postventa y pedido interno quedan afuera); se ignoran renglones de servicio técnico, envíos, celdas y repuestos. La lectura se puede repetir sin duplicar nada.

**De dónde salen los pedidos hoy:** de la «Vista Pedidos» (archivo de Excel) o de una consulta SQL de solo lectura a Magnus; la idea es conectarlo después a la **API de Magnus** para que los pedidos ingresen solos. Se leen con el botón «Leer pedidos ahora», automáticamente cada tanto o desde n8n.

Los datos de tiempos de Cronos **no** se comparten con los agentes ni con Lexa: ella puede explicar **cómo funciona** Cronos, no decir cuánto trabajó cada persona.
