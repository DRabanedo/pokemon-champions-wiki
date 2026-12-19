<#
.SYNOPSIS
  Registra (o quita) la tarea programada DIARIA que mantiene la wiki al día.

.DESCRIPTION
  Crea la tarea "PokemonChampionsWikiUpdate" en el Programador de tareas de
  Windows: cada día a las 07:00 ejecuta scripts\scheduled_update.py con el
  pythonw.exe del venv (sin ventanas). Ese script actualiza todos los datos,
  prueba Showdown nuevo una vez por semana, pasa los tests, despliega SOLO si
  algo cambió, comprueba que la web publicada responde y deja el estado
  visible en la web (aviso para quien inicia sesión y detalle en /database).

  - Solo cuando el usuario ha iniciado sesión (no guarda contraseñas).
  - Si el PC estaba apagado a esa hora, se ejecuta en cuanto sea posible.
  - Solo con red; si falla por un corte, reintenta 2 veces cada 30 min.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\install_scheduled_task.ps1
  powershell -ExecutionPolicy Bypass -File scripts\install_scheduled_task.ps1 -At 06:30
  powershell -ExecutionPolicy Bypass -File scripts\install_scheduled_task.ps1 -RunNow
  powershell -ExecutionPolicy Bypass -File scripts\install_scheduled_task.ps1 -Uninstall
#>
param(
    [switch]$Uninstall,
    [string]$At = "07:00",   # hora diaria (HH:mm)
    [switch]$RunNow          # lanzarla una vez justo después de registrarla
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
$Python = Join-Path $Root "venv\Scripts\pythonw.exe"
if (-not (Test-Path $Python)) { $Python = Join-Path $Root "venv\Scripts\python.exe" }
$Script = Join-Path $Root "scripts\scheduled_update.py"
if (-not (Test-Path $Python)) { throw "No se encuentra el Python del venv en $Root\venv (crea el venv primero)." }
if (-not (Test-Path $Script)) { throw "No se encuentra $Script." }
if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    Write-Warning "Node.js no está en el PATH: la actualización de Pokémon Showdown fallará."
}
$Token = Join-Path $Root ".pa_api_token"
if (-not ($env:PA_API_TOKEN -or (Test-Path $Token))) {
    Write-Warning "No hay token de PythonAnywhere (.pa_api_token): la tarea actualizará pero no podrá publicar."
}

$Action = New-ScheduledTaskAction -Execute $Python -Argument "`"$Script`"" -WorkingDirectory $Root
$Trigger = New-ScheduledTaskTrigger -Daily -At $At
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RunOnlyIfNetworkAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Hours 3) `
    -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 30) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
# LogonType Interactive = solo cuando el usuario ha iniciado sesión (sin guardar contraseña).
$Principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger `
    -Settings $Settings -Principal $Principal -Force `
    -Description "Actualiza datos, prueba, despliega si hay cambios y comprueba la wiki de Pokemon Champions" | Out-Null

Write-Host "Tarea '$TaskName' registrada: cada día a las $At -> $Python `"$Script`""
Write-Host "Logs en $Root\logs; estado en la web (/database). Para quitarla: -Uninstall."
if ($RunNow) {
    Start-ScheduledTask -TaskName $TaskName
    Write-Host "Lanzada ahora; sigue el log más reciente en $Root\logs."
}
