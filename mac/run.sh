#!/bin/bash
# Started by launchd at 8:00 / 15:00 / 21:00, on wake after a missed run, and at login.
# Reads secrets from the Keychain and runs one check, retrying if the network isn't up yet.
set -u
HOME_DIR="$HOME/Library/Application Support/ednevnik-bot"
SERVICE="ednevnik-bot"
cd "$HOME_DIR" || exit 1

secret() { security find-generic-password -s "$SERVICE" -a "$1" -w 2>/dev/null; }
for name in EDNEVNIK_USERNAME EDNEVNIK_PASSWORD TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID GOOGLE_SERVICE_ACCOUNT_JSON GOOGLE_CALENDAR_ID; do
  export "$name=$(secret "$name")"
done
export STATE_DIR="$HOME_DIR/state"

echo "--- $(date '+%Y-%m-%d %H:%M:%S')"
for attempt in 1 2 3 4 5; do
  "$HOME_DIR/.venv/bin/python" -W ignore -m bot.main
  code=$?
  [ $code -ne 3 ] && exit $code
  echo "No network (attempt $attempt), retrying in 60s..."
  sleep 60
done
exit 3
