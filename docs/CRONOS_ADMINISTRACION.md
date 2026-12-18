# Cronos para Administración: análisis de Z: y catálogo de tareas fijas por mes (10/12/2026)

> **Documento de trabajo, no código.** Es el relevamiento de las tareas de Administración que se armó en otro chat y se unió acá para instalar todo junto en SERVELECFIN01. **No carga nada en el portal**: ni grupos, ni tareas, ni personas. La carga se hace a mano en «Tareas del mes» cuando se cierren los puntos abiertos (sección 10).

## 0. Lo que el portal ya hace hoy (validado en el código, rama `cronos/magnus-reloj-administracion`, 10/12)

El análisis de abajo dejó varios puntos como **A VALIDAR en el código**. Se revisó `cronos.py`, `cronos_fijas.py`, `permissions.py` y la pantalla; esto es lo que hay:

| Punto | Qué pasa hoy en el portal |
|---|---|
| Tareas del mes | Solo existen en grupos de **Administración**. Cada grupo tiene un proyecto por mes («Diciembre 2026») que el portal arma solo el primer día que alguien entra en el mes, con una copia de cada tarea mensual. Lo que no se completó queda en su mes y el mes siguiente arranca limpio. |
| Tipos al crear una tarea | «Solo este mes», «Este mes y todos los siguientes» o «Todos los meses, a partir del próximo». **No hay** «solo algunos meses» (trimestral, semestral, anual) ni quincenal ni semanal. |
| Elegir responsable | **Sí.** Al crear o editar una tarea fija se elige el responsable, que tiene que ser miembro del grupo. Una tarea sin responsable la toma quien la inicia. |
| Enviarse tareas entre sí (derivar) | **Sí, y funciona en las tareas del mes** (es la misma función que en cualquier tarea). Botón «Derivar» (o «Asignar o tomar» si no tiene responsable) en la ficha de la tarea. Pueden derivar: el responsable, un líder del grupo, Gerencia y Sistemas; una tarea sin responsable la puede tomar cualquier miembro. Solo se deriva a **miembros del mismo grupo**. |
| ¿El destinatario tiene que aceptar? | **No:** la tarea pasa de inmediato. Si quien la tenía la estaba cronometrando, se le pausa. |
| ¿Qué pasa con el tiempo ya cronometrado? | Queda con **quien lo registró** (los registros son por persona). Cada derivación queda en el historial (de, para, por, fecha, nota) y en la auditoría; a la persona que recibe le aparece en «Te derivaron». |
| Varios involucrados | **No.** Hay un solo responsable por tarea. Se resuelve con una tarea por persona o derivando; «responsable + colaboradores» sería un cambio de modelo. |
| Día de vencimiento | Un **día fijo del mes (1 a 31)**; si el mes es más corto, el último día. **No** acepta «día hábil», «semana N» ni «cuando llegan los resúmenes»: hay que traducirlas a un día. Propuesta a confirmar: 1.ª semana → 7, 2.ª semana → 14, 3.ª semana → 21. |
| Dependencias entre tareas | No existen: hoy el orden es conocimiento de las personas. |
| Quién entra a un grupo de Administración | Gente con rol **Administración**, más **Gerencia** y **Sistemas** (Priscila puede ser miembro). Gente de **Abastecimiento o Ingeniería no**: queda fuera de los grupos de Administración. Por eso Comex mezclado con Abastecimiento (Gabriela Testoni, Moisés Trillo) no se puede coordinar dentro de un mismo grupo. |
| Líderes | Solo Gerencia o Sistemas nombran líderes. |
| Cronómetro | Es **por persona**: una sola tarea corriendo a la vez, la nueva pausa la anterior. Funciona igual con el reloj de escritorio (ver `CRONOS.md`). |

**Lo que falta para cubrir este catálogo sin parches:** frecuencias que no son «todos los meses» (se pueden cargar como «eventual» el mes que toca), vencimientos por regla, varios involucrados y dependencias. Nada de eso es necesario para arrancar: se puede cargar lo mensual y decidir después qué cambiar con datos de tiempo reales.

**Cómo se instala junto con Cronos de Ingeniería:** no hay nada extra que instalar. Los grupos de Administración y los de Ingeniería comparten las mismas tablas; el código de Magnus, el reloj y las tareas del mes viajan en la misma rama. Cada persona ve solo los grupos de su área. Los usuarios de Administración ya existentes entran a Cronos y no al módulo de códigos.

---

**Estado:** análisis de relevamiento. Solo lectura: no se editó, movió ni borró nada en Z:. Se trabajó sobre copias. Lo que no está confirmado figura como **A VALIDAR**.

