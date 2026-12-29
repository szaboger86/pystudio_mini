# ui/claude_storage.py
# --------------------
"""
Claude beszélgetések tárhelye projektenként (Beállítások → Claude → Claude Code panel).

Két helyen élnek beszélgetések:
  • a Claude Code saját munkamenet-naplói: ~/.claude/projects/<projekt>/<azonosító>.jsonl
    (és mellettük egy <azonosító>/ mappa az eszköz-eredményekkel) – ezekből folytat a --resume;
    ez a nagy tétel, a `claude` parancs írja, nem a PyStudio;
  • a PyStudio saját mentése, amit a panel ▾ listája mutat (ui/claude_history.py).

Törlésnél a kettő együtt megy (különben a lista olyan beszélgetést mutatna, amit már nem lehet
folytatni). A projekt `memory/` mappájához (Claude emlékei) SOHA nem nyúl.
"""

from __future__ import annotations

import json
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from ui import claude_history, local_history

CLAUDE_PROJECTS = Path.home() / ".claude" / "projects"
_SESSION_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


@dataclass
class Session:
    session_id: str
    log: Path | None   # <azonosító>.jsonl
    folder: Path | None  # <azonosító>/ (eszköz-eredmények)
    size: int
    mtime: float


@dataclass
class ProjectStorage:
    folder: Path                     # a ~/.claude/projects alatti mappa
    path: Path | None                # a projekt valódi mappája (ha kideríthető)
    sessions: list[Session] = field(default_factory=list)
    saved_file: Path | None = None   # a PyStudio mentése (claude_chats/<kulcs>.json)
    saved_size: int = 0
    saved_count: int = 0

    @property
    def label(self) -> str:
        if self.path is not None:
            return str(self.path).replace(str(Path.home()), "~", 1)
        return self.folder.name

    @property
    def log_size(self) -> int:
        return sum(s.size for s in self.sessions)

    @property
    def total(self) -> int:
        return self.log_size + self.saved_size


def human_size(size: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def _tree_size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def _project_path(folder: Path, logs: list[Path]) -> Path | None:
    """A projekt valódi útja: a naplók „cwd” mezőjéből (a mappanév kötőjelei félreérthetők)."""
    for log in sorted(logs, key=lambda p: p.stat().st_mtime, reverse=True)[:3]:
        try:
            with log.open(encoding="utf-8", errors="replace") as handle:
                for _line, text in zip(range(200), handle, strict=False):
                    if '"cwd"' in text or '"relocatedCwd"' in text:
                        data = json.loads(text)
                        found = data.get("cwd") or data.get("relocatedCwd")
                        if found:
                            return Path(found)
        except (OSError, ValueError):
            continue
    return None


def scan() -> list[ProjectStorage]:
    """Minden projekt tárhelye, a legnagyobb elöl."""
    projects: list[ProjectStorage] = []
    if not CLAUDE_PROJECTS.is_dir():
        return projects
    for folder in sorted(p for p in CLAUDE_PROJECTS.iterdir() if p.is_dir()):
        sessions: dict[str, Session] = {}
        for entry in folder.iterdir():
            stem = entry.stem if entry.is_file() and entry.suffix == ".jsonl" else entry.name
            if not _SESSION_ID.fullmatch(stem):
                continue  # pl. memory/ – nem beszélgetés
            try:
                size, mtime = _tree_size(entry), entry.stat().st_mtime
            except OSError:
                continue
            item = sessions.setdefault(stem, Session(stem, None, None, 0, 0.0))
            item.size += size
            item.mtime = max(item.mtime, mtime)
            if entry.is_file():
                item.log = entry
            else:
                item.folder = entry
        project = ProjectStorage(folder, _project_path(folder, [s.log for s in sessions.values() if s.log]))
        project.sessions = sorted(sessions.values(), key=lambda s: s.mtime, reverse=True)
        projects.append(project)
    _attach_saved(projects)
    projects = [p for p in projects if p.sessions or p.saved_size]
    return sorted(projects, key=lambda p: p.total, reverse=True)


def _attach_saved(projects: list[ProjectStorage]) -> None:
    """A PyStudio mentései a projekthez: a fájlnév a projekt útjának kivonata (claude_history._file)."""
    for project in projects:
        if project.path is None:
            continue
        saved = claude_history._file(project.path)
        if saved.is_file():
            project.saved_file = saved
            project.saved_size = saved.stat().st_size
            project.saved_count = len(claude_history.load(project.path))


def delete(project: ProjectStorage, older_than_days: int | None = None) -> tuple[int, int]:
    """Törli a projekt beszélgetéseit (None: mindet, különben a megadott napnál régebbieket).
    Vissza: (törölt beszélgetések, felszabadított bájtok). A memory/ mappához nem nyúl."""
    limit = None if older_than_days is None else time.time() - older_than_days * 86400
    removed, freed = [], 0
    for session in project.sessions:
        if limit is not None and session.mtime >= limit:
            continue
        for target in (session.log, session.folder):
            if target is None or CLAUDE_PROJECTS not in target.resolve().parents:
                continue  # csak a ~/.claude/projects alatti fájlok
            try:
                if target.is_dir():
                    shutil.rmtree(target)
                else:
                    target.unlink()
            except OSError:
                break
        else:
            removed.append(session.session_id)
            freed += session.size
    if project.path is not None and removed:
        for session_id in removed:
            claude_history.remove(project.path, session_id)
        if limit is None and project.saved_file is not None:
            project.saved_file.unlink(missing_ok=True)
    return len(removed), freed


def saved_data_dir() -> Path:
    return local_history.data_dir() / "claude_chats"
