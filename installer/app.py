"""eDnevnikBot.exe / eDnevnikBot.app — installer and runner for friends' PCs.

  eDnevnikBot             -> setup window (or a small menu if already set up)
  eDnevnikBot --run       -> one check (started by Task Scheduler / launchd)
  eDnevnikBot --demo      -> send a preview message
  eDnevnikBot --selftest  -> CI smoke test of the packaged app

The friend only enters the eDnevnik login and password. Telegram is linked by
pressing Start in the shared bot (deep link with a one-time code). Secrets stay
in this computer's Windows Credential Manager / macOS Keychain; nothing is sent anywhere except to
moj.esdnevnik.rs (login) and api.telegram.org (messages).
"""
from __future__ import annotations

import os
import queue
import secrets
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "windows")]  # when run from source

try:
    from build_config import BOT_TOKEN  # generated at build time, never committed
except ImportError:
    BOT_TOKEN = os.environ.get("EDNEVNIK_BOT_TOKEN", "")

APP_NAME = "eDnevnik бот"
TASK_NAME = "ednevnik-bot"
IS_MAC = sys.platform == "darwin"
if IS_MAC:
    # Not ~/Documents or ~/Downloads: launchd jobs may not read those.
    APP_DIR = Path.home() / "Library" / "Application Support" / "ednevnik-bot"
    EXE_PATH = APP_DIR / "eDnevnikBot.app" / "Contents" / "MacOS" / "eDnevnikBot"
    LAUNCHD_LABEL = "local.ednevnik-bot"
    PLIST_PATH = Path.home() / "Library" / "LaunchAgents" / f"{LAUNCHD_LABEL}.plist"
else:
    APP_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ednevnik-bot"
    EXE_PATH = APP_DIR / "eDnevnikBot.exe"
LOG_PATH = APP_DIR / "bot.log"
CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
FRIEND_SECRETS = ["EDNEVNIK_USERNAME", "EDNEVNIK_PASSWORD", "TELEGRAM_CHAT_ID"]


