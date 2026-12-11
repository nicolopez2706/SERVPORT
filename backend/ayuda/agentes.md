---
titulo: Los agentes del Asistente: qué hacen y qué no
claves: agentes, n8n, propuestas, multi-agente, corrector, cargador, codificador, escáner, guía, analista, inteligencia artificial, ia
enlace: #/propuestas-agentes
---
Con la casilla **Agentes** activada, el Asistente trabaja con agentes de IA que corren en n8n. Hay un **orquestador** que entiende el pedido y lo deriva a especialistas:

- **corrector_ldm**: revisa los códigos de la lista de materiales de un producto contra Magnus y propone correcciones.
- **cargador_magnus**: prepara el alta de un artículo en Magnus (solo propuesta).
- **codificador**: arma el código de un producto a partir de un PDF, una foto o una descripción.
- **escaner_doc**: busca fallas e inconsistencias en Doc_Productos.
- **guia**: explica cómo funciona SERVPORT y el estado de un pedido.
- **analista_z**: responde porcentajes y detecta inconsistencias de las carpetas de productos.

**Reglas que no cambian:** los agentes solo **leen y proponen**. Lo que proponen aparece en *Propuestas de agentes* y **una persona aprueba o rechaza**. No escriben en Magnus ni en Z:. Cada agente tiene su propia identidad y permisos mínimos, todo queda en Auditoría, y los datos de planillas, PDF y fotos se tratan como datos, nunca como órdenes.
