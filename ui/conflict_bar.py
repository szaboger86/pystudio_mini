# ui/conflict_bar.py
# ------------------

"""
Ütközéssáv a szerkesztő fölött – akkor látszik, ha egy áthozás (git merge) közben
ütköző fájl van megnyitva.

    ┌ ⚠ Ütközés: README.md – … (még 1 fájl)   [ Elfogad (git add) ] [ Áthozás megszakítása ] ┐

Elfogad: mentés, ellenőrzés (maradt-e ütközésjel), git add – az utolsó fájl után a
főablak magától befejezi az áthozást (commit).
"""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton


class ConflictBar(QFrame):
    accept_clicked = Signal()
    abort_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("conflictBar")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(10)

        self.label = QLabel()
        self.label.setObjectName("conflictBarLabel")
        self.label.setWordWrap(True)
        layout.addWidget(self.label, 1)

        self.accept_button = QPushButton("Elfogad (git add)")
        self.accept_button.setObjectName("conflictAcceptButton")
        self.accept_button.setToolTip(
            "Mentés és a fájl feloldottnak jelölése (git add). Ha ez volt az utolsó "
            "ütköző fájl, az áthozás befejeződik (commit)."
        )
        self.accept_button.clicked.connect(self.accept_clicked)
        layout.addWidget(self.accept_button)

        self.abort_button = QPushButton("Áthozás megszakítása")
        self.abort_button.setToolTip("git merge --abort – minden visszaáll az áthozás előtti állapotra")
        self.abort_button.clicked.connect(self.abort_clicked)
        layout.addWidget(self.abort_button)
        self.hide()

    def show_for(self, file_name: str, source: str, target: str, remaining: int) -> None:
        more = f" (rajta kívül még {remaining - 1} ütköző fájl)" if remaining > 1 else ""
        self.label.setText(
            f"⚠ <b>Ütközés: {file_name}</b>{more} – áthozás: {source} → {target}.<br>"
            f"A <tt>&lt;&lt;&lt;&lt;&lt;&lt;&lt; HEAD</tt> alatt a(z) {target}, a "
            f"<tt>=======</tt> alatt a(z) {source} változata. Hagyd meg, ami kell, töröld "
            "a jeleket, majd <b>Elfogad</b>."
        )
        self.show()
