import re
from pathlib import Path

from PySide6.QtCore import (
    QEvent,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QKeySequence,
    QPainter,
    QPolygon,
    QTextCharFormat,
    QTextCursor,
    QTextFormat,
)
from PySide6.QtWidgets import QPlainTextEdit, QTextEdit, QToolTip, QWidget

from ui import explain, fonts, git_gutter, hover, line_endings, view_prefs
from ui.checks import python_check
from ui.completion import CompletionPopup
from ui.find_bar import FindBar
from ui.fonts import editor_font
from ui.highlighter import CssHighlighter, MarkdownHighlighter, PythonHighlighter
from ui.indent import indent_width
from ui.invisibles import SUSPICIOUS_RE, suspicious
from ui.linter import RuffLinter, is_error
from ui.minimap import Minimap
from ui.shell_highlighter import ShellHighlighter, is_shell
from ui.theme import color, theme_signals
from ui.undo_history import UndoHistory

# def / class sor: a név kiolvasása a jelhez (ui/explain.py)
DEF_NAME = re.compile(r"\s*(?:async\s+)?(?:def|class)\s+(\w+)")

_hover_service: hover.HoverService | None = None


def hover_service() -> hover.HoverService:
    """Közös háttérszál a rámutatásos súgóhoz (az első szerkesztő hozza létre)."""
    global _hover_service
    if _hover_service is None:
        _hover_service = hover.HoverService()
    return _hover_service


# Teljesítmény: ennél több aláhúzást nem rajzolunk (a Problémák panel mindet listázza)
MAX_UNDERLINES = 500

# Automatikus párok: nyitó → záró. A zárójelpár kiemelése csak a zárójelekre vonatkozik.
AUTO_PAIRS = {"(": ")", "[": "]", "{": "}", '"': '"', "'": "'"}
BRACKETS = {"(": ")", "[": "]", "{": "}"}
CLOSING = {v: k for k, v in BRACKETS.items()}
# Ilyen hosszú fájlnál már nem keresünk zárójelpárt minden kurzormozgáskor
MAX_BRACKET_SCAN = 400_000


