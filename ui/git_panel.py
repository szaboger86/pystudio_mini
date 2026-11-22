# ui/git_panel.py
# ---------------

"""
Git panel az oldalsávban (a Mappanézet mellett) – csak helyi műveletek.

    ┌ Commit üzenete…                       ┐
    │ [ Commit ]  [ Pillanatkép ]  [ ↻ ]     │
    │ Változások (3)                         │   pipálható, dupla klikk: különbség
    │ Ágak útja:  dev →(2)→ preview →(1)→ main
    │ [ ⇣ Áthozás: dev → preview (2) ▾ ]     │   git merge (távoli tárolónál: pull)
    │ Commitok – dev                         │   jobb klikk: megtekintés, fájl vissza,
    └────────────────────────────────────────┘   visszavonás, új ág innen, visszaállás

A főablak a visszahívásokon keresztül kapcsolódik (mentés előtte, fülek újratöltése
utána, fájl megnyitása, állapotüzenet).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import (
    QFont,
    QKeySequence,
    QShortcut,
    QSyntaxHighlighter,
    QTextCharFormat,
)
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui import git_ops
from ui.git import is_valid_branch_name, local_branches
from ui.theme import color

PATH_ROLE = Qt.ItemDataRole.UserRole
SHA_ROLE = Qt.ItemDataRole.UserRole + 1


class DiffHighlighter(QSyntaxHighlighter):
    """Egyszerű diff-színezés: + zöld, - piros, @@ kék, fejléc félkövér."""

    def highlightBlock(self, text: str):
        fmt = QTextCharFormat()
        if text.startswith(("+++", "---", "diff ", "index ", "commit ")):
            fmt.setFontWeight(QFont.Weight.Bold)
        elif text.startswith("+"):
            fmt.setForeground(color("ansi-green"))
        elif text.startswith("-"):
            fmt.setForeground(color("diag-error"))
        elif text.startswith("@@"):
            fmt.setForeground(color("menu-header"))
        else:
            return
        self.setFormat(0, len(text), fmt)


class DiffDialog(QDialog):
    def __init__(self, title: str, text: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(900, 640)
        view = QPlainTextEdit(text)
        view.setReadOnly(True)
        view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        font = QFont("Monospace", 10)
        font.setStyleHint(QFont.StyleHint.Monospace)
        view.setFont(font)
        self._highlighter = DiffHighlighter(view.document())
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(view)
        layout.addWidget(buttons)


class GitPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("gitPanel")
        self.root: Path | None = None
        self.branch: str | None = None
        # A főablak állítja be
        self.before_git: Callable[[], bool] = lambda: True
        self.after_change: Callable[[str], None] = lambda _msg: None
        self.open_file: Callable[[Path], None] = lambda _p: None
        self.flash: Callable[[str], None] = lambda _msg: None
        self._stale = True

        # --- commit
        self.message = QPlainTextEdit()
        self.message.setObjectName("gitCommitMessage")
        self.message.setPlaceholderText("Commit üzenete… (Ctrl+Enter = Commit)")
        self.message.setMaximumHeight(72)
        QShortcut(QKeySequence("Ctrl+Return"), self.message, activated=self.do_commit)
        self.commit_button = QPushButton("Commit")
        self.commit_button.setObjectName("gitCommitButton")
        self.commit_button.setToolTip("A kipipált változások commitolása (Ctrl+Enter)")
        self.commit_button.clicked.connect(self.do_commit)
        self.snapshot_button = QPushButton("Pillanatkép")
        self.snapshot_button.setToolTip("Minden változás egy kattintással egy „WIP: pillanatkép” commitba")
        self.snapshot_button.clicked.connect(self.do_snapshot)
        refresh = QToolButton()
        refresh.setText("↻")
        refresh.setToolTip("Frissítés")
        refresh.setAutoRaise(True)
        refresh.clicked.connect(self.refresh)
        buttons = QHBoxLayout()
        buttons.addWidget(self.commit_button, 1)
        buttons.addWidget(self.snapshot_button)
        buttons.addWidget(refresh)

        # --- változások
        self.changes_label = QLabel("Változások")
        self.changes_label.setObjectName("gitSectionTitle")
        self.changes = QListWidget()
        self.changes.setObjectName("gitChanges")
        self.changes.itemDoubleClicked.connect(self._show_change_diff)
        self.changes.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.changes.customContextMenuRequested.connect(self._changes_menu)
        changes_box = QWidget()
        changes_layout = QVBoxLayout(changes_box)
        changes_layout.setContentsMargins(0, 0, 0, 0)
        changes_layout.setSpacing(2)
        changes_layout.addWidget(self.changes_label)
        changes_layout.addWidget(self.changes)

        # --- ágak útja + commitok
        self.path_title = QLabel("Ágak útja")
        self.path_title.setObjectName("gitSectionTitle")
        self.path_label = QLabel()
        self.path_label.setObjectName("gitBranchPath")
        self.path_label.setWordWrap(True)
        self.path_label.setTextFormat(Qt.TextFormat.RichText)
        # Áthozás (git merge) – fő művelet: az út előző ágából; a ▾ menüben bármelyik ágból
        self.merge_button = QToolButton()
        self.merge_button.setObjectName("gitMergeButton")
        self.merge_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.merge_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.merge_menu = QMenu(self.merge_button)
        self.merge_menu.setToolTipsVisible(True)
        self.merge_button.setMenu(self.merge_menu)
        self.merge_button.clicked.connect(self._merge_button_clicked)
        self._merge_source: str | None = None
        self.history_label = QLabel("Commitok")
        self.history_label.setObjectName("gitSectionTitle")
        self.history = QTreeWidget()
        self.history.setObjectName("gitHistory")
        self.history.setHeaderHidden(True)
        self.history.setRootIsDecorated(False)
        self.history.setColumnCount(2)
        # Az üzenet kapja a teljes maradék szélességet, az idő csak amennyi kell
        header = self.history.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.history.itemDoubleClicked.connect(lambda item, _c: self._show_commit(item.data(0, SHA_ROLE)))
        self.history.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.history.customContextMenuRequested.connect(self._history_menu)
        history_box = QWidget()
        history_layout = QVBoxLayout(history_box)
        history_layout.setContentsMargins(0, 0, 0, 0)
        history_layout.setSpacing(2)
        history_layout.addWidget(self.path_title)
        history_layout.addWidget(self.path_label)
        history_layout.addWidget(self.merge_button)
        history_layout.addSpacing(4)
        history_layout.addWidget(self.history_label)
        history_layout.addWidget(self.history)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(changes_box)
        splitter.addWidget(history_box)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)

        self.notice = QLabel()
        self.notice.setObjectName("gitNotice")
        self.notice.setWordWrap(True)
        self.notice.hide()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)
        layout.addWidget(self.message)
        layout.addLayout(buttons)
        layout.addWidget(self.notice)
        layout.addWidget(splitter, 1)

    # ---------------------------------------------------------- állapot

    def set_root(self, root: Path | None, branch: str | None = None):
        self.root, self.branch = root, branch
        self._stale = True
        if self.isVisible():
            self.refresh()

    def mark_stale(self, branch: str | None = None):
        """A git állapota változott (a főablak GitWatcher-e jelzi)."""
        self.branch = branch
        self._stale = True
        if self.isVisible():
            self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        if self._stale:
            self.refresh()

    def refresh(self):
        self._stale = False
        root = self.root
        is_repo = root is not None and (root / ".git").exists()
        for widget in (self.message, self.commit_button, self.snapshot_button, self.changes, self.history,
                       self.merge_button):
            widget.setEnabled(is_repo)
        if not is_repo:
            self.notice.setText("Ez a projekt nem git repó. (Az állapotsor git-gombjával létrehozható.)")
            self.notice.show()
            self.changes.clear()
            self.history.clear()
            self.path_label.clear()
            return
        self.notice.hide()

        # Változások – a korábbi pipák megmaradnak
        unchecked = {
            self.changes.item(i).data(PATH_ROLE).path
            for i in range(self.changes.count())
            if self.changes.item(i).checkState() == Qt.CheckState.Unchecked
        }
        self.changes.clear()
        changes = git_ops.changes(root)
        for change in changes:
            text = f"{change.status}   {change.path}"
            if change.old_path:
                text += f"   ← {change.old_path}"
            item = QListWidgetItem(text)
            item.setData(PATH_ROLE, change)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Unchecked if change.path in unchecked else Qt.CheckState.Checked
            )
            item.setToolTip(f"{change.label}: {change.path}")
            item.setForeground(color("diag-error" if change.status in ("D", "U") else
                                     "menu-header" if change.status in ("?", "A") else "window-text"))
            self.changes.addItem(item)
        self.changes_label.setText(f"Változások ({len(changes)})" if changes else "Változások – nincs")

        # Ágak útja (dev → preview → main)
        branches = local_branches(root)
        steps = git_ops.branch_path(root, branches)
        if steps:
            parts = []
            for i, (source, target, count) in enumerate(steps):
                if i == 0:
                    parts.append(self._branch_html(source))
                waiting = "?" if count is None else str(count)
                parts.append(f" →<small>({waiting})</small>→ {self._branch_html(target)}")
            self.path_label.setText("".join(parts))
            self.path_label.setToolTip(
                "\n".join(f"{s} → {t}: {c} commit vár beolvasztásra" for s, t, c in steps)
            )
        else:
            self.path_label.setText(self._branch_html(self.branch or "?"))
            self.path_label.setToolTip("Nincs dev / preview / main ágszerkezet")
        self._refresh_merge_button(root, branches, steps)

        # Commitok
        self.history.clear()
        self.history_label.setText(f"Commitok – {self.branch or 'leválasztott HEAD'}")
        for info in git_ops.history(root):
            refs = ", ".join(r.replace("HEAD -> ", "") for r in info.refs.split(", ") if r and r != "HEAD")
            subject = f"[{refs}]  {info.subject}" if refs else info.subject
            item = QTreeWidgetItem([subject, info.when])
            item.setData(0, SHA_ROLE, info.sha)
            item.setToolTip(0, f"{info.short} – {info.author}\n{info.subject}")
            if info.subject.startswith("WIP:"):
                item.setForeground(0, color("placeholder"))
            self.history.addTopLevelItem(item)

    def _refresh_merge_button(self, root: Path, branches: list[str], steps) -> None:
        """Áthozás gomb: félbemaradt merge-nél a megszakítás; egyébként az út előző
        ágából (ha van új commitja) – a ▾ menüben bármelyik másik helyi ágból."""
        self.merge_menu.clear()
        self._merge_source = None
        if git_ops.is_merging(root):
            conflicts = git_ops.conflicted_files(root)
            self.merge_button.setText("Áthozás megszakítása (git merge --abort)")
            self.merge_button.setPopupMode(QToolButton.ToolButtonPopupMode.DelayedPopup)
            self.merge_button.setToolTip(
                "Félbemaradt áthozás. Oldd fel az ütközéseket (<<<<<<< / >>>>>>> jelek), "
                "majd Commit – vagy szakítsd meg, és minden visszaáll."
            )
            self.notice.setText(
                "Áthozás folyamatban (merge)."
                + (f" Ütköző fájlok: {', '.join(conflicts)}." if conflicts else " Nincs több ütközés.")
                + " Rendezd őket, majd Commit."
            )
            self.notice.show()
            self.merge_button.setEnabled(True)
            return

        current = self.branch
        others = [b for b in branches if b != current]
        for name in others:
            count = git_ops.ahead_count(root, name, current) if current else None
            label = f"{name}   ({count} új commit)" if count else f"{name}   (nincs új)"
            action = self.merge_menu.addAction(label)
            action.setToolTip(f"A(z) {name} ág új commitjainak áthozása ide: {current} (git merge {name})")
            action.triggered.connect(lambda _c=False, b=name: self.do_merge(b))

        # Az út előző ága (pl. preview-n a dev), ha van mit áthozni
        for source, target, count in steps:
            if target == current and count:
                self._merge_source = source
                self.merge_button.setText(f"⇣ Áthozás: {source} → {target} ({count})")
                self.merge_button.setToolTip(
                    f"A(z) {source} ág {count} új commitjának áthozása ide (git merge). "
                    "Távoli tárolónál ezt hívják pull-nak. A ▾ menüben más ágat is választhatsz."
                )
                self.merge_button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
                break
        else:
            self.merge_button.setText("⇣ Áthozás másik ágból… (git merge)")
            self.merge_button.setToolTip(
                "Egy másik helyi ág új commitjainak áthozása ide. "
                "Távoli tárolónál ezt hívják pull-nak (VSCode: Merge Branch…)."
            )
            self.merge_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.merge_button.setEnabled(bool(others) and current is not None)

    def _merge_button_clicked(self) -> None:
        if git_ops.is_merging(self.root):
            self.do_abort_merge()
        elif self._merge_source:
            self.do_merge(self._merge_source)

    def do_merge(self, source: str) -> None:
        root, target = self.root, self.branch
        if root is None or not target or not self.before_git():
            return
        incoming = git_ops.incoming_commits(root, source)
        if not incoming:
            self.flash(f"Nincs mit áthozni: a(z) {target} már tartalmazza a(z) {source} ágat")
            return
        own = [f for f in git_ops.BRANCH_OWN_FILES if (root / f).exists()]
        listed = "<br>".join(incoming[:15]) + ("<br>…" if len(incoming) > 15 else "")
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Áthozás (git merge)")
        box.setText(f"A(z) <b>{source}</b> ág {len(incoming)} új commitja bekerül ide: <b>{target}</b>.")
        box.setInformativeText(
            "<b>Áthozás (git merge)</b>: a másik ág változásai egy „Áthozás” commitban "
            "egyesülnek az aktuális ággal. Távoli tárolónál ezt hívják <b>pull</b>-nak "
            "(fetch + merge); itt minden helyben történik. VSCode-ban: <i>Merge Branch…</i>"
            + (f"<br><br>A(z) {', '.join(own)} a(z) {target} ág saját változata marad "
               "(név, verzió, csatorna)." if own else "")
            + f"<br><br><b>Commitok:</b><br><tt>{listed}</tt>"
        )
        go = box.addButton("Áthozás", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Mégse", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(go)
        box.exec()
        if box.clickedButton() is not go:
            return

        state, out = git_ops.merge_into_current(root, source, target)
        if state == "ok":
            self._result(True, "", f"Áthozva: {source} → {target} ({len(incoming)} commit)")
        elif state == "uptodate":
            self.flash(out)
        elif state == "conflict":
            self.message.setPlainText(f"Áthozás: {source} → {target}")
            self.after_change(f"Áthozás ütközéssel: {source} → {target}")
            QMessageBox.warning(
                self, "Áthozás – ütközés",
                f"Ezek a fájlok mindkét ágon változtak, a git nem tudta egyesíteni őket:\n\n"
                f"{out}\n\nA fájlokban <<<<<<< / ======= / >>>>>>> jelek mutatják a két "
                "változatot. Rendezd őket, mentsd, majd Commit (az üzenet már kitöltve).\n\n"
                "Ha mégsem: „Áthozás megszakítása (git merge --abort)” – minden visszaáll.",
            )
            self.refresh()
        else:
            self._result(False, out, "")

    def do_abort_merge(self) -> None:
        if not self.before_git():
            return
        reply = QMessageBox.question(
            self, "Áthozás megszakítása",
            "Megszakítsam a félbemaradt áthozást? (git merge --abort)\n\n"
            "Minden visszaáll az áthozás előtti állapotra.",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        ok, out = git_ops.abort_merge(self.root)
        if ok:
            self.message.clear()
        self._result(ok, out, "Áthozás megszakítva – minden visszaállt")

    def _branch_html(self, name: str) -> str:
        return f"<b>{name}</b>" if name == self.branch else name

    # ---------------------------------------------------------- műveletek

    def _checked_paths(self) -> list[str]:
        paths: list[str] = []
        for i in range(self.changes.count()):
            item = self.changes.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                change = item.data(PATH_ROLE)
                paths.append(change.path)
                if change.old_path:
                    paths.append(change.old_path)
        return paths

    def _result(self, ok: bool, output: str, success: str):
        if ok:
            self.flash(success)
            self.after_change(success)
        else:
            QMessageBox.warning(self, "Git", output or "Ismeretlen hiba")
        self.refresh()

    def do_commit(self):
        message = self.message.toPlainText().strip()
        if not message:
            self.message.setFocus()
            self.flash("Írj commit üzenetet")
            return
        paths = self._checked_paths()
        if not paths:
            self.flash("Nincs kipipált változás")
            return
        if not self.before_git():
            return
        ok, out = git_ops.commit(self.root, message, paths)
        if ok:
            self.message.clear()
        self._result(ok, out, f"Commit kész: {message.splitlines()[0]}")

    def do_snapshot(self):
        if not git_ops.changes(self.root):
            self.flash("Nincs mit menteni – a munkamappa tiszta")
            return
        if not self.before_git():
            return
        ok, out = git_ops.snapshot(self.root)
        self._result(ok, out, "Pillanatkép elkészült")

    def _show_change_diff(self, item: QListWidgetItem):
        change = item.data(PATH_ROLE)
        DiffDialog(f"Változások – {change.path}", git_ops.working_diff(self.root, change.path), self).exec()

    def _changes_menu(self, pos):
        item = self.changes.itemAt(pos)
        if item is None:
            return
        change = item.data(PATH_ROLE)
        menu = QMenu(self)
        if change.status != "D":
            menu.addAction("Megnyitás").triggered.connect(lambda: self.open_file(self.root / change.path))
        menu.addAction("Különbség megtekintése").triggered.connect(lambda: self._show_change_diff(item))
        menu.addSeparator()
        menu.addAction("Változások elvetése…").triggered.connect(lambda: self._discard(change))
        menu.exec(self.changes.viewport().mapToGlobal(pos))

    def _discard(self, change):
        reply = QMessageBox.question(
            self, "Változások elvetése",
            f"Elveted a(z) {change.path} nem commitolt változásait?\n"
            "A fájl visszaáll az utolsó commit állapotára – ez nem vonható vissza.",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        ok, out = git_ops.discard(self.root, change)
        self._result(ok, out, f"Elvetve: {change.path}")

    def _show_commit(self, sha: str):
        DiffDialog(f"Commit {sha[:7]}", git_ops.show(self.root, sha), self).exec()

    def _history_menu(self, pos):
        item = self.history.itemAt(pos)
        if item is None:
            return
        sha = item.data(0, SHA_ROLE)
        short = sha[:7]
        menu = QMenu(self)
        menu.addAction("Megtekintés (változások)").triggered.connect(lambda: self._show_commit(sha))
        menu.addAction("Egy fájl visszaállítása ebből a commitból…").triggered.connect(
            lambda: self._restore_file(sha)
        )
        menu.addSeparator()
        menu.addAction("Commit visszavonása (új commitban)").triggered.connect(lambda: self._revert(sha))
        menu.addAction("Új ág innen…").triggered.connect(lambda: self._branch_here(sha))
        menu.addSeparator()
        menu.addAction(f"Visszaállás erre az állapotra ({short})…").triggered.connect(
            lambda: self._reset(sha)
        )
        menu.exec(self.history.viewport().mapToGlobal(pos))

    def _restore_file(self, sha: str):
        files = git_ops.commit_files(self.root, sha)
        if not files:
            self.flash("Ebben a commitban nem változott fájl")
            return
        name, ok = QInputDialog.getItem(
            self, "Fájl visszaállítása",
            f"Melyik fájl kerüljön vissza a(z) {sha[:7]} commit állapotára?\n"
            "(A munkamappába kerül, utána commitolhatod.)",
            files, 0, False,
        )
        if not ok or not self.before_git():
            return
        ok, out = git_ops.restore_file(self.root, sha, name)
        self._result(ok, out, f"Visszaállítva: {name} ({sha[:7]})")

    def _revert(self, sha: str):
        if git_ops.changes(self.root):
            QMessageBox.information(self, "Visszavonás", "Előbb commitold vagy pillanatképezd a változásokat.")
            return
        reply = QMessageBox.question(
            self, "Commit visszavonása",
            f"A(z) {sha[:7]} commit változásait egy ÚJ commit vonja vissza.\n"
            "Semmi nem vész el, ez is visszavonható. Mehet?",
        )
        if reply == QMessageBox.StandardButton.Yes and self.before_git():
            ok, out = git_ops.revert(self.root, sha)
            self._result(ok, out, f"Visszavonva: {sha[:7]}")

    def _branch_here(self, sha: str):
        name, ok = QInputDialog.getText(self, "Új ág", f"Az új ág neve (a {sha[:7]} commitból indul):")
        name = name.strip()
        if not ok or not name:
            return
        if not is_valid_branch_name(self.root, name):
            QMessageBox.warning(self, "Érvénytelen név", f"Ez nem lehet ág neve: {name!r}")
            return
        if not self.before_git():
            return
        ok, out = git_ops.new_branch_at(self.root, name, sha)
        self._result(ok, out, f"Új ág: {name}")

    def _reset(self, sha: str):
        reply = QMessageBox.question(
            self, "Visszaállás",
            f"A(z) {self.branch or 'aktuális'} ág visszaáll a(z) {sha[:7]} commit állapotára.\n\n"
            "Biztonság: előtte a nem commitolt változásokból pillanatkép készül, és egy "
            "„mentes/…” nevű ág őrzi a mostani állapotot – oda bármikor visszatérhetsz.\n\nMehet?",
        )
        if reply != QMessageBox.StandardButton.Yes or not self.before_git():
            return
        ok, out = git_ops.reset_to(self.root, self.branch, sha)
        self._result(ok, out, f"Visszaállva: {sha[:7]} – a korábbi állapot a(z) {out} ágon" if ok else "")
