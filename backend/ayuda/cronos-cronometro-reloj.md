---
titulo: Cronos: cronómetro, reloj flotante, reloj de escritorio y estados
claves: cronómetro, cronometro, iniciar, pausar, reloj, reloj flotante, reloj de escritorio, picture in picture, siempre encima, se lo olvidó, tarea corriendo, estados de tarea, estados de proyecto, prioridad, en espera, en revisión, completada
enlace: #/cr-tablero
---
**Cronómetro.** *Iniciar* en una tarea arranca un registro de tiempo; *Pausar* lo cierra; reanudar es iniciar de nuevo (otro registro). La tarea suma todos sus registros, y también se acumula por proyecto y por persona.

- Cada persona tiene **un solo cronómetro corriendo**: si inicia otra tarea, la anterior se pausa sola. Arriba a la derecha siempre se ve la tarea que corre, el tiempo y el botón de pausa.
- Al iniciar: una tarea *Pendiente* pasa sola a *En proceso* (y el proyecto *Planificado* también); si la tarea no tenía responsable, la toma quien inicia.
- Al pasar una tarea a *En espera*, *En revisión*, *Completada* o *Cancelada* (o un proyecto a *Completado*/*Cancelado*), se pausan sus cronómetros.
- Un cronómetro que supera `CRONO_AVISO_HORAS` (9 por defecto) se marca «¿Se lo olvidó?»; Gerencia y Sistemas lo ven en *Mi tablero* y lo pueden pausar.
- El número grande del reloj es **«hoy en esta tarea»**: al pausar queda quieto y al seguir continúa sumando (no vuelve a cero); es el mismo en el encabezado, la página de la tarea, la ventanita flotante, el reloj de escritorio y el título de la pestaña.

**Estados.** Tarea: Pendiente · En proceso · En espera (frenada por algo externo) · En revisión (hecha, falta control) · Completada · Cancelada. Proyecto: Planificado · En proceso · En espera · Completado · Cancelado. Prioridad: Baja · Media · Alta · Urgente.

**Reloj flotante (sin instalar nada).** Botón *Reloj flotante* de la barra del portal: abre una ventanita **siempre encima** (Picture-in-Picture de documento, Chrome o Edge 116 o más) con display rojo sobre negro, el nombre de la tarea, botón Pausar/Seguir (barra espaciadora) y un botón que cambia el tamaño (solo números, chico, grande). Si el portal se abre por `http://` (no seguro), hay que activar **una vez por PC** un ajuste del navegador (`chrome://flags/#unsafely-treat-insecure-origin-as-secure`, o el de Edge) con la dirección del portal; el botón muestra los pasos y mientras tanto ofrece abrir `/reloj` en una ventana común. Para toda la oficina existe un script que carga ese ajuste por política (`scripts\windows\permitir_reloj_flotante.ps1`, PowerShell como administrador; sin probar todavía en Windows). Límite: tiene que seguir abierta una pestaña del portal; el cronómetro sigue corriendo en el servidor aunque se cierre.

**Reloj de escritorio.** Pantalla `/reloj` y programa de Windows (carpeta `reloj/`): ventana chica siempre encima con pedido › equipo › tarea y el tiempo, atajos Ctrl+Alt+P / Ctrl+Alt+M, ícono de bandeja y avisos de Windows. Si el portal no responde pasa a gris «Sin conexión» y **deja de contar** (no inventa tiempo).
