<#
 Deja configurado que el vigilante prenda MAGNUS OCULTO en esta computadora (igual que prende el portal y n8n).
 PowerShell COMÚN (no hace falta administrador). No guarda ninguna contraseña: solo la ruta del programa.

 Para qué: los agentes y los avisos del portal leen datos de Magnus; si Magnus tiene que estar abierto en SERVELECFIN01 para que esos
 datos se actualicen, este arranque lo mantiene abierto sin ventanas a la vista. Antes de usarlo hay que confirmar con Softech si
 hace falta (ver docs/GUIA_OPERATIVA.md, módulo «Magnus oculto»).

 Uso:
   .\scripts\windows\configurar_magnus_oculto.ps1                       guarda la configuración con los valores de abajo
   .\scripts\windows\configurar_magnus_oculto.ps1 -Probar               además lo prende ahora y muestra qué ventanas abrió (sin ocultarlas)
   .\scripts\windows\configurar_magnus_oculto.ps1 -Quitar               apaga esta función (el vigilante deja de tocar Magnus)

 Valores por defecto: los que usa el acceso directo «Magnus_f» de la carpeta S:\Softech\Soft (programa Magnus_f.exe, sin argumentos).
 Si en esta computadora Magnus se abre de otra forma, cambiar -Exe y -Carpeta (clic derecho al acceso directo de Magnus > Propiedades).
#>
param(
    [string]$Exe = "S:\Softech\Soft\Magnus_f.exe",
    [string]$Carpeta = "S:\Softech\Soft",
    [string]$UnidadS = "S:",
    [string]$RecursoS = "",          # donde está la S: en la red (por ejemplo \\servidor\s). Vacío = ya está conectada o no hace falta conectarla
    [switch]$Probar,
    [switch]$Quitar
)
$ErrorActionPreference = "Stop"
$raiz = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$datos = Join-Path $raiz "backend\data"
New-Item -ItemType Directory -Force $datos | Out-Null
$archivo = Join-Path $datos "magnus_oculto.json"
if ($Quitar) { Remove-Item $archivo -ErrorAction SilentlyContinue; Write-Host "Listo: el vigilante ya no toca Magnus."; return }

if (-not (Test-Path "$UnidadS\")) {
    if ($RecursoS -ne "") { & net use $UnidadS $RecursoS /persistent:no | Out-Null }
}
if (-not (Test-Path $Exe)) { throw "No encuentro $Exe. Revisar que $UnidadS esté conectada (o pasar -RecursoS) y la ruta del programa." }
$conf = [ordered]@{
    activo = $true; exe = $Exe; carpeta = $Carpeta; proceso = [IO.Path]::GetFileNameWithoutExtension($Exe)
    unidad = $UnidadS; recurso = $RecursoS; espera_segundos = 20
}
($conf | ConvertTo-Json) | Set-Content -Path $archivo -Encoding UTF8
Write-Host "Configuración guardada en $archivo"
Write-Host "El vigilante prenderá $($conf.proceso) oculto la próxima vez que corra (cada 5 minutos)."

if ($Probar) {
    Write-Host "Prendiendo Magnus ahora para ver qué ventanas abre... (cerralo a mano cuando termines de mirar)"
    $p = Start-Process -FilePath $Exe -WorkingDirectory $Carpeta -PassThru
    Start-Sleep -Seconds 20
    Get-Process -Id $p.Id -ErrorAction SilentlyContinue | ForEach-Object { Write-Host ("Proceso {0} (id {1}) · ventana principal: '{2}'" -f $_.ProcessName, $_.Id, $_.MainWindowTitle) }
    Write-Host "Si Magnus muestra una pantalla de usuario/contraseña, NO se puede dejar oculto: ver la pregunta para Softech en docs/GUIA_OPERATIVA.md."
}
