"""Parse the written-test schedule page (/task-schedules).

Each test is rendered as:
  <div id="task-10416277" class="... task-schedule-class-course-wrap [task-done]">
    <h3><small>22. 12. 2026 · писмени задатак</small> Математика</h3>
    ... <div class="task-schedule-note">/</div> ...
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass

from bs4 import BeautifulSoup

_date_re = re.compile(r"(\d{1,2})\s*\.\s*(\d{1,2})\s*\.\s*(\d{4})")


@dataclass
class Exam:
    student_id: str
    task_id: str
    date: dt.date
    kind: str        # "писмени задатак", "контролни задатак", ...
    subject: str
    note: str
    done: bool = False

    @property
    def uid(self) -> str:
        return f"{self.student_id}:{self.task_id}"


def parse_exams(page_html: str, student_id: str) -> list[Exam]:
    soup = BeautifulSoup(page_html, "html.parser")
    exams: list[Exam] = []
    for wrap in soup.select(".task-schedule-class-course-wrap"):
        h3 = wrap.find("h3")
        small = h3.find("small") if h3 else None
        task_id = re.sub(r"^task-", "", wrap.get("id") or "")
        if not small or not task_id:
            continue
        meta = " ".join(small.get_text(" ").split())
        m = _date_re.search(meta)
        if not m:
            continue
        try:
            date = dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            continue
        kind = meta.split("·", 1)[1].strip() if "·" in meta else ""
        small.extract()
        subject = " ".join(h3.get_text(" ").split())
        note_el = wrap.select_one(".task-schedule-note")
        note = " ".join(note_el.get_text(" ").split()) if note_el else ""
        if note in ("/", "-", "—"):
            note = ""
        exams.append(Exam(student_id, task_id, date, kind, subject, note, "task-done" in (wrap.get("class") or [])))
    return sorted(exams, key=lambda e: e.date)
