"""Lets several computers run the bot for the same chat without double notifications.

The shared memory is one pinned service message in the Telegram chat itself: it
lists short codes of notifications that were already sent. A computer skips
whatever is listed there. Nothing is created unless the person turns it on
(enable()); other computers then notice the pinned message and join in.
"""
from __future__ import annotations

import re

from . import telegram

MARK = "📌 eDnevnik бот · синхронизация устройств"
NOTE = ("Служебное сообщение: по нему бот видит, что уже отправил другой твой компьютер, "
        "и не присылает то же самое дважды. Не удаляй и не открепляй его.")
CODE_LEN = 10
KEEP = 150  # most recent codes; 3 checks a day rarely produce more than a few
_code_re = re.compile(rf"\b[0-9a-f]{{{CODE_LEN}}}\b")


class SharedMemory:
    def __init__(self, token: str, chat_id: str) -> None:
        self.token, self.chat_id = token, chat_id
        self.message_id: int | None = None
        self.codes: list[str] = []
        self._dirty = False

    def _text(self) -> str:
        return f"{MARK}\n{NOTE}\n\n" + " ".join(self.codes[-KEEP:])

    def load(self) -> bool:
        """True if this chat has the pinned service message (sync is on)."""
        chat = telegram.api(self.token, "getChat", chat_id=self.chat_id)
        pinned = (chat or {}).get("pinned_message") or {}
        text = pinned.get("text") or ""
        if not text.startswith(MARK):
            return False
        self.message_id = pinned["message_id"]
        self.codes = _code_re.findall(text[len(MARK) + len(NOTE):])
        return True

    def enable(self) -> bool:
        """Creates the pinned message if needed. Returns True if it was created now."""
        if self.load():
            return False
        msg = telegram.api(self.token, "sendMessage", chat_id=self.chat_id, text=self._text(),
                           disable_notification="true")
        self.message_id = msg["message_id"]
        telegram.api(self.token, "pinChatMessage", chat_id=self.chat_id, message_id=self.message_id,
                     disable_notification="true")
        return True

    def has(self, key: str) -> bool:
        return key[:CODE_LEN] in self.codes

    def add(self, keys: list[str]) -> None:
        for k in keys:
            if k[:CODE_LEN] not in self.codes:
                self.codes.append(k[:CODE_LEN])
                self._dirty = True

    def save(self) -> None:
        if self._dirty and self.message_id is not None:
            telegram.api(self.token, "editMessageText", chat_id=self.chat_id,
                         message_id=self.message_id, text=self._text())
            self._dirty = False
