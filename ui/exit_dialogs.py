# ui/exit_dialogs.py
# ------------------

"""
Kilépéskor (ablak bezárása / Fájl → Kilépés) feljövő két kérdés.

1. UnsavedOnExitDialog – egy ablakban az összes nem mentett fül listája:
   Mentés / Elvetés / Mégse (korábban fülenként külön kérdezett).
2. UploadOnExitDialog – csak mentés után, és csak ha a projekt git-tárolójának van
   távoli párja (GitHub): a most mentett fájlok egy commitba kerüljenek, és fel is
   töltse (git push)? Commit címe megadható; „Csak mentés” = a fájlok mentve,
   commit és feltöltés nélkül.

A tényleges mentés, commit és feltöltés a hívó dolga (ui/main_window.py: closeEvent).
"""

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QVBoxLayout,
)

SAVE, DISCARD, CANCEL = "save", "discard", "cancel"


def _file_list(names: list[str]) -> QListWidget:
    view = QListWidget()
    view.addItems(names)
    view.setMaximumHeight(min(200, 24 * len(names) + 8))
    view.setSelectionMode(QListWidget.SelectionMode.NoSelection)
    return view


class UnsavedOnExitDialog(QDialog):
    """Eredmény: self.choice – SAVE, DISCARD vagy CANCEL."""

    def __init__(self, parent, names: list[str]):
        super().__init__(parent)
        self.choice = CANCEL
        self.setWindowTitle("Nem mentett változások")
        layout = QVBoxLayout(self)
        count = len(names)
        layout.addWidget(QLabel(
            f"<b>{count} fájlban van nem mentett változás.</b><br>Mented őket kilépés előtt?"
            if count > 1 else "<b>Ebben a fájlban van nem mentett változás.</b><br>"
            "Mented kilépés előtt?"
        ))
        layout.addWidget(_file_list(names))
        buttons = QDialogButtonBox()
        save = buttons.addButton("Mentés", QDialogButtonBox.ButtonRole.AcceptRole)
        discard = buttons.addButton("Elvetés", QDialogButtonBox.ButtonRole.DestructiveRole)
        buttons.addButton("Mégse", QDialogButtonBox.ButtonRole.RejectRole)
        save.setDefault(True)
        save.clicked.connect(lambda: self._done(SAVE))
        discard.clicked.connect(lambda: self._done(DISCARD))
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _done(self, choice: str) -> None:
        self.choice = choice
        self.accept()


class UploadOnExitDialog(QDialog):
    """Eredmény: exec() == Accepted → feltöltés; self.title() a commit címe."""

    def __init__(self, parent, branch: str, target: str, paths: list[str], other_changes: int):
        super().__init__(parent)
        self.setWindowTitle("Feltöltés a GitHubra?")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "<b>A fájlok mentve.</b> Fel is töltsem őket a GitHubra?<br>"
            f"Egy commitba kerülnek a(z) <b>{branch}</b> ágon, utána <code>git push</code> "
            f"ide: {target}"
        ))
        layout.addWidget(_file_list(paths))
        if other_changes:
            note = QLabel(
                f"A többi {other_changes} nem commitolt változás kimarad – az a Git panelen "
                "commitolható később."
            )
            note.setWordWrap(True)
            layout.addWidget(note)
        layout.addWidget(QLabel("Commit címe:"))
        self.title_edit = QLineEdit()
        default = ("Módosítás: " + ", ".join(p.rsplit("/", 1)[-1] for p in paths))
        self.title_edit.setText(default if len(default) <= 72 else f"Módosítás: {len(paths)} fájl")
        self.title_edit.selectAll()
        layout.addWidget(self.title_edit)
        buttons = QDialogButtonBox()
        self._upload = buttons.addButton("⇡ Commit és feltöltés", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("Csak mentés", QDialogButtonBox.ButtonRole.RejectRole)
        self._upload.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.title_edit.textChanged.connect(lambda t: self._upload.setEnabled(bool(t.strip())))
        layout.addWidget(buttons)

    def title(self) -> str:
        return self.title_edit.text().strip()
