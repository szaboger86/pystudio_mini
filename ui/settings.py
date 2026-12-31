# ui/settings.py
# --------------

"""
Alkalmazásbeállítások (QSettings) és a Beállítások ablak.

Felépítés (a Pénzügyi Napló Beállítások ablakának mintájára):
- Bal oldalon kategóriagombok (Általános, Megjelenés, Mentés, Claude, Futtatás, Git).
- A Megjelenés oldal fülekre oszlik: Általános / Színek / Szerkesztő / Git nézet.
- A Claude oldal fülei: Fiók / Kódmagyarázat / AI-segédek / Claude Code panel / MCP-szerverek.
- Jobb oldalon QStackedWidget mutatja az aktuális beállítási oldalt:
  oldalcím, rövid leírás, szakaszcímek.
- A változások azonnal érvényesek; az ablak alján csak „Bezárás” gomb van.
- Az objectName-ek (settingsSidebar, settingsCategoryButton, settingsPageTitle,
  settingsSectionTitle, ...) alapján a ui/styles/*.qss fájlok stílusozzák.
"""

import html
from collections.abc import Callable

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app_version import APP_ID
from ui import (
    claude_account,
    claude_history,
    claude_mcp,
    claude_panel,
    claude_storage,
    explain,
    fonts,
    indent,
    local_history,
    session,
    view_prefs,
)
from ui.terminal import available_terminals
from ui.theme import (
    COLOR_SCHEMES,
    EDITOR_THEMES,
    STYLES,
    TERMINAL_THEMES,
    color_scheme,
    current_palette,
    editor_theme,
    style_mode,
    terminal_theme,
)

RUN_MODES = {
    "terminal": "Beépített terminálban (interaktív shell a panelben)",
    "external": "Külső terminálablakban",
}
DEFAULT_RUN_MODE = "terminal"

TOOLBAR_STYLES = {
    "beside": ("Szöveg az ikonok mellett", Qt.ToolButtonStyle.ToolButtonTextBesideIcon),
    "under": ("Szöveg az ikonok alatt", Qt.ToolButtonStyle.ToolButtonTextUnderIcon),
    "icons": ("Csak ikonok", Qt.ToolButtonStyle.ToolButtonIconOnly),
    "text": ("Csak szöveg", Qt.ToolButtonStyle.ToolButtonTextOnly),
}
DEFAULT_TOOLBAR_STYLE = "beside"

# Ágváltás, ha vannak nem commitolt változások (a "vscode" a VSCode viselkedése)
SWITCH_MODES = {
    "vscode": ("VSCode-szerű (alapértelmezett)",
               ("A változások jönnek az új ágra (git switch). Ha ütköznének, kérdez: "
               "Stash & Checkout / Migrate Changes / Force Checkout.")),
    "ask": ("Mindig kérdezzen",
            "Ha van nem commitolt változás, minden ágváltás előtt választhatsz."),
    "autostash": ("Ágonkénti automatikus félretétel (auto-stash)",
                  ("Minden ág megtartja a saját félbehagyott munkáját: váltáskor stash-be "
                  "kerül, visszaváltáskor magától visszajön.")),
}
DEFAULT_SWITCH_MODE = "vscode"

# Git nézet – a commit megtekintése ablak fülei (Összesítés / Összehasonlítás)
TAB_WIDTHS = {
    "wide": ("Széles fülek – a kettő együtt kitölti a teljes szélességet",
             "Mint egy kétfülű kapcsoló: egy fül az ablak fele."),
    "narrow": ("Keskeny fülek – a felirat szélességéhez igazodnak",
               "Mint a böngészőfülek; a fülsáv többi része üres marad."),
}
DEFAULT_TAB_WIDTH = "wide"

# Git nézet – az Összehasonlítás fül elrendezése
DIFF_LAYOUTS = {
    "side": ("Egymás mellett – bal: előtte, jobb: utána (alapértelmezett)",
             "Mint a VSCode összehasonlító nézete; széles ablakban kényelmes."),
    "stacked": ("Egymás alatt – felül: előtte, alul: utána",
                "Hosszú sorokhoz jobb: mindkét változat teljes szélességben látszik."),
}
DEFAULT_DIFF_LAYOUT = "side"

# Állapotsor: GitHub-művelet közben (ui/progress_widgets.py)
PROGRESS_STYLES = {
    "classic": ("Hagyományos csík (alapértelmezett)",
                "Kitöltődik, ahogy a git halad (pl. feltöltés 45%); amíg nincs százalék, ide-oda fut."),
    "knightrider": ("Knight Rider fénycsík",
                    "Kék fénypont fut oda-vissza, halványuló csóvával; a százalék a felirat mellett."),
}
DEFAULT_PROGRESS_STYLE = "classic"


def app_settings() -> QSettings:
    return QSettings(APP_ID, APP_ID)


def run_mode() -> str:
    mode = app_settings().value("run/mode", DEFAULT_RUN_MODE)
    return mode if mode in RUN_MODES else DEFAULT_RUN_MODE


def external_terminal() -> str | None:
    """A választott külső terminál programneve; None = automatikus."""
    return app_settings().value("run/external_terminal", "") or None


# GitHub / távoli tároló: a Git panel Letöltés / Frissítés / Feltöltés gombjai és az ágmenü
# „Távoli ágak” része. Csak akkor számít, ha a projektnek van távoli tárolója (git remote).
REMOTE_MODES = {
    "on": ("Használom (alapértelmezett)",
           ("Letöltés (fetch), Frissítés (pull) és Feltöltés (push) gomb a Git panelen; az ágmenüben "
           "a távoli ágak is látszanak. Feltöltés előtt mindig rákérdez, felülírás (force push) nincs.")),
    "disabled": ("Nem használom – a gombok szürkén látszanak",
                 "A távoli ágak és az eltérések (↑ ↓) látszanak, de letölteni / feltölteni nem lehet."),
    "hidden": ("Nem használom – a távoli rész rejtve",
               "Mintha nem is lenne távoli tároló: csak a helyi ágak látszanak."),
}
DEFAULT_REMOTE_MODE = "on"


def remote_mode() -> str:
    mode = str(app_settings().value("git/remote_mode", DEFAULT_REMOTE_MODE))
    return mode if mode in REMOTE_MODES else DEFAULT_REMOTE_MODE


def branch_switch_mode() -> str:
    mode = app_settings().value("git/switch_mode", DEFAULT_SWITCH_MODE)
    return mode if mode in SWITCH_MODES else DEFAULT_SWITCH_MODE


def progress_style() -> str:
    value = str(app_settings().value("appearance/progress_style", DEFAULT_PROGRESS_STYLE))
    return value if value in PROGRESS_STYLES else DEFAULT_PROGRESS_STYLE


def diff_layout() -> str:
    value = str(app_settings().value("git/diff_layout", DEFAULT_DIFF_LAYOUT))
    return value if value in DIFF_LAYOUTS else DEFAULT_DIFF_LAYOUT


def git_tab_width() -> str:
    value = str(app_settings().value("git/tab_width", DEFAULT_TAB_WIDTH))
    return value if value in TAB_WIDTHS else DEFAULT_TAB_WIDTH


def toolbar_style_key() -> str:
    key = str(app_settings().value("appearance/toolbar_style", DEFAULT_TOOLBAR_STYLE))
    return key if key in TOOLBAR_STYLES else DEFAULT_TOOLBAR_STYLE


def toolbar_style() -> Qt.ToolButtonStyle:
    return TOOLBAR_STYLES[toolbar_style_key()][1]


