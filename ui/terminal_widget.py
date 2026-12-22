"""Beépített terminál: valódi shell egy pszeudoterminálon (pty), a képernyőt a pyte emulálja."""

import fcntl
import os
import signal
import struct
import termios
import time
import warnings
from collections import deque
from pathlib import Path

import pyte
from PySide6.QtCore import QEvent, QPoint, QSocketNotifier, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontInfo,
    QFontMetrics,
    QFontMetricsF,
    QGuiApplication,
    QPainter,
)
from PySide6.QtWidgets import QMenu, QScrollBar, QWidget

from ui.fonts import terminal_font
from ui.theme import (
    TERMINAL_THEMES,
    color,
    set_terminal_theme,
    terminal_theme,
    theme_signals,
)

APP_CURSOR_MODE = 1 << 5  # DECCKM (?1h) a pyte jelölésével

# Teljesítmény: egy eseményhurok-körben legfeljebb ennyi ideig dolgozzuk fel a kimenetet,
# utána visszaadjuk a vezérlést a felületnek (így nagy kimenetnél sem fagy meg az ablak).
DRAIN_BUDGET_S = 0.012
READ_CHUNK = 4096
# Képfrissítés legfeljebb ~33 kép/s gyakorisággal
PAINT_INTERVAL_MS = 30


class ScrollbackScreen(pyte.Screen):
    """pyte képernyő saját visszagörgetési előzménnyel.

    A pyte beépített HistoryScreen-je minden attribútum-elérést átirányít, ezért kb.
    4x lassabb; itt csak a kigördülő sorokat tesszük el egy korlátos deque-ba."""

    def __init__(self, columns: int, lines: int, history: int = 5000):
        super().__init__(columns, lines)
        self.history: deque = deque(maxlen=history)
        self.view_offset = 0  # hány sorral vagyunk visszagörgetve (0 = élő nézet)
        # Az előzményből (a korlát miatt) kiesett sorok száma – ezzel a sorok abszolút
        # sorszáma görgetés és új kimenet mellett is állandó (a kijelölés ehhez kötődik)
        self.dropped = 0

    def index(self):
        top, bottom = self.margins or pyte.screens.Margins(0, self.lines - 1)
        if self.cursor.y == bottom and top == 0:
            # A pyte a felső sort eldobja (nem írja felül), így a referencia megtartható
            if len(self.history) == self.history.maxlen:
                self.dropped += 1
            self.history.append(self.buffer[top])
            if self.view_offset:
                # Visszagörgetett nézet maradjon a helyén, ne ugráljon az új kimenettel
                self.view_offset = min(self.view_offset + 1, len(self.history))
        super().index()

    def reset(self):
        super().reset()
        if hasattr(self, "history"):
            self.history.clear()
            self.view_offset = 0
            self.dropped = 0

    def erase_in_display(self, how=0, *args, **kwargs):
        # A `clear` ESC[3J-vel az előzményt is törölni kéri; a pyte ezt a 2-vel (csak a
        # képernyő) azonosan kezeli, így a régi kimenet visszagörgetve megmaradna.
        super().erase_in_display(how, *args, **kwargs)
        if how == 3:
            # az abszolút sorszámozás folytatódik: egy régi kijelölés így érvénytelen lesz
            self.dropped += len(self.history)
            self.history.clear()
            self.view_offset = 0

    def visible_row(self, y: int):
        """A képernyő y. sora a görgetési helyzetet figyelembe véve."""
        if self.view_offset:
            idx = len(self.history) - self.view_offset + y
            if idx < len(self.history):
                return self.history[idx]
            return self.buffer[idx - len(self.history)]
        return self.buffer[y]

    def scroll_view(self, delta: int):
        self.view_offset = max(0, min(len(self.history), self.view_offset + delta))

    # Abszolút sorszám: dropped + index az (előzmény + képernyő) folyamban
    def first_line(self) -> int:
        return self.dropped

    def last_line(self) -> int:
        return self.dropped + len(self.history) + self.lines - 1

    def top_line(self) -> int:
        """A nézet legfelső sorának abszolút sorszáma."""
        return self.dropped + len(self.history) - self.view_offset

    def line_at(self, absolute: int):
        """Egy sor az abszolút sorszáma alapján (None, ha már kiesett / nincs ilyen)."""
        idx = absolute - self.dropped
        if idx < 0:
            return None
        if idx < len(self.history):
            return self.history[idx]
        idx -= len(self.history)
        return self.buffer[idx] if idx < self.lines else None


