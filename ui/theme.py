# ui/theme.py
# -----------

"""
Stílusok, színmód és a Python-oldali színek (a Pénzügyi Napló mintájára).

A megjelenés három független részből áll:
  - stílus (STYLES): a ui/styles/<név>_style.qss fájl (Breeze, Modern, Klasszikus)
  - színmód: világos / sötét. A sötét QSS-t a program a világosból állítja elő
    (ui/color_scheme.py: to_dark_qss), utána jönnek a <név>_style_dark.qss
    kézi finomhangolásai.
  - szerkesztő-téma: a kódszerkesztő és a szintaxis-kiemelés színei (Kate Breeze
    Light / Dark), a felülettől függetlenül választható.
A terminál mindig a Konsole Breeze sémáját használja.

A QSS-ben nem érhető el színeket (szintaxis-kiemelés, terminál, aláhúzások) a
Python-kód a color("kulcs") függvénnyel kéri le a PALETTE-ből.
"""

from pathlib import Path

from PySide6.QtCore import QObject, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from app_version import APP_ID
from ui.color_scheme import dark_palette, ensure_icon_theme, light_palette, to_dark_qss

STYLES_DIR = Path(__file__).resolve().parent / "styles"

# kulcs → (megjelenített név, QSS fájl)
STYLES: dict[str, tuple[str, str]] = {
    "breeze": ("Breeze", "breeze_style.qss"),
    "modern": ("Modern", "modern_style.qss"),
    "classic": ("Klasszikus", "classic_style.qss"),
}
DEFAULT_STYLE = "breeze"

COLOR_SCHEMES = {"light": "Világos", "dark": "Sötét"}
DEFAULT_COLOR_SCHEME = "light"

EDITOR_THEMES = {"dark": "Breeze sötét", "light": "Breeze világos"}
DEFAULT_EDITOR = "dark"

# --- Python-oldali felületszínek (amit nem a QSS rajzol) ---------------------
CHROME: dict[str, dict[str, str]] = {
    "light": {
        "window-text": "#232629",
        "placeholder": "#707D8A",
        "menu-header": "#2980B9",
        "diag-error": "#DA4453",
        "diag-warning": "#F67400",
        "danger-soft": "#E57373",  # halvány piros: veszélyes menüpont (Ág törlése…)
    },
    "dark": {
        "window-text": "#F0F0F0",
        "placeholder": "#8A8A8A",
        "menu-header": "#3DAEE9",
        "diag-error": "#ED5565",
        "diag-warning": "#FDBC4B",
        "danger-soft": "#EF9A9A",
    },
}

# --- Szerkesztő (a Kate "Breeze Light" / "Breeze Dark" sémák alapján) -------
EDITOR: dict[str, dict[str, str]] = {
    "light": {
        "editor-background": "#FFFFFF",
        "editor-foreground": "#1F1C1B",
        "editor-selection": "#94CAEF",
        "gutter-background": "#F8F7F6",
        "gutter-foreground": "#A0A09F",
        "syntax-keyword": "#1F1C1B",
        "syntax-number": "#B08000",
        "syntax-definition": "#644A9B",
        "syntax-string": "#BF0303",
        "syntax-comment": "#898887",
        "underline-error": "#DA4453",
        "underline-warning": "#F67400",
    },
    "dark": {
        "editor-background": "#232629",
        "editor-foreground": "#CFCFC2",
        "editor-selection": "#2D5C76",
        "gutter-background": "#2A2E32",
        "gutter-foreground": "#7A7C7D",
        "syntax-keyword": "#3DAEE9",
        "syntax-number": "#F67400",
        "syntax-definition": "#8E44AD",
        "syntax-string": "#F44F4F",
        "syntax-comment": "#7A7C7D",
        "underline-error": "#DA4453",
        "underline-warning": "#FDBC4B",
    },
}

