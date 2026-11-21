# ui/color_scheme.py
# ------------------

"""
Világos / sötét színmód (a Pénzügyi Napló color_scheme.py mintájára).

Felelősség:
    - a világos QSS-ből sötét változat előállítása betöltéskor (to_dark_qss),
      így nincs második, kézzel karbantartott QSS-másolat: ha a világos QSS
      változik, a sötét automatikusan követi
    - világos / sötét QPalette a QSS által nem stílusozott widgetekhez
      (pl. rendszer-dialógusok, QMessageBox)
    - rendszertéma-ikonok (pl. Breeze), sötét módban világosra színezve

Színátalakítás elve (HLS térben):
    - a világosság megfordul, a színárnyalat (hue) megmarad
    - a középtónusú kiemelőszínek nagyjából maradnak
    - a sötétté vált hátterek és keretek semleges szürkék lesznek
    - a fekete árnyékok (rgba(0, 0, 0, a)) változatlanok maradnak

A kézi finomhangolások a styles/<stílus>_dark.qss fájlokban vannak, ezeket a
to_dark_qss() kimenete után kell fűzni.
"""

from __future__ import annotations

import colorsys
import configparser
import re
from pathlib import Path

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QIcon, QImage, QPalette, QPixmap

_DARK_L_MIN = 0.094
_DARK_L_MAX = 0.94
_DARK_NEUTRAL_L = 0.40

_HEX_RE = re.compile(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
_RGB_RE = re.compile(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([0-9.]+)\s*)?\)")


def _transform_rgb(r: int, g: int, b: int) -> tuple[int, int, int]:
    """Egy világos témára szánt RGB szín sötét témás megfelelője."""
    h, light, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
    new_l = _DARK_L_MIN + (1.0 - light) * (_DARK_L_MAX - _DARK_L_MIN)
    # Középtónusú, telített kiemelőszínek maradjanak jól láthatók
    if s > 0.35 and 0.25 < light < 0.65:
        new_l = max(new_l, 0.55)
    # Sötétté vált pasztell hátterek, keretek: semleges szürke
    if new_l < _DARK_NEUTRAL_L:
        s = 0.0
    nr, ng, nb = colorsys.hls_to_rgb(h, new_l, s)
    return round(nr * 255), round(ng * 255), round(nb * 255)


def _hex_sub(match: re.Match) -> str:
    value = match.group(1)
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    r, g, b = (int(value[i : i + 2], 16) for i in (0, 2, 4))
    nr, ng, nb = _transform_rgb(r, g, b)
    return f"#{nr:02x}{ng:02x}{nb:02x}"


def _rgb_sub(match: re.Match) -> str:
    r, g, b = (int(match.group(i)) for i in (1, 2, 3))
    alpha = match.group(4)
    if (r, g, b) == (0, 0, 0):
        return match.group(0)
    nr, ng, nb = _transform_rgb(r, g, b)
    if alpha is None:
        return f"rgb({nr}, {ng}, {nb})"
    return f"rgba({nr}, {ng}, {nb}, {alpha})"


def to_dark_qss(qss: str) -> str:
    """Világos QSS összes színének átalakítása sötét témásra."""
    qss = _HEX_RE.sub(_hex_sub, qss)
    return _RGB_RE.sub(_rgb_sub, qss)


def to_dark_color(color: str) -> str:
    """Egyetlen "#rrggbb" szín sötét témás megfelelője (Python-kódbeli színekhez)."""
    return _HEX_RE.sub(_hex_sub, color)


def _palette(colors: dict[str, str], muted: str) -> QPalette:
    p = QPalette()
    role = QPalette.ColorRole
    for name, value in colors.items():
        p.setColor(getattr(role, name), QColor(value))
    for r in (role.WindowText, role.Text, role.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, r, QColor(muted))
    return p


def light_palette() -> QPalette:
    """Világos (Breeze-szerű) QPalette a QSS által nem stílusozott widgetekhez."""
    return _palette(
        {
            "Window": "#eff0f1",
            "WindowText": "#232629",
            "Base": "#ffffff",
            "AlternateBase": "#f7f7f7",
            "Text": "#232629",
            "Button": "#fcfcfc",
            "ButtonText": "#232629",
            "BrightText": "#ffffff",
            "Highlight": "#3daee9",
            "HighlightedText": "#ffffff",
            "ToolTipBase": "#f7f7f7",
            "ToolTipText": "#232629",
            "PlaceholderText": "#707d8a",
            "Link": "#2980b9",
            "Light": "#ffffff",
            "Midlight": "#d5d7d9",
            "Mid": "#bcbebf",
            "Dark": "#9a9c9d",
            "Shadow": "#474a4c",
        },
        muted="#a0a5aa",
    )


