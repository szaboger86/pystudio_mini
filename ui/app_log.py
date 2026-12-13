"""Alkalmazásnapló: mi történt a PyStudio-val, és hogyan ért véget egy futás.

Hely: ~/.local/share/<APP_ID>/logs/pystudio.log (1 MB-onként forgatva, 3 régi
példány). Súgó → Napló… ablakban olvasható (ui/log_window.py).

Mit ír bele:
  - indulás / kilépés jelölősorok („=== Indulás [PID n]”, „=== Kilépés [PID n]”);
    ha egy előző futásnak nincs kilépés-sora, induláskor figyelmeztetés kerül
    a naplóba (összeomlás, SIGKILL / memóriahiány, áramszünet)
  - el nem kapott Python-kivételek (főszál és mellékszálak) teljes traceback-kel
  - a Qt figyelmeztetései (qWarning, qCritical)
  - leállítási jelek (SIGTERM, SIGHUP, SIGINT): a program ilyenkor nem „hal meg”
    szó nélkül, hanem naplóz, vészmentést ír, és szabályosan kilép; a naplóba
    a jel küldésekor futó kill / pkill / killall parancsok is bekerülnek (tipp,
    hogy ki küldte)
  - natív összeomlás (SIGSEGV, SIGBUS…): a faulthandler a Python-hívásláncot
    egy crash-<PID>.txt fájlba írja, a következő induláskor ez átkerül a naplóba

Használat (main.py):
    app_log.setup()                           # QApplication előtt
    app = QApplication(sys.argv)
    app_log.install_qt(app, on_terminate)     # Qt-üzenetek + leállítási jelek
    code = app.exec()
    app_log.mark_exit(code)
"""

from __future__ import annotations

import faulthandler
import logging
import os
import re
import signal
import socket
import sys
import threading
import traceback
from collections.abc import Callable
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app_version import APP_ID, APP_VERSION

log = logging.getLogger("pystudio")

_START = "=== Indulás"
_EXIT = "=== Kilépés"
_MARK = re.compile(r"=== (Indulás|Kilépés) \[PID (\d+)\]")
_SIGNALS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)

# Az előző futásokról talált gondok (a főablak induláskor jelezheti)
previous_problems: list[str] = []
_unfinished_pids: list[int] = []

_crash_stream = None
_wakeup_sockets: tuple[socket.socket, socket.socket] | None = None
_notifier = None
_pending: list[int] = []
_exit_reason = ""


# ---------------------------------------------------------------------- helyek

def log_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / APP_ID / "logs"


def log_file() -> Path:
    return log_dir() / "pystudio.log"


def _signal_file(pid: int) -> Path:
    return log_dir() / f"signal-{pid}.txt"


def _crash_file(pid: int) -> Path:
    return log_dir() / f"crash-{pid}.txt"


# ---------------------------------------------------------------------- beállítás

def setup() -> None:
    """A naplózás indítása – a QApplication létrehozása előtt hívd."""
    folder = log_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        return  # napló nélkül is menjen a program
    _check_previous_runs()

    handler = RotatingFileHandler(log_file(), maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter(
        "%(asctime)s [%(process)d] %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S"
    ))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False

    global _crash_stream
    try:
        _crash_stream = open(_crash_file(os.getpid()), "w", encoding="utf-8")  # noqa: SIM115
        faulthandler.enable(file=_crash_stream, all_threads=True)
    except OSError:
        _crash_stream = None

    sys.excepthook = _excepthook
    threading.excepthook = _thread_excepthook

    try:
        from PySide6 import __version__ as pyside_version
    except ImportError:
        pyside_version = "?"
    log.info("%s [PID %d] – PyStudio Mini %s, Python %s, PySide6 %s, %s",
             _START, os.getpid(), APP_VERSION, sys.version.split()[0], pyside_version,
             " ".join(sys.argv))
    for problem in previous_problems:
        log.warning(problem)
    # Lezárás, hogy a következő indulás ne jelezze újra ugyanazt
    for pid in _unfinished_pids:
        log.info("%s [PID %d] – nem szabályos (utólag, induláskor észlelve)", _EXIT, pid)


def _check_previous_runs() -> None:
    """Melyik korábbi futásnak nincs kilépés-sora, és van-e összeomlási nyom."""
    path = log_file()
    unfinished: dict[int, str] = {}
    if path.exists():
        try:
            with path.open("rb") as f:
                f.seek(max(0, path.stat().st_size - 400_000))
                text = f.read().decode("utf-8", "replace")
        except OSError:
            text = ""
        last_line: dict[int, str] = {}
        for line in text.splitlines():
            pid_match = re.match(r"\S+ \S+ \[(\d+)\]", line)
            if pid_match:
                last_line[int(pid_match.group(1))] = line
            mark = _MARK.search(line)
            if not mark:
                continue
            pid = int(mark.group(2))
            if mark.group(1) == "Indulás":
                unfinished[pid] = line[:19]
            else:
                unfinished.pop(pid, None)
        for pid, started in unfinished.items():
            if _alive(pid):
                continue  # egy másik, most is futó példány
            _unfinished_pids.append(pid)
            previous_problems.append(
                f"Az előző futás (PID {pid}, indult: {started}) nem szabályosan ért véget – "
                "összeomlás, SIGKILL (pl. memóriahiány) vagy áramszünet. "
                f"Utolsó bejegyzése: {last_line.get(pid, '–')}"
            )
    for note in log_dir().glob("signal-*.txt"):
        try:
            previous_problems.append(note.read_text(encoding="utf-8", errors="replace").strip())
            note.unlink()
        except OSError:
            continue
    for crash in log_dir().glob("crash-*.txt"):
        try:
            pid = int(crash.stem.split("-", 1)[1])
        except ValueError:
            continue
        if pid == os.getpid() or _alive(pid):
            continue
        try:
            content = crash.read_text(encoding="utf-8", errors="replace").strip()
            crash.unlink()
        except OSError:
            continue
        if content:
            previous_problems.append(
                f"Az előző futás (PID {pid}) összeomlott. A faulthandler nyoma:\n{content}"
            )


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # Újrahasznosított PID: csak akkor él „a mi” példányunk, ha az is python
    try:
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return True
    return b"main.py" in cmdline or b"pystudio" in cmdline


