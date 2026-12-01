# ui/github_clone.py
# ------------------

"""
Fájl → Projekt letöltése a GitHubról… – a GitHubon lévő tárolók listájából választva.

    ┌ Projekt letöltése a GitHubról ─────────────────────────────────────────┐
    │ [ Szűrés…                         ] ☑ Csak ami itt még nincs  [↻] [⚙ ▾] │
    │  Név                    Láthatóság  Módosítva   Ezen a gépen           │
    │  Build-GUI              privát      tegnap      —                       │
    │  pystudio_mini          privát      ma          ✔ ~/Projects-helyi/…   │
    │ Hova: ~/Projects-helyi/Build-GUI                     [Másik mappa…]     │
    │ ▒▒▒▒▒▒ letöltés 45%                                                     │
    │                                   [Mégse]  [⇣ Letöltés és megnyitás]    │
    └────────────────────────────────────────────────────────────────────────┘

Első használatkor (nincs token) előbb a token-oldal jön: lépések, „Token létrehozása ↗”
(a GitHub oldala előre kitöltve), beillesztés, mentés. A token csak a listához kell;
a letöltés (git clone) SSH-kulccsal megy, a címe git@github.com:… lesz – így utána a
⇅ Szinkronizálás rögtön működik. Ami már megvan a gépen, annál a gomb: Megnyitás.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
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
TOKEN_PAGE, LIST_PAGE = 0, 1


def _tilde(path: Path) -> str:
    try:
        return "~/" + str(path.relative_to(Path.home()))
    except ValueError:
        return str(path)


class GitHubCloneDialog(QDialog):
    """Eredmény: self.result_path – a letöltött (vagy már meglévő) projekt mappája."""

    SCOPE_HINT = (
        "Hiányzik egy tároló? A token csak azokat látja, amiket létrehozáskor megadtál. "
        f"<a href='{github_api.TOKEN_LIST_PAGE}'>Token beállításai a GitHubon ↗</a> → a token → "
        "<b>Edit</b> → <i>Repository access</i>: <b>All repositories</b> → <b>Update</b>, utána ↻."
    )

    def __init__(self, parent: QWidget | None, recent: list[Path]) -> None:
        super().__init__(parent)
        self.result_path: Path | None = None
        self.repos: list[github_api.Repo] = []
        self._recent = recent
        self._local: dict[str, Path] = {}
        self._unlinked: dict[str, Path] = {}  # azonos nevű helyi tároló GitHub-cím nélkül
        self._me = ""  # a leggyakoribb tulajdonos (a saját tárolóknál nem írjuk ki)
        self._job: QProcess | None = None
        self._fetcher: github_api.RepoFetcher | None = None
        saved = str(app_settings().value(CLONE_DIR_KEY, ""))
        self.clone_dir = Path(saved) if saved and Path(saved).is_dir() else github_api.default_clone_dir(recent)

        self.setWindowTitle("Projekt letöltése a GitHubról")
        self.resize(760, 540)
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
        self.ok_button = QPushButton("⇣ Letöltés és megnyitás")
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
            "<b>Repository access</b>: <i>All repositories</i> (fontos – alapból nem ez van "
            "kijelölve, és akkor csak egy részük látszik). Más jogosultság nem kell "
            "(a <i>Metadata: Read-only</i> magától benne van).</li>"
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
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.currentItemChanged.connect(lambda *_a: self._update_target())
        self.tree.itemDoubleClicked.connect(lambda *_a: self._accept_selected())
        box.addWidget(self.tree, 1)
        # A leggyakoribb félreállítás: a token csak kiválasztott / nyilvános tárolókat lát
        self.scope_hint = QLabel(self.SCOPE_HINT)
        self.scope_hint.setWordWrap(True)
        self.scope_hint.setTextFormat(Qt.TextFormat.RichText)
        self.scope_hint.setObjectName("settingsDescriptionLabel")
        self.scope_hint.linkActivated.connect(open_url)
        box.addWidget(self.scope_hint)

        dest = QHBoxLayout()
        self.dest_label = QLabel()
        self.dest_label.setTextFormat(Qt.TextFormat.RichText)
        self.dest_label.setWordWrap(True)
        self.dir_button = QPushButton("Másik mappa…")
        self.dir_button.setToolTip("Melyik mappába kerüljenek a letöltött projektek (megjegyzi)")
        self.dir_button.clicked.connect(self._choose_dir)
        dest.addWidget(self.dest_label, 1)
        dest.addWidget(self.dir_button)
        box.addLayout(dest)
        return page

    def _show_list(self) -> None:
        token = github_api.load_token()
        if not token:
            self._show_token_page()
            return
        self.stack.setCurrentIndex(LIST_PAGE)
        self.ok_button.setText("⇣ Letöltés és megnyitás")
        self.ok_button.setEnabled(False)
        self._busy("A tárolók listája a GitHubról…")
        # Szülő nélkül: ha közben bezárják az ablakot, a háttérszál még biztonságosan jelezhet
        self._fetcher = github_api.RepoFetcher()
        self._fetcher.finished.connect(self._listed)
        self._fetcher.start(token)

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
            self.scope_hint.setText(
                f"<span style='color:{color('diag-error').name()}'><b>A token csak a nyilvános "
                "tárolóidat látja</b> – a privátok hiányoznak a listából.</span> Javítás: ⚙ → "
                "<b>Token cseréje…</b>, és az új tokennél <i>Repository access</i>: <b>All "
                "repositories</b> (alapból a <i>Public repositories</i> van kijelölve)."
            )
        else:
            self.scope_hint.setText(self.SCOPE_HINT)
        owners = Counter(r.owner.lower() for r in repos)
        self._me = owners.most_common(1)[0][0] if owners else ""
        folders = [self.clone_dir, *self._recent, *(p.parent for p in self._recent)]
        folders = list(dict.fromkeys(folders))
        self._local = github_api.local_clones(folders)
        self._unlinked = github_api.local_unlinked(folders)
        # Ha van olyan, ami még nincs a gépen: alapból csak azokat mutatja
        missing = [r for r in repos if r.key not in self._local]  # az össze nem kötött is ide tartozik
        self.missing_check.blockSignals(True)
        self.missing_check.setChecked(bool(missing))
        self.missing_check.setText(f"Csak ami itt még nincs ({len(missing)})")
        self.missing_check.blockSignals(False)
        self._fill()

    def _unlinked_for(self, repo: github_api.Repo) -> Path | None:
        if repo.key in self._local:
            return None
        return self._unlinked.get(repo.name.lower())

    def _fill(self, *_args) -> None:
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
                for col in range(4):
                    item.setForeground(col, dim)
            elif unlinked is not None:
                item.setForeground(3, color("diag-warning"))
                item.setToolTip(3, "Ezen a gépen van egy példánya, de nincs összekötve a GitHubbal")
            self.tree.addTopLevelItem(item)
        if self.tree.topLevelItemCount():
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self._update_target()

    def _selected(self) -> github_api.Repo | None:
        item = self.tree.currentItem()
        return item.data(0, REPO_ROLE) if item is not None else None

    def _target_for(self, repo: github_api.Repo) -> Path:
        return self.clone_dir / repo.name

    def _update_target(self) -> None:
        if self.stack.currentIndex() != LIST_PAGE:
            return
        repo = self._selected()
        busy = self._job is not None or self._fetcher is not None
        if repo is None:
            self.dest_label.setText(f"Hova: <b>{_tilde(self.clone_dir)}</b>/…" if self.repos
                                    else ("Nincs találat." if self.tree.topLevelItemCount() == 0 and self.repos
                                          else ""))
            self.ok_button.setEnabled(False)
            return
        here = self._local.get(repo.key)
        if here is not None:
            self.dest_label.setText(f"Már megvan ezen a gépen: <b>{_tilde(here)}</b>")
            self.ok_button.setText("Megnyitás")
            self.ok_button.setEnabled(not busy)
            return
        unlinked = self._unlinked_for(repo)
        if unlinked is not None:
            self.dest_label.setText(
                f"Ezen a gépen már van egy példánya: <b>{_tilde(unlinked)}</b>, de nincs összekötve a "
                "GitHubbal. <b>Összekötés</b>: beállítja a GitHub-címet és letölti a GitHub állapotát – "
                "a helyi ágakhoz, fájlokhoz nem nyúl. Utána a Git panelen a <b>⇅ Szinkronizálás</b> hozza "
                "egyformára (ha mindkét helyen változott, beolvasztja; felülírás nincs)."
            )
            self.ok_button.setText("⇄ Összekötés és megnyitás")
            self.ok_button.setEnabled(not busy)
            return
        target = self._target_for(repo)
        self.ok_button.setText("⇣ Letöltés és megnyitás")
        if target.exists():
            self.dest_label.setText(
                f"<span style='color:{color('diag-error').name()}'>A(z) <b>{_tilde(target)}</b> mappa "
                "már létezik (de nem ez a tároló) – válassz másik mappát.</span>"
            )
            self.ok_button.setEnabled(False)
            return
        self.dest_label.setText(f"Hova: <b>{_tilde(target)}</b>")
        self.ok_button.setEnabled(not busy)

    def _choose_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Hova kerüljenek a projektek?", str(self.clone_dir))
        if chosen:
            self.clone_dir = Path(chosen)
            app_settings().setValue(CLONE_DIR_KEY, str(self.clone_dir))
            self._local.update(github_api.local_clones([self.clone_dir]))
            self._fill()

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
        repo = self._selected()
        if repo is None or self._job is not None:
            return
        here = self._local.get(repo.key)
        if here is not None:
            self.result_path = here
            self.accept()
            return
        unlinked = self._unlinked_for(repo)
        if unlinked is not None:
            self._link(repo, unlinked)
            return
        target = self._target_for(repo)
        if target.exists():
            return
        app_settings().setValue(CLONE_DIR_KEY, str(self.clone_dir))
        self._clone(repo, target)

    def _link(self, repo: github_api.Repo, folder: Path) -> None:
        """Meglévő, össze nem kötött helyi tároló: GitHub-cím (origin) + letöltés (fetch)."""
        ok, names = run_git(folder, "remote")
        remote = "origin" if "origin" not in names.split() else "github"
        ok, out = run_git(folder, "remote", "add", remote, repo.ssh_url)
        if not ok:
            self.dest_label.setText(f"<span style='color:{color('diag-error').name()}'>{out}</span>")
            return
        self._run_git(["-C", str(folder), "fetch", "--progress", "--prune", remote],
                      f"Összekötés: {repo.full_name} – letöltés…", folder)

    def _clone(self, repo: github_api.Repo, target: Path) -> None:
        self._run_git(["clone", "--progress", repo.ssh_url, str(target)], f"Letöltés: {repo.full_name}…", target)

    def _run_git(self, args: list[str], label: str, result: Path) -> None:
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
            self._busy(None)
            if code == 0:
                self.result_path = result
                self.accept()
                return
            advice = git_ops.explain_remote_error(output)
            self.dest_label.setText(
                f"<span style='color:{color('diag-error').name()}'>Nem sikerült. "
                f"{advice}</span><br><small>{output}</small>"
            )
            self._update_target()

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
        for widget in (self.filter_edit, self.missing_check, self.tree, self.dir_button, self.token_button):
            widget.setEnabled(not busy)
        self._update_target()
        if busy:
            self.ok_button.setEnabled(False)

    def _stop(self, *_args) -> None:
        if self._job is not None:
            self._job.blockSignals(True)
            self._job.kill()
            self._job.waitForFinished(1000)
            self._job = None
        if self._fetcher is not None:
            self._fetcher.blockSignals(True)  # a háttérszál eredménye már nem kell
            self._fetcher = None
