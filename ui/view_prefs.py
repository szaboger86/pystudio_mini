# ui/view_prefs.py
# ----------------

"""A Nézet menü pipálható beállításai (QSettings, újraindítás után is megmaradnak)."""

from PySide6.QtCore import QObject, QSettings, Signal

from app_version import APP_ID

RUFF = "view/ruff"
ERROR_LENS = "view/error_lens"
HOVER = "view/hover"  # súgó rámutatáskor (ui/hover.py)
BOTTOM_PANEL = "view/bottom_panel"
STATUSBAR = "view/statusbar"
PROJECT_TREE = "view/project_tree"
PREVIEW = "view/preview"
COMPLETION = "view/completion"  # kódkiegészítés gépelés közben (ui/completion.py)
MINIMAP = "view/minimap"  # kódtérkép a szerkesztő jobb szélén (ui/minimap.py)
GIT_GUTTER = "view/git_gutter"  # git-jelzés a sorszámoknál (ui/git_gutter.py)
CLAUDE_PANEL = "view/claude_panel"  # Claude Code panel a jobb szélen (ui/claude_panel.py)
TOOLBAR_MODE = "view/toolbar_mode"  # "standard" | "ribbon" (szalag, ui/ribbon.py)

_DEFAULTS = {
    RUFF: True,
    ERROR_LENS: True,
    HOVER: True,
    BOTTOM_PANEL: True,
    STATUSBAR: True,
    PROJECT_TREE: True,
    PREVIEW: False,
    MINIMAP: False,
    COMPLETION: True,
    GIT_GUTTER: True,
    CLAUDE_PANEL: False,
}


def _settings() -> QSettings:
    return QSettings(APP_ID, APP_ID)


def enabled(key: str) -> bool:
    return bool(_settings().value(key, _DEFAULTS[key], type=bool))


def set_enabled(key: str, value: bool) -> None:
    _settings().setValue(key, bool(value))


def toolbar_mode() -> str:
    value = str(_settings().value(TOOLBAR_MODE, "standard"))
    return value if value in ("standard", "ribbon") else "standard"


def set_toolbar_mode(mode: str) -> None:
    if mode in ("standard", "ribbon"):
        _settings().setValue(TOOLBAR_MODE, mode)


# --- Láthatatlan karakterek (Nézet menü + Beállítások → Megjelenés → Szerkesztő) ----

WHITESPACE = "editor/whitespace"
UNICODE_HIGHLIGHT = "editor/unicode_highlight"

# Szóközök / tabulátorok jelzése (· = szóköz, → = tabulátor)
WHITESPACE_MODES = {
    "none": ("Nem jelöli", "A szóközök és tabulátorok nem látszanak."),
    "trailing": ("Csak a sorvégi, felesleges szóközöket (alapértelmezett)",
                 ("A sor végén maradt szóközök és tabulátorok látszanak – ezek a diffben "
                 "„változásnak” tűnnek, és a Ruff is jelzi őket (W291).")),
    "selection": ("Kijelöléskor", "Csak a kijelölt szövegben látszanak (VSCode alapértelmezése)."),
    "all": ("Mindig, mindenhol", "Minden szóköz ·, minden tabulátor → jellel látszik."),
}
DEFAULT_WHITESPACE = "trailing"

_cache: dict[str, object] = {}


class _EditorPrefSignals(QObject):
    changed = Signal()


# Nézet menü / Beállítások változtatásakor: a szerkesztők újrarajzolnak, a menük igazodnak
editor_prefs = _EditorPrefSignals()


def whitespace_mode() -> str:
    if WHITESPACE not in _cache:
        value = str(_settings().value(WHITESPACE, DEFAULT_WHITESPACE))
        _cache[WHITESPACE] = value if value in WHITESPACE_MODES else DEFAULT_WHITESPACE
    return _cache[WHITESPACE]


def set_whitespace_mode(mode: str) -> None:
    _settings().setValue(WHITESPACE, mode)
    _cache[WHITESPACE] = mode
    editor_prefs.changed.emit()


def unicode_highlight() -> bool:
    """Gyanús, láthatatlan Unicode-karakterek (NBSP, nulla szélességű szóköz, BOM…) kiemelése."""
    if UNICODE_HIGHLIGHT not in _cache:
        _cache[UNICODE_HIGHLIGHT] = bool(_settings().value(UNICODE_HIGHLIGHT, True, type=bool))
    return _cache[UNICODE_HIGHLIGHT]


def set_unicode_highlight(on: bool) -> None:
    _settings().setValue(UNICODE_HIGHLIGHT, bool(on))
    _cache[UNICODE_HIGHLIGHT] = bool(on)
    editor_prefs.changed.emit()
