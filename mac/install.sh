#!/bin/bash
# Installs (or updates) the bot on this Mac and schedules it with launchd.
# Run from the repository folder:  bash mac/install.sh
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$HOME/Library/Application Support/ednevnik-bot"
LABEL="local.ednevnik-bot"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$HOME/Library/Logs/ednevnik-bot.log"

# launchd jobs may not read ~/Documents, so the runtime copy lives in Application Support.
mkdir -p "$DEST/state" "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
rsync -a --delete --exclude __pycache__ "$REPO/bot/" "$DEST/bot/"
cp "$REPO/requirements.txt" "$REPO/mac/run.sh" "$DEST/"
chmod 700 "$DEST" "$DEST/state"

if [ ! -x "$DEST/.venv/bin/python" ]; then
  /usr/bin/python3 -m venv "$DEST/.venv"
fi
"$DEST/.venv/bin/python" -m pip install -q --disable-pip-version-check -r "$DEST/requirements.txt"

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array><string>/bin/bash</string><string>$DEST/run.sh</string></array>
  <key>StartCalendarInterval</key>
  <array>
    <dict><key>Hour</key><integer>8</integer><key>Minute</key><integer>0</integer></dict>
    <dict><key>Hour</key><integer>15</integer><key>Minute</key><integer>0</integer></dict>
    <dict><key>Hour</key><integer>21</integer><key>Minute</key><integer>0</integer></dict>
  </array>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict>
</plist>
EOF

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Installed. Log: $LOG"
