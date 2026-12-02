# Cronos · Tiempos y proyectos (módulo de INGENIA)

Cronos registra cuánto tiempo lleva cada tarea, de cada proyecto, de cada grupo de trabajo, y quién lo trabajó.
Está dentro del mismo portal: se entra con el mismo correo y clave y se cambia de módulo con el selector
**Documentación / Cronos** del menú.

## Cómo se organiza

```
Grupo de trabajo   (lo crean Gerencia o Sistemas, que suman a los colaboradores y nombran líderes)
 └─ Proyecto       (lo crea cualquier miembro del grupo)
     └─ Tarea      (la crea cualquier miembro; tiene un responsable y se puede derivar)
         └─ Registros de tiempo (cada «Iniciar → Pausar» del cronómetro es un registro; la tarea los suma)
```

## Quién puede qué

| | Colaborador / Ingeniería / Abastecimiento | Líder del grupo | Gerencia y Sistemas |
|---|---|---|---|
| Cronometrar tareas de sus grupos | ✔ | ✔ | ✔ (si son miembros del grupo) |
| Crear proyectos y tareas, cambiar estados | ✔ | ✔ | ✔ |
| Derivar una tarea | La suya, o tomar una sin responsable | Cualquiera del grupo | Cualquiera |
| Sumar / quitar colaboradores | — | ✔ (no nombra líderes) | ✔ |
| Crear, editar y archivar grupos | — | — | ✔ |
| Corregir tiempos | Solo los suyos y **con permiso vigente** | Solo los suyos con permiso | Los de todos |
| Informes | Sus horas | Horas de todo su grupo | Todo, con importes |
| Valor hora, tarifa, remuneración y facturación | — | — | ✔ |
| Auditoría | Lo que lo afecta o hizo | Ídem | Todo |

El área **Colaborador** es para quien solo registra tiempos: no ve el módulo de códigos.

## Cronómetro

- **Iniciar** en una tarea arranca un registro; **Pausar** lo cierra. Reanudar = iniciar de nuevo (otro registro). Se acumula por tarea, por proyecto y por persona.
- Cada persona tiene **un solo cronómetro corriendo**: si inicia otra tarea, la anterior se pausa sola.
- Arriba a la derecha siempre se ve la tarea que está corriendo, el tiempo y el botón de pausa.
- Al iniciar: una tarea *Pendiente* pasa sola a *En proceso*, y el proyecto *Planificado* también; si la tarea no tenía responsable, la toma quien inicia.
- Al pasar una tarea a *En espera*, *En revisión*, *Completada* o *Cancelada*, o un proyecto a *Completado*/*Cancelado*, se pausan sus cronómetros.
- Un cronómetro que lleva más de `CRONO_AVISO_HORAS` (9 por defecto) se marca como «¿Se lo olvidó?»; Gerencia y Sistemas lo ven en *Mi tablero* y lo pueden pausar.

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