def _snap_to_grid(font: QFont) -> int:
    """A karakterszélességet egész pixelre igazítja (betűközzel), hogy a szövegdarabok
    egyben rajzolhatók legyenek, és ne csússzanak el a cellarácshoz képest."""
    exact = QFontMetricsF(font).horizontalAdvance("M")
    cell = max(1, round(exact))
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, cell - exact)
    return cell

# A pyte színnevei → paletta kulcsok (a "brown" a pyte-ban a sárgát jelenti)
ANSI_NAMES = {
    "black", "red", "green", "brown", "yellow", "blue", "magenta", "cyan", "white",
}


def _ansi_key(name: str) -> str | None:
    bright = name.startswith("bright")
    base = name[6:] if bright else name
    if base not in ANSI_NAMES:
        return None
    base = "yellow" if base == "brown" else base
    return f"ansi-{'bright' if bright else ''}{base}"


KEY_SEQUENCES = {
    Qt.Key.Key_Return: b"\r",
    Qt.Key.Key_Enter: b"\r",
    Qt.Key.Key_Backspace: b"\x7f",
    Qt.Key.Key_Tab: b"\t",
    Qt.Key.Key_Backtab: b"\x1b[Z",
    Qt.Key.Key_Escape: b"\x1b",
    Qt.Key.Key_Home: b"\x1b[H",
    Qt.Key.Key_End: b"\x1b[F",
    Qt.Key.Key_Insert: b"\x1b[2~",
    Qt.Key.Key_Delete: b"\x1b[3~",
    Qt.Key.Key_PageUp: b"\x1b[5~",
    Qt.Key.Key_PageDown: b"\x1b[6~",
    Qt.Key.Key_F1: b"\x1bOP",
    Qt.Key.Key_F2: b"\x1bOQ",
    Qt.Key.Key_F3: b"\x1bOR",
    Qt.Key.Key_F4: b"\x1bOS",
}
ARROWS = {Qt.Key.Key_Up: b"A", Qt.Key.Key_Down: b"B", Qt.Key.Key_Right: b"C", Qt.Key.Key_Left: b"D"}


def _color(value: str, default: QColor) -> QColor:
    if value == "default":
        return default
    key = _ansi_key(value)
    if key is not None:
        return color(key)
    if len(value) == 6:
        return QColor("#" + value)
    return default


