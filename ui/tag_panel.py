# ui/tag_panel.py
# ---------------

"""
Tag nézet az oldalsávban, a Git alatt: verziók, kiadások megjelölése (git tag).

    ┌ Ág: dev    Legutóbbi: v0.13.2-dev      ┐
    │ [ + Új tag… ]                    [ ↻ ] │
    │ [ Szűrés…        ]  [ Minden ág ▾ ]    │
    │ v0.13.2-dev   dev    2 napja   ⇡       │   dupla klikk: megtekintés
    │ v0.13.2       main   2 napja   ✓       │   jobb klikk: összehasonlítás, új ág, törlés
    │ ────────────────────────────────────── │
    │ A kijelölt tag üzenete és commitja     │
    │ [ ⇡ Feltöltés (1) ]                    │
    └────────────────────────────────────────┘

A git-parancsok a ui/git_tags.py-ban vannak; a hálózati részt (feltöltés, törlés a GitHubról)
a Git panel végzi, így egyszerre mindig csak egy GitHub-művelet fut.
"""

from __future__ import annotations

from collections.abc import Callable
from html import escape
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QStyledItemDelegate,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui import git_ops, git_tags
from ui.commit_view import ChangesDialog, commit_content
from ui.git import run_git
from ui.git_tags import DIFFERENT, LOCAL_ONLY, REMOTE_ONLY, SYNCED, TagInfo
from ui.settings import app_settings, remote_mode
from ui.theme import color

TAG_ROLE = Qt.ItemDataRole.UserRole
BADGES_ROLE = Qt.ItemDataRole.UserRole + 10  # a commitlista tagjei (list[str])
PUSH_KEY = "git/tag_push"  # az Új tag ablak „Feltöltés” pipája – megjegyzi

STATES = {
    SYNCED: ("✓", "Fent van a GitHubon"),
    LOCAL_ONLY: ("⇡", "Csak ezen a gépen van – még nincs feltöltve"),
    REMOTE_ONLY: ("⇣", "Csak a GitHubon van – a ⇅ Szinkronizálás lehozza"),
    DIFFERENT: ("⚠", ("Ugyanilyen nevű tag a GitHubon MÁSIK commitra mutat. A program egyiket sem írja "
                      "felül – döntsd el, melyik a jó, és a másikat töröld.")),
}


class TagBadgeDelegate(QStyledItemDelegate):
    """A commitlistában a cím előtt színes jelvény a commit tagjeivel; kattintva: Tag nézet."""

    clicked = Signal(str)

    @staticmethod
    def _badges(option, names: list[str]) -> tuple[list[tuple[QRectF, str]], float]:
        """A jelvények helye, és hogy összesen mennyi helyet foglalnak a sor elején."""
        metrics = QFontMetrics(option.font)
        height = min(option.rect.height() - 2, metrics.height() + 2)
        x = option.rect.left() + 3.0
        y = option.rect.top() + (option.rect.height() - height) / 2
        result = []
        for name in names:
            width = metrics.horizontalAdvance(name) + 12
            result.append((QRectF(x, y, width, height), name))
            x += width + 4
        return result, x - option.rect.left()

    def paint(self, painter: QPainter, option, index) -> None:
        names = index.data(BADGES_ROLE)
        if not names:
            super().paint(painter, option, index)
            return
        badges, used = self._badges(option, names)
        # A sor háttere (kijelölés, rámutatás) teljes szélességben, a szöveg a jelvények után
        text_option = type(option)(option)
        text_option.rect = option.rect.adjusted(int(used), 0, 0, 0)
        style = option.widget.style() if option.widget else None
        if style is not None:
            background = type(option)(option)
            self.initStyleOption(background, index)
            background.text = ""
            style.drawControl(style.ControlElement.CE_ItemViewItem, background, painter, option.widget)
        super().paint(painter, text_option, index)
        painter.save()
        painter.setClipRect(option.rect)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for rect, name in badges:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#1E8449"))
            painter.drawRoundedRect(rect, 4, 4)
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, name)
        painter.restore()

    def editorEvent(self, event, model, option, index) -> bool:
        names = index.data(BADGES_ROLE)
        if names and event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            for rect, name in self._badges(option, names)[0]:
                if rect.contains(QPointF(event.position())):
                    self.clicked.emit(name)
                    return True
        return super().editorEvent(event, model, option, index)


