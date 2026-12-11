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

## Computadora de casa (o cualquier PC de desarrollo) — hecho el 10/12

Cerrar antes el portal y todo lo que tenga abierta la carpeta (editor, otras ventanas de PowerShell, el Explorador).

0. **Renombrar el repositorio en GitHub** (una sola vez, lo hace el dueño desde la web): repositorio → *Settings* → *Repository name* → `SERVPORT` → *Rename*. Las cuentas con acceso siguen igual y la dirección vieja redirige a la nueva.

1. **Copia de seguridad de los datos** (por si algo sale mal):

       Copy-Item C:\proyecto-servelec\backend\data C:\respaldo_data_antes_de_servport -Recurse

2. **Dirección nueva de GitHub y nombre de la carpeta:**

       cd C:\proyecto-servelec
       git remote set-url origin https://github.com/nicolopez2706/SERVPORT.git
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

## Servidor de la oficina (SERVELECFIN01)

Hacerlo en horario sin uso: el portal queda apagado unos 15 minutos. Los cronómetros que estén corriendo siguen contando (el tiempo se guarda con la hora de inicio), pero conviene avisar y que pausen antes.

Se usan **dos ventanas de PowerShell**: **A** = común (la del usuario que corre el portal; ve Z: y S:, nunca como administrador para el portal) y **B** = como administrador (solo para apagar y crear tareas, renombrar la carpeta y abrir el puerto).

**1. Apagar el portal (ventana B).**

    Get-ScheduledTask | Where-Object TaskName -match "vigilante"        # ver cómo se llama la tarea hoy
    Disable-ScheduledTask -TaskName "INGENIA vigilante"                  # (o "SERVPORT vigilante" si ya se renombró)
    Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }

**2. Respaldo (ventana A).** Anotar el nombre de la carpeta que crea.

    cd C:\proyecto-servelec\backend
    .\.venv\Scripts\python.exe respaldo.py J:\respaldos_portal

**3. Dirección nueva y rama nueva (ventana A).**

    cd C:\proyecto-servelec
    git status --short                       # tiene que salir vacío; si sale algo, avisar antes de seguir
    git remote set-url origin https://github.com/nicolopez2706/SERVPORT.git
    git fetch origin
    git checkout cronos/magnus-reloj-administracion
    git pull --ff-only

Si Git dice «dubious ownership», correr `git config --global --add safe.directory C:/proyecto-servelec` y repetir.

**4. Renombrar la carpeta (ventana B).** Antes, ninguna ventana puede estar parada dentro de la carpeta: en A hacer `cd C:\`.

    cd C:\
    Rename-Item proyecto-servelec servport

**5. Rutas del `.env` y comprobación de la base (ventana A).**

    cd C:\servport\backend
    .\.venv\Scripts\python.exe -c "p='.env'; t=open(p,encoding='utf-8',newline='').read(); open(p,'w',encoding='utf-8',newline='').write(t.replace('C:\\proyecto-servelec','C:\\servport'))"
    Select-String -Path .env -Pattern "proyecto-servelec"      # no tiene que mostrar nada
    .\.venv\Scripts\python.exe -c "from app.config import settings; print(settings.data_dir); print(settings.docs_root)"
    Test-Path .\data\portal.db                                # True
    .\.venv\Scripts\python.exe -c "import fastapi, uvicorn; print('entorno ok')"

Si el último comando falla, rehacer el entorno: `Remove-Item .venv -Recurse -Force`, `python -m venv .venv` y `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`.

**6. Tarea programada nueva y puerto (ventana B).** Esto reemplaza a «INGENIA vigilante», que apunta a la carpeta vieja. Pide la contraseña de la cuenta una sola vez; si la ventana B es de otro usuario que el que corre el portal, indicar la cuenta con `-Cuenta`.

    cd C:\servport
    Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
    .\scripts\windows\tarea_vigilante.ps1 -Cuenta "SERVELECFIN01\<cuenta que corre el portal>"
    .\scripts\windows\abrir_puerto.ps1
    Get-ScheduledTask | Where-Object { ($_.Actions | Out-String) -match "proyecto-servelec" }     # no tiene que mostrar nada (si muestra alguna, esa tarea también hay que recrearla)

**7. Prender y comprobar.**

    Start-ScheduledTask -TaskName "SERVPORT vigilante"                           # ventana B
    Start-Sleep 60; Invoke-WebRequest http://localhost:8000/reloj -UseBasicParsing | Select-Object StatusCode    # ventana A: 200
    Get-Content C:\servport\backend\data\vigilante.log -Tail 15                 # ventana A
    Test-Path "S:\Softech\Vista Pedidos\Vista Pedidos.xlsx"                      # ventana A: True (S: conectada)

Después, desde cualquier PC de la oficina: `http://servelecfin01:8000` con Ctrl+F5. Tiene que decir «SERVPORT», y estar los usuarios, grupos, tareas y pedidos de antes. En cada PC donde se haya usado el reloj flotante no cambia nada (la dirección es la misma).

**Si algo sale mal antes del paso 6:** en B, `Rename-Item C:\servport proyecto-servelec`, volver con `git checkout` a la rama que había y `Enable-ScheduledTask -TaskName "INGENIA vigilante"` + `Start-ScheduledTask`. **Después del paso 6:** renombrar la carpeta de vuelta y correr de nuevo `tarea_vigilante.ps1` desde ahí. Si los datos se ven vacíos, casi seguro es el `.env` (paso 5); el respaldo del paso 2 se restaura con `python respaldo.py --restaurar <carpeta del respaldo>` con el portal apagado.

**Después, sin apuro:** n8n (si se instala, importar los flujos de `workflows\` con los nombres nuevos), el reloj de escritorio empaquetado (se copia igual, no cambia) y borrar la copia `C:\respaldo...` si se hizo una.
