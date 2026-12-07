#!/bin/bash
# Same as set-secrets.sh, but asks for each value in a macOS dialog window.
#   bash mac/set-secrets-gui.sh              -> the 4 required secrets
#   bash mac/set-secrets-gui.sh NAME [NAME]  -> only the given ones
set -u
SERVICE="ednevnik-bot"
names=("$@")
[ ${#names[@]} -eq 0 ] && names=(EDNEVNIK_USERNAME EDNEVNIK_PASSWORD TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID)

label() {
  case "$1" in
    EDNEVNIK_USERNAME) echo "Логин от moj.esdnevnik.rs" ;;
    EDNEVNIK_PASSWORD) echo "Пароль от moj.esdnevnik.rs" ;;
    TELEGRAM_BOT_TOKEN) echo "Токен бота от @BotFather (вида 123456:ABC...)" ;;
    TELEGRAM_CHAT_ID) echo "Твой Id от @userinfobot (число)" ;;
    *) echo "$1" ;;
  esac
}

for name in "${names[@]}"; do
  hidden=""
  [ "$name" != "EDNEVNIK_USERNAME" ] && [ "$name" != "TELEGRAM_CHAT_ID" ] && hidden="with hidden answer"
  value=$(osascript -e "text returned of (display dialog \"$(label "$name")\" with title \"eDnevnik бот — $name\" default answer \"\" $hidden buttons {\"Отмена\", \"Сохранить\"} default button \"Сохранить\" cancel button \"Отмена\")" 2>/dev/null) || { echo "Отменено на $name."; exit 1; }
  value="$(printf '%s' "$value" | tr -d '\r\n')"
  if [ -z "$value" ]; then
    echo "Пусто, пропускаю $name."
    continue
  fi
  if security add-generic-password -U -s "$SERVICE" -a "$name" -w "$value" >/dev/null; then
    echo "✓ $name сохранён в Связке ключей"
  else
    echo "✗ Не удалось сохранить $name"
  fi
  unset value
done
osascript -e 'display notification "Секреты сохранены" with title "eDnevnik бот"' 2>/dev/null
echo "Готово."
