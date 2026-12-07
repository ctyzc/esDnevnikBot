"""Calendar sync against a fake Google Calendar API."""
import datetime as dt
import unittest
from unittest import mock

from bot import gcal
from bot.exams import Exam

TODAY = dt.date(2026, 9, 27)


class FakeCalendarAPI:
    def __init__(self):
        self.events = {}
        self.calls = []

    def request(self, method, url, timeout=None, params=None, json=None):
        self.calls.append((method, url.rsplit("/", 1)[-1]))
        if method == "GET":
            return mock.Mock(status_code=200, json=lambda: {"items": list(self.events.values())})
        eid = url.rsplit("/", 1)[-1]
        if method == "PUT":
            self.events[eid] = json
        elif method == "DELETE":
            self.events.pop(eid, None)
        return mock.Mock(status_code=200)

    def post(self, url, json=None, timeout=None):
        self.calls.append(("POST", json["id"]))
        if json["id"] in self.events:
            return mock.Mock(status_code=409)
        self.events[json["id"]] = json
        return mock.Mock(status_code=200)


def cal(api):
    c = gcal.Calendar.__new__(gcal.Calendar)
    c.s, c.base = api, "https://x/calendars/c/events"
    return c


class GcalTest(unittest.TestCase):
    def test_event_id_is_valid_for_google(self):
        # Google only accepts base32hex (a-v, 0-9), 5..1024 chars; real uids contain ":".
        e = Exam("6965072", "10416277", dt.date(2026, 12, 22), "писмени задатак", "Математика", "")
        eid = gcal._event_id(e)
        self.assertRegex(eid, r"^[a-v0-9]{5,1024}$")
        self.assertEqual(eid, gcal._event_id(Exam("6965072", "10416277", dt.date(2027, 1, 9), "", "", "")))

    def test_sync(self):
        api = FakeCalendarAPI()
        c = cal(api)
        math = Exam("1", "10", dt.date(2026, 10, 20), "писмени задатак", "Математика", "")
        chem = Exam("1", "11", dt.date(2026, 10, 16), "контролни задатак", "Хемија", "Протеини")
        past = Exam("1", "12", dt.date(2026, 9, 1), "иницијални тест", "Физика", "")
        names = {"1": "Ана"}

        self.assertEqual(c.sync([math, chem, past], names, TODAY), (2, 0))
        self.assertEqual(len(api.events), 2)
        ev = api.events[gcal._event_id(chem)]
        self.assertEqual(ev["summary"], "📝 Хемија — контролни задатак")
        self.assertEqual(ev["start"], {"date": "2026-10-16"})
        self.assertEqual(ev["end"], {"date": "2026-10-17"})

        # Re-run: nothing changes, no writes.
        api.calls.clear()
        self.assertEqual(c.sync([math, chem], names, TODAY), (0, 0))
        self.assertEqual([m for m, _ in api.calls], ["GET"])

        # Chemistry moved, math cancelled.
        chem.date = dt.date(2026, 10, 23)
        self.assertEqual(c.sync([chem], names, TODAY), (1, 1))
        self.assertEqual(list(api.events), [gcal._event_id(chem)])
        self.assertEqual(api.events[gcal._event_id(chem)]["start"], {"date": "2026-10-23"})

        # Empty schedule (likely a parse failure) never wipes the calendar.
        self.assertEqual(c.sync([], names, TODAY), (0, 0))
        self.assertEqual(len(api.events), 1)


if __name__ == "__main__":
    unittest.main()