# --- Terminál (beépített konzol) ---------------------------------------------
# "dark": a Konsole "Breeze" sémája; "light": fehér háttér – a fehér / sárga ANSI-színek
# itt sötétebbek, hogy fehéren is olvashatók maradjanak (a VSCode világos terminálja alapján).
TERMINAL_THEMES = {"dark": "Breeze sötét (Konsole)", "light": "Fehér"}
DEFAULT_TERMINAL = "dark"
TERMINAL: dict[str, dict[str, str]] = {
    "dark": {
        "terminal-background": "#232627",
        "terminal-foreground": "#FCFCFC",
        "terminal-selection": "#2D5C76",
        "ansi-black": "#232627",
        "ansi-red": "#ED1515",
        "ansi-green": "#11D116",
        "ansi-yellow": "#F67400",
        "ansi-blue": "#1D99F3",
        "ansi-magenta": "#9B59B6",
        "ansi-cyan": "#1ABC9C",
        "ansi-white": "#FCFCFC",
        "ansi-brightblack": "#7F8C8D",
        "ansi-brightred": "#C0392B",
        "ansi-brightgreen": "#1CDC9A",
        "ansi-brightyellow": "#FDBC4B",
        "ansi-brightblue": "#3DAEE9",
        "ansi-brightmagenta": "#8E44AD",
        "ansi-brightcyan": "#16A085",
        "ansi-brightwhite": "#FFFFFF",
    },
    "light": {
        "terminal-background": "#FFFFFF",
        "terminal-foreground": "#232629",
        "terminal-selection": "#ADD6FF",
        "ansi-black": "#000000",
        "ansi-red": "#CD3131",
        "ansi-green": "#00A000",
        "ansi-yellow": "#949800",
        "ansi-blue": "#0451A5",
        "ansi-magenta": "#BC05BC",
        "ansi-cyan": "#0598BC",
        "ansi-white": "#555555",
        "ansi-brightblack": "#666666",
        "ansi-brightred": "#CD3131",
        "ansi-brightgreen": "#14A014",
        "ansi-brightyellow": "#B5BA00",
        "ansi-brightblue": "#0451A5",
        "ansi-brightmagenta": "#BC05BC",
        "ansi-brightcyan": "#0598BC",
        "ansi-brightwhite": "#A5A5A5",
    },
}

# Az aktuális, összefésült paletta (apply_theme tölti fel; a kód innen olvas)
PALETTE: dict[str, str] = {**CHROME["light"], **EDITOR[DEFAULT_EDITOR], **TERMINAL[DEFAULT_TERMINAL]}
_state = {"dark": False, "qss": ""}


class _ThemeSignals(QObject):
    changed = Signal()


# Témaváltáskor a widgetek erre feliratkozva frissítik magukat
theme_signals = _ThemeSignals()


def color(key: str) -> QColor:
    return QColor(PALETTE[key])


def current_palette() -> QPalette:
    """Az aktuális színmód QPalette-je (az ablakokra közvetlenül kerül, így a
    rendszertéma futás közbeni váltása nem írhatja felül)."""
    return dark_palette() if _state["dark"] else light_palette()


def current_stylesheet() -> str:
    """Az aktuális teljes QSS. Az ablakok (MiniIDE) a saját setStyleSheet-jükkel
    teszik fel – NEM az egész alkalmazásra (lásd apply_theme)."""
    return _state["qss"]


def is_dark() -> bool:
    """Ténylegesen sötét-e a felület (az ikonok színezéséhez)."""
    return _state["dark"]


def _settings() -> QSettings:
    return QSettings(APP_ID, APP_ID)


def style_mode() -> str:
    value = str(_settings().value("appearance/style", DEFAULT_STYLE))
    return value if value in STYLES else DEFAULT_STYLE


def color_scheme() -> str:
    settings = _settings()
    # régebbi beállítás ("appearance/chrome") átvétele
    value = str(settings.value("appearance/scheme", settings.value("appearance/chrome", "")))
    return value if value in COLOR_SCHEMES else DEFAULT_COLOR_SCHEME


def editor_theme() -> str:
    value = str(_settings().value("appearance/editor", DEFAULT_EDITOR))
    return value if value in EDITOR else DEFAULT_EDITOR


def terminal_theme() -> str:
    value = str(_settings().value("appearance/terminal", DEFAULT_TERMINAL))
    return value if value in TERMINAL else DEFAULT_TERMINAL


def set_terminal_theme(key: str) -> None:
    """A konzol színe azonnal (a konzol jobbklikkes menüjéből is): csak a terminál
    színei cserélődnek, a felület többi része érintetlen."""
    if key not in TERMINAL:
        return
    _settings().setValue("appearance/terminal", key)
    PALETTE.update(TERMINAL[key])
    theme_signals.changed.emit()


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _statusbar_qss(dark: bool) -> str:
    """A főablak állapotsora: sötétebb kék, fehér szöveggel."""
    bg, edge = ("#174e72", "#113b57") if dark else ("#1d5f8a", "#164a6c")
    return f"""

QStatusBar {{ background-color: {bg}; color: #ffffff; border-top: 1px solid {edge}; }}
QStatusBar QLabel, QStatusBar QToolButton {{ color: #ffffff; background: transparent; }}
QStatusBar QToolButton:hover {{ background-color: rgba(255, 255, 255, 40); }}
"""


