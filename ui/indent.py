"""Behúzás (Tab) szélessége fájltípusonként – Beállítások → Megjelenés → Behúzás.

A Tab billentyű mindig szóközöket szúr be (a Python-kódban ez a szabály, PEP 8);
itt az állítható, hogy egy Tab hány karakterrel vigye beljebb a sort. Pythonhoz
a 4 a szokásos, webes fájloknál (HTML, CSS, JS) sokan 2-t használnak.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings

from app_version import APP_ID

# kulcs → (felirat, kiterjesztések, alapérték)
GROUPS: dict[str, tuple[str, tuple[str, ...], int]] = {
    "python": ("Python (.py)", (".py", ".pyw", ".pyi"), 4),
    "web": (
        "Web (HTML, CSS, JS, JSON, XML, QSS)",
        (".html", ".htm", ".css", ".qss", ".js", ".mjs", ".ts", ".json", ".xml", ".svg", ".vue"),
        4,
    ),
    "other": ("Minden más fájl", (), 4),
}
MIN_WIDTH, MAX_WIDTH = 1, 8


def _settings() -> QSettings:
    return QSettings(APP_ID, APP_ID)


def group_of(path: Path | None) -> str:
    suffix = path.suffix.lower() if path is not None else ""
    for key, (_label, suffixes, _default) in GROUPS.items():
        if suffix in suffixes:
            return key
    return "other"


def group_width(key: str) -> int:
    default = GROUPS[key][2]
    try:
        value = int(_settings().value(f"editor/indent/{key}", default))
    except (TypeError, ValueError):
        return default
    return max(MIN_WIDTH, min(MAX_WIDTH, value))


def set_group_width(key: str, value: int) -> None:
    _settings().setValue(f"editor/indent/{key}", int(value))


def indent_width(path: Path | None) -> int:
    """Hány szóközt jelent egy Tab ennél a fájlnál."""
    return group_width(group_of(path))
