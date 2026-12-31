"""Rövid, lebegő visszajelzés a szerkesztőfelület tetején, vízszintesen középen (fade be / ki).

Mindent maga rajzol (nincs QGraphicsEffect: az első megjelenéskor üresre rajzolt)."""

from PySide6.QtCore import Property, QEvent, QPropertyAnimation, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import QWidget


def _mix(base: QColor, accent: QColor, ratio: float) -> QColor:
    return QColor(
        round(base.red() * (1 - ratio) + accent.red() * ratio),
        round(base.green() * (1 - ratio) + accent.green() * ratio),
        round(base.blue() * (1 - ratio) + accent.blue() * ratio),
    )


class EditorToast(QWidget):
    FADE_IN_MS = 160
    FADE_OUT_MS = 450
    PAD_X, PAD_Y = 18, 10

    def __init__(self, parent: QWidget, top_offset=lambda: 0) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._top_offset = top_offset  # a fülsor magassága: a toast a szerkesztő fölé kerül
        self._text = ""
        self._tint = QColor("#eeeeee")
        self._edge = QColor("#cccccc")
        self._text_color = QColor("#000000")
        self._opacity = 0.0
        self._fading_out = False
        self._fade = QPropertyAnimation(self, b"opacity", self)
        self._fade.finished.connect(self._after_fade)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.fade_out)
        parent.installEventFilter(self)  # a szülő átméretezésekor középen marad
        self.hide()

    def _get_opacity(self) -> float:
        return self._opacity

    def _set_opacity(self, value: float) -> None:
        self._opacity = value
        self.update()

    opacity = Property(float, _get_opacity, _set_opacity)

    def show_message(self, text: str, *, ok: bool = True, hide_after_ms: int = 1800) -> None:
        pal = self.palette()
        base = pal.color(QPalette.ColorRole.Window)
        accent = QColor("#2e9d4f") if ok else pal.color(QPalette.ColorRole.Highlight)
        self._tint = _mix(base, accent, 0.22)
        self._edge = _mix(base, accent, 0.6)
        self._text_color = pal.color(QPalette.ColorRole.WindowText)
        self._text = text
        font = self.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.15)
        self.setFont(font)
        metrics = self.fontMetrics()
        self.resize(
            metrics.horizontalAdvance(text) + 2 * self.PAD_X, metrics.height() + 2 * self.PAD_Y
        )
        self.reposition()
        self._hide_timer.stop()
        if not self.isVisible() or self._fading_out:
            self._start_fade(1.0, self.FADE_IN_MS)
            self.show()
        self.raise_()
        self.update()
        self._hide_timer.start(hide_after_ms)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(self._opacity)
        painter.setPen(QPen(self._edge, 1))
        painter.setBrush(self._tint)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 9, 9)
        painter.setPen(self._text_color)
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._text)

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
            self.move(max(0, (parent.width() - self.width()) // 2), self._top_offset() + 14)

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.Resize and self.isVisible():
            self.reposition()
        return False
