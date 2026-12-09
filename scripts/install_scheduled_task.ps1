<#
.SYNOPSIS
  Registra (o quita) la tarea programada semanal de actualización de la wiki.

.DESCRIPTION
  Crea la tarea "PokemonChampionsWikiUpdate" en el Programador de tareas de
  Windows: cada lunes a las 07:00 ejecuta el Python del venv sobre
  scripts\scheduled_update.py, solo cuando el usuario ha iniciado sesión.
  Si el PC está apagado a esa hora, se ejecuta en cuanto sea posible.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\install_scheduled_task.ps1
  powershell -ExecutionPolicy Bypass -File scripts\install_scheduled_task.ps1 -Full
  powershell -ExecutionPolicy Bypass -File scripts\install_scheduled_task.ps1 -Uninstall
#>
param(
    [switch]$Uninstall,
    [switch]$Full   # usa la descarga completa de PokeAPI en vez de --skip-full-pokemon
)

$TaskName = "PokemonChampionsWikiUpdate"

if ($Uninstall) {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "Tarea '$TaskName' eliminada."
    } else {
        Write-Host "La tarea '$TaskName' no existe."
    }
    return
}

$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root "venv\Scripts\python.exe"
$Script = Join-Path $Root "scripts\scheduled_update.py"
if (-not (Test-Path $Python)) { throw "No se encuentra $Python (crea el venv primero)." }
if (-not (Test-Path $Script)) { throw "No se encuentra $Script." }

$Arguments = "`"$Script`""
if ($Full) { $Arguments += " --full" }

$Action = New-ScheduledTaskAction -Execute $Python -Argument $Arguments -WorkingDirectory $Root
$Trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday -At 7:00AM
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 3)
# LogonType Interactive = solo cuando el usuario ha iniciado sesión (sin guardar contraseña).
$Principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger `
    -Settings $Settings -Principal $Principal -Force `
    -Description "Actualiza datos, ejecuta tests y despliega la wiki de Pokemon Champions" | Out-Null

Write-Host "Tarea '$TaskName' registrada: lunes 07:00, $Python $Arguments"
Write-Host "Logs en $Root\logs. Para quitarla: -Uninstall."
