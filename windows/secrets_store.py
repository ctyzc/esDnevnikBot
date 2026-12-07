"""Thin wrapper over Windows Credential Manager / macOS Keychain (via keyring).

A single credential holds at most ~1280 characters, which is too little for a
Google service-account key, so long values are split across several entries:
  NAME        -> "chunks:3"
  NAME#1..#3  -> the parts
"""
import sys

import keyring
import keyring.errors

if sys.platform == "win32":
    # Pin the backend: inside a PyInstaller .exe keyring's auto-discovery can
    # silently fall back to a "fail" backend.
    from keyring.backends import Windows as _win
    keyring.set_keyring(_win.WinVaultKeyring())
elif sys.platform == "darwin":
    from keyring.backends import macOS as _mac
    keyring.set_keyring(_mac.Keyring())

SERVICE = "ednevnik-bot"
CHUNK = 1000


def get(name: str) -> str:
    value = keyring.get_password(SERVICE, name) or ""
    if value.startswith("chunks:"):
        n = int(value.split(":", 1)[1])
        return "".join(keyring.get_password(SERVICE, f"{name}#{i}") or "" for i in range(1, n + 1))
    return value


def set(name: str, value: str) -> None:  # noqa: A001 - mirrors keyring's API
    delete(name)
    if len(value) <= CHUNK:
        keyring.set_password(SERVICE, name, value)
        return
    parts = [value[i:i + CHUNK] for i in range(0, len(value), CHUNK)]
    for i, part in enumerate(parts, 1):
        keyring.set_password(SERVICE, f"{name}#{i}", part)
    keyring.set_password(SERVICE, name, f"chunks:{len(parts)}")


def delete(name: str) -> None:
    old = keyring.get_password(SERVICE, name) or ""
    if old.startswith("chunks:"):
        for i in range(1, int(old.split(":", 1)[1]) + 1):
            try:
                keyring.delete_password(SERVICE, f"{name}#{i}")
            except keyring.errors.PasswordDeleteError:
                pass
    try:
        keyring.delete_password(SERVICE, name)
    except keyring.errors.PasswordDeleteError:
        pass
