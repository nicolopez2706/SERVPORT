# Guía rápida por área (SERVPORT)

El portal tiene tres módulos: **Códigos y documentación**, **Cronos · tiempos y tareas** y **Facturación** (ver docs/FACTURACION.md). Cada área ve los suyos y se cambia con el selector del menú.

Entrá con tu correo y la clave que te dieron; el portal te pide cambiarla la primera vez (mínimo 10 caracteres, no una de las comunes).
Si la olvidás, pedile a Sistemas que te la restablezca (no se puede ver ni recuperar: se pone una nueva).

**El Asistente** (menú «Asistente») entiende frases como «cambiar DIS206AA por DIS206BA», «qué código es el disipador de 6 A»,
«en qué planillas está X» o «cómo viene el pedido 12». Arma el pedido, pero **siempre confirmás con un botón** y nunca aprueba nada.

| Área | Qué hace en el portal |
|---|---|
| **Abastecimiento** | Mira códigos y planillas, avisa que falta un código (*Códigos que faltan*), pide cambios, ve el control contra Magnus. |
| **Ingeniería** | Pide cambios de código, genera códigos nuevos, aprueba pedidos de otros, ejecuta la limpieza de obsoletos y el control contra Magnus. |
| **Gerencia** | Aprueba (puede sacar carpetas), rechaza, revierte pedidos y ve la auditoría. |
| **Sistemas** | Todo lo anterior, más usuarios, restablecer claves, accesos directos y estado del sistema. |
| **Administración** | Facturación (control de facturas contra Magnus y punteo) y Cronos; no ve la documentación. En Cronos carga las tareas del mes —las que se repiten todos los meses y las de un solo mes—, las cronometra, les cambia el estado y ve si el mes quedó completo. |
| **Colaborador** | Solo Cronos: cronometra sus tareas, crea proyectos y tareas en sus grupos, deriva y ve sus horas. |

**En Cronos** todas las áreas cronometran las tareas de los grupos donde están y pueden crear grupos (quedan como líderes). Cada área ve solo sus grupos: Administración los de Administración (tareas del mes); Ingeniería, Abastecimiento y Colaborador los de Ingeniería (proyectos con tareas fijas). Gerencia y Sistemas ven todos, nombran líderes, suman gente, cargan el valor hora, ven importes y corrigen tiempos de cualquiera; los demás corrigen los suyos solo con permiso. Detalle en `CRONOS.md`.

Reglas que no cambian: nadie aprueba un pedido que pidió él mismo (salvo Sistemas); todo cambio guarda respaldo y se puede revertir; el usuario «Automatización» (n8n) nunca aprueba ni revierte.
