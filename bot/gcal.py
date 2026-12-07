"""Sync upcoming exams into a Google Calendar via a service account.

Stateless: every event we create is tagged with a private extended property
and has a deterministic id derived from the exam, so re-runs never duplicate,
and exams that disappear from the portal are removed from the calendar.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from urllib.parse import quote

import requests
from google.auth.transport.requests import Request
from google.oauth2 import service_account

from .exams import Exam

API = "https://www.googleapis.com/calendar/v3"
SCOPES = ["https://www.googleapis.com/auth/calendar.events"]
TAG = "ednevnikbot"


class CalendarError(Exception):
    pass


def _event_id(exam: Exam) -> str:
    # Google allows ids made of base32hex chars (a-v, 0-9); hex is a subset.
    return "ed" + hashlib.sha256(exam.uid.encode()).hexdigest()[:40]


def _event_body(exam: Exam, student: str | None) -> dict:
    summary = f"📝 {exam.subject}" + (f" — {exam.kind}" if exam.kind else "")
    if student:
        summary += f" ({student})"
    return {
        "id": _event_id(exam),
        "summary": summary,
        "description": "\n".join(x for x in (exam.note, "https://moj.esdnevnik.rs/task-schedules") if x),
        "start": {"date": exam.date.isoformat()},
        "end": {"date": (exam.date + dt.timedelta(days=1)).isoformat()},
        "transparency": "transparent",
        "reminders": {"useDefault": True},
        "extendedProperties": {"private": {"source": TAG}},
    }


def _differs(existing: dict, body: dict) -> bool:
    return any(existing.get(k) != body[k] for k in ("summary", "description", "start", "end"))


def _describe(resp: requests.Response, action: str) -> str:
    """Google's own explanation, e.g. 'HTTP 400 (creating event): invalid - Invalid resource id value.'"""
    try:
        err = resp.json()["error"]
        reasons = ", ".join(e.get("reason", "") for e in err.get("errors", []) if e.get("reason"))
        msg = f"{reasons} - {err.get('message', '')}" if reasons else err.get("message", "")
    except (ValueError, KeyError, TypeError, AttributeError):
        msg = resp.text[:200]
    return f"HTTP {resp.status_code} ({action}): {msg}"


class Calendar:
    def __init__(self, service_account_json: str, calendar_id: str) -> None:
        try:
            info = json.loads(service_account_json)
        except ValueError:
            raise CalendarError("GOOGLE_SERVICE_ACCOUNT_JSON is not valid JSON") from None
        creds = service_account.Credentials.from_service_account_info(info, scopes=SCOPES)
        creds.refresh(Request())
        self.s = requests.Session()
        self.s.headers["Authorization"] = f"Bearer {creds.token}"
        self.base = f"{API}/calendars/{quote(calendar_id, safe='')}/events"

    def _req(self, method: str, url: str, **kw) -> requests.Response:
        ok = kw.pop("_ok", ())
        resp = self.s.request(method, url, timeout=30, **kw)
        if resp.status_code >= 400 and resp.status_code not in ok:
            raise CalendarError(_describe(resp, method))
        return resp

    def _managed_future_events(self, today: dt.date) -> dict[str, dict]:
        events: dict[str, dict] = {}
        params = {
            "privateExtendedProperty": f"source={TAG}",
            "timeMin": dt.datetime.combine(today, dt.time.min).isoformat() + "Z",
            "singleEvents": "true",
            "maxResults": "250",
        }
        while True:
            data = self._req("GET", self.base, params=params).json()
            for ev in data.get("items", []):
                events[ev["id"]] = ev
            if not data.get("nextPageToken"):
                return events
            params["pageToken"] = data["nextPageToken"]

    def sync(self, exams: list[Exam], student_names: dict[str, str], today: dt.date) -> tuple[int, int]:
        """Returns (created or updated, removed)."""
        existing = self._managed_future_events(today)
        multi = len(student_names) > 1
        wanted = {
            _event_id(e): _event_body(e, student_names.get(e.student_id) if multi else None)
            for e in exams if e.date >= today
        }
        changed = 0
        for eid, body in wanted.items():
            if eid in existing:
                if _differs(existing[eid], body):
                    self._req("PUT", f"{self.base}/{eid}", json=body)
                    changed += 1
                continue
            resp = self.s.post(self.base, json=body, timeout=30)
            if resp.status_code == 400:
                # Retry with only the essentials in case an optional field is rejected.
                minimal = {k: body[k] for k in ("id", "summary", "description", "start", "end", "extendedProperties")}
                retry = self.s.post(self.base, json=minimal, timeout=30)
                if retry.status_code < 400 or retry.status_code == 409:
                    resp = retry
            if resp.status_code == 409:
                # Same id existed before (e.g. moved into the past and back): restore it.
                self._req("PUT", f"{self.base}/{eid}", json={**body, "status": "confirmed"})
            elif resp.status_code >= 400:
                raise CalendarError(_describe(resp, "creating event"))
            changed += 1
        removed = 0
        if not wanted:
            # An empty schedule is more likely a parsing problem than a real
            # "no exams at all" — never wipe the calendar because of it.
            return changed, removed
        for eid in existing:
            if eid not in wanted:
                self._req("DELETE", f"{self.base}/{eid}", _ok=(404, 410))
                removed += 1
        return changed, removed