class NewTagDialog(QDialog):
    """Új annotált tag: név (az ágból és a verziószámból ajánlva) + üzenet."""

    def __init__(self, parent: QWidget | None, root: Path, sha: str, branch: str | None, can_push: bool) -> None:
        super().__init__(parent)
        self._root = root
        self.setWindowTitle("Új tag")
        self.setMinimumWidth(460)
        info = git_ops.commit_info(root, sha)
        layout = QVBoxLayout(self)

        target = QLabel(f"<b>Ág:</b> {escape(branch or 'leválasztott HEAD')}<br><b>Commit:</b> "
                        f"{escape(sha[:7])} – {escape(info.title if info else '')}")
        target.setWordWrap(True)
        layout.addWidget(target)

        layout.addWidget(QLabel("Név:"))
        self.name_edit = QLineEdit(git_tags.suggest_name(root, sha, branch))
        self.name_edit.setPlaceholderText("pl. v1.0.0")
        layout.addWidget(self.name_edit)
        self.problem = QLabel()
        self.problem.setWordWrap(True)
        self.problem.setStyleSheet(f"color: {color('diag-error').name()};")
        layout.addWidget(self.problem)

        layout.addWidget(QLabel("Üzenet – mi van ebben a verzióban:"))
        self.message_edit = QPlainTextEdit(info.title if info else "")
        self.message_edit.setTabChangesFocus(True)
        self.message_edit.setMinimumHeight(90)
        layout.addWidget(self.message_edit)

        if git_ops.changes(root):
            note = QLabel("A még nem commitolt változások nem lesznek benne – a tag a fenti commitot jelöli.")
            note.setObjectName("settingsDescriptionLabel")
            note.setWordWrap(True)
            layout.addWidget(note)

        self.push_box = QCheckBox("Feltöltés a GitHubra is")
        self.push_box.setChecked(can_push and app_settings().value(PUSH_KEY, False, type=bool))
        self.push_box.setVisible(can_push)
        layout.addWidget(self.push_box)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_button.setText("Tag létrehozása")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.name_edit.textChanged.connect(self._validate)
        self.message_edit.textChanged.connect(self._validate)
        self._can_push = can_push
        self._validate()
        self.name_edit.setFocus()

    @property
    def name(self) -> str:
        return self.name_edit.text().strip()

    @property
    def message(self) -> str:
        return self.message_edit.toPlainText().strip()

    @property
    def push(self) -> bool:
        return self._can_push and self.push_box.isChecked()

    def _validate(self) -> None:
        problem = git_tags.name_problem(self._root, self.name)
        if not problem and not self.message:
            problem = "Írj üzenetet is – ebből látszik később, mi volt ez a verzió."
        self.problem.setText(problem)
        self.problem.setVisible(bool(problem))
        self.ok_button.setEnabled(not problem)

    def accept(self) -> None:
        if self._can_push:
            app_settings().setValue(PUSH_KEY, self.push_box.isChecked())
        super().accept()


