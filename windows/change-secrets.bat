@echo off
chcp 65001 >nul
"%LOCALAPPDATA%\ednevnik-bot\.venv\Scripts\python.exe" "%LOCALAPPDATA%\ednevnik-bot\set_secrets.py" %*
pause
