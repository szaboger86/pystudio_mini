# ui/merge_dialog.py
# ------------------

"""
Kiválogatás ablak (git cherry-pick) – jelölőnégyzetes commitlista. Az „Összes áthozása”
(git merge) a Git panel menüjéből közvetlenül, ablak nélkül fut.

    −  ☑ 81cba08 – Törölt fájl füle nyitva marad                  2 órája
            Ágváltás után a másik ágon nem létező fájl füle …       (tartalom: + / −)
    +  ☑ 37b088a – Ágváltás kérdőablak                             3 órája

A kijelöltek másolata jön át (git cherry-pick), a legrégebbitől kezdve.

A commit üzenete a gitben: első sor = cím, (üres sor után) a többi = tartalom.
A rövid azonosító (pl. 81cba08) a teljes, 40 karakteres SHA első 7 karaktere.
"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QFontMetrics, QPalette
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui.git_ops import IncomingCommit

SHA_ROLE = Qt.ItemDataRole.UserRole


class MergeDialog(QDialog):
    """Eredmény: self.selected (SHA-k, a legrégebbi előbb – ebben a sorrendben kell
    átvinni őket); Mégse esetén üres."""

    def __init__(
        self,
        parent: QWidget | None,
        source: str,
        target: str,
        commits: list[IncomingCommit],
        own_files: list[str],
        sending: bool = False,  # Átvitel: innen másik ágba, ágváltás nélkül
    ) -> None:
        super().__init__(parent)
        self.selected: list[str] = []
        self._commits = commits
        self.setWindowTitle(f"Kiválogatás egyesével (git cherry-pick): {source} → {target}")
        self.resize(820, 560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(10)

        head = QLabel(
            f"A(z) <b>{source}</b> ág {len(commits)} új commitjából válogathatsz; a kipipáltak "
            f"{'kerülnek' if sending else 'jönnek'} át ide: <b>{target}</b>."
            + (" Ágváltás nincs, a munkamappa nem változik." if sending else "")
        )
        head.setWordWrap(True)
        layout.addWidget(head)

        info = QLabel(
            "<b>Kiválogatás (git cherry-pick)</b>: a kijelölt commitok másolata "
            f"{'kerül' if sending else 'jön'} át, "
            "ugyanazzal a címmel és tartalommal, de új azonosítóval. VSCode: <i>Cherry Pick</i>. "
            f"Az összes egyszerre: a Git panel menüjében <i>{'Összes' if sending else 'Összes áthozása'} (git merge)</i>."
            + (f"<br>A(z) {', '.join(own_files)} a(z) {target} ág saját változata "
               "marad." if own_files else "")
        )
        info.setWordWrap(True)
        info.setObjectName("settingsDescriptionLabel")
        layout.addWidget(info)

        self.tree = QTreeWidget()
        self.tree.setObjectName("mergeCommitList")
        # Oszlopok: [+/−] | [☑ 81cba08 – Cím] | [Mikor]; a + a tartalmat nyitja le
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["", "Commit (azonosító – cím)", "Mikor"])
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(0, 26)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setRootIsDecorated(False)
        self.tree.setIndentation(0)
        self.tree.setUniformRowHeights(False)
        self.tree.setAllColumnsShowFocus(True)
        dim = QBrush(self.palette().color(QPalette.ColorRole.PlaceholderText))

        for commit in commits:
            title = f"{commit.short} – {commit.subject}"
            item = QTreeWidgetItem(["", title, commit.when])
            item.setData(1, SHA_ROLE, commit.sha)
            item.setToolTip(1, f"{commit.sha}\n\n{commit.subject}" + (f"\n\n{commit.body}" if commit.body else ""))
            item.setTextAlignment(0, Qt.AlignmentFlag.AlignCenter)
            if commit.is_merge:
                # Összefésülő commit: kiválogatni nem lehet, csak a teljes áthozással jön
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
                item.setText(1, f"{title}   (összefésülő – csak git merge-dzsel)")
                item.setForeground(1, dim)
            else:
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(1, Qt.CheckState.Unchecked)
            self.tree.addTopLevelItem(item)
            if commit.body:
                item.setText(0, "+")
                item.setToolTip(0, "A commit tartalmának megjelenítése")
                body = QTreeWidgetItem(["", commit.body, ""])
                body.setFlags(Qt.ItemFlag.ItemIsEnabled)
                body.setForeground(1, dim)
                item.addChild(body)  # alapból összecsukva: csak a cím látszik
        self.tree.itemClicked.connect(self._toggle_clicked)
        self.tree.itemExpanded.connect(lambda it: self._set_sign(it, True))
        self.tree.itemCollapsed.connect(lambda it: self._set_sign(it, False))
        self.tree.itemChanged.connect(lambda *_: self._update_buttons())
        layout.addWidget(self.tree, 1)

        bottom = QHBoxLayout()
        all_btn = QPushButton("Mind")
        all_btn.setAutoDefault(False)
        all_btn.clicked.connect(lambda: self._check_all(Qt.CheckState.Checked))
        none_btn = QPushButton("Egyik sem")
        none_btn.setAutoDefault(False)
        none_btn.clicked.connect(lambda: self._check_all(Qt.CheckState.Unchecked))
        bottom.addWidget(all_btn)
        bottom.addWidget(none_btn)
        bottom.addStretch(1)
        self.go_button = QPushButton()
        self.go_button.setDefault(True)
        self.go_button.clicked.connect(self._accept)
        cancel = QPushButton("Mégse")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        bottom.addWidget(self.go_button)
        bottom.addWidget(cancel)
        layout.addLayout(bottom)
        self._update_buttons()

    # -------------------------------------------------------------- belső

    def _toggle_clicked(self, item: QTreeWidgetItem, column: int) -> None:
        """A + / − oszlopra kattintva nyílik / csukódik a tartalom."""
        if column == 0 and item.childCount():
            item.setExpanded(not item.isExpanded())

    def _set_sign(self, item: QTreeWidgetItem, expanded: bool) -> None:
        if item.childCount():
            item.setText(0, "−" if expanded else "+")
            item.setToolTip(0, "A tartalom elrejtése" if expanded else "A commit tartalmának megjelenítése")

    def _pickable(self) -> list[QTreeWidgetItem]:
        return [
            self.tree.topLevelItem(i)
            for i in range(self.tree.topLevelItemCount())
            if self.tree.topLevelItem(i).flags() & Qt.ItemFlag.ItemIsUserCheckable
        ]

    def _checked(self) -> list[QTreeWidgetItem]:
        return [i for i in self._pickable() if i.checkState(1) == Qt.CheckState.Checked]

    def _check_all(self, state: Qt.CheckState) -> None:
        for item in self._pickable():
            item.setCheckState(1, state)

    def _update_buttons(self) -> None:
        checked = len(self._checked())
        self.go_button.setText(f"Kiválogatás ({checked}) – cherry-pick" if checked else "Nincs kijelölve")
        self.go_button.setEnabled(checked > 0)
        # A téma félkövér gombfeliratát a Qt nem számolja bele a méretbe – ne vágódjon le
        bold = self.go_button.font()
        bold.setBold(True)
        self.go_button.setMinimumWidth(QFontMetrics(bold).horizontalAdvance(self.go_button.text()) + 64)

    def _accept(self) -> None:
        # A lista a legújabbal kezdődik – átvinni a legrégebbitől kell
        self.selected = [item.data(1, SHA_ROLE) for item in reversed(self._checked())]
        self.accept()
