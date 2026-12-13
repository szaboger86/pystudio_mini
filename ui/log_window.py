"""Súgó → Napló…: a PyStudio naplója (ui/app_log.py) élőben.

    ┌ Napló ─────────────────────────────────────────────────────────────────┐
    │ ~/.local/share/PyStudioMini/logs/pystudio.log    [ ] Csak gondok       │
    │ 2026-12-13 13:08:05 [4711] INFO    === Indulás [PID 4711] – …          │
    │ 2026-12-13 13:09:12 [4711] WARNING Leállítási jel érkezett: SIGTERM…   │
    │ [Mappa megnyitása] [Másolás] [Ürítés]                      [Bezárás]   │
    └────────────────────────────────────────────────────────────────────────┘

Nem modális, egyetlen példány. Másodpercenként ránéz a fájlra; ha nőtt, frissül
(és ha a végén álltál, a végére görget). Színek: hiba piros, figyelmeztetés
narancs, indulás / kilépés félkövér.
"""

from __future__ import annotations

import re

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QGuiApplication,
    QSyntaxHighlighter,
    QTextCharFormat,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from ui import app_log, theme

_ENTRY = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d \[\d+\] (\w+)")
_window: LogWindow | None = None


def show_log(parent=None) -> None:
    global _window
    if _window is None:
        _window = LogWindow(parent)
    _window.reload(force=True)
    _window.show()
    _window.raise_()
    _window.activateWindow()


class _Highlighter(QSyntaxHighlighter):
    def highlightBlock(self, text: str) -> None:
        match = _ENTRY.match(text)
        level = match.group(1) if match else self.previousBlockState_level()
        self.setCurrentBlockState({"ERROR": 2, "CRITICAL": 2, "WARNING": 1}.get(level, 0))
        fmt = QTextCharFormat()
        if level in ("ERROR", "CRITICAL"):
            fmt.setForeground(QColor("#e05252") if theme.is_dark() else QColor("#b00020"))
        elif level == "WARNING":
            fmt.setForeground(QColor("#e0a040") if theme.is_dark() else QColor("#a05a00"))
        if "=== " in text:
            fmt.setFontWeight(QFont.Weight.Bold)
        if fmt.foreground().style() or fmt.fontWeight() == QFont.Weight.Bold:
            self.setFormat(0, len(text), fmt)

    def previousBlockState_level(self) -> str:
        # Többsoros bejegyzés (traceback) folytatása: az előző sor színét viszi
        return {2: "ERROR", 1: "WARNING"}.get(self.previousBlockState(), "INFO")


class LogWindow(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Napló")
        self.resize(960, 560)
        self._stamp: tuple[float, int] | None = None

        path = QLabel(str(app_log.log_file()))
        path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.only_problems = QCheckBox("Csak figyelmeztetések és hibák")
        self.only_problems.toggled.connect(lambda: self.reload(force=True))
        top = QHBoxLayout()
        top.addWidget(path, 1)
        top.addWidget(self.only_problems)

        self.view = QPlainTextEdit(readOnly=True)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        mono = QFont("Source Code Pro")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        self.view.setFont(mono)
        self._highlighter = _Highlighter(self.view.document())

        open_folder = QPushButton("Mappa megnyitása")
        open_folder.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(app_log.log_dir())))
        )
        copy = QPushButton("Másolás")
        copy.setToolTip("A látható napló a vágólapra (pl. hibabejelentéshez)")
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.view.toPlainText()))
        clear = QPushButton("Ürítés")
        clear.clicked.connect(self._clear)
        close = QPushButton("Bezárás")
        close.clicked.connect(self.close)
        buttons = QHBoxLayout()
        for button in (open_folder, copy, clear):
            buttons.addWidget(button)
        buttons.addStretch(1)
        buttons.addWidget(close)

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.view, 1)
        layout.addLayout(buttons)

        self._timer = QTimer(self, interval=1000)
        self._timer.timeout.connect(self.reload)

    def showEvent(self, event):
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def reload(self, force: bool = False) -> None:
        path = app_log.log_file()
        try:
            stat = path.stat()
            stamp = (stat.st_mtime, stat.st_size)
        except OSError:
            stamp = None
        if not force and stamp == self._stamp:
            return
        self._stamp = stamp
        try:
            text = path.read_text(encoding="utf-8", errors="replace") if stamp else ""
        except OSError as exc:
            text = f"A napló nem olvasható: {exc}"
        if self.only_problems.isChecked():
            text = _problems_only(text)
        if not text.strip():
            text = "(A napló üres.)"
        bar = self.view.verticalScrollBar()
        at_end = force or bar.value() >= bar.maximum() - 2
        keep = bar.value()
        self.view.setPlainText(text)
        bar.setValue(bar.maximum() if at_end else keep)

    def _clear(self) -> None:
        answer = QMessageBox.question(
            self, "Napló ürítése",
            "Törlöd a napló eddigi tartalmát (a régebbi, forgatott példányokkal együtt)?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            app_log.log_file().write_text("", encoding="utf-8")
            for old in app_log.log_dir().glob("pystudio.log.*"):
                old.unlink(missing_ok=True)
        except OSError as exc:
            QMessageBox.warning(self, "Napló ürítése", f"Nem sikerült: {exc}")
        # A futó példány indulás-sora nélkül a következő indulás „összeomlást” látna
        app_log.log.info("=== Indulás [PID %d] – (a napló ürítése után)", __import__("os").getpid())
        self.reload(force=True)


def show_previous_problems(parent) -> None:
    """Induláskor: ha az előző futás nem szabályosan ért véget (összeomlás, kilövés,
    leállítási jel), egy ablak mondja el, mi történt – a részletek a naplóban."""
    if not app_log.previous_problems:
        return
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle("Az előző futás váratlanul ért véget")
    box.setText("A PyStudio legutóbb nem a Kilépéssel / az ablak bezárásával állt le.")
    box.setInformativeText(
        "Ha leállítási jel (SIGTERM) volt, a „Részletek” alatt látszik, melyik parancs "
        "küldhette – például egy túl tág pkill -f minta a terminálban vagy a Claude Code "
        "panelben. A nem mentett szöveg ilyenkor is megmarad (Visszaállítás)."
    )
    box.setDetailedText("\n\n".join(app_log.previous_problems))
    open_log = box.addButton("Napló megnyitása", QMessageBox.ButtonRole.ActionRole)
    box.addButton(QMessageBox.StandardButton.Ok)
    box.exec()
    if box.clickedButton() is open_log:
        show_log(parent)


def _problems_only(text: str) -> str:
    """Csak a WARNING / ERROR / CRITICAL bejegyzések (többsoros traceback-kel) és a
    jelölősorok."""
    out, keep = [], False
    for line in text.splitlines():
        match = _ENTRY.match(line)
        if match:
            keep = match.group(1) in ("WARNING", "ERROR", "CRITICAL") or "=== " in line
        if keep:
            out.append(line)
    return "\n".join(out)
