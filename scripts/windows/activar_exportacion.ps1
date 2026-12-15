<#
 Prende en ESTA PC la exportación a Excel de las filas naranja (Ingeniería) y amarillas (Abastecimiento) de las listas de materiales,
 leyendo desde Z:\Doc_Productos. Hace, en orden:
   1. Comprueba que Z:\Doc_Productos se vea desde esta ventana (si no, intenta conectar Z: y, si no puede, se detiene sin tocar nada).
   2. Hace una copia de backend\.env y ajusta: DOCS_ROOT=Z:\Doc_Productos, comenta LINK_MAP, EXPORTAR_LISTAS=1 y READ_ONLY=1.
   3. Cierra el portal si está prendido (puerto 8000).
   4. Hace un recorrido nuevo de las carpetas de Z: (solo lectura; tarda varios minutos) para que el Excel tenga las filas naranja y amarillas.
   5. Prende el portal de nuevo, oculto, y abre http://localhost:8000
 Se corre en PowerShell COMÚN (no como administrador: una ventana de administrador no ve Z:), desde cualquier carpeta:
      Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
      C:\servport\scripts\windows\activar_exportacion.ps1
 Opciones:
   -SinRecorrer    no hace el recorrido (después hay que apretar «Actualizar recorrido» en la pantalla; tarda lo mismo)
   -ConEscritura   no pone READ_ONLY=1 (el portal podría aplicar cambios en Z:; no se recomienda para probar)
   -Unidad / -Recurso   por si Z: hay que conectarla a mano (por defecto Z: -> \\CBA01-SRV-M01\Servelec)
 Para volver atrás: copiar backend\.env.antes_de_exportar_<fecha> encima de backend\.env y reiniciar el portal.
#>
param([switch]$SinRecorrer, [switch]$ConEscritura, [string]$Unidad = "Z:", [string]$Recurso = "\\CBA01-SRV-M01\Servelec", [int]$Puerto = 8000)
$ErrorActionPreference = "Stop"
$raiz = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$back = Join-Path $raiz "backend"
$envf = Join-Path $back ".env"
$py = Join-Path $back ".venv\Scripts\python.exe"
$docs = "$Unidad\Doc_Productos"

function Paso($t) { Write-Host "`n== $t" -ForegroundColor Cyan }
function Parar($t) { Write-Host "`nNo se hizo ningún cambio: $t" -ForegroundColor Red; exit 1 }

# ---- 0. controles
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if ($admin) { Parar "esta ventana es de administrador y no ve la unidad Z:. Cerrala y abrí un PowerShell común." }
if (-not (Test-Path $envf)) { Parar "no existe $envf" }
if (-not (Test-Path $py)) { Parar "no existe $py (falta el entorno virtual: .\scripts\windows\instalar_portal.ps1)" }
if (-not (Select-String -Path (Join-Path $back "app\exportar_listas.py") -Pattern "EXPORTAR_LISTAS" -Quiet -ErrorAction SilentlyContinue)) {
    Parar "este código todavía no tiene la exportación. Primero:  cd $raiz ; git pull"
}

