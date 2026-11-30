"""Kódkiegészítés Python-fájlokban (jedi) – gépelés közben felugró lista.

    QMessa|
    ┌──────────────────────────┐
    │ QMessageBox       class  │  ← Tab / Enter: beírja · ↑ ↓: választás · Esc: bezár
    │ QMessageLogger    class  │
    └──────────────────────────┘

A kiválasztott javaslat hiányzó része szürkén, gyorstippként a kurzor után is
látszik (QMessa|geBox) – a Tab pontosan ezt írja be.
Két betű után, vagy pont (.) után kérdezi a jedit (háttérszálon, ui/hover.py);
további gépelésnél a meglévő listát szűri, amíg a szó eleje egyezik.
Megjegyzésben és szövegben (string) nem ugrik fel. Nézet → Kódkiegészítés: ki/be.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QListWidget, QListWidgetItem, QPlainTextEdit

MIN_PREFIX = 2
DELAY_MS = 120
VISIBLE_ROWS = 9
MAX_SHOWN = 200  # a listában ennyi látszik; a gépelés úgyis szűkíti

KIND_LABELS = {
    "class": "osztály",
    "function": "függvény",
    "module": "modul",
    "instance": "példány",
    "statement": "változó",
    "param": "paraméter",
    "keyword": "kulcsszó",
    "property": "tulajdonság",
    "path": "útvonal",
}


def word_before(text: str) -> str:
    """A kurzor előtti (még be nem fejezett) név – betű, szám, aláhúzás."""
    i = len(text)
    while i > 0 and (text[i - 1].isalnum() or text[i - 1] == "_"):
        i -= 1
    return text[i:]


def in_comment_or_string(line: str) -> bool:
    """Nagyjából: a sor eddigi részében nyitva maradt-e egy szöveg, vagy kezdődött-e megjegyzés."""
    quote = None
    i = 0
    while i < len(line):
        ch = line[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "#":
            return True
        i += 1
    return quote is not None


class CompletionPopup(QListWidget):
    """A javaslatlista a kurzor alatt. Nem veszi el a fókuszt: a billentyűket a
    szerkesztő kapja, és a handle_key() dönti el, mi tartozik a listára."""

    def __init__(self, editor: QPlainTextEdit, service, context) -> None:
        super().__init__(editor.viewport())
        self.editor = editor
        self.service = service
        self.context = context  # () -> (projekt gyökér, python)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFont(QApplication.font())
        self.setUniformItemSizes(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.itemClicked.connect(lambda _item: self.accept())
        # A gyorstipp (szürke folytatás) a kiválasztott javaslatot követi
        self.currentRowChanged.connect(lambda _row: self.editor.viewport().update())
        self._items: list[tuple[str, str]] = []
        self._request: int | None = None
        self._request_prefix = ""
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(DELAY_MS)
        self._timer.timeout.connect(self._ask)
        service.completions_ready.connect(self._on_ready)
        self.hide()

    # ------------------------------------------------------------ indítás

    def _line_before_cursor(self) -> str:
        cursor = self.editor.textCursor()
        return cursor.block().text()[: cursor.positionInBlock()]

    def on_text_typed(self, text: str) -> None:
        """A szerkesztő hívja minden begépelt karakter után."""
        before = self._line_before_cursor()
        if in_comment_or_string(before):
            self.hide()
            return
        prefix = word_before(before)
        after_dot = before[: len(before) - len(prefix)].endswith(".")
        if self.isVisible() and prefix and prefix.startswith(self._request_prefix):
            self._filter(prefix)  # a meglévő lista szűrése, új kérés nélkül
            return
        if (text == "." and not prefix) or len(prefix) >= MIN_PREFIX or (after_dot and prefix):
            self._timer.start()
        else:
            self.hide()

    def _ask(self) -> None:
        cursor = self.editor.textCursor()
        before = self._line_before_cursor()
        self._request_prefix = word_before(before)
        root, python = self.context()
        self._request = self.service.complete(
            self.editor.toPlainText(), self.editor.file_path, root, python,
            cursor.blockNumber() + 1, cursor.positionInBlock(),
        )

    def _on_ready(self, request_id: int, items: list) -> None:
        if request_id != self._request:
            return  # régi kérés, vagy egy másik szerkesztőé
        self._request = None
        self._items = items
        self._filter(word_before(self._line_before_cursor()))

    # ------------------------------------------------------------ lista

    def _filter(self, prefix: str) -> None:
        lowered = prefix.lower()
        shown = [(n, k) for n, k in self._items if n.lower().startswith(lowered)]
        # Ha az egyetlen javaslat pontosan az, amit beírtunk, nincs mit felajánlani
        if not shown or (len(shown) == 1 and shown[0][0] == prefix):
            self.hide()
            return
        self.clear()
        for name, kind in shown[:MAX_SHOWN]:
            item = QListWidgetItem(f"{name}    {KIND_LABELS.get(kind, kind)}")
            item.setData(Qt.ItemDataRole.UserRole, name)
            self.addItem(item)
        self.setCurrentRow(0)
        self._place()
        self.show()
        self.raise_()
        self.editor.viewport().update()

    def _place(self) -> None:
        rect = self.editor.cursorRect()
        row_height = max(16, self.sizeHintForRow(0))
        height = row_height * min(VISIBLE_ROWS, self.count()) + 6
        width = min(460, max(240, self.sizeHintForColumn(0) + 36))
        viewport = self.editor.viewport()
        x = min(rect.left(), max(0, viewport.width() - width))
        y = rect.bottom() + 2
        if y + height > viewport.height() and rect.top() - height > 0:
            y = rect.top() - height - 2  # nem fér el alatta: fölé kerül
        self.setGeometry(x, y, width, height)

    def accept(self) -> None:
        item = self.currentItem()
        if item is None:
            self.hide()
            return
        name = item.data(Qt.ItemDataRole.UserRole)
        cursor = self.editor.textCursor()
        prefix = word_before(self._line_before_cursor())
        cursor.beginEditBlock()
        cursor.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.KeepAnchor, len(prefix))
        cursor.insertText(name)
        cursor.endEditBlock()
        self.editor.setTextCursor(cursor)
        self.hide()

    def handle_key(self, event) -> bool:
        """True, ha a billentyű a listáé volt (a szerkesztő ne dolgozza fel)."""
        if not self.isVisible():
            return False
        key = event.key()
        if key in (Qt.Key.Key_Tab, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.accept()
            return True
        if key == Qt.Key.Key_Escape:
            self.hide()
            return True
        if key in (Qt.Key.Key_Down, Qt.Key.Key_Up, Qt.Key.Key_PageDown, Qt.Key.Key_PageUp):
            step = {Qt.Key.Key_Down: 1, Qt.Key.Key_Up: -1,
                    Qt.Key.Key_PageDown: VISIBLE_ROWS, Qt.Key.Key_PageUp: -VISIBLE_ROWS}[key]
            self.setCurrentRow(max(0, min(self.count() - 1, self.currentRow() + step)))
            return True
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Home, Qt.Key.Key_End):
            self.hide()
        return False

    def ghost_text(self) -> str:
        """A Tab-bal beírandó folytatás (gyorstipp) – csak ha a kiválasztott név pontosan a
        begépelt szóval kezdődik, és a kurzor után nem áll más szöveg a sorban."""
        if not self.isVisible() or self.currentItem() is None:
            return ""
        cursor = self.editor.textCursor()
        rest = cursor.block().text()[cursor.positionInBlock():]
        if rest.strip(" )]}:,"):
            return ""
        name = self.currentItem().data(Qt.ItemDataRole.UserRole)
        prefix = word_before(self._line_before_cursor())
        return name[len(prefix):] if name.startswith(prefix) else ""

    def hide(self) -> None:
        self._timer.stop()
        was_visible = self.isVisible()
        super().hide()
        if was_visible:
            self.editor.viewport().update()