**Correcciones de Nico (10/12, 12:23), ya aplicadas en este documento:** (1) Fabrizio ya no está en Administración y Nico López absorbió muchas de sus tareas; (2) ROPYCE se ignora; (3) UOM lo hace Julieta; (4) Nico López hace facturación y el seguimiento de esas tareas, incluidos el cruce de compras y el punteo. En las tablas, «Nicolás» a secas es Nicolás Rossi y «Nicolás López» es Nico. Donde figura «(ex Fabrizio)», la tarea pasó a Nico según lo que indicó, pero **falta confirmar cuáles de las tareas de Fabrizio absorbió y cuáles quedaron con otras personas** (queda «a confirmar»).

**Segunda ronda (10/12, 12:26):** (5) El equipo de Administración son solo seis personas: Julia Luna (Nico la nombró «Julieta Luna»; asumo que es la misma), Nicolás Rossi, Adriana Ortíz, Priscila Delfino, Diana Lépori y Nico López. (6) **Requisito a mantener:** en los grupos de Administración se pueden **elegir responsables** y las personas pueden **enviarse tareas entre sí** (derivar o reasignar). Ver sección 7.

## 1. Resumen

- **Ya existe casi todo el material** para cargar las «Tareas del mes» de Administración. Lo más valioso está en `Z:\Administracion`: el **CALENDARIO SERVELEC.xls** (hoja 2026, «Tareas mensuales indispensables», 37 filas (35 tareas distintas) con responsable, procedimiento rápido y tilde mensual), las **planillas diarias de tareas** de Fabrizio, Nicolás y Julia, y la **matriz de polivalencia de Administración** (109 tareas con responsable).
- Las **descripciones de puestos** (`FP 08 RECURSOS HUMANOS\DESCRIPCIONES DE PUESTOS\ADMINISTRACION`) dicen **qué** hace cada puesto pero **casi no traen fechas ni frecuencias**. Sirven para el reparto de responsabilidades, no para el calendario. El calendario sale del CALENDARIO SERVELEC, de la planilla de Fabrizio y del calendario de impuestos de Nicolás.
- **En lo que leí, no hay registro de tiempos por tarea.** Las planillas son listas de «qué hago cada día», sin horas. Cronos va a generar el primer dato real de tiempo por tarea.
- **Concentración:** de las 109 tareas de la matriz, **48 (44 %) tienen como responsable a una sola persona** (Nicolás Rossi). Cronos lo va a hacer visible.
- Propuesta: **8 grupos de trabajo** (sección 4) y un **catálogo de ~85 filas** con responsable y momento del mes (sección 5), más un **calendario anual** de vencimientos (sección 6).
- Hay **5 cosas que el modelo actual de «Tareas del mes» probablemente no cubre** (sección 7): frecuencias que no son mensuales, varios involucrados por tarea, tareas que cruzan áreas, vencimientos por «semana N» o «día hábil N» y dependencias entre tareas.

## 2. Qué se leyó y para qué sirve

| Fuente (en Z:) | Qué tiene | Uso para Cronos |
|---|---|---|
| `Administracion\CALENDARIO SERVELEC.xls` (hoja 2026) | 37 filas mensuales (35 tareas distintas) con **responsable (rol)**, **procedimiento rápido** y estado Ene–Nov 2026. Fila de hitos con vencimientos (programa de seguridad, MiPyME, calificaciones bancarias, SIIC) | **Fuente principal del catálogo** |
| `Administracion\CALENDARIO SERVELEC.xls` (hoja 2025) | Versión 2022–2025 del mismo calendario, con más tareas históricas (VEPs autónomos, inmobiliarios, automotor, comisiones por vendedor) | Completar tareas que se dejaron de listar |
| `Administracion\planilla diaria de tareas FABRI.xlsx` | Hoja **TAREAS** con «¿Cuándo?» de cada tarea (1.º del mes, 2.ª semana, jueves, martes y viernes, diaria…); checklist mes a mes 2026; lista de provincias para auditoría de retenciones | **Frecuencias** |
| `Administracion\planilla diaria de tareas NICO.xlsx` | Agenda diaria de marzo 2026 y **calendario de impuestos y contabilidad 2026** (vencimientos anuales) | Cierre mensual y calendario anual |
| `Administracion\Planilla diaria de tareas JULI.xlsx` | Agenda de noviembre 2026 (sueldos, conciliaciones por banco, vacaciones, RRHH) | Tareas de RRHH y conciliaciones |
| `Administracion\planilla diaria de tareas ADRI.xlsx` | Agenda 2025–2026 y hoja de Expedición (casi vacía) | Poco aporte |
| `Administracion\PAGOS MENSUALES.xlsx` | Tabla de pagos mensuales de impuestos y servicios (municipalidad, rentas, EPEC, agua, obra social…) con forma de pago por mes | Una tarea mensual «abonar impuestos y servicios» |
| `Administracion\Plan de Administracion 2025.xls` | Mapa de 12 áreas de Administración con cronograma 2025 | Base para los **grupos** |
| `Administracion\procedim administracion.xls` | Circuito de 6 pasos de intervención de Administración en el proceso productivo y 3 procedimientos pendientes (RRHH, liquidación de impuestos, informes) | Contexto; confirma qué falta documentar |
| `Administracion\Z EXTENSION ADMINISTRACION\TAREAS ACTUALES NICOLAS.docx` | Tareas de Nicolás agrupadas: laboral operativo/estratégico, impuestos, contabilidad, documentación, finanzas, facturación, informes, Chile, otros; marca cuáles están por delegarse | Agrupación y delegación |
| `...\NOTAS reunion administracion.docx` (2024), `Objetivos Administracion 2024.docx`, `avances area de administracion 2025.docx` | Objetivos por sector, indicadores, mejoras (plazo de cobro/pago, errores de facturación) | Qué medir con los tiempos |
| `Calidad\...\DESCRIPCIONES DE PUESTOS\ADMINISTRACION` (BASES y EN ACTUALIZACIÓN) | 9 puestos (Gerente, Coordinador, Liquidación/Impuestos/Contabilidad, Auxiliar y RRHH, Auxiliar, Recepcionista/Facturación/Expedición, Compras y Comex, Pañol, Suministro) | Reparto de responsabilidades |
| `...\MATRICES DE POLIVALENCIA` (Administración y Abastecimiento) | Tarea × persona, con nivel 0–4, responsable y nivel de riesgo | Responsable por tarea y riesgos |
| `Administracion\RRHH\CALENDARIO RRHH 2026.jpg` | Calendario de hitos de RRHH mes a mes | Calendario anual de RRHH |