# ---- 1. Z:
Paso "1/5  Comprobando $docs"
if (-not (Test-Path "$docs\")) {
    Write-Host "No veo $docs; intento conectar $Unidad a $Recurso …"
    $ErrorActionPreference = "Continue"                                  # en PowerShell 5.1 el 2>&1 de un programa externo corta el script si está en Stop
    & net use $Unidad $Recurso /persistent:no 2>&1 | Out-Host
    $ErrorActionPreference = "Stop"
}
if (-not (Test-Path "$docs\")) { Parar "$docs no se ve desde esta ventana. Abrí la unidad Z: en el Explorador, o conectala con:  net use Z: $Recurso" }
$n = @(Get-ChildItem $docs -Directory -ErrorAction SilentlyContinue).Count
Write-Host "Se ve. Tiene $n carpetas en el primer nivel."

# ---- 2. .env
Paso "2/5  Ajustando backend\.env"
$copia = "$envf.antes_de_exportar_{0:yyyy-MM-dd_HHmm}" -f (Get-Date)
Copy-Item $envf $copia
Write-Host "Copia de seguridad: $copia"
$utf8 = New-Object System.Text.UTF8Encoding($false)
$texto = [IO.File]::ReadAllText($envf, $utf8)
$nl = if ($texto.Contains("`r`n")) { "`r`n" } else { "`n" }
$sal = New-Object System.Collections.Generic.List[string]
$hayExp = $false; $hayRO = $false; $hayDocs = $false
foreach ($l in ($texto -split "`r?`n")) {
    if ($l -match '^\s*DOCS_ROOT\s*=') {
        if (-not $hayDocs) { $sal.Add("DOCS_ROOT=$docs"); $hayDocs = $true }
        if ($l.Trim() -ne "DOCS_ROOT=$docs") { $sal.Add("# (antes) $l") }
    }
    elseif ($l -match '^\s*LINK_MAP\s*=') { $sal.Add("# (antes, ya no hace falta: se lee $Unidad directo) $l") }
    elseif ($l -match '^\s*EXPORTAR_LISTAS\s*=') { $sal.Add("EXPORTAR_LISTAS=1"); $hayExp = $true }
    elseif ($l -match '^\s*READ_ONLY\s*=') {
        if ($ConEscritura) { $sal.Add("READ_ONLY=0") } else { $sal.Add("READ_ONLY=1") }
        $hayRO = $true
    }
    else { $sal.Add($l) }
}
while ($sal.Count -gt 0 -and $sal[$sal.Count - 1] -eq "") { $sal.RemoveAt($sal.Count - 1) }
if (-not $hayDocs) { $sal.Add(""); $sal.Add("DOCS_ROOT=$docs") }
if (-not $hayExp) { $sal.Add(""); $sal.Add("# Exportar a Excel las filas naranja/amarillas de las listas (solo en esta PC por ahora)"); $sal.Add("EXPORTAR_LISTAS=1") }
if (-not $hayRO) {
    $sal.Add("# Solo lectura mientras se apunta a la carpeta real Z: (sacar esta línea para poder aplicar cambios)")
    $sal.Add($(if ($ConEscritura) { "READ_ONLY=0" } else { "READ_ONLY=1" }))
}
[IO.File]::WriteAllText($envf, (($sal -join $nl) + $nl), $utf8)
Get-Content $envf | Where-Object { $_ -match '^(DOCS_ROOT|EXPORTAR_LISTAS|READ_ONLY)=' } | ForEach-Object { Write-Host "  $_" }

# ---- 3. cerrar el portal
Paso "3/5  Cerrando el portal si está prendido (puerto $Puerto)"
$escucha = Get-NetTCPConnection -LocalPort $Puerto -State Listen -ErrorAction SilentlyContinue
if ($escucha) {
    foreach ($pid_ in ($escucha | Select-Object -ExpandProperty OwningProcess -Unique)) {
        $proc = Get-Process -Id $pid_ -ErrorAction SilentlyContinue
        if ($proc -and $proc.ProcessName -match 'python|uvicorn') { Stop-Process -Id $pid_ -Force; Write-Host "Cerrado: $($proc.ProcessName) ($pid_)" }
        else { Write-Host "El puerto $Puerto lo usa $($proc.ProcessName) ($pid_): no lo cierro." -ForegroundColor Yellow }
    }
    Start-Sleep -Seconds 2
} else { Write-Host "No estaba prendido." }
if (Get-ScheduledTask -TaskName "SERVPORT vigilante" -ErrorAction SilentlyContinue) {
    Write-Host "Ojo: existe la tarea «SERVPORT vigilante» en esta PC; si el portal se reinicia solo, lo hace desde otra sesión." -ForegroundColor Yellow
}

# ---- 4. recorrido de Z:
if ($SinRecorrer) {
    Paso "4/5  Recorrido saltado (-SinRecorrer): al abrir la pantalla, apretá «Actualizar recorrido»"
} else {
    Paso "4/5  Recorriendo $docs (solo lectura). Tarda varios minutos: no cierres la ventana…"
    Set-Location $back
    $t0 = Get-Date
    $codigo = "from app import zstats; d = zstats.escanear_ahora(); print('Carpetas:', d['total_carpetas'], '| segundos:', d['segundos'], '| incompleto:', d['incompleto'])"
    & $py -c $codigo
    if ($LASTEXITCODE -ne 0) { Write-Host "El recorrido falló (código $LASTEXITCODE). Sigo igual: se puede repetir desde la pantalla." -ForegroundColor Yellow }
    else { Write-Host ("Listo en {0:N0} s." -f ((Get-Date) - $t0).TotalSeconds) }
}

# ---- 5. prender el portal
Paso "5/5  Prendiendo el portal (oculto, solo para esta PC)"
$ini = Join-Path $PSScriptRoot "iniciar_portal.ps1"
Start-Process powershell -WindowStyle Hidden -ArgumentList @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$ini`"", "-SoloEstaPC", "-Puerto", $Puerto)
$ok = $false
for ($i = 0; $i -lt 30 -and -not $ok; $i++) {
    Start-Sleep -Seconds 1
    $ok = [bool](Get-NetTCPConnection -LocalPort $Puerto -State Listen -ErrorAction SilentlyContinue)
}
if (-not $ok) { Write-Host "El portal no respondió en 30 s. Mirá backend\data\portal_errores.log" -ForegroundColor Red; exit 1 }
Write-Host "Portal prendido." -ForegroundColor Green
Start-Process "http://localhost:$Puerto/#/listas-colores"
Write-Host "`nListo. En «Control» → «Listas: naranja y amarillo» están los botones de descarga." -ForegroundColor Green
