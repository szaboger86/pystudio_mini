# ui/new_project.py
# -----------------

"""
Fájl → Új projekt… – új projektmappa kezdőfájlokkal és git-repóval; kérésre egyből a
GitHubon is (a tároló létrehozása böngésző nélkül, a GitHub API-n át).

    ┌ Új projekt ─────────────────────────────────────────────────────────┐
    │ Projekt neve:  [ Filmek Adatbázis                    ]               │
    │ Projekt helye: [ ~/Projects                          ] [Tallózás…]   │
    │ → ~/Projects/Filmek Adatbázis                                        │
    │ ☑ Feltöltés GitHubra   ☑ privát                                      │
    │   Tároló: Filmek-Adatbazis – ágak: main, dev                         │
    │ ▒▒▒▒▒▒ Tároló létrehozása a GitHubon…                                │
    │                                          [Mégse]  [Létrehozás]       │
    └──────────────────────────────────────────────────────────────────────┘

A projekt mappája: hely / név. Tartalma: readme.md, .gitignore, main.py, app_version.py
(0.1.0); git-repó, első commit a main ágon, mellé dev ág (ez lesz kiválasztva).

GitHubbal a sorrend: 1. tároló létrehozása (token – ha foglalt a név, még semmi nem
készült el), 2. a helyi projekt, 3. összekötés (git@github.com:… – SSH) és feltöltés
(main, dev). Ha a feltöltés nem sikerül (pl. nincs SSH-kulcs), a projekt és a tároló
megmarad: Git panel → GitHubra tétel befejezi.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QCompleter,
    QDialog,
    QFileDialog,
    QFileSystemModel,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui import git_ops, github_api
from ui.desktop import open_url
from ui.git import GIT, run_git
from ui.github_setup import repo_name_for
from ui.progress_widgets import ClassicProgress, KnightRiderBar
from ui.settings import app_settings, progress_style
from ui.theme import color

DIR_KEY = "new_project/dir"
GITHUB_KEY = "new_project/github"
PRIVATE_KEY = "new_project/private"
BRANCHES = ("main", "dev")  # main: az első commit; dev: ezen folyik a munka
WORK_BRANCH = "dev"

GITIGNORE = """\
# Python
__pycache__/
*.py[cod]
*.egg-info/
.pytest_cache/
.ruff_cache/

# Virtuális környezet
venv/
.venv/

# Build
build/
dist/

# Szerkesztő / rendszer
.pystudio/
.vscode/
.idea/
*.swp
.DS_Store
"""

APP_VERSION_PY = '''\
# Az ág identitása – ágonként (main / preview / dev) eltérő értékek.
# Merge-nél (dev -> preview -> main) ennek a fájlnak a CÉLÁG szerinti változata marad meg.

APP_NAME = "{name}"
APP_VERSION = "0.1.0"
APP_CHANNEL = "Fejlesztői verzió"
'''

MAIN_PY = '''\
"""{name}"""

from app_version import APP_NAME, APP_VERSION


def main() -> None:
    print(f"{{APP_NAME}} {{APP_VERSION}}")


if __name__ == "__main__":
    main()
'''

README_MD = "# {name}\n\n"


def _tilde(path: Path) -> str:
    try:
        return "~/" + str(path.relative_to(Path.home()))
    except ValueError:
        return str(path)


def _expand(text: str) -> Path:
    return Path(text.strip()).expanduser()


def name_problem(name: str) -> str:
    """Üres szöveg, ha a név jó mappanévnek; különben a hiba."""
    if not name:
        return "Add meg a projekt nevét."
    if "/" in name or name in (".", ".."):
        return "A név nem tartalmazhat / jelet."
    if name.startswith("."):
        return "A név ne ponttal kezdődjön (rejtett mappa lenne)."
    return ""


def git_identity_missing() -> bool:
    """Nincs beállítva a commit szerzője (git config user.name / user.email)."""
    home = Path.home()
    return not (run_git(home, "config", "user.name")[0] and run_git(home, "config", "user.email")[0])


def create_local_project(folder: Path, name: str) -> tuple[bool, str]:
    """Mappa, kezdőfájlok, git init, első commit (main), dev ág kiválasztva."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        files = {
            "readme.md": README_MD.format(name=name),
            ".gitignore": GITIGNORE,
            "main.py": MAIN_PY.format(name=name),
            "app_version.py": APP_VERSION_PY.format(name=name.replace('"', "'")),
        }
        for file_name, text in files.items():
            target = folder / file_name
            if not target.exists():
                target.write_text(text, encoding="utf-8")
    except OSError as exc:
        return False, f"A mappa / fájlok létrehozása nem sikerült: {exc}"
    steps = (
        ("init", "-b", BRANCHES[0]),
        ("add", "-A"),
        ("commit", "-m", "Új projekt"),
        ("branch", WORK_BRANCH),
        ("switch", WORK_BRANCH),
    )
    for args in steps:
        ok, output = run_git(folder, *args)
        if not ok:
            return False, f"git {args[0]}: {output}"
    return True, ""


