---
titulo: Cronos para Administración: grupos y tareas del mes (borrador)
claves: tareas de administración, grupos de administración, catálogo de tareas, cargar tareas del mes, cargar_tareas_administracion, impuestos, tesorería, contabilidad, facturación y cobranzas, comercio exterior, relevamiento, borrador, calendario anual, polivalencia
enlace: #/cr-tablero
---
Para Administración se hizo un **relevamiento de sus tareas reales** (a partir de la carpeta de Administración de Z:, en solo lectura) y con él un **catálogo borrador** de 8 grupos de trabajo con sus tareas mensuales: impuestos, sueldos y cargas sociales, RRHH, contabilidad e informes, tesorería y finanzas, facturación y cobranzas, comercio exterior, y gestión documental, viajes y recepción. Se carga con el script `backend\cargar_tareas_administracion.py` (primero `--simular`, que muestra qué haría sin guardar; se puede repetir sin duplicar).

**Estado:** es un **borrador**: falta que Gerencia valide grupos, líderes, responsables y días de vencimiento. Las referencias del tipo «2.ª semana» se tradujeron a un día fijo (propuesta a confirmar). El script suma como miembros solo a quienes ya tienen usuario y deja sin responsable las tareas de quien no lo tiene; no crea usuarios ni claves.

**Quién entra a un grupo de Administración:** personas con rol Administración, más Gerencia y Sistemas. Gente de Abastecimiento o Ingeniería no (queda fuera), por eso algunas tareas de Comercio exterior que mezclan áreas no se pueden coordinar ahí hoy.

**Lo que Cronos no cubre todavía para Administración:** frecuencias que no son «todos los meses» (se cargan como eventual el mes que toca), vencimientos por regla, varios responsables por tarea y dependencias entre tareas.

Lexa explica **cómo se hace** cada tarea de Administración si hay un instructivo cargado, pero no ve importes, sueldos, cuentas ni datos de Cronos.
