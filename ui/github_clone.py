# ui/github_clone.py
# ------------------

"""
Fájl → Projekt letöltése a GitHubról… – a GitHubon lévő tárolók listájából választva.

    ┌ Projekt letöltése a GitHubról ─────────────────────────────────────────┐
    │ [ Szűrés…                         ] ☑ Csak ami itt még nincs  [↻] [⚙ ▾] │
    │  Név                    Láthatóság  Módosítva   Ezen a gépen           │
    │  ☑ Build-GUI            nyilvános   tegnap      —                       │
    │  ☑ Filmek-Adatbazis     nyilvános   ma          ⚠ … nincs összekötve    │
    │    pystudio_mini        nyilvános   ma          ✔ ~/Projects/…          │
    │ Hova: [ ~/Projects                                ] [Tallózás…]         │
    │ → ~/Projects/Build-GUI                                                  │
    │ ☑ Összes kijelölése              ☑ Megnyitás letöltés után              │
    │ ▒▒▒▒▒▒ 1/2: Letöltés: Build-GUI…  letöltés 45%                          │
    │                                   [Mégse]  [⇣ Letöltés (2)]             │
    └────────────────────────────────────────────────────────────────────────┘

Első használatkor (nincs token) előbb a token-oldal jön: lépések, „Token létrehozása ↗”
(a GitHub oldala előre kitöltve), beillesztés, mentés. A token csak a listához kell;
a letöltés (git clone) SSH-kulccsal megy, a címe git@github.com:… lesz – így utána a
⇅ Szinkronizálás rögtön működik.

Több tároló is kipipálható (Összes kijelölése): egymás után töltődnek le; ami a gépen
már megvan, nem pipálható (dupla kattintás: megnyitás). Azonos nevű, de GitHub-cím
nélküli helyi tárolónál letöltés helyett összekötés (remote + fetch).
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QCompleter,
    QDialog,
    QFileDialog,
    QFileSystemModel,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QStackedWidget,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui import git_ops, github_api
from ui.desktop import open_url
from ui.git import run_git
from ui.progress_widgets import ClassicProgress, KnightRiderBar
from ui.settings import app_settings, progress_style
from ui.theme import color

REPO_ROLE = Qt.ItemDataRole.UserRole
CLONE_DIR_KEY = "github/clone_dir"
OPEN_AFTER_KEY = "github/open_after_clone"
TOKEN_PAGE, LIST_PAGE = 0, 1


def _tilde(path: Path) -> str:
    try:
        return "~/" + str(path.relative_to(Path.home()))
    except ValueError:
        return str(path)


def _expand(text: str) -> Path:
    return Path(text.strip()).expanduser()


class GitHubCloneDialog(QDialog):
    """Eredmény: self.result_paths – a letöltött / összekötött projektek mappái;
    self.open_after – meg kell-e nyitni őket (alul a jelölőnégyzet)."""

    SCOPE_HINT = (
        "Hiányzik egy tároló? A token csak azokat látja, amiket létrehozáskor megadtál. "
        f"<a href='{github_api.TOKEN_LIST_PAGE}'>Token beállításai a GitHubon ↗</a> → a token → "
        "<b>Edit</b> → <i>Repository access</i>: <b>All repositories</b> + <i>Repository permissions</i>: "
        "<b>Metadata → Read-only</b> (jog nélkül a GitHub visszaállítja Public-ra) → <b>Update</b>, utána ↻."
    )

    def __init__(self, parent: QWidget | None, recent: list[Path]) -> None:
        super().__init__(parent)
        self.result_paths: list[Path] = []
        self.open_after = True
        self.repos: list[github_api.Repo] = []
        self._recent = recent
        self._local: dict[str, Path] = {}
        self._unlinked: dict[str, Path] = {}  # azonos nevű helyi tároló GitHub-cím nélkül
        self._checked: set[str] = set()  # kipipált tárolók (kulcs) – szűrésen át is megmarad
        self._me = ""  # a leggyakoribb tulajdonos (a saját tárolóknál nem írjuk ki)
        self._job: QProcess | None = None
        self._fetcher: github_api.RepoFetcher | None = None
        self._queue: list[github_api.Repo] = []
        self._queue_total = 0
        self._errors: list[str] = []
        saved = str(app_settings().value(CLONE_DIR_KEY, ""))
        self.clone_dir = Path(saved) if saved and Path(saved).is_dir() else github_api.default_clone_dir(recent)

        self.setWindowTitle("Projekt letöltése a GitHubról")
        self.resize(780, 580)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(8)
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.stack.addWidget(self._build_token_page())
        self.stack.addWidget(self._build_list_page())

        # --- háttérmunka (lista lekérése / letöltés) + gombok
        busy_row = QHBoxLayout()
        self.busy_bar = KnightRiderBar() if progress_style() == "knightrider" else ClassicProgress()
        self.busy_label = QLabel()
        busy_row.addWidget(self.busy_bar)
        busy_row.addWidget(self.busy_label, 1)
        self.busy_box = QWidget()
        self.busy_box.setLayout(busy_row)
        busy_row.setContentsMargins(0, 0, 0, 0)
        self.busy_box.hide()
        layout.addWidget(self.busy_box)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_button = QPushButton("Mégse")
        self.cancel_button.clicked.connect(self.reject)
        self.ok_button = QPushButton("⇣ Letöltés")
        self.ok_button.setDefault(True)
        self.ok_button.clicked.connect(self._accept_selected)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.ok_button)
        layout.addLayout(buttons)
        self.finished.connect(self._stop)

        if github_api.load_token():
            self._show_list()
        else:
            self._show_token_page()

    # ------------------------------------------------------------ token oldal

    def _build_token_page(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(10)
        title = QLabel("GitHub-hozzáférés a tárolók listájához")
        font = title.font()
        font.setPointSizeF(font.pointSizeF() * 1.3)
        font.setBold(True)
        title.setFont(font)
        box.addWidget(title)
        text = QLabel(
            "A privát tárolóid listáját a GitHub csak egy <b>tokennel</b> adja ki. Ez csak "
            "<b>olvasásra</b> jó: látja a tárolók nevét, de írni, törölni nem tud. Egyszer kell, "
            "gépenként. (A letöltés maga az SSH-kulccsal megy, mint a Szinkronizálás.)"
            "<ol>"
            "<li><b>Token létrehozása ↗</b> – a GitHub oldala nyílik meg, a név már kitöltve.</li>"
            "<li>Ott: <b>Expiration</b> – ameddig szeretnéd (pl. <i>No expiration</i> vagy 1 év); "
            "<b>Repository access</b>: <i>All repositories</i>; lejjebb <b>Permissions → "
            "Repository permissions</b>: <i>Metadata</i> → <b>Read-only</b> (ha nem választható "
            "külön: <i>Contents</i> → <i>Read-only</i>). <b>Fontos:</b> jogosultság nélkül a GitHub "
            "az <i>All repositories</i>-t visszaállítja <i>Public repositories</i>-ra, és akkor a "
            "privát tárolók nem látszanak.</li>"
            "<li>Lent: <b>Generate token</b>, majd a <code>github_pat_…</code> kezdetű szöveg "
            "másolása (a GitHub csak egyszer mutatja meg).</li>"
            "<li>Beillesztés ide, <b>Mentés és listázás</b>.</li></ol>"
        )
        text.setWordWrap(True)
        text.setTextFormat(Qt.TextFormat.RichText)
        box.addWidget(text)
        open_button = QPushButton("Token létrehozása ↗")
        open_button.clicked.connect(lambda: open_url(github_api.new_token_page()))
        row = QHBoxLayout()
        row.addWidget(open_button)
        row.addStretch(1)
        box.addLayout(row)
        self.token_edit = QLineEdit()
        self.token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_edit.setPlaceholderText("github_pat_…  (beillesztés: Ctrl+V)")
        self.token_edit.textChanged.connect(self._token_changed)
        self.token_edit.returnPressed.connect(self._save_token)
        box.addWidget(self.token_edit)
        self.token_status = QLabel()
        self.token_status.setWordWrap(True)
        self.token_status.setTextFormat(Qt.TextFormat.RichText)
        box.addWidget(self.token_status)
        note = QLabel(
            f"Helye: {_tilde(github_api.token_path())} – csak te olvashatod. Törölni a lista "
            "ablakában lehet (⚙ → Token törlése), a GitHubon pedig: Settings → Developer settings → "
            "Personal access tokens."
        )
        note.setWordWrap(True)
        note.setObjectName("settingsDescriptionLabel")
        box.addWidget(note)
        box.addStretch(1)
        return page

    def _show_token_page(self, message: str = "") -> None:
        self.stack.setCurrentIndex(TOKEN_PAGE)
        self.token_edit.clear()
        self.token_status.setText(
            f"<span style='color:{color('diag-error').name()}'>{message}</span>" if message else ""
        )
        self.ok_button.setText("Mentés és listázás")
        self._token_changed()
        self.token_edit.setFocus()

    def _token_changed(self, *_args) -> None:
        if self.stack.currentIndex() == TOKEN_PAGE:
            self.ok_button.setEnabled(github_api.looks_like_token(self.token_edit.text()))

    def _save_token(self) -> None:
        token = self.token_edit.text().strip()
        if not github_api.looks_like_token(token):
            self.token_status.setText("Ez nem tűnik GitHub-tokennek (github_pat_… kezdetű kell).")
            return
        github_api.save_token(token)
        self.token_edit.clear()
        self._show_list()


    # ------------------------------------------------------------ lista oldal

    def _build_list_page(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        top = QHBoxLayout()
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("Szűrés név vagy leírás szerint…")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.textChanged.connect(self._fill)
        self.missing_check = QCheckBox("Csak ami itt még nincs")
        self.missing_check.toggled.connect(self._fill)
        refresh = QToolButton()
        refresh.setText("↻")
        refresh.setToolTip("Lista frissítése a GitHubról")
        refresh.clicked.connect(self._show_list)
        self.token_button = QToolButton()
        self.token_button.setText("⚙")
        self.token_button.setToolTip("Token")
        self.token_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.token_button)
        menu.addAction("Token cseréje…", lambda: self._show_token_page())
        menu.addAction("Token törlése (ezen a gépen)", self._delete_token)
        menu.addAction("Tokenek a GitHubon ↗", lambda: open_url(github_api.TOKEN_LIST_PAGE))
        self.token_button.setMenu(menu)
        top.addWidget(self.filter_edit, 1)
        top.addWidget(self.missing_check)
        top.addWidget(refresh)
        top.addWidget(self.token_button)
        box.addLayout(top)

        self.tree = QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setAllColumnsShowFocus(True)
        self.tree.setHeaderLabels(["Név", "Láthatóság", "Módosítva", "Ezen a gépen"])
        header = self.tree.header()
        header.setStretchLastSection(True)
        for col in range(3):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.currentItemChanged.connect(lambda *_a: self._update_target())
        self.tree.itemChanged.connect(self._item_changed)
        self.tree.itemDoubleClicked.connect(self._double_clicked)
        box.addWidget(self.tree, 1)
        # A leggyakoribb félreállítás: a token csak kiválasztott / nyilvános tárolókat lát
        self.scope_hint = QLabel(self.SCOPE_HINT)
        self.scope_hint.setWordWrap(True)
        self.scope_hint.setTextFormat(Qt.TextFormat.RichText)
        self.scope_hint.setObjectName("settingsDescriptionLabel")
        self.scope_hint.linkActivated.connect(open_url)
        box.addWidget(self.scope_hint)

        # Hova: mindig látszik és szerkeszthető (kiegészítéssel); Tallózás… ugyanide ír
        dest = QHBoxLayout()
        dest.addWidget(QLabel("Hova:"))
        self.dir_edit = QLineEdit(_tilde(self.clone_dir))
        self.dir_edit.setToolTip("Ebbe a mappába kerülnek a letöltött projektek (megjegyzi). "
                                 "Ha még nincs ilyen mappa, letöltéskor létrejön.")
        model = QFileSystemModel(self.dir_edit)
        model.setFilter(model.filter() & ~model.filter().Files)
        model.setRootPath(str(Path.home()))
        completer = QCompleter(model, self.dir_edit)
        self.dir_edit.setCompleter(completer)
        self.dir_edit.textEdited.connect(self._dir_edited)
        self.dir_button = QPushButton("Tallózás…")
        self.dir_button.clicked.connect(self._choose_dir)
        dest.addWidget(self.dir_edit, 1)
        dest.addWidget(self.dir_button)
        box.addLayout(dest)
        self.dest_label = QLabel()
        self.dest_label.setTextFormat(Qt.TextFormat.RichText)
        self.dest_label.setWordWrap(True)
        box.addWidget(self.dest_label)

        bottom = QHBoxLayout()
        self.all_check = QCheckBox("Összes kijelölése")
        self.all_check.setToolTip("A listában látható összes letölthető / összeköthető tároló")
        self.all_check.clicked.connect(self._select_all)
        self.open_check = QCheckBox("Megnyitás letöltés után")
        self.open_check.setToolTip("Bekapcsolva a letöltött projektek meg is nyílnak (projektenként egy ablak)")
        self.open_check.setChecked(str(app_settings().value(OPEN_AFTER_KEY, "true")) == "true")
        self.open_check.toggled.connect(lambda on: app_settings().setValue(OPEN_AFTER_KEY, "true" if on else "false"))
        bottom.addWidget(self.all_check)
        bottom.addStretch(1)
        bottom.addWidget(self.open_check)
        box.addLayout(bottom)
        return page

    def _show_list(self) -> None:
        token = github_api.load_token()
        if not token:
            self._show_token_page()
            return
        self.stack.setCurrentIndex(LIST_PAGE)
        self.ok_button.setEnabled(False)
        self._busy("A tárolók listája a GitHubról…")
        # Szülő nélkül: ha közben bezárják az ablakot, a háttérszál még biztonságosan jelezhet
        self._fetcher = github_api.RepoFetcher()
        self._fetcher.finished.connect(self._listed)
        self._fetcher.start(token)

    def _scan_local(self) -> None:
        folders = [self.clone_dir, *self._recent, *(p.parent for p in self._recent)]
        folders = list(dict.fromkeys(folders))
        self._local = github_api.local_clones(folders)
        self._unlinked = github_api.local_unlinked(folders)

    def _listed(self, repos, error: str, auth_error: bool) -> None:
        self._fetcher = None
        self._busy(None)
        if repos is None:
            if auth_error:
                self._show_token_page(error)
            else:
                self.tree.clear()
                self.dest_label.setText(f"<span style='color:{color('diag-error').name()}'>{error}</span>")
            return
        self.repos = repos
        # Csak nyilvános jött vissza: a token szinte biztosan „Public repositories” beállítású
        if repos and not any(r.private for r in repos):
            self.scope_hint.setText(self.SCOPE_HINT + "<br><i>Most minden látható tároló nyilvános – "
                                    "ha van privát is, és nem látszik, a token csak a nyilvánosakat "
                                    "látja (a GitHubon: All repositories + Metadata: Read-only jogosultság).</i>")
        else:
            self.scope_hint.setText(self.SCOPE_HINT)
        owners = Counter(r.owner.lower() for r in repos)
        self._me = owners.most_common(1)[0][0] if owners else ""
        self._scan_local()
        self._checked &= {r.key for r in repos if self._actionable(r)}
        # Ha van olyan, ami még nincs a gépen: alapból csak azokat mutatja
        missing = [r for r in repos if r.key not in self._local]
        self.missing_check.blockSignals(True)
        self.missing_check.setChecked(bool(missing))
        self.missing_check.setText(f"Csak ami itt még nincs ({len(missing)})")
        self.missing_check.blockSignals(False)
        self._fill()

    def _unlinked_for(self, repo: github_api.Repo) -> Path | None:
        if repo.key in self._local:
            return None
        return self._unlinked.get(repo.name.lower())

    def _actionable(self, repo: github_api.Repo) -> bool:
        """Letölthető vagy összeköthető (ami már össze van kötve, az nem)."""
        return repo.key not in self._local

    def _fill(self, *_args) -> None:
        current = self._selected()
        self.tree.blockSignals(True)
        self.tree.clear()
        needle = self.filter_edit.text().strip().lower()
        only_missing = self.missing_check.isChecked()
        dim = color("placeholder")
        for repo in self.repos:
            here = self._local.get(repo.key)
            unlinked = self._unlinked_for(repo)
            if only_missing and here is not None:
                continue
            if needle and needle not in repo.full_name.lower() and needle not in repo.description.lower():
                continue
            name = repo.name if repo.owner.lower() == self._me else repo.full_name
            if repo.archived:
                name += "  (archivált)"
            item = QTreeWidgetItem([
                name,
                "privát" if repo.private else "nyilvános",
                github_api.relative_age(repo.updated),
                f"✔ {_tilde(here)}" if here else
                f"⚠ {_tilde(unlinked)} – nincs összekötve" if unlinked else "—",
            ])
            item.setData(0, REPO_ROLE, repo)
            tip = repo.full_name + (f"\n{repo.description}" if repo.description else "")
            for col in range(4):
                item.setToolTip(col, tip)
            if here is not None:
                # Már megvan: nem pipálható (dupla kattintás: megnyitás)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
                for col in range(4):
                    item.setForeground(col, dim)
                item.setToolTip(0, tip + "\nMár megvan ezen a gépen – dupla kattintás: megnyitás")
            else:
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(0, Qt.CheckState.Checked if repo.key in self._checked
                                   else Qt.CheckState.Unchecked)
                if unlinked is not None:
                    item.setForeground(3, color("diag-warning"))
                    item.setToolTip(3, "Ezen a gépen van egy példánya, de nincs összekötve a GitHubbal")
            self.tree.addTopLevelItem(item)
            if current is not None and repo.key == current.key:
                self.tree.setCurrentItem(item)
        if self.tree.currentItem() is None and self.tree.topLevelItemCount():
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self.tree.blockSignals(False)
        self._update_target()

    def _visible_actionable(self) -> list[github_api.Repo]:
        repos = []
        for i in range(self.tree.topLevelItemCount()):
            repo = self.tree.topLevelItem(i).data(0, REPO_ROLE)
            if self._actionable(repo):
                repos.append(repo)
        return repos

    def _item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if column != 0:
            return
        repo = item.data(0, REPO_ROLE)
        if item.checkState(0) == Qt.CheckState.Checked:
            self._checked.add(repo.key)
        else:
            self._checked.discard(repo.key)
        self._update_target()

    def _select_all(self, on: bool) -> None:
        keys = {r.key for r in self._visible_actionable()}
        self._checked = (self._checked | keys) if on else (self._checked - keys)
        self._fill()

    def _double_clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        repo = item.data(0, REPO_ROLE)
        here = self._local.get(repo.key)
        if here is not None and self._job is None:
            self.result_paths = [here]
            self.open_after = True
            self.accept()
        elif self._actionable(repo):
            item.setCheckState(0, Qt.CheckState.Unchecked if item.checkState(0) == Qt.CheckState.Checked
                               else Qt.CheckState.Checked)

    def _selected(self) -> github_api.Repo | None:
        item = self.tree.currentItem() if hasattr(self, "tree") else None
        return item.data(0, REPO_ROLE) if item is not None else None

    def _chosen(self) -> list[github_api.Repo]:
        """A kipipáltak (a lista sorrendjében); ha nincs pipa: a kijelölt sor, ha letölthető."""
        chosen = [r for r in self.repos if r.key in self._checked and self._actionable(r)]
        if not chosen:
            repo = self._selected()
            if repo is not None and self._actionable(repo):
                chosen = [repo]
        return chosen

    def _target_for(self, repo: github_api.Repo) -> Path:
        return self.clone_dir / repo.name

    def _update_target(self) -> None:
        if self.stack.currentIndex() != LIST_PAGE:
            return
        busy = self._job is not None or self._fetcher is not None
        visible = self._visible_actionable()
        checked_visible = [r for r in visible if r.key in self._checked]
        self.all_check.setEnabled(bool(visible) and not busy)
        self.all_check.setText(f"Összes kijelölése ({len(visible)})" if visible else "Összes kijelölése")
        self.all_check.setCheckState(
            Qt.CheckState.Checked if visible and len(checked_visible) == len(visible)
            else Qt.CheckState.PartiallyChecked if checked_visible else Qt.CheckState.Unchecked
        )
        chosen = self._chosen()
        current = self._selected()
        if not chosen:
            here = self._local.get(current.key) if current is not None else None
            if here is not None:
                self.dest_label.setText(f"A kijelölt <b>{current.name}</b> már megvan ezen a gépen: "
                                        f"{_tilde(here)} – dupla kattintás: megnyitás.")
                self.ok_button.setText("Megnyitás")
                self.ok_button.setEnabled(not busy)
            else:
                self.dest_label.setText("Pipáld ki, mit szeretnél letölteni." if self.repos else "")
                self.ok_button.setText("⇣ Letöltés")
                self.ok_button.setEnabled(False)
            return
        links = [r for r in chosen if self._unlinked_for(r) is not None]
        clones = [r for r in chosen if r not in links]
        blocked = [r for r in clones if self._target_for(r).exists()]
        parts = []
        if clones:
            names = ", ".join(r.name for r in clones[:4]) + (f" és még {len(clones) - 4}" if len(clones) > 4 else "")
            parts.append(f"Letöltés ide: <b>{_tilde(self.clone_dir)}/</b> – {names}")
        if links:
            parts.append(
                "Összekötés (már megvan itt, GitHub-cím nélkül): " + ", ".join(
                    f"<b>{_tilde(self._unlinked_for(r))}</b>" for r in links)
                + " – beállítja a GitHub-címet és letölti az állapotát, a helyi ágakhoz nem nyúl; utána "
                "⇅ Szinkronizálás."
            )
        if blocked:
            parts.append(f"<span style='color:{color('diag-error').name()}'>Már létezik ilyen nevű mappa "
                         "(nem ez a tároló): " + ", ".join(_tilde(self._target_for(r)) for r in blocked)
                         + " – ezeket kihagyja; válassz másik célmappát.</span>")
        self.dest_label.setText("<br>".join(parts))
        # Vegyes esetben is rövid felirat (a részleteket a fenti sor írja ki)
        verb = "⇄ Összekötés" if links and not clones else "⇣ Letöltés"
        runnable = len(chosen) - len(blocked)
        self.ok_button.setText(f"{verb} ({runnable})" if len(chosen) > 1 else verb)
        self.ok_button.setEnabled(not busy and runnable > 0)

    def _set_clone_dir(self, path: Path, update_edit: bool) -> None:
        self.clone_dir = path
        if update_edit:
            self.dir_edit.setText(_tilde(path))
        if path.is_dir():
            app_settings().setValue(CLONE_DIR_KEY, str(path))
        self._scan_local()
        self._fill()

    def _dir_edited(self, text: str) -> None:
        if text.strip():
            self._set_clone_dir(_expand(text), update_edit=False)

    def _choose_dir(self) -> None:
        start = self.clone_dir if self.clone_dir.is_dir() else Path.home()
        # Saját (Qt-s) választó: a rendszeré (KDE / portál) néha nem a kijelölt mappát adja
        # vissza, vagy üreset – így biztosan az kerül a Hova: mezőbe, amit kiválasztottál
        chosen = QFileDialog.getExistingDirectory(
            self, "Hova kerüljenek a projektek?", str(start),
            QFileDialog.Option.ShowDirsOnly | QFileDialog.Option.DontUseNativeDialog,
        )
        if chosen:
            self._set_clone_dir(Path(chosen), update_edit=True)

    def _delete_token(self) -> None:
        github_api.delete_token()
        self.repos = []
        self.tree.clear()
        self._show_token_page("A token törölve ezen a gépen. (A GitHubon: Tokenek a GitHubon ↗.)")

    # ------------------------------------------------------------ letöltés

    def _accept_selected(self) -> None:
        if self.stack.currentIndex() == TOKEN_PAGE:
            self._save_token()
            return
        if self._job is not None:
            return
        chosen = self._chosen()
        if not chosen:
            current = self._selected()
            here = self._local.get(current.key) if current is not None else None
            if here is not None:
                self.result_paths = [here]
                self.open_after = True
                self.accept()
            return
        self._queue = [r for r in chosen
                       if self._unlinked_for(r) is not None or not self._target_for(r).exists()]
        self._queue_total = len(self._queue)
        self._errors = []
        self.result_paths = []
        self.open_after = self.open_check.isChecked()
        self.clone_dir.mkdir(parents=True, exist_ok=True)
        app_settings().setValue(CLONE_DIR_KEY, str(self.clone_dir))
        self._next_in_queue()

    def _next_in_queue(self) -> None:
        if not self._queue:
            self._queue_done()
            return
        repo = self._queue.pop(0)
        step = f"{self._queue_total - len(self._queue)}/{self._queue_total}: " if self._queue_total > 1 else ""
        unlinked = self._unlinked_for(repo)
        if unlinked is not None:
            ok, names = run_git(unlinked, "remote")
            remote = "origin" if "origin" not in names.split() else "github"
            ok, out = run_git(unlinked, "remote", "add", remote, repo.ssh_url)
            if not ok:
                self._errors.append(f"{repo.name}: {out}")
                self._next_in_queue()
                return
            self._run_git(["-C", str(unlinked), "fetch", "--progress", "--prune", remote],
                          f"{step}Összekötés: {repo.name} – letöltés…", repo, unlinked)
        else:
            target = self._target_for(repo)
            self._run_git(["clone", "--progress", repo.ssh_url, str(target)],
                          f"{step}Letöltés: {repo.name}…", repo, target)

    def _queue_done(self) -> None:
        self._scan_local()
        self._checked -= {k for k in self._checked if k in self._local}
        if not self._errors:
            self.accept()
            return
        # Hiba esetén nyitva marad: a sikeresek kikerültek, a hibák láthatók
        self._fill()
        red = color("diag-error").name()
        done = f"Kész: {len(self.result_paths)}. " if self.result_paths else ""
        self.dest_label.setText(
            f"{done}<span style='color:{red}'>Nem sikerült:</span><br>" + "<br>".join(self._errors)
            + ("<br>A sikeresek a Bezárás / Mégse után is megmaradnak." if self.result_paths else "")
        )
        if self.result_paths:
            self.cancel_button.setText("Bezárás")

    def _run_git(self, args: list[str], label: str, repo: github_api.Repo, result: Path) -> None:
        process = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        for key, value in git_ops.REMOTE_ENV.items():
            env.insert(key, value)
        process.setProcessEnvironment(env)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.setStandardInputFile(QProcess.nullDevice())
        chunks: list[bytes] = []

        def read_output():
            data = bytes(process.readAllStandardOutput())
            chunks.append(data)
            progress = git_ops.parse_progress(data.decode("utf-8", "replace"))
            if progress:
                phase, percent, main = progress
                self.busy_label.setText(f"{label}  {phase} {percent}%")
                if main:
                    self.busy_bar.set_percent(percent)

        def finished(code, _status):
            chunks.append(bytes(process.readAllStandardOutput()))
            output = git_ops.strip_progress(b"".join(chunks).decode("utf-8", "replace"))
            self._job = None
            process.deleteLater()
            if code == 0:
                self.result_paths.append(result)
            else:
                advice = git_ops.explain_remote_error(output)
                self._errors.append(f"<b>{repo.name}</b>: {advice or output.splitlines()[-1] if output else '?'}")
            if self._queue:
                self._next_in_queue()
            else:
                self._busy(None)
                self._queue_done()

        process.readyReadStandardOutput.connect(read_output)
        process.finished.connect(finished)
        self._job = process
        self._busy(label)
        process.start("git", args)

    # ------------------------------------------------------------ közös

    def _busy(self, text: str | None) -> None:
        if text:
            self.busy_label.setText(text)
            self.busy_bar.set_percent(None)
            self.busy_bar.start()
            self.busy_box.show()
        else:
            self.busy_bar.stop()
            self.busy_box.hide()
        busy = text is not None
        for widget in (self.filter_edit, self.missing_check, self.tree, self.dir_edit, self.dir_button,
                       self.token_button, self.all_check, self.open_check):
            widget.setEnabled(not busy)
        self._update_target()
        if busy:
            self.ok_button.setEnabled(False)

    def _stop(self, *_args) -> None:
        self._queue = []
        if self._job is not None:
            self._job.blockSignals(True)
            self._job.kill()
            self._job.waitForFinished(1000)
            self._job = None
        if self._fetcher is not None:
            self._fetcher.blockSignals(True)  # a háttérszál eredménye már nem kell
            self._fetcher = None