class NewProjectDialog(QDialog):
    """Eredmény: self.result_path – az elkészült projekt mappája (megnyitandó)."""

    def __init__(self, parent: QWidget | None, recent: list[Path]) -> None:
        super().__init__(parent)
        self.result_path: Path | None = None
        self._creator: github_api.RepoCreator | None = None
        self._job: QProcess | None = None
        self._repo: github_api.Repo | None = None
        self._busy_now = False
        settings = app_settings()
        saved = str(settings.value(DIR_KEY, ""))
        start_dir = Path(saved) if saved and Path(saved).is_dir() else github_api.default_clone_dir(recent)

        self.setWindowTitle("Új projekt")
        self.setMinimumWidth(640)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(8)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("pl. Filmek Adatbázis")
        self.name_edit.textChanged.connect(self._update)
        grid.addWidget(QLabel("Projekt neve:"), 0, 0)
        grid.addWidget(self.name_edit, 0, 1, 1, 2)
        self.dir_edit = QLineEdit(_tilde(start_dir))
        self.dir_edit.setToolTip("Ebbe a mappába kerül a projekt saját almappája (megjegyzi)")
        model = QFileSystemModel(self.dir_edit)
        model.setFilter(model.filter() & ~model.filter().Files)
        model.setRootPath(str(Path.home()))
        self.dir_edit.setCompleter(QCompleter(model, self.dir_edit))
        self.dir_edit.textChanged.connect(self._update)
        browse = QPushButton("Tallózás…")
        browse.clicked.connect(self._choose_dir)
        grid.addWidget(QLabel("Projekt helye:"), 1, 0)
        grid.addWidget(self.dir_edit, 1, 1)
        grid.addWidget(browse, 1, 2)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)
        self.dest_label = QLabel()
        self.dest_label.setTextFormat(Qt.TextFormat.RichText)
        self.dest_label.setWordWrap(True)
        layout.addWidget(self.dest_label)

        # --- GitHub
        row = QHBoxLayout()
        self.github_check = QCheckBox("Feltöltés GitHubra")
        self.github_check.setToolTip(
            "A tárolót a program hozza létre a GitHubon (böngésző nélkül), összeköti a projekttel, "
            "és feltölti – utána rögtön megy a ⇅ Szinkronizálás"
        )
        self.github_check.setChecked(str(settings.value(GITHUB_KEY, "false")) == "true")
        self.github_check.toggled.connect(self._update)
        self.private_check = QCheckBox("privát")
        self.private_check.setToolTip("Privát: csak te látod. Később a GitHubon átállítható.")
        self.private_check.setChecked(str(settings.value(PRIVATE_KEY, "true")) == "true")
        row.addWidget(self.github_check)
        row.addWidget(self.private_check)
        row.addStretch(1)
        layout.addLayout(row)
        self.repo_label = QLabel()
        self.repo_label.setTextFormat(Qt.TextFormat.RichText)
        self.repo_label.setWordWrap(True)
        self.repo_label.setContentsMargins(22, 0, 0, 0)
        layout.addWidget(self.repo_label)

        # Token (csak ha még nincs, vagy kevés a joga)
        self.token_box = QWidget()
        token_layout = QVBoxLayout(self.token_box)
        token_layout.setContentsMargins(22, 4, 0, 4)
        self.token_text = QLabel(
            "A tároló létrehozásához egy GitHub-<b>token</b> kell (egyszer, gépenként – ugyanaz, "
            "amivel a Projekt letöltése a GitHubról ablak is listáz)." + github_api.TOKEN_STEPS_HTML
        )
        self.token_text.setWordWrap(True)
        self.token_text.setTextFormat(Qt.TextFormat.RichText)
        token_layout.addWidget(self.token_text)
        token_row = QHBoxLayout()
        open_button = QPushButton("Token létrehozása ↗")
        open_button.clicked.connect(lambda: open_url(github_api.new_token_page()))
        self.token_edit = QLineEdit()
        self.token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_edit.setPlaceholderText("github_pat_…  (beillesztés: Ctrl+V)")
        self.token_edit.textChanged.connect(self._update)
        token_row.addWidget(open_button)
        token_row.addWidget(self.token_edit, 1)
        token_layout.addLayout(token_row)
        layout.addWidget(self.token_box)

        # --- üzenet, háttérmunka, gombok
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.RichText)
        self.status.linkActivated.connect(open_url)
        layout.addWidget(self.status)
        busy_row = QHBoxLayout()
        busy_row.setContentsMargins(0, 0, 0, 0)
        self.busy_bar = KnightRiderBar() if progress_style() == "knightrider" else ClassicProgress()
        self.busy_label = QLabel()
        busy_row.addWidget(self.busy_bar)
        busy_row.addWidget(self.busy_label, 1)
        self.busy_box = QWidget()
        self.busy_box.setLayout(busy_row)
        self.busy_box.hide()
        layout.addWidget(self.busy_box)
        layout.addStretch(1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_button = QPushButton("Mégse")
        self.cancel_button.clicked.connect(self.reject)
        self.ok_button = QPushButton("Létrehozás")
        self.ok_button.setDefault(True)
        self.ok_button.clicked.connect(self._create)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.ok_button)
        layout.addLayout(buttons)
        self.finished.connect(self._stop)

        self._show_token = not github_api.load_token()
        self._update()
        self.name_edit.setFocus()

    # ------------------------------------------------------------ felület

    def _name(self) -> str:
        return self.name_edit.text().strip()

    def _target(self) -> Path:
        return _expand(self.dir_edit.text()) / self._name()

    def _repo_name(self) -> str:
        return repo_name_for(self._name())

    def _say(self, kind: str, html: str) -> None:
        key = {"error": "diag-error", "ok": "menu-header"}.get(kind)
        self.status.setText(f"<span style='color:{color(key).name()}'>{html}</span>" if key else html)

    def _problem(self) -> str:
        """Ami miatt még nem lehet létrehozni (üres: mehet)."""
        name = self._name()
        problem = name_problem(name)
        if problem:
            return problem
        if not self.dir_edit.text().strip():
            return "Add meg, hova kerüljön a projekt."
        target = self._target()
        if target.exists() and (not target.is_dir() or any(target.iterdir())):
            return f"Már van ilyen: {_tilde(target)} – válassz másik nevet."
        needs_token = self.github_check.isChecked() and self._show_token
        if needs_token and not github_api.looks_like_token(self.token_edit.text()):
            return "Illeszd be a tokent (github_pat_… kezdetű)."
        return ""

    def _update(self, *_args) -> None:
        if self._busy_now or self.result_path is not None:
            return
        github = self.github_check.isChecked()
        self.private_check.setEnabled(github)
        self.repo_label.setVisible(github)
        self.token_box.setVisible(github and self._show_token)
        name = self._name()
        self.dest_label.setText(f"→ <b>{_tilde(self._target())}</b>" if name else "")
        if github:
            self.repo_label.setText(
                f"Tároló a GitHubon: <b>{self._repo_name() if name else '…'}</b> – "
                f"feltöltött ágak: {', '.join(BRANCHES)}"
            )
        problem = self._problem()
        self.ok_button.setEnabled(not problem)
        # Üres névnél még ne legyen piros szöveg
        self._say("error" if name else "info", problem if problem and name else "")
        self.adjustSize()

    def _choose_dir(self) -> None:
        start = _expand(self.dir_edit.text())
        folder = QFileDialog.getExistingDirectory(
            self, "Hova kerüljön a projekt?", str(start if start.is_dir() else Path.home()),
            QFileDialog.Option(0),
        )
        if folder:
            self.dir_edit.setText(_tilde(Path(folder)))

    def _busy(self, text: str | None) -> None:
        self._busy_now = text is not None
        for widget in (self.name_edit, self.dir_edit, self.github_check, self.private_check,
                       self.token_box, self.ok_button):
            widget.setEnabled(not self._busy_now)
        if text is None:
            self.busy_bar.stop()
            self.busy_box.hide()
            return
        self.busy_label.setText(text)
        self.busy_bar.set_percent(None)
        self.busy_bar.start()
        self.busy_box.show()

    # ------------------------------------------------------------ létrehozás

    def _create(self) -> None:
        problem = self._problem()
        if problem:
            self._say("error", problem)
            return
        if GIT is None:
            self._say("error", "A git nincs telepítve (Debian: sudo apt install git).")
            return
        if git_identity_missing():
            self._say("error",
                      "A gitben nincs beállítva a commit szerzője. Terminálban, egyszer:<br>"
                      "<code>git config --global user.name \"Név\"</code><br>"
                      "<code>git config --global user.email \"cím@példa.hu\"</code>")
            return
        settings = app_settings()
        settings.setValue(DIR_KEY, str(_expand(self.dir_edit.text())))
        settings.setValue(GITHUB_KEY, "true" if self.github_check.isChecked() else "false")
        settings.setValue(PRIVATE_KEY, "true" if self.private_check.isChecked() else "false")
        if not self.github_check.isChecked():
            self._create_local()
            return
        if self._show_token:
            github_api.save_token(self.token_edit.text())
            self.token_edit.clear()
            self._show_token = False
        self._busy(f"Tároló létrehozása a GitHubon: {self._repo_name()}…")
        self._say("info", "")
        # Szülő nélkül: ha közben bezárják az ablakot, a háttérszál még biztonságosan jelezhet
        self._creator = github_api.RepoCreator()
        self._creator.finished.connect(self._repo_created)
        self._creator.start(github_api.load_token(), self._repo_name(),
                            self.private_check.isChecked(), f"{self._name()} – PyStudio Mini projekt")

    def _repo_created(self, repo, error: str, auth_error: bool) -> None:
        self._creator = None
        self._busy(None)
        if repo is None:
            if auth_error:
                self._show_token = True  # új token beillesztése (vagy a régi bővítése után újra)
            self._update()
            self._say("error", error)
            return
        self._repo = repo
        self._create_local()

    def _create_local(self) -> None:
        target = self._target()
        ok, error = create_local_project(target, self._name())
        if not ok:
            extra = (f"<br>A GitHubon a tároló elkészült (<a href='{self._repo.html_url}'>"
                     f"{self._repo.full_name} ↗</a>) – üres, törölhető vagy később összeköthető."
                     if self._repo else "")
            self._say("error", error + extra)
            return
        if self._repo is None:
            self._finish(target)
            return
        ok, output = run_git(target, "remote", "add", "origin", self._repo.ssh_url)
        if not ok:
            self._push_failed(target, output)
            return
        self._push(target)

    def _push(self, target: Path) -> None:
        self._busy(f"Feltöltés: {', '.join(BRANCHES)} → {self._repo.full_name}…")
        process = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        for key, value in git_ops.REMOTE_ENV.items():
            env.insert(key, value)
        process.setProcessEnvironment(env)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.setStandardInputFile(QProcess.nullDevice())

        def finished(code, _status):
            output = bytes(process.readAllStandardOutput()).decode("utf-8", "replace").strip()
            self._job = None
            process.deleteLater()
            self._busy(None)
            if code == 0:
                # Egy körrel később: a QProcess előbb fejezze be a saját finished jelzését.
                # Ha itt rögtön bezárjuk az ablakot (accept), a deleteLater-rel együtt a
                # PySide összeomlik (szegmentálási hiba a projekt megnyitása után).
                QTimer.singleShot(0, lambda: self._finish(target))
            else:
                self._push_failed(target, output)

        def failed(error):
            if error == QProcess.ProcessError.FailedToStart:
                self._job = None
                self._busy(None)
                self._push_failed(target, "A git nem indítható.")

        process.finished.connect(finished)
        process.errorOccurred.connect(failed)
        self._job = process
        process.start(GIT, ["-C", str(target), "push", "-u", "origin", *BRANCHES])

    def _push_failed(self, target: Path, output: str) -> None:
        """A projekt és a tároló megvan, csak a feltöltés nem ment: megnyitható, a varázsló befejezi."""
        self.result_path = target
        advice = git_ops.explain_remote_error(output)
        self._say("error",
                  f"A projekt elkészült, a GitHubon a tároló is (<a href='{self._repo.html_url}'>"
                  f"{self._repo.full_name} ↗</a>), de a feltöltés nem sikerült. "
                  f"{advice}<br>Megnyitás után: Git panel → <b>GitHubra tétel</b> (SSH-kulcs, "
                  f"belépés) – az befejezi.<br><small>{output}</small>")
        for widget in (self.name_edit, self.dir_edit, self.github_check, self.private_check, self.token_box):
            widget.setEnabled(False)
        self.ok_button.setText("Megnyitás")
        self.ok_button.setEnabled(True)
        self.ok_button.clicked.disconnect()
        self.ok_button.clicked.connect(self.accept)
        self.cancel_button.setText("Bezárás")

    def _finish(self, target: Path) -> None:
        self.result_path = target
        self.accept()

    def _stop(self, *_args) -> None:
        if self._creator is not None:
            self._creator.finished.disconnect()
            self._creator = None
        if self._job is not None:
            self._job.blockSignals(True)
            self._job.kill()
            self._job.waitForFinished(500)
            self._job = None
