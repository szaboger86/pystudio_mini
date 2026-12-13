# ui/github_setup.py
# ------------------

"""
GitHubra tétel – varázsló a Git panelről: ha a projektnek még nincs távoli tárolója,
ha a címe nem SSH-s (https://…), vagy ha a GitHub nem engedte be a gépet.

Valódi QWizard (a csomagkészítő varázslóhoz hasonlóan): a lapok QWizardPage-ek, a
Tovább gomb csak akkor aktív, ha a lépés sikerült (isComplete), siker után magától lép.

    ┌ GitHubra tétel – Build-GUI ──────────────────────────────────────────┐
    │ Tároló a GitHubon                                                    │
    │ Ha még nincs, a böngészőben hozod létre …                            │
    │ ┌────────────┐                                                       │
    │ │✔ SSH-kulcs │  szaboger86 / [Build-GUI]  ☑ privát                   │
    │ │✔ Belépés   │  ┏ 👉 Nézd meg a böngészőt! … Create repository … ┓   │
    │ │③ Tároló    │                                                       │
    │ │④ Feltöltés │  ▒▒▒▒▒▒ Várakozás a böngészőre… 0:12 / 5:00           │
    │ │2 / 4 kész  │                                                       │
    │ └────────────┘  [◀ Vissza]               [Mégse]  [Tovább ▶]         │
    └──────────────────────────────────────────────────────────────────────┘

A lépéseket a program ellenőrzi, és ha egy sikerül, magától továbblép:
  1. SSH-kulcs ezen a gépen (ha nincs: létrehozza – ssh-keygen -t ed25519)
  2. Beenged-e a GitHub (ssh -T git@github.com; ha nem: kulcs másolása + a GitHub kulcsoldala)
  3. Tároló: `git ls-remote` – ha nincs, és van GitHub-token (Administration: write), a
     program maga hozza létre (API); különben a kitöltött github.com/new oldal nyílik meg
     a böngészőben, és a program pár másodpercenként ránéz, mikor jött létre
  4. Összekötés (git@github.com:<felhasználó>/<tároló>.git) és a kipipált ágak feltöltése

Jelszó nincs (a token csak a tároló létrehozásához kell, ha van). Felülírás (force push) sincs: ha a GitHubon már van tartalom,
csak összeköt és letölt (utána a Git panelen Frissítés, Feltöltés).
"""

from __future__ import annotations

import getpass
import re
import shutil
import socket
import subprocess
import time
import unicodedata
from pathlib import Path
from urllib.parse import urlencode

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
    QWizard,
    QWizardPage,
)

from ui import git_ops
from ui.desktop import open_url
from ui.git import local_branches, run_git
from ui.theme import color

SSH_DIR = Path.home() / ".ssh"
KEY_NAMES = ("id_ed25519", "id_ecdsa", "id_rsa")  # az ssh alapból ezeket próbálja
KEY_PAGE = "https://github.com/settings/ssh/new"
# Kérdezés nélkül (a program nem tud jelszót / igen-nemet válaszolni); az első
# kapcsolódáskor a GitHub gépkulcsát elfogadja és megjegyzi (~/.ssh/known_hosts).
SSH_OPTIONS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "-o", "StrictHostKeyChecking=accept-new"]

_GITHUB_URL = re.compile(
    r"^(?:https?://(?:[^@/]+@)?github\.com/|ssh://git@github\.com/|git@github\.com:)"
    r"([^/\s]+)/([^/\s]+?)(?:\.git)?/?$"
)
_GREETING = re.compile(r"Hi ([A-Za-z0-9][A-Za-z0-9-]*)!")
POLL_MS = 4000
POLL_LIMIT = 75  # ~5 perc a böngészős létrehozásra


# ------------------------------------------------------------------ segédfüggvények


def find_public_key() -> Path | None:
    for name in KEY_NAMES:
        path = SSH_DIR / f"{name}.pub"
        if path.is_file() and (SSH_DIR / name).is_file():
            return path
    return None


def create_key() -> tuple[bool, str]:
    """Új ed25519 kulcs jelmondat nélkül (~/.ssh/id_ed25519) – meglévőt nem ír felül."""
    if shutil.which("ssh-keygen") is None:
        return False, "Az ssh-keygen nincs telepítve (Debian: sudo apt install openssh-client)."
    key = SSH_DIR / "id_ed25519"
    if key.exists() or key.with_suffix(".pub").exists():
        return False, f"Már van {key} – nem írom felül."
    SSH_DIR.mkdir(mode=0o700, exist_ok=True)
    comment = f"{getpass.getuser()}@{socket.gethostname()}"
    try:
        result = subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", comment, "-f", str(key)],
            capture_output=True, timeout=30, check=False, stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    output = (result.stderr or result.stdout).decode("utf-8", "replace").strip()
    return result.returncode == 0, output


def parse_ssh_greeting(output: str) -> str | None:
    """`ssh -T git@github.com` válaszából a GitHub-felhasználónév (siker esetén)."""
    found = _GREETING.search(output)
    return found.group(1) if found and "successfully authenticated" in output else None


