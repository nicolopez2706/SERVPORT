# Cronos · Tiempos y tareas (módulo del Portal SERVELEC)

Cronos registra cuánto tiempo lleva cada tarea, de cada proyecto, de cada grupo de trabajo, y quién lo trabajó.
En los grupos de **Administración** lleva las **tareas del mes** (las que se repiten todos los meses y las eventuales);
en los de **Ingeniería**, las **tareas fijas** que se cargan solas en cada proyecto nuevo del grupo.
Está dentro del mismo portal: se entra con el mismo correo y clave y se cambia de módulo con el selector
**Documentación / Cronos** del menú.

## Cómo se organiza

```
Grupo de trabajo   (lo crea cualquiera; quien lo crea queda como líder y suma a su gente)
 └─ Proyecto       (lo crea cualquier miembro del grupo)
     └─ Tarea      (la crea cualquier miembro; tiene un responsable y se puede derivar)
         └─ Registros de tiempo (cada «Iniciar → Pausar» del cronómetro es un registro; la tarea los suma)
```

## Grupos de Ingeniería y grupos de Administración

Cada grupo de trabajo es de un área, y cada área trabaja distinto:

| | Grupo de **Ingeniería** | Grupo de **Administración** |
|---|---|---|
| Cómo trabaja | Por **proyectos** | Por **mes** |
| Tareas que se repiten | **Tareas fijas de proyecto**: se cargan solas en cada proyecto nuevo | **Tareas del mes**: las que se repiten todos los meses, las eventuales (solo ese mes) y las nuevas que se repiten de acá en adelante, cada una con su responsable |
| Quién lo ve | Ingeniería, Abastecimiento y Colaborador | Administración |

**Gerencia y Sistemas ven todos los grupos.** Cada persona ve solo los grupos de su área, y a un grupo solo se puede
sumar gente de esa área (o de Gerencia y Sistemas). Quien crea un grupo lo crea de su área; Gerencia y Sistemas eligen
el área al crearlo. Los grupos que ya existían antes de este cambio quedaron como grupos de Ingeniería.

## Quién puede qué

| | Administración / Colaborador / Ingeniería / Abastecimiento | Líder del grupo | Gerencia y Sistemas |
|---|---|---|---|
| Cronometrar tareas de sus grupos | ✔ | ✔ | ✔ (si son miembros del grupo) |
| Crear proyectos y tareas, cambiar estados | ✔ | ✔ | ✔ |
| Cargar tareas del mes (grupos de Administración) y tareas fijas de proyecto (grupos de Ingeniería) | ✔ (en sus grupos) | ✔ | ✔ |
| Derivar una tarea | La suya, o tomar una sin responsable | Cualquiera del grupo | Cualquiera |
| Sumar / quitar colaboradores | — | ✔ (no nombra líderes) | ✔ |
| Crear grupos | ✔ de su área (queda como líder) | ✔ de su área | ✔ de cualquier área |
| Editar y archivar grupos | — | ✔ | ✔ |
| Nombrar o sacar líderes | — | — | ✔ |
| Corregir tiempos | Solo los suyos y **con permiso vigente** | Solo los suyos con permiso | Los de todos |
| Informes | Sus horas | Horas de todo su grupo | Todo, con importes |
| Valor hora, tarifa, remuneración y facturación | — | — | ✔ |
| Auditoría | Lo que lo afecta o hizo | Ídem | Todo |

Las áreas **Administración** y **Colaborador** entran solo a Cronos: no ven el módulo de códigos ni la documentación.

**Supervisor de Ingeniería.** En «Equipo y valores hora», Gerencia o Sistemas tilda la casilla *Supervisor* a una persona de Ingeniería. En los
grupos de Ingeniería esa persona ve y modifica todo (grupo, miembros, pedidos, equipos, tareas, tareas fijas, derivaciones) sea o no miembro,
igual que Gerencia y Sistemas. Lo que **no** tiene: nombrar líderes, corregir tiempos de otros, valor hora y tarifas, informes de todos, la auditoría
general ni tildar supervisores; y para **cronometrar** hay que ser miembro del grupo (también Gerencia y Sistemas). No ve los grupos de Administración.
Cada tildado queda en la auditoría.

## Tareas del mes (tareas que se repiten todos los meses)

> Relevamiento de las tareas reales de Administración (grupos propuestos, catálogo por mes, calendario anual y lo que el portal cubre o no): [CRONOS_ADMINISTRACION.md](CRONOS_ADMINISTRACION.md).

Son de los grupos de Administración (liquidaciones, cierres, pagos, conciliaciones…); los grupos de Ingeniería trabajan por proyectos y no las tienen.
Menú **Tareas del mes**, o el botón del mismo nombre dentro de un grupo.

