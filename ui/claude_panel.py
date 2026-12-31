"""Claude Code panel – beszélgetés a gépen lévő Claude Code-dal, a VS Code-os bővítmény mintájára.

Nézet → Claude Code panel (Ctrl+Alt+C): a főablak jobb szélén, teljes magasságban.

Működés: egy tartós `claude -p` folyamat a projekt mappájában, stream-json be- és kimenettel
(ugyanaz a protokoll, amit a Claude Agent SDK használ):
  - a válasz szövege élőben jelenik meg (--include-partial-messages)
  - az eszközhívások (Read, Edit, Bash …) sorban látszanak, eredménnyel (✓ / ✗)
  - ha Claude olyat tenne, amihez engedély kell, a panel alján rákérdez
    (--permission-prompt-tool stdio → `can_use_tool` vezérlőkérés): Engedélyezés /
    Mindig (ebben a beszélgetésben) / Elutasítás – a beírt szöveg az elutasítás indoka
  - a módosított fájlok a szerkesztőben újratöltődnek (files_changed jel)

A ✨ AI-segédekkel (ui/ai.py) szemben itt Claude a projektben dolgozik: olvas, és – engedéllyel
vagy „Szerkeszthet” módban – ír is. A Claude Code saját beállításai (CLAUDE.md, engedélyek,
MCP-k) érvényesek, a keret a felhasználó előfizetéséből megy.
"""

from __future__ import annotations

import base64
import html
import json
import re
import time
import uuid
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QEvent,
    QFileSystemWatcher,
    QIODevice,
    QObject,
    QProcess,
    Property,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSettings,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QIcon,
    QImage,
    QKeyEvent,
    QPainter,
    QPalette,
    QPen,
    QPixmap,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QTextBrowser,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app_version import APP_ID
from ui import ai, app_log, claude_account, claude_history, explain
from ui.git_ops import human_time
from ui.theme import theme_signals

SYSTEM_PROMPT = (
    "A PyStudio Mini fejlesztőkörnyezet Claude Code paneljében beszélgetsz a felhasználóval. "
    "Magyarul válaszolj; a szakszavak maradhatnak angolul. Fájlra hivatkozva a projekt "
    "gyökeréhez képesti utat írd `fájl:sor` alakban – a panel ezt kattinthatóvá teszi."
)

# (érték, felirat, súgó, ikonjel) – az érték a --permission-mode kapcsoló
MODES = (
    ("default", "Engedélyt kér", "Fájlírás, parancs futtatása előtt rákérdez (ajánlott).", "?"),
    ("acceptEdits", "Szerkeszthet",
     "A projektben kérdés nélkül szerkeszt és parancsot futtat; csak kockázatos lépésnél kérdez "
     "(push, törlés, sudo, telepítés, projekten kívüli fájl, MCP-eszköz).", "✎"),
    ("plan", "Csak tervez", "Csak olvas és tervet készít – semmit nem módosít.", "☰"),
)
# (érték, felirat, súgó, ikonjel) – üres érték: a Claude Code saját alapértelmezett modellje
MODELS = (
    ("", "Alapértelmezett modell",
     "Amit a Claude Code a fiókodhoz alapból választ – ha nem tudod, melyiket kérd, ez a jó kezdés.", "A"),
    ("opus", "Opus",
     "A legerősebb: összetett, többlépéses feladatokra, nagyobb átalakításra, nehéz hibák felderítésére "
     "és tervezésre. Lassabb, és a használati keretből többet fogyaszt.", "O"),
    ("sonnet", "Sonnet",
     "Kiegyensúlyozott: gyors és ügyes – a mindennapi kódoláshoz, hibajavításhoz, új funkciókhoz "
     "általában ez a legjobb választás.", "S"),
    ("haiku", "Haiku",
     "A leggyorsabb és legkíméletesebb: egyszerű kérdésekhez, kis módosításokhoz, magyarázathoz, "
     "gyors átnézéshez. Összetett feladatnál gyengébb.", "H"),
)
ICON_SIZE = 20


def glyph_icon(glyph: str, colour: QColor, round_frame: bool) -> QIcon:
    """Kis ikon egy jelből, kerettel (kör: mód, lekerekített négyzet: modell) – a téma
    szövegszínével, így világos és sötét módban is látszik; rendszerikon nem kell hozzá."""
    ratio = 2  # éles HiDPI kijelzőn is
    pixmap = QPixmap(ICON_SIZE * ratio, ICON_SIZE * ratio)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(colour)
    pen.setWidthF(1.4)
    painter.setPen(pen)
    rect = QRectF(1.5, 1.5, ICON_SIZE - 3, ICON_SIZE - 3)
    if round_frame:
        painter.drawEllipse(rect)
    else:
        painter.drawRoundedRect(rect, 4, 4)
    font = painter.font()
    font.setBold(True)
    font.setPixelSize(11)
    painter.setFont(font)
    painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, glyph)
    painter.end()
    return QIcon(pixmap)
EDIT_TOOLS = {"Edit", "MultiEdit", "Write", "NotebookEdit"}
RENDER_INTERVAL_MS = 60
MAX_RESULT_LINES = 6


def _settings() -> QSettings:
    return QSettings(APP_ID, APP_ID)


# ------------------------------------------------------------------ beállítások (közös a
# Beállítások ablak Claude → Claude Code panel fülével; változáskor minden panel frissül)

DIRTY_TAB_MODES = {
    "notify": ("Csak szóljon – a fül változatlan marad (alapértelmezett)",
               ("A mentetlen változásaid megmaradnak; Claude módosítása a lemezen van. Mentéskor "
                "a te változatod írja felül.")),
    "ask": ("Kérdezze meg, újratöltse-e",
            "Újratöltéskor a fül mentetlen változásai elvesznek (a helyi előzményekben megvannak)."),
}


# A „Mindig” gomb hatóköre – az engedélyszabály hová kerüljön
ALWAYS_SCOPES = {
    "project": ("Ebben a projektben (alapértelmezett)",
                "A szabály a projekt .claude/settings.local.json fájljába kerül, így a következő "
                "beszélgetésekben sem kérdez rá újra. Ez a fájl a te gépedre szól, nem kerül gitbe."),
    "session": ("Csak ebben a beszélgetésben",
                "Új beszélgetésnél (vagy a PyStudio újraindítása után) ugyanarra újra rákérdez."),
}


# „Szerkeszthet” módban ezekre a parancsokra mégis rákérdez (a többit a panel engedélyezi)
RISKY_COMMANDS = re.compile(
    r"""
    \bgit\s+(push|reset\s+--hard|clean|filter-branch|update-ref|reflog\s+expire)\b
    | \bgit\s+branch\s+-[a-zA-Z]*D | \bgit\s+(checkout|restore)\s+(--\s|\.) | \bgit\s+stash\s+(drop|clear)\b
    | \bgh\s | \brm\s+-[a-zA-Z]*[rf] | \b(sudo|pkexec|su|doas)\b | \b(dd|mkfs\S*|shred|wipefs)\b
    | \b(chmod|chown)\s+-[a-zA-Z]*R | \b(apt|apt-get|dpkg|snap|flatpak)\s+(install|remove|purge|-i|-r)
    | \bpip3?\s+(install|uninstall) | \b(curl|wget)\b[^|]*\|\s*(ba|z)?sh\b
    | \b(shutdown|reboot|poweroff|systemctl|kill|pkill|killall)\b | >\s*/dev/(sd|nvme)
    """,
    re.VERBOSE,
)


def needs_question(tool: str, data: dict, root: Path | None) -> bool:
    """„Szerkeszthet” módban: True, ha erre a kérésre mégis rá kell kérdezni."""
    if tool.startswith("mcp__"):
        return True  # külső szolgáltatás (pl. Drive megosztás) – mindig kérdez
    if tool == "Bash":
        return bool(RISKY_COMMANDS.search(str(data.get("command", ""))))
    path = data.get("file_path") or data.get("notebook_path")
    if tool in EDIT_TOOLS and path:
        if root is None:
            return True
        try:
            Path(path).resolve().relative_to(root)
        except ValueError:
            return True  # projekten kívüli fájl
        return False
    return False


class _Prefs(QObject):
    changed = Signal(str)  # a megváltozott kulcs: mode / model / instructions / dirty_tab


prefs = _Prefs()


def saved_mode() -> str:
    value = str(_settings().value("claude_panel/mode", "default"))
    return value if value in {m[0] for m in MODES} else "default"


def saved_model() -> str:
    value = str(_settings().value("claude_panel/model", ""))
    return value if value in {m[0] for m in MODELS} else ""


def instructions() -> str:
    return str(_settings().value("claude_panel/instructions", "")).strip()


def dirty_tab_mode() -> str:
    value = str(_settings().value("claude_panel/dirty_tab", "notify"))
    return value if value in DIRTY_TAB_MODES else "notify"