class TerminalWidget(QWidget):
    """Interaktív shell a panelben.
    Görgetés: egérgörgő, görgetősáv, Shift+PageUp/PageDown/Home/End.
    Kijelölés: húzás (a szélen túl húzva tovább görget), dupla klikk = szó, jobbklikk →
    Mindent kijelöl (a teljes előzménnyel). A kijelölés görgetéskor is megmarad.
    Másolás/beillesztés: Ctrl+C (kijelöléssel) / Ctrl+V, Ctrl+Shift+C/V és jobbklikkes menü."""

    shell_exited = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setCursor(Qt.CursorShape.IBeamCursor)

        self._apply_font(resize=False)

        self.screen = ScrollbackScreen(80, 24, history=5000)
        self.stream = pyte.ByteStream(self.screen)

        self.pid: int | None = None
        self.fd: int | None = None
        self._notifier: QSocketNotifier | None = None
        self._sel_start: tuple[int, int] | None = None
        self._sel_end: tuple[int, int] | None = None

        self._cwd = Path.home()
        self._env: dict[str, str] = {}

        self._drain_timer = QTimer(self)
        self._drain_timer.setSingleShot(True)
        self._drain_timer.setInterval(0)
        self._drain_timer.timeout.connect(self._drain)
        self._paint_timer = QTimer(self)
        self._paint_timer.setSingleShot(True)
        self._paint_timer.setInterval(PAINT_INTERVAL_MS)
        self._paint_timer.timeout.connect(self._flush_paint)
        self._last_cursor_y = 0
        theme_signals.changed.connect(self._on_theme_changed)

        # Görgetősáv a jobb szélen (a visszagörgetési előzményhez)
        self._scrollbar = QScrollBar(Qt.Orientation.Vertical, self)
        self._scrollbar.setCursor(Qt.CursorShape.ArrowCursor)
        self._scrollbar.valueChanged.connect(self._on_scrollbar)
        self._syncing_scrollbar = False
        self._style_scrollbar()
        # Kijelölés húzása a widget szélén túl: folyamatos görgetés
        self._drag_pos: QPoint | None = None
        self._drag_timer = QTimer(self)
        self._drag_timer.setInterval(50)
        self._drag_timer.timeout.connect(self._drag_scroll)

    def _apply_font(self, resize: bool = True):
        """Betűtípus a Beállításokból (ui/fonts.py) és a cellarács méretei."""
        font = terminal_font()
        self._cw = _snap_to_grid(font)
        self.setFont(font)
        self._bold_font = QFont(font)
        self._bold_font.setBold(True)
        self._bold_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0)
        bold_cw = _snap_to_grid(self._bold_font)
        fm = QFontMetrics(font)
        self._ch = max(1, fm.height())
        self._ascent = fm.ascent()
        # Egyben rajzolás csak akkor biztonságos, ha a betűtípus fix szélességű és
        # a félkövér változat is ugyanakkora cellát ad
        self._draw_runs = (
            QFontInfo(font).fixedPitch()
            and bold_cw == self._cw
            and fm.horizontalAdvance("M" * 50) == 50 * self._cw
        )
        if resize:
            self._resize_screen()

    def _on_theme_changed(self):
        self._apply_font()
        self._style_scrollbar()
        self.update()

    def _style_scrollbar(self):
        """Keskeny, a terminál hátteréhez illő görgetősáv (sötét terminálon se világítson)."""
        if not hasattr(self, "_scrollbar"):
            return
        background = color("terminal-background").name()
        handle = QColor(color("terminal-foreground"))
        handle.setAlpha(90)
        hover = QColor(handle)
        hover.setAlpha(150)
        rgba = lambda c: f"rgba({c.red()}, {c.green()}, {c.blue()}, {c.alpha()})"
        self._scrollbar.setStyleSheet(
            f"QScrollBar:vertical {{ background: {background}; width: 10px; margin: 0; border: none; }}"
            f"QScrollBar::handle:vertical {{ background: {rgba(handle)}; min-height: 24px;"
            " border-radius: 4px; margin: 2px; }"
            f"QScrollBar::handle:vertical:hover {{ background: {rgba(hover)}; }}"
            "QScrollBar::add-line, QScrollBar::sub-line { height: 0; }"
            "QScrollBar::add-page, QScrollBar::sub-page { background: none; }"
        )

    # ------------------------------------------------------------- shell

    @property
    def running(self) -> bool:
        return self.pid is not None

    def start(self, cwd: Path, env_overrides: dict[str, str | None] | None = None):
        """Elindítja (vagy újraindítja) a felhasználó shelljét a megadott mappában."""
        self.stop()
        self._cwd = cwd
        env = dict(os.environ)
        env["TERM"] = "xterm-256color"
        env["COLORTERM"] = "truecolor"
        for key, value in (env_overrides or {}).items():
            if value is None:
                env.pop(key, None)
            else:
                env[key] = value
        shell = env.get("SHELL") or "/bin/bash"

        self.screen.reset()
        self._resize_screen()
        cols, rows = self.screen.columns, self.screen.lines

        # Minden előkészítés fork előtt; a gyerek csak chdir + exec-et hív
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            pid, fd = os.forkpty()
        if pid == 0:  # gyerekfolyamat
            try:
                os.chdir(cwd)
            except OSError:
                pass
            try:
                os.execve(shell, [shell, "-i"], env)
            finally:
                os._exit(127)

        self.pid, self.fd = pid, fd
        os.set_blocking(fd, False)
        self._set_winsize(rows, cols)
        self._notifier = QSocketNotifier(fd, QSocketNotifier.Type.Read, self)
        self._notifier.activated.connect(self._on_readable)
        self.update()

    def stop(self):
        self._drain_timer.stop()
        if self._notifier is not None:
            self._notifier.setEnabled(False)
            self._notifier.deleteLater()
            self._notifier = None
        if self.pid is not None:
            try:
                os.kill(self.pid, signal.SIGHUP)
            except ProcessLookupError:
                pass
            self._reap(block=True)
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None

    def _reap(self, block: bool = False):
        """Begyűjti a kilépett shellt (zombie ne maradjon). Blokkolva max. ~0,2 s-ot
        vár a SIGHUP utáni kilépésre, utána SIGKILL."""
        if self.pid is None:
            return
        try:
            for _ in range(20 if block else 1):
                done, _status = os.waitpid(self.pid, os.WNOHANG)
                if done:
                    break
                if block:
                    time.sleep(0.01)
            else:
                if block:
                    os.kill(self.pid, signal.SIGKILL)
                    os.waitpid(self.pid, 0)
        except (ChildProcessError, ProcessLookupError):
            pass
        self.pid = None

    def write(self, data: bytes):
        if self.fd is None:
            return
        try:
            os.write(self.fd, data)
        except OSError:
            pass

    def run_command(self, command: str):
        """Parancs beírása a shellbe (az aktuális sort előbb töröljük)."""
        self._scroll_to_bottom()
        self.write(b"\x15" + command.encode("utf-8") + b"\r")

    def interrupt(self):
        self.write(b"\x03")

    def _on_readable(self):
        # A notifiert a feldolgozás idejére kikapcsoljuk; a _drain kapcsolja vissza,
        # amikor kiürült a pty
        if self._notifier is not None:
            self._notifier.setEnabled(False)
        self._drain()

    def _drain(self):
        """Kimenet feldolgozása időkeretben. Ha marad még adat, a következő
        eseményhurok-körben folytatjuk – közben a felület reagál (gépelés, Ctrl+C).
        Ha a program gyorsabban ír, mint ahogy feldolgozzuk, a pty puffere betelik
        és a program magától lelassul (mint egy valódi terminálban)."""
        if self.fd is None:
            return
        deadline = time.monotonic() + DRAIN_BUDGET_S
        while True:
            try:
                data = os.read(self.fd, READ_CHUNK)
            except BlockingIOError:
                if self._notifier is not None:
                    self._notifier.setEnabled(True)
                break
            except OSError:
                data = b""
            if not data:
                self._on_shell_exit()
                return
            self.stream.feed(data)
            if time.monotonic() >= deadline:
                self._drain_timer.start()
                break
        self._schedule_paint()

    def _schedule_paint(self):
        if not self._paint_timer.isActive():
            self._paint_timer.start()

    def _flush_paint(self):
        """Csak a megváltozott sorokat rajzoljuk újra (a pyte jegyzi, melyek azok)."""
        screen = self.screen
        lines = set(screen.dirty)
        screen.dirty.clear()
        lines.update((self._last_cursor_y, screen.cursor.y))
        self._last_cursor_y = screen.cursor.y
        self._sync_scrollbar()
        if screen.view_offset or len(lines) > screen.lines // 2:
            self.update()
            return
        for y in lines:
            if 0 <= y < screen.lines:
                self.update(0, 2 + y * self._ch, self.width(), self._ch)

    def _on_shell_exit(self):
        self.stop()
        self.stream.feed("\r\n\x1b[90m[A shell kilépett – nyomj Entert az újraindításhoz]\x1b[0m".encode())
        self._schedule_paint()
        self.shell_exited.emit()

    # ------------------------------------------------------------ méret

    def _set_winsize(self, rows: int, cols: int):
        if self.fd is not None:
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def _scrollbar_width(self) -> int:
        return self._scrollbar.sizeHint().width() if hasattr(self, "_scrollbar") else 0

    def _resize_screen(self):
        cols = max(10, (self.width() - 4 - self._scrollbar_width()) // self._cw)
        rows = max(2, (self.height() - 4) // self._ch)
        if (cols, rows) != (self.screen.columns, self.screen.lines):
            self.screen.resize(rows, cols)
            self._set_winsize(rows, cols)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        width = self._scrollbar_width()
        self._scrollbar.setGeometry(self.width() - width, 0, width, self.height())
        self._resize_screen()
        self._sync_scrollbar()

    # ------------------------------------------------------------ görgetés

    def _sync_scrollbar(self):
        """A görgetősáv kövesse az előzmény hosszát és a nézet helyzetét."""
        screen = self.screen
        history = len(screen.history)
        self._syncing_scrollbar = True
        self._scrollbar.setRange(0, history)
        self._scrollbar.setPageStep(screen.lines)
        self._scrollbar.setValue(history - screen.view_offset)
        self._syncing_scrollbar = False

    def _on_scrollbar(self, value: int):
        if self._syncing_scrollbar:
            return
        self.screen.view_offset = len(self.screen.history) - value
        self.update()

    def scroll_lines(self, delta: int):
        """delta > 0: vissza (felfelé), < 0: előre (lefelé)."""
        self.screen.scroll_view(delta)
        self._sync_scrollbar()
        self.update()

    # ------------------------------------------------------------ rajzolás

    def _selection_range(self):
        if self._sel_start is None or self._sel_end is None or self._sel_start == self._sel_end:
            return None
        return tuple(sorted((self._sel_start, self._sel_end)))

    def paintEvent(self, event):
        painter = QPainter(self)
        background = color("terminal-background")
        foreground = color("terminal-foreground")
        area = event.rect()
        painter.fillRect(area, background)
        screen = self.screen
        sel = self._selection_range()

        # Csak a frissítendő területbe eső sorok
        first = max(0, (area.top() - 2) // self._ch)
        last = min(screen.lines - 1, (area.bottom() - 2) // self._ch)
        for y in range(first, last + 1):
            row = screen.visible_row(y)
            top = 2 + y * self._ch
            x = 0
            while x < screen.columns:
                char = row[x]
                # Azonos stílusú karakterek egy menetben rajzolva
                run_end = x + 1
                while run_end < screen.columns:
                    other = row[run_end]
                    if (other.fg, other.bg, other.bold, other.reverse, other.underscore) != (
                        char.fg, char.bg, char.bold, char.reverse, char.underscore
                    ):
                        break
                    run_end += 1

                fg = _color(char.fg, foreground)
                bg = _color(char.bg, background)
                # Félkövér + alapszín → világos változat (mint a legtöbb terminálban)
                if char.bold and _ansi_key(char.fg) and not char.fg.startswith("bright"):
                    fg = _color("bright" + char.fg, fg)
                if char.reverse:
                    fg, bg = bg, fg

                left = 2 + x * self._cw
                width = (run_end - x) * self._cw
                if bg != background:
                    painter.fillRect(left, top, width, self._ch, bg)
                text = "".join(row[i].data for i in range(x, run_end))
                if text.strip():
                    painter.setFont(self._bold_font if char.bold else self.font())
                    painter.setPen(fg)
                    if self._draw_runs:
                        painter.drawText(left, top + self._ascent, text.rstrip())
                    else:
                        for i, ch in enumerate(text):
                            if ch != " ":
                                painter.drawText(left + i * self._cw, top + self._ascent, ch)
                    if char.underscore:
                        painter.drawLine(left, top + self._ch - 1, left + width, top + self._ch - 1)
                x = run_end

            if sel is not None:
                (sy, sx), (ey, ex) = sel
                line = screen.top_line() + y
                if sy <= line <= ey:
                    start = sx if line == sy else 0
                    end = ex if line == ey else screen.columns
                    sel_color = color("terminal-selection")
                    sel_color.setAlpha(140)
                    painter.fillRect(
                        2 + start * self._cw, top, (end - start) * self._cw, self._ch, sel_color
                    )

        at_bottom = screen.view_offset == 0
        if self.running and at_bottom and pyte.modes.DECTCEM in screen.mode:
            cx, cy = screen.cursor.x, screen.cursor.y
            rect_left = 2 + cx * self._cw
            rect_top = 2 + cy * self._ch
            if self.hasFocus():
                cursor_color = QColor(foreground)
                cursor_color.setAlpha(160)
                painter.fillRect(rect_left, rect_top, self._cw, self._ch, cursor_color)
            else:
                painter.setPen(foreground)
                painter.drawRect(rect_left, rect_top, self._cw - 1, self._ch - 1)

    # ---------------------------------------------------------- bevitel

    def event(self, event):
        # Ctrl+betű (Ctrl+C, Ctrl+R, Ctrl+D, ...) a shellé legyen, ne az IDE gyorsbillentyűje.
        # Az F-billentyűk és a Ctrl+Shift kombinációk maradnak az IDE-nek.
        if event.type() == QEvent.Type.ShortcutOverride:
            mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
            if mods == Qt.KeyboardModifier.ControlModifier and Qt.Key.Key_A <= event.key() <= Qt.Key.Key_Z:
                event.accept()
                return True
        return super().event(event)

    def focusNextPrevChild(self, _next):
        return False  # a Tab a shellé (kiegészítés), ne lépjen ki a widgetből

    def _scroll_to_bottom(self):
        if self.screen.view_offset:
            self.screen.view_offset = 0
            self._sync_scrollbar()
            self.update()

    def keyPressEvent(self, event):
        mods = event.modifiers()
        key = event.key()
        ctrl_shift = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier

        if (mods & ctrl_shift) == ctrl_shift and key == Qt.Key.Key_C:
            self.copy_selection()
            return
        if (mods & ctrl_shift) == ctrl_shift and key == Qt.Key.Key_V:
            self.paste()
            return
        only_ctrl = (mods & ~Qt.KeyboardModifier.KeypadModifier) == Qt.KeyboardModifier.ControlModifier
        # Ctrl+C: kijelölésnél másol, egyébként a megszakítás (SIGINT) a shellnek megy
        if only_ctrl and key == Qt.Key.Key_C and self._selection_range() is not None:
            self.copy_selection()
            self._clear_selection()
            return
        if only_ctrl and key == Qt.Key.Key_V:
            self.paste()
            return

        if mods & Qt.KeyboardModifier.ShiftModifier and key in (
            Qt.Key.Key_PageUp, Qt.Key.Key_PageDown, Qt.Key.Key_Home, Qt.Key.Key_End
        ):
            page = max(1, self.screen.lines - 1)
            self.scroll_lines({
                Qt.Key.Key_PageUp: page,
                Qt.Key.Key_PageDown: -page,
                Qt.Key.Key_Home: len(self.screen.history),
                Qt.Key.Key_End: -len(self.screen.history),
            }[key])
            return

        if not self.running:
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.start(self._cwd, self._env)
            return

        if self._selection_range() is not None:
            self.update()  # a kijelölés eltüntetése
        self._sel_start = self._sel_end = None
        self._scroll_to_bottom()

        if key in ARROWS:
            prefix = b"\x1bO" if APP_CURSOR_MODE in self.screen.mode else b"\x1b["
            self.write(prefix + ARROWS[key])
        elif key in KEY_SEQUENCES:
            self.write(KEY_SEQUENCES[key])
        elif event.text():
            data = event.text().encode("utf-8")
            if mods & Qt.KeyboardModifier.AltModifier:
                data = b"\x1b" + data
            self.write(data)
        # Nincs külön újrarajzolás: a shell visszhangja (echo) úgyis frissíti a sort

    def set_start_env(self, env: dict[str, str | None]):
        """Az újraindításhoz (Enter kilépés után) megjegyzett környezet."""
        self._env = env

    def paste(self):
        text = QGuiApplication.clipboard().text()
        if text and self.running:
            self._scroll_to_bottom()
            self.write(text.replace("\r\n", "\n").replace("\n", "\r").encode("utf-8"))

    def _selected_text(self) -> str:
        sel = self._selection_range()
        if sel is None:
            return ""
        (sy, sx), (ey, ex) = sel
        lines = []
        for line in range(sy, ey + 1):
            row = self.screen.line_at(line)
            if row is None:
                continue
            start = sx if line == sy else 0
            end = ex if line == ey else self.screen.columns
            lines.append("".join(row[x].data for x in range(start, end)).rstrip())
        # A képernyő alján lévő üres sorok ne kerüljenek a vágólapra
        while lines and not lines[-1]:
            lines.pop()
        return "\n".join(lines)

    def copy_selection(self):
        text = self._selected_text()
        if text:
            QGuiApplication.clipboard().setText(text)

    def _clear_selection(self):
        if self._sel_start is not None:
            self._sel_start = self._sel_end = None
            self.update()

    def select_all(self):
        """A teljes tartalom kijelölése – a visszagörgethető előzménnyel együtt."""
        screen = self.screen
        self._sel_start = (screen.first_line(), 0)
        self._sel_end = (screen.last_line(), screen.columns)
        self.update()

    def contextMenuEvent(self, event):
        """Jobbklikkes gyorsmenü: Másolás / Beillesztés / Mindent kijelöl."""
        menu = QMenu(self)
        copy_action = menu.addAction("Másolás")
        copy_action.setShortcut("Ctrl+Shift+C")
        copy_action.setEnabled(self._selection_range() is not None)
        paste_action = menu.addAction("Beillesztés")
        paste_action.setShortcut("Ctrl+Shift+V")
        paste_action.setEnabled(self.running and bool(QGuiApplication.clipboard().text()))
        menu.addSeparator()
        select_action = menu.addAction("Mindent kijelöl")
        menu.addSeparator()
        colors = menu.addMenu("Konzol színe")
        current = terminal_theme()
        theme_actions = {}
        for key, label in TERMINAL_THEMES.items():
            action = colors.addAction(label)
            action.setCheckable(True)
            action.setChecked(key == current)
            theme_actions[action] = key
        chosen = menu.exec(event.globalPos())
        if chosen in theme_actions:
            set_terminal_theme(theme_actions[chosen])
            return
        if chosen is copy_action:
            self.copy_selection()
        elif chosen is paste_action:
            self.paste()
        elif chosen is select_action:
            self.select_all()

    def _cell_at(self, pos: QPoint) -> tuple[int, int]:
        """(abszolút sor, oszlop) az egér helyén – a widgeten kívül a szélső sorra igazítva."""
        x = min(max(0, (pos.x() - 2) // self._cw), self.screen.columns)
        y = min(max(0, (pos.y() - 2) // self._ch), self.screen.lines - 1)
        return (self.screen.top_line() + y, x)

    def mousePressEvent(self, event):
        self.setFocus()
        if event.button() == Qt.MouseButton.LeftButton:
            self._sel_start = self._sel_end = self._cell_at(event.position().toPoint())
            self.update()
        elif event.button() == Qt.MouseButton.MiddleButton:
            self.paste()

    def mouseDoubleClickEvent(self, event):
        """Dupla klikk: a szó kijelölése (szóközig), mint a megszokott terminálokban."""
        if event.button() != Qt.MouseButton.LeftButton:
            return
        line, x = self._cell_at(event.position().toPoint())
        row = self.screen.line_at(line)
        if row is None:
            return
        text = "".join(row[i].data for i in range(self.screen.columns))
        if x >= len(text) or text[x].isspace():
            return
        start, end = x, x
        while start > 0 and not text[start - 1].isspace():
            start -= 1
        while end < len(text) and not text[end].isspace():
            end += 1
        self._sel_start, self._sel_end = (line, start), (line, end)
        self.update()
        self._to_selection_clipboard()

    def mouseMoveEvent(self, event):
        if self._sel_start is not None and event.buttons() & Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            self._sel_end = self._cell_at(pos)
            # A widget fölé / alá húzva folyamatosan görget (vissza a teljes előzményig)
            outside = pos.y() < 0 or pos.y() >= self.height()
            self._drag_pos = pos if outside else None
            if outside and not self._drag_timer.isActive():
                self._drag_timer.start()
            elif not outside:
                self._drag_timer.stop()
            self.update()

    def _drag_scroll(self):
        pos = self._drag_pos
        if pos is None or self._sel_start is None:
            self._drag_timer.stop()
            return
        # Minél távolabb a széltől, annál gyorsabban
        if pos.y() < 0:
            step = 1 + (-pos.y()) // max(1, self._ch)
        else:
            step = -(1 + (pos.y() - self.height()) // max(1, self._ch))
        self.scroll_lines(step)
        self._sel_end = self._cell_at(pos)

    def _to_selection_clipboard(self):
        text = self._selected_text()
        clipboard = QGuiApplication.clipboard()
        if text and clipboard.supportsSelection():
            # Linux-szokás: a kijelölés rögtön a kijelölési vágólapra kerül (középső klikk)
            clipboard.setText(text, clipboard.Mode.Selection)

    def mouseReleaseEvent(self, event):
        self._drag_timer.stop()
        self._drag_pos = None
        text = self._selected_text() if event.button() == Qt.MouseButton.LeftButton else ""
        clipboard = QGuiApplication.clipboard()
        if text and clipboard.supportsSelection():
            # Linux-szokás: a kijelölés rögtön a kijelölési vágólapra kerül (középső klikk)
            clipboard.setText(text, clipboard.Mode.Selection)

    def wheelEvent(self, event):
        # A kijelölés megmarad: abszolút sorokhoz kötődik, görgetés után is ugyanott van
        self.scroll_lines(3 if event.angleDelta().y() > 0 else -3)

    def closeEvent(self, event):
        self.stop()
        super().closeEvent(event)
