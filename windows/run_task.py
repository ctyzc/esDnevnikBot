"""Started by Windows Task Scheduler (via pythonw.exe, so no console window pops up).

Reads secrets from Windows Credential Manager, runs one check, retries while
the network isn't up yet (e.g. right after the PC wakes), logs to bot.log.
"""
import os
import sys
import time
from datetime import datetime
from pathlib import Path


HERE = Path(__file__).resolve().parent
NAMES = ["EDNEVNIK_USERNAME", "EDNEVNIK_PASSWORD", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID",
         "GOOGLE_SERVICE_ACCOUNT_JSON", "GOOGLE_CALENDAR_ID"]

log = open(HERE / "bot.log", "a", encoding="utf-8", buffering=1)
sys.stdout = sys.stderr = log
print(f"--- {datetime.now():%Y-%m-%d %H:%M:%S}")

sys.path.insert(0, str(HERE))
import secrets_store  # noqa: E402

for name in NAMES:
    os.environ[name] = secrets_store.get(name)
os.environ["STATE_DIR"] = str(HERE / "state")
if "--demo" in sys.argv:
    os.environ["EDNEVNIK_DEMO"] = "1"

import requests  # noqa: E402
from bot import main as bot  # noqa: E402  (after STATE_DIR is set)

code = 3
for attempt in range(1, 6):
    try:
        code = bot.main()
    except (requests.ConnectionError, requests.Timeout) as e:
        print(f"No network ({type(e).__name__}), attempt {attempt}")
        code = 3
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else 1
    except Exception as e:  # keep the log free of data: type only
        print(f"Unexpected error: {type(e).__name__}")
        code = 1
    if code != 3:
        break
    time.sleep(60)
sys.exit(code)
