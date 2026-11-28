"""Egy helyi ág és a GitHubon lévő párja közti eltérések, commitonként.

Az ágmenü jobb oszlopában az eltérő sorok melletti ⓘ gomb nyitja (ui/branch_grid.py).

    ┌ Eltérések: dev ↔ origin/dev ───────────────────────────────────────────┐
    │ Csak itt – nincs feltöltve (2)  │ [Összesítés] [Összehasonlítás]       │
    │ ▸ 78429b1 Verzió 0.3.0          │  M app_version.py │ Előtte │ Utána   │
    │   b9b3ce4 Ágmenü két oszlopban  │                   │ 0.2.2  │ 0.3.0   │
    │ Csak fent – nincs letöltve (0)  │                   │        │         │
    │   –                             │                   │        │         │
    └─────────────────────────────────┴──────────────────────────────────────┘

Csak azok a commitok látszanak, amelyekben a két ág eltér – mindegyik a saját
"előtte → utána" állapotával, ugyanúgy, mint a Git panel commit-nézetében
(piros: kikerült, zöld: bekerült). Csak olvas, git-állapotot nem módosít.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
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

from ui import git_ops
from ui.commit_view import ChangesView, commit_content, fit_to_window
from ui.theme import color

SHA_ROLE = Qt.ItemDataRole.UserRole


class BranchCompareDialog(QDialog):
    """Helyi ág ↔ távoli ág: bal oldalt az eltérő commitok, jobb oldalt a kiválasztott commit."""

    def __init__(
        self, parent: QWidget | None, root: Path, branch: str, remote: str
    ) -> None:
        super().__init__(parent)
        remote_ref = f"{remote}/{branch}"
        self._root = root
        self.setWindowTitle(f"Eltérések: {branch} ↔ {remote_ref}")
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        fit_to_window(self, parent)

        only_here = git_ops.commits_between(root, remote_ref, branch)
        only_there = git_ops.commits_between(root, branch, remote_ref)

        layout = QVBoxLayout(self)
        hint = QLabel(
            f"Csak azok a commitok, amelyekben a helyi <b>{branch}</b> és a GitHubon lévő "
            f"<b>{remote_ref}</b> eltér (a legutóbbi letöltés szerint). Mindegyik a saját "
            "előtte → utána állapotával látszik. "
            "Feltöltés / frissítés: Git panel."
        )
        hint.setWordWrap(True)
        hint.setObjectName("settingsDescriptionLabel")
        layout.addWidget(hint)

        split = QSplitter(Qt.Orientation.Horizontal)
        self.commit_list = QListWidget()
        self._add_group(f"Csak itt – nincs feltöltve ({len(only_here)})", only_here)
        self._add_group(f"Csak fent – nincs letöltve ({len(only_there)})", only_there)
        self.commit_list.currentItemChanged.connect(self._show_commit)
        split.addWidget(self.commit_list)

        self.view = ChangesView()
        split.addWidget(self.view)
        split.setStretchFactor(1, 1)
        split.setSizes([440, 1000])
        layout.addWidget(split, 1)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        close = QPushButton("Bezárás")
        close.clicked.connect(self.reject)
        bottom.addWidget(close)
        layout.addLayout(bottom)

        first = next(
            (
                self.commit_list.item(i)
                for i in range(self.commit_list.count())
                if self.commit_list.item(i).data(SHA_ROLE)
            ),
            None,
        )
        if first is not None:
            self.commit_list.setCurrentItem(first)
        else:
            self.view.show_message(
                f"A(z) {branch} és a(z) {remote_ref} egyezik – nincs eltérés."
            )

    def _add_group(self, title: str, commits: list[git_ops.CommitInfo]) -> None:
        header = QListWidgetItem(title)
        font = QFont(self.commit_list.font())
        font.setBold(True)
        header.setFont(font)
        header.setForeground(color("menu-header"))
        header.setFlags(Qt.ItemFlag.NoItemFlags)  # csoportcím: nem jelölhető ki
        self.commit_list.addItem(header)
        if not commits:
            empty = QListWidgetItem("    –")
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.commit_list.addItem(empty)
            return
        for commit in commits:
            item = QListWidgetItem(f"    {commit.short}  {commit.subject}")
            item.setData(SHA_ROLE, commit.sha)
            item.setToolTip(
                f"{commit.sha}\n{commit.subject}\n{commit.author} · {commit.when}"
            )
            self.commit_list.addItem(item)

    def _show_commit(self, item: QListWidgetItem | None, _previous=None) -> None:
        sha = item.data(SHA_ROLE) if item is not None else None
        if sha:
            self.view.set_content(**commit_content(self._root, sha))
