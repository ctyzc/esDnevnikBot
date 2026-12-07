#!/bin/bash
# Asks for the Telegram bot token in a macOS dialog and stores it as the GitHub
# secret FRIEND_BOT_TOKEN (used to build eDnevnikBot.exe). The value never
# appears on screen, in files or in shell history.
set -eu
t=$(osascript -e 'text returned of (display dialog "Токен твоего Telegram-бота от @BotFather (вида 123456:ABC...). Он будет вшит в eDnevnikBot.exe для друзей." with title "eDnevnik бот — токен" default answer "" with hidden answer buttons {"Отмена", "Сохранить"} default button "Сохранить" cancel button "Отмена")')
printf '%s' "$t" | ~/.local/bin/gh secret set FRIEND_BOT_TOKEN  # run from the repo folder
unset t
echo "Готово. Вернись в чат."
