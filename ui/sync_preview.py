# ui/sync_preview.py
# ------------------

"""
Szinkronizálás előtti áttekintő: ha a GitHubról jönne le valami (csak lefelé, vagy mindkét
irányba), a ⇅ gomb előbb ezt az ablakot mutatja. Bal oldalt a lejövők, jobb oldalt a
felmenők – funkciónként (commitonként), egyszer, akkor is, ha több ágon is rajta van.

    ┌ Szinkronizálás – mi változik? ───────────────────────────────────────┐
    │ ⇣ Lejön a GitHubról (13)        │ ⇡ Felmegy a GitHubra (2)           │
    │ ▸ Verzió 0.9.3                  │ ▸ Verzió 0.8.5                     │
    │ ▾ Git-jelzés a sorszámoknál     │ ▾ Venv: az aktiválás a build végén │
    │     zöld új, kék módosított …   │     (a leírás, ha van)             │
    │ ▸ Szalag (ribbon) eszköztár     │                                    │
    │                                  [Mégse]  [⇅ Szinkronizálás]        │
    └──────────────────────────────────────────────────────────────────────┘

Alapból csak a commit neve látszik; ha van leírása, a ▸ kibontja. Az ágak a tippben vannak.
Csak megmutat: a Szinkronizálás gomb engedi tovább a (felülírás nélküli) szinkronizálást.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui import git_ops
from ui.git_ops import CommitInfo
from ui.theme import color

Entries = list[tuple[CommitInfo, list[str]]]


class SyncPreviewDialog(QDialog):
    """Elfogadás (Szinkronizálás) → a hívó folytatja; Mégse → nem történik semmi."""

    def __init__(self, parent: QWidget | None, root: Path, down: Entries, up: Entries) -> None:
        super().__init__(parent)
        self.setWindowTitle("Szinkronizálás – mi változik?")
        self.resize(900, 520)
        bodies = git_ops.commit_bodies(root, [c.sha for c, _ in down + up])
        layout = QVBoxLayout(self)

        columns = QHBoxLayout()
        columns.setSpacing(12)
        columns.addLayout(self._column(f"⇣ Lejön a GitHubról ({len(down)})", down, bodies), 1)
        columns.addLayout(self._column(f"⇡ Felmegy a GitHubra ({len(up)})", up, bodies), 1)
        layout.addLayout(columns, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Mégse")
        cancel.clicked.connect(self.reject)
        go = QPushButton("⇅ Szinkronizálás")
        go.setDefault(True)
        go.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(go)
        layout.addLayout(buttons)

    def _column(self, title: str, entries: Entries, bodies: dict[str, str]) -> QVBoxLayout:
        column = QVBoxLayout()
        label = QLabel(title)
        font = label.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.15)
        label.setFont(font)
        label.setStyleSheet(f"color: {color('menu-header').name()};")
        column.addWidget(label)

        tree = QTreeWidget()
        tree.setHeaderHidden(True)
        tree.setWordWrap(True)
        tree.setIndentation(16)
        tree.setSelectionMode(QTreeWidget.SelectionMode.NoSelection)
        if not entries:
            empty = QTreeWidgetItem(["–"])
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            tree.addTopLevelItem(empty)
        for commit, branches in entries:
            item = QTreeWidgetItem([commit.subject])
            item.setToolTip(0, f"{commit.short} · {commit.author} · {commit.when}\nÁgak: {', '.join(branches)}")
            body = bodies.get(commit.sha, "")
            if body:  # csak ahol van leírás, ott van kibontható nyíl
                child = QTreeWidgetItem([body])
                child.setFlags(Qt.ItemFlag.ItemIsEnabled)
                item.addChild(child)
            tree.addTopLevelItem(item)
        column.addWidget(tree, 1)
        return column