**No se abrió a propósito:** `CLAVES.xlsx`, `CLAVES - TARJETAS.xlsx` y `CLAVES.docx` (contienen credenciales). Tampoco se copió ningún importe, número de cuenta, CBU ni número de cliente de las planillas.

**Se listó pero no se leyó** (podría sumar el «procedimiento rápido» de cada tarea): `Administracion\INSTRUCTIVOS` (~30 carpetas), `Administracion\IMPUESTOS` (17 carpetas, incluye VENCIMIENTOS con un solo PDF de junio 2024), `Informes de Gestión\INDICADORES ADMINISTRACION` (Tablero de Indicadores de Gestión.xlsx), los PDF «vigentes» de descripciones (son copia de BASES) y la carpeta OBSOLETO.

## 3. Equipo y roles (según la matriz de polivalencia)

| Persona | Rol en el calendario | Tareas como responsable (de 109) | Qué concentra |
|---|---|---|---|
| Nicolás Rossi | «Resp. de Imp. & Contab.» | 48 | Impuestos, sueldos y cargas, contabilidad, informes, calificaciones bancarias, Chile |
| Julia Luna | «Resp. RRHH» | 26 (+1 compartida) | RRHH, legajos, capacitaciones, tarjetas, alquileres, informes de cuentas a cobrar/pagar |
| Adriana Ortíz | «Recep. & Fact-Exped» | 15 | Facturación, expedición, expo, viajes, caja chica, visitantes, carga de facturas de compras |
| Nicolás López (Nico) | Absorbió tareas de «Auxiliar Administ.» | — (no figura en la matriz) | Facturación, seguimiento, cruce de compras, punteo y parte de lo que hacía Fabrizio |
| Fabrizio Chialvo | «Auxiliar Administ.» (**ya no está en Administración**) | 12 (matriz desactualizada) | Conciliaciones, punteo, retenciones, monotributos, promoción industrial, combustibles: pasaron en gran parte a Nico |
| Priscila Delfino | Gerencia | 5 | Importaciones, inversiones, informes de finanzas, reintegros |
| Diana Lépori | Pagos | 2 | Pago a proveedores y carga de cobranzas |

El vínculo rol → persona sale de comparar el calendario con la matriz y la planilla de Fabrizio; **la matriz es anterior a la salida de Fabrizio y no incluye a Nico**, así que hay que actualizarla. UOM lo hace Julia Luna (coincide con la matriz). Integrantes de Administración hoy, según Nico: Julia Luna, Nicolás Rossi, Adriana Ortíz, Priscila Delfino, Diana Lépori y Nico López.

## 4. Grupos de trabajo propuestos

Salen del *Plan de Administración 2025* (12 áreas), de las agrupaciones de «Tareas actuales de Nicolás» y de los responsables reales de la matriz. Son todos grupos de **Administración**.

