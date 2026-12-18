<#
 Hace que Chrome y Edge traten http://servelecfin01:8000 como página «segura», que es lo que necesita el reloj flotante (la ventanita que queda siempre encima).
 Es lo mismo que el ajuste «unsafely-treat-insecure-origin-as-secure» de chrome://flags, pero para todos los usuarios de la PC y sin entrar a ningún menú del navegador.
 PowerShell COMO ADMINISTRADOR, una sola vez en cada PC (si la oficina usa dominio, Airsat lo puede cargar por Directiva de grupo con la política
 «Origins or hostname patterns for which restrictions on insecure origins should not apply», y no hace falta correr esto).
 Solo escribe en la lista OverrideSecurityRestrictionsOnInsecureOrigin de Chrome y de Edge (HKLM\SOFTWARE\Policies); no toca ninguna otra política ni ajuste.
 Si ya había otras direcciones en esa lista, las deja como están. Para sacarlo:  -Quitar
 Escrito el 10/12/2026 fuera de la oficina: SIN PROBAR todavía en Windows. Probarlo primero en una sola PC.
#>
param([string]$Direccion = "http://servelecfin01:8000", [switch]$Quitar)
$ErrorActionPreference = "Stop"
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) { throw "Abrir PowerShell con 'Ejecutar como administrador' y volver a correr esto." }
$dir = $Direccion.Trim().TrimEnd('/')
if ($dir -notmatch '^https?://[^/\s]+$') { throw "La dirección tiene que ser de la forma http://servidor:8000 (sin nada después del puerto). Recibí: $Direccion" }
$navegadores = @(
    @{ Nombre = "Google Chrome";  Ruta = "HKLM:\SOFTWARE\Policies\Google\Chrome\OverrideSecurityRestrictionsOnInsecureOrigin" },
    @{ Nombre = "Microsoft Edge"; Ruta = "HKLM:\SOFTWARE\Policies\Microsoft\Edge\OverrideSecurityRestrictionsOnInsecureOrigin" }
)
foreach ($n in $navegadores) {
    $ruta = $n.Ruta
    $actuales = @{}
    if (Test-Path $ruta) {
        $clave = Get-Item $ruta
        foreach ($nombre in $clave.GetValueNames()) { $actuales[$nombre] = [string]$clave.GetValue($nombre) }
    }
    $mias = @($actuales.Keys | Where-Object { $actuales[$_].Trim().TrimEnd('/') -eq $dir })
    if ($Quitar) {
        foreach ($m in $mias) { Remove-ItemProperty -Path $ruta -Name $m }
        if ($mias.Count) { Write-Host ("{0}: quitada {1}." -f $n.Nombre, $dir) } else { Write-Host ("{0}: no estaba cargada." -f $n.Nombre) }
    }
    elseif ($mias.Count) {
        Write-Host ("{0}: ya estaba cargada ({1})." -f $n.Nombre, $dir)
    }
    else {
        if (-not (Test-Path $ruta)) { New-Item -Path $ruta -Force | Out-Null }
        $libre = 1
        while ($actuales.ContainsKey([string]$libre)) { $libre++ }
        New-ItemProperty -Path $ruta -Name ([string]$libre) -Value ($dir + "/") -PropertyType String -Force | Out-Null
        Write-Host ("{0}: cargada {1} (entrada {2})." -f $n.Nombre, $dir, $libre)
    }
}
Write-Host ""
if ($Quitar) { Write-Host "Listo. Cerrar todas las ventanas de Chrome y Edge (también el ícono junto al reloj de Windows) y abrirlos de nuevo." }
else {
    Write-Host "Listo. Falta UN paso: cerrar TODAS las ventanas de Chrome y Edge (también el ícono junto al reloj de Windows) y abrirlos de nuevo."
    Write-Host "Para comprobarlo: en Chrome escribir chrome://policy y buscar OverrideSecurityRestrictionsOnInsecureOrigin (tiene que mostrar $dir/)."
    Write-Host "Después entrar al portal con Ctrl+F5 y tocar «Reloj flotante». Si el navegador muestra «Administrado por tu organización», es normal."
}