def always_scope() -> str:
    value = str(_settings().value("claude_panel/always_scope", "project"))
    return value if value in ALWAYS_SCOPES else "project"


def set_pref(key: str, value: str) -> None:
    _settings().setValue(f"claude_panel/{key}", value)
    prefs.changed.emit(key)


def system_prompt() -> str:
    extra = instructions()
    return SYSTEM_PROMPT + (f"\n\nA felhasználó saját utasítása:\n{extra}" if extra else "")


# ------------------------------------------------------------------ hibás beállításfájl


def settings_files(root: Path | None) -> list[Path]:
    """A Claude Code beállításfájljai, amiket a panel folyamata is beolvas."""
    files = [Path.home() / ".claude" / "settings.json"]
    if root is not None:
        files += [root / ".claude" / "settings.json", root / ".claude" / "settings.local.json"]
    return files


def settings_problems(root: Path | None) -> list[tuple[Path, int, int, str]]:
    """Hibás JSON-ú beállításfájlok: (út, sor, oszlop, hiba). A Claude Code az ilyen fájlt
    egészében kihagyja – a terminálban rákérdez, a panelen (claude -p) szó nélkül."""
    problems = []
    for path in settings_files(root):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if not text.strip():
            continue
        try:
            json.loads(text)
        except json.JSONDecodeError as exc:
            problems.append((path, exc.lineno, exc.colno, exc.msg))
    return problems


# ------------------------------------------------------------------ folyamat


