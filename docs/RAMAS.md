# Ramas del repositorio SERVPORT

Cada rama lleva un prefijo que dice de qué trata. `main` es la rama estable.

| Rama | Qué es | Estado |
|---|---|---|
| `main` | Versión estable. Hoy está atrasada: no tiene Cronos, Magnus ni lo posterior. | Rama principal |
| `cronos/magnus-reloj-administracion` | **Línea de trabajo actual.** Cronos completo (grupos, tareas, cronómetro), pedidos de Magnus, reloj de escritorio y flotante, supervisor, tareas del mes de Administración con su cargador, y el cambio de nombre a SERVPORT. Incluye todo lo de las ramas de abajo. | Activa (antes `ingenia-cronos-magnus`) |
| `cronos/base-tiempos-y-tareas` | Primera versión de Cronos (tiempos y tareas) unida con el vigilante y la velocidad de búsqueda. | Ya incluida en la rama activa (antes `ingenia-cronos`) |
| `infra/vigilante-y-velocidad-busqueda` | Vigilante que mantiene el portal prendido, búsqueda más rápida y arreglo de `.ods` dañados. | Ya incluida en la rama activa (antes `velocidad-busqueda`) |
| `codificacion/modulo2-motor-instructivos` | Módulo 2: motor de codificación de productos (instructivos I.FP02). | Ya incluida en la rama activa (antes `modulo2-motor-codificacion`) |
| `archivo/correcciones-scripts-windows` | Correcciones de los scripts de Windows (verificar tareas, batería, seed e instalador). | Ya integrada en `main`; solo de consulta |
| `archivo/mejoras-20-11` | Mejoras del 20/11 (pruebas y rutas en Windows). | Ya integrada en `main`; solo de consulta |

Convención para ramas nuevas: `área/descripción-corta`, por ejemplo `cronos/…`, `infra/…`, `codificacion/…`, `docs/…`. Las ramas terminadas e integradas pasan a `archivo/…` o se borran.