| # | Grupo | Líder natural | Involucrados | Tareas (matriz) |
|---|---|---|---|---|
| 1 | **Impuestos** | Nicolás Rossi | Nicolás López, Adriana | ~24 |
| 2 | **Sueldos y cargas sociales** | Nicolás Rossi | Julia | ~10 |
| 3 | **RRHH** | Julia Luna | Nicolás (legajo impositivo, recibos) | ~21 |
| 4 | **Contabilidad e informes** | Nicolás Rossi | Nicolás López, Julia | ~16 |
| 5 | **Tesorería y finanzas** | A definir (Priscila o Nicolás López) | Diana, Nicolás López, Julia, Adriana, Nicolás | ~11 |
| 6 | **Facturación y cobranzas** | Adriana Ortíz | Nicolás López, Julia, Diana | ~10 |
| 7 | **Comercio exterior** | Priscila Delfino | Adriana, Nicolás | ~7 |
| 8 | **Gestión documental, viajes y recepción** | Adriana Ortíz | Nicolás López | ~6 |

Notas:
- Los números salen de una clasificación por palabras clave que hice sobre la matriz; **hay tareas que se pueden mover de grupo** (por ejemplo «Carga de facturas de compras» es de Adriana pero conviene en Contabilidad).
- Podés empezar con menos grupos (por ejemplo juntar 1+2 y 4+5) y separar cuando haya datos de tiempo.
- **Abastecimiento** (compras, importación operativa, suministro, pañol) ya es un grupo de Ingeniería en el portal; en Z: tiene su propia matriz (Gabriela Testoni, Moisés Trillo, Alexis Olmos). No se incluye acá.

## 5. Catálogo de tareas mensuales (propuesta de carga)

Los responsables que dicen «(ex Fabrizio)» son tareas de Fabrizio que pasaron a Nico; los demás vienen de las fuentes. Etiquetas de fuente: **CAL** = CALENDARIO SERVELEC 2026, **FAB** = planilla de Fabrizio, **NIC** = planilla de Nicolás, **JUL** = agenda de Julia, **MAT** = matriz, **DDP** = descripción de puesto. «Tipo»: **M** = una vez por mes, **Q** = quincenal, **S** = semanal, **D** = diaria, **A** = anual o de fin de año, **M\*** = mensual solo en algunos meses. Las S y D probablemente no deban ir como tarea mensual (ver sección 7).

### 5.1 Impuestos

| Tarea | Responsable | Cuándo | Tipo | Fuente |
|---|---|---|---|---|
| Cruce de ventas ARCA vs Magnus | Nicolás | Mensual (sin día fijo) | M | CAL |
| Cruce de compras ARCA vs Magnus | Nicolás López | 2.ª semana | M | CAL, FAB |
| Punteo de compras (controlar impuestos) | Nicolás López | 2.ª semana | M | CAL, FAB |
| Cierre del libro IVA compras | Nicolás | Mensual | M | CAL |
| Libro IVA + DJ IVA (ARCA) | Nicolás | Mensual (vence según terminación de CUIT) | M | CAL |
| DJ agente de retención y percepción Misiones | Nicolás | Hasta el día 10 | M | CAL |
| SICORE 2.ª quincena (cerrar DJ del mes anterior con retenciones a proveedores y socios-gerentes) | Nicolás | Mensual | Q | CAL |
| SICORE 1.ª quincena (pago a cuenta con retenciones practicadas) | Nicolás | Mensual | Q | CAL |
| SIJP 2.ª y 1.ª quincena | Nicolás | Mensual | Q | CAL |
| Comercio e Industria (DJ en Municipalidad) | Nicolás | Mensual | M | CAL |
| CM03 SIFERE (convenio multilateral) | Nicolás | Mensual | M | CAL |
| Liquidación y devengamiento de IIBB | Nicolás | Mensual | M | MAT, NIC |
| Legajo impositivo (actualizar certificados y subir a la web) | Nicolás | Mensual | M | CAL |
| Control de retenciones | Nicolás López (ex Fabrizio) | Todos los jueves | S | FAB |
| Carga de retenciones recibidas por mail | Nicolás López (ex Fabrizio) | Todos los días | D | FAB |
| Auditoría interna de percepciones y retenciones por provincia (Bs. As., CABA, Córdoba, Neuquén, Corrientes, Santa Fe) | Nicolás López (ex Fabrizio) | Sin frecuencia en la planilla | — | FAB |
| Monotributos (cuota) | Nicolás López (ex Fabrizio) | Día 20 | M | CAL, FAB |
| Promoción industrial (subir info para subsidio de electricidad y mano de obra) | Nicolás López (ex Fabrizio) | 3.ª semana | M | CAL, FAB |
| Combustibles líquidos (régimen de información en Rentas) | Nicolás López (ex Fabrizio) | 3.ª semana | M | CAL, FAB |
| Anticipos de Ganancias / Bienes Personales (socios) | Nicolás | Solo algunos meses (en 2026 desde agosto) | M* | CAL |
| Pago de impuestos y servicios de la empresa | Adriana | Día 10 | M | CAL, PAGOS MENSUALES |

