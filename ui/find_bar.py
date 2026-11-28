"""Keresés és csere a nyitott fájlban (Ctrl+F / Ctrl+H) – a szerkesztő jobb felső sarkában.

    ┌──────────────────────────────────────────────────────────────┐
    │ ▸ [ keresett szöveg      ] Aa  ab  .*   3 / 12   ↑  ↓   ✕     │
    │   [ csere                ] Csere  Mind                        │  ← Ctrl+H / ▸
    └──────────────────────────────────────────────────────────────┘

Enter / F3: következő, Shift+Enter / Shift+F3: előző, Esc: bezárás (a kurzor a
találaton marad). Az összes találat halványan, az aktuális erősebben kiemelve.
Aa: kis- és nagybetű számít · ab: csak egész szó · .*: reguláris kifejezés.
"""

from __future__ import annotations

from PySide6.QtCore import QRegularExpression, Qt, QTimer
from PySide6.QtGui import QColor, QTextCursor, QTextDocument
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QTextEdit,
    QToolButton,
)

from ui.theme import color

# Ennél több találatot nem emelünk ki (a számláló jelzi, ha több van)
MAX_HIGHLIGHTS = 2000


class FindBar(QFrame):
    def __init__(self, editor: QPlainTextEdit) -> None:
        super().__init__(editor)
        self.editor = editor
        self.setObjectName("findBar")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setAutoFillBackground(True)
        # Ne a szerkesztő kódbetűjét örökölje: a felület normál betűje kell
        self.setFont(QApplication.font())
        self._matches: list[tuple[int, int]] = []
        self._current = -1

        grid = QGridLayout(self)
        grid.setContentsMargins(6, 4, 6, 4)
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(4)

        self.toggle_replace = self._tool("▸", "Csere megnyitása (Ctrl+H)", checkable=True)
        self.toggle_replace.toggled.connect(self._show_replace)
        grid.addWidget(self.toggle_replace, 0, 0)

        self.find_edit = QLineEdit()
        self.find_edit.setPlaceholderText("Keresés")
        self.find_edit.setMinimumWidth(220)
        self.find_edit.textChanged.connect(self._schedule)
        self.find_edit.returnPressed.connect(self.find_next)
        self.find_edit.installEventFilter(self)
        grid.addWidget(self.find_edit, 0, 1)

        self.case_button = self._tool("Aa", "Kis- és nagybetű számít", checkable=True)
        self.word_button = self._tool("ab", "Csak egész szó", checkable=True)
        self.regex_button = self._tool(".*", "Reguláris kifejezés", checkable=True)
        for column, button in enumerate((self.case_button, self.word_button, self.regex_button), start=2):
            button.toggled.connect(self._schedule)
            grid.addWidget(button, 0, column)

        self.count_label = QLabel("")
        self.count_label.setMinimumWidth(70)
        self.count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        grid.addWidget(self.count_label, 0, 5)

        prev_button = self._tool("↑", "Előző találat (Shift+Enter, Shift+F3)")
        prev_button.clicked.connect(self.find_previous)
        next_button = self._tool("↓", "Következő találat (Enter, F3)")
        next_button.clicked.connect(self.find_next)
        close_button = self._tool("✕", "Bezárás (Esc)")
        close_button.clicked.connect(self.close_bar)
        grid.addWidget(prev_button, 0, 6)
        grid.addWidget(next_button, 0, 7)
        grid.addWidget(close_button, 0, 8)

        self.replace_edit = QLineEdit()
        self.replace_edit.setPlaceholderText("Csere erre")
        self.replace_edit.returnPressed.connect(self.replace_one)
        self.replace_edit.installEventFilter(self)
        grid.addWidget(self.replace_edit, 1, 1)
        self.replace_button = self._tool("Csere", "Az aktuális találat cseréje, majd a következő (Enter)")
        self.replace_button.clicked.connect(self.replace_one)
        self.replace_all_button = self._tool("Mind", "Az összes találat cseréje (egy lépésben visszavonható)")
        self.replace_all_button.clicked.connect(self.replace_all)
        grid.addWidget(self.replace_button, 1, 2, 1, 2)
        grid.addWidget(self.replace_all_button, 1, 4)
        self._replace_widgets = (self.replace_edit, self.replace_button, self.replace_all_button)
        self._show_replace(False)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._refresh)
        editor.textChanged.connect(lambda: self.isVisible() and self._schedule())
        self.hide()

    # ------------------------------------------------------------ felület

    def _tool(self, text: str, tip: str, checkable: bool = False) -> QToolButton:
        button = QToolButton()
        button.setText(text)
        button.setToolTip(tip)
        button.setCheckable(checkable)
        button.setAutoRaise(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    def _show_replace(self, on: bool) -> None:
        for widget in self._replace_widgets:
            widget.setVisible(on)
        self.toggle_replace.setText("▾" if on else "▸")
        self.adjustSize()
        self.reposition()

    def reposition(self) -> None:
        """A szerkesztő jobb felső sarkába (a görgetősáv és a minimap mellé)."""
        self.adjustSize()
        viewport = self.editor.viewport().geometry()
        x = max(0, viewport.right() - self.width() - 12)
        self.move(x, viewport.top() + 4)

    def open(self, replace: bool = False) -> None:
        """Ctrl+F / Ctrl+H: a kijelölt szöveg (ha egy soros) lesz a keresett."""
        selected = self.editor.textCursor().selectedText()
        if selected and " " not in selected:
            self.find_edit.setText(selected)
        self.toggle_replace.setChecked(replace or self.toggle_replace.isChecked() and self.isVisible())
        self.show()
        self.raise_()
        self.reposition()
        target = self.replace_edit if replace and self.find_edit.text() else self.find_edit
        target.setFocus()
        target.selectAll()
        self._refresh(jump=False)

    def close_bar(self) -> None:
        self.hide()
        self._matches, self._current = [], -1
        self.editor.set_find_selections([])
        self.editor.setFocus()

    def eventFilter(self, obj, event):
        if event.type() == event.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Escape:
                self.close_bar()
                return True
            shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            if obj is self.find_edit and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and shift:
                self.find_previous()
                return True
            if key == Qt.Key.Key_F3:
                (self.find_previous if shift else self.find_next)()
                return True
        return super().eventFilter(obj, event)

    # ------------------------------------------------------------ keresés

    def _schedule(self, *_args) -> None:
        self._timer.start()

    def _pattern(self) -> QRegularExpression | None:
        text = self.find_edit.text()
        if not text:
            return None
        source = text if self.regex_button.isChecked() else QRegularExpression.escape(text)
        if self.word_button.isChecked():
            source = rf"\b{source}\b"
        options = QRegularExpression.PatternOption.NoPatternOption
        if not self.case_button.isChecked():
            options |= QRegularExpression.PatternOption.CaseInsensitiveOption
        pattern = QRegularExpression(source, options)
        return pattern if pattern.isValid() else None

    def _refresh(self, jump: bool = True) -> None:
        """Az összes találat újragyűjtése és kiemelése; az aktuális a kurzorhoz legközelebbi."""
        pattern = self._pattern()
        self._matches = []
        if pattern is None:
            bad = bool(self.find_edit.text())
            self.count_label.setText("hibás minta" if bad else "")
            self.editor.set_find_selections([])
            return
        doc = self.editor.document()
        cursor = QTextCursor(doc)
        # A QTextDocument.find a minta saját kis-/nagybetű beállítását figyelmen kívül
        # hagyja: külön jelző kell hozzá
        flags = QTextDocument.FindFlag(0)
        if self.case_button.isChecked():
            flags |= QTextDocument.FindFlag.FindCaseSensitively
        total = 0
        while True:
            cursor = doc.find(pattern, cursor, flags)
            if cursor.isNull() or not cursor.hasSelection():
                break
            total += 1
            if len(self._matches) < MAX_HIGHLIGHTS:
                self._matches.append((cursor.selectionStart(), cursor.selectionEnd()))
        position = self.editor.textCursor().selectionStart()
        self._current = next((i for i, (s, _e) in enumerate(self._matches) if s >= position), 0 if self._matches else -1)
        if jump and self._matches:
            self._select(self._current)
        else:
            self._paint()

    def _paint(self) -> None:
        doc = self.editor.document()
        all_color = QColor(color("diag-warning"))
        all_color.setAlpha(70)
        current_color = QColor(color("diag-warning"))
        current_color.setAlpha(170)
        selections = []
        for index, (start, end) in enumerate(self._matches):
            cursor = QTextCursor(doc)
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            selection = QTextEdit.ExtraSelection()
            selection.cursor = cursor
            selection.format.setBackground(current_color if index == self._current else all_color)
            selections.append(selection)
        self.editor.set_find_selections(selections)
        if not self._matches:
            self.count_label.setText("nincs találat")
        else:
            more = "+" if len(self._matches) >= MAX_HIGHLIGHTS else ""
            self.count_label.setText(f"{self._current + 1} / {len(self._matches)}{more}")

    def _select(self, index: int) -> None:
        if not self._matches:
            self._paint()
            return
        self._current = index % len(self._matches)
        start, end = self._matches[self._current]
        cursor = self.editor.textCursor()
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        self.editor.setTextCursor(cursor)
        self.editor.centerCursor()
        self._paint()

    def find_next(self) -> None:
        if self._timer.isActive():
            self._timer.stop()
            self._refresh(jump=False)
        if self._matches:
            cursor = self.editor.textCursor()
            on_match = (cursor.selectionStart(), cursor.selectionEnd()) in self._matches
            if on_match:
                self._select(self._current + 1)
            else:
                position = cursor.position()
                self._select(next((i for i, (s, _e) in enumerate(self._matches) if s >= position), 0))

    def find_previous(self) -> None:
        if self._timer.isActive():
            self._timer.stop()
            self._refresh(jump=False)
        if self._matches:
            cursor = self.editor.textCursor()
            on_match = (cursor.selectionStart(), cursor.selectionEnd()) in self._matches
            if on_match:
                self._select(self._current - 1)
            else:
                position = cursor.selectionStart()
                before = [i for i, (s, _e) in enumerate(self._matches) if s < position]
                self._select(before[-1] if before else len(self._matches) - 1)

    # ------------------------------------------------------------ csere

    def _replacement_for(self, found: str) -> str:
        text = self.replace_edit.text()
        pattern = self._pattern()
        if self.regex_button.isChecked() and pattern is not None:
            # \1, \2 … visszahivatkozás a csoportokra
            match = pattern.match(found)
            if match.hasMatch():
                for group in range(match.lastCapturedIndex(), 0, -1):
                    text = text.replace(f"\\{group}", match.captured(group))
        return text

    def replace_one(self) -> None:
        """Ha a kijelölés éppen egy találat, kicseréli, és a következőre ugrik."""
        cursor = self.editor.textCursor()
        if (cursor.selectionStart(), cursor.selectionEnd()) in self._matches:
            cursor.insertText(self._replacement_for(cursor.selectedText()))
            self.editor.setTextCursor(cursor)
            self._refresh(jump=False)
        self.find_next()

    def replace_all(self) -> None:
        self._refresh(jump=False)
        if not self._matches:
            return
        doc = self.editor.document()
        cursor = QTextCursor(doc)
        cursor.beginEditBlock()
        count = 0
        # Hátulról előre: a korábbi pozíciók nem csúsznak el
        for start, end in reversed(self._matches):
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            cursor.insertText(self._replacement_for(cursor.selectedText()))
            count += 1
        cursor.endEditBlock()
        self._refresh(jump=False)
        self.count_label.setText(f"{count} csere")
