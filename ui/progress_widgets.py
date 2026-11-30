# ui/progress_widgets.py
# ----------------------

"""
Folyamatjelzők az állapotsorra (GitHub-műveletek: szinkronizálás, feltöltés…).

Beállítások → Megjelenés → Git nézet → „GitHub-folyamatjelző”:
  - ClassicProgress: hagyományos csík. Ha a git százalékot ad (pl. „Writing objects:
    45%”), kitöltődik; amíg nem ad, ide-oda futó csík.
  - KnightRiderBar: szegmenses „fénycsík” – egy kék fénypont fut oda-vissza,
    elhalványuló csóvával. A százalékot nem rajzolja (azt a mellette lévő felirat mutatja).
Mindkettő ugyanazt tudja: set_percent(None | 0–100), start(), stop().
"""

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QProgressBar, QWidget


class ClassicProgress(QProgressBar):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setTextVisible(False)
        self.setFixedSize(110, 12)
        self.set_percent(None)

    def set_percent(self, percent: int | None) -> None:
        if percent is None:
            self.setRange(0, 0)  # ide-oda futó csík: dolgozik, de nem tudni, mennyi van hátra
        else:
            self.setRange(0, 100)
            self.setValue(percent)

    def start(self) -> None:
        self.set_percent(None)

    def stop(self) -> None:
        self.set_percent(None)


class KnightRiderBar(QWidget):
    """Szegmensek sora sötét alapon; a fej oda-vissza fut, mögötte halványuló csóva."""

    SEGMENTS = 14
    TRAIL = 5  # ennyi szegmensen halványul el a csóva
    STEP_MS = 45

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(110, 12)
        self._pos = 0
        self._direction = 1
        # Minden szegmens fényereje (0–1): a fej 1-re állítja, utána lépésenként halványul
        self._glow = [0.0] * self.SEGMENTS
        self._timer = QTimer(self)
        self._timer.setInterval(self.STEP_MS)
        self._timer.timeout.connect(self._tick)

    def set_percent(self, _percent: int | None) -> None:
        pass  # a fénycsík nem méri a haladást – a felirat mutatja a százalékot

    def start(self) -> None:
        self._pos, self._direction = 0, 1
        self._glow = [0.0] * self.SEGMENTS
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def showEvent(self, event) -> None:
        if not self._timer.isActive():
            self.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self.stop()
        super().hideEvent(event)

    def _tick(self) -> None:
        fade = 1.0 / self.TRAIL
        self._glow = [max(0.0, g - fade) for g in self._glow]
        self._glow[self._pos] = 1.0
        nxt = self._pos + self._direction
        if not 0 <= nxt < self.SEGMENTS:
            self._direction *= -1
            nxt = self._pos + self._direction
        self._pos = nxt
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#151515"))
        painter.drawRoundedRect(QRectF(self.rect()), 3, 3)

        gap = 1.5
        inner = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        width = (inner.width() - gap * (self.SEGMENTS - 1)) / self.SEGMENTS
        off, on = QColor("#0A2238"), QColor("#3DAEE9")
        for i, glow in enumerate(self._glow):
            color = QColor(
                round(off.red() + (on.red() - off.red()) * glow),
                round(off.green() + (on.green() - off.green()) * glow),
                round(off.blue() + (on.blue() - off.blue()) * glow),
            )
            painter.setBrush(color)
            x = inner.left() + i * (width + gap)
            painter.drawRoundedRect(QRectF(x, inner.top(), width, inner.height()), 1.5, 1.5)
        painter.end()
