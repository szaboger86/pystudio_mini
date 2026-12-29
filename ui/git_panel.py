# ui/git_panel.py
# ---------------

"""
Git panel az oldalsávban (a Mappanézet mellett) – csak helyi műveletek.

    ┌ Commit üzenete…                       ┐
    │ [ Commit ]  [ Pillanatkép ]  [ ↻ ]     │
    │ Változások (3)                         │   pipálható, dupla klikk: különbség
    │ Ágak útja:  dev →(2)→ preview →(1)→ main
    │ [ ⇣ Áthozás ▾ ][ ⇢ Átvitel: dev → preview (2) ▾ ]  ide / innen másik ágba (git merge)
    │ Commitok – dev                         │   jobb klikk: megtekintés, fájl vissza,
    └────────────────────────────────────────┘   visszavonás, új ág innen, visszaállás

A főablak a visszahívásokon keresztül kapcsolódik (mentés előtte, fülek újratöltése
utána, fájl megnyitása, állapotüzenet).
"""

from __future__ import annotations

from collections.abc import Callable
from html import escape
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt
from PySide6.QtGui import (
    QAction,
    QKeySequence,
    QShortcut,
)
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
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

from ui import ai, commit_types, git_ops, git_tags, github_setup
from ui.commit_graph import (
    GRAPH_ROLE,
    LANE_WIDTH,
    CommitGraphDialog,
    GraphDelegate,
    layout_rows,
    load_commits,
)
from ui.commit_view import ChangesDialog, commit_content
from ui.desktop import open_url
from ui.git import is_valid_branch_name, local_branches, run_git
from ui.merge_dialog import MergeDialog
from ui.settings import remote_mode
from ui.tag_panel import BADGES_ROLE, TagBadgeDelegate
from ui.theme import color

PATH_ROLE = Qt.ItemDataRole.UserRole
SHA_ROLE = Qt.ItemDataRole.UserRole + 1
STASH_ROLE = Qt.ItemDataRole.UserRole + 2


