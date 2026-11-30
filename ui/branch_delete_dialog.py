# ui/branch_delete_dialog.py
# --------------------------

"""
Ágmenü → „Ág törlése…” ablak.

Felül egy leírás: a jelenlegi ág (amin állsz) nem törölhető – a git sem engedi,
előbb át kell váltani egy másikra. Vonal alatt a többi helyi ág jelölőnégyzettel
(egyszerre több is), legalul a „GitHubról is törölje” pipa (alapból kikapcsolva;
csak akkor aktív, ha a kijelöltek közül legalább egy fent is megvan).

A megerősítés (mi veszne el) a hívó dolga (ui/main_window.py: delete_branches).
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)


class DangerMenuItem(QLabel):
    """Halvány piros menüpont (pl. „Ág törlése…”) – QWidgetAction-be téve. A sima
    QAction betűszíne nem állítható egyenként, ezért saját, kattintható címke."""

    clicked = Signal()

    def __init__(self, text: str, color: QColor, left: int = 4, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        r, g, b = color.red(), color.green(), color.blue()
        # left: bal kitöltés, hogy egy vonalban legyen a többi menüponttal (stílusonként más)
        self.setStyleSheet(
            f"QLabel {{ color: rgb({r},{g},{b}); padding: 5px 28px 5px {left}px; margin: 0px 4px; "
            "border-radius: 3px; background: transparent; }"
            f"QLabel:hover {{ background-color: rgba({r},{g},{b},40); }}"
        )

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


# Ezek az áthozási út (dev → preview → main) ágai: törlésük előtt külön figyelmeztetés
IMPORTANT_BRANCHES = ("main", "master", "preview", "dev")


class BranchDeleteDialog(QDialog):
    """Eredmény: self.selected (a törlendő helyi ágak), self.delete_remote (a GitHubon
    lévő párjukat is). remote: a távoli tároló neve, vagy None, ha nem használjuk."""

    def __init__(
        self,
        parent: QWidget | None,
        branches: list[str],
        current: str | None,
        remote: str | None,
        remote_list: list[str],
    ) -> None:
        super().__init__(parent)
        self.selected: list[str] = []
        self.delete_remote = False
        self._remote = remote
        self._remote_set = set(remote_list)
        self.setWindowTitle("Ág törlése")
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)

        if current:
            note = QLabel(
                f"Jelenlegi ág: <b>{current}</b><br>"
                "Amíg ezen állsz, nem törölhető – ha ezt szeretnéd törölni, előbb válts át "
                "egy másik ágra."
            )
        else:
            note = QLabel("Most nem ágon állsz (leválasztott HEAD) – bármelyik ág törölhető.")
        note.setWordWrap(True)
        layout.addWidget(note)

        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setFrameShadow(QFrame.Shadow.Sunken)
        layout.addWidget(line)

        others = [b for b in branches if b != current]
        self._boxes: list[QCheckBox] = []
        if others:
            layout.addWidget(QLabel("Törlendő ágak:"))
            holder = QWidget()
            column = QVBoxLayout(holder)
            column.setContentsMargins(4, 0, 0, 0)
            column.setSpacing(6)
            for branch in others:
                hints = []
                if remote and branch in self._remote_set:
                    hints.append(f"a GitHubon is: {remote}/{branch}")
                if branch in IMPORTANT_BRANCHES:
                    hints.append("az áthozási út része")
                box = QCheckBox(branch + (f"   ({'; '.join(hints)})" if hints else ""))
                box.setProperty("branch", branch)
                box.toggled.connect(self._update)
                column.addWidget(box)
                self._boxes.append(box)
            column.addStretch(1)
            if len(others) > 12:  # sok ágnál görgethető lista
                scroll = QScrollArea()
                scroll.setWidgetResizable(True)
                scroll.setFrameShape(QFrame.Shape.NoFrame)
                scroll.setWidget(holder)
                scroll.setMinimumHeight(300)
                layout.addWidget(scroll, 1)
            else:
                layout.addWidget(holder)
        else:
            empty = QLabel("Nincs másik helyi ág, amit törölni lehetne.")
            empty.setEnabled(False)
            layout.addWidget(empty)

        self.remote_box = QCheckBox(
            f"A GitHubról is törölje ({remote}/…) – ez visszafordíthatatlan"
            if remote else "A GitHubról is törölje"
        )
        self.remote_box.setToolTip(
            "Csak azokat a kijelölt ágakat, amelyek fent is megvannak (git push --delete).\n"
            "Bekapcsolás nélkül a GitHubon lévő ág megmarad, a Szinkronizálás visszahozhatja."
        )
        self.remote_box.setVisible(remote is not None)
        layout.addWidget(self.remote_box)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self.ok_button = QPushButton("Törlés…")
        self.ok_button.clicked.connect(self._accept)
        cancel = QPushButton("Mégse")
        cancel.setDefault(True)
        cancel.clicked.connect(self.reject)
        bottom.addWidget(self.ok_button)
        bottom.addWidget(cancel)
        layout.addLayout(bottom)
        self._update()

    def _checked(self) -> list[str]:
        return [box.property("branch") for box in self._boxes if box.isChecked()]

    def _update(self) -> None:
        checked = self._checked()
        self.ok_button.setEnabled(bool(checked))
        on_remote = any(b in self._remote_set for b in checked)
        self.remote_box.setEnabled(on_remote)
        if not on_remote:
            self.remote_box.setChecked(False)

    def _accept(self) -> None:
        self.selected = self._checked()
        self.delete_remote = self.remote_box.isEnabled() and self.remote_box.isChecked()
        self.accept()
