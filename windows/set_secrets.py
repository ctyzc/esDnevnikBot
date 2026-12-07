"""Asks for the bot's secrets in small windows and stores them in
Windows Credential Manager (encrypted by Windows for your user account).

  python set_secrets.py              -> the 4 required secrets
  python set_secrets.py --missing    -> only the required ones that aren't set yet
  python set_secrets.py --calendar   -> Google Calendar id + service-account key file
  python set_secrets.py NAME [NAME]  -> only the given ones (e.g. to fix a typo)
"""
from __future__ import annotations

import json
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog

import secrets_store

REQUIRED = ["EDNEVNIK_USERNAME", "EDNEVNIK_PASSWORD", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"]
CALENDAR = ["GOOGLE_CALENDAR_ID", "GOOGLE_SERVICE_ACCOUNT_JSON"]
LABELS = {
    "EDNEVNIK_USERNAME": "Логин от moj.esdnevnik.rs",
    "EDNEVNIK_PASSWORD": "Пароль от moj.esdnevnik.rs",
    "TELEGRAM_BOT_TOKEN": "Токен бота от @BotFather (вида 123456:ABC...)",
    "TELEGRAM_CHAT_ID": "Твой Id от @userinfobot (число)",
    "GOOGLE_CALENDAR_ID": "Идентификатор календаря (вида ...@group.calendar.google.com)",
}
VISIBLE = {"EDNEVNIK_USERNAME", "TELEGRAM_CHAT_ID", "GOOGLE_CALENDAR_ID"}
TITLE = "eDnevnik бот"


def ask_key_file(root) -> str | None:
    """Returns the minified service-account JSON, or None if cancelled."""
    while True:
        path = filedialog.askopenfilename(
            parent=root, title="Выбери скачанный JSON-ключ сервисного аккаунта Google",
            filetypes=[("JSON-ключ", "*.json"), ("Все файлы", "*.*")])
        if not path:
            return None
        try:
            with open(path, encoding="utf-8") as f:
                info = json.load(f)
            if info.get("type") != "service_account" or not info.get("private_key") or not info.get("client_email"):
                raise ValueError
        except (OSError, ValueError):
            messagebox.showerror(TITLE, "Это не ключ сервисного аккаунта. Выбери JSON-файл, "
                                        "скачанный в Google Cloud (Keys → Add key → JSON).", parent=root)
            continue
        if messagebox.askyesno(TITLE, f"Ключ робота {info['client_email']} прочитан.\n\n"
                                      "Удалить скачанный файл ключа с компьютера? (Рекомендуется: "
                                      "копия уже будет в зашифрованном хранилище Windows.)", parent=root):
            try:
                os.remove(path)
            except OSError:
                messagebox.showwarning(TITLE, "Не получилось удалить файл — удали его вручную.", parent=root)
        return json.dumps(info, separators=(",", ":"))


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    names = args or (CALENDAR if "--calendar" in sys.argv else REQUIRED)
    if "--missing" in sys.argv:
        names = [n for n in names if not secrets_store.get(n)]
    if not names:
        return 0

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    for name in names:
        if name == "GOOGLE_SERVICE_ACCOUNT_JSON":
            value = ask_key_file(root)
        else:
            value = simpledialog.askstring(
                f"{TITLE} — {name}", LABELS.get(name, name) + ":",
                show=None if name in VISIBLE else "●", parent=root)
        if value is None:
            messagebox.showwarning(TITLE, f"Отменено на {name}.", parent=root)
            return 1
        value = value.strip()
        if value:
            secrets_store.set(name, value)
            print(f"✓ {name} сохранён")
    messagebox.showinfo(TITLE, "Секреты сохранены ✓", parent=root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
