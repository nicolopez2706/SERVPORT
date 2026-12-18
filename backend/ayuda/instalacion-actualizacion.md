---
titulo: Instalar, iniciar y actualizar SERVPORT (PC de casa y SERVELECFIN01)
claves: inicio el portal, arrancar el portal, prender el portal, levantar el portal, abrir el portal, instalar, instalación, iniciar el portal, iniciar_portal, actualizar, actualizar cronos, servelecfin01, servidor, oficina, puerto 8000, tareas programadas, n8n, git pull, rama, actualizar_cronos_magnus, entorno virtual, venv
enlace: #/estado
---
SERVPORT corre en una PC con acceso a Z: (la de desarrollo, y la **oficina: SERVELECFIN01**).

- **Iniciar:** `.\scripts\windows\iniciar_portal.ps1` (opción `-SoloEstaPC` para no abrirlo a la red), después de `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force`. Usa el puerto 8000. Se detiene con Ctrl+C.
- **Instalar en la oficina:** `scripts\windows\instalar_portal.ps1` crea el entorno de Python, instala lo necesario, corre las pruebas y crea los usuarios (claves temporales que se muestran una sola vez; cada persona la cambia al primer ingreso). `abrir_puerto.ps1` abre el puerto solo para la red local y `tareas_programadas.ps1` lo prende al arrancar y hace un respaldo diario a las 02:00. **n8n no se expone**: se usa solo desde esa PC (`http://localhost:5678`).
- **Orden recomendado para cambios:** primero se prueba en la PC de casa; **solo cuando anda ahí** se actualiza SERVELECFIN01 con `scripts\windows\actualizar_cronos_magnus.ps1`.
- **Antes de empezar en producción:** `READ_ONLY=1` y `python inventario.py` para ver qué encuentra, y probar con una copia de pocas carpetas antes de un primer cambio real.
- El proyecto se llamaba «Portal SERVELEC» / «proyecto-servelec» y ahora se llama **SERVPORT**.
- Las claves (Magnus, modelos de IA, Slack, n8n, Google) viven **solo en el `.env` del portal o en las credenciales de n8n**.
