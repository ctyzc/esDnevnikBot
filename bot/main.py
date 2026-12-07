"""Entry point: check eDnevnik, notify Telegram, sync exams to Google Calendar.

Configuration comes only from environment variables (set by mac/run.sh from the Keychain):
  EDNEVNIK_USERNAME, EDNEVNIK_PASSWORD, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
  optional: GOOGLE_SERVICE_ACCOUNT_JSON, GOOGLE_CALENDAR_ID

Logs contain only counts and error kinds, never grades, names or secrets.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

from . import sync, telegram
from .exams import Exam, parse_exams
from .portal import Activity, AuthError, Portal, PortalError
from .telegram import esc

TZ = ZoneInfo("Europe/Belgrade")
RUN_HOURS = {8, 15, 21}  # local time
STATE_FILE = Path(os.environ.get("STATE_DIR", "state")) / "state.json"
MAX_SEEN = 5000
TIMELINE_PAGES = 2
BASELINE_PAGES = 4
DEMO_ITEMS = 5
DEMO_EXAMS = 2

# Timeline itemType values seen on the portal.
ICONS = {"grade": "📘", "final-grade": "🎓", "activity": "⭐", "absent": "🚫", "behavior": "🧭"}


def log(msg: str) -> None:
    print(msg, flush=True)


def env(name: str, required: bool = True) -> str:
    value = os.environ.get(name, "").strip()
    if required and not value:
        log(f"Missing secret {name}. See README → «Настройка».")
        sys.exit(2)
    return value


def scheduled_slot_matches(now_utc: dt.datetime) -> bool:
    """GitHub cron is UTC-only, so the workflow fires at both the summer and the
    winter UTC hour; keep only the one that is 8/15/21 in Belgrade today.
    Uses the cron line that triggered the run, so a late start doesn't matter."""
    cron = os.environ.get("GH_SCHEDULE", "").split()
    if len(cron) < 2:
        return True  # manual run
    slot = now_utc.replace(hour=int(cron[1]), minute=int(cron[0]), second=0, microsecond=0)
    return slot.astimezone(TZ).hour in RUN_HOURS


def seen_key(uid: str) -> str:
    # Only hashes are stored, so the state file reveals nothing about grades.
    return hashlib.sha256(uid.encode()).hexdigest()[:24]


def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text())
    except (FileNotFoundError, ValueError):
        return {}


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state))


def format_activity(a: Activity, student: str | None) -> str:
    icon = ICONS.get(a.type.lower(), "📌")
    head = f"{icon} <b>{esc(a.title)}</b>"
    if a.symbol:
        head += f" — <b>{esc(a.symbol)}</b>"
    lines = [head]
    meta = " · ".join(x for x in (a.type_name, a.date, student) if x)
    if a.subtitle:
        lines.append(esc(a.subtitle))
    if a.note:
        lines.append(f"<i>{esc(a.note)}</i>")
    if meta:
        lines.append(f"<code>{esc(meta)}</code>")
    if a.url:
        lines.append(f'<a href="{esc(a.url)}">Открыть в дневнике</a>')
    return "\n".join(lines)


def format_exam(e: Exam, student: str | None, moved: bool) -> str:
    head = "🔁 <b>Контрольная перенесена</b>" if moved else "🗓 <b>Новая контрольная</b>"
    lines = [head, f"<b>{esc(e.subject)}</b>" + (f" — {esc(e.kind)}" if e.kind else "")]
    if e.note:
        lines.append(f"<i>{esc(e.note)}</i>")
    lines.append(f"<code>{e.date:%d.%m.%Y}" + (f" · {esc(student)}" if student else "") + "</code>")
    return "\n".join(lines)


def send_demo(portal: Portal, students: list, multi: bool, tg_token: str, tg_chat: str, today: dt.date) -> int:
    """Test run: sends the latest real items as a preview. Changes no state and no calendar."""
    blocks: list[str] = []
    for st in students:
        items, _ = portal.timeline(st.id, 1)
        blocks += [format_activity(a, st.name if multi else None) for a in reversed(items[:DEMO_ITEMS])]
        upcoming = [e for e in parse_exams(portal.task_schedule_html(st.id), st.id) if e.date >= today]
        blocks += [format_exam(e, st.name if multi else None, False) for e in upcoming[:DEMO_EXAMS]]
    if not blocks:
        blocks = ["В ленте текущего года пока нет записей."]
    telegram.send_blocks(tg_token, tg_chat, "🧪 <b>Тест: так будут выглядеть уведомления</b>\n"
                         "(это уже существующие записи, бот их не запоминает)", blocks)
    log(f"Demo sent: {len(blocks)} block(s).")
    return 0