def build_stylesheet(style: str, dark: bool, editor: str) -> str:
    """A teljes QSS: stílusfájl (+ sötétítés és kézi finomhangolás) + szerkesztő."""
    qss_path = STYLES_DIR / STYLES[style][1]
    # A szalag (ribbon) saját, hófehér stílusa – mindegyik stílushoz; sötét módban ez is sötétedik
    qss = _read(qss_path) + "\n\n" + _read(STYLES_DIR / "ribbon.qss")
    if dark:
        qss = to_dark_qss(qss) + "\n\n" + _read(qss_path.with_name(qss_path.stem + "_dark.qss"))

    # Helyőrzők: a színmódnak megfelelő SVG-k (ui/styles/icons)
    variant = "dark" if dark else "light"
    icons = STYLES_DIR / "icons"
    for placeholder, name in (
        ("{{ARROW_DOWN}}", f"down-arrow-{variant}.svg"),
        ("{{ARROW_UP}}", f"up-arrow-{variant}.svg"),
        ("{{CLOSE_HOVER}}", "close-hover.svg"),
        ("{{CLOSE}}", f"close-{variant}.svg"),
    ):
        qss = qss.replace(placeholder, (icons / name).as_posix())

    qss += _statusbar_qss(dark)

    # A kódszerkesztő színei a szerkesztő-témából (ezt nem sötétítjük)
    colors = EDITOR[editor]
    qss += f"""

CodeEditor {{
    background-color: {colors["editor-background"]};
    color: {colors["editor-foreground"]};
    selection-background-color: {colors["editor-selection"]};
    border: none;
}}
"""
    return qss


_PALETTE_CLASSES = ("QMenu", "QToolTip", "QComboBox", "QAbstractItemView", "QMenuBar")
_guard = None


def _apply_palette(app: QApplication, dark: bool) -> None:
    """Az app palettája, az osztály-paletták, és minden már létező felső szintű ablaké."""
    palette = dark_palette() if dark else light_palette()
    app.setPalette(palette)
    for cls in _PALETTE_CLASSES:
        app.setPalette(palette, cls)
    for window in app.topLevelWidgets():
        window.setPalette(palette)


class _PaletteGuard(QObject):
    """A teljes programra: a rendszertéma futás közbeni váltása ne írhassa át a
    színeket. Váltáskor az app- és osztály-paletta, valamint minden nyitott felső
    szintű ablak (Beállítások, Napló, önálló Claude ablak…) visszakapja a témánkat;
    a szülős párbeszédablakok a főablaktól öröklik."""

    def __init__(self, app: QApplication):
        super().__init__(app)
        self._app = app
        app.styleHints().colorSchemeChanged.connect(lambda _s: self._reapply())
        app.paletteChanged.connect(lambda _p: self._reapply() if self._drifted() else None)

    def _want(self) -> QPalette:
        return dark_palette() if _state["dark"] else light_palette()

    def _drifted(self) -> bool:
        role = QPalette.ColorRole.Window
        return self._app.palette().color(role) != self._want().color(role)

    def _reapply(self) -> None:
        # A Qt a váltás után még átírhatja a palettát, ezért egy kört várunk
        QTimer.singleShot(0, self._fix)

    def _fix(self) -> None:
        dark = _state["dark"]
        scheme = Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light
        self._app.styleHints().setColorScheme(scheme)
        _apply_palette(self._app, dark)


def _watch_system_scheme(app: QApplication) -> None:
    global _guard
    if _guard is None:
        _guard = _PaletteGuard(app)


def apply_theme(app: QApplication):
    """Megjelenés alkalmazása (induláskor és a Beállításokból élőben is)."""
    style, scheme, editor = style_mode(), color_scheme(), editor_theme()
    dark = scheme == "dark"
    _state["dark"] = dark

    PALETTE.clear()
    PALETTE.update(CHROME[scheme])
    PALETTE.update(EDITOR[editor])
    PALETTE.update(TERMINAL[terminal_theme()])

    ensure_icon_theme(dark)
    app.setStyle("Fusion")
    # A Qt színsémáját az app saját témájához rögzítjük: a rendszer (Breeze) futás közbeni
    # váltása ne írja át a QMenu & társai osztály-palettáját (különben a menü szövege
    # olvashatatlan lesz, amíg újra nem indul a program).
    app.styleHints().setColorScheme(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)
    _apply_palette(app, dark)
    _watch_system_scheme(app)
    # A QSS-t szándékosan NEM az alkalmazásra tesszük (a Pénzügyi Napló mintájára
    # a főablakra kerül): a KDE saját párbeszédablakai (fájlválasztó) ugyanabban a
    # folyamatban futnak, és az alkalmazás-szintű QSS félig rájuk is hatna –
    # a háttér a miénk, a szövegszín a KDE-é lenne, ami olvashatatlan.
    _state["qss"] = build_stylesheet(style, dark, editor)
    app.setStyleSheet("")
    theme_signals.changed.emit()