### 5.2 Sueldos y cargas sociales

| Tarea | Responsable | Cuándo | Tipo | Fuente |
|---|---|---|---|---|
| GPA y armado de planilla de sueldos | Julia | Día 14 y día 30 | Q | CAL |
| Control de horas en Naaloo | Nicolás | Antes de liquidar | M | CAL |
| Liquidación 1.ª quincena (planilla + recibo + envío por Naaloo) | Nicolás | Quincenal | Q | CAL |
| Liquidación 2.ª quincena | Nicolás | Quincenal | Q | CAL |
| Autónomos (sumar a la hoja de la 2.ª quincena) | Julia | Con la 2.ª quincena | M | CAL |
| Libros de sueldos ARCA + 931 + DJ de no remunerativos | Nicolás | Mensual | M | CAL, NIC |
| Boletas UOM | Julia Luna | Mensual | M | CAL, MAT |
| Cálculo y pago de comisiones de vendedores | Nicolás | Antes del día 10 | M | CAL |
| Facturar comisiones de vendedores | Nicolás López (ex Fabrizio) | Cuando se pagan | M | FAB |
| GPA – Maxant y Sancor (cargar vales) | Nicolás López (ex Fabrizio) | 3.ª semana | M | CAL, FAB |
| Envío de recibos de sueldo | Julia / Nicolás | Con cada liquidación | Q | JUL |
| Previsiones de SAC y de despidos | Nicolás | Mensual (**A VALIDAR**) | M | MAT |
| Aguinaldo (cálculo) | Julia | Fin de año | A | JUL |

### 5.3 RRHH (mensual y eventual)

| Tarea | Responsable | Cuándo | Fuente |
|---|---|---|---|
| Presentación de libros de sueldos en la Secretaría de Trabajo de Córdoba | Julia | Mensual | CAL |
| Altas y bajas en Naaloo, ARCA y Ministerio de Trabajo | Julia | Eventual | MAT, DDP |
| Legajos del personal | Julia | Continuo | MAT, DDP |
| Coordinar vacaciones y liquidar vacaciones | Julia | Eventual; planificación en octubre | DDP, JUL, RRHH |
| Control de horarios, ausentismos y permisos | Julia | Continuo | DDP |
| Capacitaciones y plan anual | Julia | Anual + eventual | MAT, DDP |
| Regalos de cumpleaños | Julia | Mensual | JUL |

Los hitos anuales de RRHH están en la sección 6.

### 5.4 Contabilidad e informes

| Tarea | Responsable | Cuándo | Fuente |
|---|---|---|---|
| Checklist de contabilidad | Nicolás | Vence el día 10 hábil | CAL |
| Conciliaciones contables del resto de cuentas patrimoniales | Nicolás | Mensual | CAL |
| Devengamientos (sueldos y no remunerativos, comisiones, IIBB, Comercio e Industria, retenciones de ganancias de empleados) | Nicolás | Mensual | MAT, NIC |
| CMV directo e indirecto; producto en proceso, terminados y materias primas | Nicolás | Mensual | NIC |
| Informe mensual de resultados | Nicolás | Primeros días del mes (en la agenda de marzo, el día 9) | NIC, MAT |
| Control presupuestario mensual | Nicolás | Mensual | NIC, MAT |
| Notas de débito por diferencia de cambio | Nicolás | Mensual | MAT, NIC |
| Horas por área para informes de producción | Nicolás | Mensual | NIC |
| Avisos de provisión de fondos para pagos de impuestos | Nicolás | Mensual | NIC |
| Control de materiales y avance de obra | Moisés Trillo (Abastecimiento) «junto a Nicolás» (**A VALIDAR** cuál Nicolás) | Mensual | MAT Abastecimiento |

Informes periódicos a gerencia según la descripción del Gerente de Administración y Finanzas (2024): estado de resultados y situación patrimonial (mensual), flujo de fondos (semanal), presupuestos (mensual), balance de cuentas de comex (semanal), balance de la filial Chile (mensual), informes de gestión (semanal).

### 5.5 Tesorería y finanzas