def _is_word(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def find_matching_bracket(text: str, pos: int) -> int | None:
    """A text[pos] zárójel párjának indexe (None, ha nincs párja vagy nem zárójel)."""
    ch = text[pos] if 0 <= pos < len(text) else ""
    if ch in BRACKETS:
        opening, closing, step = ch, BRACKETS[ch], 1
    elif ch in CLOSING:
        opening, closing, step = ch, CLOSING[ch], -1
    else:
        return None
    depth = 0
    i = pos
    limit = len(text)
    while 0 <= i < limit:
        c = text[i]
        if c == opening:
            depth += 1
        elif c == closing:
            depth -= 1
            if depth == 0:
                return i
        i += step
    return None


class LineNumberArea(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self):
        return QSize(self.editor.line_number_area_width(), 0)

    def paintEvent(self, event):
        self.editor.line_number_area_paint_event(event)

    def event(self, event):
        # Rámutatás a git-jelzésre: mi volt ott az utolsó commitban (ui/git_gutter.py)
        if event.type() == QEvent.Type.ToolTip:
            text = self.editor.git_gutter_tooltip(event.pos())
            if text:
                QToolTip.showText(event.globalPos(), text, self)
            else:
                QToolTip.hideText()
                event.ignore()
            return True
        return super().event(event)


SOURCE_LABELS = {"python": "Python", "ruff": "Ruff"}


class CodeEditor(QPlainTextEdit):
    # Az összes forrás (Python + Ruff) legutóbbi eredménye a Problémák panelnek;
    # minden elemben "source" mező jelzi, honnan jött
    diagnostics_changed = Signal(list)
    # ⓘ jel a def / class sor végén → részletes magyarázat (ui/explain.py); a sor száma 1-től
    explain_requested = Signal(int)
    # ✨ Mit jelent? – jobbklikkes menü egy hibás soron (a hiba adataival, ui/ai.py)
    error_explain_requested = Signal(dict)

    def __init__(self, file_path: Path, parent=None):
        super().__init__(parent)
        self.file_path = file_path
        # A fájl nem létezik a lemezen (törölve / ágváltás után ezen az ágon nincs);
        # a fül ilyenkor áthúzva, pirosan látszik (ui/tabs.py)
        self.file_missing = False
        # A fájl eredeti sorvége (ui/line_endings.py): mentéskor ezzel írjuk vissza
        self.eol = line_endings.LF
        self._diag_ranges = []
        self._last_diagnostics: list | None = None
        self._sources: dict[str, list] = {"python": [], "ruff": []}
        # ErrorLens: (sor eleji kurzor, üzenet, hiba-e) – a kurzor követi a szerkesztést
        self._lens: list[tuple[QTextCursor, str, bool]] = []
        self.linter: RuffLinter | None = None
        # A legutóbb kirajzolt jelek: (téglalap, sor száma 1-től, "readme" | "claude")
        self._info_marks: list[tuple[QRectF, int, str]] = []
        self.viewport().setMouseTracking(True)  # az ⓘ fölött kéz alakú egérmutató
        # Az ExtraSelection-ök forrásonként (aláhúzások, keresési találatok, zárójelpár);
        # a Qt csak egy listát ismer, ezért együtt állítjuk be őket
        self._diag_selections: list = []
        self._find_selections: list = []
        self._bracket_selections: list = []
        self.indent = indent_width(file_path)
        self.completion: CompletionPopup | None = None

        self._apply_font()
        self.cursorPositionChanged.connect(self._highlight_bracket_pair)
        fonts.zoom_signals.changed.connect(self._on_zoom_changed)
        self.find_bar = FindBar(self)
        # Visszavonási lépések leírással (Ctrl+Z tooltip, eszköztár Visszavonás ▾)
        self.undo_history = UndoHistory(self)
        self.minimap = Minimap(self)
        self.set_minimap_visible(view_prefs.enabled(view_prefs.MINIMAP))

        # A háttér- és betűszín a style.qss-ből jön (CodeEditor szelektor)

        self.line_number_area = LineNumberArea(self)
        # Git-jelzés a sorszámoknál: HEAD-változat (commit / ágváltás után újra) + gépelési szünetben diff
        self.git_marks = git_gutter.GutterMarks()
        self._git_base: str | None = None
        self._git_base_key: object = object()
        self._git_timer = QTimer(self)
        self._git_timer.setSingleShot(True)
        self._git_timer.setInterval(300)
        self._git_timer.timeout.connect(self.update_git_marks)
        self.textChanged.connect(self._git_timer.start)
        self.blockCountChanged.connect(self.update_line_number_area_width)
        self.updateRequest.connect(self.update_line_number_area)

        self.update_line_number_area_width(0)
        theme_signals.changed.connect(self._on_theme_changed)
        view_prefs.editor_prefs.changed.connect(self.viewport().update)
        # „Kijelöléskor” módban a jelek a kijelöléssel együtt mozognak
        self.selectionChanged.connect(
            lambda: view_prefs.whitespace_mode() == "selection" and self.viewport().update()
        )

        if self.file_path.suffix.lower() in (".md", ".markdown"):
            self.highlighter = MarkdownHighlighter(self.document())
        if self.file_path.suffix.lower() in (".css", ".qss"):
            self.highlighter = CssHighlighter(self.document())
        if is_shell(self.file_path):
            self.highlighter = ShellHighlighter(self.document())
        if self.file_path.suffix == ".py":
            self.highlighter = PythonHighlighter(self.document())
            self.linter = RuffLinter(self)
            self.linter.results_ready.connect(lambda items: self.set_source_diagnostics("ruff", items))
            self.textChanged.connect(self.linter.schedule)

            # A Python saját ellenőrzése (compile) – gépelési szünetben, helyben fut
            self._python_timer = QTimer(self)
            self._python_timer.setSingleShot(True)
            self._python_timer.setInterval(500)
            self._python_timer.timeout.connect(self._run_python_check)
            self.textChanged.connect(self._python_timer.start)

            # Súgó rámutatáskor (ui/hover.py): a főablak adja meg a projektet és az értelmezőt
            self.hover_context = lambda: (None, None)
            self._hover_pending: tuple[int, QPoint] | None = None
            hover_service().ready.connect(self._on_hover_ready)
            if hover.available():
                # Kódkiegészítés (ui/completion.py) – ugyanazon a jedi háttérszálon
                self.completion = CompletionPopup(self, hover_service(), lambda: self.hover_context())

    def _run_python_check(self):
        self.set_source_diagnostics("python", python_check(self.toPlainText(), str(self.file_path)))

    def set_source_diagnostics(self, source: str, items: list):
        """Egy forrás (python / ruff) új eredménye; a megjelenítés az összesítettből készül."""
        self._sources[source] = items
        self.set_diagnostics(self._sources["python"] + self._sources["ruff"])

    def set_ruff_enabled(self, enabled: bool):
        """Nézet → Ruff-ellenőrzés kapcsoló."""
        if self.linter is None:
            return
        if enabled:
            self.linter.schedule()
            self.linter.run()
        else:
            self.linter.stop()
            self.set_source_diagnostics("ruff", [])

    def refresh_error_lens(self):
        """Nézet → ErrorLens kapcsoló: a sorhátterek és üzenetek újrarajzolása."""
        items, self._last_diagnostics = self._last_diagnostics, None
        if items is not None:
            self.set_diagnostics(items)
        self.viewport().update()

    def toPlainText(self) -> str:
        """A szöveg úgy, ahogy a fájlban van. A Qt saját toPlainText()-je a nem törhető
        szóközt (U+00A0) csendben sima szóközre cserélné – így a mentés észrevétlenül
        átírná a fájlt, és a Python / Ruff sem látná a hibát. A bekezdés- és
        sorelválasztó (U+2029 / U+2028) a dokumentumban a sortörést jelenti."""
        return self.document().toRawText().replace("\u2029", "\n").replace("\u2028", "\n")

    @property
    def is_dirty(self) -> bool:
        # A dokumentum saját "módosítva" jelzője: visszavonás után is helyes marad
        return self.document().isModified()

    @is_dirty.setter
    def is_dirty(self, value: bool):
        self.document().setModified(value)

    def shutdown(self):
        """Fül bezárása előtt leállítja a háttérfolyamatokat."""
        if self.linter is not None:
            self.linter.stop()

    def _diag_position(self, location) -> int:
        block = self.document().findBlockByNumber(location["row"] - 1)
        if not block.isValid():
            return self.document().characterCount() - 1
        return block.position() + min(location["column"] - 1, block.length() - 1)

    def _apply_font(self):
        """Betűtípus a Beállításokból (ui/fonts.py, a nagyítással együtt); a tabulátor
        (ha a fájlban mégis van) a fájltípus behúzásával egyező széles (ui/indent.py)."""
        self.indent = indent_width(self.file_path)
        self.setFont(editor_font())
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * self.indent)

    def _on_zoom_changed(self, _size: int):
        self._apply_font()
        self.update_line_number_area_width(0)
        self.line_number_area.update()
        self.viewport().update()

    def wheelEvent(self, event):
        # Ctrl+görgő: nagyítás / kicsinyítés (minden szerkesztőre, ui/fonts.py)
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta:
                fonts.change_editor_zoom(1 if delta > 0 else -1)
            event.accept()
            return
        super().wheelEvent(event)

    # ------------------------------------------------------- kijelölések

    def _refresh_extra_selections(self):
        self.setExtraSelections(self._diag_selections + self._find_selections + self._bracket_selections)

    def set_find_selections(self, selections: list):
        """A Ctrl+F kereső találatainak kiemelése (ui/find_bar.py)."""
        self._find_selections = selections
        self._refresh_extra_selections()

    def _highlight_bracket_pair(self):
        """A kurzor előtt / után álló zárójel és a párja kiemelve (pár nélkül pirosan)."""
        self._bracket_selections = []
        doc = self.document()
        pos = self.textCursor().position()
        if doc.characterCount() <= MAX_BRACKET_SCAN and not self.textCursor().hasSelection():
            candidates = [p for p in (pos, pos - 1) if doc.characterAt(p) in BRACKETS or doc.characterAt(p) in CLOSING]
            if candidates:
                at = candidates[0]
                match = find_matching_bracket(self.toPlainText(), at)
                fmt = QTextCharFormat()
                if match is None:
                    fmt.setForeground(color("diag-error"))
                    fmt.setFontWeight(QFont.Weight.Bold)
                    spots = (at,)
                else:
                    highlight = QColor(color("menu-header"))
                    highlight.setAlpha(70)
                    fmt.setBackground(highlight)
                    fmt.setFontWeight(QFont.Weight.Bold)
                    spots = (at, match)
                for spot in spots:
                    cursor = QTextCursor(doc)
                    cursor.setPosition(spot)
                    cursor.setPosition(spot + 1, QTextCursor.MoveMode.KeepAnchor)
                    selection = QTextEdit.ExtraSelection()
                    selection.cursor = cursor
                    selection.format = fmt
                    self._bracket_selections.append(selection)
        self._refresh_extra_selections()

    def _on_theme_changed(self):
        # A betűtípus és a méret is változhatott
        self._apply_font()
        self.minimap.schedule()
        self.update_line_number_area_width(0)
        # Az aláhúzások színe a palettából jön: újraépítjük őket
        items, self._last_diagnostics = self._last_diagnostics, None
        if items is not None:
            self.set_diagnostics(items)
        self.line_number_area.update()
        self.viewport().update()

    def set_diagnostics(self, items):
        # Ha a Ruff ugyanazt adta, mint legutóbb, nincs mit újrarajzolni
        if items == self._last_diagnostics:
            return
        self._last_diagnostics = items
        selections = []
        self._diag_ranges = []
        self._lens = []
        lens_lines: dict[int, tuple[QTextCursor, str, bool]] = {}

        # Hibák (szintaxis) előre, hogy a korlát esetén is biztosan látsszanak
        ordered = sorted(items, key=lambda d: not is_error(d))[:MAX_UNDERLINES]
        for item in ordered:
            start = self._diag_position(item["location"])
            end = self._diag_position(item["end_location"])
            # Több soron átnyúló találatnál (pl. egy egész függvény) csak az első
            # sort húzzuk alá – a hullámvonal sok soron át olvashatatlanná teszi a kódot
            first_line_end = self.document().findBlock(start)
            end = min(end, first_line_end.position() + first_line_end.length() - 1)
            code = item.get("code")

            cursor = QTextCursor(self.document())
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)

            fmt = QTextCharFormat()
            fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
            fmt.setUnderlineColor(color("underline-error" if is_error(item) else "underline-warning"))

            selection = QTextEdit.ExtraSelection()
            selection.cursor = cursor
            selection.format = fmt
            selections.append(selection)

            label = SOURCE_LABELS.get(item.get("source", ""), "")
            message = f"{code}: {item['message']}" if code else item["message"]
            self._diag_ranges.append((start, end, f"{label} – {message}" if label else message))

            # ErrorLens: soronként egy üzenet, a hiba megelőzi a figyelmeztetést
            block_number = self.document().findBlock(start).blockNumber()
            known = lens_lines.get(block_number)
            if known is None or (is_error(item) and not known[2]):
                line_cursor = QTextCursor(self.document().findBlock(start))
                lens_lines[block_number] = (line_cursor, message, is_error(item))

        if view_prefs.enabled(view_prefs.ERROR_LENS):
            self._lens = list(lens_lines.values())
            for line_cursor, _message, error in self._lens:
                # Halvány, teljes szélességű sorháttér – a szöveg MÖGÉ rajzolódik
                background = QColor(color("underline-error" if error else "underline-warning"))
                background.setAlpha(30)
                fmt = QTextCharFormat()
                fmt.setBackground(background)
                fmt.setProperty(QTextFormat.Property.FullWidthSelection, True)
                selection = QTextEdit.ExtraSelection()
                selection.cursor = QTextCursor(line_cursor)
                selection.format = fmt
                selections.insert(0, selection)

        self._diag_selections = selections
        self._refresh_extra_selections()
        self.viewport().update()
        self.diagnostics_changed.emit(items)

    def paintEvent(self, event):
        super().paintEvent(event)
        self._paint_invisibles(event.rect())
        self._paint_info_marks(event.rect())
        if self._lens:
            self._paint_error_lens(event.rect())
        self._paint_completion_ghost()

    def _paint_completion_ghost(self):
        """Kódkiegészítés gyorstipp: a Tab-bal beírható folytatás szürkén a kurzor után."""
        if self.completion is None:
            return
        ghost = self.completion.ghost_text()
        if not ghost:
            return
        rect = self.cursorRect()
        painter = QPainter(self.viewport())
        painter.setFont(self.font())
        ink = QColor(color("gutter-foreground"))
        painter.setPen(ink)
        painter.drawText(rect.left() + 1, rect.top() + self.fontMetrics().ascent(), ghost)
        hint_x = rect.left() + 1 + self.fontMetrics().horizontalAdvance(ghost) + 8
        small = QFont(self.font())
        small.setPointSizeF(max(6.0, self.font().pointSizeF() * 0.8))
        painter.setFont(small)
        ink.setAlpha(150)
        painter.setPen(ink)
        painter.drawText(hint_x, rect.top() + self.fontMetrics().ascent(), "Tab")
        painter.end()

    def _paint_info_marks(self, area):
        """ⓘ a def / class sorok végén – kattintásra Claude elmagyarázza (ui/explain.py)."""
        self._info_marks = []
        if self.file_path.suffix != ".py" or not explain.active():
            return
        project_root = self.hover_context()[0] if hasattr(self, "hover_context") else None
        painter = QPainter(self.viewport())
        # A jel a szövegnél kicsit nagyobb és félkövér, hogy jól látszódjon és könnyű legyen eltalálni
        font = QFont(self.font())
        font.setPointSizeF(font.pointSizeF() + 2)
        font.setBold(True)
        painter.setFont(font)
        gap = self.fontMetrics().horizontalAdvance("  ")
        width = QFontMetrics(font).horizontalAdvance(explain.CLAUDE_MARK) + 6
        offset = self.contentOffset()
        block = self.firstVisibleBlock()
        while block.isValid():
            geometry = self.blockBoundingGeometry(block).translated(offset)
            if geometry.top() > area.bottom():
                break
            match = DEF_NAME.match(block.text()) if block.isVisible() else None
            kind = explain.mark_kind(project_root, match.group(1)) if match else None
            if kind is not None:
                layout = block.layout()
                line = layout.lineAt(0)
                x = geometry.left() + layout.position().x() + line.naturalTextWidth() + gap
                rect = QRectF(x, geometry.top() + layout.position().y() + line.y(), width, line.height())
                # ⓘ kék: helyi leírás a readme-ből · Ⓒ narancs: Claude, a keretből
                painter.setPen(QColor(color("menu-header" if kind == "readme" else "diag-warning")))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter,
                                 explain.INFO_MARK if kind == "readme" else explain.CLAUDE_MARK)
                self._info_marks.append((rect, block.blockNumber() + 1, kind))
            block = block.next()
        painter.end()

    def _info_mark_at(self, pos) -> int | None:
        mark = self._info_mark_hit(pos)
        return mark[1] if mark else None

    def _info_mark_hit(self, pos) -> tuple[QRectF, int, str] | None:
        for mark in self._info_marks:
            if mark[0].adjusted(-2, 0, 2, 0).contains(QPointF(pos)):
                return mark
        return None

    def mousePressEvent(self, event):
        line = self._info_mark_at(event.position().toPoint())
        if line is not None and event.button() == Qt.MouseButton.LeftButton:
            self.explain_requested.emit(line)
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        on_mark = self._info_mark_at(event.position().toPoint()) is not None
        self.viewport().setCursor(explain.CURSOR_ON_MARK if on_mark else Qt.CursorShape.IBeamCursor)
        super().mouseMoveEvent(event)

    def _paint_invisibles(self, area):
        """Láthatatlan karakterek (Nézet → Láthatatlan karakterek):
        szóköz ·, tabulátor →; a gyanús Unicode-karakterek (NBSP, nulla szélességű
        szóköz, BOM…) piros keretet kapnak – rámutatva a tipp megmondja, mi az."""
        mode = view_prefs.whitespace_mode()
        unicode_on = view_prefs.unicode_highlight()
        if mode == "none" and not unicode_on:
            return
        cursor = self.textCursor()
        sel_start, sel_end = cursor.selectionStart(), cursor.selectionEnd()
        if mode == "selection" and sel_start == sel_end and not unicode_on:
            return

        painter = QPainter(self.viewport())
        mark = QColor(color("gutter-foreground"))
        mark.setAlpha(190)
        trailing_bg = QColor(color("underline-warning"))
        trailing_bg.setAlpha(45)
        alarm = QColor(color("underline-error"))
        alarm_bg = QColor(alarm)
        alarm_bg.setAlpha(70)
        offset = self.contentOffset()
        block = self.firstVisibleBlock()

        while block.isValid():
            geometry = self.blockBoundingGeometry(block).translated(offset)
            if geometry.top() > area.bottom():
                break
            if block.isVisible() and geometry.bottom() >= area.top():
                text, layout, base = block.text(), block.layout(), block.position()

                def cell(i: int, layout=layout, geometry=geometry) -> QRectF:
                    line = layout.lineForTextPosition(i)
                    x1 = line.cursorToX(i)[0]
                    x2 = line.cursorToX(i + 1)[0]
                    return QRectF(geometry.left() + x1, geometry.top() + line.y(), x2 - x1, line.height())

                # Szóközök / tabulátorok
                if mode != "none":
                    end = len(text.rstrip(" \t"))
                    if mode == "all":
                        positions = [i for i, ch in enumerate(text) if ch in " \t"]
                    elif mode == "trailing":
                        positions = range(end, len(text))
                    else:  # selection
                        lo, hi = max(sel_start - base, 0), min(sel_end - base, len(text))
                        positions = [i for i in range(lo, hi) if text[i] in " \t"]
                    painter.setPen(mark)
                    for i in positions:
                        rect = cell(i)
                        if i >= end and mode == "trailing":
                            painter.fillRect(rect, trailing_bg)
                        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "·" if text[i] == " " else "→")

                # Gyanús Unicode-karakterek: mindig feltűnő piros keret
                if unicode_on:
                    for match in SUSPICIOUS_RE.finditer(text):
                        rect = cell(match.start())
                        if rect.width() < 5:  # nulla szélességű: legyen mit látni
                            rect = QRectF(rect.left() - 2, rect.top(), 5, rect.height())
                        painter.fillRect(rect, alarm_bg)
                        painter.setPen(alarm)
                        painter.drawRect(rect.adjusted(0, 0, -1, -1))
            block = block.next()
        painter.end()

    def _paint_error_lens(self, area):
        """ErrorLens: a sor végén dőlt, halvány üzenet (mint a VSCode bővítmény)."""
        painter = QPainter(self.viewport())
        font = QFont(self.font())
        font.setItalic(True)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        gap = metrics.horizontalAdvance("    ")
        offset = self.contentOffset()
        right = self.viewport().width() - 8

        # Amíg a kódkiegészítés gyorstippje látszik, a kurzor sorában ne legyen üzenet
        ghost_line = (
            self.textCursor().blockNumber()
            if self.completion is not None and self.completion.ghost_text()
            else -1
        )
        for line_cursor, message, error in self._lens:
            block = line_cursor.block()
            if not block.isValid() or not block.isVisible() or block.blockNumber() == ghost_line:
                continue
            geometry = self.blockBoundingGeometry(block).translated(offset)
            if geometry.bottom() < area.top() or geometry.top() > area.bottom():
                continue
            layout = block.layout()
            line = layout.lineAt(layout.lineCount() - 1)
            x = geometry.left() + layout.position().x() + line.x() + line.naturalTextWidth() + gap
            if any(mark[1] == block.blockNumber() + 1 for mark in self._info_marks):
                x += metrics.horizontalAdvance(explain.INFO_MARK) + gap  # ne takarja az ⓘ jelet
            if x >= right - metrics.horizontalAdvance("…"):
                continue
            text = metrics.elidedText(message, Qt.TextElideMode.ElideRight, int(right - x))
            pen = QColor(color("underline-error" if error else "underline-warning"))
            pen.setAlpha(200)
            painter.setPen(pen)
            top = geometry.top() + layout.position().y() + line.y()
            painter.drawText(
                QRectF(x, top, right - x, line.height()),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                text,
            )
        painter.end()

    def replace_text(self, new_text: str):
        """A teljes szöveg cseréje egy visszavonható lépésben, a kurzor és a görgetés
        megtartásával (formázáshoz, újratöltéshez)."""
        old_cursor = self.textCursor()
        line, col = old_cursor.blockNumber(), old_cursor.positionInBlock()
        scroll = self.verticalScrollBar().value()

        cursor = QTextCursor(self.document())
        cursor.beginEditBlock()
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.insertText(new_text)
        cursor.endEditBlock()

        block = self.document().findBlockByNumber(min(line, self.blockCount() - 1))
        cursor = QTextCursor(block)
        cursor.movePosition(
            QTextCursor.MoveOperation.Right,
            QTextCursor.MoveMode.MoveAnchor,
            min(col, block.length() - 1),
        )
        self.setTextCursor(cursor)
        self.verticalScrollBar().setValue(scroll)

    def reload_from_disk(self) -> bool:
        """Újratölti a fájlt (pl. git ágváltás után). True, ha változott a tartalom."""
        try:
            content, eol = line_endings.read(self.file_path)
        except (OSError, UnicodeDecodeError):
            return False
        self.eol = eol
        if content == self.toPlainText():
            return False
        self.replace_text(content)
        self.is_dirty = False
        return True

    def goto(self, row: int, column: int):
        """Kurzor a megadott (1-től számozott) sorra/oszlopra, középre görgetve."""
        cursor = QTextCursor(self.document())
        cursor.setPosition(self._diag_position({"row": row, "column": column}))
        self.setTextCursor(cursor)
        self.centerCursor()
        self.setFocus()

    def line_number_area_width(self) -> int:
        digits = len(str(max(1, self.blockCount())))
        return 18 + self.fontMetrics().horizontalAdvance("9") * digits  # +4: a git-jelzés csíkja

    def update_line_number_area_width(self, _):
        right = self.minimap.width() if getattr(self, "minimap", None) and self.minimap.isVisibleTo(self) else 0
        self.setViewportMargins(self.line_number_area_width(), 0, right, 0)

    def set_minimap_visible(self, on: bool):
        """Nézet → Minimap: a kódtérkép a jobb szélen (ui/minimap.py)."""
        self.minimap.setVisible(on)
        self.update_line_number_area_width(0)
        self._place_minimap()

    def _place_minimap(self):
        viewport = self.viewport().geometry()
        self.minimap.setGeometry(viewport.right() + 1, viewport.top(), self.minimap.width(), viewport.height())

    def update_line_number_area(self, rect, dy):
        if dy:
            self.line_number_area.scroll(0, dy)
        else:
            self.line_number_area.update(0, rect.y(), self.line_number_area.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self.update_line_number_area_width(0)

    def show_find(self, replace: bool = False):
        """Ctrl+F / Ctrl+H: kereső (és csere) sáv a jobb felső sarokban (ui/find_bar.py)."""
        self.find_bar.open(replace)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.find_bar.isVisible():
            self.find_bar.reposition()
        self._place_minimap()
        cr = self.contentsRect()
        self.line_number_area.setGeometry(
            QRect(cr.left(), cr.top(), self.line_number_area_width(), cr.height())
        )

    def refresh_git_base(self, key: object = None) -> None:
        """Az utolsó commit változatának újraolvasása; key (pl. a HEAD commit) változatlansága
        esetén nem kérdezi újra a gitet. None kulcs: mindig újraolvas."""
        if key is not None and key == self._git_base_key:
            return
        self._git_base_key = key if key is not None else object()
        self._git_base = git_gutter.head_text(self.file_path)
        self.update_git_marks()

    def update_git_marks(self) -> None:
        if view_prefs.enabled(view_prefs.GIT_GUTTER):
            self.git_marks = git_gutter.compute(self._git_base, self.toPlainText())
        else:
            self.git_marks = git_gutter.GutterMarks()
        self.line_number_area.update()
        if getattr(self, "minimap", None) is not None:
            self.minimap.update()

    def git_gutter_tooltip(self, pos: QPoint) -> str | None:
        if not self.git_marks or pos.x() < self.line_number_area.width() - 8:
            return None
        block = self.cursorForPosition(QPoint(0, pos.y())).block()
        return git_gutter.tooltip(self.git_marks, block.blockNumber())

    def line_number_area_paint_event(self, event):
        painter = QPainter(self.line_number_area)
        painter.fillRect(event.rect(), color("gutter-background"))

        block = self.firstVisibleBlock()
        block_number = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())

        marks = self.git_marks
        bar_x = self.line_number_area.width() - 4
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                painter.setPen(color("gutter-foreground"))
                painter.drawText(
                    0, top, self.line_number_area.width() - 6,
                    self.fontMetrics().height(), Qt.AlignmentFlag.AlignRight,
                    str(block_number + 1),
                )
                kind = marks.lines.get(block_number)
                if kind is not None:
                    painter.fillRect(bar_x, top, 3, bottom - top, QColor(git_gutter.COLORS[kind]))
                if block_number in marks.deleted:
                    self._paint_deleted_mark(painter, bar_x, top)
                if block_number == self.blockCount() - 1 and self.blockCount() in marks.deleted:
                    self._paint_deleted_mark(painter, bar_x, bottom)
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            block_number += 1

    @staticmethod
    def _paint_deleted_mark(painter: QPainter, x: int, y: int) -> None:
        """Piros háromszög a sorhatáron: ott sorok törlődtek az utolsó commit óta."""
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(git_gutter.COLORS["deleted"]))
        painter.drawPolygon(QPolygon([QPoint(x - 2, y - 4), QPoint(x + 4, y), QPoint(x - 2, y + 4)]))
        painter.restore()

    def keyPressEvent(self, event):
        completion = self.completion if view_prefs.enabled(view_prefs.COMPLETION) else None
        if completion is not None and completion.handle_key(event):
            return
        self._handle_key(event)
        if completion is None:
            return
        text = event.text()
        if text and (text.isalnum() or text in "_."):
            completion.on_text_typed(text)
        elif event.key() == Qt.Key.Key_Backspace and completion.isVisible():
            completion.on_text_typed("")
        elif text:
            completion.hide()

    def contextMenuEvent(self, event):
        """A szokásos menü; hibás soron kiegészítve: ✨ Mit jelent ez a hiba?"""
        menu = self.createStandardContextMenu()
        row = self.cursorForPosition(event.pos()).blockNumber() + 1
        diags = [d for d in self._sources["python"] + self._sources["ruff"] if d["location"]["row"] == row]
        if diags:
            menu.addSeparator()
            for diag in sorted(diags, key=lambda d: not is_error(d))[:3]:
                code = diag.get("code")
                label = f"{code}: {diag['message']}" if code else diag["message"]
                if len(label) > 60:
                    label = label[:60] + "…"
                action = menu.addAction(f"✨ Mit jelent? – {label}")
                action.triggered.connect(lambda _c=False, d=diag: self.error_explain_requested.emit(d))
        menu.exec(event.globalPos())

    def focusOutEvent(self, event):
        if self.completion is not None:
            self.completion.hide()
        super().focusOutEvent(event)

    def undo_with_hint(self, steps: int = 1):
        """Visszavonás, utána tooltip a kurzornál: mi lett visszavonva, mi jön legközelebb."""
        done_label = self.undo_history.undo_label(steps - 1)
        made = self.undo_history.undo(steps)
        if not made:
            self._show_hint("Nincs visszavonható lépés")
            return
        head = f"↶ Visszavonva: {done_label}" if made == 1 else f"↶ {made} lépés visszavonva (utolsó: {done_label})"
        following = self.undo_history.undo_label()
        lines = [head, f"Következő (Ctrl+Z): {following}" if following else "Nincs több visszavonható lépés",
                 "Újra: Ctrl+Y"]
        self._show_hint("\n".join(lines))

    def redo_with_hint(self, steps: int = 1):
        done_label = self.undo_history.redo_label(steps - 1)
        made = self.undo_history.redo(steps)
        if not made:
            self._show_hint("Nincs újra elvégezhető lépés")
            return
        head = f"↷ Újra: {done_label}" if made == 1 else f"↷ {made} lépés újra (utolsó: {done_label})"
        following = self.undo_history.redo_label()
        lines = [head, f"Következő (Ctrl+Y): {following}" if following else "Nincs több újra elvégezhető lépés"]
        self._show_hint("\n".join(lines))

    def _show_hint(self, text: str):
        rect = self.cursorRect()
        QToolTip.showText(self.viewport().mapToGlobal(rect.bottomLeft() + QPoint(0, 6)), text, self.viewport())

    def _handle_key(self, event):
        if event.matches(QKeySequence.StandardKey.Undo):
            self.undo_with_hint()
            return
        if event.matches(QKeySequence.StandardKey.Redo) or (
            event.key() == Qt.Key.Key_Y and event.modifiers() == Qt.KeyboardModifier.ControlModifier
        ):
            self.redo_with_hint()
            return
        key = event.key()
        mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        plain = mods in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier)

        if key == Qt.Key.Key_Escape and self.find_bar.isVisible():
            self.find_bar.close_bar()
            return
        if key == Qt.Key.Key_F3 and self.find_bar.find_edit.text():
            if not self.find_bar.isVisible():
                self.find_bar.open()
            shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
            (self.find_bar.find_previous if shift else self.find_bar.find_next)()
            return
        if key == Qt.Key.Key_Tab and mods == Qt.KeyboardModifier.NoModifier:
            self._indent_or_insert()
            return
        if key == Qt.Key.Key_Backtab:
            self._shift_lines(-1)
            return
        if key == Qt.Key.Key_Backspace and mods == Qt.KeyboardModifier.NoModifier and self._smart_backspace():
            return

        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            cursor = self.textCursor()
            current_line = cursor.block().text()
            indent = len(current_line) - len(current_line.lstrip(" "))
            before = current_line[: cursor.positionInBlock()].rstrip()
            extra = self.indent if (before.endswith(":") and self.file_path.suffix == ".py") else 0
            # Zárójelpár között (pl. "{|}") a záró a következő sorba kerül, köztük behúzott sor
            between = (
                not cursor.hasSelection()
                and self.document().characterAt(cursor.position() - 1) in BRACKETS
                and self.document().characterAt(cursor.position())
                == BRACKETS.get(self.document().characterAt(cursor.position() - 1))
            )
            cursor.beginEditBlock()
            super().keyPressEvent(event)
            if between:
                self.insertPlainText(" " * (indent + self.indent))
                keep = self.textCursor().position()
                self.insertPlainText("\n" + " " * indent)
                cursor_after = self.textCursor()
                cursor_after.setPosition(keep)
                self.setTextCursor(cursor_after)
            else:
                self.insertPlainText(" " * (indent + extra))
            cursor.endEditBlock()
            return

        text = event.text()
        if plain and len(text) == 1 and self._auto_pair(text):
            return

        super().keyPressEvent(event)

    # ------------------------------------------------------- behúzás

    def _selected_blocks(self) -> tuple[int, int]:
        cursor = self.textCursor()
        doc = self.document()
        start = doc.findBlock(cursor.selectionStart()).blockNumber()
        end_block = doc.findBlock(cursor.selectionEnd())
        end = end_block.blockNumber()
        # Ha a kijelölés a következő sor elején ér véget, azt a sort nem toljuk el
        if cursor.hasSelection() and end > start and cursor.selectionEnd() == end_block.position():
            end -= 1
        return start, end

    def _indent_or_insert(self):
        """Tab: több soros kijelölésnél a sorokat tolja beljebb; különben a következő
        tabulátorhelyig szóközöket szúr be (a kijelölt szöveget nem törli)."""
        cursor = self.textCursor()
        if cursor.hasSelection():
            start, end = self._selected_blocks()
            if end > start or cursor.selectedText() == cursor.block().text():
                self._shift_lines(1)
                return
        column = cursor.positionInBlock()
        self.insertPlainText(" " * (self.indent - column % self.indent))

    def _shift_lines(self, direction: int):
        """A kijelölt (vagy a kurzor alatti) sorok be- / kihúzása egy behúzásnyival,
        egyetlen visszavonható lépésben; utána a teljes sorok maradnak kijelölve."""
        doc = self.document()
        start, end = self._selected_blocks()
        had_selection = self.textCursor().hasSelection()
        old_column = self.textCursor().positionInBlock()
        cursor = QTextCursor(doc)
        cursor.beginEditBlock()
        shift = 0
        for number in range(start, end + 1):
            block = doc.findBlockByNumber(number)
            text = block.text()
            line = QTextCursor(block)
            if direction > 0:
                if text.strip() or start == end:
                    line.insertText(" " * self.indent)
                    shift = self.indent
            else:
                spaces = len(text) - len(text.lstrip(" "))
                remove = min(spaces, self.indent)
                if remove:
                    line.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, remove)
                    line.removeSelectedText()
                shift = -remove
        cursor.endEditBlock()
        first, last = doc.findBlockByNumber(start), doc.findBlockByNumber(end)
        result = QTextCursor(doc)
        if had_selection or start != end:
            result.setPosition(first.position())
            result.setPosition(last.position() + last.length() - 1, QTextCursor.MoveMode.KeepAnchor)
        else:
            result.setPosition(first.position() + max(0, min(len(first.text()), old_column + shift)))
        self.setTextCursor(result)

    def _smart_backspace(self) -> bool:
        """Backspace: üres zárójel- / idézőjelpár között mindkettőt törli; a sor eleji
        behúzásban az előző tabulátorhelyig töröl. True, ha kezelte."""
        cursor = self.textCursor()
        if cursor.hasSelection():
            return False
        doc = self.document()
        pos = cursor.position()
        before, after = doc.characterAt(pos - 1), doc.characterAt(pos)
        if before in AUTO_PAIRS and AUTO_PAIRS[before] == after:
            cursor.beginEditBlock()
            cursor.movePosition(QTextCursor.MoveOperation.Left)
            cursor.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, 2)
            cursor.removeSelectedText()
            cursor.endEditBlock()
            self.setTextCursor(cursor)
            return True
        column = cursor.positionInBlock()
        line_start = cursor.block().text()[:column]
        if column and not line_start.strip(" "):
            remove = column % self.indent or self.indent
            cursor.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.KeepAnchor, remove)
            cursor.removeSelectedText()
            self.setTextCursor(cursor)
            return True
        return False

    def _auto_pair(self, ch: str) -> bool:
        """Automatikus zárójel / idézőjel. True, ha a gépelést kezelte."""
        cursor = self.textCursor()
        doc = self.document()
        pos = cursor.position()
        after = doc.characterAt(pos)
        before = doc.characterAt(pos - 1)

        # Kijelölt szöveg + nyitójel: a kijelölés köré kerül a pár
        if cursor.hasSelection() and ch in AUTO_PAIRS:
            start, end = cursor.selectionStart(), cursor.selectionEnd()
            selected = cursor.selectedText()
            cursor.beginEditBlock()
            cursor.insertText(ch + selected + AUTO_PAIRS[ch])
            cursor.endEditBlock()
            cursor.setPosition(start + 1)
            cursor.setPosition(end + 1, QTextCursor.MoveMode.KeepAnchor)
            self.setTextCursor(cursor)
            return True
        if cursor.hasSelection():
            return False

        # Záró jel, ami már ott áll a kurzor után: csak átlépjük
        if (ch in CLOSING or ch in ('"', "'")) and after == ch:
            cursor.movePosition(QTextCursor.MoveOperation.Right)
            self.setTextCursor(cursor)
            return True
        if ch not in AUTO_PAIRS:
            return False
        # Szó előtt nem zárunk (pl. "(" egy meglévő név elé)
        if _is_word(after):
            return False
        # Idézőjel: csak zárójelen / listán belül párosítunk (pl. raise ValueError("|")),
        # sor végén (docstring """…""", x = "…) egyet ír be – így a három idézőjel is
        # gond nélkül begépelhető; szó után (angol don't) és idézőjel után sem párosít
        if ch in ('"', "'") and (_is_word(before) or before in ('"', "'") or after not in (")", "]", "}", ",")):
            return False
        cursor.beginEditBlock()
        cursor.insertText(ch + AUTO_PAIRS[ch])
        cursor.endEditBlock()
        cursor.movePosition(QTextCursor.MoveOperation.Left)
        self.setTextCursor(cursor)
        return True

    def _request_hover(self, event) -> bool:
        """Rámutatás egy névre: a jedi háttérben megkeresi a definícióját (ui/hover.py)."""
        if self.file_path.suffix != ".py" or not hover.available() or not view_prefs.enabled(view_prefs.HOVER):
            return False
        cursor = self.cursorForPosition(event.pos())
        rect = self.cursorRect(cursor)
        if abs(rect.center().y() - event.pos().y()) > rect.height():
            return False  # a szöveg alatti üres részre mutat
        doc, pos = self.document(), cursor.position()
        word = lambda ch: ch.isalnum() or ch == "_"
        column = cursor.positionInBlock()
        if not word(doc.characterAt(pos)):
            if not word(doc.characterAt(pos - 1)):
                return False
            column -= 1
        project_root, python = self.hover_context()
        request_id = hover_service().request(
            self.toPlainText(), self.file_path, project_root, python,
            cursor.blockNumber() + 1, column,
        )
        self._hover_pending = (request_id, event.globalPos())
        return True

    def _on_hover_ready(self, request_id: int, text: str):
        if self._hover_pending is None or self._hover_pending[0] != request_id:
            return  # régi kérés, vagy egy másik szerkesztőé
        global_pos = self._hover_pending[1]
        self._hover_pending = None
        # Csak ha az egér még ott van (a jedi első válasza néhány másodperc is lehet)
        if not text or (QCursor.pos() - global_pos).manhattanLength() > 12:
            return
        QToolTip.showText(global_pos, text, self.viewport())

    def viewportEvent(self, event):
        if event.type() in (QEvent.Type.Leave, QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress):
            self._hover_pending = None
        mark = self._info_mark_hit(event.pos()) if event.type() == QEvent.Type.ToolTip else None
        if mark is not None:
            text = (
                "ⓘ Leírás a projekt readme.md-jéből – helyi, nem fogy token"
                if mark[2] == "readme" else
                "Ⓒ Claude-magyarázat – a Claude-előfizetésed keretéből\n"
                "(kattintás után még megkérdezi; a megjegyzett válasz nem fogy)"
            )
            QToolTip.showText(event.globalPos(), text, self.viewport())
            return True
        if event.type() == QEvent.Type.ToolTip:
            pos = self.cursorForPosition(event.pos()).position()
            texts = [t for s, e, t in self._diag_ranges if s <= pos <= e]
            if view_prefs.unicode_highlight():
                # Gyanús karakter a mutató alatt / előtt: mi az, és hogyan javítható
                for at in (pos, pos - 1):
                    info = suspicious(self.document().characterAt(at) or " ")
                    if info:
                        texts.insert(0, f"⚠ Láthatatlan karakter: {info}\n"
                                        "Javítás: Kód → Láthatatlan karakterek javítása")
                        break
            if texts:
                QToolTip.showText(event.globalPos(), "\n".join(texts), self.viewport())
            elif not self._request_hover(event):
                QToolTip.hideText()
            return True
        return super().viewportEvent(event)