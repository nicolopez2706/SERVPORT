<#
 Vigilante del portal (y de n8n si está instalado). Lo ejecuta la tarea programada «SERVPORT vigilante» al prender la
 computadora y cada 5 minutos. Si el portal no está prendido, lo prende OCULTO (sin ventanas); si ya está, no hace nada.
 Antes conecta la unidad de red (Z:) si falta: el portal lee las planillas desde ahí.

 Se puede correr a mano para probar:  .\scripts\windows\vigilar_portal.ps1
 Lo que hace queda anotado en backend\data\vigilante.log
#>
param([string]$Unidad = "Z:", [string]$Recurso = "\\CBA01-SRV-M01\Servelec", [int]$Puerto = 8000, [int]$PuertoN8n = 5678)
$ErrorActionPreference = "Continue"
$raiz = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$back = Join-Path $raiz "backend"
$datos = Join-Path $back "data"
New-Item -ItemType Directory -Force $datos | Out-Null
$registro = Join-Path $datos "vigilante.log"

function Anotar($texto) {
    $linea = "{0:dd/MM/yyyy HH:mm:ss}  {1}" -f (Get-Date), $texto
    Add-Content -Path $registro -Value $linea -Encoding UTF8
    $todo = @(Get-Content $registro -ErrorAction SilentlyContinue)
    if ($todo.Count -gt 1000) { $todo[-500..-1] | Set-Content $registro -Encoding UTF8 }     # que no crezca sin fin
}

function Escuchando($p) {
    return [bool](Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue)
}

# Unidad de red. Cada sesión de Windows tiene sus propias unidades y cada vez que corre la tarea es una sesión nueva
# (sin ventanas): se conecta solo cuando hay que prender algo, porque lo que se prende la usa desde esta sesión.
function Conectar-Unidad {
    if (Test-Path "$Unidad\") { return }
    $salida = & net use $Unidad $Recurso /persistent:no 2>&1
    if (Test-Path "$Unidad\") { Anotar "Unidad $Unidad conectada a $Recurso." }
    else { Anotar "No se pudo conectar $Unidad a $Recurso : $salida" }
}

# Portal
if (Escuchando $Puerto) {
    # ya está prendido: nada que hacer (no se anota para no llenar el registro cada 5 minutos)
} else {
    Conectar-Unidad
    $iniciar = Join-Path $PSScriptRoot "iniciar_portal.ps1"
    Start-Process -FilePath "powershell.exe" -WindowStyle Hidden -WorkingDirectory $back `
        -ArgumentList @("-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", "`"$iniciar`"", "-Puerto", $Puerto)
    Start-Sleep -Seconds 20
    if (Escuchando $Puerto) { Anotar "Portal prendido (puerto $Puerto)." }
    else { Anotar "Se intentó prender el portal pero todavía no responde. Ver backend\data\portal_errores.log" }
}

# n8n, solo si está instalado en esta computadora
$n8n = Get-Command n8n -ErrorAction SilentlyContinue
if ($n8n -and -not (Escuchando $PuertoN8n)) {
    Conectar-Unidad
    $env:NODES_EXCLUDE = "[]"                       # n8n 2.x: necesario para que el nodo Execute Command ejecute Python
    $logN8n = Join-Path $datos "n8n.log"
    Start-Process -FilePath "cmd.exe" -WindowStyle Hidden -WorkingDirectory $raiz `
        -ArgumentList @("/c", "n8n start > `"$logN8n`" 2>&1")
    Start-Sleep -Seconds 30
    if (Escuchando $PuertoN8n) { Anotar "n8n prendido (puerto $PuertoN8n)." }
    else { Anotar "Se intentó prender n8n pero todavía no responde. Ver backend\data\n8n.log" }
}