| Tarea | Responsable | Cuándo | Tipo | Fuente |
|---|---|---|---|---|
| Conciliación de bancos en gestión | Nicolás López (ex Fabrizio) | 1.º del mes | M | FAB |
| Conciliación de bancos en contabilidad | Nicolás López (ex Fabrizio) | Cuando llegan los resúmenes | M | FAB, CAL |
| FIFO (conciliaciones financiero-bancarias) | Nicolás López (ex Fabrizio) | 3.ª semana | M | CAL, FAB |
| Valores girados | Nicolás López (ex Fabrizio) | Después de conciliar bancos | M | FAB |
| Impuesto a los débitos y créditos | Nicolás López (ex Fabrizio) | Cuando llegan los resúmenes | M | FAB |
| Tarjetas de crédito: cargar resúmenes en Magnus + conciliación | Julia | Mensual | M | CAL |
| Archivos de pago para bancos | Julia / Nicolás | Con cada tanda de pagos | S | MAT, NIC |
| Pago a proveedores | Diana | Según vencimientos | S | MAT |
| Conciliación de inversiones y FCI | Priscila / Nicolás López | Mensual | M | MAT |
| Caja chica | Adriana | Continuo | D | MAT |
| Actualizar tipos de cambio | Nicolás López (ex Fabrizio) | Todos los días | D | FAB |
| Calificaciones bancarias | Nicolás | Anual (agosto) | A | NIC, CAL |
| Planilla de servicios | Nicolás López (ex Fabrizio) | 3.ª semana | M | FAB |

### 5.6 Facturación y cobranzas

| Tarea | Responsable | Cuándo | Tipo | Fuente |
|---|---|---|---|---|
| Planilla de cobranzas para la empresa de cobranza | Nicolás López (ex Fabrizio) | Martes y viernes | S | FAB, DDP |
| Informe de cuentas a cobrar y a pagar | Julia | Mensual | M | MAT, JUL |
| Facturación de alquileres | Julia | Mensual | M | CAL |
| Facturación a monotributistas | Nicolás López | Mensual | M | CAL |
| Facturación y remitos; revisión de pedidos cargados por Comercial | Adriana / Nicolás López (**A VALIDAR** reparto) | Continuo | D | MAT, DDP |
| Reunión con la empresa de cobranza | Gerencia / Administración | Quincenal | Q | avances 2025 |
| Notas de crédito y débito a clientes | Julia / Nicolás | Eventual | — | JUL |

### 5.7 Comercio exterior

| Tarea | Responsable | Cuándo | Fuente |
|---|---|---|---|
| Pagos y gestión de importaciones | Priscila | Eventual | MAT |
| Gestión y documentación de exportaciones | Adriana | Por operación | MAT, DDP |
| Cobro de reintegros de exportación | Priscila | Seguimiento mensual | MAT |
| Régimen de información de operaciones internacionales | Nicolás | Según operaciones | MAT, DDP |
| Activos y pasivos externos (Com. A 6401) | Nicolás | 15/02, 15/05, 15/08, 15/11 | NIC |
| Conciliación Servelec Chile y balance de la filial | Nicolás | Mensual | MAT, DDP |
| Cuentas corrientes de comex (balance) | Priscila | Semanal | DDP |

### 5.8 Gestión documental, viajes y recepción

| Tarea | Responsable | Cuándo | Fuente |
|---|---|---|---|
| Gestión de hoteles y pasajes; control del procedimiento de viajes | Adriana | Continuo | MAT, DDP |
| Carga de facturas de gestión de viajes; viáticos y rendiciones | Nicolás López (ex Fabrizio) | Eventual | MAT, FAB |
| Gestión documental de Servicio Técnico | Adriana | Continuo | MAT |
| Seguros de caución (seguimiento de bajas) | Nicolás López (ex Fabrizio) | Eventual | MAT, DDP |
| Archivar | Nicolás López (ex Fabrizio) | 1.ª semana | FAB |
| Salesforce (reuniones, configuraciones) | Nicolás López (ex Fabrizio) | Todo el mes | FAB |
| Recepción de quejas de clientes y derivación | Adriana | Continuo | MAT |

## 6. Calendario anual (vencimientos e hitos)

Fuentes: calendario de impuestos de Nicolás (hoja *CALENDARIO 2026*), fila de hitos del CALENDARIO SERVELEC y *CALENDARIO RRHH 2026*. Los vencimientos fiscales exactos conviene confirmarlos contra el cronograma de ARCA de cada año.

| Mes | Impuestos y trámites | RRHH y otros |
|---|---|---|
| Enero | 20/01 recategorización de monotributistas; Marca País | — |
| Febrero | 15/02 activos y pasivos externos | Finalización de evaluaciones de desempeño 2025 |
| Marzo | 11/03 vencimiento del programa de seguridad | Revisión semestral de sueldos (1/2); inicio de gestiones laborales con el estudio jurídico |
| Abril | 30/04 certificado MiPyME | Encuesta de clima laboral |
| Mayo | 15/05 activos y pasivos externos; 15/05 Ganancias sociedades | Actualizar perfiles y matrices (Administración–Ingeniería); iniciar video institucional |
| Junio | 16/06 Bienes Personales; 30/06 balance; 30/06 CM05; 30/06 vencimiento EPEC; Sello de Buen Diseño | Actualizar perfiles y matrices (Comercial–Servicio Técnico) |
| Julio | 20/07 recategorización de monotributistas; 30/07 participaciones societarias | Actualizar perfiles y matrices (Equipos) |
| Agosto | 15/08 activos y pasivos externos; 31/08 calificaciones bancarias | Actualizar perfiles y matrices (Transformadores) |
| Septiembre | 12/09 programa de seguridad; 17/09 certificado de residuos peligrosos | 7/9 Día del Metalúrgico (asado pagado por la empresa); revisión semestral de sueldos (2/2) |
| Octubre | — | Evaluaciones de desempeño 2026; planificación de vacaciones |
| Noviembre | 15/11 activos y pasivos externos | Evento de fin de año; finalizar video institucional |
| Diciembre | 29/12 acuerdo con el banco Santander; 31/12 Sistema de Información Industrial de Córdoba (SIIC) | Entrega de cajas navideñas; cálculo de aguinaldos |
| Abril 2027 | 21/04/27 vencimiento del dominio servelec.com.ar | — |

