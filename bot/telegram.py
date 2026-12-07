from __future__ import annotations

import html

import requests

LIMIT = 3900  # Telegram max is 4096 chars per message


class TelegramError(Exception):
    pass


def esc(text: str) -> str:
    return html.escape(text, quote=False)


def api(token: str, method: str, **params):
    """Calls a Bot API method and returns its result. Errors never contain the token."""
    try:
        resp = requests.post(f"https://api.telegram.org/bot{token}/{method}", data=params, timeout=30)
        data = resp.json()
    except (requests.RequestException, ValueError) as e:
        raise TelegramError(f"network error talking to Telegram ({type(e).__name__})") from None
    if not data.get("ok"):
        raise TelegramError(f"Telegram {method}: {data.get('description', 'error')}")
    return data.get("result")


def send(token: str, chat_id: str, text: str) -> None:
    # Never let an exception message carry the URL: it contains the bot token.
    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data={"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": "true"},
            timeout=30,
        )
    except requests.RequestException as e:
        raise TelegramError(f"network error talking to Telegram ({type(e).__name__})") from None
    if resp.status_code != 200:
        try:
            desc = resp.json().get("description", "")
        except ValueError:
            desc = ""
        raise TelegramError(f"Telegram returned HTTP {resp.status_code}: {desc}")


def send_blocks(token: str, chat_id: str, header: str, blocks: list[str]) -> None:
    """Send blocks joined by blank lines, split into several messages if needed."""
    msg = header
    for b in blocks:
        if len(msg) + len(b) + 2 > LIMIT:
            send(token, chat_id, msg)
            msg = ""
        msg = f"{msg}\n\n{b}" if msg else b
    if msg:
        send(token, chat_id, msg)