def parse_github_url(url: str) -> tuple[str, str] | None:
    """(tulajdonos, tároló) bármilyen github.com címből (https, ssh)."""
    found = _GITHUB_URL.match(url.strip())
    return (found.group(1), found.group(2)) if found else None


def ssh_url(owner: str, repo: str) -> str:
    return f"git@github.com:{owner}/{repo}.git"


def is_ssh_url(url: str) -> bool:
    return url.startswith(("git@", "ssh://"))


def repo_name_for(folder: str) -> str:
    """Mappanévből GitHub-tárolónév: ékezet nélkül, csak betű, szám, . _ -."""
    plain = unicodedata.normalize("NFKD", folder).encode("ascii", "ignore").decode()
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", plain).strip("-.")
    return name or "projekt"


def is_valid_repo_name(name: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9._-]+", name)) and name not in (".", "..")


def is_valid_owner(owner: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})", owner))


def new_repo_page(owner: str, name: str, private: bool) -> str:
    """A github.com/new oldal kitöltve (név, láthatóság, tulajdonos)."""
    query = {"name": name, "visibility": "private" if private else "public", "owner": owner}
    return "https://github.com/new?" + urlencode(query)


def classify_ls_remote(ok: bool, output: str) -> str:
    """`git ls-remote` eredménye: empty / content / missing / error."""
    if ok:
        return "content" if output.strip() else "empty"
    text = output.lower()
    if "repository not found" in text or "does not appear to be a git repository" in text:
        return "missing"
    return "error"


def default_branches(branches: list[str]) -> list[str]:
    """Alapból feltöltendő ágak: minden helyi ág, kivéve a program mentő ágait."""
    return [b for b in branches if not b.startswith("mentes/")]


def _tilde(path: Path) -> str:
    try:
        return "~/" + str(path.relative_to(Path.home()))
    except ValueError:
        return str(path)



# ------------------------------------------------------------------------- ablak

STEP_TITLES = ("SSH-kulcs", "Belépés", "Tároló", "Feltöltés")
STEP_NUMBERS = "①②③④"
KEY, AUTH, REPO, PUSH, DONE = range(5)  # oldalak (a DONE a záró oldal)
ADVANCE_DELAY_MS = 700  # siker után ennyi idő múlva lép tovább (hogy látszódjon a ✔)


def _rgba(key: str, alpha: int) -> str:
    c = QColor(color(key))
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha})"