## 7. Cómo encaja con «Tareas del mes» de Cronos

Según la hoja de ruta del 04/12 (no leí `cronos.py`; **A VALIDAR en el código**), «Tareas del mes» ya ofrece: grupos de Administración, tres tipos de tarea («se repite todos los meses», «eventual solo este mes», «nueva que se repite desde el mes próximo»), un responsable por tarea, día de vencimiento, cronómetro, estados y avance (X de Y, atrasadas, horas). Lo que se completa queda en su mes.

Con lo que hay en Z:, hay cinco casos que ese modelo probablemente no resuelve solo:

1. **Frecuencias que no son mensuales.** Hay tareas quincenales (liquidación, SICORE, SIJP, GPA), semanales (retenciones los jueves, cobranzas martes y viernes) y diarias (tipo de cambio, mail de retenciones), además de **trimestrales** (activos y pasivos externos), **semestrales** (monotributo, revisión de sueldos) y **anuales** (MiPyME, balance). Una tarea «todos los meses» no puede representarlas.
   *Opciones:* cargar la quincenal como dos tareas; las semanales y diarias **no** como tareas del mes sino como rutinas que se cronometran sin tilde; y las que no son todos los meses como «eventual» creada por el líder el mes que toca, o agregar una opción «meses en que se repite».
2. **Varios involucrados.** Tu idea es registrar «el tiempo e involucrados». El modelo tiene un responsable por tarea. Hay tareas compartidas (archivos de pago: Julia y Nicolás Rossi; GPA: Julia y Nico; retenciones y cruces: Nico y Nicolás Rossi). Se resuelve con una tarea por persona o con «responsable + colaboradores» (cambio de modelo).
3. **Tareas que cruzan áreas.** Cronos solo deja sumar a un grupo gente de su propia área, y Administración son solo las seis personas indicadas. Comex mezcla Administración (pagos, documentos, expo) con Abastecimiento (importación operativa, que hace Gabriela Testoni), y «Control de materiales y avance de obra» (mensual) la hace Moisés Trillo «junto a Nicolás» (**A VALIDAR** cuál). Esas partes de Abastecimiento quedan fuera de los grupos de Administración; hay que decidir cómo se coordinan.
4. **Vencimientos relativos.** Se expresan como «día 10», «día 10 hábil», «2.ª semana», «3.ª semana», «antes del 10», «cuando llegan los resúmenes», «cuando se pagan». El modelo pide un día de vencimiento fijo: hay que traducir cada una a un día (por ejemplo «2.ª semana» → día 14) o permitir vencimiento por regla.
5. **Dependencias.** El orden real es: cruce de compras → punteo → cierre de libro IVA → DJ IVA; conciliación bancaria → valores girados; GPA → liquidación → recibos. Hoy es conocimiento de las personas. Aunque no se automatice, conviene respetarlo en el orden y los vencimientos de la carga.

**Requisito de Nico (a mantener): elegir responsables y enviarse tareas entre sí.** En cada grupo de Administración, quien crea o edita una tarea elige el responsable entre los integrantes del grupo, y cualquiera de los seis puede **enviar (derivar) una tarea a otro** integrante. Cronos ya registra «Derivaciones» en el Excel de informes y guarda todo en la Auditoría de tiempos; **A VALIDAR** que la derivación funcione igual en «Tareas del mes» (no leí el código). Puntos a definir: si el destinatario tiene que aceptar la tarea, si el tiempo ya cronometrado se queda con quien lo registró, y si el responsable original queda anotado como «involucrado». Esto también resuelve en parte el punto 2 (varios involucrados).

**Sobre tiempos:** no hay línea de base en Z: (las planillas no tienen horas, salvo un «banco de horas» personal en la planilla de Fabrizio). El primer mes de Cronos va a dar el primer dato real; conviene decidirlo con Gerencia, porque la descripción del Gerente y las notas de 2024 hablan de medir indicadores por sector (plazo de cobro, plazo de pago, errores de facturación) y los tiempos por tarea pueden sumarse a eso.

