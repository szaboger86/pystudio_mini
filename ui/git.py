"""Git állapot és helyi ágak kezelése. Szándékosan csak helyi műveletek: nincs push/fetch."""

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, QProcess, QTimer, Signal

GIT = shutil.which("git")


@dataclass
class GitInfo:
    root: Path
    branch: str | None = None  # None = leválasztott HEAD
    commit: str = ""
    upstream: str | None = None
    ahead: int = 0
    behind: int = 0
    changed: int = 0
    untracked: int = 0
    conflicts: int = 0

    @property
    def clean(self) -> bool:
        return not (self.changed or self.untracked or self.conflicts)


def run_git(root: Path, *args: str, timeout: float = 15, strip: bool = True,
            env: dict[str, str] | None = None) -> tuple[bool, str]:
    """Git parancs futtatása; (siker, kimenet vagy hibaüzenet).
    strip=False: nyers kimenet (pl. a "git status" sorai szóközzel kezdődhetnek).
    env: a környezeti változók kiegészítése (pl. GIT_INDEX_FILE)."""
    if GIT is None:
        return False, "A git nincs telepítve"
    try:
        result = subprocess.run(
            [GIT, "-C", str(root), *args],
            capture_output=True,
            timeout=timeout,
            check=False,
            env={**os.environ, **env} if env else None,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    out = result.stdout.decode("utf-8", "replace")
    out = out.strip() if strip else out
    err = result.stderr.decode("utf-8", "replace").strip()
    return result.returncode == 0, out if result.returncode == 0 else (err or out)


def find_repo_root(path: Path) -> Path | None:
    ok, out = run_git(path, "rev-parse", "--show-toplevel", timeout=5)
    return Path(out) if ok and out else None


def local_branches(root: Path) -> list[str]:
    """Helyi ágak, a legutóbb használt elöl."""
    ok, out = run_git(
        root, "for-each-ref", "--sort=-committerdate", "--format=%(refname:short)", "refs/heads"
    )
    return [line for line in out.splitlines() if line] if ok else []


def is_valid_branch_name(root: Path, name: str) -> bool:
    ok, _ = run_git(root, "check-ref-format", "--branch", name, timeout=5)
    return ok


def parse_status(root: Path, text: str) -> GitInfo:
    """A `git status --porcelain=v2 --branch` kimenetének feldolgozása."""
    info = GitInfo(root=root)
    for line in text.splitlines():
        if line.startswith("# branch.oid "):
            oid = line.split(" ", 2)[2]
            info.commit = "" if oid == "(initial)" else oid[:7]
        elif line.startswith("# branch.head "):
            head = line.split(" ", 2)[2]
            info.branch = None if head == "(detached)" else head
        elif line.startswith("# branch.upstream "):
            info.upstream = line.split(" ", 2)[2]
        elif line.startswith("# branch.ab "):
            _, _, ahead, behind = line.split(" ")
            info.ahead, info.behind = int(ahead), abs(int(behind))
        elif line.startswith(("1 ", "2 ")):
            info.changed += 1
        elif line.startswith("u "):
            info.conflicts += 1
        elif line.startswith("? "):
            info.untracked += 1
    return info


class GitWatcher(QObject):
    """Figyeli a projekt git állapotát. A .git mappa változásaira (commit, ágváltás,
    git add – akár a terminálból) és időnként magától is frissít."""

    info_changed = Signal(object)  # GitInfo vagy None (nem git repó)
    tags_changed = Signal()  # új / törölt tag – a "git status" ezt nem mutatja

    def __init__(self, parent=None):
        super().__init__(parent)
        self.root: Path | None = None
        self.info: GitInfo | None = None
        self._process: QProcess | None = None
        self._pending = False
        self._active = True

        self._watcher = QFileSystemWatcher(self)
        self._watcher.directoryChanged.connect(self.schedule)
        self._watcher.fileChanged.connect(self.schedule)

        self._tags_debounce = QTimer(self)
        self._tags_debounce.setSingleShot(True)
        self._tags_debounce.setInterval(300)
        self._tags_debounce.timeout.connect(self.tags_changed)

        # Rövid késleltetés: egy git művelet sok fájlt ír egymás után
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(300)
        self._debounce.timeout.connect(self.refresh)

        # A munkakönyvtár (nem .git) változásait a watcher nem látja: lassú tartalék frissítés
        self._poll = QTimer(self)
        self._poll.setInterval(5000)
        self._poll.timeout.connect(self.refresh)

    def set_path(self, path: Path | None):
        self._poll.stop()
        if self._watcher.directories():
            self._watcher.removePaths(self._watcher.directories())
        if self._watcher.files():
            self._watcher.removePaths(self._watcher.files())

        self.root = find_repo_root(path) if (path is not None and GIT) else None
        if self.root is None:
            self.info = None
            self.info_changed.emit(None)
            return

        ok, git_dir = run_git(self.root, "rev-parse", "--absolute-git-dir", timeout=5)
        if ok:
            git_dir = Path(git_dir)
            watch = [git_dir, git_dir / "refs" / "heads", git_dir / "refs" / "tags", git_dir / "HEAD"]
            self._watcher.addPaths([str(p) for p in watch if p.exists()])
        if self._active:
            self._poll.start()
        self.refresh()

    def set_active(self, active: bool):
        """Inaktív ablaknál nincs időzített lekérdezés (a .git változásait továbbra is
        figyeljük, és aktiváláskor azonnal frissítünk)."""
        self._active = active
        if active and self.root is not None:
            self._poll.start()
            self.schedule()
        else:
            self._poll.stop()

    def schedule(self, path: str = "", *_):
        if path.endswith("/refs/tags"):
            self._tags_debounce.start()
        if self.root is not None:
            self._debounce.start()

    def refresh(self):
        if self.root is None:
            return
        if self._process is not None:
            self._pending = True  # a futó lekérdezés után még egyszer
            return
        self._process = QProcess(self)
        self._process.finished.connect(self._on_finished)
        self._process.errorOccurred.connect(self._on_error)
        self._process.setWorkingDirectory(str(self.root))
        self._process.start(GIT, ["status", "--porcelain=v2", "--branch"])

    def _on_error(self, error):
        if error == QProcess.ProcessError.FailedToStart and self._process is not None:
            self._process.deleteLater()
            self._process = None

    def _on_finished(self, exit_code, _status):
        proc = self._process
        self._process = None
        if proc is None:
            return
        text = bytes(proc.readAllStandardOutput()).decode("utf-8", "replace")
        proc.deleteLater()
        if exit_code == 0 and self.root is not None:
            info = parse_status(self.root, text)
            if info != self.info:
                self.info = info
                self.info_changed.emit(info)
        if self._pending:
            self._pending = False
            self.refresh()

    def stop(self):
        self._poll.stop()
        self._debounce.stop()
        self._tags_debounce.stop()
        if self._process is not None:
            self._process.blockSignals(True)
            self._process.kill()
            self._process.waitForFinished(500)
            self._process = None
