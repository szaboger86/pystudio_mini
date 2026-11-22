# ui/branch_switch_dialog.py
# --------------------------

"""
Ágváltás – „Mi legyen a nem commitolt változásokkal?” kérdés, és az
„Új ág innen…” ablak (név + kiinduló ág).

Saját ablak a QMessageBox helyett: ott a hosszú, tanító gombfeliratok
(„Félretétel és váltás (Stash & Checkout)”) egy sorba zsúfolódva levágódtak.
Itt minden lehetőség egy külön sor: balra a gomb, mellette a magyarázat.
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QStyle,
    QVBoxLayout,
    QWidget,
)


class BranchSwitchDialog(QDialog):
    """options: (kulcs, gombfelirat, magyarázat) sorok. A választás: self.choice
    (None = Mégse / bezárás)."""

    def __init__(
        self,
        parent: QWidget | None,
        text: str,
        options: list[tuple[str, str, str]],
        default_key: str,
        details: str = "",
    ) -> None:
        super().__init__(parent)
        self.choice: str | None = None
        self.setWindowTitle("Nem commitolt változások")
        self.setMinimumWidth(760)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(14)

        # Fejléc: kérdőjel ikon + a kérdés
        header = QHBoxLayout()
        header.setSpacing(14)
        icon = QLabel()
        icon.setPixmap(self.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxQuestion).pixmap(40, 40))
        icon.setAlignment(Qt.AlignmentFlag.AlignTop)
        header.addWidget(icon)
        question = QLabel(text)
        question.setWordWrap(True)
        header.addWidget(question, 1)
        layout.addLayout(header)

        # Lehetőségek: gomb | magyarázat
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(1, 1)
        for row, (key, label, description) in enumerate(options):
            button = QPushButton(label.replace("&", "&&"))  # & = gyorsbillentyű-jel a Qt-ban
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.setAutoDefault(False)
            if key == default_key:
                button.setDefault(True)
                button.setFocus()
            button.clicked.connect(lambda _c=False, k=key: self._choose(k))
            grid.addWidget(button, row, 0, Qt.AlignmentFlag.AlignTop)
            hint = QLabel(description)
            hint.setWordWrap(True)
            hint.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
            grid.addWidget(hint, row, 1)
        layout.addLayout(grid)

        # Ütközésnél: a git saját üzenete (melyik fájlok ütköznek)
        if details:
            layout.addWidget(QLabel("A git üzenete (ezek a fájlok ütköznének):"))
            box = QPlainTextEdit(details)
            box.setReadOnly(True)
            box.setMaximumHeight(110)
            layout.addWidget(box)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        cancel = QPushButton("Mégse")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        bottom.addWidget(cancel)
        layout.addLayout(bottom)

    def _choose(self, key: str) -> None:
        self.choice = key
        self.accept()


class NewBranchDialog(QDialog):
    """Új ág innen… (VSCode: Create Branch From…): név + kiinduló helyi ág.
    Eredmény: self.name, self.base."""

    def __init__(self, parent: QWidget | None, branches: list[str], current: str | None) -> None:
        super().__init__(parent)
        self.name = ""
        self.base = current or (branches[0] if branches else "")
        self.setWindowTitle("Új ág innen")
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)
        intro = QLabel(
            "Az új ág a kiválasztott ág legutóbbi commitjából indul, annak teljes "
            "előzményével, és rögtön át is váltasz rá. A nem commitolt változásaid "
            "jönnek veled (ha nem ütköznek)."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.addWidget(QLabel("Kiinduló ág:"), 0, 0)
        self.base_combo = QComboBox()
        for branch in branches:
            self.base_combo.addItem(f"{branch}   (jelenlegi)" if branch == current else branch, branch)
        self.base_combo.setCurrentIndex(max(0, self.base_combo.findData(self.base)))
        grid.addWidget(self.base_combo, 0, 1)
        grid.addWidget(QLabel("Az új ág neve:"), 1, 0)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("pl. javitas/ablakcim")
        grid.addWidget(self.name_edit, 1, 1)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self.ok_button = QPushButton("Létrehozás és váltás")
        self.ok_button.setDefault(True)
        self.ok_button.setEnabled(False)
        self.ok_button.clicked.connect(self._accept)
        cancel = QPushButton("Mégse")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        bottom.addWidget(self.ok_button)
        bottom.addWidget(cancel)
        layout.addLayout(bottom)

        self.name_edit.textChanged.connect(lambda text: self.ok_button.setEnabled(bool(text.strip())))
        self.name_edit.setFocus()

    def _accept(self) -> None:
        self.name = self.name_edit.text().strip()
        self.base = self.base_combo.currentData()
        self.accept()
