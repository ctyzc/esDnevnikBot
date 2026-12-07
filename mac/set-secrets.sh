#!/bin/bash
# Stores the bot's secrets in the macOS login Keychain (encrypted).
# Input is hidden; values never touch a file or the shell history.
#   bash mac/set-secrets.sh              -> the 4 required secrets
#   bash mac/set-secrets.sh NAME [NAME]  -> only the given ones (e.g. to fix a typo)
set -u
SERVICE="ednevnik-bot"
names=("$@")
[ ${#names[@]} -eq 0 ] && names=(EDNEVNIK_USERNAME EDNEVNIK_PASSWORD TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID)

for name in "${names[@]}"; do
  echo
  echo "=== $name ==="
  read -r -s -p "Вставь значение и нажми Enter (текст не виден): " value
  echo
  if [ -z "$value" ]; then
    echo "Пусто, пропускаю $name."
    continue
  fi
  # -U updates an existing item. The value is passed as an argument, so for a
  # fraction of a second it is visible to `ps` on this Mac only.
  if security add-generic-password -U -s "$SERVICE" -a "$name" -w "$value" >/dev/null; then
    echo "✓ $name сохранён в Связке ключей"
  else
    echo "✗ Не удалось сохранить $name"
  fi
  unset value
done
echo
echo "Готово. Вернись в чат."
