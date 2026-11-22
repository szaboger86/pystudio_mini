# ui/view_prefs.py
# ----------------

"""A Nézet menü pipálható beállításai (QSettings, újraindítás után is megmaradnak)."""

from PySide6.QtCore import QSettings

from app_version import APP_ID

RUFF = "view/ruff"
ERROR_LENS = "view/error_lens"
BOTTOM_PANEL = "view/bottom_panel"
STATUSBAR = "view/statusbar"
PROJECT_TREE = "view/project_tree"
PREVIEW = "view/preview"
TOOLBAR_MODE = "view/toolbar_mode"  # "standard" | "ribbon" (szalag – később)

_DEFAULTS = {
    RUFF: True,
    ERROR_LENS: True,
    BOTTOM_PANEL: True,
    STATUSBAR: True,
    PROJECT_TREE: True,
    PREVIEW: False,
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
