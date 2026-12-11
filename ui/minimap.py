"""Minimap (kódtérkép) a szerkesztő jobb szélén – Nézet → Minimap.

A teljes fájl kicsinyített képe a szintaxisszínekkel; a látható rész egy halvány
téglalap. Kattintásra / húzásra oda ugrik a szerkesztő. Hosszú fájlnál a kép
összenyomódik, hogy mindig az egész fájl elférjen (nincs külön görgetés).
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QPlainTextEdit, QWidget

from ui.git_gutter import COLORS as GUTTER_COLORS
from ui.theme import color

WIDTH = 100  # px
LINE_HEIGHT = 2.0  # px / sor, ha elfér
CHAR_WIDTH = 1.0  # px / karakter
MAX_LINES = 30_000  # ennél hosszabb fájlnál csak az eleje látszik
REBUILD_DELAY_MS = 250


class Minimap(QWidget):
    def __init__(self, editor: QPlainTextEdit) -> None:
        super().__init__(editor)
        self.editor = editor
        self.setFixedWidth(WIDTH)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Kódtérkép – kattints vagy húzd a fájl adott részére ugráshoz")
        self._image: QImage | None = None
        self._line_height = LINE_HEIGHT
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(REBUILD_DELAY_MS)
        self._timer.timeout.connect(self.rebuild)
        editor.textChanged.connect(self.schedule)
        editor.verticalScrollBar().valueChanged.connect(self.update)
        self.hide()

    # ------------------------------------------------------------ kép

    def schedule(self) -> None:
        if self.isVisible():
            self._timer.start()

    def _scale(self) -> float:
        lines = max(1, min(self.editor.blockCount(), MAX_LINES))
        return min(LINE_HEIGHT, self.height() / lines) if self.height() else LINE_HEIGHT

    def rebuild(self) -> None:
        """A kicsinyített kép újrarajzolása (gépelési szünetben, átméretezéskor, témaváltáskor)."""
        if not self.isVisible() or self.width() <= 0 or self.height() <= 0:
            return
        ratio = self.devicePixelRatioF()
        image = QImage(
            int(self.width() * ratio), int(self.height() * ratio), QImage.Format.Format_ARGB32_Premultiplied
        )
        image.setDevicePixelRatio(ratio)
        image.fill(color("editor-background"))
        self._line_height = self._scale()
        default = QColor(color("editor-foreground"))
        painter = QPainter(image)
        block = self.editor.document().firstBlock()
        number = 0
        height = max(1.0, self._line_height * 0.8)
        while block.isValid() and number < MAX_LINES:
            text = block.text()
            if text.strip():
                y = number * self._line_height
                # Szintaxisszínek a kiemelő formátumaiból (ha van), különben az alapszín
                colors = [default] * len(text)
                for fmt_range in block.layout().formats():
                    fg = fmt_range.format.foreground()
                    if fg.style() != Qt.BrushStyle.NoBrush:
                        end = min(len(text), fmt_range.start + fmt_range.length)
                        for i in range(max(0, fmt_range.start), end):
                            colors[i] = fg.color()
                limit = min(len(text), int(self.width() / CHAR_WIDTH))
                start = None
                for i in range(limit + 1):
                    solid = i < limit and not text[i].isspace()
                    if solid and start is None:
                        start = i
                    if start is not None and (not solid or colors[i] != colors[start]):
                        ink = QColor(colors[start])
                        ink.setAlpha(170)
                        painter.fillRect(
                            QRectF(start * CHAR_WIDTH, y, (i - start) * CHAR_WIDTH, height), ink
                        )
                        start = i if solid else None
            block = block.next()
            number += 1
        painter.end()
        self._image = image
        self.update()

    # ------------------------------------------------------------ rajzolás

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.rebuild()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.schedule()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), color("editor-background"))
        if self._image is not None:
            painter.drawImage(0, 0, self._image)
        # A szerkesztőben éppen látható rész
        first = self.editor.firstVisibleBlock().blockNumber()
        visible = max(1, self.editor.viewport().height() // max(1, self.editor.fontMetrics().height()))
        region = QColor(color("editor-foreground"))
        region.setAlpha(28)
        top = first * self._line_height
        painter.fillRect(QRectF(0, top, self.width(), max(4.0, visible * self._line_height)), region)
        # Git-jelzés (ui/git_gutter.py): színes csík a bal szélen, mint a szerkesztő sorszámainál
        marks = getattr(self.editor, "git_marks", None)
        if marks:
            height = max(2.0, self._line_height)
            for line, kind in marks.lines.items():
                painter.fillRect(QRectF(1, line * self._line_height, 3, height), QColor(GUTTER_COLORS[kind]))
            for line in marks.deleted:
                painter.fillRect(QRectF(1, line * self._line_height - 1, 4, 2), QColor(GUTTER_COLORS["deleted"]))
        edge = QColor(color("gutter-foreground"))
        edge.setAlpha(80)
        painter.setPen(edge)
        painter.drawLine(0, 0, 0, self.height())

    # ------------------------------------------------------------ ugrás

    def _jump(self, y: float) -> None:
        line = int(y / max(0.01, self._line_height))
        visible = max(1, self.editor.viewport().height() // max(1, self.editor.fontMetrics().height()))
        bar = self.editor.verticalScrollBar()
        bar.setValue(max(0, min(bar.maximum(), line - visible // 2)))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._jump(event.position().y())

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._jump(event.position().y())

    def wheelEvent(self, event) -> None:
        # A minimap fölött görgetve a szerkesztő görög
        self.editor.wheelEvent(event)
