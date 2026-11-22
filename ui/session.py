# ui/session.py
# -------------

"""
Munkamenet: induláskor a legutóbbi projekt(ek) és nyitott fájlok visszaállítása,
valamint a Fájl → Legutóbbi projektek lista.

Mentés:
    - az utolsó ablak bezárásakor: annak az ablaknak az állapota
    - Fájl → Kilépés (Ctrl+Q): minden nyitott ablaké – így több projekt is visszajön

Ablakállapot (JSON a QSettings-ben, "session/windows"):
    {"project": "/út/a/projekthez" | null,
     "files": ["/út/fájl.py", …], "current": 0,
     "cursors": {"/út/fájl.py": [sor, oszlop], …}}

A nem mentett szöveg NEM kerül ide (bezáráskor a program rákérdez a mentésre).
"""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QSettings

from app_version import APP_ID

STARTUP_MODES = {
    "all": ("A legutóbbi projekt(ek) és a megnyitott fájlok (alapértelmezett)",
            "Ott folytatod, ahol abbahagytad: a fülek, az aktív fül és a kurzor helye is visszajön."),
    "project": ("Csak a legutóbbi projekt(ek), fájlok nélkül",
                "A projektfa visszajön, a fülek üresen indulnak."),
    "none": ("Üres ablak",
             "Minden indulás tiszta lappal; a Fájl → Legutóbbi projektek menüből gyorsan megnyitható."),
}
DEFAULT_STARTUP_MODE = "all"
MAX_RECENT = 12


def _settings() -> QSettings:
    return QSettings(APP_ID, APP_ID)


def startup_mode() -> str:
    value = str(_settings().value("startup/restore", DEFAULT_STARTUP_MODE))
    return value if value in STARTUP_MODES else DEFAULT_STARTUP_MODE


def set_startup_mode(mode: str) -> None:
    _settings().setValue("startup/restore", mode)


def save_session(states: list[dict]) -> None:
    _settings().setValue("session/windows", json.dumps(states, ensure_ascii=False))


def load_session() -> list[dict]:
    try:
        data = json.loads(str(_settings().value("session/windows", "[]")))
    except ValueError:
        return []
    return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []


def recent_projects() -> list[Path]:
    """A legutóbbi projektek, a legfrissebb elöl (csak a még létező mappák)."""
    try:
        data = json.loads(str(_settings().value("session/recent_projects", "[]")))
    except ValueError:
        data = []
    return [Path(p) for p in data if isinstance(p, str) and Path(p).is_dir()]


def add_recent_project(root: Path) -> None:
    items = [str(root)] + [str(p) for p in recent_projects() if p != root]
    _settings().setValue("session/recent_projects", json.dumps(items[:MAX_RECENT], ensure_ascii=False))


def clear_recent_projects() -> None:
    _settings().setValue("session/recent_projects", "[]")
