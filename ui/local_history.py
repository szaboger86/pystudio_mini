# ui/local_history.py
# -------------------

"""
Helyi előzmények (VSCode: Local History / Timeline), automatikus mentés és
összeomlás utáni visszaállítás – mind a gitől függetlenül, a felhasználó gépén.

Tárolás (XDG: ~/.local/share/PyStudioMini/):

    history/<útvonal-hash>/index.json     {"path": "/…/main.py", "entries": [{"file", "time", "source"}…]}
    history/<útvonal-hash>/<idő>.txt      a fájl tartalma abban a pillanatban
    backup/<útvonal-hash>.json            nem mentett szöveg (vészmentés): {"path", "text", "time"}

- Előzmény-bejegyzés minden kézi mentéskor (ha változott a tartalom), automatikus
  mentésnél legfeljebb 5 percenként, visszaállítás előtt pedig a felülírt szövegről.
- Vészmentés: a nem mentett szöveg pár másodpercenként a backup/ mappába kerül.
  Mentéskor / szabályos bezáráskor törlődik – ami induláskor ott marad, az egy
  összeomlás (vagy kilövés) nyoma, és a program felajánlja a visszaállítását.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QSettings, QStandardPaths

from app_version import APP_ID

MAX_FILE_SIZE = 2 * 1024 * 1024  # ennél nagyobb fájlról nem készül előzmény
AUTOSAVE_HISTORY_GAP = 5 * 60    # automatikus mentésből legfeljebb 5 percenként bejegyzés

AUTOSAVE_MODES = {
    "off": ("Ki (alapértelmezett)", "Csak akkor ment, ha te mented (Ctrl+S) – mint a VSCode alapból."),
    "delay": ("Késleltetve", "A gépelés után a megadott idő elteltével magától ment."),
    "focus": ("Fókuszváltáskor", "Másik fülre vagy másik ablakba váltáskor ment (VSCode: onFocusChange)."),
}
DEFAULT_AUTOSAVE = "off"


# ------------------------------------------------------------------ beállítások

def _settings() -> QSettings:
    return QSettings(APP_ID, APP_ID)


def history_enabled() -> bool:
    return bool(_settings().value("history/enabled", True, type=bool))


def max_entries() -> int:
    return int(_settings().value("history/max_entries", 50))


def max_days() -> int:
    return int(_settings().value("history/max_days", 30))


def autosave_mode() -> str:
    value = str(_settings().value("history/autosave", DEFAULT_AUTOSAVE))
    return value if value in AUTOSAVE_MODES else DEFAULT_AUTOSAVE


def autosave_delay() -> int:
    """Másodperc (Késleltetve módban)."""
    return int(_settings().value("history/autosave_delay", 2))


def set_value(key: str, value) -> None:
    _settings().setValue(key, value)


# ---------------------------------------------------------------------- tárolás

def data_dir() -> Path:
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)
    return Path(base) / APP_ID


def _key(path: Path) -> str:
    return hashlib.sha1(str(path).encode("utf-8")).hexdigest()[:16]


def _history_dir(path: Path) -> Path:
    return data_dir() / "history" / _key(path)


@dataclass
class Entry:
    file: Path
    time: float
    source: str

    def read(self) -> str:
        return self.file.read_text(encoding="utf-8")


def _load_index(folder: Path) -> list[dict]:
    try:
        data = json.loads((folder / "index.json").read_text(encoding="utf-8"))
        return [e for e in data.get("entries", []) if isinstance(e, dict)]
    except (OSError, ValueError, AttributeError):
        return []


def entries(path: Path) -> list[Entry]:
    """Egy fájl előzményei, a legújabb elöl."""
    folder = _history_dir(path)
    result = [
        Entry(folder / e["file"], float(e["time"]), str(e.get("source", "")))
        for e in _load_index(folder)
        if "file" in e and "time" in e and (folder / e["file"]).is_file()
    ]
    return sorted(result, key=lambda e: e.time, reverse=True)


def record(path: Path, text: str, source: str) -> bool:
    """Új előzmény-bejegyzés. False, ha nem készült (kikapcsolva, túl nagy, nem változott,
    vagy automatikus mentésnél a legutóbbi bejegyzés még 5 percen belüli)."""
    if not history_enabled() or len(text.encode("utf-8")) > MAX_FILE_SIZE:
        return False
    existing = entries(path)
    if existing:
        latest = existing[0]
        try:
            if latest.read() == text:
                return False
        except OSError:
            pass
        # Automatikus mentésből (és a köztes lemezállapotokból) legfeljebb 5 percenként
        if source in ("automatikus mentés", "előző állapot a lemezen") and \
                latest.source == "automatikus mentés" and time.time() - latest.time < AUTOSAVE_HISTORY_GAP:
            return False
    folder = _history_dir(path)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        now = time.time()
        stem = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + f"-{int(now * 1000) % 1000:03d}"
        name, counter = f"{stem}.txt", 1
        while (folder / name).exists():  # ugyanabban az ezredmásodpercben is egyedi legyen
            name, counter = f"{stem}-{counter}.txt", counter + 1
        (folder / name).write_text(text, encoding="utf-8")
        items = [{"file": e.file.name, "time": e.time, "source": e.source} for e in existing]
        items.insert(0, {"file": name, "time": now, "source": source})
        items = _prune(folder, items)
        (folder / "index.json").write_text(
            json.dumps({"path": str(path), "entries": items}, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        return True
    except OSError:
        return False


def _prune(folder: Path, items: list[dict]) -> list[dict]:
    """A legfeljebb max_entries() db, max_days() napnál nem régebbi bejegyzés marad."""
    limit = time.time() - max_days() * 86400
    keep = [e for i, e in enumerate(items) if i < max_entries() and (i == 0 or e["time"] >= limit)]
    for e in items:
        if e not in keep:
            (folder / e["file"]).unlink(missing_ok=True)
    return keep


def history_size() -> tuple[int, int]:
    """(fájlok száma, bájt) – a Beállítások oldalhoz."""
    root = data_dir() / "history"
    files = [p for p in root.rglob("*.txt")] if root.is_dir() else []
    return len(files), sum(p.stat().st_size for p in files)


def clear_history() -> None:
    root = data_dir() / "history"
    if root.is_dir():
        for p in sorted(root.rglob("*"), reverse=True):
            p.unlink() if p.is_file() else p.rmdir()


# ------------------------------------------------------------------- vészmentés

def _backup_file(path: Path) -> Path:
    return data_dir() / "backup" / f"{_key(path)}.json"


def write_backup(path: Path, text: str) -> None:
    target = _backup_file(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(".tmp")
        data = {"path": str(path), "text": text, "time": time.time(), "pid": os.getpid()}
        temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        temp.replace(target)  # atomikus: összeomláskor sem marad félig írt fájl
    except OSError:
        pass


def remove_backup(path: Path) -> None:
    _backup_file(path).unlink(missing_ok=True)


@dataclass
class Backup:
    path: Path
    text: str
    time: float
    file: Path


def backups() -> list[Backup]:
    """Az előző futásból megmaradt (nem mentett) szövegek."""
    folder = data_dir() / "backup"
    result = []
    for item in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            data = json.loads(item.read_text(encoding="utf-8"))
            if _alive_other(int(data.get("pid", 0))):
                continue  # egy másik, most is futó PyStudio-é – nem összeomlás
            result.append(Backup(Path(data["path"]), str(data["text"]), float(data["time"]), item))
        except (OSError, ValueError, KeyError, TypeError):
            item.unlink(missing_ok=True)
    return result


def _alive_other(pid: int) -> bool:
    """Él-e egy MÁSIK folyamat ezzel az azonosítóval (egy párhuzamosan futó PyStudio)."""
    if pid <= 0 or pid == os.getpid():
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return Path(f"/proc/{pid}/cmdline").is_file() and b"main.py" in Path(f"/proc/{pid}/cmdline").read_bytes()


def describe_time(stamp: float) -> str:
    """pl. „ma 16:42:10”, „tegnap 09:15:00”, „2026. 11. 20. 14:37”."""
    moment = time.localtime(stamp)
    today = time.localtime()
    days = (time.mktime(today[:3] + (0, 0, 0) + today[6:]) - time.mktime(moment[:3] + (0, 0, 0) + moment[6:])) // 86400
    if days == 0:
        return time.strftime("ma %H:%M:%S", moment)
    if days == 1:
        return time.strftime("tegnap %H:%M:%S", moment)
    return time.strftime("%Y. %m. %d. %H:%M", moment)
