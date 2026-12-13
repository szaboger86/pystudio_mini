"""Claude-fiók: a gépen lévő Claude Code állapota, telepítése és a bejelentkezés.

Erre épül minden Claude-os funkció: a Ⓒ kódmagyarázat, a ✨ AI-segédek (ui/ai.py) és a
Claude Code panel (ui/claude_panel.py). A program nem kezel saját belépést: a `claude`
parancs a saját bejelentkezését használja (~/.claude), itt csak lekérdezzük és elindítjuk.

    claude auth status        → JSON: loggedIn, authMethod, subscriptionType, email …
    claude auth login         → böngészőt nyit; a jóváhagyás a localhost-ra tér vissza.
                                Ha nem sikerül, a claude.ai kódot mutat, és a parancs a
                                bemenetén várja („Paste code here if prompted >”).
    claude auth logout        → csak a Claude Code-ból jelentkezik ki, ezen a gépen.

Telepítés: a hivatalos telepítő (INSTALL_COMMAND) – sudo nélkül, a ~/.local/bin/claude helyre.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass

from PySide6.QtCore import QObject, QProcess, Qt, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui import explain

INSTALL_URL = "https://claude.ai/install.sh"
INSTALL_COMMAND = f"curl -fsSL {INSTALL_URL} | bash"
URL_RE = re.compile(r"https://\S+")

SUBSCRIPTIONS = {"pro": "Pro", "max": "Max", "team": "Team", "enterprise": "Enterprise", "free": "Free"}
AUTH_METHODS = {
    "claude.ai": "Claude-előfizetés",
    "console": "Anthropic Console (API, használat szerinti díj)",
    "api_key": "API-kulcs",
    "apiKey": "API-kulcs",
}


@dataclass
class Status:
    command: str | None = None  # a claude parancs útja (None: nincs telepítve)
    version: str = ""
    logged_in: bool = False
    unknown: bool = False  # régi / szokatlan Claude Code: az állapot nem derült ki
    method: str = ""
    subscription: str = ""
    email: str = ""

    @property
    def installed(self) -> bool:
        return self.command is not None

    @property
    def ready(self) -> bool:
        """Használható-e Claude (ismeretlen állapotnál nem tiltunk le semmit)."""
        return self.installed and (self.logged_in or self.unknown)

    def summary(self) -> str:
        if not self.installed:
            return "A Claude Code nincs telepítve."
        if self.unknown:
            return "A bejelentkezés állapota nem derült ki (régebbi Claude Code?)."
        if not self.logged_in:
            return "Nincs bejelentkezve."
        plan = SUBSCRIPTIONS.get(self.subscription.lower(), self.subscription)
        method = AUTH_METHODS.get(self.method, self.method)
        detail = f"{plan} előfizetés" if plan else method
        return f"✓ Bejelentkezve – {detail}" + (f" ({self.email})" if self.email else "")


class _Signals(QObject):
    changed = Signal()  # a fiók állapota megváltozott (be- / kijelentkezés, telepítés)


signals = _Signals()
_cache: Status | None = None


def _run(args: list[str], timeout: float = 8) -> tuple[int, str]:
    try:
        result = subprocess.run(args, capture_output=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return -1, ""
    return result.returncode, result.stdout.decode("utf-8", "replace")


def check() -> Status:
    """Friss lekérdezés (~0,1–0,3 mp); az eredményt megjegyzi a status() számára."""
    global _cache
    status = Status(command=explain.claude_command())
    if status.installed:
        code, out = _run([status.command, "--version"], timeout=5)
        if code == 0:
            status.version = out.strip().split(" ")[0]
        code, out = _run([status.command, "auth", "status"])
        try:
            data = json.loads(out)
        except ValueError:
            data = None
        if isinstance(data, dict) and "loggedIn" in data:
            status.logged_in = bool(data.get("loggedIn"))
            status.method = str(data.get("authMethod") or "")
            status.subscription = str(data.get("subscriptionType") or data.get("planTier") or "")
            status.email = str(data.get("email") or "")
        else:
            status.unknown = True
    changed = _cache is not None and (_cache.ready, _cache.installed) != (status.ready, status.installed)
    _cache = status
    if changed:
        signals.changed.emit()
    return status


def status() -> Status:
    """A legutóbbi állapot (első híváskor lekérdezi)."""
    return _cache if _cache is not None else check()


def ready() -> bool:
    return status().ready


def ensure_ready(parent: QWidget | None, what: str) -> bool:
    """Használható-e most Claude; ha nem, felajánlja a telepítést / bejelentkezést."""
    if status().ready or check().ready:
        return True
    installed = status().installed
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Information)
    box.setWindowTitle(what)
    box.setText(f"<b>{what}</b> – ehhez be kell jelentkezni a Claude-fiókba.")
    box.setInformativeText(
        ("A Claude Code még nincs telepítve ezen a gépen. " if not installed else "")
        + "Egy bejelentkezés kell, és utána működik a Ⓒ kódmagyarázat, a ✨ AI-segédek és a "
        "Claude Code panel is. (Beállítások → Claude → Fiók)"
    )
    go = box.addButton(
        "Telepítés és bejelentkezés…" if not installed else "Bejelentkezés…",
        QMessageBox.ButtonRole.AcceptRole,
    )
    box.addButton("Mégse", QMessageBox.ButtonRole.RejectRole)
    box.exec()
    return box.clickedButton() is go and run_setup(parent)


def logout(parent: QWidget) -> bool:
    current = status()
    if not current.installed:
        return False
    answer = QMessageBox.question(
        parent,
        "Kijelentkezés",
        "Kijelentkezel a Claude Code-ból ezen a gépen?\n\n"
        "Utána a Ⓒ magyarázat, a ✨ AI-segédek és a Claude Code panel nem működik, amíg újra "
        "be nem jelentkezel. A claude.ai a böngészőben ettől bejelentkezve marad.",
    )
    if answer != QMessageBox.StandardButton.Yes:
        return False
    _run([current.command, "auth", "logout"], timeout=15)
    check()
    signals.changed.emit()
    return True


# ------------------------------------------------------------------ telepítés + bejelentkezés


class SetupDialog(QDialog):
    """Telepítés (ha kell) és bejelentkezés egy ablakban – terminál nélkül.

    1. Telepítés: a hivatalos telepítő a háttérben, a kimenete az ablakban látszik.
    2. Bejelentkezés: `claude auth login` – megnyitja a böngészőt; a linket és egy
       kódbeillesztő mezőt is mutatunk arra az esetre, ha a böngésző nem nyílna meg,
       vagy a claude.ai kódot ad.
    3. Végén `claude auth status` → siker / hiba.
    """

    def __init__(self, parent: QWidget | None = None, console: bool = False) -> None:
        super().__init__(parent)
        self.setWindowTitle("Claude – telepítés és bejelentkezés")
        self.resize(560, 420)
        self._process: QProcess | None = None
        self._output = ""
        self._console = console

        layout = QVBoxLayout(self)
        self.title = QLabel()
        self.title.setStyleSheet("font-weight: bold; font-size: 11pt;")
        layout.addWidget(self.title)
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.TextFormat.RichText)
        self.text.setOpenExternalLinks(True)
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        layout.addWidget(self.text)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        layout.addWidget(self.progress)

        self.code_row = QWidget()
        code_layout = QHBoxLayout(self.code_row)
        code_layout.setContentsMargins(0, 0, 0, 0)
        self.code_edit = QLineEdit()
        self.code_edit.setPlaceholderText("Ha a böngésző kódot mutat, illeszd be ide")
        self.code_edit.returnPressed.connect(self._send_code)
        code_layout.addWidget(self.code_edit, 1)
        self.code_button = QPushButton("Mehet")
        self.code_button.clicked.connect(self._send_code)
        code_layout.addWidget(self.code_button)
        layout.addWidget(self.code_row)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(500)
        layout.addWidget(self.log, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.close_button = QPushButton("Mégse")
        self.close_button.clicked.connect(self.reject)
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)

        self.code_row.hide()
        self._installed_here = not status().installed
        if not self._installed_here:
            self._start_login()
        else:
            self._start_install()

    # ------------------------------------------------------------ lépések

    def _start_install(self) -> None:
        self.title.setText("1. A Claude Code telepítése")
        if shutil.which("curl") is None or shutil.which("bash") is None:
            self._fail(
                "A telepítéshez a <tt>curl</tt> parancs kell. Telepítsd így, majd próbáld újra:"
                "<br><tt>sudo apt install curl</tt>"
            )
            return
        self.text.setText(
            "A hivatalos telepítő fut a háttérben (rendszergazdai jog nem kell; a helye: "
            f"<tt>~/.local/bin/claude</tt>). Forrás: <a href='{INSTALL_URL}'>{INSTALL_URL}</a>"
        )
        self._run_process("bash", ["-c", INSTALL_COMMAND], self._install_finished)

    def _install_finished(self, code: int) -> None:
        if code != 0 or not check().installed:
            self._fail("A telepítés nem sikerült – a részletek lent láthatók.")
            return
        self._log("\n✓ A Claude Code telepítve.\n\n")
        signals.changed.emit()
        self._start_login()

    def _start_login(self) -> None:
        self.title.setText(("2. " if self._installed_here else "") + "Bejelentkezés a Claude-fiókba")
        self.text.setText(
            "Megnyitom a böngészőt – jelentkezz be a Claude-fiókodba, és hagyd jóvá a "
            "hozzáférést. Utána ez az ablak magától továbblép."
        )
        command = status().command
        args = ["auth", "login", "--console" if self._console else "--claudeai"]
        self._run_process(command, args, self._login_finished)

    def _login_finished(self, code: int) -> None:
        self.code_row.hide()
        current = check()
        if current.logged_in:
            self.progress.hide()
            self.title.setText("✓ Kész")
            self.text.setText(
                f"<b>{current.summary()}</b><br><br>Működik a Ⓒ kódmagyarázat, a ✨ AI-segédek "
                "és a Claude Code panel (Nézet → Claude Code panel)."
            )
            self.close_button.setText("Bezárás")
            self.close_button.clicked.disconnect()
            self.close_button.clicked.connect(self.accept)
            signals.changed.emit()
            return
        self._fail("A bejelentkezés nem fejeződött be." + (f" (kilépési kód: {code})" if code else ""))

    # ------------------------------------------------------------ folyamat

    def _run_process(self, program: str, args: list[str], on_done) -> None:
        self.progress.show()
        process = QProcess(self)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.readyReadStandardOutput.connect(lambda p=process: self._read(p))
        process.finished.connect(lambda code, _s, p=process: self._done(p, code, on_done))
        process.errorOccurred.connect(lambda _e, p=process: self._error(p))
        self._process = process
        self._log(f"$ {program.split('/')[-1]} {' '.join(args)}\n")
        process.start(program, args)

    def _read(self, process: QProcess) -> None:
        if process is not self._process:
            return
        chunk = bytes(process.readAllStandardOutput()).decode("utf-8", "replace")
        chunk = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", chunk)  # színkódok ki
        self._output += chunk
        self._log(chunk)
        if "auth" in " ".join(process.arguments()):
            url = next(iter(URL_RE.findall(self._output)), "")
            if url and not self.code_row.isVisible():
                self.text.setText(
                    self.text.text()
                    + f"<br><br>Ha nem nyílt meg a böngésző, kattints ide: <a href='{url}'>bejelentkező oldal</a>"
                )
                self.code_row.show()
                self.code_edit.setFocus()

    def _log(self, text: str) -> None:
        self.log.moveCursor(QTextCursor.MoveOperation.End)
        self.log.insertPlainText(text)
        self.log.ensureCursorVisible()

    def _send_code(self) -> None:
        code = self.code_edit.text().strip()
        if code and self._process is not None:
            self._process.write((code + "\n").encode("utf-8"))
            self.code_edit.clear()
            self._log("\n(kód elküldve)\n")

    def _done(self, process: QProcess, code: int, on_done) -> None:
        if process is not self._process:
            return
        self._read(process)
        self._process = None
        on_done(code)

    def _error(self, process: QProcess) -> None:
        if process is self._process and process.state() == QProcess.ProcessState.NotRunning:
            self._process = None
            self._fail(f"Nem sikerült elindítani: {process.errorString()}")

    def _fail(self, message: str) -> None:
        self.progress.hide()
        self.code_row.hide()
        self.text.setText(f"<span style='color:#c62828'>{message}</span>")
        self.close_button.setText("Bezárás")

    def _stop(self) -> None:
        process, self._process = self._process, None
        if process is not None and process.state() != QProcess.ProcessState.NotRunning:
            process.kill()
            process.waitForFinished(1000)

    def done(self, result: int) -> None:  # Mégse / Bezárás / Esc
        self._stop()
        check()
        super().done(result)


def run_setup(parent: QWidget | None = None, console: bool = False) -> bool:
    """Telepítő / bejelentkező ablak. True, ha a végén használható a Claude."""
    SetupDialog(parent, console=console).exec()
    return status().ready
