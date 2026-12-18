<#
 Crea la tarea programada «SERVPORT vigilante»: prende el portal (y n8n si está instalado) al arrancar la computadora,
 oculto, y cada 5 minutos revisa que siga prendido; si se cayó, lo vuelve a prender. PowerShell COMO ADMINISTRADOR.

 Dos formas:
   CON CLAVE (recomendada):  .\scripts\windows\tarea_vigilante.ps1
       Corre aunque nadie haya iniciado sesión (por ejemplo después de un corte de luz) y no se apaga si alguien
       cierra la sesión. Pide UNA vez la contraseña de la cuenta (no queda guardada en ningún archivo).
   SIN CLAVE:                .\scripts\windows\tarea_vigilante.ps1 -SinClave
       Para una cuenta sin contraseña. Solo funciona mientras esa cuenta tenga la sesión iniciada.

   -Cuenta "SERVELECFIN01\Usuario"   cuenta con la que corre (por defecto: la de esta sesión)
   -Quitar                           borra la tarea
#>
param([string]$Cuenta = "", [switch]$SinClave, [switch]$Quitar)
$ErrorActionPreference = "Stop"
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) { throw "Abrir PowerShell con 'Ejecutar como administrador' y volver a correr esto." }
$nombre = "SERVPORT vigilante"
$viejo = "INGENIA vigilante"      # nombre anterior del proyecto: si existe, se reemplaza por la tarea nueva
if ($Quitar) {
    Unregister-ScheduledTask -TaskName $nombre -Confirm:$false -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $viejo -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Tarea '$nombre' eliminada."; return
}
if ($Cuenta -eq "") { $Cuenta = "$env:COMPUTERNAME\$env:USERNAME" }
$vbs = Join-Path $PSScriptRoot "vigilar_oculto.vbs"
if (-not (Test-Path $vbs)) { throw "No encuentro $vbs" }

$accion = New-ScheduledTaskAction -Execute "wscript.exe" -Argument "`"$vbs`""
$cada5 = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650)
$ajustes = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
Unregister-ScheduledTask -TaskName $nombre -Confirm:$false -ErrorAction SilentlyContinue
if (Get-ScheduledTask -TaskName $viejo -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $viejo -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Se reemplazó la tarea anterior '$viejo'."
}

if ($SinClave) {
    $inicio = New-ScheduledTaskTrigger -AtLogOn -User $Cuenta
    $quien = New-ScheduledTaskPrincipal -UserId $Cuenta -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $nombre -Action $accion -Trigger @($inicio, $cada5) -Settings $ajustes -Principal $quien | Out-Null
} else {
    $inicio = New-ScheduledTaskTrigger -AtStartup
    $cred = Get-Credential -UserName $Cuenta -Message "Contraseña de $Cuenta (la de Windows, no el PIN)"
    $clave = $cred.GetNetworkCredential().Password
    if ($clave -eq "") { throw "La cuenta no tiene contraseña: usar -SinClave, o ponerle contraseña a la cuenta y volver a correr esto." }
    Register-ScheduledTask -TaskName $nombre -Action $accion -Trigger @($inicio, $cada5) -Settings $ajustes `
        -User $Cuenta -Password $clave -RunLevel Limited -ErrorAction SilentlyContinue | Out-Null
    $clave = $null
}
if (-not (Get-ScheduledTask -TaskName $nombre -ErrorAction SilentlyContinue)) {
    throw "No se pudo crear la tarea. Lo más común: la contraseña de $Cuenta está mal. No se creó nada; corregir y volver a correr."
}
Write-Host "Tarea '$nombre' creada para $Cuenta."
Write-Host "Para probarla ya:   Start-ScheduledTask -TaskName '$nombre'   y después mirar backend\data\vigilante.log"