class SettingsDialog(QDialog):
    """Az alkalmazás Beállítások ablaka.

    on_appearance_changed: a megjelenés (stílus, színmód, szerkesztő, eszköztár)
    változásakor hívódik, hogy a főablak(ok) azonnal frissüljenek.
    on_reset_layout: a panelméretek alaphelyzetbe állítása.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        on_appearance_changed: Callable[[], None] | None = None,
        on_reset_layout: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_appearance_changed = on_appearance_changed or (lambda: None)
        self._on_reset_layout = on_reset_layout or (lambda: None)

        self.setWindowTitle("Beállítások")
        self.setObjectName("settingsDialog")
        # A dialógus külön ablak: nem örökli a főablak palettáját, ezért magunk adjuk
        # (a rendszertéma váltása közben sem szabad rossz színnel megnyílnia)
        self.setPalette(current_palette())
        self.resize(820, 560)

        # A bal oldali kategóriagombok: egyszerre csak egy aktív
        self.category_group = QButtonGroup(self)
        self.category_group.setExclusive(True)

        # A jobb oldali tartalomterület: a kategóriákhoz tartozó oldalak
        self.stack = QStackedWidget()
        self.stack.setObjectName("settingsStack")

        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(14, 14, 14, 14)
        main_layout.setSpacing(14)
        main_layout.addWidget(self._build_sidebar())
        main_layout.addWidget(self._build_content_area(), 1)

        self.general_btn.setChecked(True)
        self._show_page("general")

    # ------------------------------------------------------------ váz

    def _build_sidebar(self) -> QWidget:
        sidebar = QFrame()
        sidebar.setObjectName("settingsSidebar")
        sidebar.setFixedWidth(180)

        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(10, 12, 10, 12)
        layout.setSpacing(6)

        self.general_btn = self._create_category_button("Általános", "general")
        self.appearance_btn = self._create_category_button("Megjelenés", "appearance")
        self.save_btn = self._create_category_button("Mentés", "save")
        self.claude_btn = self._create_category_button("Claude", "claude")
        self.run_btn = self._create_category_button("Futtatás", "run")
        self.git_btn = self._create_category_button("Git", "git")

        layout.addWidget(self.general_btn)
        layout.addWidget(self.appearance_btn)
        layout.addWidget(self.save_btn)
        layout.addWidget(self.claude_btn)
        layout.addWidget(self.run_btn)
        layout.addWidget(self.git_btn)
        layout.addStretch(1)
        return sidebar

    def _create_category_button(self, text: str, page_key: str) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("settingsCategoryButton")
        button.setCheckable(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.category_group.addButton(button)
        button.clicked.connect(lambda: self._show_page(page_key))
        return button

    def _show_page(self, key: str) -> None:
        self.stack.setCurrentIndex(self._page_index[key])

    def _build_content_area(self) -> QWidget:
        content = QFrame()
        content.setObjectName("settingsContent")

        layout = QVBoxLayout(content)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        self._page_index: dict[str, int] = {}
        for key, page in (
            ("general", self._build_general_page()),
            ("appearance", self._build_appearance_page()),
            ("save", self._build_save_page()),
            ("claude", self._build_claude_page()),
            ("run", self._build_run_page()),
            ("git", self._build_git_page()),
        ):
            # A Megjelenés oldalon a fülek tartalma görget külön-külön
            holder = page if key in ("appearance", "claude") else self._scrollable(page)
            self._page_index[key] = self.stack.addWidget(holder)
        layout.addWidget(self.stack)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        close_btn = QPushButton("Bezárás")
        close_btn.setObjectName("settingsCloseButton")
        close_btn.clicked.connect(self.accept)
        button_row.addWidget(close_btn)
        layout.addLayout(button_row)
        return content

    @staticmethod
    def _scrollable(page: QWidget) -> QScrollArea:
        """Egy beállítási oldal görgethető tartóba csomagolva (keret és saját háttér nélkül)."""
        scroll = QScrollArea()
        scroll.setObjectName("settingsPageScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setObjectName("settingsPageViewport")
        scroll.setWidget(page)
        # A QScrollArea bekapcsolja az oldal háttérkitöltését (ablakszín): ne fedje
        # el a tartalomterület (#settingsContent) saját hátterét
        page.setObjectName("settingsPage")
        page.setAutoFillBackground(False)
        scroll.viewport().setAutoFillBackground(False)
        return scroll

    # ------------------------------------------------------- építőelemek

    @staticmethod
    def _create_page_title(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("settingsPageTitle")
        return label

    @staticmethod
    def _create_section_title(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("settingsSectionTitle")
        return label

    @staticmethod
    def _create_description_label(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("settingsDescriptionLabel")
        label.setWordWrap(True)
        return label

    def _radio_group(
        self, page: QWidget, options: dict, current: str, on_select: Callable[[str], None]
    ) -> list[QRadioButton]:
        """Rádiógombok egy szótárból; a jelzést csak az alapállapot után kötjük be,
        így az ablak megnyitása nem vált véletlenül beállítást."""
        group = QButtonGroup(page)
        radios = []
        for key, label in options.items():
            radio = QRadioButton(label if isinstance(label, str) else label[0])
            radio.setObjectName("settingsRadioButton")
            radio.setChecked(key == current)
            group.addButton(radio)
            radios.append(radio)
        for radio, key in zip(radios, options, strict=True):
            radio.toggled.connect(lambda checked, k=key: on_select(k) if checked else None)
        return radios

    @staticmethod
    def _new_page() -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        return page, layout

    # ------------------------------------------------------------ oldalak

    def _build_general_page(self) -> QWidget:
        page, layout = self._new_page()
        layout.addWidget(self._create_page_title("Általános"))
        layout.addWidget(self._create_description_label("Az alkalmazás általános beállításai."))

        layout.addWidget(self._create_section_title("Indításkor"))
        layout.addWidget(
            self._create_description_label(
                "Mi nyíljon meg, ha a PyStudio-t mappa / fájl megadása nélkül indítod. Az utolsó "
                "ablak bezárásakor annak az állapota marad meg; a Fájl → Kilépés (Ctrl+Q) minden "
                "nyitott ablakot megjegyez. A nem mentett szöveg nem kerül bele – bezáráskor "
                "a program rákérdez a mentésre."
            )
        )
        modes = {key: label for key, (label, _hint) in session.STARTUP_MODES.items()}
        radios = self._radio_group(page, modes, session.startup_mode(), session.set_startup_mode)
        for radio, (_label, hint) in zip(radios, session.STARTUP_MODES.values(), strict=True):
            layout.addWidget(radio)
            note = self._create_description_label(hint)
            note.setContentsMargins(26, 0, 0, 4)
            layout.addWidget(note)

        layout.addWidget(self._create_section_title("Ablakelrendezés"))
        layout.addWidget(
            self._create_description_label(
                "A panelek (projektfa, szerkesztő, terminál) méreteit a program bezáráskor "
                "megjegyzi. Itt visszaállíthatod az alapértelmezett elrendezést."
            )
        )
        reset_btn = QPushButton("Panelméretek visszaállítása")
        reset_btn.setObjectName("settingsActionButton")
        reset_btn.clicked.connect(self._on_reset_layout)
        layout.addWidget(reset_btn, alignment=Qt.AlignmentFlag.AlignLeft)

        layout.addWidget(self._create_section_title("Beállítások helye"))
        path = QLabel(app_settings().fileName())
        path.setObjectName("settingsMutedLabel")
        path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        path.setWordWrap(True)
        layout.addWidget(path)

        layout.addStretch(1)
        return page

    def _build_appearance_page(self) -> QWidget:
        page, layout = self._new_page()
        layout.addWidget(self._create_page_title("Megjelenés"))
        layout.addWidget(
            self._create_description_label(
                "Az alkalmazás kinézetével kapcsolatos beállítások. A változások azonnal érvényesek."
            )
        )
        tabs = QTabWidget()
        tabs.setObjectName("settingsTabs")
        tabs.setDocumentMode(True)
        for title, builder in (
            ("Általános", self._build_appearance_general),
            ("Színek", self._build_appearance_colors),
            ("Szerkesztő", self._build_appearance_editor),
            ("Git nézet", self._build_appearance_git),
        ):
            tab, tab_layout = self._new_page()
            tab_layout.setContentsMargins(4, 10, 4, 0)
            builder(tab, tab_layout)
            tab_layout.addStretch(1)
            tabs.addTab(self._scrollable(tab), title)
        layout.addWidget(tabs, 1)
        return page

    def _build_appearance_general(self, page: QWidget, layout: QVBoxLayout) -> None:
        layout.addWidget(self._create_section_title("Eszköztár"))
        for radio in self._radio_group(
            page,
            {"standard": "Standard eszköztár (menüsorral)", "ribbon": "Szalag (ribbon) – hófehér, Office-szerű"},
            view_prefs.toolbar_mode(),
            lambda key: self._set(view_prefs.TOOLBAR_MODE, key),
        ):
            layout.addWidget(radio)
        style_label = QLabel("A standard eszköztár feliratai:")
        style_label.setObjectName("settingsFieldLabel")
        layout.addWidget(style_label)
        for radio in self._radio_group(
            page, TOOLBAR_STYLES, toolbar_style_key(),
            lambda key: self._set("appearance/toolbar_style", key),
        ):
            layout.addWidget(radio)
        self._build_font_section(page, layout)

    def _build_appearance_colors(self, page: QWidget, layout: QVBoxLayout) -> None:
        layout.addWidget(self._create_section_title("Téma"))
        theme_combo = QComboBox()
        theme_combo.setObjectName("settingsComboBox")
        for key, (label, _file) in STYLES.items():
            theme_combo.addItem(label, key)
        theme_combo.setCurrentIndex(max(0, theme_combo.findData(style_mode())))
        theme_combo.currentIndexChanged.connect(
            lambda _i: self._set("appearance/style", theme_combo.currentData())
        )
        layout.addWidget(theme_combo)

        scheme_label = QLabel("Színmód:")
        scheme_label.setObjectName("settingsFieldLabel")
        scheme_row = QHBoxLayout()
        scheme_row.setSpacing(12)
        scheme_row.addWidget(scheme_label)
        for radio in self._radio_group(
            page, COLOR_SCHEMES, color_scheme(),
            lambda key: self._set("appearance/scheme", key),
        ):
            scheme_row.addWidget(radio)
        scheme_row.addStretch(1)
        layout.addLayout(scheme_row)

        layout.addWidget(self._create_section_title("Kódszerkesztő színei"))
        layout.addWidget(
            self._create_description_label(
                "A szerkesztő színei a felülettől függetlenül választhatók "
                "(pl. világos felület sötét szerkesztővel)."
            )
        )
        for radio in self._radio_group(
            page, EDITOR_THEMES, editor_theme(),
            lambda key: self._set("appearance/editor", key),
        ):
            layout.addWidget(radio)

        layout.addWidget(self._create_section_title("Konzol színei"))
        layout.addWidget(
            self._create_description_label(
                "A beépített konzol (alsó panel → Terminál) színe. Gyorsan váltható a konzolban "
                "jobbklikkel is."
            )
        )
        for radio in self._radio_group(
            page, TERMINAL_THEMES, terminal_theme(),
            lambda key: self._set("appearance/terminal", key),
        ):
            layout.addWidget(radio)

    def _build_appearance_editor(self, page: QWidget, layout: QVBoxLayout) -> None:
        layout.addWidget(self._create_section_title("Behúzás (Tab)"))
        layout.addWidget(
            self._create_description_label(
                "Egy Tab hány karakterrel vigye beljebb a sort. A Tab mindig szóközöket szúr be; "
                "több sor kijelölésével a sorokat tolja beljebb, a Shift+Tab kijjebb hozza őket. "
                "Pythonhoz a 4 a szokásos (PEP 8)."
            )
        )
        for key, (label_text, _suffixes, _default) in indent.GROUPS.items():
            row = QHBoxLayout()
            label = QLabel(label_text)
            label.setObjectName("settingsFieldLabel")
            spin = QSpinBox()
            spin.setObjectName("settingsSpinBox")
            spin.setRange(indent.MIN_WIDTH, indent.MAX_WIDTH)
            spin.setSuffix(" szóköz")
            spin.setValue(indent.group_width(key))
            spin.valueChanged.connect(
                lambda v, k=key: (indent.set_group_width(k, v), self._on_appearance_changed())
            )
            row.addWidget(label)
            row.addStretch(1)
            row.addWidget(spin)
            layout.addLayout(row)

        layout.addWidget(self._create_section_title("Láthatatlan karakterek – szóközök, tabulátorok"))
        layout.addWidget(
            self._create_description_label(
                "Szóköz: ·   tabulátor: →. Gyorsan váltható a Nézet → Láthatatlan karakterek menüben is."
            )
        )
        modes = {key: label for key, (label, _hint) in view_prefs.WHITESPACE_MODES.items()}
        radios = self._radio_group(page, modes, view_prefs.whitespace_mode(), view_prefs.set_whitespace_mode)
        for radio, (_label, hint) in zip(radios, view_prefs.WHITESPACE_MODES.values(), strict=True):
            layout.addWidget(radio)
            note = self._create_description_label(hint)
            note.setContentsMargins(26, 0, 0, 4)
            layout.addWidget(note)

        layout.addWidget(self._create_section_title("Súgó rámutatáskor"))
        hover_box = QCheckBox("Buborék a hívott függvény / osztály leírásával (alapértelmezett: be)")
        hover_box.setChecked(view_prefs.enabled(view_prefs.HOVER))
        hover_box.toggled.connect(self._set_hover)
        layout.addWidget(hover_box)
        layout.addWidget(
            self._create_description_label(
                "Egy névre mutatva megjelenik, ami a definíciójánál le van írva: aláírás, "
                "docstring (ha nincs, a def fölötti # megjegyzés), és hol található. Gyorsan "
                "ki-be kapcsolható: Nézet → Súgó rámutatáskor. A jedi kell hozzá "
                "(sudo apt install python3-jedi)."
            )
        )

        layout.addWidget(self._create_section_title("Gyanús Unicode-karakterek"))
        unicode_box = QCheckBox("Kiemelés piros kerettel (alapértelmezett: be)")
        unicode_box.setChecked(view_prefs.unicode_highlight())
        unicode_box.toggled.connect(view_prefs.set_unicode_highlight)
        layout.addWidget(unicode_box)
        layout.addWidget(
            self._create_description_label(
                "Szóköznek álcázott vagy teljesen láthatatlan karakterek: nem törhető szóköz (NBSP), "
                "nulla szélességű szóköz, BOM, írásirány-vezérlők… Weboldalról, PDF-ből, chatből "
                "bemásolt kódban bújnak meg, és SyntaxError-t vagy „megmagyarázhatatlan” hibát "
                "okoznak. Rámutatva a tipp megmondja, melyik karakter az; javítás: "
                "Kód → Láthatatlan karakterek javítása."
            )
        )

    def _build_appearance_git(self, page: QWidget, layout: QVBoxLayout) -> None:
        layout.addWidget(self._create_section_title("GitHub-folyamatjelző"))
        layout.addWidget(
            self._create_description_label(
                "Az állapotsoron, amíg egy GitHub-művelet fut (Szinkronizálás, Feltöltés, "
                "Letöltés…). A következő műveletnél érvényes."
            )
        )
        radios = self._radio_group(
            page, PROGRESS_STYLES, progress_style(),
            lambda key: self._set("appearance/progress_style", key, appearance=False),
        )
        for radio, (_label, hint) in zip(radios, PROGRESS_STYLES.values(), strict=True):
            layout.addWidget(radio)
            note = self._create_description_label(hint)
            note.setContentsMargins(26, 0, 0, 4)
            layout.addWidget(note)

        layout.addWidget(self._create_section_title("Commit megtekintése – fülek"))
        layout.addWidget(
            self._create_description_label(
                "Git panel → Commitok → jobb klikk → Megtekintés: az Összesítés és az "
                "Összehasonlítás fül szélessége. A következő megnyitáskor érvényes."
            )
        )
        radios = self._radio_group(
            page, TAB_WIDTHS, git_tab_width(),
            lambda key: self._set("git/tab_width", key, appearance=False),
        )
        for radio, (_label, hint) in zip(radios, TAB_WIDTHS.values(), strict=True):
            layout.addWidget(radio)
            note = self._create_description_label(hint)
            note.setContentsMargins(26, 0, 0, 4)
            layout.addWidget(note)

        layout.addWidget(self._create_section_title("Összehasonlítás – elrendezés"))
        layout.addWidget(
            self._create_description_label(
                "Az Összehasonlítás fülön az előtte / utána változat helye. A kettő közti "
                "elválasztó mindkét esetben húzható. A következő megnyitáskor érvényes."
            )
        )
        radios = self._radio_group(
            page, DIFF_LAYOUTS, diff_layout(),
            lambda key: self._set("git/diff_layout", key, appearance=False),
        )
        for radio, (_label, hint) in zip(radios, DIFF_LAYOUTS.values(), strict=True):
            layout.addWidget(radio)
            note = self._create_description_label(hint)
            note.setContentsMargins(26, 0, 0, 4)
            layout.addWidget(note)

    def _build_font_section(self, page: QWidget, layout: QVBoxLayout) -> None:
        """Betűtípus a kódszerkesztőhöz és a terminálhoz (csak fix szélességűek)."""
        layout.addWidget(self._create_section_title("Betűtípus"))

        family_combo = QComboBox()
        family_combo.setObjectName("settingsComboBox")
        family_combo.addItem(f"Automatikus ({fonts.default_family()})", "")
        for name in fonts.monospace_families():
            family_combo.addItem(name, name)
        chosen = str(app_settings().value("fonts/family", "") or "")
        family_combo.setCurrentIndex(max(0, family_combo.findData(chosen)))
        family_combo.currentIndexChanged.connect(
            lambda _i: self._set("fonts/family", family_combo.currentData())
        )
        layout.addWidget(family_combo)

        def size_spin(key: str, value: int) -> QSpinBox:
            spin = QSpinBox()
            spin.setObjectName("settingsSpinBox")
            spin.setRange(6, 40)
            spin.setSuffix(" pt")
            spin.setValue(value)
            spin.valueChanged.connect(lambda v: self._set(key, v))
            return spin

        size_row = QHBoxLayout()
        size_row.setSpacing(10)
        for text, key, value in (
            ("Szerkesztő:", "fonts/editor_size", fonts.editor_size()),
            ("Terminál:", "fonts/terminal_size", fonts.terminal_size()),
        ):
            label = QLabel(text)
            label.setObjectName("settingsFieldLabel")
            size_row.addWidget(label)
            size_row.addWidget(size_spin(key, value))
            size_row.addSpacing(12)
        size_row.addStretch(1)
        layout.addLayout(size_row)

        if "JetBrains Mono" not in fonts.monospace_families():
            layout.addWidget(
                self._create_description_label(
                    "Tipp: a kódhoz tervezett JetBrains Mono betűtípus telepítése: "
                    "sudo apt install fonts-jetbrains-mono (utána az Automatikus ezt választja)."
                )
            )

    def _build_save_page(self) -> QWidget:
        page, layout = self._new_page()
        layout.addWidget(self._create_page_title("Mentés"))
        layout.addWidget(
            self._create_description_label(
                "Automatikus mentés, helyi előzmények és összeomlás utáni visszaállítás – "
                "a gittől függetlenül, a saját gépeden."
            )
        )

        layout.addWidget(self._create_section_title("Automatikus mentés"))
        modes = {key: label for key, (label, _hint) in local_history.AUTOSAVE_MODES.items()}
        radios = self._radio_group(
            page, modes, local_history.autosave_mode(),
            lambda key: local_history.set_value("history/autosave", key),
        )
        for radio, (_label, hint) in zip(radios, local_history.AUTOSAVE_MODES.values(), strict=True):
            layout.addWidget(radio)
            note = self._create_description_label(hint)
            note.setContentsMargins(26, 0, 0, 4)
            layout.addWidget(note)
        delay_row = QHBoxLayout()
        delay_row.setContentsMargins(26, 0, 0, 0)
        delay_label = QLabel("Késleltetés:")
        delay_label.setObjectName("settingsFieldLabel")
        delay_row.addWidget(delay_label)
        delay = QSpinBox()
        delay.setRange(1, 120)
        delay.setSuffix(" mp")
        delay.setValue(local_history.autosave_delay())
        delay.valueChanged.connect(lambda v: local_history.set_value("history/autosave_delay", v))
        delay_row.addWidget(delay)
        delay_row.addStretch(1)
        layout.addLayout(delay_row)

        layout.addWidget(self._create_section_title("Helyi előzmények (Local History)"))
        layout.addWidget(
            self._create_description_label(
                "Minden mentéskor elteszi a fájl tartalmát (automatikus mentésnél legfeljebb "
                "5 percenként). Visszanézni és visszaállítani: Fájl → Helyi előzmények… "
                "(Ctrl+Alt+H), vagy jobb klikk a fülön. Akkor is segít, ha még nem commitoltál."
            )
        )
        enabled = QCheckBox("Helyi előzmények készítése (alapértelmezett: be)")
        enabled.setChecked(local_history.history_enabled())
        enabled.toggled.connect(lambda on: local_history.set_value("history/enabled", on))
        layout.addWidget(enabled)
        limits = QHBoxLayout()
        for text, key, value, rng, suffix in (
            ("Fájlonként legfeljebb", "history/max_entries", local_history.max_entries(), (5, 500), " változat"),
            ("Legfeljebb", "history/max_days", local_history.max_days(), (1, 365), " napig"),
        ):
            label = QLabel(text)
            label.setObjectName("settingsFieldLabel")
            limits.addWidget(label)
            spin = QSpinBox()
            spin.setRange(*rng)
            spin.setSuffix(suffix)
            spin.setValue(value)
            spin.valueChanged.connect(lambda v, k=key: local_history.set_value(k, v))
            limits.addWidget(spin)
            limits.addSpacing(16)
        limits.addStretch(1)
        layout.addLayout(limits)

        count, size = local_history.history_size()
        usage = QLabel(f"Jelenleg: {count} változat, {size / 1024 / 1024:.1f} MB – {local_history.data_dir()}")
        usage.setObjectName("settingsMutedLabel")
        usage.setWordWrap(True)
        usage.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(usage)
        clear = QPushButton("Minden helyi előzmény törlése…")
        clear.setObjectName("settingsActionButton")

        def clear_all():
            if QMessageBox.question(
                self, "Helyi előzmények törlése",
                "Minden fájl minden helyi előzménye törlődik. Ez nem vonható vissza.\n"
                "(A fájlokat és a git-commitokat nem érinti.)",
            ) == QMessageBox.StandardButton.Yes:
                local_history.clear_history()
                usage.setText(f"Jelenleg: 0 változat – {local_history.data_dir()}")

        clear.clicked.connect(clear_all)
        layout.addWidget(clear, alignment=Qt.AlignmentFlag.AlignLeft)

        layout.addWidget(self._create_section_title("Összeomlás utáni visszaállítás"))
        layout.addWidget(
            self._create_description_label(
                "A nem mentett szöveg pár másodpercenként vészmentésbe kerül. Ha a program "
                "összeomlik (vagy kilövik), a következő induláskor felajánlja a visszaállítását. "
                "Szabályos bezáráskor (a mentésre rákérdezés után) a vészmentés törlődik."
            )
        )
        layout.addStretch(1)
        return page

    # ------------------------------------------------------------ Claude

    def _build_claude_page(self) -> QWidget:
        """Claude: Fiók / Kódmagyarázat / AI-segédek / Claude Code panel / MCP-szerverek. Ami fiók nélkül nem
        működik, az bejelentkezésig szürke (claude_account.ready())."""
        page, layout = self._new_page()
        layout.addWidget(self._create_page_title("Claude"))
        layout.addWidget(
            self._create_description_label(
                "A gépen lévő Claude Code-ra épülő funkciók: Ⓒ kódmagyarázat, ✨ AI-segédek és a "
                "Claude Code panel. A ⓘ (readme-ből vett) magyarázat fiók nélkül is működik."
            )
        )
        self._claude_only: list[QWidget] = []  # bejelentkezés nélkül szürke
        self._claude_banners: list[QWidget] = []  # „Előbb jelentkezz be” sávok
        self.claude_tabs = QTabWidget()
        self.claude_tabs.setObjectName("settingsTabs")
        self.claude_tabs.setDocumentMode(True)
        for title, builder in (
            ("Fiók", self._build_claude_account),
            ("Kódmagyarázat", self._build_claude_explain),
            ("AI-segédek", self._build_claude_helpers),
            ("Claude Code panel", self._build_claude_panel_tab),
            ("MCP-szerverek", self._build_claude_mcp_tab),
        ):
            tab, tab_layout = self._new_page()
            tab_layout.setContentsMargins(4, 10, 4, 0)
            builder(tab, tab_layout)
            tab_layout.addStretch(1)
            self.claude_tabs.addTab(self._scrollable(tab), title)
        layout.addWidget(self.claude_tabs, 1)
        # Az MCP-ellenőrzés minden szervert elindít – csak a fül első megnyitásakor fut
        self._mcp_tab_index = self.claude_tabs.count() - 1
        self.claude_tabs.currentChanged.connect(self._claude_tab_changed)
        claude_account.signals.changed.connect(self._apply_claude_state)
        claude_account.check()
        self._apply_claude_state()
        return page

    def _claude_banner(self, layout: QVBoxLayout) -> None:
        """Sáv a fül tetején, ha nincs bejelentkezve: gombbal a Fiók fülre."""
        banner = QFrame()
        banner.setObjectName("settingsClaudeBanner")
        banner.setStyleSheet(
            "#settingsClaudeBanner { border: 1px solid #f0a020; border-radius: 4px; "
            "background: rgba(240, 160, 32, 0.12); }"
        )
        row = QHBoxLayout(banner)
        row.setContentsMargins(8, 6, 8, 6)
        text = QLabel("Ehhez be kell jelentkezni a Claude-fiókba.")
        text.setWordWrap(True)
        row.addWidget(text, 1)
        go = QPushButton("Fiók fül…")
        go.clicked.connect(lambda: self.claude_tabs.setCurrentIndex(0))
        row.addWidget(go)
        layout.addWidget(banner)
        self._claude_banners.append(banner)

    def _claude_section(self, layout: QVBoxLayout) -> QVBoxLayout:
        """Egy tartó, ami bejelentkezés nélkül szürke; a beállítások ebbe kerülnek."""
        box = QWidget()
        box_layout = QVBoxLayout(box)
        box_layout.setContentsMargins(0, 0, 0, 0)
        box_layout.setSpacing(10)
        layout.addWidget(box)
        self._claude_only.append(box)
        return box_layout

    def _radios_with_hints(self, page, layout, options: dict, current: str, on_select) -> list[QRadioButton]:
        labels = {key: label for key, (label, _hint) in options.items()}
        radios = self._radio_group(page, labels, current, on_select)
        for radio, (_label, hint) in zip(radios, options.values(), strict=True):
            layout.addWidget(radio)
            if hint:
                note = self._create_description_label(hint)
                note.setContentsMargins(26, 0, 0, 4)
                layout.addWidget(note)
        return radios

    # --- Fiók

    def _build_claude_account(self, _page: QWidget, layout: QVBoxLayout) -> None:
        layout.addWidget(self._create_section_title("Claude Code ezen a gépen"))
        self.claude_status_label = QLabel()
        self.claude_status_label.setWordWrap(True)
        self.claude_status_label.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(self.claude_status_label)
        self.claude_path_label = QLabel()
        self.claude_path_label.setObjectName("settingsMutedLabel")
        self.claude_path_label.setWordWrap(True)
        self.claude_path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.claude_path_label)

        row = QHBoxLayout()
        self.claude_setup_button = QPushButton()
        self.claude_setup_button.setObjectName("settingsActionButton")
        self.claude_setup_button.clicked.connect(lambda: claude_account.run_setup(self))
        row.addWidget(self.claude_setup_button)
        self.claude_logout_button = QPushButton("Kijelentkezés")
        self.claude_logout_button.setObjectName("settingsActionButton")
        self.claude_logout_button.clicked.connect(lambda: claude_account.logout(self))
        row.addWidget(self.claude_logout_button)
        recheck = QPushButton("Újraellenőrzés")
        recheck.setObjectName("settingsActionButton")
        recheck.setToolTip("Ha közben a terminálban jelentkeztél be / ki")
        recheck.clicked.connect(lambda: (claude_account.check(), self._apply_claude_state()))
        row.addWidget(recheck)
        row.addStretch(1)
        layout.addLayout(row)

        layout.addWidget(self._create_section_title("Hogyan működik"))
        layout.addWidget(
            self._create_description_label(
                "A PyStudio Mini nem tárol saját belépést: a gépen lévő Claude Code (<tt>claude</tt> "
                "parancs) a saját bejelentkezésével fut, a te Claude-előfizetésed keretéből – plusz "
                "költség nélkül. Egy bejelentkezés kell, és arra épül mindhárom funkció.<br><br>"
                "<b>Telepítés</b>: a hivatalos telepítő, rendszergazdai jog nélkül "
                "(<tt>~/.local/bin/claude</tt>).<br>"
                "<b>Bejelentkezés</b>: megnyílik a böngésző, ott jóváhagyod – ha kódot mutat, az "
                "ablakba beilleszted.<br>"
                "<b>Kijelentkezés</b>: csak a Claude Code-ból, ezen a gépen – a claude.ai a "
                "böngészőben bejelentkezve marad."
            )
        )

    # --- Kódmagyarázat

    def _build_claude_explain(self, page: QWidget, layout: QVBoxLayout) -> None:
        layout.addWidget(
            self._create_description_label(
                "A def / class sorok végén a jelre kattintva jobb oldalt jelenik meg (az Előnézet "
                "mellett). A gyors súgó rámutatáskor külön: Megjelenés → Szerkesztő.<br>"
                "<b style='color:#2980B9'>ⓘ</b> kék – helyi leírás a projekt readme.md-jéből, "
                "<b>fiók nélkül is működik, nem fogy token</b>.<br>"
                "<b style='color:#F67400'>Ⓒ</b> narancs – Claude magyarázza, a Claude-előfizetésed "
                "keretéből (bejelentkezés kell)."
            )
        )
        on = QCheckBox("Jelek (ⓘ / Ⓒ) a def / class sorok végén (alapértelmezett: be)")
        on.setChecked(explain.enabled())
        on.toggled.connect(lambda v: (explain.set_value("explain/enabled", v), view_prefs.editor_prefs.changed.emit()))
        layout.addWidget(on)

        layout.addWidget(self._create_section_title("A magyarázat forrása"))
        self.explain_source_radios = self._radios_with_hints(
            page, layout, explain.SOURCES, explain.source(),
            lambda key: (explain.set_value("explain/source", key), view_prefs.editor_prefs.changed.emit()),
        )
        self.explain_source_note = self._create_description_label("")
        layout.addWidget(self.explain_source_note)
        layout.addWidget(
            self._create_description_label(
                "A readme-ben a leírás így ismerhető fel: címsor a névvel (pl. <tt>### _restore_view</tt>), "
                "vagy egy bekezdés, amelyben a név kódként szerepel (pl. <tt>`_restore_view`</tt>)."
            )
        )

        claude = self._claude_section(layout)
        claude.addWidget(self._create_section_title("Claude válaszai (Ⓒ)"))
        readme = QCheckBox("Claude a projekt readme.md-jét is megkapja – abból érti, mire való a program")
        readme.setChecked(explain.use_readme())
        readme.toggled.connect(lambda v: explain.set_value("explain/readme", v))
        claude.addWidget(readme)
        claude.addWidget(self._create_section_title("Mennyire részletes"))
        self._radios_with_hints(page, claude, explain.DETAIL_LEVELS, explain.detail(),
                                lambda key: explain.set_value("explain/detail", key))
        claude.addWidget(self._create_section_title("Hova mentse Claude magyarázatait"))
        self._radios_with_hints(page, claude, explain.STORE_MODES, explain.store_mode(),
                                lambda key: explain.set_value("explain/store", key))
        clear = QPushButton("Ezen a gépen megjegyzett magyarázatok törlése")
        clear.setToolTip("A projektben (.pystudio/explain/) lévőket nem törli – azokat a fájlkezelőben "
                         "vagy a projektfában törölheted")
        clear.setObjectName("settingsActionButton")
        clear.clicked.connect(lambda: clear.setText(f"Törölve: {explain.clear_cache()} magyarázat"))
        claude.addWidget(clear, alignment=Qt.AlignmentFlag.AlignLeft)

    # --- AI-segédek

    def _build_claude_helpers(self, page: QWidget, layout: QVBoxLayout) -> None:
        self._claude_banner(layout)
        layout.addWidget(
            self._create_description_label(
                "Célzott, egy kattintásos feladatok: ✨ Commit üzenet, ✨ Ellenőrzés, ✨ Mit jelent? – és "
                "a Ⓒ kódmagyarázat. Claude ezeknél <b>csak a neki átadott szöveget</b> látja: fájlt "
                "nem olvas, nem ír, parancsot nem futtat. (A Claude Code panel más: ott a projektben "
                "dolgozik – lásd a következő fület.)"
            )
        )
        box = self._claude_section(layout)
        confirm = QCheckBox("Kérdezzen, mielőtt Claude-ot hívná (alapértelmezett: be)")
        confirm.setToolTip("Megjegyzett válasznál nem kérdez – az nem fogy")
        confirm.setChecked(explain.confirm_claude())
        confirm.toggled.connect(lambda v: explain.set_value("explain/confirm", v))
        box.addWidget(confirm)
        box.addWidget(self._create_section_title("Modell"))
        box.addWidget(
            self._create_description_label(
                "A Ⓒ magyarázat és a ✨ segédek modellje. A Claude Code panelé külön állítható."
            )
        )
        self._radios_with_hints(page, box, explain.MODELS, explain.model(),
                                lambda key: explain.set_value("explain/model", key))

    # --- Claude Code panel

    def _build_claude_panel_tab(self, page: QWidget, layout: QVBoxLayout) -> None:
        self._claude_banner(layout)
        layout.addWidget(
            self._create_description_label(
                "Nézet → Claude Code panel (Ctrl+Alt+C): beszélgetés a jobb szélen. Itt Claude "
                "<b>a projekt mappájában dolgozik</b>: olvassa a fájlokat, és a mód szerint – "
                "engedéllyel – szerkeszthet, parancsot futtathat. A Claude Code saját beállításai "
                "(CLAUDE.md, engedélyek, MCP-k) érvényesek."
            )
        )
        box = self._claude_section(layout)
        box.addWidget(self._create_section_title("Mód (a panelen a kör alakú ikon)"))
        modes = {value: (label, hint) for value, label, hint, _glyph in claude_panel.MODES}
        self._radios_with_hints(page, box, modes, claude_panel.saved_mode(),
                                lambda key: claude_panel.set_pref("mode", key))
        box.addWidget(self._create_section_title("Modell (a panelen a négyzetes ikon)"))
        models = {value: (label, hint) for value, label, hint, _glyph in claude_panel.MODELS}
        self._radios_with_hints(page, box, models, claude_panel.saved_model(),
                                lambda key: claude_panel.set_pref("model", key))

        box.addWidget(self._create_section_title("Engedélykérésnél a „Mindig” gomb"))
        box.addWidget(
            self._create_description_label(
                "Hová jegyezze meg, amit „Mindig” engedélyeztél (pl. <code>Bash(git log:*)</code>). "
                "Projektszinten egy feladat közben – és utána is – egyre ritkábban kérdez. "
                "A <b>Szerkeszthet</b> módban szinte semmire nem kérdez – csak kockázatos lépésnél."
            )
        )
        self._radios_with_hints(page, box, claude_panel.ALWAYS_SCOPES, claude_panel.always_scope(),
                                lambda key: claude_panel.set_pref("always_scope", key))

        box.addWidget(self._create_section_title("Saját utasítás minden beszélgetéshez"))
        box.addWidget(
            self._create_description_label(
                "Claude minden beszélgetés elején megkapja (pl. „Commit és push csak kérésre.”). "
                "Az új beszélgetéstől érvényes. Ami projektenként más, az a projekt CLAUDE.md-jébe való."
            )
        )
        instructions = QPlainTextEdit()
        instructions.setPlainText(claude_panel.instructions())
        instructions.setFixedHeight(80)
        instructions.textChanged.connect(
            lambda: claude_panel.set_pref("instructions", instructions.toPlainText())
        )
        box.addWidget(instructions)

        box.addWidget(self._create_section_title("Korábbi beszélgetések (a panelen a cím ▾)"))
        box.addWidget(
            self._create_description_label(
                "A ＋ (új beszélgetés) nem dobja el az előzőt: a panel projektenként megjegyzi, és "
                "a panel tetején a beszélgetés címére kattintva vissza lehet térni rá – az üzenetek újra látszanak, és onnan folytatható. "
                "Ha több gyűlik össze, a legrégebbi kimarad."
            )
        )
        history_row = QHBoxLayout()
        history_label = QLabel("Megjegyzett beszélgetések projektenként:")
        history_label.setObjectName("settingsFieldLabel")
        history_row.addWidget(history_label)
        history_spin = QSpinBox()
        history_spin.setRange(1, claude_history.MAX_LIMIT)
        history_spin.setValue(claude_history.max_count())
        history_spin.valueChanged.connect(claude_history.set_max_count)
        history_row.addWidget(history_spin)
        history_row.addStretch(1)
        box.addLayout(history_row)

        self._build_claude_storage(box)

        box.addWidget(self._create_section_title("Ha Claude egy mentetlen fület módosít"))
        self._radios_with_hints(page, box, claude_panel.DIRTY_TAB_MODES, claude_panel.dirty_tab_mode(),
                                lambda key: claude_panel.set_pref("dirty_tab", key))

    def _build_claude_storage(self, box: QVBoxLayout) -> None:
        """Beszélgetések tárhelye projektenként (ui/claude_storage.py): méret és törlés."""
        box.addWidget(self._create_section_title("Beszélgetések tárhelye projektenként"))
        box.addWidget(
            self._create_description_label(
                "A Claude Code minden beszélgetést naplóz a gépen (~/.claude/projects) – ebből folytat a "
                "„visszatérés” –, a PyStudio pedig külön megjegyzi a panel listáját. Évek alatt ez sok "
                "gigabájt lehet. A törlés a projekt kijelölt beszélgetéseit viszi el mindkét helyről "
                "(visszavonhatatlan); Claude emlékeit (memory) nem érinti."
            )
        )
        tree = QTreeWidget()
        tree.setRootIsDecorated(False)
        tree.setColumnCount(4)
        tree.setHeaderLabels(["Projekt", "Beszélgetés", "Claude Code napló", "Összesen"])
        tree.setMinimumHeight(190)
        header = tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2, 3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        box.addWidget(tree)
        summary = QLabel()
        summary.setObjectName("settingsDescriptionLabel")
        box.addWidget(summary)

        def fill() -> None:
            tree.clear()
            projects = claude_storage.scan()
            for project in projects:
                item = QTreeWidgetItem([
                    project.label, str(len(project.sessions)),
                    claude_storage.human_size(project.log_size), claude_storage.human_size(project.total),
                ])
                item.setData(0, Qt.ItemDataRole.UserRole, project)
                item.setToolTip(0, str(project.path or project.folder))
                for column in (1, 2, 3):
                    item.setTextAlignment(column, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                tree.addTopLevelItem(item)
            total = sum(p.total for p in projects)
            summary.setText(f"{len(projects)} projekt, összesen {claude_storage.human_size(total)}")

        def delete_selected() -> None:
            item = tree.currentItem()
            if item is None:
                return
            project = item.data(0, Qt.ItemDataRole.UserRole)
            dialog = QMessageBox(self)
            dialog.setIcon(QMessageBox.Icon.Warning)
            dialog.setWindowTitle("Beszélgetések törlése")
            dialog.setText(
                f"{project.label}\n{len(project.sessions)} beszélgetés, {claude_storage.human_size(project.total)}.\n\n"
                "Mit töröljek? Visszavonhatatlan; a most megnyitott beszélgetés sem folytatható utána."
            )
            old = dialog.addButton("30 napnál régebbieket", QMessageBox.ButtonRole.AcceptRole)
            everything = dialog.addButton("Mindet", QMessageBox.ButtonRole.DestructiveRole)
            dialog.addButton("Mégse", QMessageBox.ButtonRole.RejectRole)
            dialog.exec()
            clicked = dialog.clickedButton()
            if clicked not in (old, everything):
                return
            count, freed = claude_storage.delete(project, 30 if clicked is old else None)
            fill()
            summary.setText(f"{count} beszélgetés törölve, {claude_storage.human_size(freed)} szabadult fel.  "
                            + summary.text())

        row = QHBoxLayout()
        refresh = QPushButton("⟳ Frissítés")
        refresh.clicked.connect(fill)
        row.addWidget(refresh)
        delete = QPushButton("Törlés…")
        delete.setToolTip("A kijelölt projekt beszélgetéseinek törlése (rákérdez)")
        delete.clicked.connect(delete_selected)
        row.addWidget(delete)
        row.addStretch(1)
        box.addLayout(row)
        fill()

    # --- MCP-szerverek

    def _build_claude_mcp_tab(self, _page: QWidget, layout: QVBoxLayout) -> None:
        layout.addWidget(
            self._create_description_label(
                "A Claude Code-hoz kötött MCP-szerverek (pluginok, claude.ai-összekötők, saját "
                "szerverek) – ezek adnak Claude-nak plusz eszközöket a Claude Code panelen és a "
                "Claude desktop appban. Sokuk <tt>npx</tt>-szel indul, ehhez Node.js kell."
            )
        )
        layout.addWidget(self._create_section_title("Node.js (npx)"))
        self.node_status_label = QLabel()
        self.node_status_label.setTextFormat(Qt.TextFormat.RichText)
        self.node_status_label.setWordWrap(True)
        layout.addWidget(self.node_status_label)
        self.node_install_button = QPushButton("Node.js telepítése…")
        self.node_install_button.setObjectName("settingsActionButton")
        self.node_install_button.setToolTip("sudo apt install nodejs npm – grafikus jelszókéréssel")
        self.node_install_button.clicked.connect(self._install_node)
        layout.addWidget(self.node_install_button, alignment=Qt.AlignmentFlag.AlignLeft)

        layout.addWidget(self._create_section_title("Szerverek"))
        self.mcp_list_label = QLabel()
        self.mcp_list_label.setTextFormat(Qt.TextFormat.RichText)
        self.mcp_list_label.setWordWrap(True)
        self.mcp_list_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.mcp_list_label)
        self.mcp_check_button = QPushButton("Ellenőrzés")
        self.mcp_check_button.setObjectName("settingsActionButton")
        self.mcp_check_button.setToolTip("claude mcp list – minden szervert elindít egy pillanatra")
        self.mcp_check_button.clicked.connect(self._start_mcp_check)
        layout.addWidget(self.mcp_check_button, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(
            self._create_description_label(
                "Javítás után a szerverek a Claude Code <b>következő indulásakor</b> csatlakoznak: "
                "a panelen új beszélgetés, a Claude desktop appot indítsd újra."
            )
        )
        self._mcp_checked = False
        self._mcp_checker = claude_mcp.Checker(self)
        self._mcp_checker.finished.connect(self._mcp_check_finished)
        self._mcp_servers: list[claude_mcp.Server] = []
        self.mcp_list_label.setText("<i>A fül megnyitásakor ellenőrzöm.</i>")
        self._apply_node_state()

    def _claude_tab_changed(self, index: int) -> None:
        if index == self._mcp_tab_index and not self._mcp_checked:
            self._start_mcp_check()

    def _apply_node_state(self) -> None:
        version = claude_mcp.node_status()
        if version:
            self.node_status_label.setText(f"<b style='color:#2e7d32'>✓ Node.js {version} – az npx elérhető.</b>")
        else:
            npx_servers = [s.display_name for s in self._mcp_servers if s.needs_npx and not s.ok]
            extra = f" Emiatt nem indul: {', '.join(npx_servers)}." if npx_servers else ""
            self.node_status_label.setText(
                f"<b style='color:#c62828'>Nincs Node.js – az npx-szel induló szerverek nem csatlakoznak.</b>{extra}"
            )
        self.node_install_button.setVisible(version is None)

    def _install_node(self) -> None:
        if claude_mcp.install_node(self):
            self._apply_node_state()
            self._start_mcp_check()

    def _start_mcp_check(self) -> None:
        if self._mcp_checker.running():
            return
        self._mcp_checked = True
        self.mcp_check_button.setEnabled(False)
        self.mcp_list_label.setText("<i>Ellenőrzés folyamatban… (pár másodperc)</i>")
        self._mcp_checker.start()

    def _mcp_check_finished(self, servers: list, error: str) -> None:
        self.mcp_check_button.setEnabled(True)
        self._mcp_servers = servers
        if error:
            self.mcp_list_label.setText(f"<span style='color:#c62828'>{html.escape(error)}</span>")
        elif not servers:
            self.mcp_list_label.setText("Nincs beállított MCP-szerver.")
        else:
            rows = []
            for server in servers:
                mark = "<b style='color:#2e7d32'>✔</b>" if server.ok else "<b style='color:#c62828'>✘</b>"
                rows.append(
                    f"{mark} <b>{html.escape(server.display_name)}</b> – {html.escape(server.state.lstrip('✔✗✘ '))}"
                    f"<br><span style='color:gray'><tt>{html.escape(server.target)}</tt></span>"
                )
            self.mcp_list_label.setText("<br>".join(rows))
        self._apply_node_state()

    def done(self, result: int) -> None:
        if hasattr(self, "_mcp_checker"):
            self._mcp_checker.stop()
        super().done(result)

    def _apply_claude_state(self) -> None:
        """A fiók állapota szerint: gombok, szürke részek, „jelentkezz be” sávok."""
        status = claude_account.status()
        ready = status.ready
        colour = "#2e7d32" if status.logged_in else "#c62828"
        self.claude_status_label.setText(f"<b style='color:{colour}'>{status.summary()}</b>")
        self.claude_path_label.setText(
            f"Parancs: {status.command}" + (f" – {status.version}" if status.version else "")
            if status.installed else
            "A telepítő a hivatalos Claude Code-ot teszi fel, utána rögtön a bejelentkezés jön."
        )
        self.claude_setup_button.setText(
            "Telepítés és bejelentkezés…" if not status.installed
            else "Újra bejelentkezés…" if status.logged_in else "Bejelentkezés…"
        )
        self.claude_logout_button.setVisible(status.logged_in)
        for widget in self._claude_only:
            widget.setEnabled(ready)
        for banner in self._claude_banners:
            banner.setVisible(not ready)
        # Forrás: fiók nélkül csak a „Csak a readme.md” választható
        # (a látszó pötty is a ténylegeset mutatja; a mentett választás nem változik)
        shown = explain.source() if ready else "readme"
        for radio, key in zip(self.explain_source_radios, explain.SOURCES, strict=True):
            radio.setEnabled(ready or key == "readme")
            radio.blockSignals(True)
            radio.setChecked(key == shown)
            radio.blockSignals(False)
        self.explain_source_note.setVisible(not ready)
        self.explain_source_note.setText(
            "Bejelentkezés nélkül csak a readme.md-ből magyaráz (ⓘ). A Claude-os forráshoz "
            "jelentkezz be a Fiók fülön – a választásod addig is megmarad."
        )

    def _build_run_page(self) -> QWidget:
        page, layout = self._new_page()
        layout.addWidget(self._create_page_title("Futtatás"))
        layout.addWidget(
            self._create_description_label(
                "Hol fusson az aktuális fájl az F5 megnyomásakor. A beépített terminál "
                "a projekt venv-jét automatikusan aktiválja."
            )
        )

        layout.addWidget(self._create_section_title("Futtatás (F5) helye"))
        for radio in self._radio_group(
            page, RUN_MODES, run_mode(), lambda key: self._set("run/mode", key, appearance=False)
        ):
            layout.addWidget(radio)

        layout.addWidget(self._create_section_title("Külső terminál"))
        terminal_combo = QComboBox()
        terminal_combo.setObjectName("settingsComboBox")
        terminal_combo.addItem("Automatikus", "")
        for program in available_terminals():
            terminal_combo.addItem(program, program)
        terminal_combo.setCurrentIndex(max(0, terminal_combo.findData(external_terminal() or "")))
        terminal_combo.currentIndexChanged.connect(
            lambda _i: self._set(
                "run/external_terminal", terminal_combo.currentData(), appearance=False
            )
        )
        layout.addWidget(terminal_combo)
        layout.addWidget(
            self._create_description_label(
                "A külső terminál a Futtatás menü „külső terminálablakban” pontjához "
                "és a külső terminál nyitásához használatos."
            )
        )

        layout.addStretch(1)
        return page

    def _build_git_page(self) -> QWidget:
        # Helyben importálva: a commit_types maga is a settings-et használja (körkörös import)
        from ui import commit_types

        page, layout = self._new_page()
        layout.addWidget(self._create_page_title("Git"))
        layout.addWidget(
            self._create_description_label(
                "Helyi git-műveletek, és ha a projektnek van távoli tárolója (pl. GitHub), "
                "letöltés / frissítés / feltöltés is."
            )
        )

        layout.addWidget(self._create_section_title("GitHub (távoli tároló)"))
        radios = self._radio_group(
            page, {k: v[0] for k, v in REMOTE_MODES.items()}, remote_mode(),
            lambda key: self._set("git/remote_mode", key, appearance=False),
        )
        for radio, (_label, hint) in zip(radios, REMOTE_MODES.values(), strict=True):
            layout.addWidget(radio)
            note = self._create_description_label(hint)
            note.setContentsMargins(26, 0, 0, 4)
            layout.addWidget(note)
        layout.addWidget(
            self._create_description_label(
                "A bejelentkezés SSH-kulccsal megy (jelszót a program nem kér): a ~/.ssh/id_ed25519.pub "
                "tartalmát add hozzá a GitHubon – Settings → SSH and GPG keys → New SSH key "
                "(Authentication Key) –, és a távoli cím legyen git@github.com:felhasznalo/repo.git. "
                "A Git panel „GitHubra tétel…” gombja ezt lépésről lépésre végigvezeti."
            )
        )

        layout.addWidget(self._create_section_title("Commit típusa"))
        layout.addWidget(
            self._create_description_label(
                "A Git panelen a cím előtt egy legördülő kéri a típust (feat, fix, docs, refactor, chore): "
                "a commit „típus: cím” alakú lesz, és a kiadáskor ebből látszik, mi új funkció, mi javítás. "
                "Típus nélkül a Cím és a Leírás nem tölthető ki."
            )
        )
        types_box = QCheckBox("Commit típus választása (alapértelmezett: be)")
        types_box.setChecked(commit_types.types_enabled())
        types_box.toggled.connect(lambda on: self._set("git/commit_types", on, appearance=False))
        layout.addWidget(types_box)

        layout.addWidget(self._create_section_title("Ágváltás nem commitolt változásokkal"))
        layout.addWidget(
            self._create_description_label(
                "Mi történjen a még nem commitolt módosításokkal, ha másik ágra váltasz?"
            )
        )
        for radio, (_label, text) in zip(
            self._radio_group(
                page, SWITCH_MODES, branch_switch_mode(),
                lambda key: self._set("git/switch_mode", key, appearance=False),
            ),
            SWITCH_MODES.values(),
            strict=True,
        ):
            layout.addWidget(radio)
            hint = self._create_description_label(text)
            hint.setContentsMargins(24, 0, 0, 4)
            layout.addWidget(hint)

        layout.addWidget(self._create_section_title("Fogalmak – így hívja a git és a VSCode"))
        for term, text in (
            ("Ágváltás (git switch / checkout)",
             ("A munkamappa átáll a másik ág állapotára. A nem commitolt változások a git "
             "alapviselkedése szerint VELED JÖNNEK az új ágra – ha nem ütköznek az ott "
             "lévő fájlokkal. Ha ütköznek, a git megtagadja a váltást.")),
            ("Félretétel (git stash)",
             ("A változások egy félretevő tárolóba kerülnek, a munkamappa tiszta lesz. "
             "Visszahozás: git stash pop. Lista: git stash list.")),
            ("Félretétel és váltás (Stash & Checkout)",
             ("Félreteszi a változásokat, aztán vált. A régi ágra visszatérve a PyStudio "
             "felajánlja a visszahozásukat.")),
            ("Változások átvitele (Migrate Changes)",
             ("Félreteszi, átvált, majd az új ágon visszarakja a változásokat "
             "(git stash → git switch → git stash pop) – akkor is, ha a sima váltás ütközne.")),
            ("Eldobás és váltás (Force Checkout)",
             ("A változások eltűnnek a munkamappából. A VSCode tényleg eldobja őket; a "
             "PyStudio biztonságból mégis stash-be teszi („eldobva” címkével), így a "
             "git stash list-ből visszahozhatók.")),
        ):
            layout.addWidget(self._create_description_label(f"<b>{term}</b><br>{text}"))

        layout.addStretch(1)
        return page

    def _set_hover(self, on: bool) -> None:
        # A főablak kapcsolója is ezt hívja: így a Nézet menü pipája is igazodik
        from ui.main_window import MiniIDE
        MiniIDE._set_hover_enabled(on)

    # ------------------------------------------------------------- mentés

    def _set(self, key: str, value, appearance: bool = True) -> None:
        app_settings().setValue(key, value)
        if appearance:
            self._on_appearance_changed()