- Cada grupo tiene una lista de **tareas que se repiten todos los meses**, cada una con su responsable, prioridad,
  horas estimadas y **día de vencimiento** (si el mes es más corto, vence el último día).
- El primer día que alguien entra en un mes nuevo (o al arrancar el portal), Cronos arma solo el mes del grupo
  —por ejemplo *Diciembre 2026*— con una copia de cada tarea que se repite. No se duplican aunque entren varios a la vez.
- Esas tareas se cronometran, se derivan y cambian de estado como cualquier otra. La pantalla del mes muestra el avance
  (*X de Y completadas*), las atrasadas y las horas; cuando todo está *Completada* (o *Cancelada*) avisa que el mes quedó completo.
- Al crear una tarea en un mes se elige: **Solo este mes**, **Este mes y todos los siguientes**, o
  **Todos los meses, a partir del próximo**.
- Lo que quedó sin completar **queda en su mes** (el mes nuevo arranca limpio) y figura como «sin completar»; se puede
  terminar igual. A los meses pasados no se les pueden sumar tareas que se repitan.
- **Editar** una tarea que se repite vale para los meses que vienen; la copia del mes en curso también cambia si
  todavía nadie la empezó (sigue *Pendiente* y sin tiempo cargado).
- **Dejar de repetir** la saca de los meses siguientes; la copia de este mes queda.
- Las tareas del mes no aparecen en la lista de proyectos del grupo, pero sí en *Mi tablero*, en los informes y en el Excel
  (como proyecto «Diciembre 2026», etc.).

## Tareas fijas de proyecto

En la pantalla de un grupo, **Tareas fijas de cada proyecto nuevo**: la lista de tareas que siempre lleva un proyecto de
ese grupo (responsable, prioridad, horas estimadas y, opcional, cuántos días después de crear el proyecto vence).
Al crear un proyecto se cargan solas; en el formulario se puede destildar «Cargar las tareas fijas del grupo».
Cambiar o quitar una tarea fija no toca los proyectos que ya existen.

Si alguien deja el grupo, deja de ser responsable de sus tareas fijas (quedan sin responsable).
Todo alta, cambio y baja de tareas fijas queda en la **Auditoría de tiempos**.

## Pedidos de Magnus, equipos y tareas por equipo (grupos de Ingeniería)

El portal **lee** los pedidos confirmados (verdes) de Magnus y arma solo, en el grupo de Ingeniería (`MAGNUS_GRUPO`):

```
Pedido de Magnus  →  Proyecto  (nombre «Pedido {Ped/Dev} · {cliente}»; guarda Nº interno, comprobante, estado y entrega pactada)
 └─ Renglón       →  Equipo    (tipo: Equipos / Bancos / Transformadores / Estándar)
     └─ Tareas de la plantilla del tipo (1- ANALISIS, 2- LDM, 3- DOC PRODUCCION, 3.1, 3.2, 3.2.1 …)
         └─ Subtareas a cualquier nivel (3.2.1.1, 3.2.1.2 …), todo con cronómetro
```

**Solo lectura.** Magnus nunca se modifica. La fuente es una conexión SQL con usuario solo lectura (`MAGNUS_SQL_CONN`) o, mientras
no exista, el Excel `Vista Pedidos.xlsx` (`MAGNUS_PEDIDOS`). Los códigos de Magnus son los correctos: el portal no los cambia.

**Qué entra:** estado Confirmado y comprobantes 41-50, 450, 452-455 (los comprobantes 67 servicio post venta y 480 pedido interno quedan afuera por decisión de Nico; todo configurable); se ignoran renglones de servicio técnico, envíos,
celdas y repuestos (por código y, si se conoce, por Línea del artículo). `MAGNUS_DESDE` limita por fecha de pedido.

**Tipo de equipo.** Se sugiere por Línea del artículo, por prefijo del código (BB → banco; TAT/TAM/TMM/TMS → transformador) o por
la familia del comprobante. Con evidencia firme (Línea o prefijo) se aplica y se crean las tareas; si solo hay familia de comprobante queda
**sugerido** hasta que alguien toca «Aceptar» o «Cambiar tipo». «Estándar» (solo «1- ANALISIS») nunca se elige solo.
Se puede cambiar el tipo mientras el equipo no tenga tiempo cargado ni avance; las tareas sin tocar se cancelan (no se borran) y se
reactivan si se vuelve al tipo anterior. «Descartar» oculta un renglón que no es equipo; se puede restaurar. «Agregar equipo» crea uno a mano.

**Tareas fijas del grupo.** Los proyectos que arma Magnus **no** cargan las «tareas fijas de proyecto» del grupo: sus tareas salen de la plantilla del tipo de equipo. Las tareas fijas siguen cargándose solo en los proyectos que se crean a mano.

