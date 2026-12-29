# ui/claude_window.py
# -------------------
"""
A Claude Code panel önálló, átméretezhető ablakban (a panelen a ⧉ gomb).

Az ablak csak a panelt tartalmazza (menüsor nélkül); ugyanaz a panel-példány költözik ide,
ezért a beszélgetés és a munkamenet megmarad. Az ablak bezárása = a Nézet → Claude Code panel
kikapcsolása; bekapcsolva ugyanebben az állapotban (önálló ablak) jön vissza, a legutóbbi
méretével és helyével.
"""

from __future__ import annotations

from PySide6.QtCore import QByteArray, Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget

from ui.settings import app_settings

GEOMETRY_KEY = "layout/claude_window_geometry"


class ClaudeWindow(QWidget):
    closed = Signal()

    def __init__(self, owner: QWidget) -> None:
        super().__init__(None)  # nincs szülő: önálló ablak, saját tálca-elemmel
        self.setObjectName("claudeWindow")
        self.setWindowIcon(owner.windowIcon())
        self.setStyleSheet(owner.styleSheet())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._restore_geometry(owner)

    def _restore_geometry(self, owner: QWidget) -> None:
        saved = app_settings().value(GEOMETRY_KEY)
        if isinstance(saved, QByteArray | bytes) and self.restoreGeometry(saved):
            return
        self.resize(520, max(520, owner.height() - 120))

    def adopt(self, panel: QWidget) -> None:
        """A panel ide költözik (a főablak splitteréből)."""
        if panel.parent() is not self:
            self.layout().addWidget(panel)
        panel.show()

    def _save_geometry(self) -> None:
        if self.isVisible():
            app_settings().setValue(GEOMETRY_KEY, self.saveGeometry())

    def hideEvent(self, event) -> None:
        self._save_geometry()
        super().hideEvent(event)

    def closeEvent(self, event) -> None:
        self._save_geometry()
        event.accept()
        self.closed.emit()

    def shutdown(self) -> None:
        """A főablak bezárásakor: a geometria mentése, az ablak eltűnik (a panelt a főablak állítja le)."""
        self._save_geometry()
        self.closed.disconnect()
        self.hide()