def _commit_tooltip(info: git_ops.CommitInfo, tags: list[git_tags.TagInfo], max_lines: int = 25) -> str:
    """Cím, leírás, majd rövid SHA, szerző és idő, végül a tagek üzenete – HTML, hogy a
    hosszú sorok törjenek."""
    parts = [f"<b>{escape(info.title)}</b>"]
    lines = info.description.splitlines()
    if len(lines) > max_lines:
        lines = [*lines[:max_lines], "…"]
    if lines:
        parts.append("<br>".join(escape(line) for line in lines))
    parts.append(f"<i>{escape(info.short)} – {escape(info.author)}, {escape(info.when)}</i>")
    parts += [f"🏷 <b>{escape(tag.name)}</b> {escape(tag.title)}" for tag in tags]
    return "".join(f"<p style='margin:4px 0'>{part}</p>" for part in parts)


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
        # Hálózati művelet (GitHub) fut: szöveg; véget ért: None – a főablak állapotsorára
        self.remote_busy: Callable[[str | None], None] = lambda _text: None
        # Haladás a git --progress kimenetéből: (szakasz, százalék, fő szakasz-e)
        self.remote_progress: Callable[[str, int, bool], None] = lambda _p, _v, _m: None
        # Ágváltás a főablakkal (mentés, nem commitolt változások kezelése, fülek újratöltése)
        self.switch_branch: Callable[[str], None] = lambda _branch: None
        self.resolve_conflicts: Callable[[list[str]], None] = lambda _files: None
        # ✨ Ellenőrzés: a főablak a jobb oldali AI-panelen futtatja (cím, prompt)
        self.ai_review: Callable[[str, str, str], None] = lambda _title, _prompt, _question: None
        # A szerkesztőben nyitott fájl útja a projekten belül (None: nincs / projekten kívül)
        self.current_file: Callable[[], str | None] = lambda: None
        # Tag nézet (ui/tag_panel.py): új tag egy commitra, ugrás egy tagre, GitHub-állapot változott
        self.new_tag: Callable[[str], None] = lambda _sha: None
        self.show_tag: Callable[[str], None] = lambda _name: None
        self.tags_changed: Callable[[], None] = lambda: None
        self._message_job: ai.ClaudeJob | None = None
        self._stale = True

        # --- commit: cím (kötelező, az üzenet első sora) + leírás (opcionális, üres sor után)
        self.title_edit = QLineEdit()
        self.title_edit.setObjectName("gitCommitTitle")
        self.title_edit.setPlaceholderText("Cím (kötelező) – pl. Törölt fájl füle nyitva marad")
        self.title_edit.setToolTip(
            "A commit címe = az üzenet első sora; ez látszik a listákban a rövid azonosító "
            "(pl. 81cba08) mellett. Enter: tovább a leírásra, Ctrl+Enter: Commit."
        )
        # Típus (feat / fix / …) a cím előtt: amíg nincs kiválasztva, a Cím és a Leírás zárolt
        self.type_box = QComboBox()
        self.type_box.setObjectName("gitCommitType")
        self.type_box.addItem("típus…", "")
        self.type_box.setItemData(0, "Előbb válaszd ki, mi változott – utána írhatod a címet és a leírást.",
                                  Qt.ItemDataRole.ToolTipRole)
        for key, hint in commit_types.TYPES:
            self.type_box.addItem(key, key)
            self.type_box.setItemData(self.type_box.count() - 1, hint, Qt.ItemDataRole.ToolTipRole)
        self.type_box.setToolTip("A commit típusa – a címbe „típus: cím” alakban kerül. "
                                 "Súgó → Jelek és rövidítések → Commit típusok.")
        self.type_box.currentIndexChanged.connect(lambda _i: self._update_type_gate())
        self.title_edit.textChanged.connect(lambda _t: self._update_type_gate())
        self._is_repo = False
        self.message = QPlainTextEdit()
        self.message.setObjectName("gitCommitMessage")
        self.message.setPlaceholderText("Leírás (opcionális)… (Ctrl+Enter = Commit)")
        self.message.setToolTip("A commit tartalma: a cím alatt, üres sorral elválasztva kerül az üzenetbe.")
        self.message.setMaximumHeight(64)
        self.title_edit.returnPressed.connect(self.message.setFocus)
        for field in (self.title_edit, self.message):
            QShortcut(QKeySequence("Ctrl+Return"), field, activated=self.do_commit)
        self.commit_button = QPushButton("Commit")
        self.commit_button.setObjectName("gitCommitButton")
        self.commit_button.setToolTip("A kipipált változások commitolása (Ctrl+Enter)")
        self.commit_button.clicked.connect(self.do_commit)
        self.snapshot_button = QPushButton("Pillanatkép")
        self.snapshot_button.setToolTip("Minden változás egy kattintással egy „WIP: pillanatkép” commitba")
        self.snapshot_button.clicked.connect(self.do_snapshot)
        # ✨ Commit üzenet a diffből – a Cím mező mellett
        self.suggest_button = QToolButton()
        self.suggest_button.setText("✨")
        self.suggest_button.setAutoRaise(True)
        self.suggest_button.setToolTip(
            "✨ Commit üzenet javaslat a kipipált változásokból (Claude). Kitölti a Cím és a "
            "Leírás mezőt – átírhatod, a Commit gombot te nyomod meg."
        )
        self.suggest_button.clicked.connect(self.suggest_message)
        # ✨ Ellenőrzés commit előtt – csak rámutat, kódot nem ír
        # Lenyíló menü: csak az aktív fájl / teljes projekt (a kipipált változások)
        self.review_button = QToolButton()
        self.review_button.setText("✨ Ellenőrzés")
        self.review_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.review_menu = QMenu(self.review_button)
        self.review_menu.setToolTipsVisible(True)
        self.review_menu.aboutToShow.connect(self._fill_review_menu)
        self.review_button.setMenu(self.review_menu)
        self.review_button.setToolTip(
            "Átnézés Claude-dal – csak az aktív fájl, vagy a teljes projekt (a kipipált "
            "változások). Nem használt import, ittmaradt print, ismétlődő vagy túl hosszú kód, "
            "elírás… Csak rámutat, kattintható fájl:sor hivatkozásokkal – kódot nem ír át."
        )
        refresh = QToolButton()
        refresh.setText("↻")
        refresh.setToolTip("Frissítés")
        refresh.setAutoRaise(True)
        refresh.clicked.connect(self.refresh)
        buttons = QHBoxLayout()
        buttons.addWidget(self.commit_button, 1)
        buttons.addWidget(self.review_button)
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

        # --- félretett változások (git stash) – csak ha van
        self.stash_label = QLabel("Félretett változások")
        self.stash_label.setObjectName("gitSectionTitle")
        self.stash_label.setToolTip(
            "git stash – félretett, nem commitolt változások (pl. ágváltáskor). Csak ezen a "
            "gépen vannak meg – a GitHubra nem kerülnek fel.\n"
            "Félretétel: Változások → jobb klikk → Összes változás félretétele…\n"
            "Dupla klikk: megtekintés · a lista alatt: visszaállítás, eldobás"
        )
        self.stashes = QTreeWidget()
        self.stashes.setObjectName("gitStashes")
        self.stashes.setHeaderHidden(True)
        self.stashes.setRootIsDecorated(False)
        self.stashes.setColumnCount(2)
        self.stashes.setMaximumHeight(110)
        stash_header = self.stashes.header()
        stash_header.setStretchLastSection(False)
        stash_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        stash_header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.stashes.itemDoubleClicked.connect(lambda item, _c: self._show_stash(item.data(0, STASH_ROLE)))
        self.stashes.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.stashes.customContextMenuRequested.connect(self._stash_menu)
        self.stashes.currentItemChanged.connect(lambda *_a: self._update_stash_buttons())
        # A lista alatt: Visszaállítás (fő művelet: pop; a ▾ menüben: megtartva – apply) | Eldobás
        self.stash_restore_button = QToolButton()
        self.stash_restore_button.setText("Visszaállítás")
        self.stash_restore_button.setToolTip(
            "git stash pop – a kijelölt félretett változások visszakerülnek a munkamappába, és a "
            "bejegyzés kikerül a listából (ütközésnél megmarad).\n▾: visszaállítás úgy, hogy a "
            "listában is megmaradjon (git stash apply)"
        )
        self.stash_restore_button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.stash_restore_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.stash_restore_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.stash_restore_button.clicked.connect(lambda: self._restore_selected_stash(keep=False))
        restore_menu = QMenu(self.stash_restore_button)
        restore_menu.setToolTipsVisible(True)
        keep_action = restore_menu.addAction("Visszaállítás, de a listában is megmarad")
        keep_action.setToolTip("git stash apply – a félretett példány is megmarad (pl. több ágra, "
                               "vagy biztonsági másolatnak)")
        keep_action.triggered.connect(lambda: self._restore_selected_stash(keep=True))
        self.stash_restore_button.setMenu(restore_menu)
        self.stash_drop_button = QPushButton("Eldobás…")
        self.stash_drop_button.setToolTip("git stash drop – a kijelölt bejegyzés végleges törlése (megerősítés után)")
        self.stash_drop_button.clicked.connect(self._drop_selected_stash)
        stash_buttons = QHBoxLayout()
        stash_buttons.setSpacing(4)
        stash_buttons.addWidget(self.stash_restore_button, 1)
        stash_buttons.addWidget(self.stash_drop_button)
        self.stash_buttons = QWidget()
        self.stash_buttons.setLayout(stash_buttons)
        stash_buttons.setContentsMargins(0, 0, 0, 0)
        changes_layout.addSpacing(4)
        changes_layout.addWidget(self.stash_label)
        changes_layout.addWidget(self.stashes)
        changes_layout.addWidget(self.stash_buttons)
        # Mindig látszik (mint a Változások): üresen halvány „Nincs félretett változás” sor,
        # a gombok szürkék – így első ránézésre kiderül, hogy a funkció megvan

        # --- ágak útja + commitok
        self.path_title = QLabel("Helyi ágak – git merge / cherry-pick")
        self.path_title.setToolTip(
            "Áthozás és átvitel a gépen lévő ágak között (git merge / git cherry-pick; dev → preview → main). A GitHubhoz nem nyúl –\n"
            "a GitHubbal a lenti ⇅ Szinkronizálás dolgozik."
        )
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
        # Átvitel – az ellenkező irány: a jelenlegi ágból egy másikba, ágváltás nélkül
        self.send_button = QToolButton()
        self.send_button.setObjectName("gitSendButton")
        self.send_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.send_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.send_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.send_menu = QMenu(self.send_button)
        self.send_menu.setToolTipsVisible(True)
        self.send_button.setMenu(self.send_menu)
        self.history_label = QLabel("Commitok")
        self.history_label.setObjectName("gitSectionTitle")
        self.history = QTreeWidget()
        self.history.setObjectName("gitHistory")
        self.history.setHeaderHidden(True)
        self.history.setRootIsDecorated(False)
        # Oszlopok: 0 = gráf (a commit azonosítója is itt van), 1 = cím, 2 = idő
        self.history.setColumnCount(3)
        self.history.setItemDelegateForColumn(0, GraphDelegate(self.history))
        self._badge_delegate = TagBadgeDelegate(self.history)
        self._badge_delegate.clicked.connect(lambda name: self.show_tag(name))
        self.history.setItemDelegateForColumn(1, self._badge_delegate)
        # Az üzenet kapja a teljes maradék szélességet, az idő csak amennyi kell
        header = self.history.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.history.itemDoubleClicked.connect(lambda item, _c: self._show_commit(item.data(0, SHA_ROLE)))
        self.history.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.history.customContextMenuRequested.connect(self._history_menu)
        history_box = QWidget()
        history_layout = QVBoxLayout(history_box)
        history_layout.setContentsMargins(0, 0, 0, 0)
        history_layout.setSpacing(2)
        history_layout.addWidget(self.path_title)
        history_layout.addWidget(self.path_label)
        merge_row = QHBoxLayout()
        merge_row.setSpacing(4)
        merge_row.addWidget(self.merge_button, 1)
        merge_row.addWidget(self.send_button, 2)
        history_layout.addLayout(merge_row)

        # GitHub (távoli tároló): ágak állapota + Letöltés / Frissítés / Feltöltés
        self.remote_box = QWidget()
        remote_layout = QVBoxLayout(self.remote_box)
        remote_layout.setContentsMargins(0, 4, 0, 0)
        remote_layout.setSpacing(3)
        self.remote_label = QLabel()
        self.remote_label.setWordWrap(True)
        remote_layout.addWidget(self.remote_label)
        remote_buttons = QHBoxLayout()
        remote_buttons.setSpacing(4)
        # Fő művelet: ⇅ Szinkronizálás – a projekt MINDEN ága egyszerre (le és fel)
        # Ha a jelenlegi ág még nincs fent: ugyanez a gomb „⇡ Feltöltés: <ág>” (lásd _refresh_remote)
        self.sync_button = QPushButton("⇅ Szinkronizálás (pull / push)")
        self._sync_pushes = False
        self.sync_button.clicked.connect(lambda: self.do_push() if self._sync_pushes else self.do_sync())
        # Haladó, áganként: a ▾ menüben (Letöltés / Frissítés / Feltöltés – csak ez az ág)
        self.fetch_button = QAction("⇣ Letöltés – git fetch (csak megnézi, mi van a GitHubon)", self)
        self.fetch_button.triggered.connect(self.do_fetch)
        self.pull_button = QAction("⇣ Frissítés – git pull (csak ez az ág)", self)
        self.pull_button.triggered.connect(self.do_pull)
        self.push_button = QAction("⇡ Feltöltés – git push (csak ez az ág)", self)
        self.push_button.triggered.connect(self.do_push)
        self.more_button = QToolButton()
        self.more_button.setText("▾")
        self.more_button.setToolTip("Áganként: Letöltés (git fetch) / Frissítés (git pull) / Feltöltés (git push)")
        self.more_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        more_menu = QMenu(self.more_button)
        more_menu.setToolTipsVisible(True)
        # A tetején (megnyitáskor újraépítve): ágonként mi jönne le / menne fel – ⓘ megtekintés
        more_menu.aboutToShow.connect(lambda: self._fill_more_menu(more_menu))
        self.more_button.setMenu(more_menu)
        # Nincs még távoli tároló / nem SSH-s a cím: lépésenkénti ablak (ui/github_setup.py)
        self.setup_button = QPushButton("⇡ GitHubra tétel…")
        self.setup_button.clicked.connect(self.open_github_setup)
        # A GitHub-oldal megnyitása a böngészőben (a projekt tárolója, ha van; különben a github.com)
        self.open_button = QPushButton("↗ GitHub")
        self.open_button.clicked.connect(self.open_github_page)
        for button, stretch in ((self.sync_button, 2), (self.more_button, 0), (self.setup_button, 2),
                                (self.open_button, 1)):
            button.setObjectName("gitRemoteButton")
            remote_buttons.addWidget(button, stretch)
        remote_layout.addLayout(remote_buttons)
        self.remote_box.hide()
        history_layout.addWidget(self.remote_box)
        self._remote_job: QProcess | None = None
        self._auto_fetched: Path | None = None  # melyik projektnél volt már csendes letöltés
        history_layout.addSpacing(4)
        graph_button = QToolButton()
        graph_button.setText("⑂ Gráf")
        graph_button.setAutoRaise(True)
        graph_button.setToolTip("A commitok gráfja külön ablakban: az ágak elágazása és összeérése, "
                                "ág- és tagjelvények (minden ág egyszerre).")
        graph_button.clicked.connect(self.open_graph)
        history_title = QHBoxLayout()
        history_title.setContentsMargins(0, 0, 0, 0)
        history_title.addWidget(self.history_label, 1)
        history_title.addWidget(graph_button)
        history_layout.addLayout(history_title)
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
        title_row = QHBoxLayout()
        title_row.setSpacing(2)
        title_row.addWidget(self.type_box)
        title_row.addWidget(self.title_edit, 1)
        title_row.addWidget(self.suggest_button)
        layout.addLayout(title_row)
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
        self._auto_fetch()

    def _auto_fetch(self) -> None:
        """Projekt megnyitásakor egyszer, csendben ránéz a GitHubra (git fetch): ha a másik
        gépen dolgoztál, a ⇅ Szinkronizálás gomb kiemelve mutatja (↓ n). Hibát nem jelez."""
        root = self.root
        if root is None or root == self._auto_fetched or remote_mode() != "on":
            return
        remote = git_ops.remote_name(root) if (root / ".git").exists() else None
        if remote is None or not github_setup.is_ssh_url(git_ops.remote_url(root, remote)):
            return
        self._auto_fetched = root
        self._run_remote(git_tags.fetch_args(root, remote), "ránézés a GitHubra…", lambda _ok, _out: None)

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
        self._is_repo = is_repo
        self._update_type_gate()
        for widget in (self.commit_button, self.snapshot_button, self.changes, self.history,
                       self.merge_button, self.send_button, self.suggest_button, self.review_button):
            widget.setEnabled(is_repo)
        if not is_repo:
            self.notice.setText("Ez a projekt nem git repó. (Az állapotsor git-gombjával létrehozható.)")
            self.notice.show()
            self.changes.clear()
            self.history.clear()
            self.path_label.clear()
            self.remote_box.hide()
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
        self._refresh_stashes(root)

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
        self._refresh_send_button(root, branches)
        self._refresh_remote(root, branches)

        # Commitok
        self.history.clear()
        self.history_label.setText(f"Commitok – {self.branch or 'leválasztott HEAD'}")
        tags_by_commit: dict[str, list[git_tags.TagInfo]] = {}
        for tag in git_tags.tags(root, with_branches=False):
            if tag.state != git_tags.REMOTE_ONLY:
                tags_by_commit.setdefault(tag.commit, []).append(tag)
        # A gráf sávjai: ugyanabból a (topológikus) sorrendből, mint a lista
        graph = layout_rows(load_commits(root, all_branches=False, limit=200))
        lanes = max((max(len(r.top), len(r.bottom), r.col + 1) for r in graph), default=1)
        self.history.setColumnWidth(0, 16 + min(lanes, 5) * LANE_WIDTH)
        for number, info in enumerate(git_ops.history(root)):
            # A tagek külön jelvényt kapnak, itt csak az ágnevek
            refs = ", ".join(r.replace("HEAD -> ", "") for r in info.refs.split(", ")
                             if r and r != "HEAD" and not r.startswith(("tag: ", "refs/")))
            tags = tags_by_commit.get(info.sha, [])
            # A listában csak a cím; a leírás rámutatásra (buboréksúgó)
            item = QTreeWidgetItem(["", f"[{refs}]  {info.title}" if refs else info.title, info.when])
            item.setData(0, SHA_ROLE, info.sha)
            if number < len(graph):
                item.setData(0, GRAPH_ROLE, graph[number])
            item.setData(1, BADGES_ROLE, [tag.name for tag in tags])
            tip = _commit_tooltip(info, tags)
            for column in range(3):
                item.setToolTip(column, tip)
            if info.subject.startswith("WIP:"):
                item.setForeground(1, color("placeholder"))
            self.history.addTopLevelItem(item)

    # ------------------------------------------------------------- GitHub

    def _remote_state(self, root: Path, branch: str, remote: str, on_remote: set[str]):
        """(↑, ↓) a távoli azonos nevű ághoz képest; None, ha az ág nincs fent."""
        if branch not in on_remote:
            return None
        return git_ops.ahead_behind(root, branch, f"{remote}/{branch}")

    def _refresh_remote(self, root: Path, branches: list[str]) -> None:
        """A GitHub-sor: minden ág eltérése (↑ csak itt, ↓ csak fent) és a három gomb."""
        remote = git_ops.remote_name(root)
        mode = remote_mode()
        if mode == "hidden":
            self.remote_box.hide()
            return
        self.remote_box.show()
        busy = self._remote_job is not None
        url = git_ops.remote_url(root, remote) if remote else ""
        needs_setup = remote is None or not github_setup.is_ssh_url(url)
        for button in (self.sync_button, self.more_button):
            button.setVisible(remote is not None)
        self.setup_button.setVisible(needs_setup)
        self.open_button.setVisible(True)
        page = github_setup.parse_github_url(url) if url else None
        self.open_button.setToolTip(
            f"Megnyitja a böngészőben: https://github.com/{page[0]}/{page[1]}" if page
            else "Megnyitja a github.com oldalt a böngészőben"
        )
        self.setup_button.setEnabled(mode == "on" and not busy)
        if remote is None:
            self.setup_button.setText("⇡ GitHubra tétel…")
            self.setup_button.setToolTip(
                "Lépésről lépésre: SSH-kulcs, GitHub-belépés, tároló létrehozása (böngészőben), "
                "összekötés és feltöltés"
            )
            self.remote_label.setText("<b>GitHub</b>: ez a projekt még nincs fent")
            self.remote_label.setToolTip("Nincs távoli tároló (git remote)")
            if mode == "disabled":
                self.setup_button.setToolTip("Beállítások → Git → GitHub: „Nem használom”")
            return
        if needs_setup:
            self.setup_button.setText("🔑 SSH-ra állítás…")
            self.setup_button.setToolTip(
                f"A cím nem SSH-s ({url}) – a program jelszót nem tud megadni. Az ablak "
                "ellenőrzi a kulcsot, és átállítja a címet git@github.com:… formára."
            )
        on_remote = set(git_ops.remote_branches(root, remote))
        parts = []
        for branch in branches:
            state = self._remote_state(root, branch, remote, on_remote)
            name = self._branch_html(branch)
            if state is None:
                parts.append(f"{name} <small>(nincs fent)</small>")
            elif state == (0, 0):
                parts.append(f"{name} ✔")
            else:
                marks = " ".join(m for m in (f"↑{state[0]}" if state[0] else "",
                                             f"↓{state[1]}" if state[1] else "") if m)
                parts.append(f"{name} {marks}")
        for branch in sorted(on_remote - set(branches)):
            parts.append(f"<i>{branch}</i> <small>(csak fent)</small>")
        self.remote_label.setText(f"<b>GitHub – git pull / push</b> ({remote}): " + "  ·  ".join(parts))
        self.remote_label.setToolTip(
            f"{remote}: {url}\n↑ = itt van, még nincs feltöltve · ↓ = a GitHubon van, itt még nincs\n"
            "Az állapot a legutóbbi Letöltés (fetch) szerinti."
        )

        current = self.branch
        state = self._remote_state(root, current, remote, on_remote) if current else None

        # ⇅ Szinkronizálás: összesítve, mi menne le / fel (a legutóbbi letöltés szerint).
        # Ha a jelenlegi ág még nincs fent, ugyanez a gomb: ⇡ Feltöltés: <ág> (csak ez az ág).
        down, up = git_ops.sync_counts(git_ops.sync_plan(root, remote))
        tag_states = [t.state for t in git_tags.tags(root, with_branches=False)]
        down += tag_states.count(git_tags.REMOTE_ONLY)
        up += tag_states.count(git_tags.LOCAL_ONLY)
        self._sync_pushes = current is not None and current not in on_remote
        font = self.sync_button.font()
        if self._sync_pushes:
            self.sync_button.setText(f"⇡ Feltöltés (push): {current}")
            font.setBold(False)
            tip = (f"A(z) {current} ág még nincs fent a GitHubon – a feltöltéssel létrejön "
                   "(előtte rákérdez).\nFeltöltés után a gomb újra ⇅ Szinkronizálás lesz.")
        else:
            marks = " ".join(m for m in (f"↓{down}" if down else "", f"↑{up}" if up else "") if m)
            self.sync_button.setText(f"⇅ Szinkronizálás (pull / push) {marks}".strip())
            font.setBold(bool(down))  # a GitHubon újabb van (pl. a másik gépről) → kiemelve
            tip = (
                "git pull + git push: szinkronizálás a GitHubbal (a távoli tárolóval) – minden ág és tag egyszerre:\n"
            "ami a GitHubon újabb, lejön; ami itt újabb, felmegy.\n"
            "Előtte megnézheted, mi jönne le: ▾ → ⓘ ág – commitok megtekintése.\n"
                "Felülírás nincs; ha egy ág mindkét helyen változott, rákérdez.\n"
                "Ha a GitHubról jön le változás, előbb egy áttekintő ablak mutatja, mi jön le és mi megy fel;\n"
                "ha csak felfelé van mozgás, azonnal feltölt, külön ablak nélkül.\n"
                + (f"Legutóbbi letöltés szerint: ↓ {down} lejönne, ↑ {up} felmenne." if (down or up)
                   else "Legutóbbi letöltés szerint minden egyezik.")
            )
        self.sync_button.setFont(font)
        self.sync_button.setEnabled(mode == "on" and not busy)
        self.sync_button.setToolTip(tip if mode != "disabled" else "Beállítások → Git → GitHub: „Nem használom”")

        active = mode == "on" and not busy and current is not None
        self.fetch_button.setEnabled(mode == "on" and not busy)
        self.pull_button.setEnabled(active and state is not None and state[1] > 0)
        self.push_button.setEnabled(active and (state is None or state[0] > 0))
        self.pull_button.setToolTip(
            f"git pull – a GitHubon lévő {state[1]} új commit lehozása a(z) {current} ágba"
            if state and state[1] else "A GitHubon nincs újabb (előbb érdemes Letöltés)"
        )
        self.push_button.setToolTip(
            f"git push – a(z) {current} ág {state[0]} új commitjának feltöltése (előtte rákérdez)"
            if state and state[0] else
            f"A(z) {current} ág még nincs fent – feltöltéssel létrejön" if state is None and current else
            "Nincs mit feltölteni"
        )
        if mode == "disabled":
            for button in (self.fetch_button, self.pull_button, self.push_button):
                button.setToolTip("Beállítások → Git → GitHub: „Nem használom”")

    @property
    def busy(self) -> bool:
        """Fut-e most hálózati (GitHub) művelet."""
        return self._remote_job is not None

    def push_tags(self, names: list[str]) -> None:
        """Tagek feltöltése – felülírás nélkül. (A megerősítés a Tag nézetben van.)"""
        root = self.root
        remote = git_ops.remote_name(root) if root else None
        if remote is None or not names:
            return
        if self.busy:
            self.flash("Már fut egy GitHub-művelet – a tag a következő ⇅ Szinkronizálással megy fel")
            return

        def done(ok, out):
            if ok:
                git_tags.mark_pushed(root, names)
                self.flash("Feltöltve a GitHubra: " + ", ".join(names))
            else:
                self._remote_failed("A tag feltöltése nem sikerült", out)

        self._run_remote(["push", remote, *git_tags.push_refs(names)], "tagek feltöltése…", done)

    def delete_remote_tag(self, name: str) -> None:
        root = self.root
        remote = git_ops.remote_name(root) if root else None
        if remote is None or self.busy:
            return

        def done(ok, out):
            if ok:
                git_tags.mark_deleted(root, name)
                self.flash(f"Törölve a GitHubról: {name}")
            else:
                self._remote_failed("Törlés a GitHubról nem sikerült", out)

        self._run_remote(["push", remote, "--delete", f"refs/tags/{name}"], "tag törlése…", done)

    def _run_remote(self, args: list[str], busy_text: str, done) -> None:
        """Hálózati git-művelet a háttérben (a felület nem akad meg); done(ok, kimenet)."""
        if self._remote_job is not None:
            return
        process = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        for key, value in git_ops.REMOTE_ENV.items():
            env.insert(key, value)
        process.setProcessEnvironment(env)
        process.setProgram("git")
        if args and args[0] in ("fetch", "push", "pull"):
            # Nem terminálban a git magától nem ír százalékot – így a folyamatjelző látja
            args = [args[0], "--progress", *args[1:]]
        process.setArguments(["-C", str(self.root), *args])
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        chunks: list[bytes] = []

        def read_output():
            data = bytes(process.readAllStandardOutput())
            chunks.append(data)
            progress = git_ops.parse_progress(data.decode("utf-8", "replace"))
            if progress:
                self.remote_progress(*progress)

        process.readyReadStandardOutput.connect(read_output)

        def finished(code, _status):
            try:
                chunks.append(bytes(process.readAllStandardOutput()))
            except RuntimeError:
                return  # a program bezárult, miközben a git még futott – nincs már kinek jelezni
            output = git_ops.strip_progress(b"".join(chunks).decode("utf-8", "replace"))
            self._remote_job = None
            process.deleteLater()
            self.remote_busy(None)  # ha a done újabb műveletet indít, az újra bekapcsolja
            done(code == 0, output)
            self.refresh()
            self.tags_changed()

        process.finished.connect(finished)
        self._remote_job = process
        self.remote_label.setText(f"<b>GitHub</b>: {busy_text}")
        for button in (self.sync_button, self.fetch_button, self.pull_button, self.push_button,
                       self.setup_button):
            button.setEnabled(False)
        self.remote_busy(busy_text)
        process.start()

    def _remote_failed(self, title: str, output: str) -> None:
        advice = git_ops.explain_remote_error(output)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(title)
        box.setText(advice or "A git hibát jelzett.")
        box.setDetailedText(output)
        setup = None
        if git_ops.is_auth_error(output) or "repository not found" in output.lower():
            setup = box.addButton("Beállítás lépésről lépésre…", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if setup is not None and box.clickedButton() is setup:
            self.open_github_setup()

    def open_github_page(self) -> None:
        """A projekt GitHub-oldala a böngészőben (ha nincs ilyen tároló: github.com)."""
        remote = git_ops.remote_name(self.root) if self.root else None
        url = git_ops.remote_url(self.root, remote) if remote else ""
        page = github_setup.parse_github_url(url) if url else None
        open_url(f"https://github.com/{page[0]}/{page[1]}" if page else "https://github.com")

    def open_github_setup(self) -> None:
        """GitHubra tétel / SSH-beállítás ablak (ui/github_setup.py)."""
        if self.root is None or self._remote_job is not None:
            return
        dialog = github_setup.GitHubSetupDialog(self, self.root)
        dialog.exec()
        if dialog.changed:
            self.flash("GitHub: a távoli tároló beállítva")
            self.after_change("GitHub: a távoli tároló beállítva")
        self.refresh()

    def _fill_more_menu(self, menu: QMenu) -> None:
        """▾ menü: előbb az eltérések (mi jönne le / menne fel, ágonként – kattintásra
        commitonként, összehasonlítással), alatta az áganként működő Letöltés / Frissítés / Feltöltés."""
        menu.clear()
        root = self.root
        remote = git_ops.remote_name(root) if root else None
        if root is not None and remote is not None:
            title = menu.addAction("Szinkronizálás előtt – mi jönne le / menne fel:")
            title.setEnabled(False)
            items = [i for i in git_ops.sync_plan(root, remote)
                     if i.action in ("pull", "push", "diverged", "new_local", "new_remote")]
            for item in items:
                if item.action == "new_local":
                    act = menu.addAction(f"    {item.branch}: új ág, még nincs fent – felmenne")
                    act.setEnabled(False)
                    continue
                if item.action == "new_remote":
                    act = menu.addAction(f"    {item.branch}: csak fent van – lejönne (új helyi ág)")
                    act.setEnabled(False)
                    continue
                marks = " ".join(m for m in (f"↓{item.behind} lejönne" if item.behind else "",
                                             f"↑{item.ahead} felmenne" if item.ahead else "") if m)
                act = menu.addAction(f"ⓘ  {item.branch}: {marks} – commitok megtekintése…")
                act.setToolTip("Commitonként, az előtte / utána állapottal – csak megmutatja, semmit nem tölt le")
                act.triggered.connect(lambda _c=False, b=item.branch, r=remote: self._compare_branch(r, b))
            tags = git_tags.tags(root, with_branches=False)
            for state, text in ((git_tags.REMOTE_ONLY, "lejönne"), (git_tags.LOCAL_ONLY, "felmenne")):
                names = [t.name for t in tags if t.state == state]
                if names:
                    more = f" … (+{len(names) - 3})" if len(names) > 3 else ""
                    act = menu.addAction(f"    🏷 {len(names)} tag {text}: {', '.join(names[:3])}{more}")
                    act.setToolTip("\n".join(names))
                    items.append(act)
            if not items:
                none = menu.addAction("    Nincs eltérés – minden ág és tag egyezik (a legutóbbi letöltés szerint)")
                none.setEnabled(False)
            menu.addSeparator()
        menu.addActions([self.fetch_button, self.pull_button, self.push_button])

    def _compare_branch(self, remote: str, branch: str) -> None:
        if self.root is None:
            return
        from ui.branch_compare import BranchCompareDialog

        BranchCompareDialog(self, self.root, branch, remote).exec()

    def do_sync(self) -> None:
        """⇅ Szinkronizálás: letöltés, majd minden ág: ↓ előrelép / + új helyi pár /
        ⚠ elágazott (a jelenleginél kérdez) / ↑ egyetlen push-sal fel. Felülírás nincs."""
        root = self.root
        remote = git_ops.remote_name(root) if root else None
        if remote is None or not self.before_git():
            return

        def fetched(ok, out):
            if not ok:
                self._remote_failed("Szinkronizálás nem sikerült", out)
                return
            # Ha lefelé is jön valami (csak lefelé, vagy mindkét irányba): előbb egy ablak megmutatja,
            # mi jön le és mi megy fel. Ha csak felfelé van mozgás, nincs ablak (mint eddig).
            down, _up = git_ops.sync_counts(git_ops.sync_plan(root, remote))
            if down:
                from ui.sync_preview import SyncPreviewDialog

                incoming, outgoing = git_ops.sync_commits(root, remote)
                if SyncPreviewDialog(self, root, incoming, outgoing).exec() != QDialog.DialogCode.Accepted:
                    self.refresh()
                    return
            self._sync_after_fetch(root, remote)

        self._run_remote(git_tags.fetch_args(root, remote), "szinkronizálás: letöltés…", fetched)

    def _sync_after_fetch(self, root: Path, remote: str) -> None:
        current = self.branch
        done: list[str] = []
        problems: list[str] = []
        current_changed = False
        for item in git_ops.sync_plan(root, remote):
            ref = f"{remote}/{item.branch}"
            if item.action == "pull":
                ok, out = git_ops.fast_forward_branch(root, item.branch, ref, item.branch == current)
                if ok:
                    done.append(f"↓ {item.branch}: {item.behind} új commit")
                    current_changed |= item.branch == current
                else:
                    problems.append(f"{item.branch}: nem sikerült lehozni – {out}")
            elif item.action == "new_remote":
                ok, out = git_ops.track_remote_branch(root, item.branch, remote)
                if ok:
                    done.append(f"+ {item.branch}: új ág a GitHubról")
                else:
                    problems.append(f"{item.branch}: {out}")
            elif item.action == "diverged" and item.branch != current:
                # Ágváltás nélkül, ha nincs ütközés (git merge-tree); ütközésnél csak jelez
                state, out = git_ops.merge_remote_elsewhere(root, item.branch, ref)
                if state == "ok":
                    done.append(f"⇄ {item.branch}: mindkét gép munkája összefésülve")
                elif state == "conflict":
                    problems.append(
                        f"{item.branch}: mindkét gépen ugyanazt a részt módosítottad (ütközés) – állj rá "
                        f"erre az ágra, és nyomd meg újra a Szinkronizálást.\nÜtköző fájlok:\n{out}"
                    )
                else:
                    problems.append(f"{item.branch}: {out}")
            elif item.action == "diverged":
                reply = QMessageBox.question(
                    self, "Szinkronizálás – mindkét helyen változott",
                    f"A(z) {item.branch} ágon itt {item.ahead}, a GitHubon {item.behind} olyan commit van, "
                    "ami a másikon nincs (pl. két gépen dolgoztál).\n\nBeolvasszam a GitHubos változatot "
                    "ide (merge), és utána feltöltsem? Semmi nem íródik felül; ha ugyanazt a részt "
                    "módosítottad, ütközésként jelzi.",
                )
                if reply != QMessageBox.StandardButton.Yes:
                    problems.append(f"{item.branch}: beolvasztás kihagyva (elágazott)")
                    continue
                state, out = git_ops.merge_remote(root, ref, item.branch)
                if state == "conflict":
                    # Ütközésnél itt megáll: a javítás után újra Szinkronizálás
                    if current_changed or done:
                        self.after_change("Szinkronizálás")
                    self._handle_operation_result(state, out, "")
                    return
                if state == "ok":
                    done.append(f"⇄ {item.branch}: beolvasztva a GitHubos változat")
                    current_changed = True
                else:
                    problems.append(f"{item.branch}: {out}")
        if current_changed:
            self.after_change("Szinkronizálás: a jelenlegi ág frissült")

        # Tagek: a csak fent lévők lejönnek, a csak itt lévők az ágakkal együtt mennek fel.
        # Ha ugyanaz a név két commitra mutat, egyik oldalt sem írja felül – csak jelzi.
        tags = git_tags.tags(root, with_branches=False)
        brought = []
        for tag in tags:
            if tag.state == git_tags.REMOTE_ONLY:
                ok, out = git_tags.add_from_remote(root, tag.name)
                if ok:
                    brought.append(tag.name)
                else:
                    problems.append(f"{tag.name} tag: nem sikerült lehozni – {out}")
            elif tag.state == git_tags.DIFFERENT:
                problems.append(f"{tag.name} tag: itt és a GitHubon más commitra mutat – a Tag nézetben töröld "
                                "a rosszat")
        if brought:
            done.append("↓ tag: " + ", ".join(brought))
        new_tags = [t.name for t in tags if t.state == git_tags.LOCAL_ONLY]

        # Feltöltés: minden ág, amin itt van új (az előző lépések után újraszámolva) – egy push
        to_push = [i.branch for i in git_ops.sync_plan(root, remote) if i.action in ("push", "new_local")]
        if not to_push and not new_tags:
            self._sync_report(done, problems)
            return

        def pushed(ok, out):
            if ok:
                git_tags.mark_pushed(root, new_tags)
                done.append("↑ feltöltve: " + ", ".join(to_push + new_tags))
            else:
                problems.append((git_ops.explain_remote_error(out) or "A feltöltés nem sikerült.") + "\n" + out)
            self._sync_report(done, problems)

        self._run_remote(["push", "-u", remote, *to_push, *git_tags.push_refs(new_tags)], "szinkronizálás: feltöltés…", pushed)

    def _sync_report(self, done: list[str], problems: list[str]) -> None:
        if not problems:
            self.flash("⇅ Szinkronizálva – " + "; ".join(done) if done
                       else "⇅ Minden ág és tag egyezik a GitHubbal ✔")
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Szinkronizálás")
        box.setText(("Kész: " + "; ".join(done) + "\n\n" if done else "") + "Figyelmet kér:\n• "
                    + "\n• ".join(p.splitlines()[0] for p in problems))
        box.setDetailedText("\n\n".join(problems))
        box.exec()

    def do_fetch(self) -> None:
        root = self.root
        remote = git_ops.remote_name(root) if root else None
        if remote is None:
            return

        def done(ok, out):
            if ok:
                self.flash("Letöltve a GitHubról – a helyi ágak nem változtak")
            else:
                self._remote_failed("Letöltés nem sikerült", out)

        self._run_remote(git_tags.fetch_args(root, remote), "letöltés…", done)

    def do_pull(self) -> None:
        """Frissítés: letöltés, majd ha csak fent van új → a helyi ág előrelép; ha mindkét
        helyen van új (elágazott) → rákérdez, és beolvasztja (merge) – felülírás nincs."""
        root, branch = self.root, self.branch
        remote = git_ops.remote_name(root) if root else None
        if remote is None or not branch or not self.before_git():
            return

        def fetched(ok, out):
            if not ok:
                self._remote_failed("Frissítés nem sikerült", out)
                return
            state = git_ops.ahead_behind(root, branch, f"{remote}/{branch}")
            if state is None or state[1] == 0:
                self.flash(f"A GitHubon nincs újabb a(z) {branch} ágban")
                return
            ahead, behind = state
            ref = f"{remote}/{branch}"
            if ahead == 0:
                ok, out = git_ops.fast_forward(root, ref)
                self._result(ok, out, f"Frissítve: {behind} új commit a GitHubról ({branch})")
                return
            reply = QMessageBox.question(
                self, "Frissítés – elágazott",
                f"A(z) {branch} ágon itt {ahead}, a GitHubon {behind} olyan commit van, ami a másikon "
                "nincs (pl. két gépen dolgoztál).\n\nBeolvasszam a GitHubos változatot ide (merge)? "
                "Semmi nem íródik felül; ha ugyanazt a részt módosítottad, ütközésként jelzi.",
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
            state_text, out = git_ops.merge_remote(root, ref, branch)
            self._handle_operation_result(state_text, out, f"Frissítve és beolvasztva: {ref} → {branch}")

        self._run_remote(git_tags.fetch_args(root, remote), "frissítés: letöltés…", fetched)

    def do_push(self) -> None:
        """Feltöltés: csak felülírás nélkül (nincs force push); előtte rákérdez."""
        root, branch = self.root, self.branch
        remote = git_ops.remote_name(root) if root else None
        if remote is None or not branch:
            return
        on_remote = branch in git_ops.remote_branches(root, remote)
        state = git_ops.ahead_behind(root, branch, f"{remote}/{branch}") if on_remote else None
        lines = [f"Cél: {remote} – {git_ops.remote_url(root, remote)}", ""]
        if state is None:
            lines.append(f"A(z) {branch} ág még nincs fent – a feltöltéssel létrejön a GitHubon.")
        else:
            lines.append(f"{state[0]} új commit kerül fel.")
            if state[1]:
                lines.append(f"Figyelem: a GitHubon {state[1]} olyan commit van, ami itt nincs – előbb "
                             "Frissítés kell, különben a GitHub elutasítja.")
        if git_ops.changes(root):
            lines.append("\nA nem commitolt változások NEM kerülnek fel (csak a commitok).")
        lines.append("\nFelülírás (force push) nincs: ami fent van, nem vész el.")
        reply = QMessageBox.question(self, f"Feltöltés a GitHubra: {branch}", "\n".join(lines))
        if reply != QMessageBox.StandardButton.Yes:
            return
        args = ["push"] + ([] if git_ops.has_upstream(root, branch) else ["-u"]) + [remote, branch]

        def done(ok, out):
            if ok:
                self.flash(f"Feltöltve a GitHubra: {branch}")
            else:
                self._remote_failed("Feltöltés nem sikerült", out)

        self._run_remote(args, f"feltöltés ({branch})…", done)

    def _refresh_merge_button(self, root: Path, branches: list[str], steps) -> None:
        """Áthozás gomb: félbemaradt merge-nél a megszakítás; egyébként az út előző
        ágából (ha van új commitja) – a ▾ menüben bármelyik másik helyi ágból."""
        self.merge_menu.clear()
        if git_ops.operation(root):
            unresolved = git_ops.unresolved_files(root)
            source = git_ops.operation_source(root)
            if unresolved:
                self.merge_button.setText(f"Ütközések javítása ({len(unresolved)} fájl)")
                self.merge_button.setToolTip(
                    "Megnyitja az ütköző fájlokat; javítás után a szerkesztő fölötti "
                    "sávban: Elfogad. A ▾ menüben: megszakítás."
                )
            else:
                self.merge_button.setText("✔ Áthozás befejezése (commit)")
                self.merge_button.setToolTip("Minden ütközés feloldva – az áthozás lezárása egy commitban")
            self.merge_button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
            abort = self.merge_menu.addAction(
                "Kiválogatás megszakítása" if git_ops.operation(root) == "pick"
                else "Áthozás megszakítása (git merge --abort)"
            )
            abort.triggered.connect(self.do_abort_merge)
            self.notice.setText(
                f"Áthozás folyamatban: {source} → {self.branch}."
                + (f" Ütköző fájlok: {', '.join(unresolved)}." if unresolved
                   else " Minden ütközés feloldva – befejezheted.")
            )
            self.notice.show()
            self.merge_button.setEnabled(True)
            return

        current = self.branch
        others = [b for b in branches if b != current]
        counts = {b: (git_ops.ahead_count(root, b, current) if current else 0) or 0 for b in others}
        pending = [b for b in others if counts[b]]
        # Az út előző ága (pl. preview-n a dev) – ha van új commitja, az kerül előre
        flow = next((s for s, t, c in steps if t == current and c and s in pending), None)

        # Minden ághoz mindig két lehetőség: Összes (git merge, kérdés nélkül) /
        # Kiválogatás egyesével (cherry-pick, a jelölőnégyzetes ablakkal)
        if flow:
            self._add_merge_actions(self.merge_menu, flow, counts[flow], current)
        rest = [b for b in others if b != flow]
        if flow and rest:
            self.merge_menu.addSeparator()
        for name in rest:
            if counts[name]:
                sub = self.merge_menu.addMenu(f"{name} → {current}   ({counts[name]} új commit)")
                self._add_merge_actions(sub, name, counts[name], current)
            else:
                # Inaktív: a(z) <name> minden commitja már benne van az aktuális ágban
                self.merge_menu.addAction(f"{name}   (nincs új – már áthozva)").setEnabled(False)

        if flow:
            self.merge_button.setText(f"⇣ Áthozás: {flow} ({counts[flow]})")
            self.merge_button.setToolTip(
                f"A(z) {flow} helyi ág {counts[flow]} új commitja hozható át ide. Kattints: "
                "összes (git merge) vagy kiválogatás egyesével (git cherry-pick).\n"
                "Csak a gépen lévő ágak között – a GitHubról nem tölt le, oda nem tölt fel (arra a lenti ⇅ Szinkronizálás való). A szám a valódi új munka: a már átvitt másolatok, az összefésülő és a csak verziót módosító commitok nélkül."
            )
        elif pending:
            self.merge_button.setText("⇣ Helyi áthozás…")
            self.merge_button.setToolTip(
                "Egy másik helyi ág új commitjainak áthozása ide: összes (git merge) vagy "
                "kiválogatás egyesével (git cherry-pick). VSCode: Merge Branch… / Cherry Pick.\n"
                "Csak a gépen lévő ágak között – a GitHubról nem tölt le, oda nem tölt fel (arra a lenti ⇅ Szinkronizálás való). A szám a valódi új munka: a már átvitt másolatok, az összefésülő és a csak verziót módosító commitok nélkül."
            )
        else:
            self.merge_button.setText("⇣ Helyi áthozás")
            self.merge_button.setToolTip(
                f"Minden helyi ág commitjai már benne vannak a(z) {current or '?'} ágban."
            )
        self.merge_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        # Inaktív (szürke), ha egyik ágból sincs mit áthozni
        self.merge_button.setEnabled(bool(pending) and current is not None)

    def _add_merge_actions(self, menu: QMenu, source: str, count: int, target: str) -> None:
        everything = menu.addAction(f"Összes áthozása helyben ({count} commit) – git merge")
        everything.setToolTip(f"A(z) {source} ág minden új commitja egyszerre, egy „Áthozás” commitban")
        everything.triggered.connect(lambda _c=False: self.do_merge(source, pick=False))
        chosen = menu.addAction("Kiválogatás egyesével… – git cherry-pick")
        chosen.setToolTip(f"Jelölőnégyzetes lista: csak a kiválasztott commitok jönnek át ide: {target}")
        chosen.triggered.connect(lambda _c=False: self.do_merge(source, pick=True))
        menu.setToolTipsVisible(True)

    def _refresh_send_button(self, root: Path, branches: list[str]) -> None:
        """Átvitel gomb: a jelenlegi ágból az út következő ágába (ajánlott), bármelyik másikba,
        vagy végig az úton. Félbemaradt áthozásnál rejtve van."""
        self.send_menu.clear()
        current = self.branch
        self.send_button.setVisible(not git_ops.operation(root))
        if not current or git_ops.operation(root):
            self.send_button.setText("⇢ Átvitel")
            self.send_button.setEnabled(False)
            return
        counts = {b: git_ops.ahead_count(root, current, b) or 0 for b in branches if b != current}
        steps = git_ops.send_steps(branches, current)
        flow = steps[0][1] if steps else None
        if flow and counts[flow]:
            self._add_send_actions(self.send_menu, current, flow, counts[flow], " – ajánlott")
        elif flow:
            self.send_menu.addAction(f"{current} → {flow}   (nincs új – már ott van)").setEnabled(False)
        rest = [b for b in counts if b != flow]
        if rest:
            menu = self.send_menu.addMenu("Átvitel másik ágba…")
            for name in rest:
                if counts[name]:
                    sub = menu.addMenu(f"{current} → {name}   ({counts[name]} új commit)")
                    self._add_send_actions(sub, current, name, counts[name])
                else:
                    menu.addAction(f"{name}   (nincs új – már ott van)").setEnabled(False)
            menu.setEnabled(any(counts[b] for b in rest))
        waiting = [git_ops.ahead_count(root, a, b) or 0 for a, b in steps]
        if len(steps) > 1:
            self.send_menu.addSeparator()
            action = self.send_menu.addAction(
                f"⚡ Végig: {' → '.join([current, *(b for _a, b in steps)])}   ({len(steps)} lépésben) – git merge")
            action.setToolTip("Az összes hátralévő lépés egymás után; ütközésnél megáll")
            action.setEnabled(any(waiting))
            action.triggered.connect(lambda _c=False: self.do_send(steps))

        if flow and counts[flow]:
            self.send_button.setText(f"⇢ Átvitel: {current} → {flow} ({counts[flow]})")
        else:
            self.send_button.setText("⇢ Átvitel…")
        possible = any(counts.values()) or any(waiting)
        self.send_button.setEnabled(possible)
        self.send_button.setToolTip(
            f"A(z) {current} ág commitjainak átvitele egy másik helyi ágba, ágváltás nélkül: a munkamappa és a "
            "nyitott fájlok nem változnak.\nCsak a commitolt munka megy át, és csak a gépen – a GitHubra a "
            "⇅ Szinkronizálás tölt fel." if possible
            else f"Minden helyi ág tartalmazza már a(z) {current} ág commitjait.")

    def _add_send_actions(self, menu: QMenu, source: str, target: str, count: int, note: str = "") -> None:
        menu.setToolTipsVisible(True)
        everything = menu.addAction(f"Összes: {source} → {target} ({count} commit) – git merge{note}")
        everything.setToolTip(f"Itt maradsz a(z) {source} ágon; a(z) {target} egy „Áthozás” commitot kap")
        everything.triggered.connect(lambda _c=False: self.do_send([(source, target)]))
        chosen = menu.addAction(f"Kiválogatás egyesével: {source} → {target}… – git cherry-pick")
        chosen.setToolTip(f"Jelölőnégyzetes lista: csak a kiválasztott commitok kerülnek át ide: {target}")
        chosen.triggered.connect(lambda _c=False: self.do_send_pick(source, target))

    def do_send_pick(self, source: str, target: str) -> None:
        """Átvitel kiválogatással (cherry-pick), ágváltás nélkül; ütközésnél a célág nem változik."""
        root = self.root
        if root is None or not self.before_git():
            return
        commits = git_ops.incoming_details(root, source, target)
        if not commits:
            self.flash(f"Nincs mit átvinni: a(z) {target} már tartalmazza a(z) {source} ágat")
            return
        own = [f for f in git_ops.BRANCH_OWN_FILES if (root / f).exists()]
        dialog = MergeDialog(self, source, target, commits, own, sending=True)
        if not dialog.exec() or not dialog.selected:
            return
        state, out = git_ops.pick_into_other(root, dialog.selected, source, target)
        self.refresh()
        if state == "ok":
            self.flash(f"⇢ {out}")
        elif state == "conflict":
            self._send_conflict(source, target, out.splitlines(), [], dialog.selected)
        else:
            QMessageBox.warning(self, "Átvitel", f"Nem sikerült: {source} → {target}\n\n{out or 'Ismeretlen hiba'}")

    def do_send(self, steps: list[tuple[str, str]]) -> None:
        """Átvitel ágváltás nélkül, lépésenként [(forrás, cél), …]; ütközésnél vagy hibánál megáll."""
        root = self.root
        if root is None or not self.before_git():
            return
        done: list[str] = []
        for source, target in steps:
            state, out = git_ops.merge_into_other(root, source, target)
            if state == "ok":
                done.append(f"{source} → {target} ({out} commit)")
            elif state == "conflict":
                self.refresh()
                self._send_conflict(source, target, out.splitlines(), done)
                return
            elif state == "error":
                self.refresh()
                QMessageBox.warning(self, "Átvitel", ("Kész: " + "; ".join(done) + "\n\n" if done else "")
                                    + f"Nem sikerült: {source} → {target}\n\n{out or 'Ismeretlen hiba'}")
                return
        self.refresh()
        if not done:
            self.flash("Nincs mit átvinni – a célág már tartalmazza")
            return
        left = len(git_ops.changes(root))
        self.flash("⇢ Átvitve: " + "; ".join(done)
                   + (f" – {left} nem commitolt változás itt maradt" if left else ""))

    def _send_conflict(self, source: str, target: str, files: list[str], done: list[str],
                       picked: list[str] | None = None) -> None:
        """Ütköző átvitel: a célág nem változott; felajánlja az átváltást és ott a szokásos áthozást
        (picked: kiválogatásnál a kijelölt commitok)."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Átvitel – ütközés")
        box.setText(("Kész: " + "; ".join(done) + "\n\n" if done else "")
                    + f"{source} → {target}: ezek a fájlok mindkét ágon változtak, a git nem tudta "
                    "egyesíteni őket:\n\n" + "\n".join(files))
        box.setInformativeText(f"A(z) {target} ág nem változott. Átváltsak rá, és ott folytassam az áthozást "
                               "a megszokott ütközésjavítóval?")
        go = box.addButton(f"Átváltás: {target}", QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton("Mégse", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        if box.clickedButton() is not go:
            return
        self.switch_branch(target)
        ok, now = run_git(self.root, "symbolic-ref", "--short", "HEAD")
        if ok and now == target:  # az ágváltás megszakítható (pl. nem commitolt változásoknál)
            self.branch = target
            if picked is None:
                self.do_merge(source, pick=False)
            else:
                state, out = git_ops.pick_commits(self.root, picked, source, target)
                self._handle_operation_result(state, out, out)

    def _merge_button_clicked(self) -> None:
        if git_ops.operation(self.root):
            unresolved = git_ops.unresolved_files(self.root)
            if unresolved:
                self.resolve_conflicts(unresolved)
            else:
                self.do_finish_merge()

    def do_merge(self, source: str, pick: bool) -> None:
        """Összes → git merge, kérdés nélkül; kiválogatás → jelölőnégyzetes ablak, cherry-pick."""
        root, target = self.root, self.branch
        if root is None or not target or not self.before_git():
            return
        if not pick:
            count = git_ops.ahead_count(root, source, target) or 0
            state, out = git_ops.merge_into_current(root, source, target)
            self._handle_operation_result(state, out, f"Áthozva: {source} → {target} ({count} commit)")
            return
        commits = git_ops.incoming_details(root, source, target)
        if not commits:
            self.flash(f"Nincs mit áthozni: a(z) {target} már tartalmazza a(z) {source} ágat")
            return
        own = [f for f in git_ops.BRANCH_OWN_FILES if (root / f).exists()]
        dialog = MergeDialog(self, source, target, commits, own)
        if dialog.exec() and dialog.selected:
            state, out = git_ops.pick_commits(root, dialog.selected, source, target)
            self._handle_operation_result(state, out, out)

    def _handle_operation_result(self, state: str, out: str, success: str) -> None:
        """Áthozás / kiválogatás eredménye: kész, nincs mit, ütközés vagy hiba."""
        if state == "ok":
            self.clear_message()
            self._result(True, "", success)
        elif state == "uptodate":
            self.flash(out)
        elif state == "conflict":
            self._show_conflict(out.splitlines())
        else:
            self._result(False, out, "")

    def _show_conflict(self, files: list[str]) -> None:
        source = git_ops.operation_source(self.root)
        picking = git_ops.operation(self.root) == "pick"
        self.title_edit.setText(f"Áthozás: {source} → {self.branch}")
        self.after_change(f"Áthozás ütközéssel: {source} → {self.branch}")
        self.refresh()
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Áthozás – ütközés")
        box.setText("Ezek a fájlok mindkét ágon változtak, a git nem tudta egyesíteni őket:\n\n"
                    + "\n".join(files))
        box.setInformativeText(
            "<b>Javítás</b>: megnyitja a fájlokat; a <tt>&lt;&lt;&lt;&lt;&lt;&lt;&lt;</tt> / "
            "<tt>=======</tt> / <tt>&gt;&gt;&gt;&gt;&gt;&gt;&gt;</tt> jelek mutatják a két "
            "változatot. Rendezd, majd a szerkesztő fölötti sávban <b>Elfogad</b> – az "
            "utolsó fájl után az áthozás magától folytatódik / befejeződik.<br><br>"
            + ("<b>Megszakítás</b>: minden visszaáll a kiválogatás előtti állapotra "
               "(a már átvitt commitok is)." if picking else
               "<b>Megszakítás</b> (git merge --abort): minden visszaáll az áthozás előtti állapotra.")
        )
        fix = box.addButton("Javítás", QMessageBox.ButtonRole.AcceptRole)
        abort = box.addButton("Megszakítás", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Később", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(fix)
        box.exec()
        if box.clickedButton() is fix:
            self.resolve_conflicts(files)
        elif box.clickedButton() is abort:
            self.do_abort_merge()

    def do_finish_merge(self) -> None:
        if not self.before_git():
            return
        state, out = git_ops.finish_operation(self.root)
        self._handle_operation_result(state, out, out)

    def do_abort_merge(self) -> None:
        if not self.before_git():
            return
        picking = git_ops.operation(self.root) == "pick"
        reply = QMessageBox.question(
            self, "Áthozás megszakítása",
            ("Megszakítsam a félbemaradt kiválogatást?\n\nMinden visszaáll a kiválogatás "
             "előtti állapotra (a már átvitt commitok is)." if picking else
             "Megszakítsam a félbemaradt áthozást? (git merge --abort)\n\n"
             "Minden visszaáll az áthozás előtti állapotra."),
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        ok, out = git_ops.abort_operation(self.root)
        if ok:
            self.clear_message()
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

    # ---------------------------------------------------------- ✨ AI

    def _ai_diff(self) -> tuple[str, bool] | None:
        paths = self._checked_paths()
        if self.root is None or not paths:
            self.flash("Nincs kipipált változás")
            return None
        return ai.checked_diff(self.root, paths)

    def suggest_message(self) -> None:
        """✨ Commit üzenet: a kipipált változások diffje + a korábbi commitok stílusa."""
        if self._message_job is not None and self._message_job.running:
            return
        found = self._ai_diff()
        if found is None:
            return
        diff, truncated = found
        if not ai.confirm(self, "Commit üzenet javaslat",
                          f"A {len(self._checked_paths())} kipipált fájl változásai alapján."):
            return
        job = ai.ClaudeJob(self)
        job.done.connect(self._message_ready)
        job.failed.connect(self._message_failed)
        self._message_job = job
        self.suggest_button.setText("…")
        self.suggest_button.setEnabled(False)
        self.flash("✨ Claude írja a commit üzenetet…")
        job.start(ai.commit_prompt(diff, ai.recent_subjects(self.root), truncated))

    def _message_ready(self, answer: str) -> None:
        self.suggest_button.setText("✨")
        self.suggest_button.setEnabled(True)
        title, body = ai.split_commit_message(answer)
        if not title:
            self.flash("Claude nem adott használható üzenetet")
            return
        if self.title_edit.text().strip() or self.message.toPlainText().strip():
            answer_box = QMessageBox.question(
                self, "Commit üzenet javaslat",
                f"A Cím / Leírás mezőben már van szöveg. Lecseréljem a javaslatra?\n\n{title}",
            )
            if answer_box != QMessageBox.StandardButton.Yes:
                return
        self.set_title(title)
        self.message.setPlainText(body)
        self.title_edit.setFocus()
        self.flash("✨ Javaslat kitöltve – nézd át, írd át, ha kell, és Commit")

    def _message_failed(self, message: str, details: str) -> None:
        self.suggest_button.setText("✨")
        self.suggest_button.setEnabled(True)
        QMessageBox.warning(self, "Commit üzenet javaslat", message + (f"\n\n{details[:800]}" if details else ""))

    def _fill_review_menu(self) -> None:
        menu = self.review_menu
        menu.clear()
        current = self.current_file()
        single = menu.addAction(f"Csak az aktív fájl: {current}" if current else "Csak az aktív fájl (nincs megnyitva)")
        single.setToolTip("A szerkesztőben nyitott fájl: ha változott, a változásai, különben az egész "
                          "fájl. Gyors (~15 mp).")
        single.setEnabled(bool(current))
        single.triggered.connect(lambda: self.review_file(current))
        paths = self._checked_paths()
        whole = menu.addAction(f"Teljes projekt – a kipipált változások ({len(paths)} fájl)")
        whole.setToolTip("Commit előtti teljes átnézés: minden kipipált változás egyben. Sok "
                         "változásnál 1–2 perc is lehet.")
        whole.setEnabled(bool(paths))
        whole.triggered.connect(self.review_changes)

    def review_changes(self) -> None:
        """✨ Ellenőrzés: a kipipált változások diffje (a jobb oldali AI-panelen)."""
        found = self._ai_diff()
        if found is None:
            return
        diff, truncated = found
        added, removed = ai.change_size(diff)
        files = len(self._checked_paths())
        slow = " Nagy változásnál ez 1–2 perc is lehet." if added + removed > 400 else ""
        self.ai_review(
            "✨ Ellenőrzés commit előtt",
            ai.review_prompt(diff, truncated),
            f"{files} kipipált fájl, +{added} / −{removed} sor.{slow}",
        )

    def review_file(self, rel_path: str | None) -> None:
        """✨ Ellenőrzés: egyetlen fájl – ha változott, a változásai; különben az egész fájl."""
        if not rel_path or self.root is None:
            return
        changed = {c.path for c in git_ops.changes(self.root)}
        if rel_path in changed:
            diff, truncated = ai.checked_diff(self.root, [rel_path])
            added, removed = ai.change_size(diff)
            self.ai_review(f"✨ Ellenőrzés – {rel_path} (változásai)", ai.review_prompt(diff, truncated),
                           f"{rel_path}: +{added} / −{removed} sor változás.")
            return
        try:
            text = (self.root / rel_path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            self.flash("A fájl nem olvasható")
            return
        self.ai_review(f"✨ Ellenőrzés – {rel_path}", ai.file_review_prompt(rel_path, text),
                       f"{rel_path}: a teljes fájl ({len(text.splitlines())} sor), nem változott.")

    def _update_type_gate(self) -> None:
        """Típus kiválasztása előtt a Cím és a Leírás zárolt (ha a beállítás be van kapcsolva).
        Automatikus cím (Áthozás: …) vagy már kitöltött cím (✨ javaslat) esetén nem zárol."""
        use = commit_types.types_enabled()
        self.type_box.setVisible(use)
        free = (not use or bool(self.type_box.currentData())
                or commit_types.is_exempt(self.title_edit.text())
                or bool(commit_types.split_type(self.title_edit.text())[0]))
        for field in (self.title_edit, self.message):
            field.setEnabled(self._is_repo and free)
        self.type_box.setEnabled(self._is_repo)

    def set_title(self, title: str) -> None:
        """Cím beállítása kívülről: egy „feat: …” előtag a legördülőbe kerül."""
        kind, rest = commit_types.split_type(title)
        if kind in commit_types.KEYS and commit_types.types_enabled():
            self.type_box.setCurrentIndex(self.type_box.findData(kind))
            self.title_edit.setText(rest)
        else:  # „feat!: …” (törés) vagy kikapcsolt beállítás: a cím egészben marad
            self.title_edit.setText(title)

    def clear_message(self) -> None:
        self.title_edit.clear()
        self.message.clear()
        self.type_box.setCurrentIndex(0)

    def commit_message(self) -> str:
        """Típus + cím + (üres sor) + leírás – a git commitüzenet szokásos felépítése."""
        title = self.title_edit.text().strip()
        kind = self.type_box.currentData() if commit_types.types_enabled() else ""
        if kind and not commit_types.split_type(title)[0]:
            title = f"{kind}: {title}"
        body = self.message.toPlainText().strip()
        return f"{title}\n\n{body}" if body else title

    def do_commit(self):
        if git_ops.operation(self.root) == "pick":
            # Kiválogatás közben a commit az eredeti címmel/leírással megy, és folytatódik a sor
            self.do_finish_merge()
            return
        if (commit_types.types_enabled() and not self.type_box.currentData()
                and not commit_types.is_exempt(self.title_edit.text())
                and not commit_types.split_type(self.title_edit.text())[0]):
            self.type_box.setFocus()
            self.flash("Előbb válaszd ki a commit típusát (feat, fix, docs, refactor, chore)")
            return
        if not self.title_edit.text().strip():
            self.title_edit.setFocus()
            self.flash("A commit címe kötelező")
            return
        message = self.commit_message()
        paths = self._checked_paths()
        if not paths:
            self.flash("Nincs kipipált változás")
            return
        if not self.before_git():
            return
        marked = [p for p in paths if git_ops.file_has_markers(self.root, p)]
        if marked:
            QMessageBox.warning(
                self, "Ütközésjelek a fájlban",
                "Ezekben még vannak <<<<<<< / >>>>>>> ütközésjelek, így nem commitolom őket:\n\n"
                + "\n".join(marked) + "\n\nJavítsd őket (Ütközések javítása), vagy vedd ki a pipát.",
            )
            return
        ok, out = git_ops.commit(self.root, message, paths)
        if ok:
            self.clear_message()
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
        root = self.root
        old_path = change.old_path or change.path
        status = {"?": "A"}.get(change.status, change.status if change.status in "ADR" else "M")

        def load(_f):
            full = root / change.path
            try:
                new = full.read_text(encoding="utf-8", errors="replace") if full.is_file() else None
            except OSError:
                new = None
            return git_ops.file_at(root, "HEAD", old_path), new

        ChangesDialog(
            self, f"Változások – {change.path}", git_ops.working_diff(root, change.path),
            [git_ops.FileChange(status, change.path, old_path)], load,
            "Utolsó commit (HEAD)", "Munkamappa (mentett állapot)", start_on_compare=True,
        ).exec()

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
        menu.addAction("Összes változás félretétele (stash)…").triggered.connect(self._stash_all)
        menu.exec(self.changes.viewport().mapToGlobal(pos))

    # ------------------------------------------------- félretett változások (stash)

    def _refresh_stashes(self, root: Path) -> None:
        entries = git_ops.stash_list(root)
        self.stashes.clear()
        for entry in entries:
            here = "" if entry.branch == self.branch else f"  [{entry.branch}]"
            item = QTreeWidgetItem([f"{entry.message}{here}", entry.when])
            item.setData(0, STASH_ROLE, entry)
            item.setToolTip(0, f"{entry.ref} – {entry.message}\nÁg: {entry.branch} · {entry.when}\n"
                               "Dupla klikk: megtekintés · jobb klikk: visszaállítás, eldobás")
            if entry.branch != self.branch:
                item.setForeground(0, color("placeholder"))
            self.stashes.addTopLevelItem(item)
        self.stash_label.setText(f"Félretett változások ({len(entries)})" if entries
                                 else "Félretett változások – nincs")
        if entries:
            self.stashes.setCurrentItem(self.stashes.topLevelItem(0))
        else:
            hint = QTreeWidgetItem(["Nincs félretett változás", ""])
            hint.setToolTip(0, "Félretétel: Változások → jobb klikk → Összes változás félretétele…")
            hint.setFlags(Qt.ItemFlag.NoItemFlags)
            hint.setForeground(0, color("placeholder"))
            self.stashes.addTopLevelItem(hint)
        # Legalább 3 sor (vagy ha kevesebb bejegyzés van, annyi – üresen 1) mindig látsszon
        row = self.stashes.sizeHintForRow(0) or self.fontMetrics().height() + 4
        self.stashes.setMinimumHeight(max(1, min(len(entries), 3)) * row + 2 * self.stashes.frameWidth() + 2)
        self._update_stash_buttons()

    def _selected_stash(self):
        item = self.stashes.currentItem()
        return item.data(0, STASH_ROLE) if item is not None else None

    def _update_stash_buttons(self) -> None:
        selected = self._selected_stash() is not None
        self.stash_restore_button.setEnabled(selected)
        self.stash_drop_button.setEnabled(selected)

    def _restore_selected_stash(self, keep: bool) -> None:
        entry = self._selected_stash()
        if entry is not None:
            self._restore_stash(entry, keep)

    def _drop_selected_stash(self) -> None:
        entry = self._selected_stash()
        if entry is not None:
            self._drop_stash(entry)

    def _stash_menu(self, pos) -> None:
        item = self.stashes.itemAt(pos)
        entry = item.data(0, STASH_ROLE) if item is not None else None
        if entry is None:  # üres lista (tájékoztató sor)
            return
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        menu.addAction("Megtekintés…").triggered.connect(lambda: self._show_stash(entry))
        menu.addSeparator()
        pop = menu.addAction("Visszaállítás")
        pop.setToolTip("git stash pop – a változások visszakerülnek a munkamappába, és a bejegyzés "
                       "kikerül a listából (ütközésnél megmarad)")
        pop.triggered.connect(lambda: self._restore_stash(entry, keep=False))
        apply = menu.addAction("Visszaállítás, de a listában is megmarad")
        apply.setToolTip("git stash apply – visszakerül a munkamappába, a félretett példány is megmarad")
        apply.triggered.connect(lambda: self._restore_stash(entry, keep=True))
        menu.addSeparator()
        menu.addAction("Eldobás…").triggered.connect(lambda: self._drop_stash(entry))
        menu.exec(self.stashes.viewport().mapToGlobal(pos))

    def _show_stash(self, entry) -> None:
        if entry is None or self.root is None:
            return
        ChangesDialog(self, f"Félretett változások – {entry.ref}",
                      **git_ops.stash_content(self.root, entry), start_on_compare=False).exec()

    def _restore_stash(self, entry, keep: bool) -> None:
        if self.root is None or not self.before_git():
            return
        if entry.branch != self.branch:
            reply = QMessageBox.question(
                self, "Visszaállítás másik ágra",
                f"Ezt a(z) {entry.branch} ágon tették félre, most a(z) {self.branch or '?'} ágon vagy.\n\n"
                "Ide állítsam vissza? (Ha az ottani munka volt, előbb válts át arra az ágra.)",
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        state, out = git_ops.stash_restore(self.root, entry.sha, keep)
        if state == "conflict":
            QMessageBox.warning(
                self, "Visszaállítás – ütközés",
                "A félretett változások ütköznek a mostaniakkal. Az ütköző fájlokba <<<<<<< / >>>>>>> "
                "jelek kerültek – javítsd őket (Git panel). A félretett példány megmaradt a listában.\n\n"
                + out,
            )
            self.after_change("Félretett változások visszaállítva – ütközéssel")
            self.refresh()
            return
        if state == "error":
            QMessageBox.warning(
                self, "Visszaállítás nem sikerült",
                "A git nem tudta visszaállítani. Gyakori ok: ugyanezek a fájlok most is módosítva "
                "vannak – előbb commitold vagy tedd félre őket.\n\n" + out,
            )
            return
        self._result(True, "", "Félretett változások visszaállítva" + (" (a listában is megmaradt)" if keep else ""))

    def _drop_stash(self, entry) -> None:
        if self.root is None:
            return
        files = git_ops.stash_content(self.root, entry)["files"]
        names = "\n".join(f"  {f.path}" for f in files[:12]) + (f"\n  … és még {len(files) - 12}" if len(files) > 12 else "")
        reply = QMessageBox.warning(
            self, "Félretett változások eldobása",
            f"{entry.message} ({entry.branch}, {entry.when}) – {len(files)} fájl:\n{names}\n\n"
            "Végleg eldobjam? Ez nem vonható vissza.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        ok, out = git_ops.stash_drop(self.root, entry.sha)
        if ok:
            self.flash("Félretett változások eldobva")
        else:
            QMessageBox.warning(self, "Eldobás nem sikerült", out)
        self.refresh()

    def _stash_all(self) -> None:
        if self.root is None or not git_ops.changes(self.root) or not self.before_git():
            return
        message, ok = QInputDialog.getText(
            self, "Változások félretétele",
            "Minden nem commitolt változás (az új fájlokkal együtt) félrekerül, a munkamappa "
            "tiszta lesz. Később a Félretett változások listából visszaállítható.\n\n"
            "Rövid megjegyzés (nem kötelező):",
        )
        if not ok:
            return
        ok, out = git_ops.stash_push(self.root, message.strip() or f"félretéve: {self.branch or '?'}")
        self._result(ok, out, "Változások félretéve")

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

    def open_graph(self) -> None:
        """Commit-gráf külön, nem modális ablakban (egy példány; újranyitva frissül)."""
        if self.root is None or not (self.root / ".git").exists():
            self.flash("Ez a projekt nem git repó")
            return
        dialog = getattr(self, "_graph_dialog", None)
        if dialog is None or dialog._root != self.root:
            dialog = self._graph_dialog = CommitGraphDialog(self.window(), self.root)
        else:
            dialog.reload()
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _show_commit(self, sha: str):
        ChangesDialog(self, f"Commit {sha[:7]}", **commit_content(self.root, sha)).exec()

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
        menu.addAction("Tag ide…").triggered.connect(lambda: self.new_tag(sha))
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
