# Installs (or updates) the bot on this Windows PC and schedules it.
# Start it with windows\install.bat (double-click) — no admin rights needed.
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$Repo = Split-Path -Parent $PSScriptRoot
$Dest = Join-Path $env:LOCALAPPDATA "ednevnik-bot"
$TaskName = "ednevnik-bot"

Write-Host "== eDnevnik бот: установка ==" -ForegroundColor Cyan

# 1. Python ("py" launcher from python.org, or "python" on PATH)
$pyExe = $null; $pyArgs = @()
if (Get-Command py -ErrorAction SilentlyContinue) {
    $ok = & py -3 -c "import sys; print(sys.version_info >= (3, 9))" 2>$null
    if ($ok -eq "True") { $pyExe = "py"; $pyArgs = @("-3") }
}
if (-not $pyExe -and (Get-Command python -ErrorAction SilentlyContinue)) {
    $ok = & python -c "import sys; print(sys.version_info >= (3, 9))" 2>$null
    if ($ok -eq "True") { $pyExe = "python" }
}
if (-not $pyExe) {
    Write-Host "Python не найден. Установи его с https://www.python.org/downloads/ (галочка 'Add python.exe to PATH') и запусти install.bat снова." -ForegroundColor Red
    exit 1
}

# 2. Copy the bot next to its own Python environment
New-Item -ItemType Directory -Force -Path $Dest, (Join-Path $Dest "state") | Out-Null
$botDest = Join-Path $Dest "bot"
if (Test-Path $botDest) { Remove-Item -Recurse -Force $botDest }
Copy-Item -Recurse (Join-Path $Repo "bot") $botDest
Copy-Item (Join-Path $Repo "requirements.txt"), (Join-Path $PSScriptRoot "run_task.py"), (Join-Path $PSScriptRoot "set_secrets.py"), (Join-Path $PSScriptRoot "secrets_store.py") $Dest -Force

$venvPy = Join-Path $Dest ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    Write-Host "Создаю окружение Python..."
    & $pyExe @pyArgs -m venv (Join-Path $Dest ".venv")
}
Write-Host "Устанавливаю зависимости..."
& $venvPy -m pip install -q --disable-pip-version-check -r (Join-Path $Dest "requirements.txt")
if ($LASTEXITCODE -ne 0) { Write-Host "Не удалось установить зависимости." -ForegroundColor Red; exit 1 }

# 3. Secrets (asks only for the missing ones)
Write-Host "Проверяю секреты (если чего-то нет, появится окно)..."
& $venvPy (Join-Path $Dest "set_secrets.py") --missing
if ($LASTEXITCODE -ne 0) { Write-Host "Секреты не введены — установка остановлена." -ForegroundColor Red; exit 1 }

# 4. Scheduled task: 8:00, 15:00, 21:00 + at logon; runs a missed start as soon as possible
$pythonw = Join-Path $Dest ".venv\Scripts\pythonw.exe"
$action = New-ScheduledTaskAction -Execute $pythonw -Argument ('"' + (Join-Path $Dest "run_task.py") + '"') -WorkingDirectory $Dest
$me = "$env:USERDOMAIN\$env:USERNAME"
$triggers = @(
    (New-ScheduledTaskTrigger -Daily -At "08:00"),
    (New-ScheduledTaskTrigger -Daily -At "15:00"),
    (New-ScheduledTaskTrigger -Daily -At "21:00"),
    (New-ScheduledTaskTrigger -AtLogOn -User $me)
)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 15) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $me -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $triggers -Settings $settings -Principal $principal `
    -Description "eDnevnik → Telegram (8:00, 15:00, 21:00)" -Force | Out-Null

# 5. First check right now
$log = Join-Path $Dest "bot.log"
$before = if (Test-Path $log) { (Get-Content $log -Encoding UTF8).Count } else { 0 }
Write-Host "Запускаю первую проверку..."
Start-ScheduledTask -TaskName $TaskName
for ($i = 0; $i -lt 40; $i++) {
    Start-Sleep -Seconds 3
    if ((Get-ScheduledTask -TaskName $TaskName).State -ne "Running" -and $i -gt 1) { break }
}
if (Test-Path $log) { Get-Content $log -Encoding UTF8 | Select-Object -Skip $before | Write-Host }
Write-Host ""
Write-Host "Готово! Бот будет проверять дневник в 8:00, 15:00 и 21:00." -ForegroundColor Green
Write-Host "Лог: $log"