# ---------------------------------------------------------------------- kivételek

def _excepthook(exc_type, exc, tb) -> None:
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc, tb)
        return
    log.error("El nem kapott kivétel:\n%s", "".join(traceback.format_exception(exc_type, exc, tb)).rstrip())
    sys.__excepthook__(exc_type, exc, tb)


def _thread_excepthook(args) -> None:
    name = args.thread.name if args.thread else "?"
    log.error("El nem kapott kivétel a(z) %s szálon:\n%s", name, "".join(
        traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)
    ).rstrip())


# ---------------------------------------------------------------------- Qt + jelek

def install_qt(app, on_terminate: Callable[[str], None]) -> None:
    """Qt-üzenetek a naplóba, és a leállítási jelek kezelése az eseményhurokban.

    A Python jelkezelője csak akkor fut, ha az interpreter kap vezérlést; a Qt
    eseményhurka alatt ezt egy socketpár + QSocketNotifier ébreszti fel."""
    from PySide6.QtCore import QSocketNotifier, QtMsgType, qInstallMessageHandler

    levels = {
        QtMsgType.QtWarningMsg: logging.WARNING,
        QtMsgType.QtCriticalMsg: logging.ERROR,
        QtMsgType.QtFatalMsg: logging.CRITICAL,
    }

    def qt_handler(msg_type, context, message):
        level = levels.get(msg_type)
        if level is not None:
            where = f" ({context.file}:{context.line})" if context and context.file else ""
            log.log(level, "Qt: %s%s", message, where)
        if msg_type != QtMsgType.QtDebugMsg:
            sys.stderr.write(message + "\n")

    qInstallMessageHandler(qt_handler)

    global _wakeup_sockets, _notifier
    try:
        reader, writer = socket.socketpair()
        reader.setblocking(False)
        writer.setblocking(False)
        signal.set_wakeup_fd(writer.fileno())
    except (OSError, ValueError):
        return
    _wakeup_sockets = (reader, writer)

    def python_handler(signum, _frame):
        _pending.append(signum)
        _pending_senders.setdefault(signum, _kill_commands())

    for signum in _SIGNALS:
        signal.signal(signum, python_handler)

    def wake():
        try:
            reader.recv(64)
        except OSError:
            pass
        while _pending:
            signum = _pending.pop(0)
            name = signal.Signals(signum).name
            senders = _pending_senders.pop(signum, [])
            hint = ("\n  A jel pillanatában futó leállító parancsok:\n    " + "\n    ".join(senders)
                    if senders else "\n  (A küldő nem azonosítható – kill/pkill már nem futott.)")
            log.warning("Leállítási jel érkezett: %s. A program vészmentéssel kilép.%s", name, hint)
            global _exit_reason
            _exit_reason = f"leállítási jelre ({name})"
            try:
                _signal_file(os.getpid()).write_text(
                    f"Az előző futást (PID {os.getpid()}) {name} jellel leállították."
                    + (("\nA jel pillanatában futó leállító parancsok:\n  " + "\n  ".join(senders))
                       if senders else "\nA küldő nem azonosítható."),
                    encoding="utf-8",
                )
            except OSError:
                pass
            on_terminate(name)

    _notifier = QSocketNotifier(reader.fileno(), QSocketNotifier.Type.Read, app)
    _notifier.activated.connect(wake)


_pending_senders: dict[int, list[str]] = {}


def _kill_commands() -> list[str]:
    """Tipp a küldőhöz: a most futó kill / pkill / killall folyamatok és szülőjük."""
    found = []
    own = os.getpid()
    try:
        entries = os.listdir("/proc")
    except OSError:
        return found
    for entry in entries:
        if not entry.isdigit() or int(entry) == own:
            continue
        try:
            comm = Path(f"/proc/{entry}/comm").read_text().strip()
            if comm not in ("kill", "pkill", "killall", "timeout"):
                continue
            cmd = Path(f"/proc/{entry}/cmdline").read_bytes().replace(b"\0", b" ").decode(
                "utf-8", "replace").strip()
            parent = _parent_of(entry)
            found.append(f"PID {entry}: {cmd}" + (f"   ← szülő: {parent}" if parent else ""))
        except OSError:
            continue
    return found


def _parent_of(pid: str) -> str:
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("PPid:"):
                ppid = line.split()[1]
                cmd = Path(f"/proc/{ppid}/cmdline").read_bytes().replace(b"\0", b" ")
                return f"PID {ppid}: {cmd.decode('utf-8', 'replace').strip()[:300]}"
    except (OSError, IndexError):
        pass
    return ""


def mark_exit(code: int) -> None:
    """Szabályos (vagy jelre történt) kilépés rögzítése – a jelölősor miatt a
    következő indulás tudja, hogy ez a futás nem omlott össze."""
    reason = _exit_reason or "szabályos"
    log.info("%s [PID %d] – %s, kilépési kód: %d", _EXIT, os.getpid(), reason, code)
    if _crash_stream is not None:
        try:
            faulthandler.disable()
            _crash_stream.close()
            _crash_file(os.getpid()).unlink(missing_ok=True)
        except OSError:
            pass
    logging.shutdown()
