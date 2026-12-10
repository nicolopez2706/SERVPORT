<#
 Actualiza el portal de ESTA computadora (SERVELECFIN01) a la rama con Cronos + pedidos de Magnus + reloj de escritorio.
 PowerShell COMÚN (no como administrador: una ventana de administrador no ve Z: y el portal no encuentra códigos).
 No toca Magnus ni Z: ni S: (solo lectura / ni siquiera se escribe). No borra datos del portal: antes hace un respaldo.

   cd C:\servport
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
   .\scripts\windows\actualizar_cronos_magnus.ps1                 (hace todo, pidiendo confirmación)
   .\scripts\windows\actualizar_cronos_magnus.ps1 -Configurar     (además agrega al .env las líneas de Magnus que falten)

   -Rama        rama a instalar (por defecto cronos/magnus-reloj-administracion)
   -Respaldos   carpeta donde dejar el respaldo (otro disco o carpeta de red; por defecto J:\respaldos_portal)
   -Configurar  agrega MAGNUS_PEDIDOS y MAGNUS_GRUPO al .env si no están (no pisa nada que ya esté)
   -Puerto      puerto del portal (8000)
 Si algo falla se frena y dice qué pasó; el portal sigue apagado hasta el último paso para no dejar algo a medias:
 para volver atrás ver «Volver atrás» en la guía (git checkout de la rama anterior y restaurar el respaldo).
#>
param([string]$Rama = "cronos/magnus-reloj-administracion", [string]$Respaldos = "J:\respaldos_portal", [switch]$Configurar, [int]$Puerto = 8000,
      [string]$Pedidos = "S:\Softech\Vista Pedidos\Vista Pedidos.xlsx", [string]$Tarea = "")
$ErrorActionPreference = "Stop"
$raiz = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$back = Join-Path $raiz "backend"
$py = Join-Path $back ".venv\Scripts\python.exe"
$n = 0
function Paso($t) { $script:n++; Write-Host ""; Write-Host ("[{0}] {1}" -f $script:n, $t) -ForegroundColor Cyan }
function Ok($t) { Write-Host ("    OK  " + $t) -ForegroundColor Green }
function Aviso($t) { Write-Host ("    OJO " + $t) -ForegroundColor Yellow }

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if ($admin) { throw "Esta ventana es de administrador. Cerrarla y abrir un PowerShell común (sin 'Ejecutar como administrador')." }
if (-not (Test-Path $py)) { throw "No encuentro $py. ¿Está instalado el portal en $raiz? (ver scripts\windows\instalar_portal.ps1)" }
Set-Location $raiz

Paso "Revisando el estado de $raiz"
$cambios = @(& git status --porcelain --untracked-files=no)
if ($cambios.Count -gt 0) {
    $cambios | ForEach-Object { Write-Host "    $_" }
    throw "Hay archivos modificados a mano en el repositorio (arriba). Guardarlos (git stash) o avisar antes de seguir: no los piso."
}
$antes = (& git rev-parse --abbrev-ref HEAD).Trim()
$antesCommit = (& git rev-parse --short HEAD).Trim()
Ok "Versión actual: $antes ($antesCommit). Para volver atrás: git checkout $antes"
$r = Read-Host "¿Seguir con la actualización a '$Rama'? (s/n)"
if ($r -notmatch "^[sS]") { Write-Host "No se hizo nada."; return }

Paso "Respaldo (base del portal, .env y clave secreta) en $Respaldos"
New-Item -ItemType Directory -Force $Respaldos | Out-Null
Push-Location $back
& $py respaldo.py $Respaldos
if ($LASTEXITCODE -ne 0) { Pop-Location; throw "El respaldo falló: no sigo. Revisar el mensaje de arriba." }
Pop-Location
Ok "Respaldo hecho."

if ($Tarea -eq "") {     # la tarea se llama «SERVPORT vigilante»; en instalaciones anteriores al cambio de nombre, «INGENIA vigilante»
    $Tarea = "SERVPORT vigilante"
    if (-not (Get-ScheduledTask -TaskName $Tarea -ErrorAction SilentlyContinue) -and (Get-ScheduledTask -TaskName "INGENIA vigilante" -ErrorAction SilentlyContinue)) { $Tarea = "INGENIA vigilante" }
}
Paso "Apagando el portal (tarea '$Tarea' y proceso del puerto $Puerto)"
$t = Get-ScheduledTask -TaskName $Tarea -ErrorAction SilentlyContinue
if ($t) {
    try { Disable-ScheduledTask -TaskName $Tarea -ErrorAction Stop | Out-Null; Ok "Tarea desactivada (se vuelve a activar al final)." }
    catch { Aviso "No tengo permiso para desactivar la tarea (corre como administrador). Hacerlo en una ventana de administrador: Disable-ScheduledTask -TaskName '$Tarea'" }
} else { Aviso "No existe la tarea '$Tarea'." }
$con = Get-NetTCPConnection -LocalPort $Puerto -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if ($con) {
    $proc = Get-Process -Id $con.OwningProcess -ErrorAction SilentlyContinue
    Write-Host "    El puerto $Puerto lo usa: $($proc.ProcessName) (id $($con.OwningProcess))"
    if ($proc.ProcessName -notmatch "^python") { throw "Lo que usa el puerto $Puerto no parece el portal. No lo cierro: cerrarlo a mano y volver a correr esto." }
    try { Stop-Process -Id $con.OwningProcess -Force -ErrorAction Stop }
    catch { throw "No tengo permiso para cerrar el portal (lo prendió un administrador). En una ventana de administrador: Disable-ScheduledTask -TaskName '$Tarea' ; Stop-Process -Id $($con.OwningProcess) -Force . Después volver a correr este script en la ventana común." }
    Start-Sleep -Seconds 2
    Ok "Portal apagado."
} else { Ok "El portal ya estaba apagado." }

