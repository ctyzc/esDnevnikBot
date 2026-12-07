@echo off
chcp 65001 >nul
echo Отправляю тестовое сообщение в Telegram...
"%LOCALAPPDATA%\ednevnik-bot\.venv\Scripts\python.exe" "%LOCALAPPDATA%\ednevnik-bot\run_task.py" --demo
powershell -NoProfile -Command "Get-Content $env:LOCALAPPDATA\ednevnik-bot\bot.log -Encoding UTF8 -Tail 3"
echo.
pause