# --------------------------------------------------------------------------- run
def run_check(demo: bool = False) -> int:
    import secrets_store

    APP_DIR.mkdir(parents=True, exist_ok=True)
    log = open(LOG_PATH, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = log
    print(f"--- {datetime.now():%Y-%m-%d %H:%M:%S}" + (" (demo)" if demo else ""))

    for name in FRIEND_SECRETS + ["GOOGLE_SERVICE_ACCOUNT_JSON", "GOOGLE_CALENDAR_ID"]:
        os.environ[name] = secrets_store.get(name)
    os.environ["TELEGRAM_BOT_TOKEN"] = BOT_TOKEN
    os.environ["EDNEVNIK_DEMO"] = "1" if demo else ""

    import requests
    from bot import main as bot

    bot.STATE_FILE = APP_DIR / "state" / "state.json"
    code = 3
    for attempt in range(1, 6):
        try:
            code = bot.main()
        except (requests.ConnectionError, requests.Timeout) as e:
            print(f"No network ({type(e).__name__}), attempt {attempt}")
            code = 3
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 1
        except Exception as e:  # log the kind only, never data
            print(f"Unexpected error: {type(e).__name__}")
            code = 1
        if code != 3:
            break
        time.sleep(60)
    return code


# ---------------------------------------------------------------------- telegram
def tg(method: str, **params) -> dict:
    import requests

    try:
        r = requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/{method}", data=params, timeout=35)
        data = r.json()
    except Exception:  # never surface the URL: it contains the token
        raise RuntimeError("нет связи с Telegram") from None
    if not data.get("ok"):
        raise RuntimeError(data.get("description", "ошибка Telegram"))
    return data["result"]


def find_chat_for_code(code: str) -> str | None:
    # No offset is confirmed, so other people's pending updates are left alone.
    for upd in tg("getUpdates", timeout=0, allowed_updates='["message"]'):
        msg = upd.get("message") or {}
        if msg.get("text", "").strip() == f"/start {code}" and msg.get("chat", {}).get("type") == "private":
            return str(msg["chat"]["id"])
    return None


# ------------------------------------------------------------------ task & files
def task_xml(exe: Path, user: str, with_logon: bool) -> str:
    def daily(h: int) -> str:
        return (f"<CalendarTrigger><StartBoundary>2026-01-01T{h:02d}:00:00</StartBoundary>"
                "<ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay></CalendarTrigger>")
    logon = f"<LogonTrigger><UserId>{user}</UserId></LogonTrigger>" if with_logon else ""
    esc = lambda s: str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")  # noqa: E731
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>eDnevnik → Telegram (8:00, 15:00, 21:00)</Description></RegistrationInfo>
  <Triggers>{daily(8)}{daily(15)}{daily(21)}{logon}</Triggers>
  <Principals><Principal id="Author"><UserId>{esc(user)}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT15M</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author"><Exec><Command>{esc(exe)}</Command><Arguments>--run</Arguments><WorkingDirectory>{esc(exe.parent)}</WorkingDirectory></Exec></Actions>
</Task>"""


def schtasks(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["schtasks", *args], capture_output=True, text=True, creationflags=CREATE_NO_WINDOW)


def launchd_plist(exe: Path) -> bytes:
    import plistlib
    return plistlib.dumps({
        "Label": LAUNCHD_LABEL,
        "ProgramArguments": [str(exe), "--run"],
        # :03, not :00 — if the same person also runs the bot on a Windows PC (:00),
        # the two never check at the same moment and device sync can do its job.
        "StartCalendarInterval": [{"Hour": h, "Minute": 3} for h in (8, 15, 21)],
        "RunAtLoad": True,  # first check right away, and a catch-up run at every login
    })


def launchctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def register_task(exe: Path) -> None:
    """Schedules 8:00/15:00/21:00 + at login; a missed run happens as soon as possible.
    On macOS this also starts the first check (RunAtLoad)."""
    if IS_MAC:
        domain = f"gui/{os.getuid()}"
        PLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
        PLIST_PATH.write_bytes(launchd_plist(exe))
        launchctl("bootout", f"{domain}/{LAUNCHD_LABEL}")
        res = launchctl("bootstrap", domain, str(PLIST_PATH))
        if res.returncode != 0:
            raise RuntimeError("не удалось добавить бота в автозапуск: " + (res.stderr or res.stdout).strip()[:200])
        return
    register_windows_task(exe)


def remove_task() -> None:
    if IS_MAC:
        launchctl("bootout", f"gui/{os.getuid()}/{LAUNCHD_LABEL}")
        PLIST_PATH.unlink(missing_ok=True)
    else:
        schtasks("/Delete", "/TN", TASK_NAME, "/F")


def register_windows_task(exe: Path) -> None:
    user = f"{os.environ.get('USERDOMAIN', '')}\\{os.environ.get('USERNAME', '')}".lstrip("\\")
    xml_path = APP_DIR / "task.xml"
    for with_logon in (True, False):  # the logon trigger may be refused on locked-down PCs
        xml_path.write_text(task_xml(exe, user, with_logon), encoding="utf-16")
        res = schtasks("/Create", "/TN", TASK_NAME, "/XML", str(xml_path), "/F")
        if res.returncode == 0:
            xml_path.unlink(missing_ok=True)
            return
    xml_path.unlink(missing_ok=True)
    raise RuntimeError("не удалось создать задание в Планировщике: " + (res.stderr or res.stdout).strip()[:200])


def install_files() -> Path:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    (APP_DIR / "state").mkdir(exist_ok=True)
    me = Path(sys.executable)
    if not getattr(sys, "frozen", False):
        return me
    if me.resolve() != EXE_PATH.resolve():
        if IS_MAC:
            bundle, dest = me.parents[2], EXE_PATH.parents[2]  # .../eDnevnikBot.app
            shutil.rmtree(dest, ignore_errors=True)
            shutil.copytree(bundle, dest, symlinks=True)
            # The person already allowed this app; the copy launchd starts must not be blocked again.
            subprocess.run(["xattr", "-dr", "com.apple.quarantine", str(dest)], capture_output=True)
        else:
            shutil.copy2(me, EXE_PATH)
    return EXE_PATH


def is_installed() -> bool:
    import secrets_store
    return all(secrets_store.get(n) for n in FRIEND_SECRETS)


def log_lines() -> int:
    try:
        return len(LOG_PATH.read_text(encoding="utf-8").splitlines())
    except OSError:
        return 0


def uninstall() -> None:
    import secrets_store
    remove_task()
    for n in FRIEND_SECRETS:
        secrets_store.delete(n)
    shutil.rmtree(APP_DIR / "state", ignore_errors=True)
    LOG_PATH.unlink(missing_ok=True)
    if IS_MAC:  # a running Mac app may delete its own bundle; a running .exe may not
        shutil.rmtree(EXE_PATH.parents[2], ignore_errors=True)


# --------------------------------------------------------------------------- GUI
class App:
    def __init__(self) -> None:
        import tkinter as tk
        from tkinter import ttk

        self.tk, self.ttk = tk, ttk
        self.root = tk.Tk()
        self.root.title(APP_NAME)
        self.root.geometry("460x360")
        self.root.resizable(False, False)
        self.q: queue.Queue = queue.Queue()
        self.frame = None
        self.root.after(100, self._poll)

    # small helpers --------------------------------------------------------
    def screen(self, title: str, text: str = ""):
        if self.frame:
            self.frame.destroy()
        f = self.ttk.Frame(self.root, padding=20)
        f.pack(fill="both", expand=True)
        self.ttk.Label(f, text=title, font=("Segoe UI", 14, "bold")).pack(anchor="w")
        if text:
            self.ttk.Label(f, text=text, wraplength=410, justify="left").pack(anchor="w", pady=(8, 12))
        self.frame = f
        return f

    def background(self, fn, on_done) -> None:
        def work():
            try:
                self.q.put((on_done, fn(), None))
            except Exception as e:  # noqa: BLE001 - shown to the user
                self.q.put((on_done, None, e))
        threading.Thread(target=work, daemon=True).start()

    def _poll(self) -> None:
        try:
            while True:
                cb, result, err = self.q.get_nowait()
                cb(result, err)
        except queue.Empty:
            pass
        self.root.after(100, self._poll)

    # screens ----------------------------------------------------------------
    def start(self) -> None:
        if not BOT_TOKEN:
            self.screen("Ошибка сборки", "В этой сборке нет токена Telegram-бота. Попроси новый файл.")
        elif is_installed():
            self.update_installed_copy()
            self.menu()
        else:
            self.login_screen()
        self.root.mainloop()

    def update_installed_copy(self) -> None:
        """Opening a newer download replaces the copy that the schedule runs."""
        me = Path(sys.executable)
        if not getattr(sys, "frozen", False) or not EXE_PATH.exists() or me.resolve() == EXE_PATH.resolve():
            return
        try:
            register_task(install_files())
        except Exception:  # noqa: BLE001 - e.g. a check is running right now; next launch retries
            pass

    def login_screen(self) -> None:
        f = self.screen("Шаг 1 из 3 — вход в eDnevnik",
                        "Логин и пароль, как на moj.esdnevnik.rs. Они сохранятся только на этом "
                        "компьютере (Диспетчер учётных данных Windows) и никуда больше не отправляются.")
        self.ttk.Label(f, text="Логин").pack(anchor="w")
        user = self.ttk.Entry(f, width=40)
        user.pack(anchor="w", pady=(0, 8))
        self.ttk.Label(f, text="Пароль").pack(anchor="w")
        pwd = self.ttk.Entry(f, width=40, show="●")
        pwd.pack(anchor="w")
        status = self.ttk.Label(f, text="", foreground="#b00020", wraplength=410)
        status.pack(anchor="w", pady=8)
        btn = self.ttk.Button(f, text="Проверить и продолжить")
        btn.pack(anchor="e", side="bottom")
        user.focus()

        def check():
            u, p = user.get().strip(), pwd.get()
            if not u or not p:
                status.config(text="Впиши логин и пароль.")
                return
            btn.state(["disabled"])
            status.config(text="Проверяю вход на сайт…", foreground="#555")

            def login():
                from bot.portal import Portal
                portal = Portal()
                portal.login(u, p)
                return portal.students()

            def done(students, err):
                btn.state(["!disabled"])
                if err is None:
                    self.creds = (u, p)
                    self.telegram_screen()
                    return
                from bot.portal import AuthError
                msg = ("Неверный логин или пароль." if isinstance(err, AuthError) else
                       "Не удалось открыть сайт дневника. Проверь интернет." if "Connection" in type(err).__name__
                       else f"Ошибка: {err}")
                status.config(text=msg, foreground="#b00020")
            self.background(login, done)

        btn.config(command=check)
        self.root.bind("<Return>", lambda _e: check())

    def telegram_screen(self) -> None:
        self.root.unbind("<Return>")
        f = self.screen("Шаг 2 из 3 — Telegram",
                        "Нажми кнопку ниже: откроется Telegram с ботом. Там нажми «Start» (или «Запустить»). "
                        "Потом вернись в это окно.")
        status = self.ttk.Label(f, text="", wraplength=410)
        status.pack(anchor="w", pady=8)
        code = secrets.token_hex(6)

        try:
            username = tg("getMe")["username"]
        except Exception as e:  # noqa: BLE001
            status.config(text=f"Не удалось связаться с Telegram: {e}")
            return

        def open_tg():
            webbrowser.open(f"https://t.me/{username}?start={code}")
            status.config(text="Жду, когда нажмёшь Start в Telegram…")
            wait()

        def wait(tries: int = 0):
            def done(chat_id, err):
                if chat_id:
                    self.chat_id = chat_id
                    self.install_screen()
                elif tries < 150:  # ~5 minutes
                    self.root.after(2000, lambda: wait(tries + 1))
                else:
                    status.config(text="Не дождался нажатия Start. Нажми кнопку ещё раз.")
            self.background(lambda: find_chat_for_code(code), done)

        self.ttk.Button(f, text=f"Открыть Telegram (@{username})", command=open_tg).pack(anchor="w")

    def install_screen(self) -> None:
        f = self.screen("Шаг 3 из 3 — установка", "Сохраняю данные, ставлю проверки в расписание и делаю первую проверку…")
        status = self.ttk.Label(f, text="", wraplength=410)
        status.pack(anchor="w")

        def install():
            import secrets_store
            u, p = self.creds
            secrets_store.set("EDNEVNIK_USERNAME", u)
            secrets_store.set("EDNEVNIK_PASSWORD", p)
            secrets_store.set("TELEGRAM_CHAT_ID", self.chat_id)
            self.creds = None
            exe = install_files()
            before = log_lines()
            register_task(exe)
            if not IS_MAC:
                schtasks("/Run", "/TN", TASK_NAME)
            for _ in range(40):
                time.sleep(2)
                lines = LOG_PATH.read_text(encoding="utf-8").splitlines()[before:] if LOG_PATH.exists() else []
                if any(x.startswith(("New items", "Login rejected", "Portal error", "Missing", "Unexpected")) for x in lines):
                    return lines
            return lines

        def done(lines, err):
            if err:
                self.screen("Не получилось", str(err))
                return
            ok = any(x.startswith("New items") for x in lines or [])
            self.screen("Готово! ✅" if ok else "Установлено, но первая проверка не прошла",
                        ("В Telegram пришло «✅ Бот подключён!». Дальше бот сам проверяет дневник в 8:00, 15:00 и 21:00, "
                         "когда компьютер включён. Это окно можно закрыть, а скачанный файл удалить.\n\n"
                         "Календарь контрольных попроси у того, кто дал тебе этот файл — он откроет доступ."
                         if ok else "Лог: " + " / ".join((lines or [])[-3:])))
            self.ttk.Button(self.frame, text="Закрыть", command=self.root.destroy).pack(anchor="e", side="bottom")
        self.background(install, done)

    def menu(self) -> None:
        f = self.screen("eDnevnik бот уже установлен ✅",
                        "Он проверяет дневник в 8:00, 15:00 и 21:00, когда компьютер включён.")
        status = self.ttk.Label(f, text="", wraplength=410)

        def demo():
            status.config(text="Отправляю тестовое сообщение…")
            before = log_lines()
            subprocess.Popen([str(EXE_PATH if EXE_PATH.exists() else sys.executable), "--demo"],
                             creationflags=CREATE_NO_WINDOW)

            def check(n=0):
                lines = LOG_PATH.read_text(encoding="utf-8").splitlines()[before:] if LOG_PATH.exists() else []
                if any(x.startswith(("Demo sent", "Login rejected", "Portal error", "Unexpected")) for x in lines) or n > 30:
                    status.config(text="Готово, посмотри Telegram." if any(x.startswith("Demo sent") for x in lines)
                                  else "Не получилось: " + " / ".join(lines[-2:]))
                else:
                    self.root.after(2000, lambda: check(n + 1))
            check()

        def remove():
            from tkinter import messagebox
            if messagebox.askyesno(APP_NAME, "Удалить бота и сохранённые логин с паролем с этого компьютера?"):
                uninstall()
                self.screen("Бот удалён", "Логин, пароль и расписание удалены. Скачанный файл бота можно удалить.")

        def enable_sync():
            status.config(text="Включаю…")

            def work():
                import secrets_store
                from bot import sync
                return sync.SharedMemory(BOT_TOKEN, secrets_store.get("TELEGRAM_CHAT_ID")).enable()

            def done(created, err):
                status.config(text=f"Не получилось: {err}" if err else
                              ("Готово: бот закрепил служебное сообщение в Telegram. Теперь можно ставить бота "
                               "на второй компьютер — дублей не будет." if created else
                               "Уже включено: этот компьютер и так не дублирует уведомления другого."))
            self.background(work, done)

        self.ttk.Button(f, text="Прислать тестовое сообщение", command=demo).pack(anchor="w", pady=3)
        self.ttk.Button(f, text="Бот на двух компьютерах: не присылать дубли", command=enable_sync).pack(anchor="w", pady=3)
        self.ttk.Button(f, text="Сменить логин / пароль / Telegram", command=self.login_screen).pack(anchor="w", pady=3)
        self.ttk.Button(f, text="Удалить бота", command=remove).pack(anchor="w", pady=3)
        status.pack(anchor="w", pady=10)


# ---------------------------------------------------------------------- selftest
def selftest() -> int:
    """Runs on the CI Windows runner against the packaged exe."""
    import datetime as dt
    import tempfile
    from zoneinfo import ZoneInfo

    import keyring
    import secrets_store
    from bot.exams import parse_exams
    from bot.gcal import _event_id  # noqa: F401  (google-auth bundled)
    from bot.portal import _local_date

    out = []
    out.append(f"keyring backend: {type(keyring.get_keyring()).__module__}.{type(keyring.get_keyring()).__name__}")
    assert ("macOS" if IS_MAC else "WinVault") in out[-1], out[-1]
    secrets_store.set("SELFTEST", "x" * 2500)
    assert secrets_store.get("SELFTEST") == "x" * 2500
    secrets_store.delete("SELFTEST")
    assert secrets_store.get("SELFTEST") == ""
    assert dt.datetime(2026, 7, 1, 12, tzinfo=dt.timezone.utc).astimezone(ZoneInfo("Europe/Belgrade")).hour == 14
    assert _local_date("2026-09-24T22:00:00.000000Z") == "25.09.2026"
    html = ('<div id="task-1" class="task-schedule-class-course-wrap"><h3><small>05. 10. 2026 · контролни задатак'
            '</small> Хемија</h3><div class="task-schedule-note">Протеини</div></div>')
    assert parse_exams(html, "1")[0].subject == "Хемија"
    import requests
    assert requests.get("https://api.telegram.org", timeout=20).status_code < 500  # TLS certs bundled
    import tkinter
    tkinter.Tcl()  # Tcl/Tk bundled (the setup window needs it)
    from bot import sync  # noqa: F401  (device sync bundled)
    global APP_DIR  # noqa: PLW0603
    APP_DIR = Path(tempfile.mkdtemp())
    if IS_MAC:
        import plistlib
        plist = plistlib.loads(launchd_plist(EXE_PATH))
        assert plist["ProgramArguments"][1] == "--run" and len(plist["StartCalendarInterval"]) == 3
    else:
        register_task(Path(sys.executable))
        res = schtasks("/Query", "/TN", TASK_NAME, "/XML")
        assert "StartWhenAvailable>true" in res.stdout, res.stdout[:300]
        schtasks("/Delete", "/TN", TASK_NAME, "/F")
    out.append(f"token embedded: {bool(BOT_TOKEN)}")
    if "placeholder" not in BOT_TOKEN:
        out.append(f"telegram bot: @{tg('getMe')['username']}")  # proves the embedded token works
    print("\n".join(out + ["SELFTEST OK"]))
    return 0


def main() -> int:
    if "--run" in sys.argv:
        return run_check()
    if "--demo" in sys.argv:
        return run_check(demo=True)
    if "--selftest" in sys.argv:
        # Windowed exe: no console, and an uncaught error would open a blocking
        # dialog on the CI runner — so report through a file and an exit code.
        import contextlib
        import traceback
        with open("selftest.log", "w", encoding="utf-8") as f, contextlib.redirect_stdout(f):
            try:
                return selftest()
            except BaseException:  # noqa: BLE001
                traceback.print_exc(file=f)
                return 1
    App().start()
    return 0


if __name__ == "__main__":
    sys.exit(main())
