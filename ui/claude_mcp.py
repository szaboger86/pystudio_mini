"""MCP-szerverek: a Claude Code-hoz kötött MCP-szerverek állapota és a Node.js telepítése.

Sok MCP-szerver (pl. a desktop-commander plugin) `npx`-szel indul. Ha a gépen nincs Node.js,
a Claude Code csak annyit ír, hogy „Executable not found in $PATH: npx”. Itt ezt lehet
megnézni és megjavítani terminál nélkül (Beállítások → Claude → MCP-szerverek).

    claude mcp list  → szerverenként egy sor: „név: parancs / URL - ✔ Connected”
                       (a felhasználói, plugin- és claude.ai-szerverek; minden szervert
                       elindít egy pillanatra, ezért pár másodperc)

Node.js telepítése: `pkexec apt-get install -y nodejs npm` – a KDE grafikus jelszókérő
ablakával, a kimenet az ablakban látszik.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, Qt, QTimer, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui import explain

NODE_PACKAGES = ["nodejs", "npm"]
LIST_TIMEOUT_MS = 90_000  # az első npx-indítás letölti a csomagot – ez eltarthat
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
LINE_RE = re.compile(r"^(?P<name>[^\s].*?): (?P<target>.+) - (?P<state>.+)$")


@dataclass
class Server:
    name: str
    target: str  # indító parancs vagy URL
    state: str  # pl. „✔ Connected”, „✗ Failed to connect”

    @property
    def ok(self) -> bool:
        state = self.state.lower()
        return "✔" in self.state or ("connected" in state and "fail" not in state)

    @property
    def needs_npx(self) -> bool:
        return self.target.split(" ", 1)[0] in ("npx", "npm", "node")

    @property
    def display_name(self) -> str:
        # „plugin:desktop-commander:desktop-commander” → „desktop-commander (plugin)”
        if self.name.startswith("plugin:"):
            return f"{self.name.rsplit(':', 1)[-1]} (plugin)"
        if self.name.startswith("claude.ai "):
            return f"{self.name.removeprefix('claude.ai ')} (claude.ai)"
        return self.name


def parse_list(text: str) -> list[Server]:
    """A `claude mcp list` kimenetéből a szerverek (a fejléc- és üres sorokat kihagyja)."""
    servers = []
    for line in ANSI_RE.sub("", text).splitlines():
        match = LINE_RE.match(line.strip())
        if match:
            servers.append(Server(match["name"], match["target"].strip(), match["state"].strip()))
    return servers


def node_status() -> str | None:
    """A Node.js verziója (pl. „v20.19.2”), ha van `node` és `npx`; különben None."""
    node = shutil.which("node")
    if node is None or shutil.which("npx") is None:
        return None
    try:
        out = subprocess.run([node, "--version"], capture_output=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return "?"
    return out.stdout.decode("utf-8", "replace").strip() or "?"


def can_install_node() -> bool:
    return shutil.which("pkexec") is not None and shutil.which("apt-get") is not None


class Checker(QObject):
    """A `claude mcp list` a háttérben. finished(szerverek, hibaüzenet) – siker esetén
    az üzenet üres."""

    finished = Signal(list, str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._process: QProcess | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._timeout)

    def running(self) -> bool:
        return self._process is not None

    def start(self) -> None:
        if self._process is not None:
            return
        command = explain.claude_command()
        if command is None:
            self.finished.emit([], "A Claude Code nincs telepítve (Fiók fül).")
            return
        process = QProcess(self)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        # Semleges mappa: a projekt .mcp.json-ja ne keveredjen bele
        process.setWorkingDirectory(str(Path.home()))
        process.finished.connect(lambda code, _s, p=process: self._done(p, code))
        process.errorOccurred.connect(lambda _e, p=process: self._error(p))
        self._process = process
        self._timer.start(LIST_TIMEOUT_MS)
        process.start(command, ["mcp", "list"])

    def stop(self) -> None:
        process, self._process = self._process, None
        self._timer.stop()
        if process is not None and process.state() != QProcess.ProcessState.NotRunning:
            process.kill()
            process.waitForFinished(1000)

    def _done(self, process: QProcess, code: int) -> None:
        if process is not self._process:
            return
        self._process = None
        self._timer.stop()
        text = bytes(process.readAll()).decode("utf-8", "replace")
        servers = parse_list(text)
        if servers or code == 0:
            self.finished.emit(servers, "")
        else:
            self.finished.emit([], ANSI_RE.sub("", text).strip() or f"Kilépési kód: {code}")

    def _error(self, process: QProcess) -> None:
        if process is self._process and process.state() == QProcess.ProcessState.NotRunning:
            self._process = None
            self._timer.stop()
            self.finished.emit([], f"Nem sikerült elindítani: {process.errorString()}")

    def _timeout(self) -> None:
        if self._process is not None:
            self.stop()
            self.finished.emit([], "Az ellenőrzés 90 másodperc alatt sem fejeződött be – megszakítva.")


class NodeInstallDialog(QDialog):
    """Node.js (node, npm, npx) telepítése apt-tal, grafikus jelszókéréssel (pkexec)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Node.js telepítése")
        self.resize(560, 380)
        self._process: QProcess | None = None

        layout = QVBoxLayout(self)
        self.title = QLabel("Node.js telepítése (node, npm, npx)")
        self.title.setStyleSheet("font-weight: bold; font-size: 11pt;")
        layout.addWidget(self.title)
        self.text = QLabel(
            "A Debian csomagjait teszem fel: <tt>" + " ".join(NODE_PACKAGES) + "</tt>. "
            "Ehhez rendszergazdai jog kell – a jelszót a rendszer saját ablaka kéri."
        )
        self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(self.text)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        layout.addWidget(self.progress)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(1000)
        layout.addWidget(self.log, 1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.close_button = QPushButton("Mégse")
        self.close_button.clicked.connect(self.reject)
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)

        if not can_install_node():
            self._fail(
                "Itt nem tudom elindítani a telepítést (nincs <tt>pkexec</tt> vagy <tt>apt-get</tt>). "
                "Terminálban:<br><tt>sudo apt install " + " ".join(NODE_PACKAGES) + "</tt>"
            )
            return
        args = ["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y", *NODE_PACKAGES]
        process = QProcess(self)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.readyReadStandardOutput.connect(self._read)
        process.finished.connect(lambda code, _s: self._finished(code))
        process.errorOccurred.connect(self._error)
        self._process = process
        self._log("$ pkexec " + " ".join(args) + "\n")
        process.start("pkexec", args)

    def _read(self) -> None:
        if self._process is not None:
            chunk = bytes(self._process.readAllStandardOutput()).decode("utf-8", "replace")
            self._log(ANSI_RE.sub("", chunk))

    def _log(self, text: str) -> None:
        self.log.moveCursor(QTextCursor.MoveOperation.End)
        self.log.insertPlainText(text)
        self.log.ensureCursorVisible()

    def _finished(self, code: int) -> None:
        self._read()
        self._process = None
        version = node_status()
        if code == 0 and version:
            self.progress.hide()
            self.title.setText("✓ Kész")
            self.text.setText(
                f"<b>Node.js {version} telepítve.</b><br><br>Az MCP-szerverek a Claude Code "
                "következő indulásakor csatlakoznak: a Claude Code panelen kezdj új beszélgetést, "
                "a Claude desktop appot / terminálos claude-ot indítsd újra."
            )
            self.close_button.setText("Bezárás")
            self.close_button.clicked.disconnect()
            self.close_button.clicked.connect(self.accept)
        elif code in (126, 127):  # pkexec: a jelszókérés megszakítva / nincs jogosultság
            self._fail("A jelszókérés megszakadt vagy nem sikerült – a telepítés nem indult el.")
        else:
            self._fail(f"A telepítés nem sikerült (kilépési kód: {code}) – a részletek lent láthatók.")

    def _error(self, _error) -> None:
        if self._process is not None and self._process.state() == QProcess.ProcessState.NotRunning:
            message = self._process.errorString()
            self._process = None
            self._fail(f"Nem sikerült elindítani: {message}")

    def _fail(self, message: str) -> None:
        self.progress.hide()
        self.text.setText(f"<span style='color:#c62828'>{message}</span>")
        self.close_button.setText("Bezárás")

    def done(self, result: int) -> None:  # Mégse / Bezárás / Esc
        # A pkexec alatt futó apt-ot nem lőjük le félúton (rendszergazdaként fut, és a
        # dpkg-t félbehagyott állapotban hagyná): amíg fut, az ablak nyitva marad.
        if self._process is not None and self._process.state() != QProcess.ProcessState.NotRunning:
            self.text.setText(self.text.text() + "<br><i>A telepítés még fut – megvárom a végét.</i>")
            return
        super().done(result)


def install_node(parent: QWidget | None = None) -> bool:
    """Telepítő ablak. True, ha a végén van node és npx."""
    NodeInstallDialog(parent).exec()
    return node_status() is not None