## 8. Puntos resueltos y a validar

**Resueltos por Nico (10/12):**
1. ROPYCE: se ignora.
2. UOM: lo hace Julia Luna (Nico la llamó «Julieta»).
3. Cruce de compras, punteo y facturación (incluida la de monotributistas): Nico López.
4. Fabrizio ya no está en Administración; Nico absorbió muchas de sus tareas.

**A validar:**
1. Cuáles tareas de Fabrizio quedaron con Nico y cuáles con otra persona (retenciones, conciliaciones bancarias, monotributos, promoción industrial, combustibles líquidos, planilla de cobranzas, FIFO, Salesforce).
2. Confirmar que «Julieta Luna» es Julia Luna.
3. Quién es hoy el «Auxiliar Administ.» del calendario 2026 y quién es el líder de cada grupo.
4. **Descripciones «en actualización»:** hay versiones de junio 2026 que difieren de las BASES de 2024 (el Auxiliar Administrativo suma soporte a Comex, Salesforce y Slack). Como Fabrizio ya no está, conviene revisar a quién corresponde esa descripción.
5. El calendario 2026 marca **CUMPLIDO** de enero a noviembre en casi todas las filas: confirma que está vigente, pero el tilde no dice quién ni cuánto tiempo llevó.
6. **PAGOS MENSUALES** incluye pagos a nombre de personas (socios) y de otra razón social, además de los de la empresa. Si se carga en Cronos, usar una tarea genérica «abonar impuestos y servicios» sin esos datos.

## 9. Riesgos de dependencia (matriz de polivalencia)

- **Cuatro tareas marcadas «RIESGO»** en la matriz (se ignora ROPYCE): Trámites de impuestos ante organismos, Legajo impositivo, Presentación del SIIC y Gestión de importaciones.
- En sueldos, impuestos y contabilidad solo **Nicolás Rossi y Priscila Delfino** tienen nivel alto (3–4); Julia tiene nivel 2–3 y Adriana entre 0 y 2. La matriz es anterior a la salida de Fabrizio y no incluye a Nico: hay que actualizarla antes de sacar conclusiones. Con esos datos, el respaldo real de Nicolás Rossi es Priscila.
- En «Tareas actuales de Nicolás» (documento de noviembre de 2024) figuran como «próximas a delegar» la liquidación de quincenas, vacaciones, liquidaciones finales y altas y bajas; hoy las altas y bajas ya figuran con Julia en la matriz.
- Los datos de tiempo de Cronos van a mostrar si la carga de esa persona es la que se espera.

## 10. Preguntas abiertas y próximos pasos propuestos

1. ¿Se arranca con los 8 grupos de la sección 4 o con menos? ¿Quién es líder de Tesorería y finanzas?
2. ¿Las tareas semanales y diarias van como tareas del mes o como rutinas fuera del checklist?
3. ¿Se acepta «responsable + colaboradores» o una tarea por persona?
4. ¿Qué se hace con Comex y con las tareas compartidas con Abastecimiento (regla de áreas)?
5. ¿Cuáles tareas de Fabrizio absorbiste vos y cuáles quedaron con otra persona? (queda a confirmar; sección 8)
6. ¿Leo `Administracion\INSTRUCTIVOS` e `IMPUESTOS` para sumar un «procedimiento rápido» a cada tarea?
7. Con eso resuelto, armo la **planilla de carga** (grupo, tarea, tipo, responsable, vencimiento, procedimiento) lista para pasarla a Cronos, y la revisamos con Priscila antes de cargar. Esta lista queda como borrador: no se cargó nada en el portal.

## Fuentes

Todas en `Z:`: `Administracion\CALENDARIO SERVELEC.xls`, `Administracion\planilla diaria de tareas FABRI.xlsx`, `NICO.xlsx`, `JULI.xlsx`, `ADRI.xlsx`, `Administracion\PAGOS MENSUALES.xlsx`, `Administracion\Plan de Administracion 2025.xls`, `Administracion\procedim administracion.xls`, `Administracion\Z EXTENSION ADMINISTRACION\` (TAREAS ACTUALES NICOLAS, NOTAS reunion administracion, Objetivos Administracion 2024), `Administracion\avances area de administracion 2025.docx`, `Administracion\RRHH\CALENDARIO RRHH 2026.jpg`, `Calidad\CALIDAD\FICHAS DE PROCESO\FP 08 RECURSOS HUMANOS\DESCRIPCIONES DE PUESTOS\ADMINISTRACION\` (BASES, EN ACTUALIZACIÓN, MATRICES DE POLIVALENCIA). En el Project: `hoja-de-ruta-2026-12-04-portal-servelec`, `analisis-planilla-PSEG04-R05-proyectos-2026-12-10`.