def dark_palette() -> QPalette:
    """Sötét QPalette a QSS által nem stílusozott widgetekhez."""
    return _palette(
        {
            "Window": "#202326",
            "WindowText": "#f0f0f0",
            "Base": "#181a1c",
            "AlternateBase": "#232629",
            "Text": "#f0f0f0",
            "Button": "#2f3236",
            "ButtonText": "#f0f0f0",
            "BrightText": "#ffffff",
            "Highlight": "#3daee9",
            "HighlightedText": "#ffffff",
            "ToolTipBase": "#2f3236",
            "ToolTipText": "#ffffff",
            "PlaceholderText": "#8a8a8a",
            "Link": "#60a5fa",
            # 3D-szerepek: alapból fehérek maradnának, sötétben éles csíkként látszanának
            "Light": "#3f3f3f",
            "Midlight": "#2f2f2f",
            "Mid": "#262626",
            "Dark": "#141414",
            "Shadow": "#000000",
        },
        muted="#8a8a8a",
    )


# ----- Rendszertéma-ikonok -----
#
# Az eszköztár / menü ikonjai rendszertéma-ikonok (pl. Breeze). A világos
# rendszertéma ezeket sötétszürkére rajzolja - sötét háttéren szinte eltűnnek,
# ezért sötét módban átszínezzük őket (a színes részek változatlanok maradnak).

DARK_ICON_COLOR = "#c4c4c4"
_ICON_SIZES = (16, 22, 24, 32, 48)
_icon_cache: dict[tuple[str, str, bool], QIcon] = {}
_icon_state = {"base": "", "tint": False}

_ICON_DIRS = (Path.home() / ".local/share/icons", Path("/usr/share/icons"))


def _theme_exists(name: str) -> bool:
    return any((folder / name / "index.theme").exists() for folder in _ICON_DIRS)


def _base_icon_theme() -> str:
    """A felhasználó világos ikontémája (pl. "breeze"): a KDE beállításából,
    vagy amit a Qt platform-plugin (rendszer PySide6 esetén) már beállított."""
    if _icon_state["base"]:
        return _icon_state["base"]
    theme = QIcon.themeName()
    if theme in ("", "hicolor"):
        theme = "breeze"
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            parser.read(Path.home() / ".config" / "kdeglobals", encoding="utf-8")
            theme = parser.get("Icons", "Theme", fallback=theme)
        except (configparser.Error, OSError):
            pass
    theme = theme.removesuffix("-dark")
    _icon_state["base"] = theme
    return theme


def ensure_icon_theme(dark: bool = False) -> None:
    """Rendszertéma-ikonok beállítása a színmódhoz.

    - A pip-ből telepített PySide6 nem látja a rendszer ikontémáját (nincs KDE
      platform-plugin), ezért a keresési utat és a téma nevét magunk adjuk meg.
    - Sötét módban, ha van a témának sötét párja (pl. breeze-dark), azt
      használjuk; ha nincs, a világos ikonokat színezzük át (themed_icon).
    """
    paths = QIcon.themeSearchPaths()
    for folder in _ICON_DIRS:
        if str(folder) not in paths:
            paths.append(str(folder))
    QIcon.setThemeSearchPaths(paths)

    base = _base_icon_theme()
    dark_variant = f"{base}-dark"
    if dark and _theme_exists(dark_variant):
        QIcon.setThemeName(dark_variant)
        _icon_state["tint"] = False
    else:
        QIcon.setThemeName(base)
        _icon_state["tint"] = dark
    QIcon.setFallbackThemeName("breeze")


def _tint_image(image: QImage, color: QColor) -> QImage:
    img = image.convertToFormat(QImage.Format.Format_ARGB32)
    tr, tg, tb = color.red(), color.green(), color.blue()
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            a = c.alpha()
            if a == 0:
                continue
            # csak a sötét, szürkés képpontok: a színes ikonrészek maradnak
            if c.hslSaturationF() < 0.25 and c.lightnessF() < 0.5:
                img.setPixelColor(x, y, QColor(tr, tg, tb, a))
    return img


def themed_icon(name: str, dark: bool, fallback=None) -> QIcon:
    """Rendszertéma-ikon név alapján. Sötét módban a téma sötét párja (pl.
    breeze-dark), vagy ha az nincs, világosszürkére színezett ikon.
    Ha a rendszer ikontémájában nincs ilyen, a fallback() (saját SVG) adja."""
    tint = dark and _icon_state["tint"]
    key = (name, QIcon.themeName(), tint)
    if key in _icon_cache:
        return _icon_cache[key]

    icon = QIcon.fromTheme(name)
    if icon.isNull():
        icon = fallback() if fallback is not None else icon
    elif tint:
        color = QColor(DARK_ICON_COLOR)
        tinted = QIcon()
        for size in _ICON_SIZES:
            for mode in (QIcon.Mode.Normal, QIcon.Mode.Active):
                pm = icon.pixmap(QSize(size, size), mode)
                if not pm.isNull():
                    tinted.addPixmap(QPixmap.fromImage(_tint_image(pm.toImage(), color)), mode)
        if not tinted.isNull():
            icon = tinted
    _icon_cache[key] = icon
    return icon
