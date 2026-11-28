"""Visszavonási előzmények leírással – mint a LibreOffice Writer „Visszavonás ▾” listája.

A Qt szerkesztője tudja visszavonni a lépéseket, de nem mondja meg, mi volt az a
lépés. Ez az osztály a dokumentum változásait figyeli, és minden visszavonási
lépéshez feljegyez egy rövid leírást és a sort:

    Beírás: „raise ValueError” – 255. sor
    Beillesztés: 3 sor – 120. sor
    Törlés: 12 karakter – 40. sor
    Új sor – 41. sor

Használja: a Ctrl+Z / Ctrl+Y utáni tooltip (mi történt, mi jön legközelebb) és az
eszköztár Visszavonás ▾ / Mégis ▾ listája (több lépés egyszerre).
A Qt az egymás után gépelt karaktereket egy lépésbe vonja össze – a leírás is.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QPlainTextEdit

PREVIEW_CHARS = 28


@dataclass
class Step:
    line: int  # 1-től
    inserted: str = ""
    removed: int = 0
    removed_text: str = ""

    def describe(self) -> str:
        text = self.inserted.replace(" ", "\n").replace(" ", "\n")
        lines = text.count("\n")
        if text and not text.strip("\n "):
            what = "Új sor" if lines else "Szóköz beírása"
        elif text and lines:
            what = f"Beillesztés: {lines + 1} sor"
        elif text:
            short = text.strip()
            if len(short) > PREVIEW_CHARS:
                short = short[:PREVIEW_CHARS] + "…"
            what = f"Beírás: „{short}”"
        else:
            gone = self.removed_text.replace("\u2029", " ").strip()
            if gone and len(gone) <= PREVIEW_CHARS and self.removed_text.count("\u2029") == 0:
                what = f"Törlés: „{gone}”"
            elif self.removed_text.count("\u2029"):
                what = f"Törlés: {self.removed_text.count(chr(0x2029)) + 1} sor"
            else:
                what = f"Törlés: {self.removed} karakter"
        if text and self.removed:
            what = what.replace("Beírás", "Csere").replace("Beillesztés", "Csere")
        return f"{what} – {self.line}. sor"


class UndoHistory(QObject):
    def __init__(self, editor: QPlainTextEdit) -> None:
        super().__init__(editor)
        self.editor = editor
        self.document = document = editor.document()
        # Árnyékmásolat: így derül ki, mit töröltek, és hogy egy „változás” csak
        # átszínezés-e (a szintaxiskiemelő is jelez, de a szöveg ilyenkor nem változik)
        self._shadow = document.toRawText()
        self.steps: list[Step] = []  # [0 : done] visszavonható, [done :] újra elvégezhető
        self.done = 0
        self._pending: list[Step] = []
        self._new_levels = 0
        self._busy = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._reconcile)
        document.contentsChange.connect(self._on_change)
        document.undoCommandAdded.connect(self._on_level_added)

    # ------------------------------------------------------------ figyelés

    def _on_change(self, position: int, removed: int, added: int) -> None:
        cursor = QTextCursor(self.document)
        cursor.setPosition(position)
        line = cursor.blockNumber() + 1
        end = min(position + added, self.document.characterCount() - 1)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        inserted = cursor.selectedText() if added else ""
        old = self._shadow[position : position + removed]
        if old == inserted:
            return  # csak formázás (szintaxiskiemelés), a szöveg nem változott
        self._shadow = self._shadow[:position] + inserted + self._shadow[position + removed :]
        if self._busy:
            return  # a saját visszavonásunk / újra-elvégzésünk
        # Közös elő- és utótag levágása: csak a ténylegesen megváltozott rész számít
        start = 0
        while start < min(len(old), len(inserted)) and old[start] == inserted[start]:
            start += 1
        old, inserted = old[start:], inserted[start:]
        while old and inserted and old[-1] == inserted[-1]:
            old, inserted = old[:-1], inserted[:-1]
        self._pending.append(Step(line, inserted, len(old), old))
        self._timer.start()

    def _on_level_added(self) -> None:
        # A Qt pontosan egy jelzést küld minden új visszavonási lépésre (egy Ctrl+Z
        # ennyit von vissza); az összevont gépelés nem ad új jelzést
        if not self._busy:
            self._new_levels += 1
            self._timer.start()

    def _reconcile(self) -> None:
        """Új lépés → új bejegyzés; összevont gépelés → az utolsó bejegyzés bővül."""
        pending, self._pending = self._pending, []
        levels, self._new_levels = self._new_levels, 0
        if not self.document.isUndoAvailable() and not self.document.isRedoAvailable():
            self.steps, self.done = [], 0  # pl. setPlainText: törlődött a visszavonási lista
            return
        merged = None
        if pending:
            merged = pending[0]
            for step in pending[1:]:
                merged.inserted += step.inserted
                merged.removed += step.removed
                merged.removed_text = step.removed_text + merged.removed_text
        if levels:
            self.steps = self.steps[: self.done]  # új lépés után az „újra” ág elvész
            for _ in range(levels - 1):
                self.steps.append(Step(merged.line if merged else 1))
            self.steps.append(merged or Step(1))
            self.done = len(self.steps)
        elif merged is not None and self.done:
            last = self.steps[self.done - 1]
            last.inserted += merged.inserted
            last.removed += merged.removed
            last.removed_text = merged.removed_text + last.removed_text

    # ------------------------------------------------------------ lekérdezés

    def undo_label(self, depth: int = 0) -> str | None:
        """A depth-edik visszavonható lépés leírása (0 = a legutóbbi)."""
        self._flush()
        index = self.done - 1 - depth
        return self.steps[index].describe() if 0 <= index < len(self.steps) else None

    def redo_label(self, depth: int = 0) -> str | None:
        self._flush()
        index = self.done + depth
        return self.steps[index].describe() if 0 <= index < len(self.steps) else None

    def undo_labels(self) -> list[str]:
        self._flush()
        return [self.steps[i].describe() for i in range(self.done - 1, -1, -1)]

    def redo_labels(self) -> list[str]:
        self._flush()
        return [step.describe() for step in self.steps[self.done :]]

    # ------------------------------------------------------------ műveletek

    def _flush(self) -> None:
        if self._timer.isActive():
            self._timer.stop()
            self._reconcile()

    def undo(self, steps: int = 1) -> int:
        """steps lépés visszavonása; a ténylegesen visszavont lépések számát adja."""
        self._flush()
        made = 0
        self._busy = True
        try:
            while made < steps and self.document.isUndoAvailable():
                self.editor.undo()  # a szerkesztőé: a kurzor a visszavont helyre ugrik
                made += 1
        finally:
            self._busy = False
        self.done = max(0, self.done - made)
        return made

    def redo(self, steps: int = 1) -> int:
        self._flush()
        made = 0
        self._busy = True
        try:
            while made < steps and self.document.isRedoAvailable():
                self.editor.redo()
                made += 1
        finally:
            self._busy = False
        self.done = min(len(self.steps), self.done + made)
        return made
