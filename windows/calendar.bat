@echo off
chcp 65001 >nul
echo == Шаг 1/3: обновляю бота ==
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
if errorlevel 1 goto end
echo.
echo == Шаг 2/3: подключение Google Календаря - сейчас появятся окна ==
"%LOCALAPPDATA%\ednevnik-bot\.venv\Scripts\python.exe" "%LOCALAPPDATA%\ednevnik-bot\set_secrets.py" --calendar
if errorlevel 1 goto end
echo.
echo == Шаг 3/3: проверка, подожди около минуты ==
powershell -NoProfile -Command "Start-ScheduledTask -TaskName ednevnik-bot; Start-Sleep 45; Get-Content $env:LOCALAPPDATA\ednevnik-bot\bot.log -Encoding UTF8 -Tail 4"
:end
echo.
pause
