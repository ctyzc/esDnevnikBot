"""Read-only client for moj.esdnevnik.rs.

Logs in with a fresh session on every run (no cookies are stored anywhere),
only ever talks to the portal origin, and never logs page contents.
"""
from __future__ import annotations

import datetime as dt
import html
import re
from dataclasses import dataclass
from zoneinfo import ZoneInfo
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

BASE = "https://moj.esdnevnik.rs"
USER_AGENT = "ednevnik-telegram-notifier/1.0 (personal, read-only)"

_student_id_re = re.compile(r"[?&]student=(\d+)")
_year_re = re.compile(r"\b(\d{2})/(\d{2})\b")
_svg_class_re = re.compile(r'<svg[^>]*class="([^"]+)"')
SMILEYS = {"happy": "🙂", "neutral": "😐", "sad": "🙁"}
TZ = ZoneInfo("Europe/Belgrade")


class PortalError(Exception):
    pass


class AuthError(PortalError):
    pass


@dataclass
class Student:
    id: str
    name: str
    school_year: str = ""


@dataclass
class Activity:
    uid: str          # stable identity: student + type + portal id
    type: str
    type_name: str
    title: str
    symbol: str
    subtitle: str
    note: str
    date: str
    url: str = ""


def _plain(value) -> str:
    if value is None:
        return ""
    text = BeautifulSoup(html.unescape(str(value)), "html.parser").get_text(" ")
    return " ".join(text.split())


def _symbol(value) -> str:
    if value is None:
        return ""
    m = _svg_class_re.search(str(value))
    if m:  # descriptive marks come as smiley icons
        return next((e for k, e in SMILEYS.items() if k in m.group(1).split()), "")
    return _plain(value)


def _local_date(value) -> str:
    """'2026-09-24T22:00:00.000000Z' -> '25.09.2026' (Belgrade time)."""
    raw = str(value or "")
    try:
        when = dt.datetime.fromisoformat(re.sub(r"\.\d+", "", raw).replace("Z", "+00:00"))
    except ValueError:
        return _plain(raw)
    if when.tzinfo is None:
        return when.strftime("%d.%m.%Y")
    return when.astimezone(TZ).strftime("%d.%m.%Y")


def _safe_url(value) -> str:
    url = str(value or "")
    return url if url.startswith(BASE + "/") else ""


class Portal:
    def __init__(self) -> None:
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"})

    # --- low level -------------------------------------------------------
    def _check_origin(self, resp: requests.Response) -> None:
        for r in [*resp.history, resp]:
            u = urlparse(r.url)
            if u.scheme != "https" or u.hostname != "moj.esdnevnik.rs":
                raise PortalError("portal redirected outside moj.esdnevnik.rs; aborting")

    def _get(self, path: str, **headers) -> requests.Response:
        resp = self.s.get(BASE + path, timeout=30, headers=headers or None)
        self._check_origin(resp)
        if urlparse(resp.url).path == "/login":
            raise AuthError("session is not authenticated")
        if resp.status_code >= 400:
            raise PortalError(f"portal returned HTTP {resp.status_code} for {path.split('?')[0]}")
        return resp

    # --- auth ------------------------------------------------------------
    def login(self, username: str, password: str) -> None:
        resp = self.s.get(BASE + "/login", timeout=30)
        self._check_origin(resp)
        token_input = BeautifulSoup(resp.text, "html.parser").find("input", {"name": "_token"})
        if not token_input or not token_input.get("value"):
            raise PortalError("login form has no CSRF token (site layout changed?)")
        resp = self.s.post(
            BASE + "/login",
            data={"_token": token_input["value"], "username": username, "password": password},
            timeout=30,
        )
        self._check_origin(resp)
        if resp.status_code in (401, 403, 422) or urlparse(resp.url).path == "/login":
            raise AuthError("login rejected: wrong username or password")
        if resp.status_code >= 400:
            raise PortalError(f"login failed with HTTP {resp.status_code}")

    # --- data ------------------------------------------------------------
    def students(self) -> list[Student]:
        soup = BeautifulSoup(self._get("/").text, "html.parser")
        current = ""
        tl = soup.find("timeline")
        if tl is not None:
            current = tl.get(":student-class-id", "") or ""
        found: dict[str, Student] = {}
        for a in soup.select("a.student-school-class-wrap"):
            m = _student_id_re.search(a.get("href", ""))
            sid = m.group(1) if m else (current if "active" in (a.get("class") or []) else "")
            if not sid:
                continue
            card = a.find_parent(class_="student")
            h5 = card.select_one(".card-header h5") if card else None
            # h5 = <div class="student-no-avatar">ИП</div> Name Surname <svg/>
            name = " ".join(" ".join(h5.find_all(string=True, recursive=False)).split()) if h5 else ""
            y = _year_re.search(a.get_text(" "))
            found[sid] = Student(sid, name or "Ученик", f"20{y.group(1)}/20{y.group(2)}" if y else "")
        if not found and current:
            found[current] = Student(current, "Ученик")
        if not found:
            raise PortalError("no students found on the start page (site layout changed?)")
        # Only the current school year; the portal also lists past enrolments.
        latest = max(s.school_year for s in found.values())
        return [s for s in found.values() if s.school_year == latest]

    def timeline(self, student_id: str, page: int = 1) -> tuple[list[Activity], bool]:
        resp = self._get(f"/timeline-data?page={page}&student={student_id}", **{"X-Requested-With": "XMLHttpRequest"})
        try:
            data = resp.json()
        except ValueError as e:
            raise PortalError("timeline response is not JSON (site changed?)") from e
        if not data.get("success"):
            raise PortalError("timeline request was not successful")
        items: list[Activity] = []
        for group in data.get("data") or []:
            for it in group.get("items") or []:
                typ = _plain(it.get("itemType") or it.get("typeClass"))
                pid = it.get("id")
                if not pid or not typ:
                    continue
                items.append(Activity(
                    uid=f"{student_id}:{typ}:{pid}",
                    type=typ,
                    type_name=_plain(it.get("typeName")),
                    title=_plain(it.get("title")),
                    symbol=_symbol(it.get("symbolValue")),
                    subtitle=_plain(it.get("subtitle")),
                    note=_plain(it.get("note")),
                    date=_local_date(it.get("date")),
                    url=_safe_url(it.get("itemUrl")),
                ))
        meta = data.get("meta") or {}
        has_more = bool(meta.get("nextPage"))
        return items, has_more

    def task_schedule_html(self, student_id: str) -> str:
        return self._get(f"/task-schedules?student={student_id}&type=all").text
