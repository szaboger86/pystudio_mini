# ui/history_dialog.py
# --------------------

"""
Helyi előzmények ablak (Fájl → Helyi előzmények…, vagy jobb klikk a fülön).

    ┌ Változatok ─────────────────┬ Ez a változat ──────┬ Jelenlegi (szerkesztőben) ┐
    │ ma 16:42:10 – mentés        │  …                  │  …                        │
    │ ma 16:30:02 – autom. mentés │                     │                           │
    └─────────────────────────────┴─────────────────────┴───────────────────────────┘
                                          [ Visszaállítás erre ]  [ Bezárás ]

A visszaállítás a szerkesztőbe tölti a régi változatot (Ctrl+Z-vel visszavonható,
mentésig a lemezen semmi sem változik); előtte a jelenlegi szöveg is bekerül az
előzmények közé, így semmi sem vész el.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ui import local_history
from ui.commit_view import SideBySide


class LocalHistoryDialog(QDialog):
    def __init__(self, parent: QWidget | None, editor) -> None:
        super().__init__(parent)
        self.editor = editor
        self.restored = False
        path = editor.file_path
        self.setWindowTitle(f"Helyi előzmények – {path.name}")
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        window = parent.window() if parent is not None else None
        if window is not None:
            self.resize(max(900, int(window.width() * 0.85)), max(560, int(window.height() * 0.85)))

        layout = QVBoxLayout(self)
        info = QLabel(
            f"<b>{path}</b><br>A gitől független, helyi mentések: minden mentéskor készül egy "
            "változat (automatikus mentésnél legfeljebb 5 percenként). Válassz egyet a "
            "bal oldalon – mellette a jelenlegi szöveggel összevetve látszik."
        )
        info.setWordWrap(True)
        info.setObjectName("settingsDescriptionLabel")
        layout.addWidget(info)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.list = QListWidget()
        self._entries = local_history.entries(path)
        for entry in self._entries:
            item = QListWidgetItem(f"{local_history.describe_time(entry.time)}  –  {entry.source}")
            item.setToolTip(str(entry.file))
            self.list.addItem(item)
        splitter.addWidget(self.list)
        self.side = SideBySide()
        splitter.addWidget(self.side)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([280, 1000])
        layout.addWidget(splitter, 1)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self.restore_button = QPushButton("Visszaállítás erre")
        self.restore_button.setToolTip(
            "A kiválasztott változat a szerkesztőbe kerül (Ctrl+Z-vel visszavonható); "
            "a lemezen csak mentéskor változik"
        )
        self.restore_button.setEnabled(False)
        self.restore_button.clicked.connect(self._restore)
        close = QPushButton("Bezárás")
        close.clicked.connect(self.reject)
        bottom.addWidget(self.restore_button)
        bottom.addWidget(close)
        layout.addLayout(bottom)

        self.list.currentRowChanged.connect(self._show)
        if self._entries:
            self.list.setCurrentRow(0)
        else:
            self.side.show_message(
                "Ehhez a fájlhoz még nincs helyi előzmény.\n\n"
                "Az első mentéskor készül az első változat."
            )

    def _show(self, row: int) -> None:
        if row < 0:
            return
        entry = self._entries[row]
        try:
            old = entry.read()
        except OSError as exc:
            self.side.show_message(f"Nem olvasható: {exc}")
            self.restore_button.setEnabled(False)
            return
        current = self.editor.toPlainText()
        self.side.set_texts(old, current, f"Ez a változat ({local_history.describe_time(entry.time)})",
                            "Jelenlegi (szerkesztőben)", self.editor.file_path)
        self.restore_button.setEnabled(old != current)

    def _restore(self) -> None:
        entry = self._entries[self.list.currentRow()]
        old = entry.read()
        # A felülírt szöveg se vesszen el
        local_history.record(self.editor.file_path, self.editor.toPlainText(), "visszaállítás előtt")
        self.editor.replace_text(old)
        self.restored = True
        self.accept()