class StepHeader(QWidget):
    """Oldalsáv: ✔ SSH-kulcs / ✔ Belépés / ③ Tároló / ④ Feltöltés – a mostani lépés kiemelve."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        column = QVBoxLayout(self)
        column.setContentsMargins(8, 8, 8, 8)
        column.setSpacing(10)
        self.labels: list[QLabel] = []
        for _ in STEP_TITLES:
            label = QLabel()
            label.setTextFormat(Qt.TextFormat.RichText)
            self.labels.append(label)
            column.addWidget(label)
        self.progress = QProgressBar()
        self.progress.setRange(0, len(STEP_TITLES))
        self.progress.setFormat("%v / %m lépés kész")
        self.progress.setMaximumHeight(16)
        column.addSpacing(8)
        column.addWidget(self.progress)
        column.addStretch(1)
        self.setMinimumWidth(150)

    def set_state(self, current: int, done: list[bool], failed: set[int]) -> None:
        accent, dim, error = (color(k).name() for k in ("menu-header", "placeholder", "diag-error"))
        for i, label in enumerate(self.labels):
            mark = "✔" if done[i] else "✖" if i in failed else STEP_NUMBERS[i]
            text = f"{mark} {STEP_TITLES[i]}"
            tint = error if i in failed and not done[i] else accent if (done[i] or i == current) else dim
            label.setText(f"<span style='color:{tint}'>{f'<b>{text}</b>' if i == current else text}</span>")
        self.progress.setValue(sum(done))


class SetupPage(QWizardPage):
    """Egy lap: a tartalmát a GitHubSetupDialog tölti, a Tovább-feltételt is ő dönti el."""

    def __init__(self, wizard: GitHubSetupDialog, page_id: int, title: str, intro: str) -> None:
        super().__init__(wizard)
        self.wiz = wizard
        self.page_id = page_id
        self.setTitle(title)
        if intro:
            self.setSubTitle(intro)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 8, 0, 0)
        self.box.setSpacing(8)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.RichText)
        self.status.setOpenExternalLinks(False)
        self.box.addWidget(self.status)
        # Háttérmunka jelzője (a lap alján)
        self.busy_bar = QProgressBar()
        self.busy_bar.setRange(0, 0)  # ide-oda futó csík: dolgozik / vár
        self.busy_bar.setTextVisible(False)
        self.busy_bar.setMaximumSize(140, 12)
        self.busy_label = QLabel()
        busy_row = QHBoxLayout()
        busy_row.setContentsMargins(0, 0, 0, 0)
        busy_row.addWidget(self.busy_bar)
        busy_row.addWidget(self.busy_label, 1)
        self.busy_widget = QWidget()
        self.busy_widget.setLayout(busy_row)
        self.busy_widget.hide()

    def finish_layout(self) -> None:
        """A lap végére: rugalmas hely, majd a háttérmunka jelzője."""
        self.box.addStretch(1)
        self.box.addWidget(self.busy_widget)

    def initializePage(self) -> None:
        self.wiz.page_shown(self.page_id)

    def isComplete(self) -> bool:
        return self.wiz.page_complete(self.page_id)

    def validatePage(self) -> bool:
        return self.wiz.page_leave(self.page_id)


class GitHubSetupDialog(QWizard):
    """Eredmény: self.changed – True, ha a távoli cím beállt (és feltöltés / letöltés futott)."""

    def __init__(self, parent: QWidget | None, root: Path) -> None:
        super().__init__(parent)
        self.root = root
        self.changed = False
        self.finished_ok = False
        self.username: str | None = None
        self.repo_state: str | None = None  # empty / content / missing / error
        self.key_path: Path | None = None
        self.step_ok = [False] * 4
        self.failed: set[int] = set()
        self._job: QProcess | None = None
        self._creator = None  # github_api.RepoCreator – tároló létrehozása token-nel
        self._busy_text: str | None = None
        self._key_started = False
        self._polls = 0
        self._wait_started = 0.0
        self._remote = git_ops.remote_name(root)
        self._old_url = git_ops.remote_url(root, self._remote) if self._remote else ""
        known = parse_github_url(self._old_url) if self._old_url else None

        self.setObjectName("githubSetupWizard")
        self.setWindowTitle(f"GitHubra tétel – {root.name}")
        self.setWizardStyle(QWizard.WizardStyle.ModernStyle)
        self.setOption(QWizard.WizardOption.NoBackButtonOnLastPage, True)
        self.setOption(QWizard.WizardOption.NoCancelButtonOnLastPage, True)
        self.setButtonText(QWizard.WizardButton.NextButton, "Tovább ▶")
        self.setButtonText(QWizard.WizardButton.BackButton, "◀ Vissza")
        self.setButtonText(QWizard.WizardButton.CancelButton, "Mégse")
        self.setButtonText(QWizard.WizardButton.FinishButton, "Bezárás")
        self.resize(760, 560)

        # --- oldalsáv: lépések + összesített folyamatjelző
        self.header = StepHeader()
        self.setSideWidget(self.header)
        self.pages: list[SetupPage] = []

        # --- 1. SSH-kulcs
        box, self.key_status = self._page(
            KEY, "SSH-kulcs ezen a gépen",
            "A gép egy SSH-kulccsal lép be a GitHubra – jelszó és token nem kell. Gépenként "
            "egyszer kell, utána minden projekt ezt használja.",
        )
        self.create_key_button = QPushButton("Kulcs létrehozása")
        self.create_key_button.setToolTip("ssh-keygen -t ed25519 → ~/.ssh/id_ed25519 (jelmondat nélkül)")
        self.create_key_button.clicked.connect(self._create_key)
        box.addLayout(self._row(self.create_key_button))

        # --- 2. Belépés
        box, self.auth_status = self._page(
            AUTH, "Beenged-e a GitHub",
            "A GitHubnak ismernie kell ennek a gépnek a nyilvános kulcsát "
            "(GitHub → Settings → SSH and GPG keys).",
        )
        self.key_text = QPlainTextEdit()
        self.key_text.setReadOnly(True)
        self.key_text.setMaximumHeight(60)
        self.key_text.setToolTip("A nyilvános kulcs – ezt kell a GitHubon hozzáadni (a titkos párja a gépen marad)")
        box.addWidget(self.key_text)
        self.copy_key_button = QPushButton("Kulcs másolása")
        self.copy_key_button.clicked.connect(self._copy_key)
        self.key_page_button = QPushButton("GitHub kulcsoldal ↗")
        self.key_page_button.setToolTip(KEY_PAGE)
        self.key_page_button.clicked.connect(lambda: open_url(KEY_PAGE))
        self.auth_retry_button = QPushButton("Újra ellenőrzés")
        self.auth_retry_button.clicked.connect(self._check_github)
        box.addLayout(self._row(self.copy_key_button, self.key_page_button, self.auth_retry_button))

        # --- 3. Tároló
        box, self.repo_status = self._page(
            REPO, "Tároló a GitHubon",
            "Ha még nincs, a program létrehozza (GitHub-tokennel), vagy a böngészőben hozod "
            "létre: a program kitöltve nyitja meg az oldalt, és figyeli, mikor készül el.",
        )
        self.owner_edit = QLineEdit(known[0] if known else "")
        self.owner_edit.setPlaceholderText("felhasználó")
        self.owner_edit.setMaximumWidth(170)
        self.name_edit = QLineEdit(known[1] if known else repo_name_for(root.name))
        self.name_edit.setPlaceholderText("tároló neve")
        self.private_check = QCheckBox("privát")
        self.private_check.setChecked(True)
        self.private_check.setToolTip("Privát: csak te látod. Később a GitHubon átállítható.")
        name_row = QHBoxLayout()
        name_row.addWidget(self.owner_edit)
        name_row.addWidget(QLabel("/"))
        name_row.addWidget(self.name_edit, 1)
        name_row.addWidget(self.private_check)
        box.insertLayout(box.indexOf(self.repo_status), name_row)
        for edit in (self.owner_edit, self.name_edit):
            edit.textEdited.connect(self._repo_edited)
        self.create_repo_button = QPushButton()
        self.create_repo_button.clicked.connect(self._create_repo)
        self.browser_repo_button = QPushButton("Inkább böngészőben ↗")
        self.browser_repo_button.setToolTip(
            "Megnyitja a kitöltött github.com/new oldalt – ott a Create repository gombot te nyomod meg"
        )
        self.browser_repo_button.clicked.connect(self._open_new_repo)
        self.repo_check_button = QPushButton("Ellenőrzés")
        self.repo_check_button.clicked.connect(lambda: self._check_repo())
        box.addLayout(self._row(self.create_repo_button, self.browser_repo_button, self.repo_check_button))
        self._update_create_button()
        # Feltűnő sáv, amíg a böngészőben vár a GitHub oldala
        self.wait_banner = QFrame()
        self.wait_banner.setObjectName("githubWaitBanner")
        self.wait_banner.setStyleSheet(
            f"QFrame#githubWaitBanner {{ border: 2px solid {color('diag-warning').name()}; "
            f"border-radius: 6px; background: {_rgba('diag-warning', 38)}; }}"
            "QFrame#githubWaitBanner QLabel { border: none; background: transparent; }"
        )
        banner = QVBoxLayout(self.wait_banner)
        banner.setContentsMargins(12, 10, 12, 10)
        self.wait_label = QLabel()
        self.wait_label.setWordWrap(True)
        self.wait_label.setTextFormat(Qt.TextFormat.RichText)
        banner.addWidget(self.wait_label)
        self.reopen_button = QPushButton("Oldal újranyitása ↗")
        self.reopen_button.clicked.connect(self._open_new_repo)
        banner.addLayout(self._row(self.reopen_button))
        self.wait_banner.hide()
        box.addWidget(self.wait_banner)

        # --- 4. Összekötés és feltöltés
        box, self.push_status = self._page(
            PUSH, "Összekötés és feltöltés",
            "A kipipált ágak kerülnek fel (a commitjaik – a nem commitolt változások nem). "
            "Felülírás (force push) nincs.",
        )
        self.branch_list = QListWidget()
        self.branch_list.setMaximumHeight(120)
        branches = local_branches(root)
        wanted = set(default_branches(branches))
        for branch in branches:
            item = QListWidgetItem(branch)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if branch in wanted else Qt.CheckState.Unchecked)
            self.branch_list.addItem(item)
        self.branch_list.itemChanged.connect(lambda _item: self._update_nav())
        box.addWidget(self.branch_list)

        # --- kész
        box, self.done_status = self._page(DONE, "Kész", "")

        for page in self.pages:
            page.finish_layout()

        self._poll = QTimer(self)
        self._poll.setInterval(POLL_MS)
        self._poll.timeout.connect(self._poll_repo)
        self._clock = QTimer(self)  # a várakozás eltelt idejének kijelzése
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self._refresh_busy)
        self.finished.connect(self._stop)

        self.currentIdChanged.connect(lambda _id: self._update_nav())
        self.setStartId(KEY)

    # ------------------------------------------------------------ felület

    def _page(self, page_id: int, title: str, intro: str) -> tuple[QVBoxLayout, QLabel]:
        page = SetupPage(self, page_id, title, intro)
        self.setPage(page_id, page)
        self.pages.append(page)
        return page.box, page.status

    @staticmethod
    def _row(*buttons: QPushButton) -> QHBoxLayout:
        row = QHBoxLayout()
        for button in buttons:
            row.addWidget(button)
        row.addStretch(1)
        return row

    @staticmethod
    def _say(label: QLabel, kind: str, html: str) -> None:
        """kind: ok / error / busy / info – színes jel a szöveg elején."""
        marks = {
            "ok": ("✔", "menu-header"),
            "error": ("✖", "diag-error"),
            "busy": ("…", "placeholder"),
            "info": ("", "window-text"),
        }
        mark, key = marks[kind]
        prefix = f"<b style='color:{color(key).name()}'>{mark}</b>&nbsp; " if mark else ""
        label.setText(prefix + html)

    # ---- a QWizard-lapok visszahívásai (SetupPage)

    def page_shown(self, page: int) -> None:
        """A lap megjelent (Tovább / indulás): a lépés ellenőrzése magától indul, ha még nincs kész."""
        if page == KEY:
            if not self._key_started:  # visszalépéskor ne ugorjon újra előre
                self._key_started = True
                self._check_key()
        elif page == AUTH and not self.step_ok[AUTH]:
            self._check_github()
        elif page == REPO and not self.step_ok[REPO]:
            self._check_repo()
        elif page == PUSH:
            self._prepare_push()
        self._update_nav()

    def page_complete(self, page: int) -> bool:
        """Tovább-gomb: csak sikeres lépés után, háttérmunka közben nem."""
        if self._busy_text is not None:
            return False
        if page == DONE:
            return True
        if page == PUSH:
            return self.finished_ok or self._push_ready()
        return self.step_ok[page]

    def page_leave(self, page: int) -> bool:
        """Tovább kattintás: a feltöltés lapon ez indítja a feltöltést (háttérben), és csak
        a sikere után lép tovább (a _connect befejezése hívja a next()-et)."""
        if page == PUSH and not self.finished_ok:
            self._connect()
            return False
        return True

    def _advance_later(self, step: int) -> None:
        """Siker után kis késleltetéssel tovább – ha a felhasználó közben nem lépett máshova."""
        def advance():
            if self.currentId() == step and self.step_ok[step] and self._job is None:
                self.next()
        QTimer.singleShot(ADVANCE_DELAY_MS, advance)

    def _update_nav(self) -> None:
        page = self.currentId()
        busy = self._busy_text is not None
        self.header.set_state(min(page, PUSH), self.step_ok, self.failed)
        current = self.currentPage()
        if isinstance(current, SetupPage):
            current.completeChanged.emit()
        if page == PUSH and isinstance(current, SetupPage):
            current.setButtonText(
                QWizard.WizardButton.NextButton,
                "⇣ Összekötés és letöltés" if self.repo_state == "content" else "⇡ Összekötés és feltöltés",
            )
        # A QWizard a completeChanged-re újraállítja a gombokat, ezért ezek utána jönnek
        back = self.button(QWizard.WizardButton.BackButton)
        if back is not None:
            back.setEnabled(page > KEY and not busy)
        for button in (self.create_key_button, self.auth_retry_button, self.repo_check_button,
                       self.create_repo_button, self.browser_repo_button, self.reopen_button):
            button.setEnabled(not busy)
        owner, name = self._target()
        valid = is_valid_owner(owner) and is_valid_repo_name(name)
        for button in (self.create_repo_button, self.browser_repo_button, self.repo_check_button):
            button.setEnabled(not busy and valid)

    def _set_busy(self, text: str | None) -> None:
        self._busy_text = text
        self._refresh_busy()
        self._update_nav()

    def _refresh_busy(self) -> None:
        if self._busy_text:
            text = self._busy_text
        elif self._poll.isActive():
            elapsed = int(time.monotonic() - self._wait_started)
            limit = POLL_MS * POLL_LIMIT // 1000
            text = (f"Várakozás: a böngészőben a <b>Create repository</b> gombra… "
                    f"{elapsed // 60}:{elapsed % 60:02d} / {limit // 60}:{limit % 60:02d}")
        else:
            for page in self.pages:
                page.busy_widget.hide()
            return
        for page in self.pages:
            page.busy_label.setText(text)
            page.busy_widget.show()

    # ------------------------------------------------------------ 1. kulcs

    def _check_key(self) -> None:
        self.key_path = find_public_key()
        if self.key_path is None:
            self.step_ok[KEY] = False
            self.failed.add(KEY)
            self._say(self.key_status, "error",
                      "Ezen a gépen még nincs SSH-kulcs. A gomb létrehozza: <b>~/.ssh/id_ed25519</b> "
                      "(jelmondat nélkül, így a program kérdezés nélkül tud vele feltölteni)."
                      "<br>Kézzel, terminálban: <code>ssh-keygen -t ed25519</code>")
            self.create_key_button.show()
            self._update_nav()
            return
        self.step_ok[KEY] = True
        self.failed.discard(KEY)
        self._say(self.key_status, "ok", f"Megvan: <b>{_tilde(self.key_path)}</b>")
        self.create_key_button.hide()
        try:
            self.key_text.setPlainText(self.key_path.read_text(encoding="utf-8").strip())
        except OSError:
            self.key_text.setPlainText("")
        self._update_nav()
        self._advance_later(KEY)

    def _create_key(self) -> None:
        ok, output = create_key()
        if not ok:
            self._say(self.key_status, "error",
                      f"Nem sikerült: {output}<br>Kézzel, terminálban: <code>ssh-keygen -t ed25519</code>")
            return
        self._check_key()

    def _copy_key(self) -> None:
        QGuiApplication.clipboard().setText(self.key_text.toPlainText())
        self.copy_key_button.setText("Kimásolva ✔")
        QTimer.singleShot(2000, lambda: self.copy_key_button.setText("Kulcs másolása"))

    # ------------------------------------------------------------ 2. belépés

    def _show_key_help(self, show: bool) -> None:
        for widget in (self.key_text, self.copy_key_button, self.key_page_button, self.auth_retry_button):
            widget.setVisible(show)

    def _check_github(self) -> None:
        self._show_key_help(False)
        self._say(self.auth_status, "busy", "Kapcsolódás a GitHubhoz…")
        self._run("ssh", [*SSH_OPTIONS, "-T", "git@github.com"], self._github_checked,
                  busy="Kapcsolódás a GitHubhoz (ssh -T git@github.com)…")

    def _github_checked(self, _ok: bool, output: str) -> None:
        user = parse_ssh_greeting(output)
        if user:
            self.username = user
            self.step_ok[AUTH] = True
            self.failed.discard(AUTH)
            if not self.owner_edit.text().strip():
                self.owner_edit.setText(user)
            self._say(self.auth_status, "ok", f"Beenged: <b>{user}</b> néven.")
            self._update_nav()
            self._advance_later(AUTH)
            return
        self.username = None
        self.step_ok[AUTH] = False
        self.failed.add(AUTH)
        advice = git_ops.explain_remote_error(output)
        if "nincs kapcsolat" in advice.lower():
            self._say(self.auth_status, "error", f"{advice}<br><small>{output}</small>")
            self.auth_retry_button.show()
            self._update_nav()
            return
        self._say(self.auth_status, "error", (
            "A GitHub még nem ismeri ezt a kulcsot. Teendő (gépenként egyszer):<ol>"
            "<li><b>Kulcs másolása</b> – a lenti szöveg kerül a vágólapra.</li>"
            "<li><b>GitHub kulcsoldal ↗</b> – a böngészőben: Title: <i>" + socket.gethostname() + "</i>, "
            "Key type: <i>Authentication Key</i>, Key: beillesztés → <b>Add SSH key</b>.</li>"
            "<li><b>Újra ellenőrzés</b>.</li></ol>"
            "Ha a kulcsnak van jelmondata, a program csak akkor tudja használni, ha az ssh-agent "
            f"már feloldotta (<code>ssh-add</code>).<br><small>{output}</small>"
        ))
        self._show_key_help(True)
        self._update_nav()

    # ------------------------------------------------------------ 3. tároló

    def _target(self) -> tuple[str, str]:
        return self.owner_edit.text().strip(), self.name_edit.text().strip().removesuffix(".git")

    def _target_url(self) -> str:
        return ssh_url(*self._target())

    def _stop_waiting(self) -> None:
        self._poll.stop()
        self._clock.stop()
        self._refresh_busy()

    def _repo_edited(self, *_args) -> None:
        self._stop_waiting()
        self.wait_banner.hide()
        self.repo_state = None
        self.step_ok[REPO] = False
        owner, name = self._target()
        if is_valid_owner(owner) and is_valid_repo_name(name):
            self._say(self.repo_status, "info", "Nyomd meg az <b>Ellenőrzés</b> gombot.")
        else:
            self._say(self.repo_status, "error",
                      "Add meg a tulajdonost és a nevet (betű, szám, . _ -; ékezet és szóköz nélkül).")
        self._update_nav()

    def _check_repo(self, quiet: bool = False) -> None:
        owner, name = self._target()
        if not (is_valid_owner(owner) and is_valid_repo_name(name)):
            self._repo_edited()
            return
        if not quiet:
            self._say(self.repo_status, "busy", f"Megnézem: <b>{owner}/{name}</b>…")
        self._run("git", ["ls-remote", "--heads", ssh_url(owner, name)], self._repo_checked,
                  remote=True, busy=None if quiet else "Tároló keresése a GitHubon…")

    def _repo_checked(self, ok: bool, output: str) -> None:
        state = classify_ls_remote(ok, output)
        owner, name = self._target()
        waiting = self._poll.isActive()
        self.repo_state = state
        if state == "missing":
            self.step_ok[REPO] = False
            if waiting:
                self._say(self.repo_status, "busy", f"Még nincs <b>{owner}/{name}</b> – várom a böngészőt…")
            else:
                self.wait_banner.hide()
                if self._has_token():
                    how = ("Kattints a <b>Létrehozás a GitHubon</b> gombra – a program a tokennel "
                           "létrehozza, böngésző nélkül.")
                else:
                    how = ("Kattints a <b>Létrehozás a GitHubon ↗</b> gombra: a böngészőben kitöltve "
                           "nyílik meg az oldal, ott csak a <b>Create repository</b> gombot kell megnyomni.")
                self._say(self.repo_status, "error", f"A GitHubon még nincs <b>{owner}/{name}</b>. {how}")
        elif state == "error":
            self.step_ok[REPO] = False
            self._stop_waiting()
            self.wait_banner.hide()
            advice = git_ops.explain_remote_error(output)
            self._say(self.repo_status, "error", f"{advice or 'A git hibát jelzett.'}<br><small>{output}</small>")
        else:
            self.step_ok[REPO] = True
            self._stop_waiting()
            self.wait_banner.hide()
            self._say(self.repo_status, "ok",
                      f"Megvan: <b>{owner}/{name}</b> – "
                      + ("üres, mehet a feltöltés." if state == "empty" else "már van benne tartalom."))
            if waiting:
                # A felhasználó a böngészőben van: jelezzünk a tálcán, és hozzuk előre az ablakot
                QApplication.alert(self, 0)
                self.raise_()
                self.activateWindow()
            self._advance_later(REPO)
        self._update_nav()

    @staticmethod
    def _has_token() -> bool:
        from ui import github_api  # itt: a github_api is ebből a modulból importál

        return bool(github_api.load_token())

    def _update_create_button(self) -> None:
        """Tokennel: létrehozás böngésző nélkül (és mellette a böngészős tartalék); nélküle: böngésző."""
        token = self._has_token()
        self.create_repo_button.setText("Létrehozás a GitHubon" if token else "Létrehozás a GitHubon ↗")
        self.create_repo_button.setToolTip(
            "A program hozza létre a tárolót (GitHub-token: Administration – Read and write)" if token
            else "Megnyitja a kitöltött github.com/new oldalt – ott a Create repository gombot te nyomod meg"
        )
        self.browser_repo_button.setVisible(token)

    def _create_repo(self) -> None:
        from ui import github_api

        token = github_api.load_token()
        owner, name = self._target()
        # Az API a token gazdájánál hoz létre; szervezet alá (más tulajdonos) a böngésző kell
        if not token or (self.username and owner.lower() != self.username.lower()):
            self._open_new_repo()
            return
        self._stop_waiting()
        self.wait_banner.hide()
        self._say(self.repo_status, "busy", f"Létrehozás: <b>{owner}/{name}</b>…")
        self._set_busy("Tároló létrehozása a GitHubon…")
        # Szülő nélkül: ha közben bezárják az ablakot, a háttérszál még biztonságosan jelezhet
        self._creator = github_api.RepoCreator()
        self._creator.finished.connect(self._repo_created)
        self._creator.start(token, name, self.private_check.isChecked())

    def _repo_created(self, repo, error: str, _auth_error: bool) -> None:
        self._creator = None
        self._set_busy(None)
        if repo is None:
            self.step_ok[REPO] = False
            self._say(self.repo_status, "error",
                      f"{error}<br>Böngészőben is létrehozhatod: <b>Inkább böngészőben ↗</b>.")
            self.repo_status.setOpenExternalLinks(True)
            self._update_nav()
            return
        self.owner_edit.setText(repo.owner)
        self.name_edit.setText(repo.name)
        self.repo_state = "empty"
        self.step_ok[REPO] = True
        self.failed.discard(REPO)
        self._say(self.repo_status, "ok", f"Létrehozva: <b>{repo.full_name}</b> "
                  f"({'privát' if repo.private else 'nyilvános'}) – üres, mehet a feltöltés.")
        self._update_nav()
        self._advance_later(REPO)

    def _open_new_repo(self) -> None:
        owner, name = self._target()
        private = self.private_check.isChecked()
        open_url(new_repo_page(owner, name, private))
        self.wait_label.setText(
            f"<span style='font-size:13pt'><b>👉 Nézd meg a böngészőt!</b></span><br>"
            f"Ott vár a GitHub <i>Create a new repository</i> oldala, kitöltve: <b>{owner}/{name}</b>, "
            f"{'privát' if private else 'nyilvános'}. Ne pipálj be semmit (README, .gitignore, licenc "
            "nélkül – üres tároló kell), csak kattints a zöld <b>Create repository</b> gombra.<br>"
            "Utána a program magától észreveszi és továbblép – ide nem kell visszajönni."
        )
        self.wait_banner.show()
        self._polls = 0
        self._wait_started = time.monotonic()
        self._poll.start()
        self._clock.start()
        self._say(self.repo_status, "busy", f"Még nincs <b>{owner}/{name}</b> – várom a böngészőt…")
        self._refresh_busy()

    def _poll_repo(self) -> None:
        self._polls += 1
        if self._polls > POLL_LIMIT:
            self._stop_waiting()
            self.wait_label.setText(
                "<b>Lejárt a várakozás (5 perc).</b><br>Ha közben létrehoztad a tárolót, nyomd meg az "
                "<b>Ellenőrzés</b> gombot; ha bezártad az oldalt: <b>Oldal újranyitása ↗</b>."
            )
            self._say(self.repo_status, "error", "A program nem látta létrejönni a tárolót.")
            return
        if self._job is None:
            self._check_repo(quiet=True)

    # ------------------------------------------------------------ 4. feltöltés

    def _checked_branches(self) -> list[str]:
        return [
            self.branch_list.item(i).text()
            for i in range(self.branch_list.count())
            if self.branch_list.item(i).checkState() == Qt.CheckState.Checked
        ]

    def _has_commit(self) -> bool:
        return run_git(self.root, "rev-parse", "--verify", "-q", "HEAD")[0]

    def _push_ready(self) -> bool:
        if not (self.step_ok[REPO] and self._has_commit()):
            return False
        return self.repo_state == "content" or bool(self._checked_branches())

    def _prepare_push(self) -> None:
        url = self._target_url()
        fetch_only = self.repo_state == "content"
        self.branch_list.setVisible(not fetch_only)
        if not self._has_commit():
            self._say(self.push_status, "error",
                      "Ebben a repóban még nincs commit – előbb commitolj (Git panel → Commit).")
            return
        if not self._remote:
            what = f"Távoli cím beállítása: <b>origin</b> = {url}"
        elif self._old_url == url:
            what = f"A távoli cím már ez: {url}"
        else:
            what = f"A(z) <b>{self._remote}</b> címe: {self._old_url} → <b>{url}</b>"
        if fetch_only:
            text = (f"{what}<br>A GitHubos tárolóban már van tartalom, ezért feltöltés helyett csak "
                    "letölt (fetch). Utána a Git panelen <b>⇣ Frissítés</b>, majd <b>⇡ Feltöltés</b> – "
                    "így semmi nem íródik felül.")
        else:
            text = f"{what}<br>Utána feltölti a kipipált ágakat (<code>git push -u</code>):"
            if git_ops.changes(self.root):
                text += "<br><i>A nem commitolt változások nem kerülnek fel.</i>"
        self._say(self.push_status, "info", text)

    def _connect(self) -> None:
        if not self._push_ready():
            return
        url = self._target_url()
        fetch_only = self.repo_state == "content"
        branches = self._checked_branches()
        remote = self._remote or "origin"
        if self._old_url != url:
            args = ("remote", "set-url", remote, url) if self._remote else ("remote", "add", remote, url)
            ok, out = run_git(self.root, *args)
            if not ok:
                self.failed.add(PUSH)
                self._say(self.push_status, "error", f"A távoli cím beállítása nem sikerült: {out}")
                self._update_nav()
                return
            self._remote, self._old_url = remote, url
        self.changed = True

        def done(ok: bool, output: str) -> None:
            if not ok:
                self.failed.add(PUSH)
                advice = git_ops.explain_remote_error(output)
                self._say(self.push_status, "error", f"{advice or 'A git hibát jelzett.'}<br><small>{output}</small>")
                return
            self.step_ok[PUSH] = True
            self.failed.discard(PUSH)
            self.finished_ok = True
            owner, name = self._target()
            if fetch_only:
                summary = ("Összekötve és letöltve. A Git panelen most: <b>⇣ Frissítés</b>, utána "
                           "<b>⇡ Feltöltés</b>.")
            else:
                summary = (f"Fent van a GitHubon: <b>{owner}/{name}</b> – {', '.join(branches)}.<br><br>"
                           f"Másik gépen: <code>git clone {url}</code>, vagy a meglévő mappában "
                           "ugyanez a varázsló köti össze.")
            self._say(self.done_status, "ok", summary)
            self.next()

        self._say(self.push_status, "busy", "Letöltés…" if fetch_only else f"Feltöltés: {', '.join(branches)}…")
        if fetch_only:
            self._run("git", ["-C", str(self.root), "fetch", "--prune", remote], done,
                      remote=True, busy="Letöltés a GitHubról…")
        else:
            self._run("git", ["-C", str(self.root), "push", "-u", remote, *branches], done,
                      remote=True, busy="Feltöltés a GitHubra…")

    # ------------------------------------------------------------ háttérfolyamat

    def _run(self, program: str, args: list[str], done, remote: bool = False, busy: str | None = None) -> None:
        """Hálózati parancs a háttérben; done(ok, kimenet). Egyszerre egy fut.
        busy: a folyamatjelző szövege – None: csendes (az időzített figyelés: a gombok nem változnak)."""
        if self._job is not None:
            return
        process = QProcess(self)
        if remote:
            env = QProcessEnvironment.systemEnvironment()
            for key, value in git_ops.REMOTE_ENV.items():
                env.insert(key, value)
            process.setProcessEnvironment(env)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.setStandardInputFile(QProcess.nullDevice())

        def finish(ok: bool, output: str) -> None:
            self._job = None
            process.deleteLater()
            if busy is not None:
                self._set_busy(None)
            done(ok, output)
            self._update_nav()

        def finished(code, _status):
            finish(code == 0, bytes(process.readAllStandardOutput()).decode("utf-8", "replace").strip())

        def failed(error):
            if error == QProcess.ProcessError.FailedToStart:
                finish(False, f"Nem indítható: {program}")

        process.finished.connect(finished)
        process.errorOccurred.connect(failed)
        self._job = process
        if busy is not None:
            self._set_busy(busy)
        process.start(program, args)

    def _stop(self, *_args) -> None:
        if self._creator is not None:
            self._creator.finished.disconnect()
            self._creator = None
        self._poll.stop()
        self._clock.stop()
        if self._job is not None:
            self._job.blockSignals(True)
            self._job.kill()
            self._job.waitForFinished(500)
            self._job = None