def main() -> int:
    now = dt.datetime.now(dt.timezone.utc)
    if not scheduled_slot_matches(now):
        log("Not a scheduled local hour today (DST twin trigger) — skipping.")
        return 0

    username, password = env("EDNEVNIK_USERNAME"), env("EDNEVNIK_PASSWORD")
    tg_token, tg_chat = env("TELEGRAM_BOT_TOKEN"), env("TELEGRAM_CHAT_ID")
    sa_json, cal_id = env("GOOGLE_SERVICE_ACCOUNT_JSON", False), env("GOOGLE_CALENDAR_ID", False)

    state = load_state()
    baseline = not state.get("initialized")
    seen = list(state.get("seen", []))
    seen_set = set(seen)

    portal = Portal()
    try:
        portal.login(username, password)
        students = portal.students()
    except AuthError:
        log("Login rejected.")
        telegram.send(tg_token, tg_chat, "⚠️ Не удалось войти в eDnevnik: проверь логин и пароль (bash mac/set-secrets.sh EDNEVNIK_USERNAME EDNEVNIK_PASSWORD).")
        return 1
    except PortalError as e:
        log(f"Portal error: {e}")
        telegram.send(tg_token, tg_chat, f"⚠️ eDnevnik: {esc(str(e))}")
        return 1
    log(f"Logged in; {len(students)} student(s).")
    multi = len(students) > 1
    st_names = {s.id: s.name for s in students}

    if os.environ.get("EDNEVNIK_DEMO") == "1":
        return send_demo(portal, students, multi, tg_token, tg_chat, now.astimezone(TZ).date())

    pending: list[tuple[str, str]] = []  # (dedupe key, message block)
    all_exams: list[Exam] = []
    for st in students:
        pages = BASELINE_PAGES if baseline else TIMELINE_PAGES
        for page in range(1, pages + 1):
            items, more = portal.timeline(st.id, page)
            fresh = [a for a in items if seen_key(a.uid) not in seen_set]
            # Portal lists newest first; keep the chat in chronological order.
            for a in reversed(fresh):
                k = seen_key(a.uid)
                seen.append(k)
                seen_set.add(k)
                if not baseline:
                    pending.append((k, format_activity(a, st.name if multi else None)))
            if not more or (not baseline and not fresh):
                break
        try:
            all_exams += parse_exams(portal.task_schedule_html(st.id), st.id)
        except PortalError as e:
            log(f"Could not read exam schedule: {e}")

    today = now.astimezone(TZ).date()
    new_exams = 0
    for e in all_exams:
        known = seen_key(f"exam:{e.uid}")
        same_date = seen_key(f"exam:{e.uid}:{e.date.isoformat()}")
        if same_date in seen_set:
            continue
        moved = known in seen_set
        for k in (known, same_date):
            if k not in seen_set:
                seen.append(k)
                seen_set.add(k)
        if not baseline and e.date >= today:
            new_exams += 1
            pending.append((same_date, format_exam(e, st_names[e.student_id] if multi else None, moved)))

    # Another computer of the same person may have sent some of these already.
    shared = sync.SharedMemory(tg_token, tg_chat)
    already = 0
    try:
        shared_on = shared.load()
    except telegram.TelegramError as e:
        shared_on = False  # better a rare duplicate than a missed notification
        log(f"Device sync unavailable: {e}")
    if shared_on:
        already = sum(1 for k, _ in pending if shared.has(k))
        pending = [(k, b) for k, b in pending if not shared.has(k)]
    new_blocks = [b for _, b in pending]

    log(f"New items: {len(new_blocks)} (of them exams: {new_exams}); exams found: {len(all_exams)}."
        + (f" Already sent by another device: {already}." if shared_on else ""))

    if baseline:
        telegram.send(tg_token, tg_chat,
                      f"✅ Бот подключён! Контрольных в расписании: {len(all_exams)}. "
                      "Дальше буду присылать новые оценки, активности и контрольные (в 8:00, 15:00 и 21:00).")
    elif new_blocks:
        telegram.send_blocks(tg_token, tg_chat, "🔔 <b>Новое в eDnevnik</b>", new_blocks)

    if shared_on and pending:
        try:
            shared.add([k for k, _ in pending])
            shared.save()
        except telegram.TelegramError as e:
            log(f"Device sync not saved: {e}")

    save_state({"version": 1, "initialized": True, "seen": seen[-MAX_SEEN:]})

    if sa_json and cal_id:
        from .gcal import Calendar, CalendarError
        try:
            created, removed = Calendar(sa_json, cal_id).sync(
                all_exams, st_names, today)
            log(f"Calendar: +{created} / -{removed}.")
        except CalendarError as e:
            log(f"Calendar error: {e}")
            telegram.send(tg_token, tg_chat, f"⚠️ Google Календарь: {esc(str(e))}")
            return 1
    return 0


if __name__ == "__main__":
    import requests
    try:
        sys.exit(main())
    except requests.ConnectionError as e:
        # Usually "no internet yet" right after the Mac wakes up; the runner retries.
        log(f"Network error: {type(e).__name__}")
        sys.exit(3)
    except requests.Timeout as e:
        log(f"Network timeout: {type(e).__name__}")
        sys.exit(3)
