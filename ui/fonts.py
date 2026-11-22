# ui/fonts.py
# -----------

"""
A kódszerkesztő és a terminál betűtípusa.

Alapértelmezés (ha a Beállításokban nincs mást választva):
  1. a KDE-ben beállított fix szélességű betű (~/.config/kdeglobals, [General] fixed=)
  2. az első telepített a PREFERRED listából (modern kódbetűk elöl)
  3. a Qt rendszer szerinti fix szélességű betűje

A betűkötések (ligatúrák, pl. "!=" → "≠") ki vannak kapcsolva: a terminál
cellarácsát elrontanák, a kódban pedig megtévesztők lehetnek.
"""

import configparser
from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtGui import QFont, QFontDatabase

from app_version import APP_ID

PREFERRED = (
    "JetBrains Mono",
    "Cascadia Code",
    "Cascadia Mono",
    "Fira Code",
    "Fira Mono",
    "Source Code Pro",
    "Hack",
    "Ubuntu Mono",
    "DejaVu Sans Mono",
    "Noto Sans Mono",
    "Noto Mono",
    "Liberation Mono",
)

DEFAULT_EDITOR_SIZE = 11
DEFAULT_TERMINAL_SIZE = 10


def _settings() -> QSettings:
    return QSettings(APP_ID, APP_ID)


def _kde_fixed_family() -> str | None:
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        parser.read(Path.home() / ".config" / "kdeglobals", encoding="utf-8")
        value = parser.get("General", "fixed", fallback="")
    except (configparser.Error, OSError):
        return None
    return value.split(",")[0].strip() or None


# Fix szélességűnek jelölt, de kódhoz alkalmatlan családok (emoji, jelírás, szimbólum)
_NOT_FOR_CODE = ("emoji", "signwriting", "symbol", "dingbat")


def monospace_families() -> list[str]:
    """A telepített, kódhoz használható fix szélességű betűcsaládok."""
    return [
        f
        for f in QFontDatabase.families()
        if QFontDatabase.isFixedPitch(f) and not any(x in f.lower() for x in _NOT_FOR_CODE)
    ]


def default_family() -> str:
    installed = set(QFontDatabase.families())
    kde = _kde_fixed_family()
    if kde and kde in installed:
        return kde
    for family in PREFERRED:
        if family in installed:
            return family
    return QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()


def family() -> str:
    """A választott betűcsalád; ha nincs (vagy már nincs telepítve), az alapértelmezett."""
    chosen = str(_settings().value("fonts/family", "") or "")
    if chosen and chosen in QFontDatabase.families():
        return chosen
    return default_family()


def _size(key: str, default: int) -> int:
    try:
        return max(6, min(40, int(_settings().value(key, default))))
    except (TypeError, ValueError):
        return default


def editor_size() -> int:
    return _size("fonts/editor_size", DEFAULT_EDITOR_SIZE)


def terminal_size() -> int:
    return _size("fonts/terminal_size", DEFAULT_TERMINAL_SIZE)


def _make(size: int) -> QFont:
    font = QFont(family(), size)
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setFixedPitch(True)
    # Betűkötések ki (JetBrains Mono / Fira Code / Cascadia Code esetén számít)
    for tag in ("liga", "calt", "dlig"):
        try:
            font.setFeature(QFont.Tag(tag), 0)
        except (AttributeError, TypeError, ValueError):
            pass
    return font


def editor_font() -> QFont:
    return _make(editor_size())


def terminal_font() -> QFont:
    return _make(terminal_size())
