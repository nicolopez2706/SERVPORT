---
titulo: SERVELEC: qué es, qué fabrica y con qué sistemas trabaja
claves: servelec, empresa, qué hace, quienes somos, productos, catálogo, proyectos especiales, garantía, soporte, sistemas, magnus, salesforce, n8n, slack, servport, doc_productos, familias de productos
enlace: #/inicio
---
**SERVELEC** es una empresa industrial de Córdoba (Argentina) que diseña y fabrica equipos de energía y electrónica de potencia: cargadores de baterías (RC, RD, SET), bancos de baterías, inversores, sistemas de energía de reserva (SER), equipos hospitalarios, transformadores y sus componentes (núcleos, prensayugos, choques, módulos rectificadores y de diodos), entre otros.

**Dos tipos de producto:** de **catálogo** (diseños estándar que se repiten) y **proyectos especiales** (equipos a medida de un cliente). En Doc_Productos las carpetas de cada uno se distinguen (`Productos_Catalogo` y `Productos_Especiales`).

**Postventa (según lo contado en reuniones internas, a confirmar con Gerencia):** 24 meses de garantía y soporte y repuestos por unos 10 años. Por eso la documentación vieja **no se borra**: las versiones obsoletas se guardan aparte.

**Sistemas con los que trabaja la empresa**
- **Magnus**: sistema de gestión (ERP) de Softech; el servidor lo administra Airsat. Es la **fuente de verdad de los códigos de artículo**, costos, stock y pedidos. SERVPORT solo lo lee.
- **Doc_Productos (unidad Z:)**: la documentación técnica de cada producto (lista de materiales, planos, manuales). Un producto = una carpeta con su código.
- **Salesforce**: el CRM de Comercial (cotizaciones y clientes). Todavía no está conectado con SERVPORT.
- **SERVPORT**: el portal interno (este). Tiene dos módulos: *Códigos y documentación* y *Cronos · tiempos y tareas*. Incluye a Lexa, la asistente.
- **n8n**: la herramienta de automatizaciones y agentes de IA que corre detrás de Lexa y de los avisos.
- **Slack y correo**: por donde llegan los avisos y las consultas derivadas.

**Lo que SERVPORT NO hace hoy:** no escribe en Magnus (los pases a azul y las altas de artículos las hace una persona), no maneja cotizaciones ni precios, no ve datos de Administración (sueldos, importes, cuentas) y no está conectado con Salesforce.