class ClaudeSession(QObject):
    """Egy tartós `claude -p` folyamat stream-json protokollal.

    event(dict)  – minden kimeneti üzenet (assistant, user, result, stream_event …)
    exited(int, str) – a folyamat leállt (kilépési kód, a hibakimenet vége)
    """

    event = Signal(dict)
    exited = Signal(int, str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._process: QProcess | None = None
        self._buffer = b""
        self.session_id: str | None = None

    @property
    def running(self) -> bool:
        return (
            self._process is not None
            and self._process.state() != QProcess.ProcessState.NotRunning
        )

    def start(self, cwd: Path, model: str, mode: str, resume: str | None = None) -> str | None:
        """Elindítja a folyamatot; hibánál a hibaüzenetet adja vissza."""
        command = explain.claude_command()
        if command is None:
            return (
                "Nem találom a Claude Code parancsot (claude). Telepítés és bejelentkezés "
                "után működik (terminálban: claude)."
            )
        self.stop()
        args = [
            "-p",
            "--input-format", "stream-json",
            "--output-format", "stream-json",
            "--verbose",
            "--include-partial-messages",
            "--permission-prompt-tool", "stdio",
            "--permission-mode", mode,
            "--append-system-prompt", system_prompt(),
        ]
        if model:
            args += ["--model", model]
        if resume:
            args += ["--resume", resume]
        process = QProcess(self)
        process.setProgram(command)
        process.setArguments(args)
        process.setWorkingDirectory(str(cwd))
        process.readyReadStandardOutput.connect(lambda p=process: self._read(p))
        process.finished.connect(lambda code, _s, p=process: self._finished(p, code))
        process.errorOccurred.connect(lambda _e, p=process: self._error(p))
        self._process = process
        self._buffer = b""
        process.start()
        if not process.waitForStarted(5000):
            self._process = None
            app_log.log.error("Claude Code nem indult el (%s): %s", cwd, process.errorString())
            return f"A Claude Code nem indult el: {process.errorString()}"
        app_log.log.info("Claude Code indult (PID %s, mappa: %s)", process.processId(), cwd)
        self.control({"subtype": "initialize"})
        return None

    def stop(self) -> None:
        process, self._process = self._process, None
        if process is not None and process.state() != QProcess.ProcessState.NotRunning:
            process.closeWriteChannel()
            process.terminate()
            if not process.waitForFinished(1500):
                process.kill()
                process.waitForFinished(500)

    def _write(self, message: dict) -> None:
        if self.running:
            self._process.write((json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8"))

    def send_user(self, text: str, images: list[tuple[str, str]] | None = None) -> None:
        """images: (media_type, base64) párok – a szöveg mellé képblokkként kerülnek."""
        if images:
            content: str | list[dict] = [
                {"type": "image", "source": {"type": "base64", "media_type": media, "data": data}}
                for media, data in images
            ]
            if text:
                content.append({"type": "text", "text": text})
        else:
            content = text
        self._write({"type": "user", "message": {"role": "user", "content": content}})

    def control(self, request: dict) -> None:
        self._write(
            {"type": "control_request", "request_id": uuid.uuid4().hex, "request": request}
        )

    def respond(self, request_id: str, response: dict | None = None, error: str = "") -> None:
        if error:
            body = {"subtype": "error", "request_id": request_id, "error": error}
        else:
            body = {"subtype": "success", "request_id": request_id, "response": response or {}}
        self._write({"type": "control_response", "response": body})

    def _read(self, process: QProcess) -> None:
        if process is not self._process:
            return
        self._buffer += bytes(process.readAllStandardOutput())
        *lines, self._buffer = self._buffer.split(b"\n")
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if isinstance(message, dict):
                if message.get("session_id"):
                    self.session_id = message["session_id"]
                self.event.emit(message)

    def _finished(self, process: QProcess, code: int) -> None:
        if process is not self._process:
            return
        self._read(process)
        self._process = None
        err = bytes(process.readAllStandardError()).decode("utf-8", "replace").strip()
        if code == 0:
            app_log.log.info("Claude Code kilépett (kód: 0)")
        else:
            app_log.log.warning("Claude Code kilépett (kód: %s)%s", code, f":\n{err[-2000:]}" if err else "")
        self.exited.emit(code, err[-2000:])

    def _error(self, process: QProcess) -> None:
        if process is self._process and process.state() == QProcess.ProcessState.NotRunning:
            app_log.log.error("Claude Code folyamathiba: %s", process.errorString())
            self._process = None
            self.exited.emit(-1, process.errorString())


# ------------------------------------------------------------------ segédek


def tool_summary(name: str, data: dict, root: Path | None) -> str:
    """Egy eszközhívás rövid leírása (pl. a parancs, a fájl útja)."""

    def rel(path: str) -> str:
        if root and path:
            try:
                return Path(path).resolve().relative_to(root).as_posix()
            except (ValueError, OSError):
                pass
        return path

    if name == "Bash":
        return str(data.get("command", ""))
    for key in ("file_path", "notebook_path", "path"):
        if data.get(key):
            return rel(str(data[key]))
    for key in ("pattern", "url", "query", "description", "skill", "prompt"):
        if data.get(key):
            return str(data[key])
    text = json.dumps(data, ensure_ascii=False)
    return text if len(text) <= 120 else text[:117] + "…"


def result_text(content) -> str:
    """A tool_result tartalma szövegként (lehet szöveg vagy blokkok listája)."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            part.get("text", "") for part in content if isinstance(part, dict) and part.get("type") == "text"
        )
    return ""


def context_tokens(usage: dict) -> int:
    """A kontextus mérete egy válasz után – ugyanúgy számolva, mint a Claude Code-ban:
    bemenet + gyorsítótárból olvasott + gyorsítótárba írt + kimenet."""
    return sum(
        int(usage.get(key) or 0)
        for key in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens")
    )


def short_tokens(count: int) -> str:
    if count >= 1_000_000:
        return f"{count / 1_000_000:.1f}M".replace(".0M", "M")
    if count >= 1000:
        return f"{count / 1000:.0f}k"
    return str(count)


def reset_text(epoch) -> str:
    try:
        moment = datetime.fromtimestamp(int(epoch))
    except (TypeError, ValueError, OSError):
        return ""
    now = datetime.now()
    if moment.date() == now.date():
        return f"ma {moment:%H:%M}"
    days = ("hétfő", "kedd", "szerda", "csütörtök", "péntek", "szombat", "vasárnap")
    return f"{days[moment.weekday()]} {moment:%H:%M}"


class UsageMeter(QWidget):
    """Felirat + vékony csík (pl. „Kontextus 23%”)."""

    def __init__(self, title: str, parent=None) -> None:
        super().__init__(parent)
        self.title = title
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)
        self.label = QLabel(f"{title} –")
        self.label.setStyleSheet("font-size: 8pt;")
        # Keskeny panelen a felirat levágódhat (a csík és a súgó marad)
        self.label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(40)
        layout.addWidget(self.label)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(5)
        layout.addWidget(self.bar)

    def set_value(self, fraction: float | None, text: str, tooltip: str) -> None:
        if fraction is None:
            self.label.setText(f"{self.title} –")
            self.bar.setValue(0)
        else:
            fraction = max(0.0, min(1.0, fraction))
            self.label.setText(f"{self.title} {text}")
            self.bar.setValue(round(fraction * 1000))
            colour = "#c62828" if fraction >= 0.9 else "#ef6c00" if fraction >= 0.75 else ""
            self.bar.setStyleSheet(
                f"QProgressBar::chunk {{ background: {colour}; }}" if colour else ""
            )
        self.setToolTip(tooltip)
        self.label.setToolTip(tooltip)


def clip_lines(text: str, count: int) -> str:
    lines = text.rstrip().splitlines()
    if len(lines) <= count:
        return "\n".join(lines)
    return "\n".join(lines[:count]) + f"\n… (még {len(lines) - count} sor)"


IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
MAX_IMAGES = 10
MAX_IMAGE_SIDE = 2000  # ennél nagyobb képet kicsinyítünk (az API 5 MB / kép fölött elutasít)
MAX_IMAGE_BYTES = 4_500_000


def _image_urls(source) -> list[str]:
    """A mime adatban lévő helyi képfájlok útjai."""
    if not source.hasUrls():
        return []
    paths = [u.toLocalFile() for u in source.urls() if u.isLocalFile()]
    return [p for p in paths if Path(p).suffix.lower() in IMAGE_SUFFIXES]


def encode_image(image: QImage) -> tuple[str, str]:
    """(media_type, base64): túl nagy képet lekicsinyít, PNG-be (ha az is nagy: JPEG-be) kódol."""
    if max(image.width(), image.height()) > MAX_IMAGE_SIDE:
        image = image.scaled(
            MAX_IMAGE_SIDE, MAX_IMAGE_SIDE,
            Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation,
        )
    for media, fmt, quality in (("image/png", "PNG", -1), ("image/jpeg", "JPEG", 85), ("image/jpeg", "JPEG", 60)):
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        flat = image.convertToFormat(QImage.Format.Format_RGB32) if fmt == "JPEG" else image
        flat.save(buffer, fmt, quality)
        buffer.close()
        if len(data) <= MAX_IMAGE_BYTES:
            break
    return media, base64.b64encode(bytes(data)).decode("ascii")


def _mix(base: QColor, accent: QColor, ratio: float) -> QColor:
    """Az `accent` színt `ratio` arányban keveri a `base`-hez (halvány tónus)."""
    return QColor(
        round(base.red() * (1 - ratio) + accent.red() * ratio),
        round(base.green() * (1 - ratio) + accent.green() * ratio),
        round(base.blue() * (1 - ratio) + accent.blue() * ratio),
    )


def robot_pixmap(color: QColor, happy: bool, size: int = 22) -> QPixmap:
    """Egyszínű robotfej: dolgozik (kerek, figyelő szemek) vagy kész (mosolygó, csukott szemek)."""
    ratio = 2.0
    pix = QPixmap(int(size * ratio), int(size * ratio))
    pix.setDevicePixelRatio(ratio)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(color, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    unit = size / 22
    painter.scale(unit, unit)
    painter.drawLine(11, 2, 11, 5)  # antenna
    painter.setBrush(color)
    painter.drawEllipse(QRectF(9.6, 0.6, 2.8, 2.8))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(QRectF(3, 5.5, 16, 13), 3.5, 3.5)  # fej
    painter.drawLine(1, 11, 3, 11)  # fülek
    painter.drawLine(19, 11, 21, 11)
    if happy:
        for cx in (8, 14):  # ^ ^ szem
            painter.drawPolyline([QPointF(cx - 1.8, 11.2), QPointF(cx, 9.4), QPointF(cx + 1.8, 11.2)])
        painter.drawArc(QRectF(7.5, 11.5, 7, 4.5), 200 * 16, 140 * 16)  # mosoly
    else:
        painter.setBrush(color)
        painter.drawEllipse(QRectF(6.3, 8.6, 3.4, 3.4))
        painter.drawEllipse(QRectF(12.3, 8.6, 3.4, 3.4))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawLine(8, 15, 14, 15)  # egyenes száj
    painter.end()
    return pix


class StatusToast(QWidget):
    """Halvány, lebegő jelzés a szülő (a beszélgetési nézet) tetején, középen; fade-del jelenik meg.

    Mindent maga rajzol (nincs QGraphicsEffect: az első megjelenéskor üresre rajzolt)."""

    FADE_IN_MS = 220
    FADE_OUT_MS = 450
    ICON = 22
    PAD_X, PAD_Y, GAP = 12, 7, 8

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._text = ""
        self._accent = QColor("#888888")
        self._tint = QColor("#eeeeee")
        self._edge = QColor("#cccccc")
        self._text_color = QColor("#000000")
        self._icon = QPixmap()
        self._opacity = 0.0
        self._fade = QPropertyAnimation(self, b"opacity", self)
        self._fade.finished.connect(self._after_fade)
        self._fading_out = False
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.fade_out)
        self.hide()

    def _get_opacity(self) -> float:
        return self._opacity

    def _set_opacity(self, value: float) -> None:
        self._opacity = value
        self.update()

    opacity = Property(float, _get_opacity, _set_opacity)

    def show_message(self, text: str, *, busy: bool, hide_after_ms: int = 0) -> None:
        pal = self.palette()
        base = pal.color(QPalette.ColorRole.Window)
        accent = pal.color(QPalette.ColorRole.Highlight) if busy else QColor("#2e9d4f")
        self._accent = accent
        self._tint = _mix(base, accent, 0.16)
        self._edge = _mix(base, accent, 0.45)
        self._text_color = pal.color(QPalette.ColorRole.WindowText)
        self._text = text
        self._icon = robot_pixmap(accent, happy=not busy, size=self.ICON)
        font = self.font()
        font.setBold(True)
        self.setFont(font)
        text_w = self.fontMetrics().horizontalAdvance(text)
        height = max(self.ICON, self.fontMetrics().height()) + 2 * self.PAD_Y
        self.resize(self.PAD_X * 2 + self.ICON + self.GAP + text_w, height)
        self.reposition()
        self._hide_timer.stop()
        if not self.isVisible() or self._fading_out:
            self._start_fade(1.0, self.FADE_IN_MS)
            self.show()
            self.raise_()
        self.update()
        if hide_after_ms:
            self._hide_timer.start(hide_after_ms)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(self._opacity)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(self._edge, 1))
        painter.setBrush(self._tint)
        painter.drawRoundedRect(rect, 8, 8)
        painter.drawPixmap(self.PAD_X, (self.height() - self.ICON) // 2, self._icon)
        painter.setPen(self._text_color)
        text_rect = QRectF(self.PAD_X + self.ICON + self.GAP, 0, self.width(), self.height())
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._text)

    def fade_out(self) -> None:
        if self.isVisible() and not self._fading_out:
            self._hide_timer.stop()
            self._start_fade(0.0, self.FADE_OUT_MS)

    def _start_fade(self, target: float, duration: int) -> None:
        self._fading_out = target == 0.0
        self._fade.stop()
        self._fade.setDuration(duration)
        self._fade.setStartValue(self._opacity)
        self._fade.setEndValue(target)
        self._fade.start()

    def _after_fade(self) -> None:
        if self._fading_out:
            self._fading_out = False
            self.hide()

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.move(max(0, (parent.width() - self.width()) // 2), 8)


class PromptEdit(QPlainTextEdit):
    """Beviteli mező: Enter = küldés, Shift+Enter = új sor."""

    submitted = Signal()
    images_dropped = Signal(list)  # beillesztett / ejtett képek (QImage-ek)

    def canInsertFromMimeData(self, source) -> bool:
        return source.hasImage() or _image_urls(source) or super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source) -> None:
        """Ctrl+V / drag & drop: kép (vágólap) vagy képfájl → csatolmány, egyébként szöveg."""
        images = []
        for path in _image_urls(source):
            image = QImage(path)
            if not image.isNull():
                images.append(image)
        if not images and source.hasImage():
            image = QImage(source.imageData())
            if not image.isNull():
                images.append(image)
        if images:
            self.images_dropped.emit(images)
            return
        super().insertFromMimeData(source)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (
            event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            self.submitted.emit()
            return
        super().keyPressEvent(event)


# ------------------------------------------------------------------ panel


class ClaudePanel(QFrame):
    """A főablak jobb szélén megjelenő Claude Code beszélgetőpanel."""

    close_requested = Signal()
    float_requested = Signal()  # ⧉: önálló ablakba / vissza a főablakba
    goto_requested = Signal(str, int)  # projekt-relatív út, sor (1-től)
    files_changed = Signal(list)  # abszolút utak, amiket Claude módosított
    turn_finished = Signal()
    terminal_requested = Signal(str)  # parancs a beépített terminálba

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("claudePanel")
        self.root: Path | None = None
        # Visszaadja: (projekt-relatív út, első sor, utolsó sor) vagy None – a főablak adja meg
        self.context_provider: Callable[[], tuple[str, int, int] | None] | None = None

        self.session = ClaudeSession(self)
        self.session.event.connect(self._on_event)
        self.session.exited.connect(self._on_exited)

        self._entries: list[dict] = []  # a beszélgetés elemei (megjelenítéshez)
        self._tools: dict[str, dict] = {}  # tool_use_id → bejegyzés
        self._streaming: dict | None = None  # az éppen érkező szövegblokk
        self._permissions: list[dict] = []  # várakozó engedélykérések
        self._busy = False
        self._started = 0.0
        self._status = ""
        self._changed: set[str] = set()
        self._context_used = 0  # tokenek az utolsó válasz után
        self._context_window = 0  # a modell kontextusablaka (a result → modelUsage-ből)
        self._model = ""
        self._unsaved = False  # van-e a beszélgetésben az előzményekbe még el nem mentett rész
        # five_hour / seven_day → {utilization, resetsAt} – a fiókhoz tartozik, ezért megőrizzük
        self._limits: dict[str, dict] = self._saved_limits()

        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(RENDER_INTERVAL_MS)
        self._render_timer.timeout.connect(self._render)
        self._clock = QTimer(self)
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self._update_status)

        self._build_ui()
        self.toast = StatusToast(self.view)
        self._toast_done_shown = ""
        self.view.installEventFilter(self)
        claude_account.signals.changed.connect(self._render)
        self._update_usage()
        self._render()
        self._update_controls()

    # ---------------------------------------------------------------- felület

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 6)
        layout.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(4)
        title = QLabel("✨ Claude Code")
        title.setStyleSheet("font-weight: bold;")
        top.addWidget(title)
        # A cím melletti rész a beszélgetésváltó: az aktuális beszélgetés címe ▾ –
        # kattintásra a projekt korábbi beszélgetései (ui/claude_history.py)
        # (QPushButton: a QToolButton nem igazítja balra a feliratot)
        self.chat_button = QPushButton()
        self.chat_button.setFlat(True)
        self.chat_button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.chat_button.setStyleSheet(
            "QPushButton { text-align: left; padding: 2px 6px; }"
            " QPushButton::menu-indicator { image: none; width: 0; }"
        )
        self.history_menu = QMenu(self.chat_button)
        self.history_menu.setToolTipsVisible(True)
        self.history_menu.aboutToShow.connect(self._fill_history_menu)
        self.chat_button.setMenu(self.history_menu)
        self._session_info = ""  # munkamappa / modell a súgóhoz
        top.addWidget(self.chat_button, 1)
        self.new_button = QToolButton()
        self.new_button.setText("＋")
        self.new_button.setToolTip("Új beszélgetés – az előző megmarad, a címre kattintva visszatérhetsz")
        self.new_button.setAutoRaise(True)
        self.new_button.clicked.connect(self.new_conversation)
        top.addWidget(self.new_button)
        self.more_button = QToolButton()
        self.more_button.setText("⋯")
        self.more_button.setToolTip("Továbbiak")
        self.more_button.setAutoRaise(True)
        self.more_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more_menu = QMenu(self.more_button)
        self.more_menu.aboutToShow.connect(self._fill_more_menu)
        self.more_button.setMenu(self.more_menu)
        top.addWidget(self.more_button)
        self.float_button = QToolButton()
        self.float_button.setAutoRaise(True)
        self.float_button.clicked.connect(self.float_requested)
        top.addWidget(self.float_button)
        self.set_floating(False)
        close_button = QToolButton()
        close_button.setText("✕")
        close_button.setToolTip("Panel bezárása (Nézet → Claude Code panel)")
        close_button.setAutoRaise(True)
        close_button.clicked.connect(self.close_requested)
        top.addWidget(close_button)
        layout.addLayout(top)

        self.view = QTextBrowser()
        self.view.setOpenLinks(False)
        self.view.anchorClicked.connect(self._on_link)
        layout.addWidget(self.view, 1)

        # Engedélykérő sáv – csak várakozó kérésnél látszik
        self.permission_box = QFrame()
        self.permission_box.setObjectName("claudePermission")
        self.permission_box.setFrameShape(QFrame.Shape.StyledPanel)
        perm_layout = QVBoxLayout(self.permission_box)
        perm_layout.setContentsMargins(6, 6, 6, 6)
        perm_layout.setSpacing(4)
        self.permission_title = QLabel()
        self.permission_title.setWordWrap(True)
        self.permission_title.setTextFormat(Qt.TextFormat.RichText)
        perm_layout.addWidget(self.permission_title)
        self.permission_detail = QTextBrowser()
        self.permission_detail.setMaximumHeight(160)
        perm_layout.addWidget(self.permission_detail)
        buttons = QHBoxLayout()
        self.allow_button = QPushButton("Engedélyezés")
        self.allow_button.setDefault(True)
        self.allow_button.clicked.connect(lambda: self._answer_permission("allow"))
        self.always_button = QPushButton("Mindig")
        self.always_button.clicked.connect(lambda: self._answer_permission("always"))
        self.deny_button = QPushButton("Elutasítás")
        self.deny_button.setToolTip(
            "Ha előtte írsz valamit a lenti mezőbe, Claude azt kapja indoklásként / útmutatásként"
        )
        self.deny_button.clicked.connect(lambda: self._answer_permission("deny"))
        buttons.addWidget(self.allow_button)
        buttons.addWidget(self.always_button)
        buttons.addStretch(1)
        buttons.addWidget(self.deny_button)
        perm_layout.addLayout(buttons)
        self.permission_box.hide()
        layout.addWidget(self.permission_box)

        usage = QHBoxLayout()
        usage.setSpacing(10)
        self.context_meter = UsageMeter("Kontextus")
        self.five_hour_meter = UsageMeter("5 órás keret")
        self.week_meter = UsageMeter("Heti keret")
        for meter in (self.context_meter, self.five_hour_meter, self.week_meter):
            usage.addWidget(meter, 1)
        layout.addLayout(usage)

        # Figyelmeztetés hibás Claude Code beállításfájlra (csak ha van ilyen)
        self.settings_warning = QLabel()
        self.settings_warning.setWordWrap(True)
        self.settings_warning.setTextFormat(Qt.TextFormat.RichText)
        self.settings_warning.linkActivated.connect(lambda link: self._on_link(QUrl(link)))
        self.settings_warning.hide()
        layout.addWidget(self.settings_warning)
        self._settings_watcher = QFileSystemWatcher(self)
        self._settings_timer = QTimer(self)
        self._settings_timer.setSingleShot(True)
        self._settings_timer.setInterval(300)
        self._settings_timer.timeout.connect(self._check_settings)
        self._settings_watcher.fileChanged.connect(lambda _p: self._settings_timer.start())
        self._settings_watcher.directoryChanged.connect(lambda _p: self._settings_timer.start())

        self.status_label = QLabel()
        self.status_label.setStyleSheet("font-weight: bold;")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        # Csatolt képek előnézeti sávja (üresen rejtve)
        self._images: list[tuple[str, str, QPixmap]] = []  # (media_type, base64, bélyegkép)
        self.attach_strip = QWidget()
        self.attach_layout = QHBoxLayout(self.attach_strip)
        self.attach_layout.setContentsMargins(0, 0, 0, 0)
        self.attach_layout.setSpacing(6)
        self.attach_strip.hide()
        layout.addWidget(self.attach_strip)

        self.input = PromptEdit()
        self.input.images_dropped.connect(self.add_images)
        self.input.setPlaceholderText(
            "Írj Claude-nak… (Enter: küldés, Shift+Enter: új sor)"
        )
        self.input.setTabChangesFocus(True)
        self.input.setFixedHeight(84)
        self.input.submitted.connect(self.send)
        layout.addWidget(self.input)

        bottom = QHBoxLayout()
        bottom.setSpacing(4)
        self.context_button = QToolButton()
        self.context_button.setText("@ Aktív fájl")
        self.context_button.setToolTip(
            "Ritkán kell: beszúrja a szerkesztőben nyitott fájl (és a kijelölt sorok) "
            "hivatkozását, pl. @src/app.py#L10-20 – Claude ebből tudja, melyik fájlról van szó. "
            "Általában elég a fájl nevét beleírni az üzenetbe."
        )
        self.context_button.clicked.connect(self.insert_context)
        bottom.addWidget(self.context_button)
        self.attach_button = QToolButton()
        self.attach_button.setAutoRaise(True)
        self.attach_button.setIcon(QIcon.fromTheme("mail-attachment", QIcon.fromTheme("document-open")))
        self.attach_button.setToolTip(
            "Kép csatolása (több is kijelölhető) – vagy Ctrl+V / húzd ide a képernyőképet"
        )
        self.attach_button.clicked.connect(self._choose_images)
        bottom.addWidget(self.attach_button)
        # Mód és modell: ikonos menügomb (keskeny panelen is elfér); a felirat a menüben van
        self.mode = saved_mode()
        self.model = saved_model()
        prefs.changed.connect(self._on_pref_changed)
        self.mode_button = self._menu_button()
        self.model_button = self._menu_button()
        bottom.addWidget(self.mode_button)
        bottom.addWidget(self.model_button)
        self._refresh_choice_buttons()
        theme_signals.changed.connect(self._refresh_choice_buttons)
        bottom.addStretch(1)
        self.send_button = QPushButton("Küldés")
        self.send_button.clicked.connect(self._send_or_stop)
        bottom.addWidget(self.send_button)
        layout.addLayout(bottom)

    def _choose_images(self) -> None:
        names, _ = QFileDialog.getOpenFileNames(
            self, "Kép csatolása", str(Path.home()),
            "Képek (*.png *.jpg *.jpeg *.gif *.webp *.bmp)",
        )
        images = [QImage(n) for n in names]
        self.add_images([i for i in images if not i.isNull()])

    def add_images(self, images: list) -> None:
        for image in images:
            if len(self._images) >= MAX_IMAGES:
                self._add_info(f"Egy üzenethez legfeljebb {MAX_IMAGES} kép csatolható.")
                break
            media, data = encode_image(image)
            thumb = QPixmap.fromImage(image).scaledToHeight(
                48, Qt.TransformationMode.SmoothTransformation
            )
            self._images.append((media, data, thumb))
        self._refresh_attachments()
        self.input.setFocus()

    def _remove_image(self, index: int) -> None:
        if 0 <= index < len(self._images):
            del self._images[index]
            self._refresh_attachments()

    def _refresh_attachments(self) -> None:
        while self.attach_layout.count():
            item = self.attach_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for index, (_media, _data, thumb) in enumerate(self._images):
            holder = QWidget()
            row = QHBoxLayout(holder)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(0)
            label = QLabel()
            label.setPixmap(thumb)
            row.addWidget(label)
            remove = QToolButton()
            remove.setText("×")
            remove.setAutoRaise(True)
            remove.setToolTip("Kép eltávolítása")
            remove.clicked.connect(lambda _c=False, i=index: self._remove_image(i))
            row.addWidget(remove, 0, Qt.AlignmentFlag.AlignTop)
            self.attach_layout.addWidget(holder)
        self.attach_layout.addStretch(1)
        self.attach_strip.setVisible(bool(self._images))

    def _menu_button(self) -> QToolButton:
        button = QToolButton()
        button.setAutoRaise(True)
        button.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        button.setMenu(QMenu(button))
        return button

    def _refresh_choice_buttons(self) -> None:
        """A két ikonos gomb ikonja, súgója és menüje az aktuális választás szerint."""
        colour = self.palette().color(QPalette.ColorRole.ButtonText)
        for button, items, current, round_frame, title, setter in (
            (self.mode_button, [(v, label, hint, g) for v, label, hint, g in MODES],
             self.mode, True, "Mód – mit tehet Claude kérdés nélkül", self._set_mode),
            (self.model_button, [(v, label, hint, g) for v, label, hint, g in MODELS],
             self.model, False, "Modell (a következő üzenettől)", self._set_model),
        ):
            menu = button.menu()
            menu.clear()
            menu.setToolTipsVisible(True)
            section = menu.addSection(title.split(" – ")[0].split(" (")[0])
            section.setEnabled(False)
            for value, label, hint, glyph in items:
                action = menu.addAction(glyph_icon(glyph, colour, round_frame), label)
                action.setCheckable(True)
                action.setChecked(value == current)
                if hint:
                    # Rich text: a hosszú leírás tördelődik (sima szöveg egy széles sorban maradna)
                    action.setToolTip(f"<div style='width: 300px'>{hint}</div>")
                action.triggered.connect(lambda _c=False, v=value, f=setter: f(v))
                if value == current:
                    button.setIcon(glyph_icon(glyph, colour, round_frame))
                    button.setToolTip(f"{title}: <b>{label}</b>" + (f"<br>{hint}" if hint else ""))

    def _set_mode(self, mode: str) -> None:
        set_pref("mode", mode)  # → _on_pref_changed (minden nyitott panelen)

    def _set_model(self, model: str) -> None:
        set_pref("model", model)

    def focus_input(self) -> None:
        self.input.setFocus()

    # ---------------------------------------------------------------- projekt

    def set_project(self, root: Path | None) -> None:
        root = root.resolve() if root else None
        if root == self.root:
            return
        had_conversation = bool(self._entries)
        self._remember_session()  # a régi projekt beszélgetése az ő előzményei közé
        self.root = root
        self.session.stop()
        self.session.session_id = None
        self._reset_state()
        if had_conversation and root:
            self._add_info(f"Új projekt: {root.name} – új beszélgetés indul.")
        self._check_settings()
        self._update_controls()
        self._render()

    def _reset_state(self) -> None:
        self._entries.clear()
        self._tools.clear()
        self._streaming = None
        self._permissions.clear()
        self._busy = False
        self._status = ""
        self._changed.clear()
        self._context_used = 0
        self._clock.stop()
        self._show_permission()
        self._update_usage()

    def new_conversation(self) -> None:
        if self._busy:
            self.interrupt()
        saved = self._remember_session()
        self.session.stop()
        self.session.session_id = None
        self._reset_state()
        if saved:
            self._status = "Az előző beszélgetés elmentve – visszatérés: kattints fent a címre."
            self._update_status()
        self._update_controls()
        self._render()
        self.input.setFocus()

    def _remember_session(self, force: bool = False) -> bool:
        """A beszélgetés mentése a projekt előzményei közé (ui/claude_history.py).
        Csak ha volt benne új üzenet – egy visszanyitott, de nem folytatott beszélgetés
        nem kerül a lista elejére. True: van mit visszanyitni."""
        if not (self.root and self.session.session_id and self._entries):
            return False
        if self._unsaved or force:
            claude_history.save(self.root, self.session.session_id, self._entries)
            self._unsaved = False
        return True

    def shutdown(self) -> None:
        self._remember_session()
        self.session.stop()

    # ---------------------------------------------------------------- küldés

    def _send_or_stop(self) -> None:
        if self._busy:
            self.interrupt()
        else:
            self.send()

    def send(self) -> None:
        text = self.input.toPlainText().strip()
        if (not text and not self._images) or self._busy:
            return
        if self.root is None:
            self._add_error("Előbb nyiss meg egy projektet – Claude a projekt mappájában dolgozik.")
            return
        if not self.session.running and not claude_account.ensure_ready(self, "Claude Code panel"):
            return
        if not self.session.running:
            self._check_settings()
            error = self.session.start(
                self.root,
                self.model,
                self.mode,
                resume=self.session.session_id,
            )
            if error:
                self._add_error(error)
                return
        self.input.clear()
        images = [(media, data) for media, data, _thumb in self._images]
        self._entries.append({"kind": "user", "text": text, "images": len(images)})
        self._unsaved = True
        self.session.send_user(text, images)
        self._images.clear()
        self._refresh_attachments()
        self._busy = True
        self._started = time.time()
        self._status = "Gondolkodik…"
        self._clock.start()
        self._update_controls()
        self._render(force_bottom=True)

    def interrupt(self) -> None:
        if not self._busy:
            return
        for request in self._permissions:
            self.session.respond(
                request["request_id"],
                {"behavior": "deny", "message": "A felhasználó leállította.", "interrupt": True},
            )
        self._permissions.clear()
        self._show_permission()
        self.session.control({"subtype": "interrupt"})
        self._status = "Leállítás…"
        self._update_status()

    def insert_context(self) -> None:
        context = self.context_provider() if self.context_provider else None
        if context is None:
            self.status_label.setText("Nincs nyitott projektfájl a szerkesztőben.")
            return
        rel, first, last = context
        ref = f"@{rel}" + (f"#L{first}-{last}" if first and last and last > first else (f"#L{first}" if first else ""))
        cursor = self.input.textCursor()
        before = self.input.toPlainText()[: cursor.position()]
        cursor.insertText(("" if not before or before.endswith((" ", "\n")) else " ") + ref + " ")
        self.input.setFocus()

    # ---------------------------------------------------------------- események

    def _on_event(self, message: dict) -> None:
        kind = message.get("type")
        if kind == "stream_event":
            self._on_stream(message.get("event") or {})
        elif kind == "assistant":
            self._on_assistant(message)
        elif kind == "user":
            self._on_tool_results(message)
        elif kind == "control_request":
            self._on_control_request(message)
        elif kind == "result":
            self._on_result(message)
        elif kind == "system":
            self._on_system(message)
        elif kind == "rate_limit_event":
            self._on_rate_limit(message.get("rate_limit_info") or {})

    def _on_stream(self, event: dict) -> None:
        etype = event.get("type")
        if etype == "content_block_start":
            block = event.get("content_block") or {}
            if block.get("type") == "text":
                self._streaming = {"kind": "text", "text": "", "streamed": True}
                self._entries.append(self._streaming)
            elif block.get("type") == "thinking":
                self._status = "Gondolkodik…"
            elif block.get("type") == "tool_use":
                self._status = f"Eszközt használ: {block.get('name', '')}"
        elif etype == "content_block_delta":
            delta = event.get("delta") or {}
            if delta.get("type") == "text_delta" and self._streaming is not None:
                self._streaming["text"] += delta.get("text", "")
                self._status = "Válaszol…"
                self._schedule_render()
        elif etype == "content_block_stop":
            self._streaming = None
        self._update_status()

    def _on_assistant(self, message: dict) -> None:
        if message.get("parent_tool_use_id"):
            return  # al-ügynök (Task) belső lépései – nem mutatjuk
        usage = (message.get("message") or {}).get("usage")
        if isinstance(usage, dict) and context_tokens(usage):
            self._context_used = context_tokens(usage)
            self._update_usage()
        for block in (message.get("message") or {}).get("content") or []:
            btype = block.get("type")
            if btype == "text":
                text = block.get("text", "")
                last = next((e for e in reversed(self._entries) if e["kind"] == "text"), None)
                if last is not None and last.get("streamed") and not last.get("final"):
                    last["text"], last["final"] = text, True
                elif text.strip():
                    self._entries.append({"kind": "text", "text": text, "final": True})
            elif btype == "tool_use":
                entry = {
                    "kind": "tool",
                    "id": block.get("id"),
                    "name": block.get("name", "?"),
                    "input": block.get("input") or {},
                    "state": "running",
                    "result": "",
                }
                self._tools[entry["id"]] = entry
                self._entries.append(entry)
        self._schedule_render()

    def _on_tool_results(self, message: dict) -> None:
        content = (message.get("message") or {}).get("content")
        if not isinstance(content, list):
            return
        for block in content:
            if not isinstance(block, dict) or block.get("type") != "tool_result":
                continue
            entry = self._tools.get(block.get("tool_use_id"))
            if entry is None:
                continue
            entry["state"] = "error" if block.get("is_error") else "done"
            entry["result"] = result_text(block.get("content"))
            if entry["state"] == "done" and entry["name"] in EDIT_TOOLS:
                path = entry["input"].get("file_path") or entry["input"].get("notebook_path")
                if path:
                    self._changed.add(str(Path(path).resolve()))
                    self.files_changed.emit([str(Path(path).resolve())])
        self._schedule_render()

    def _on_control_request(self, message: dict) -> None:
        request = message.get("request") or {}
        request_id = message.get("request_id", "")
        if request.get("subtype") != "can_use_tool":
            self.session.respond(request_id, error="A PyStudio Mini ezt a kérést nem támogatja.")
            return
        tool, data = request.get("tool_name", "?"), request.get("input") or {}
        if self.mode == "acceptEdits" and not needs_question(tool, data, self.root):
            self.session.respond(request_id, {"behavior": "allow", "updatedInput": data})
            return
        self._permissions.append(
            {
                "request_id": request_id,
                "tool": request.get("tool_name", "?"),
                "input": request.get("input") or {},
                "description": request.get("description", ""),
                "suggestions": request.get("permission_suggestions") or [],
                "tool_use_id": request.get("tool_use_id"),
            }
        )
        self._show_permission()

    def _on_system(self, message: dict) -> None:
        subtype = message.get("subtype")
        if subtype == "init":
            model = self._model = message.get("model", "")
            self._session_info = f"Munkamappa: {message.get('cwd', '')}\nModell: {model}"
            self._update_chat_title()
        elif subtype == "api_retry":
            self._status = f"Újrapróbálkozás ({message.get('attempt', '?')}. alkalom)…"
        elif subtype == "task_summary" and message.get("detail"):
            self._status = str(message["detail"])
        elif subtype == "permission_denied":
            entry = self._tools.get(message.get("tool_use_id"))
            if entry is not None:
                entry["state"] = "denied"
        self._update_status()

    def _on_result(self, message: dict) -> None:
        self._busy = False
        self._clock.stop()
        self._streaming = None
        for entry in self._tools.values():
            if entry["state"] == "running":
                entry["state"] = "stopped"
        seconds = (message.get("duration_ms") or 0) / 1000 or (time.time() - self._started)
        if message.get("is_error") or message.get("subtype") not in (None, "success"):
            errors = message.get("errors") or []
            detail = message.get("result") or "; ".join(str(e) for e in errors) or message.get("subtype", "")
            if "interrupt" in str(detail).lower() or self._status.startswith("Leállítás"):
                self._add_info("Leállítva.")
            else:
                self._add_error(f"Hiba: {detail}")
        self._status = f"Kész – {seconds:.1f} mp" + (
            f", {len(self._changed)} fájl módosult" if self._changed else ""
        )
        self._changed.clear()
        model_usage = message.get("modelUsage") or {}
        main = model_usage.get(self._model) or next(iter(model_usage.values()), {})
        if main.get("contextWindow"):
            self._context_window = int(main["contextWindow"])
        self._update_usage()
        self._permissions.clear()
        self._show_permission()
        self._update_controls()
        self._update_status()
        self._render()
        self._remember_session()  # minden válasz után – összeomlásnál se vesszen el
        self.turn_finished.emit()

    def _on_exited(self, code: int, stderr: str) -> None:
        was_busy = self._busy
        self._busy = False
        self._clock.stop()
        self._permissions.clear()
        self._show_permission()
        if was_busy or code not in (0, 15, -1) and stderr:
            hint = (
                "A Claude Code leállt. Gyakori ok: nincs bejelentkezve (futtasd egyszer a "
                "terminálban: claude), vagy elfogyott a keret."
            )
            self._add_error(hint + (f"\n\n{stderr}" if stderr else ""))
            self._status = ""
        self._remember_session()
        self._update_controls()
        self._update_status()
        self._render()

    # ---------------------------------------------------------------- tokenjelző

    @staticmethod
    def _saved_limits() -> dict[str, dict]:
        try:
            saved = json.loads(str(_settings().value("claude_panel/limits", "{}")))
        except ValueError:
            return {}
        now = time.time()
        # Ami azóta újraindult, az már nem igaz – azt nem mutatjuk
        return {
            key: value
            for key, value in (saved.items() if isinstance(saved, dict) else ())
            if isinstance(value, dict) and float(value.get("resetsAt") or 0) > now
        }

    def _on_rate_limit(self, info: dict) -> None:
        windows = info.get("unifiedWindows")
        if isinstance(windows, dict):
            for key, value in windows.items():
                if isinstance(value, dict):
                    self._limits[key] = value
        elif info.get("rateLimitType") and info.get("utilization") is not None:
            self._limits[info["rateLimitType"]] = info
        _settings().setValue("claude_panel/limits", json.dumps(self._limits))
        self._update_usage()

    def _update_usage(self) -> None:
        used, window = self._context_used, self._context_window
        if used and window:
            fraction = used / window
            self.context_meter.set_value(
                fraction,
                f"{fraction * 100:.0f}%",
                f"A beszélgetés kontextusa: {used:,} / {window:,} token".replace(",", " ")
                + f"\nModell: {self._model}\nHa megtelik, a Claude Code tömöríti a korábbi részt.",
            )
        elif used:
            self.context_meter.set_value(
                0.0, short_tokens(used), f"A beszélgetés kontextusa: {used:,} token".replace(",", " ")
            )
        else:
            self.context_meter.set_value(None, "", "A beszélgetés kontextusa (az első válasz után látszik)")
        for meter, key, name in (
            (self.five_hour_meter, "five_hour", "Az 5 órás használati keret"),
            (self.week_meter, "seven_day", "A heti használati keret"),
        ):
            limit = self._limits.get(key)
            if not limit or limit.get("utilization") is None:
                meter.set_value(None, "", f"{name} – az első válasz után látszik (ugyanaz, mint a Claude Code /usage)")
                continue
            fraction = float(limit["utilization"])
            reset = reset_text(limit.get("resetsAt"))
            meter.set_value(
                fraction,
                f"{fraction * 100:.0f}%",
                f"{name}: {fraction * 100:.0f}% elhasználva"
                + (f"\nÚjraindul: {reset}" if reset else "")
                + (f"\nÁllapot: {limit.get('status')}" if limit.get("status") not in (None, "allowed") else ""),
            )

    # ---------------------------------------------------------------- engedélyek

    def _show_permission(self) -> None:
        if not self._permissions:
            self.permission_box.hide()
            return
        request = self._permissions[0]
        tool, data = request["tool"], request["input"]
        more = f" (+{len(self._permissions) - 1} további)" if len(self._permissions) > 1 else ""
        what = {
            "Bash": "parancsot futtatna",
            "Edit": "fájlt szerkesztene",
            "MultiEdit": "fájlt szerkesztene",
            "Write": "fájlt írna",
            "NotebookEdit": "notebookot szerkesztene",
            "WebFetch": "weboldalt töltene le",
            "WebSearch": "a weben keresne",
        }.get(tool, "eszközt használna")
        self.permission_title.setText(
            f"<b>Claude engedélyt kér</b>{more}: {html.escape(what)} – <code>{html.escape(tool)}</code>"
        )
        self.permission_detail.setHtml(self._permission_html(tool, data, request["description"]))
        self.always_button.setVisible(bool(request["suggestions"]))
        self.always_button.setToolTip(self._always_tooltip(request["suggestions"]))
        self.permission_box.show()
        self.allow_button.setFocus()

    def _permission_html(self, tool: str, data: dict, description: str) -> str:
        pal = self.palette()
        add = "#2e7d32" if pal.color(QPalette.ColorRole.Base).lightness() > 128 else "#81c784"
        rem = "#c62828" if pal.color(QPalette.ColorRole.Base).lightness() > 128 else "#e57373"

        def pre(text: str, colour: str = "") -> str:
            style = f' style="color:{colour}"' if colour else ""
            return f"<pre{style}>{html.escape(clip_lines(text, 14))}</pre>"

        parts = []
        if tool == "Bash":
            parts.append(pre(str(data.get("command", ""))))
            if data.get("description"):
                parts.append(f"<p>{html.escape(str(data['description']))}</p>")
        elif tool in ("Edit", "MultiEdit"):
            parts.append(f"<p><b>{html.escape(tool_summary(tool, data, self.root))}</b></p>")
            edits = data.get("edits") or [data]
            for edit in edits[:4]:
                parts.append(pre("- " + str(edit.get("old_string", "")).replace("\n", "\n- "), rem))
                parts.append(pre("+ " + str(edit.get("new_string", "")).replace("\n", "\n+ "), add))
        elif tool == "Write":
            parts.append(f"<p><b>{html.escape(tool_summary(tool, data, self.root))}</b></p>")
            parts.append(pre(str(data.get("content", "")), add))
        else:
            parts.append(pre(json.dumps(data, ensure_ascii=False, indent=2)))
        if description and tool != "Bash" and description not in tool_summary(tool, data, self.root):
            parts.append(f"<p>{html.escape(description)}</p>")
        return "".join(parts)

    def _answer_permission(self, answer: str) -> None:
        if not self._permissions:
            return
        request = self._permissions.pop(0)
        if answer == "deny":
            reason = self.input.toPlainText().strip()
            if reason:
                self.input.clear()
            response = {
                "behavior": "deny",
                "message": reason or "A felhasználó elutasította.",
            }
            entry = self._tools.get(request["tool_use_id"])
            if entry is not None:
                entry["state"] = "denied"
                entry["result"] = reason
        else:
            response = {"behavior": "allow", "updatedInput": request["input"]}
            if answer == "always" and request["suggestions"]:
                response["updatedPermissions"] = [self._scoped(u) for u in request["suggestions"]]
        self.session.respond(request["request_id"], response)
        self._show_permission()
        self._schedule_render()
        if not self._permissions:
            self.input.setFocus()

    @staticmethod
    def _scoped(update: dict) -> dict:
        """A Claude Code javaslata a Beállítások szerinti helyre: projekt (settings.local.json)
        vagy csak ez a beszélgetés. A módváltás (pl. Szerkeszthet) mindig csak erre a beszélgetésre szól."""
        update = dict(update)
        if update.get("type") in ("addRules", "replaceRules", "addDirectories"):
            update["destination"] = "localSettings" if always_scope() == "project" else "session"
        return update

    @staticmethod
    def _always_tooltip(suggestions: list) -> str:
        where = ("ebben a projektben (.claude/settings.local.json)" if always_scope() == "project"
                 else "ebben a beszélgetésben")
        items = []
        for update in suggestions:
            if not isinstance(update, dict):
                continue
            if update.get("type") in ("addRules", "replaceRules"):
                for rule in update.get("rules") or []:
                    tool, content = rule.get("toolName", "?"), rule.get("ruleContent")
                    items.append(f"{tool}({content})" if content else tool)
            elif update.get("type") == "setMode":
                label = {m[0]: m[1] for m in MODES}.get(update.get("mode"), update.get("mode"))
                items.append(f"mód: {label} (ebben a beszélgetésben)")
            elif update.get("type") == "addDirectories":
                items.append("mappa: " + ", ".join(update.get("directories") or []))
        text = f"Engedélyezés, és {where} többet ne kérdezzen erre"
        if items:
            text += ":<br>" + "<br>".join(f"• <code>{html.escape(i)}</code>" for i in items)
        return text + "<br><br>Hatókör: Beállítások → Claude → Claude Code panel"

    def _check_settings(self) -> None:
        """Hibás Claude Code beállításfájl esetén figyelmeztető sor (kattintásra megnyílik)."""
        files = [str(f) for f in settings_files(self.root)]
        watched = self._settings_watcher.files() + self._settings_watcher.directories()
        if watched:
            self._settings_watcher.removePaths(watched)
        existing = [f for f in files if Path(f).is_file()]
        dirs = sorted({str(Path(f).parent) for f in files if Path(f).parent.is_dir()})
        if existing or dirs:
            self._settings_watcher.addPaths(existing + dirs)  # a mentés gyakran cserével történik
        problems = settings_problems(self.root)
        if not problems:
            self.settings_warning.hide()
            return
        light = self.palette().color(QPalette.ColorRole.Base).lightness() > 128
        colour = "#b26a00" if light else "#ffb74d"
        home = str(Path.home())
        rows = []
        for path, line, col, _msg in problems:
            shown = str(path).replace(home, "~", 1)
            rows.append(
                f'<a href="goto:{html.escape(str(path))}:{line}">{html.escape(shown)}</a> '
                f"({line}. sor, {col}. oszlop)"
            )
        self.settings_warning.setText(
            f'<span style="color:{colour}">⚠ <b>Hibás Claude Code beállításfájl</b> – a Claude Code '
            "kihagyja (engedélyek, modell sem érvényesül belőle). Kattints a megnyitáshoz:</span><br>"
            + "<br>".join(rows)
        )
        self.settings_warning.show()

    # ---------------------------------------------------------------- beállítások

    def _on_pref_changed(self, key: str) -> None:
        """A panel ikonjairól vagy a Beállítások ablakból: a futó beszélgetésre is érvényes."""
        if key == "mode" and saved_mode() != self.mode:
            self.mode = saved_mode()
            if self.session.running:
                self.session.control({"subtype": "set_permission_mode", "mode": self.mode})
        elif key == "model" and saved_model() != self.model:
            self.model = saved_model()
            if self.session.running:
                self.session.control({"subtype": "set_model", "model": self.model or "default"})
        else:
            return
        self._refresh_choice_buttons()

    def set_floating(self, floating: bool) -> None:
        """A ⧉ gomb felirata: dokkolva „önálló ablak”, önálló ablakban „vissza a főablakba”."""
        self.float_button.setText("⇲" if floating else "⧉")
        self.float_button.setToolTip(
            "Visszadokkolás: a panel visszakerül a főablak jobb szélére" if floating
            else "Önálló ablak: a panel átméretezhető, külön ablakba kerül (a beszélgetés megmarad)"
        )

    def _fill_more_menu(self) -> None:
        menu = self.more_menu
        menu.clear()
        records = claude_history.load(self.root) if self.root else []
        sid = self.session.session_id or (records[0]["id"] if records else None)
        terminal = menu.addAction("Folytatás a terminálban (claude --resume)")
        terminal.setEnabled(bool(sid) and not self._busy)
        terminal.triggered.connect(lambda: self._to_terminal(sid))
        menu.addSeparator()
        clear = menu.addAction("Panel kiürítése (a beszélgetés folytatódik)")
        clear.setEnabled(bool(self._entries) and not self._busy)
        clear.triggered.connect(self._clear_view)

    def _fill_history_menu(self) -> None:
        menu = self.history_menu
        menu.clear()
        records = claude_history.load(self.root) if self.root else []
        current = self.session.session_id
        project = self.root.name if self.root else "nincs projekt"
        section = menu.addSection(f"Beszélgetések – {project} (legfeljebb {claude_history.max_count()})")
        section.setEnabled(False)
        if not records:
            empty = menu.addAction("Még nincs mentett beszélgetés ebben a projektben")
            empty.setEnabled(False)
        for record in records:
            label = f"{record.get('title') or '(cím nélkül)'}  ·  {human_time(int(record.get('updated') or 0))}"
            action = menu.addAction(label.replace("&", "&&"))
            action.setCheckable(True)
            action.setChecked(record["id"] == current)
            action.setEnabled(not self._busy)
            count = sum(1 for e in record["entries"] if e.get("kind") == "user")
            action.setToolTip(f"{count} kérdés – visszatérés ide; a beszélgetés innen folytatható")
            action.triggered.connect(lambda _c=False, r=record: self._open_conversation(r))
        if records:
            menu.addSeparator()
            delete = menu.addAction("A jelenlegi törlése a listából")
            delete.setEnabled(any(r["id"] == current for r in records) and not self._busy)
            delete.triggered.connect(self._forget_current)
        menu.addSeparator()
        menu.addAction("Hány beszélgetést őrizzen meg? – Beállítások → Claude").setEnabled(False)

    def _open_conversation(self, record: dict) -> None:
        """Visszatérés egy korábbi beszélgetésre: az üzenetek újra látszanak, és a következő
        kérdés ugyanabban a Claude Code munkamenetben folytatódik (--resume)."""
        if self._busy or record["id"] == self.session.session_id:
            return
        self._remember_session()
        self.session.stop()
        self._reset_state()
        self.session.session_id = record["id"]
        self._entries.extend(dict(e) for e in record["entries"])
        self._tools.update({e["id"]: e for e in self._entries if e.get("kind") == "tool" and e.get("id")})
        self._status = f"Visszatöltve ({human_time(int(record.get('updated') or 0))}) – írj, és innen folytatódik."
        self._update_status()
        self._update_controls()
        self._render(force_bottom=True)
        self.input.setFocus()

    def _forget_current(self) -> None:
        if self.root and self.session.session_id:
            claude_history.remove(self.root, self.session.session_id)
            self._unsaved = False
            self.session.stop()
            self.session.session_id = None  # így a ＋ sem menti vissza
            self.new_conversation()

    def _to_terminal(self, session_id: str | None) -> None:
        if not session_id:
            return
        self.session.stop()
        self.terminal_requested.emit(f"claude --resume {session_id}")

    def _clear_view(self) -> None:
        self._entries.clear()
        self._tools.clear()
        self._render()

    # ---------------------------------------------------------------- állapot

    def _update_controls(self) -> None:
        self.send_button.setText("Leállítás" if self._busy else "Küldés")
        self.send_button.setToolTip("Claude megállítása" if self._busy else "Küldés (Enter)")
        self._update_chat_title()
        self.context_button.setEnabled(self.root is not None)

    def _update_status(self) -> None:
        if self._busy:
            seconds = int(time.time() - self._started)
            self.status_label.setText(f"⏳ {self._status or 'Dolgozik…'} ({seconds} mp)")
            self.status_label.setStyleSheet("font-weight: bold; color: palette(highlight);")
            self.toast.show_message(f"⏳ {self._status or 'Dolgozik…'} ({seconds} mp)", busy=True)
            self._toast_done_shown = ""
        else:
            self.status_label.setText(self._status)
            self.status_label.setStyleSheet("font-weight: bold;")
            if self._status.startswith("Kész"):
                if self._status != self._toast_done_shown:  # egyszer, a befejezéskor
                    self._toast_done_shown = self._status
                    self.toast.show_message(f"✓ {self._status}", busy=False, hide_after_ms=4000)
            else:
                self.toast.fade_out()

    def _add_info(self, text: str) -> None:
        self._entries.append({"kind": "info", "text": text})
        self._schedule_render()

    def _add_error(self, text: str) -> None:
        self._entries.append({"kind": "error", "text": text})
        self._schedule_render()

    # ---------------------------------------------------------------- megjelenítés

    def _schedule_render(self) -> None:
        if not self._render_timer.isActive():
            self._render_timer.start()

    def _on_link(self, url: QUrl) -> None:
        text = url.toString()
        if text.startswith("setup:"):
            claude_account.run_setup(self)
            return
        if text.startswith("goto:"):
            path, _, line = text[5:].rpartition(":")
            if path and line.isdigit():
                self.goto_requested.emit(path, int(line))
            else:
                self.goto_requested.emit(text[5:], 1)
        elif url.scheme() in ("http", "https"):
            QDesktopServices.openUrl(url)

    def _chat_title(self) -> str:
        if any(e.get("kind") == "user" for e in self._entries):
            return claude_history.title_of(self._entries)
        return "Új beszélgetés"

    def _update_chat_title(self) -> None:
        """A beszélgetésváltó felirata (a panel szélességéhez rövidítve) és súgója."""
        title = self._chat_title()
        metrics = self.chat_button.fontMetrics()
        room = max(self.chat_button.width() - metrics.horizontalAdvance(" ▾") - 12, 20)
        self.chat_button.setText(
            metrics.elidedText(title, Qt.TextElideMode.ElideRight, room).replace("&", "&&") + " ▾"
        )
        project = self.root.name if self.root else "nincs projekt"
        self.chat_button.setToolTip(
            f"<b>{html.escape(title)}</b><br>Kattints: váltás egy korábbi beszélgetésre "
            f"(projekt: {html.escape(project)})"
            + (f"<br><br>{html.escape(self._session_info).replace(chr(10), '<br>')}" if self._session_info else "")
        )

    def eventFilter(self, obj, event) -> bool:
        if obj is self.view and event.type() == QEvent.Type.Resize:
            self.toast.reposition()
        return super().eventFilter(obj, event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_chat_title()
        self.toast.reposition()

    def _render(self, force_bottom: bool = False) -> None:
        self._update_chat_title()
        bar = self.view.verticalScrollBar()
        hbar = self.view.horizontalScrollBar()
        at_bottom = force_bottom or bar.value() >= bar.maximum() - 8
        old_value, old_h = bar.value(), hbar.value()
        self.view.setHtml(self._html())
        if at_bottom:
            # A kurzor az elejére: a végére téve a hosszú utolsó sor miatt vízszintesen is
            # odaugrana; függőlegesen a görgetősávval megyünk le
            self.view.moveCursor(QTextCursor.MoveOperation.Start)
            bar.setValue(bar.maximum())
        else:
            bar.setValue(old_value)
        hbar.setValue(old_h)  # a vízszintes helyzet csak a felhasználó görgetésére változzon

    def _html(self) -> str:
        pal = self.palette()
        light = pal.color(QPalette.ColorRole.Base).lightness() > 128
        user_bg = pal.color(QPalette.ColorRole.AlternateBase).name()
        dim = "#777777" if light else "#9a9a9a"
        ok, bad, warn = ("#2e7d32", "#c62828", "#b26a00") if light else ("#81c784", "#e57373", "#ffb74d")
        if not self._entries:
            if not claude_account.ready():
                status = claude_account.status()
                action = "Telepítés és bejelentkezés…" if not status.installed else "Bejelentkezés…"
                hint = (
                    "A panelhez be kell jelentkezni a Claude-fiókba (egyszer kell, utána a Ⓒ "
                    "magyarázat és a ✨ AI-segédek is működnek).<br><br>"
                    f'<a href="setup:">{action}</a>'
                )
            elif self.root is None:
                hint = "Nyiss meg egy projektet – Claude a projekt mappájában dolgozik."
            else:
                hint = (
                    f"Kérdezz vagy adj feladatot Claude-nak a(z) <b>{html.escape(self.root.name)}</b> "
                    "projektben. Olvashatja a fájlokat; írni és parancsot futtatni a lenti módtól "
                    "függően, engedéllyel tud.<br><br>Tipp: a fájlokat elég a nevükön "
                    "említeni; ha pontosan a szerkesztőben nyitott fájlra (vagy kijelölt sorokra) "
                    "gondolsz, használd az <b>@ Aktív fájl</b> gombot. Képernyőképet Ctrl+V-vel "
                    "vagy a gemkapocs gombbal csatolhatsz."
                )
            return f'<p style="color:{dim}">{hint}</p>'
        parts = []
        for entry in self._entries:
            kind = entry["kind"]
            if kind == "user":
                text = html.escape(entry["text"]).replace("\n", "<br>")
                if entry.get("images"):
                    mark = f'<span style="color:{dim}">🖼 {entry["images"]} kép csatolva</span>'
                    text = f"{mark}<br>{text}" if text else mark
                parts.append(
                    f'<table width="100%" cellpadding="6" style="margin-top:8px"><tr>'
                    f'<td style="background:{user_bg}">{text}</td></tr></table>'
                )
            elif kind == "text":
                parts.append(ai.render(entry["text"]))
            elif kind == "tool":
                mark, colour = {
                    "running": ("…", dim),
                    "done": ("✓", ok),
                    "error": ("✗", bad),
                    "denied": ("⊘", warn),
                    "stopped": ("■", dim),
                }.get(entry["state"], ("?", dim))
                summary = html.escape(tool_summary(entry["name"], entry["input"], self.root))
                if len(summary) > 160:
                    summary = summary[:157] + "…"
                line = (
                    f'<p style="margin:2px 0"><span style="color:{colour}">{mark}</span> '
                    f'<b>{html.escape(entry["name"])}</b> <code>{summary}</code></p>'
                )
                result = entry.get("result", "")
                if result and entry["state"] in ("error", "denied") or (
                    result and entry["name"] == "Bash" and entry["state"] == "done"
                ):
                    line += (
                        f'<pre style="color:{dim if entry["state"] == "done" else bad}; margin-left:14px">'
                        f"{html.escape(clip_lines(result, MAX_RESULT_LINES))}</pre>"
                    )
                parts.append(line)
            elif kind == "info":
                parts.append(f'<p style="color:{dim}"><i>{html.escape(entry["text"])}</i></p>')
            elif kind == "error":
                text = html.escape(entry["text"]).replace("\n", "<br>")
                parts.append(f'<p style="color:{bad}">{text}</p>')
        return "".join(parts)