**Se puede repetir sin miedo.** Leer varias veces no duplica nada. Si en Magnus cambia la entrega, el estado, el código o aparecen renglones
nuevos, el portal lo sigue y lo deja en la auditoría; lo que se editó a mano (vencimiento, nombre) no se pisa. Un proyecto cerrado no recibe equipos nuevos.
**Ver qué entraría** simula la lectura sin guardar nada.

**Prueba previa sin escribir nada:** `cd C:\proyecto-servelec\backend` y `python magnus_prueba.py` (usa el `.env`; `python magnus_prueba.py sql` o `archivo`
fuerza la fuente). Muestra cuántos pedidos y equipos entrarían, qué queda afuera y cuántos pedidos no tienen Ped/Dev.

**Cómo se lee:** botón «Leer pedidos ahora» (panel «Pedidos de Magnus» de la pantalla de grupos, permiso Ingeniería/Gerencia/Sistemas),
lectura automática con `MAGNUS_REFRESH` (minutos), o un flujo de n8n que llame `POST /api/crono/magnus/sincronizar` con el usuario de servicio.

**Variables** (ver `backend/.env.example`): `MAGNUS_SQL_CONN`, `MAGNUS_SQL_VISTA`, `MAGNUS_PEDIDOS`, `MAGNUS_LISTADO`, `MAGNUS_ESTADOS`,
`MAGNUS_COMPROBANTES`, `MAGNUS_IGNORAR`, `MAGNUS_LINEAS_IGNORAR`, `MAGNUS_LINEAS_TIPO`, `MAGNUS_DESDE`, `MAGNUS_GRUPO`, `MAGNUS_REFRESH`.
`MAGNUS_SQL_CONN` es un secreto: va solo en `.env`, nunca en el código ni en documentos.

## Cronómetro

