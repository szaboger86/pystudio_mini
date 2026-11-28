# ui/fonts.py
# -----------

"""
A kódszerkesztő és a terminál betűtípusa.

A program saját betűket is hoz (fonts/ mappa, mind SIL OFL licenc alatt):
JetBrains Mono, Cascadia Code, Fira Code, Source Code Pro. Ezeket induláskor
betölti (load_bundled_fonts), így rendszerbetű nélkül is ugyanúgy néz ki.

Alapértelmezés (ha a Beállításokban nincs mást választva):
  1. Source Code Pro (a beépített)
  2. ha valamiért nem töltődött be: a KDE-ben beállított fix szélességű betű
     (~/.config/kdeglobals, [General] fixed=)
  3. az első telepített a PREFERRED listából
  4. a Qt rendszer szerinti fix szélességű betűje

A betűkötések (ligatúrák, pl. "!=" → "≠") ki vannak kapcsolva: a terminál
cellarácsát elrontanák, a kódban pedig megtévesztők lehetnek.
"""

import configparser
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, Signal
from PySide6.QtGui import QFont, QFontDatabase

from app_version import APP_ID

# A beépített betűk mappája: fejlesztéskor a projektgyökér, telepítve
# /usr/share/pystudio-mini/fonts
FONTS_DIR = Path(__file__).resolve().parent.parent / "fonts"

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

# A beépített alapértelmezett kódbetű
DEFAULT_FAMILY = "Source Code Pro"

_bundled_loaded = False


def load_bundled_fonts() -> None:
    """A fonts/ mappa .ttf fájljainak betöltése (egyszer; a QApplication után hívandó)."""
    global _bundled_loaded
    if _bundled_loaded:
        return
    _bundled_loaded = True
    for path in sorted(FONTS_DIR.glob("*/*.ttf")):
        QFontDatabase.addApplicationFont(str(path))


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
    """A telepített és beépített, kódhoz használható fix szélességű betűcsaládok."""
    load_bundled_fonts()
    return [
        f
        for f in QFontDatabase.families()
        if QFontDatabase.isFixedPitch(f) and not any(x in f.lower() for x in _NOT_FOR_CODE)
    ]


def default_family() -> str:
    load_bundled_fonts()
    installed = set(QFontDatabase.families())
    if DEFAULT_FAMILY in installed:
        return DEFAULT_FAMILY
    kde = _kde_fixed_family()
    if kde and kde in installed:
        return kde
    for family in PREFERRED:
        if family in installed:
            return family
    return QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()


def family() -> str:
    """A választott betűcsalád; ha nincs (vagy már nincs telepítve), az alapértelmezett."""
    load_bundled_fonts()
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


# --- Nagyítás (Ctrl+görgő, Ctrl++ / Ctrl+- / Ctrl+0): a szerkesztő betűméretéhez adódik,
# minden nyitott szerkesztőre egyszerre hat, és újraindítás után is megmarad
ZOOM_KEY = "fonts/editor_zoom"


class _ZoomSignals(QObject):
    changed = Signal(int)  # az új tényleges betűméret (pt)


zoom_signals = _ZoomSignals()


def editor_zoom() -> int:
    try:
        return int(_settings().value(ZOOM_KEY, 0))
    except (TypeError, ValueError):
        return 0


def change_editor_zoom(step: int) -> int:
    """step = +1 / -1: nagyítás / kicsinyítés; 0: alaphelyzet. Az új méretet adja vissza."""
    base = editor_size()
    zoom = 0 if step == 0 else editor_zoom() + step
    zoom = max(6 - base, min(40 - base, zoom))
    _settings().setValue(ZOOM_KEY, zoom)
    zoom_signals.changed.emit(base + zoom)
    return base + zoom


def editor_font() -> QFont:
    return _make(max(6, min(40, editor_size() + editor_zoom())))


def zoom_percent() -> int:
    """A nagyítás százalékban az alap (Beállítások) betűmérethez képest – pl. 118."""
    base = editor_size()
    return round(max(6, min(40, base + editor_zoom())) * 100 / base)


def terminal_font() -> QFont:
    return _make(terminal_size())
