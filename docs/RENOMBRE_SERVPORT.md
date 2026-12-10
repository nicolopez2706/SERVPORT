# Cambio de nombre: el proyecto ahora se llama SERVPORT

SERVPORT es el portal interno de todo SERVELEC (no solo Ingeniería). Qué cambió y cómo actualizar cada computadora.

## Qué cambió

| Dónde | Antes | Ahora |
|---|---|---|
| Nombre en pantalla, pestaña del navegador y API | Portal SERVELEC | SERVPORT |
| Repositorio en GitHub | `proyecto-servelec` | `servport` |
| Carpeta en la computadora | `C:\proyecto-servelec` | `C:\servport` |
| Tarea programada que mantiene prendido el portal | `INGENIA vigilante` | `SERVPORT vigilante` |
| Tareas de portal y respaldo (`tareas_programadas.ps1`) | `Portal SERVELEC` / `Respaldo Portal SERVELEC` | `SERVPORT` / `Respaldo SERVPORT` |
| Regla del firewall (`abrir_puerto.ps1`) | `Portal SERVELEC` | `SERVPORT` |
| Flujos de n8n | `Portal SERVELEC - …` | `SERVPORT - …` (solo cambia el nombre) |

**No cambia:** la base de datos (`data\portal.db`), los usuarios, el `.env`, las claves, el puerto, las direcciones (`http://servelecfin01:8000`) ni la base de código; las ramas sí se reordenaron (ver `docs/RAMAS.md`). Los scripts nuevos reemplazan solos las tareas y la regla con el nombre viejo.

GitHub redirige la dirección vieja a la nueva: un `git pull` con la dirección anterior sigue funcionando, pero conviene actualizarla.

## Computadora de casa (o cualquier PC de desarrollo)

Cerrar antes el portal y todo lo que tenga abierta la carpeta (editor, otras ventanas de PowerShell, el Explorador).

0. **Renombrar el repositorio en GitHub** (una sola vez, lo hace el dueño desde la web): repositorio → *Settings* → *Repository name* → `servport` → *Rename*. Las cuentas con acceso siguen igual y la dirección vieja redirige a la nueva.

1. **Copia de seguridad de los datos** (por si algo sale mal):

       Copy-Item C:\proyecto-servelec\backend\data C:\respaldo_data_antes_de_servport -Recurse

2. **Dirección nueva de GitHub y nombre de la carpeta:**

       cd C:\proyecto-servelec
       git remote set-url origin https://github.com/nicolopez2706/servport.git
       cd C:\
       Rename-Item proyecto-servelec servport

3. **Rutas del `.env`** (el `.env` tiene rutas absolutas con el nombre viejo: si no se corrige, el portal arranca con una base vacía y parece que se perdieron los datos):

       cd C:\servport\backend
       .\.venv\Scripts\python.exe -c "p='.env'; t=open(p,encoding='utf-8',newline='').read(); open(p,'w',encoding='utf-8',newline='').write(t.replace('C:\\proyecto-servelec','C:\\servport'))"
       .\.venv\Scripts\python.exe -c "from app.config import settings; print(settings.data_dir); print(settings.docs_root)"

   La primera carpeta tiene que ser `C:\servport\backend\data` (o la que ya usabas) y existir con `portal.db` adentro.

4. **Entorno de Python** (el entorno virtual guarda la ruta vieja; se rehace en un minuto):

       Remove-Item .venv -Recurse -Force
       python -m venv .venv
       .\.venv\Scripts\python.exe -m pip install -r requirements.txt

5. **Prender el portal y comprobar** que están los usuarios, los grupos y las tareas de antes:

       .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000

   Si el reloj de escritorio (Electron) está instalado en la computadora, `reloj\` se mueve con la carpeta; si se empaquetó, volver a empaquetar.

## Servidor de la oficina (SERVELECFIN01) — después de probar en casa

Hacerlo con calma, en horario sin uso, porque el portal se apaga unos minutos. Resumen (el paso a paso se confirma antes de hacerlo):

1. Apagar la tarea y el portal (como administrador) y hacer copia de `backend\data` y del `.env`.
2. Actualizar la dirección de GitHub, renombrar la carpeta `C:\proyecto-servelec` → `C:\servport`, corregir las rutas del `.env` y rehacer el entorno de Python (igual que arriba).
3. Crear de nuevo la tarea desde la carpeta nueva (pide la contraseña de la cuenta una sola vez; reemplaza a `INGENIA vigilante`): `.\scripts\windows\tarea_vigilante.ps1`, y si se usa `tareas_programadas.ps1`, correrlo otra vez. Abrir el puerto de nuevo con `abrir_puerto.ps1` reemplaza la regla vieja del firewall.
4. Probar con `Start-ScheduledTask -TaskName "SERVPORT vigilante"`, abrir `http://servelecfin01:8000` y mirar `backend\data\vigilante.log`.
5. Si n8n tiene importados los flujos, se pueden renombrar a mano (o volver a importar los `.json` de `workflows\`); no cambia cómo funcionan.
