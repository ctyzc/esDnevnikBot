"""Offline test: fake portal + fake Telegram, checks baseline and diffing."""
import datetime as dt
import os
import tempfile
import unittest
from unittest import mock

from bot import main
from bot.exams import parse_exams
from bot.portal import Activity, Student

def exam_div(tid, date, kind, subject, note, done=""):
    return (f'<div id="task-{tid}" class="class-course-wrap task-schedule-class-course-wrap {done}"> <div class="class-course-top">'
            f' <div class="class-course-top-left"> <h3> <small> {date} · {kind} </small> {subject} </h3> </div> </div>'
            f' <div class="class-course-bottom"> <div class="task-schedule"> <div class="task-schedule-note-wrap">'
            f' <div class="task-schedule-note">{note}</div> </div> </div> </div> </div>')


# Markup copied from the real /task-schedules page (structure only).
EXAM_HTML = '<div class="class-courses-wrap">' + "".join([
    exam_div(1, "22. 12. 2099", "писмени задатак", "Математика", "/"),
    exam_div(2, "05. 10. 2099", "контролни задатак (4/7 - ИНФ- Група А)", "Рачунарство и информатика", "Базе података"),
    exam_div(3, "09. 09. 2000", "иницијални тест", "Руски језик", "Градиво трећег разреда.", "task-done"),
]) + "</div>"


def act(i, title="Математика", sym="5"):
    return Activity(f"1:grade:{i}", "grade", "Оцена", title, sym, "усмено", "", "01.10.2099",
                    f"https://moj.esdnevnik.rs/grades/{i}/show?student=1")


class FakePortal:
    items = [act(1), act(2)]
    exam_html = EXAM_HTML

    def login(self, u, p): pass
    def students(self): return [Student("1", "Ана", "2099/2100")]
    def timeline(self, sid, page): return (list(self.items), False) if page == 1 else ([], False)
    def task_schedule_html(self, sid): return self.exam_html


class FakeTelegram:
    """Just enough of the Bot API for the device-sync feature."""

    def __init__(self):
        self.messages, self.pinned, self.next_id = {}, None, 1

    def api(self, token, method, **p):
        if method == "getChat":
            return {"id": 1, **({"pinned_message": {"message_id": self.pinned, "text": self.messages[self.pinned]}}
                                if self.pinned else {})}
        if method == "sendMessage":
            mid, self.next_id = self.next_id, self.next_id + 1
            self.messages[mid] = p["text"]
            return {"message_id": mid}
        if method == "pinChatMessage":
            self.pinned = int(p["message_id"])
            return True
        if method == "editMessageText":
            self.messages[int(p["message_id"])] = p["text"]
            return {"message_id": int(p["message_id"])}
        raise AssertionError(method)


class OfflineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        main.STATE_FILE = main.Path(self.tmp.name) / "state.json"
        os.environ.update(EDNEVNIK_USERNAME="u", EDNEVNIK_PASSWORD="p", TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="c")
        os.environ.pop("GH_SCHEDULE", None)
        self.sent = []
        p1 = mock.patch.object(main.telegram, "send", lambda tok, chat, text: self.sent.append(text))
        p2 = mock.patch.object(main, "Portal", FakePortal)
        self.tg = FakeTelegram()
        p3 = mock.patch.object(main.telegram, "api", self.tg.api)
        p1.start(); p2.start(); p3.start()
        self.addCleanup(setattr, FakePortal, "items", list(FakePortal.items))
        self.addCleanup(setattr, FakePortal, "exam_html", FakePortal.exam_html)
        self.addCleanup(mock.patch.stopall)

    def test_flow(self):
        self.assertEqual(main.main(), 0)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("Бот подключён", self.sent[0])

        self.sent.clear()
        self.assertEqual(main.main(), 0)
        self.assertEqual(self.sent, [])  # nothing new

        FakePortal.items = [act(3, "Физика <b>", "4")] + FakePortal.items
        FakePortal.exam_html = EXAM_HTML.replace(
            '<div class="class-courses-wrap">',
            '<div class="class-courses-wrap">' + exam_div(9, "20. 10. 2099", "контролни задатак", "Хемија", "Протеини"))
        self.assertEqual(main.main(), 0)
        self.assertEqual(len(self.sent), 1)
        msg = self.sent[0]
        self.assertIn("Физика &lt;b&gt;", msg)
        self.assertIn("Новая контрольная", msg)
        self.assertIn("Хемија", msg)
        self.assertIn('href="https://moj.esdnevnik.rs/grades/3/show?student=1"', msg)
        self.assertNotIn("Математика", msg)
        print("\n--- sample message ---\n" + msg)

        # Teacher moves the chemistry test to another day.
        self.sent.clear()
        FakePortal.exam_html = FakePortal.exam_html.replace("20. 10. 2099", "27. 10. 2099")
        self.assertEqual(main.main(), 0)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("перенесена", self.sent[0])
        self.assertIn("27.10.2099", self.sent[0])

    def test_two_devices_notify_once(self):
        from bot import sync
        win, mac = main.Path(self.tmp.name) / "win.json", main.Path(self.tmp.name) / "mac.json"

        def run(device):
            main.STATE_FILE = device
            self.sent.clear()
            self.assertEqual(main.main(), 0)
            return list(self.sent)

        run(win); run(mac)                                   # both baselines
        self.assertTrue(sync.SharedMemory("t", "c").enable())  # person turns sync on once
        self.assertFalse(sync.SharedMemory("t", "c").enable())

        FakePortal.items = [act(7, "Биологија", "5")] + FakePortal.items
        FakePortal.exam_html = FakePortal.exam_html.replace(
            '<div class="class-courses-wrap">',
            '<div class="class-courses-wrap">' + exam_div(8, "11. 11. 2099", "контролни задатак", "Физика", "Оптика"))
        first = run(win)
        self.assertEqual(len(first), 1)
        self.assertIn("Биологија", first[0])
        self.assertIn("Физика", first[0])
        self.assertEqual(run(mac), [])                       # the other computer stays quiet
        self.assertEqual(run(win), [])

        FakePortal.items = [act(9, "Хемија", "3")] + FakePortal.items
        second = run(mac)                                    # this time the Mac is first
        self.assertEqual(len(second), 1)
        self.assertIn("Хемија", second[0])
        self.assertNotIn("Биологија", second[0])
        self.assertEqual(run(win), [])
        self.assertIn(sync.MARK, self.tg.messages[self.tg.pinned])
        self.assertEqual(len(sync._code_re.findall(self.tg.messages[self.tg.pinned])), 3)

    def test_sync_off_by_default_and_survives_telegram_errors(self):
        self.assertEqual(main.main(), 0)
        self.assertIsNone(self.tg.pinned)                    # nothing gets pinned unless asked
        FakePortal.items = [act(5, "Физика", "4")] + FakePortal.items
        with mock.patch.object(main.telegram, "api", side_effect=main.telegram.TelegramError("down")):
            self.sent.clear()
            self.assertEqual(main.main(), 0)
        self.assertEqual(len(self.sent), 1)                  # still notifies

    def test_demo_changes_nothing(self):
        os.environ["EDNEVNIK_DEMO"] = "1"
        self.addCleanup(os.environ.pop, "EDNEVNIK_DEMO")
        self.assertEqual(main.main(), 0)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("🧪", self.sent[0])
        self.assertIn("Рачунарство и информатика", self.sent[0])
        self.assertFalse(main.STATE_FILE.exists())

    def test_exam_parse(self):
        ex = parse_exams(EXAM_HTML, "1")
        self.assertEqual([(e.task_id, e.date, e.kind, e.subject, e.note, e.done) for e in ex], [
            ("3", dt.date(2000, 9, 9), "иницијални тест", "Руски језик", "Градиво трећег разреда.", True),
            ("2", dt.date(2099, 10, 5), "контролни задатак (4/7 - ИНФ- Група А)", "Рачунарство и информатика", "Базе података", False),
            ("1", dt.date(2099, 12, 22), "писмени задатак", "Математика", "", False),
        ])

    def test_timeline_values(self):
        from bot.portal import _local_date, _symbol
        self.assertEqual(_local_date("2026-09-24T22:00:00.000000Z"), "25.09.2026")
        self.assertEqual(_symbol('<svg class="happy" viewBox="0 0 24 24"><path d="M0"/></svg>'), "🙂")
        self.assertEqual(_symbol(5), "5")
        self.assertEqual(_symbol(None), "")

    def test_student_name(self):
        from bot.portal import Portal
        page = """<div class="card student"><div class="card-header"><h5> <div class="student-no-avatar">ИП</div> Име Презиме <svg></svg></h5></div>
        <a class="student-school-class-wrap active" href="https://moj.esdnevnik.rs">Школа 26/27 IV 1</a>
        <a class="student-school-class-wrap" href="https://moj.esdnevnik.rs?student=5">Школа 25/26 III 1</a></div>
        <timeline :student-class-id="9"></timeline>"""
        p = Portal()
        p._get = lambda path, **kw: mock.Mock(text=page)
        st = p.students()
        self.assertEqual([(s.id, s.name, s.school_year) for s in st], [("9", "Име Презиме", "2026/2027")])

    def test_dst_gate(self):
        summer = dt.datetime(2026, 7, 1, 6, 3, tzinfo=dt.timezone.utc)
        winter = dt.datetime(2026, 12, 1, 7, 9, tzinfo=dt.timezone.utc)
        for cron, now, want in [("0 6 * * *", summer, True), ("0 7 * * *", summer, False),
                                ("0 6 * * *", winter, False), ("0 7 * * *", winter, True),
                                ("0 19 * * *", summer.replace(hour=19, minute=40), True)]:
            os.environ["GH_SCHEDULE"] = cron
            self.assertEqual(main.scheduled_slot_matches(now), want, (cron, now))


if __name__ == "__main__":
    unittest.main()