Paso "Bajando la versión '$Rama'"
& git fetch origin
if ($LASTEXITCODE -ne 0) { throw "git fetch falló (¿hay internet / acceso a GitHub?)." }
& git checkout $Rama
if ($LASTEXITCODE -ne 0) { throw "No pude cambiar a la rama '$Rama'." }
& git pull --ff-only origin $Rama
if ($LASTEXITCODE -ne 0) { throw "git pull no pudo avanzar limpio. No sigo." }
Ok ("Instalada la versión " + (& git rev-parse --short HEAD).Trim())

Paso "Instalando lo que necesita el portal"
Push-Location $back
& $py -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { Pop-Location; throw "pip falló." }
Ok "Listo (pyodbc solo hace falta si se usa la conexión SQL de Magnus: python -m pip install pyodbc)."

Paso "Pruebas automáticas (tarda un minuto)"
$ErrorActionPreference = "Continue"          # Windows PowerShell 5.1 toma como error lo que un programa escribe por stderr
& $py -m pytest -q tests 2>&1 | ForEach-Object { "$_" } | Select-Object -Last 6 | ForEach-Object { Write-Host "    $_" }
$ErrorActionPreference = "Stop"
Aviso "Se espera 1 falla conocida en esta PC: test_rutas_locales_y_unidades... (porque Z: es de red). Cualquier otra, avisar antes de seguir."
$r = Read-Host "¿Se ve bien? (s/n)"
if ($r -notmatch "^[sS]") { Pop-Location; Write-Host "Frenado. El portal sigue APAGADO. Volver atrás: git checkout $antes"; return }

if ($Configurar) {
    Paso "Configurando backend\.env (solo agrega lo que falta)"
    $envf = Join-Path $back ".env"
    $txt = if (Test-Path $envf) { Get-Content $envf -Raw } else { "" }
    $agregar = @()
    if ($txt -notmatch "(?m)^\s*MAGNUS_PEDIDOS=") { $agregar += "MAGNUS_PEDIDOS=$Pedidos" }
    if ($txt -notmatch "(?m)^\s*MAGNUS_GRUPO=") { $agregar += "MAGNUS_GRUPO=Ingeniería de producto" }
    if ($agregar.Count) { Add-Content -Path $envf -Value ("`r`n# Cronos: pedidos de Magnus (solo lectura)`r`n" + ($agregar -join "`r`n")) -Encoding UTF8; Ok ("Agregado: " + ($agregar -join " | ")) }
    else { Ok "El .env ya tenía esas líneas." }
}

Paso "Prueba previa de la lectura de Magnus (no escribe nada)"
if (-not (Test-Path "S:\")) { Aviso "S: no está conectada en esta sesión. Conectar la unidad S: (la misma que usan las demás PCs de la oficina) y correr: $py magnus_prueba.py" }
else {
    $ErrorActionPreference = "Continue"
    & $py magnus_prueba.py 2>&1 | ForEach-Object { Write-Host ("    " + $_) }
    $ErrorActionPreference = "Stop"
}
Pop-Location

Paso "Prendiendo el portal"
if ($t) {
    try { Enable-ScheduledTask -TaskName $Tarea -ErrorAction Stop | Out-Null; Start-ScheduledTask -TaskName $Tarea -ErrorAction Stop }
    catch { Aviso "No tengo permiso para prender la tarea. En una ventana de administrador (el script espera hasta 2 minutos): Enable-ScheduledTask -TaskName '$Tarea' ; Start-ScheduledTask -TaskName '$Tarea'" }
}
else { Aviso "Sin tarea: prender el portal como siempre (scripts\windows\iniciar_portal.ps1)." }
$ya = $false
for ($i = 0; $i -lt 40 -and -not $ya; $i++) { Start-Sleep -Seconds 3; $ya = [bool](Get-NetTCPConnection -LocalPort $Puerto -State Listen -ErrorAction SilentlyContinue) }
if (-not $ya) { throw "El portal no responde en el puerto $Puerto. Ver backend\data\portal_errores.log y backend\data\vigilante.log." }
try { $h = Invoke-WebRequest -Uri "http://127.0.0.1:$Puerto/reloj" -UseBasicParsing -TimeoutSec 10; Ok "El portal responde y el reloj (/reloj) está disponible (HTTP $($h.StatusCode))." }
catch { Aviso "El portal prendió pero /reloj no respondió: $($_.Exception.Message)" }

Write-Host ""
Write-Host "Listo. Faltan los pasos manuales:" -ForegroundColor Cyan
Write-Host "  1) Entrar al portal > Cronos > Grupos y proyectos: sumar a Julieta, Luca y a Ingeniería al grupo 'Ingeniería de producto'."
Write-Host "  2) Panel 'Pedidos de Magnus' > 'Ver qué entraría' y comparar con la planilla; si coincide, 'Leer pedidos ahora'."
Write-Host "  3) Copiar el reloj (RelojCronos-win32-x64.zip) a cada PC. Ver reloj\README.md."