- **Iniciar** en una tarea arranca un registro; **Pausar** lo cierra. Reanudar = iniciar de nuevo (otro registro). Se acumula por tarea, por proyecto y por persona.
- Cada persona tiene **un solo cronómetro corriendo**: si inicia otra tarea, la anterior se pausa sola.
- Arriba a la derecha siempre se ve la tarea que está corriendo, el tiempo y el botón de pausa.
- Al iniciar: una tarea *Pendiente* pasa sola a *En proceso*, y el proyecto *Planificado* también; si la tarea no tenía responsable, la toma quien inicia.
- Al pasar una tarea a *En espera*, *En revisión*, *Completada* o *Cancelada*, o un proyecto a *Completado*/*Cancelado*, se pausan sus cronómetros.
- Un cronómetro que lleva más de `CRONO_AVISO_HORAS` (9 por defecto) se marca como «¿Se lo olvidó?»; Gerencia y Sistemas lo ven en *Mi tablero* y lo pueden pausar.

## Reloj de escritorio

Pantalla `/reloj` del portal (y programa de Windows en la carpeta `reloj/`): una ventana chica siempre encima, con dígitos tipo display de gimnasio,
que muestra el pedido › equipo › tarea en curso y el tiempo. Pausar/iniciar (barra espaciadora), elegir otra tarea y ver el total de hoy.
Se puede **achicar** a solo los números en una esquina (sin irse), con ícono de bandeja que cambia de color, atajos Ctrl+Alt+P / Ctrl+Alt+M y avisos de Windows.
Si el portal no responde pasa a gris «Sin conexión» y deja de contar (no inventa tiempo). Ver `reloj/README.md`.

**Reloj flotante sin instalar nada.** El botón *Reloj flotante* de la barra del portal abre una ventanita **siempre encima de las demás** (Picture-in-Picture de
documento de Chrome/Edge 116 o más): display rojo sobre negro, nombre de la tarea (y pedido › equipo en el tamaño grande), un botón **Pausar/Seguir** (también la barra
espaciadora; «Seguir» retoma la última tarea) y un botón ⤢ que cambia el **tamaño real de la ventana** entre *solo números*, *chico* (el de arranque) y *grande*; además se
puede arrastrar una esquina. Se abre sola al iniciar un cronómetro una vez activada (y con el primer clic después de recargar el portal); la X la cierra y la desactiva.
El navegador solo ofrece esta ventana en páginas «seguras»: con `http://servelecfin01:8000` hay que activar **una vez por PC** `chrome://flags/#unsafely-treat-insecure-origin-as-secure`
(o `edge://flags/...`) con la dirección del portal y relanzar el navegador; el botón muestra esos pasos y mientras tanto ofrece abrir `/reloj` en una ventana común
(se puede agrandar/achicar de verdad, pero otras ventanas la pueden tapar). Para toda la oficina se puede cargar ese mismo ajuste por política (Chrome/Edge:
`OverrideSecurityRestrictionsOnInsecureOrigin`): `scripts\windows\permitir_reloj_flotante.ps1` (PowerShell como administrador, una vez por PC; `-Quitar` lo saca; sin probar todavía en Windows) o, si hay dominio, Airsat por Directiva de grupo. Después hay que cerrar del todo y volver a abrir el navegador. Límite: tiene que seguir abierta una pestaña del portal; si se cierra el navegador, la ventanita se cierra (el cronómetro
sigue corriendo en el servidor). Para un reloj que sobreviva al navegador y arranque con Windows hace falta el programa de escritorio.

**El cronómetro es uno solo y el número no se reinicia.** El número grande del reloj es **«hoy en esta tarea»**: al pausar queda quieto y al seguir continúa sumando (no vuelve a cero), y es el mismo en el encabezado del portal, el panel verde, la página de la tarea, la ventanita flotante, el reloj de escritorio y el título de la pestaña del navegador. El total de la tarea (todos los días) se sigue viendo aparte. Con el cronómetro pausado, el reloj muestra congelada la **última tarea trabajada** y *Seguir* la retoma (no la primera de la lista). Lo que se haga desde la ventanita, el reloj de escritorio, otra PC o el portal se refleja en todos los demás: el portal compara el número de registro del cronómetro (el servidor da uno nuevo en cada «iniciar») cada pocos segundos y, si cambió, vuelve a leer y a dibujar la pantalla; si la persona está escribiendo o tiene una ventana abierta, solo actualiza el encabezado y deja la pantalla para cuando termine.

## Estados

**Tarea:** Pendiente · En proceso · En espera (frenada por algo externo) · En revisión (hecha, falta control) · Completada · Cancelada.
**Proyecto:** Planificado · En proceso · En espera · Completado · Cancelado.
**Prioridad de tarea:** Baja · Media · Alta · Urgente.

## Corrección de tiempos y auditoría

- Corregir inicio/fin, cargar un tiempo a mano, eliminar o restaurar **siempre pide un motivo**.
- Nada se borra de verdad: un registro eliminado queda marcado y Gerencia/Sistemas lo pueden restaurar.
- No se aceptan registros superpuestos de la misma persona, en el futuro ni de más de 24 h.
- La **Auditoría de tiempos** muestra quién, cuándo, qué había antes, qué quedó y el motivo. También registra estados, derivaciones, altas y bajas de miembros, valores hora y permisos.
- El permiso para que alguien corrija **sus propios** tiempos se da en *Equipo y valores hora*, con vencimiento opcional.

## Valor hora y facturación

- Cada persona tiene un valor hora con **fecha desde**: un aumento no cambia lo ya trabajado.
- Remuneración = horas × valor hora de la persona en ese día.
- Facturación = horas × tarifa del proyecto (si tiene); si no, × valor hora de la persona. Margen = facturación − remuneración.

## Informes y Excel

Filtros: período (con atajos), grupo, proyecto, trabajador, estado de tarea, estado de proyecto, origen (cronómetro,
carga manual, corregidos) y agrupación (trabajador, proyecto, tarea, grupo, día, semana, mes, estado).

El Excel trae exactamente lo que se filtró en pantalla, en dos hojas: **Informe** (la tabla agrupada como se eligió, con total)
y **Detalle** (cada tiempo cargado: fecha, persona, proyecto, tarea, horario y nota). Gerencia y Sistemas ven además
remuneración y facturación. Desde un proyecto, el botón Excel lo baja agrupado por tarea.

## Respaldo

Todo Cronos vive en la misma base del portal (`DATA_DIR\portal.db`), así que `python respaldo.py DESTINO` ya lo incluye.

## Cargar las tareas del mes de Administración (borrador)

`backend\cargar_tareas_administracion.py` crea los 8 grupos de Administración y sus tareas del mes («se repite todos los meses») desde `backend\catalogos\administracion_catalogo.json`, armado con el relevamiento de la carpeta de Administración (solo lectura). Es un **borrador**: falta que Gerencia valide grupos, líderes, responsables y días (las referencias como «2.ª semana» se tradujeron a un día fijo; las tareas semanales, diarias, anuales o eventuales no se cargan y el script las lista al final).

    cd C:\proyecto-servelec\backend
    .\.venv\Scripts\python.exe cargar_tareas_administracion.py --simular     (muestra qué haría, sin guardar)
    .\.venv\Scripts\python.exe cargar_tareas_administracion.py               (carga)

Suma como miembros solo a quienes ya tienen usuario (busca por nombre); las tareas de quien no lo tiene quedan sin responsable, con el nombre previsto en la descripción. Se puede repetir sin duplicar nada. No crea usuarios ni claves.

