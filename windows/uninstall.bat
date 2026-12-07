@echo off
chcp 65001 >nul
powershell -NoProfile -Command "Unregister-ScheduledTask -TaskName ednevnik-bot -Confirm:$false"
echo Бот отключён. Секреты можно удалить в Диспетчере учётных данных Windows (ednevnik-bot).
pause