class TagPanel(QWidget):
    def __init__(self, git_panel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("tagPanel")
        self.git_panel = git_panel
        self.root: Path | None = None
        self.branch: str | None = None
        self.flash: Callable[[str], None] = lambda _msg: None
        self._tags: list[TagInfo] = []
        self._stale = True

        self.head_label = QLabel()
        self.head_label.setObjectName("gitBranchPath")
        self.head_label.setWordWrap(True)

        self.new_button = QPushButton("+ Új tag…")
        self.new_button.setObjectName("gitCommitButton")
        self.new_button.setToolTip("A jelenlegi ág utolsó commitjának megjelölése (git tag -a). Régebbi commithoz: "
                                   "Git nézet → Commitok → jobb klikk → Tag ide…")
        self.new_button.clicked.connect(lambda: self.new_tag())
        refresh = QToolButton()
        refresh.setText("↻")
        refresh.setToolTip("Frissítés")
        refresh.setAutoRaise(True)
        refresh.clicked.connect(self.refresh)
        top = QHBoxLayout()
        top.addWidget(self.new_button, 1)
        top.addWidget(refresh)

        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("Szűrés (név, üzenet)…")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.textChanged.connect(self._fill)
        self.branch_box = QComboBox()
        self.branch_box.setToolTip("Csak ennek az ágnak a tagjei")
        self.branch_box.addItem("Minden ág", None)
        self.branch_box.currentIndexChanged.connect(self._fill)
        filters = QHBoxLayout()
        filters.addWidget(self.filter_edit, 1)
        filters.addWidget(self.branch_box)

        self.list = QTreeWidget()
        self.list.setObjectName("gitTags")
        self.list.setHeaderHidden(True)
        self.list.setRootIsDecorated(False)
        self.list.setColumnCount(4)
        self.list.setMinimumWidth(320)  # a „v0.13.2-preview” is kiférjen (az oldalsáv ehhez szélesedik)
        header = self.list.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2, 3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.list.itemDoubleClicked.connect(lambda item, _c: self._show(item.data(0, TAG_ROLE)))
        self.list.currentItemChanged.connect(lambda *_a: self._show_details())
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)

        self.details = QPlainTextEdit()
        self.details.setObjectName("gitCommitMessage")
        self.details.setReadOnly(True)
        self.details.setPlaceholderText("Válassz egy taget – itt látszik az üzenete és a commitja.")
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.list)
        splitter.addWidget(self.details)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        splitter.setCollapsible(0, False)

        self.push_button = QPushButton()
        self.push_button.setObjectName("gitRemoteButton")
        self.push_button.clicked.connect(self._push_all)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)
        layout.addWidget(self.head_label)
        layout.addLayout(top)
        layout.addLayout(filters)
        layout.addWidget(splitter, 1)
        layout.addWidget(self.push_button)

    # ---------------------------------------------------------- állapot

    def set_root(self, root: Path | None, branch: str | None = None) -> None:
        self.root = root
        self.mark_stale(branch)

    def mark_stale(self, branch: str | None = None) -> None:
        self.branch = branch
        self.refresh_later()

    def refresh_later(self) -> None:
        """Ha látszik, most frissül; különben a nézet megnyitásakor."""
        self._stale = True
        if self.isVisible():
            self.refresh()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._stale:
            self.refresh()

    def refresh(self) -> None:
        self._stale = False
        root = self.root
        self._tags = git_tags.tags(root) if root is not None else []
        self.new_button.setEnabled(root is not None and run_git(root, "rev-parse", "--verify", "--quiet", "HEAD")[0])

        chosen = self.branch_box.currentData()
        self.branch_box.blockSignals(True)
        self.branch_box.clear()
        self.branch_box.addItem("Minden ág", None)
        for name in dict.fromkeys(t.branch for t in self._tags if t.branch):
            self.branch_box.addItem(name, name)
        self.branch_box.setCurrentIndex(max(0, self.branch_box.findData(chosen)))
        self.branch_box.blockSignals(False)

        if root is None:
            self.head_label.setText("Ez a projekt nem git repó.")
        else:
            latest = next((t.name for t in self._tags if t.branch == self.branch), "nincs")
            self.head_label.setText(f"Ág: <b>{escape(self.branch or 'leválasztott HEAD')}</b> &nbsp; "
                                    f"Legutóbbi: <b>{escape(latest)}</b>")
        self._fill()
        self._update_push_button()

    def _can_push(self) -> bool:
        return self.root is not None and remote_mode() == "on" and git_ops.remote_name(self.root) is not None

    def _update_push_button(self) -> None:
        waiting = [t.name for t in self._tags if t.state == LOCAL_ONLY]
        self.push_button.setVisible(self._can_push())
        self.push_button.setText(f"⇡ Feltöltés – git push ({len(waiting)})" if waiting else "Minden tag fent van ✓"
                                 if self._tags else "⇡ Feltöltés – git push")
        self.push_button.setEnabled(bool(waiting) and not self.git_panel.busy)
        self.push_button.setToolTip(
            "Csak a tagek feltöltése (git push). A ⇅ Szinkronizálás is felviszi őket."
            + ("\n\n" + "\n".join(waiting[:20]) if waiting else "")
        )

    def _fill(self, *_args) -> None:
        current = self._current()
        needle = self.filter_edit.text().strip().lower()
        branch = self.branch_box.currentData()
        has_remote = self.root is not None and git_ops.remote_name(self.root) is not None
        self.list.clear()
        for tag in self._tags:
            if branch is not None and tag.branch != branch:
                continue
            if needle and needle not in f"{tag.name}\n{tag.message}".lower():
                continue
            mark, tip = STATES[tag.state] if has_remote else ("", "")
            item = QTreeWidgetItem([tag.name, tag.branch, tag.when, mark])
            item.setData(0, TAG_ROLE, tag)
            for column in range(3):
                item.setToolTip(column, f"{tag.name}\n\n{tag.message or 'Egyszerű tag, saját üzenet nélkül'}")
            item.setToolTip(3, tip)
            if tag.branch == self.branch:
                font = item.font(0)
                font.setBold(True)
                item.setFont(0, font)
            if tag.state == REMOTE_ONLY:
                item.setForeground(0, color("placeholder"))
            elif tag.state == DIFFERENT:
                item.setForeground(3, color("diag-error"))
            self.list.addTopLevelItem(item)
            if current is not None and tag.name == current.name:
                self.list.setCurrentItem(item)
        self._show_details()

    def _current(self) -> TagInfo | None:
        item = self.list.currentItem()
        return item.data(0, TAG_ROLE) if item is not None else None

    def _show_details(self) -> None:
        tag = self._current()
        if tag is None or self.root is None:
            self.details.clear()
            return
        info = git_ops.commit_info(self.root, tag.commit)
        lines = [tag.name, "", tag.message or "(egyszerű tag, saját üzenet nélkül)", "",
                 f"Commit: {tag.commit[:7]} – {info.title if info else ''}"]
        if tag.state == DIFFERENT and self._can_push():
            lines += ["", f"⚠ {STATES[DIFFERENT][1]}"]
        self.details.setPlainText("\n".join(lines))

    def show_tag(self, name: str) -> None:
        """Ugrás egy tagre (a Git panel jelvényéről): a szűrők törlődnek, hogy látszódjon."""
        self.filter_edit.clear()
        self.branch_box.setCurrentIndex(0)
        self.refresh()
        for item in self.list.findItems(name, Qt.MatchFlag.MatchExactly, 0):
            self.list.setCurrentItem(item)
            self.list.scrollToItem(item)
        self.list.setFocus()

    # ---------------------------------------------------------- műveletek

    def _changed(self) -> None:
        """Helyi tag-változás után: ez a nézet és a Git panel jelvényei is frissüljenek."""
        self.refresh()
        self.git_panel.mark_stale(self.git_panel.branch)

    def new_tag(self, sha: str | None = None) -> None:
        if self.root is None:
            return
        ok, sha = run_git(self.root, "rev-parse", "--verify", f"{sha or 'HEAD'}^{{commit}}")
        if not ok:
            self.flash("Még nincs commit, amit meg lehetne jelölni")
            return
        dialog = NewTagDialog(self, self.root, sha, self.branch, self._can_push())
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        name = dialog.name
        ok, out = git_tags.create(self.root, name, sha, dialog.message)
        if not ok:
            QMessageBox.warning(self, "Új tag", out or "A tag nem jött létre.")
            return
        self.flash(f"Új tag: {name}")
        self._changed()
        if dialog.push:
            self.git_panel.push_tags([name])

    def _push_all(self) -> None:
        self._push([t.name for t in self._tags if t.state == LOCAL_ONLY])

    def _push(self, names: list[str]) -> None:
        if not names or self.root is None:
            return
        shown = "\n".join(names[:15]) + (f"\n… és még {len(names) - 15}" if len(names) > 15 else "")
        reply = QMessageBox.question(self, "Tagek feltöltése", f"Felkerül a GitHubra:\n\n{shown}")
        if reply == QMessageBox.StandardButton.Yes:
            self.git_panel.push_tags(names)

    def _show(self, tag: TagInfo) -> None:
        ChangesDialog(self, f"{tag.name} – commit {tag.commit[:7]}", **commit_content(self.root, tag.commit)).exec()

    def _compare(self, old: TagInfo, new: TagInfo) -> None:
        """Mi változott két verzió között: a commitok listája és a fájlok különbsége."""
        root = self.root
        commits = git_ops.commits_between(root, old.commit, new.commit)
        _ok, stat = run_git(root, "diff", "--stat", "-M", old.commit, new.commit)
        lines = [f"{old.name} → {new.name}", "", f"Commitok ({len(commits)}):"]
        lines += [f"  {c.short}  {c.title}" for c in commits] or ["  –"]
        lines += ["", "Változott fájlok:", stat or "  –"]
        ChangesDialog(
            self, f"{old.name} → {new.name}",
            summary="\n".join(lines),
            files=git_ops.changed_files(root, old.commit, new.commit),
            load=lambda f: (git_ops.file_at(root, old.commit, f.old_path), git_ops.file_at(root, new.commit, f.path)),
            old_label=old.name, new_label=new.name,
        ).exec()

    def _menu(self, pos) -> None:
        item = self.list.itemAt(pos)
        if item is None:
            return
        tag: TagInfo = item.data(0, TAG_ROLE)
        menu = QMenu(self)
        menu.addAction("Megtekintés (a commit változásai)").triggered.connect(lambda: self._show(tag))
        older = git_tags.previous(tag, self._tags)
        compare = menu.addAction(f"Összehasonlítás az előzővel: {older.name}" if older
                                 else "Összehasonlítás az előzővel (nincs korábbi)")
        compare.setEnabled(older is not None)
        compare.triggered.connect(lambda: self._compare(older, tag))
        menu.addSeparator()
        menu.addAction("Új ág innen…").triggered.connect(lambda: self.git_panel._branch_here(tag.commit))
        if self._can_push():
            if tag.state == LOCAL_ONLY:
                push = menu.addAction("⇡ Feltöltés a GitHubra – git push…")
                push.setEnabled(not self.git_panel.busy)
                push.triggered.connect(lambda: self._push([tag.name]))
            elif tag.state == REMOTE_ONLY:
                menu.addAction("⇣ Lehozás erre a gépre").triggered.connect(lambda: self._bring(tag))
        menu.addSeparator()
        menu.addAction("Törlés…").triggered.connect(lambda: self._delete(tag))
        menu.exec(self.list.viewport().mapToGlobal(pos))

    def _bring(self, tag: TagInfo) -> None:
        ok, out = git_tags.add_from_remote(self.root, tag.name)
        if not ok:
            QMessageBox.warning(self, "Tag lehozása", out)
            return
        self.flash(f"Lehozva: {tag.name}")
        self._changed()

    def _delete(self, tag: TagInfo) -> None:
        """Törlés helyben; a GitHubról csak külön pipára (a csak fent lévőnél nincs más)."""
        here, there = tag.state != REMOTE_ONLY, tag.state != LOCAL_ONLY and self._can_push()
        if not here and not there:
            self.flash("A GitHub használata ki van kapcsolva (Beállítások → Git)")
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Tag törlése")
        box.setText(f"Törlöd ezt a taget: {tag.name}?" if here else f"Törlöd a GitHubról ezt a taget: {tag.name}?")
        box.setInformativeText(
            f"Csak a jelölés tűnik el (az üzenetével együtt), a(z) {tag.commit[:7]} commit megmarad."
        )
        # Szülővel: különben a Python törli, amíg az üzenetablak még hivatkozik rá (összeomlás)
        remote_box = QCheckBox("A GitHubról is törölje", box)
        remote_box.hide()
        if here and there:
            remote_box.setToolTip("Nélküle a tag fent marad, és a következő ⇅ Szinkronizálás visszahozza.")
            box.setCheckBox(remote_box)
            remote_box.show()
        yes = box.addButton("Törlés", QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton("Mégse", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.exec()
        if box.clickedButton() is not yes:
            return
        from_remote = there and (not here or remote_box.isChecked())
        if from_remote and self.git_panel.busy:
            self.flash("Már fut egy GitHub-művelet – próbáld újra, ha befejeződött")
            return
        if here:
            ok, out = git_tags.delete_local(self.root, tag.name)
            if not ok:
                QMessageBox.warning(self, "Tag törlése", out)
                return
            self.flash(f"Törölve: {tag.name}")
            self._changed()
        if from_remote:
            self.git_panel.delete_remote_tag(tag.name)
