import json
import os
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import ClassVar

from PySide6.QtCore import QEvent, QFile, QProcess, QSize, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from app_version import APP_NAME
from ui import (
    ai,
    claude_account,
    claude_panel,
    explain,
    fonts,
    git_ops,
    line_endings,
    local_history,
    session,
    view_prefs,
)
from ui.about_dialog import AboutDialog
from ui.branch_compare import BranchCompareDialog
from ui.branch_delete_dialog import (
    IMPORTANT_BRANCHES,
    BranchDeleteDialog,
    DangerMenuItem,
)
from ui.branch_grid import BranchGrid
from ui.branch_switch_dialog import BranchSwitchDialog, NewBranchDialog
from ui.claude_panel import ClaudePanel
from ui.claude_window import ClaudeWindow
from ui.color_scheme import themed_icon
from ui.conflict_bar import ConflictBar
from ui.desktop import open_path, show_in_folder
from ui.editor import CodeEditor
from ui.exit_dialogs import CANCEL, DISCARD, UnsavedOnExitDialog, UploadOnExitDialog
from ui.explain import ExplainPanel
from ui.git import (
    GIT,
    GitInfo,
    GitWatcher,
    is_valid_branch_name,
    local_branches,
    run_git,
)
from ui.git_panel import GitPanel
from ui.help_topics import show_help
from ui.history_dialog import LocalHistoryDialog
from ui.hover import available as hover_available
from ui.icons import icon as own_icon
from ui.interpreter import (
    find_project_root,
    find_project_venvs,
    find_setup_script,
    interpreter_label,
    is_within,
    python_version,
    system_python,
    venv_dir_of,
    venv_python,
)
from ui.invisibles import fix_text
from ui.legend_dialog import show_legend
from ui.linter import ruff_command, ruff_fix_and_format
from ui.log_window import show_log
from ui.preview import PreviewPanel, preview_kind
from ui.problems import ProblemsPanel
from ui.progress_widgets import ClassicProgress, KnightRiderBar
from ui.project_tree import ProjectTreeWidget
from ui.ribbon import RibbonBar
from ui.search_panel import SearchPanel
from ui.settings import (
    TOOLBAR_STYLES,
    SettingsDialog,
    app_settings,
    branch_switch_mode,
    external_terminal,
    progress_style,
    remote_mode,
    run_mode,
    toolbar_style,
)
from ui.tabs import ProjectTabWidget
from ui.tag_panel import TagPanel
from ui.templates import EXECUTABLE_SUFFIXES, template_for
from ui.terminal import find_terminal, launch_in_terminal
from ui.terminal_widget import TerminalWidget
from ui.theme import (
    PALETTE,
    apply_theme,
    color,
    current_palette,
    current_stylesheet,
    is_dark,
    style_mode,
    theme_signals,
)
from ui.toast import EditorToast

# Az összes nyitott IDE-ablak (referencia nélkül a Python törölné őket)
_windows: list["MiniIDE"] = []

_settings = app_settings

# Telepítve (.deb) a program a /usr/share/pystudio-mini/ alatt fut; minden más
# (VSCode, saját IDE, .venv/bin/python main.py) fejlesztői futtatás.
IS_INSTALLED = Path(__file__).resolve().is_relative_to("/usr")
WINDOW_TITLE = APP_NAME if IS_INSTALLED else f"{APP_NAME} : Fejlesztői"
# F5 / Ctrl+F5 ezeket futtatja: .py a kiválasztott Pythonnal, .sh bash-sel
RUNNABLE_SUFFIXES = (".py", ".sh")


class MiniIDE(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(WINDOW_TITLE)
        self.resize(1200, 800)

        self.project_root: Path | None = None
        # A felhasználó által kiválasztott értelmező; None = automatikus felismerés
        self.interpreter: Path | None = None
        # Új venv létrehozásakor figyeljük, mikor készül el (a terminálban fut)
        self._venv_watch = QTimer(self)
        self._venv_watch.setInterval(1000)
        self._venv_watch.timeout.connect(self._check_new_venv)
        self._venv_watch_left = 0
        self._venv_done_file: Path | None = None  # a terminálparancs végén ide íródik a kilépési kód

        self.git = GitWatcher(self)
        self.git.info_changed.connect(self._on_git_info)
        self.git.tags_changed.connect(self._on_tags_changed)

        self._create_actions()
        self._setup_ui()
        self._setup_menubar()
        self._setup_toolbar()
        self._setup_statusbar()
        self._restore_layout(first_window=not _windows)
        self._restore_view()

        # Stíluslap az ablakra (a gyerekei – menük, saját párbeszédablakok – öröklik)
        self.setPalette(current_palette())
        self.setStyleSheet(current_stylesheet())
        theme_signals.changed.connect(self._restyle)

        _windows.append(self)

    # ------------------------------------------------------------------ UI

    def _create_actions(self):
        self.open_file_action = QAction("Fájl megnyitása…", self)
        self.open_file_action.setShortcut(QKeySequence("Ctrl+Shift+O"))
        self.open_file_action.triggered.connect(self.open_single_file_dialog)

        self.open_folder_action = QAction("Mappa megnyitása…", self)
        self.open_folder_action.setShortcut(QKeySequence("Ctrl+O"))
        self.open_folder_action.triggered.connect(self.open_folder)

        self.new_project_action = QAction("Új projekt…", self)
        self.new_project_action.setShortcut(QKeySequence("Ctrl+Alt+N"))
        self.new_project_action.setToolTip(
            "Új projektmappa kezdőfájlokkal és git-repóval – kérésre egyből a GitHubon is"
        )
        self.new_project_action.triggered.connect(self.new_project)

        self.clone_action = QAction("Projekt letöltése a GitHubról…", self)
        self.clone_action.setToolTip(
            "A GitHubon lévő tárolóid listájából: ami ezen a gépen még nincs, letölti és megnyitja"
        )
        self.clone_action.triggered.connect(self.open_from_github)

        self.new_file_action = QAction("Új fájl…", self)
        self.new_file_action.setShortcut(QKeySequence("Ctrl+N"))
        self.new_file_action.triggered.connect(lambda: self.new_file())

        self.new_folder_action = QAction("Új mappa…", self)
        self.new_folder_action.setShortcut(QKeySequence("Ctrl+Shift+N"))
        self.new_folder_action.triggered.connect(lambda: self.new_folder())

        self.history_action = QAction("Helyi előzmények…", self)
        self.history_action.setShortcut(QKeySequence("Ctrl+Alt+H"))
        self.history_action.setToolTip("Az aktuális fájl korábbi, mentett változatai (a gittől függetlenül)")
        self.history_action.triggered.connect(lambda: self.show_local_history())
        # Visszavonás ▾ / Mégis ▾ – mint a Writerben: a nyílra kattintva a lépések listája,
        # abból választva egyszerre több lépés vonható vissza (ui/undo_history.py).
        # Gyorsbillentyűt nem kapnak: a Ctrl+Z / Ctrl+Y-t a szerkesztő maga kezeli.
        self.undo_action = QAction("Visszavonás", self)
        self.undo_action.setToolTip("Visszavonás (Ctrl+Z) – a nyílnál a lépések listája")
        self.undo_action.triggered.connect(lambda: self._with_editor(lambda ed: ed.undo_with_hint()))
        self.undo_menu = QMenu(self)
        self.undo_menu.setToolTipsVisible(True)
        self.undo_menu.aboutToShow.connect(lambda: self._fill_history_menu(self.undo_menu, undo=True))
        self.undo_action.setMenu(self.undo_menu)
        self.redo_action = QAction("Mégis", self)
        self.redo_action.setToolTip("Mégis / újra (Ctrl+Y) – a nyílnál a lépések listája")
        self.redo_action.triggered.connect(lambda: self._with_editor(lambda ed: ed.redo_with_hint()))
        self.redo_menu = QMenu(self)
        self.redo_menu.setToolTipsVisible(True)
        self.redo_menu.aboutToShow.connect(lambda: self._fill_history_menu(self.redo_menu, undo=False))
        self.redo_action.setMenu(self.redo_menu)

        self.save_as_action = QAction("Mentés másként…", self)
        self.save_as_action.setShortcut(QKeySequence("Ctrl+Shift+S"))
        self.save_as_action.triggered.connect(self.save_as)

        self.save_action = QAction("Mentés", self)
        self.save_action.setShortcut(QKeySequence("Ctrl+S"))
        self.save_action.triggered.connect(self.save_current_file)

        self.reload_action = QAction("Oldal újratöltése", self)
        # Ctrl+R: F-billentyű nélkül (laptopon az F5 gyakran fényerő). A Super+R a KDE Spectacle-é.
        self.reload_action.setShortcuts([QKeySequence("Ctrl+R"), QKeySequence("Meta+F5")])
        self.reload_action.setToolTip("Az aktív fül újratöltése a lemezről (Ctrl+R)")
        self.reload_action.triggered.connect(self.reload_current_file)

        self.exit_action = QAction("Kilépés", self)
        self.exit_action.setShortcut(QKeySequence("Ctrl+Q"))
        self.exit_action.setToolTip("Minden ablak bezárása; következő induláskor mind visszajön")
        self.exit_action.triggered.connect(MiniIDE.quit_all)

        self.format_action = QAction("Ruff: javítás és formázás", self)
        self.format_action.setShortcut(QKeySequence("Ctrl+Shift+I"))
        self.format_action.triggered.connect(self.format_current_file)

        self.run_action = QAction("Futtatás", self)
        self.run_action.setShortcut(QKeySequence("F5"))
        self.run_action.triggered.connect(self.run_current)

        self.package_action = QAction("Csomag készítése a projektből…", self)
        self.package_action.setToolTip("deb, rpm, Arch vagy Flatpak csomag a projektből")
        self.package_action.triggered.connect(self.build_package)

        self.build_backup_action = QAction("Build and Backup", self)
        self.build_backup_action.setToolTip("A Build and Backup program indítása (csomagok és mentések)")
        self.build_backup_action.triggered.connect(self.launch_build_backup)

        self.run_terminal_action = QAction("Futtatás külső terminálablakban", self)
        self.run_terminal_action.setShortcut(QKeySequence("Ctrl+F5"))
        self.run_terminal_action.triggered.connect(self.run_in_terminal)

        self.setup_script_action = QAction("Venv-építő szkript futtatása", self)
        self.setup_script_action.setToolTip(
            "A projekt build_venv.sh (vagy install-venv.sh) szkriptje a beépített terminálban"
        )
        self.setup_script_action.triggered.connect(self.run_setup_script)

        self.stop_action = QAction("Leállítás", self)
        self.stop_action.setShortcut(QKeySequence("Shift+F5"))
        self.stop_action.setEnabled(False)
        self.stop_action.triggered.connect(self.stop_running_script)

        self.open_terminal_action = QAction("Terminál", self)
        self.open_terminal_action.setShortcut(QKeySequence("Ctrl+Shift+J"))
        self.open_terminal_action.triggered.connect(self.show_terminal_panel)

        # --- Nézet menü (pipálható; az állapot újraindítás után is megmarad)
        def view_toggle(text: str, slot, shortcut: str = "") -> QAction:
            action = QAction(text, self)
            action.setCheckable(True)
            if shortcut:
                action.setShortcut(QKeySequence(shortcut))
            action.toggled.connect(slot)
            return action

        self.view_tree_action = view_toggle("Projektfa", self._set_tree_visible)
        self.view_panel_action = view_toggle(
            "Alsó panel (terminál, problémák)", self._set_panel_visible, "Ctrl+J"
        )
        self.view_statusbar_action = view_toggle("Állapotsor", self._set_statusbar_visible)
        self.view_ruff_action = view_toggle("Ruff-ellenőrzés", self._set_ruff_enabled)
        self.view_lens_action = view_toggle(
            "Hibák a sor végén (ErrorLens)", self._set_error_lens_enabled
        )
        self.view_hover_action = view_toggle(
            "Súgó rámutatáskor (docstring, aláírás)", self._set_hover_enabled
        )
        if not hover_available():
            self.view_hover_action.setEnabled(False)
            self.view_hover_action.setText("Súgó rámutatáskor – telepítsd: sudo apt install python3-jedi")
        self.view_minimap_action = view_toggle("Minimap (kódtérkép)", self._set_minimap_visible)
        self.view_git_gutter_action = view_toggle("Git-jelzés a sorszámoknál", self._set_git_gutter_enabled)
        self.view_git_gutter_action.setToolTip(
            "Zöld: új sor, kék: módosított, piros háromszög: törölt sorok – az utolsó commithoz képest"
        )
        self.view_completion_action = view_toggle(
            "Kódkiegészítés gépelés közben", lambda on: view_prefs.set_enabled(view_prefs.COMPLETION, on)
        )
        if not hover_available():
            self.view_completion_action.setEnabled(False)

        # Keresés / csere a fájlban (a szerkesztő jobb felső sarkában, ui/find_bar.py)
        self.find_action = QAction("Keresés a fájlban…", self)
        self.find_action.setShortcut(QKeySequence("Ctrl+F"))
        self.find_action.triggered.connect(lambda: self._with_editor(lambda ed: ed.show_find()))
        self.search_project_action = QAction("Keresés a projektben…", self)
        self.search_project_action.setShortcut(QKeySequence("Ctrl+Shift+F"))
        self.search_project_action.triggered.connect(self.show_project_search)
        self.replace_action = QAction("Csere a fájlban…", self)
        self.replace_action.setShortcut(QKeySequence("Ctrl+H"))
        self.replace_action.triggered.connect(lambda: self._with_editor(lambda ed: ed.show_find(True)))

        # Nagyítás (minden szerkesztőre; Ctrl+görgő is)
        self.zoom_in_action = QAction("Nagyítás", self)
        self.zoom_in_action.setShortcuts([QKeySequence("Ctrl++"), QKeySequence("Ctrl+=")])
        self.zoom_in_action.triggered.connect(lambda: self._zoom(1))
        self.zoom_out_action = QAction("Kicsinyítés", self)
        self.zoom_out_action.setShortcut(QKeySequence("Ctrl+-"))
        self.zoom_out_action.triggered.connect(lambda: self._zoom(-1))
        self.zoom_reset_action = QAction("Eredeti méret (100%)", self)
        self.zoom_reset_action.setShortcut(QKeySequence("Ctrl+0"))
        self.zoom_reset_action.triggered.connect(lambda: self._zoom(0))

        self.preview_action = view_toggle(
            "Előnézet (Markdown, HTML)", self._set_preview_visible, "Ctrl+Shift+V"
        )
        self.view_claude_action = view_toggle(
            "Claude Code panel", self._set_claude_visible, "Ctrl+Alt+C"
        )
        self.view_claude_action.setToolTip(
            "Beszélgetés a Claude Code-dal a jobb oldali panelen (a projekt mappájában dolgozik)"
        )

        # Láthatatlan karakterek: szóközök / tabulátorok módja + gyanús Unicode-karakterek
        self.whitespace_group = QActionGroup(self)
        self.whitespace_actions: dict[str, QAction] = {}
        for key, (label, hint) in view_prefs.WHITESPACE_MODES.items():
            action = QAction(f"Szóközök: {label}", self, checkable=True)
            action.setToolTip(hint)
            action.triggered.connect(lambda _c=False, k=key: view_prefs.set_whitespace_mode(k))
            self.whitespace_group.addAction(action)
            self.whitespace_actions[key] = action
        self.unicode_action = QAction("Gyanús Unicode-karakterek kiemelése (NBSP, nulla szélességű…)", self,
                                      checkable=True)
        self.unicode_action.triggered.connect(view_prefs.set_unicode_highlight)
        self.fix_invisibles_action = QAction("Láthatatlan karakterek javítása", self)
        self.fix_invisibles_action.setToolTip(
            "A szóköznek álcázott karakterek (pl. NBSP) sima szóközre cserélése, a láthatatlanok "
            "(pl. nulla szélességű szóköz, BOM) törlése – visszavonható (Ctrl+Z)"
        )
        self.fix_invisibles_action.triggered.connect(self.fix_invisibles_in_current)
        view_prefs.editor_prefs.changed.connect(self._sync_invisible_actions)

        # Eszköztár: mód (standard / szalag – ui/ribbon.py) és szövegstílus
        self.toolbar_mode_group = QActionGroup(self)
        self.toolbar_standard_action = QAction("Standard eszköztár", self, checkable=True)
        self.toolbar_ribbon_action = QAction("Szalag (ribbon)", self, checkable=True)
        for action, mode in ((self.toolbar_standard_action, "standard"), (self.toolbar_ribbon_action, "ribbon")):
            self.toolbar_mode_group.addAction(action)
            action.triggered.connect(lambda _c=False, md=mode: self._set_toolbar_mode(md))
        self.toolbar_standard_action.setChecked(True)

        self.toolbar_style_group = QActionGroup(self)
        self.toolbar_style_actions: dict[str, QAction] = {}
        for key, (label, _style) in TOOLBAR_STYLES.items():
            action = QAction(label, self, checkable=True)
            action.triggered.connect(lambda _c=False, k=key: self._set_toolbar_style(k))
            self.toolbar_style_group.addAction(action)
            self.toolbar_style_actions[key] = action

        self.external_terminal_action = QAction("Külső terminál nyitása a projektben", self)
        self.external_terminal_action.triggered.connect(self.open_terminal)

        self.help_action = QAction("Témakörök…", self)
        self.help_action.setShortcut(QKeySequence("Shift+F1"))
        self.help_action.setToolTip("A PyStudio Mini súgója témakörönként, kereséssel")
        self.help_action.triggered.connect(lambda: show_help(self))

        self.legend_action = QAction("Jelek és rövidítések…", self)
        self.legend_action.setShortcut(QKeySequence("F1"))
        self.legend_action.setToolTip("A programban látható jelek és betűk (M, A, D, ↑, ↓, ✔ …) magyarázata")
        self.legend_action.triggered.connect(lambda: show_legend(self))

        self.log_action = QAction("Napló…", self)
        self.log_action.setToolTip(
            "A PyStudio naplója: indulás, kilépés, hibák, összeomlás és leállítási jelek"
        )
        self.log_action.triggered.connect(lambda: show_log(self))

        self.about_action = QAction("Névjegy", self)
        self.about_action.triggered.connect(lambda: AboutDialog(self).exec())

        self.settings_action = QAction("Beállítások…", self)
        self.settings_action.setShortcut(QKeySequence("Ctrl+,"))
        self.settings_action.triggered.connect(self.open_settings)

        if find_terminal() is None:
            self.run_terminal_action.setEnabled(False)
            self.external_terminal_action.setEnabled(False)

    def _setup_ui(self):
        self.project_tree = ProjectTreeWidget()
        self.project_tree.file_activated.connect(self.open_file)
        self.project_tree.context_menu_requested.connect(self._on_tree_context_menu)

        # Git nézet (commit, változások, ágak útja, commitok)
        self.git_panel = GitPanel()
        self.git_panel.before_git = self._save_all_before_git
        self.git_panel.after_change = self._after_git_panel_change
        self.git_panel.open_file = self.open_file
        self.git_panel.flash = self._flash
        self.git_panel.remote_busy = self._show_remote_busy
        self.git_panel.remote_progress = self._show_remote_progress
        self.git_panel.switch_branch = self.switch_branch
        self.git_panel.resolve_conflicts = self.resolve_conflicts
        self.git_panel.ai_review = self.run_ai_review
        self.git_panel.current_file = self._current_rel_file
        self.git_panel.new_tag = lambda sha: self.tag_panel.new_tag(sha)
        self.git_panel.show_tag = self._show_tag
        self.git_panel.tags_changed = lambda: self.tag_panel.refresh_later()
        # Tag nézet: verziók megjelölése (ui/tag_panel.py)
        self.tag_panel = TagPanel(self.git_panel)
        self.tag_panel.flash = self._flash
        # Oldalsáv második nézete: keresés és csere a projektben (ui/search_panel.py)
        self.search_panel = SearchPanel()
        self.search_panel.open_at = self._open_at_match
        self.search_panel.open_texts = self._open_editor_texts
        self.search_panel.replace_in_editor = self._replace_in_open_editor
        self.search_panel.flash = self._flash
        # Sorrend: helyi nézetek (Mappanézet, Keresés) | gites nézetek (Git, Tag)
        self.project_tree.add_view(self.search_panel, "Keresés és csere (Ctrl+Shift+F)")
        self.project_tree.add_separator()
        self.project_tree.add_view(self.git_panel, "Git")
        self.project_tree.add_view(self.tag_panel, "Tag – verziók megjelölése")
        # F2 / Delete a fában (csak ott, a szerkesztőben a Delete törlés marad)
        for shortcut, slot in (("F2", self.rename_path), ("Del", self.delete_path)):
            action = QAction(self.project_tree.tree)
            action.setShortcut(QKeySequence(shortcut))
            action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            action.triggered.connect(lambda _c=False, f=slot: self._tree_shortcut(f))
            self.project_tree.tree.addAction(action)

        self.tabs = ProjectTabWidget()
        self.toast = EditorToast(self.tabs, lambda: self.tabs.tabBar().height())
        self.tabs.tabCloseRequested.connect(self._close_tab)
        self.tabs.currentChanged.connect(lambda _i: self._update_cursor_label())
        self.tabs.currentChanged.connect(lambda _i: self._update_preview_source())
        self.tabs.currentChanged.connect(lambda _i: self._update_conflict_bar())
        self.tabs.currentChanged.connect(self._on_tab_switched)
        self.tabs.tabBar().setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tabs.tabBar().customContextMenuRequested.connect(self._tab_context_menu)
        self._previous_editor: CodeEditor | None = None
        # Automatikus mentés (Beállítások → Mentés) és vészmentés a nem mentett szövegről
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.timeout.connect(lambda: self._autosave_all("delay"))
        self._backup_timer = QTimer(self)
        self._backup_timer.setSingleShot(True)
        self._backup_timer.setInterval(3000)
        self._backup_timer.timeout.connect(self._write_backups)

        # Ütközéssáv a fülek fölött (áthozás közben, ütköző fájlnál)
        self.conflict_bar = ConflictBar()
        self.conflict_bar.accept_clicked.connect(self.accept_conflict)
        self.conflict_bar.abort_clicked.connect(lambda: self.git_panel.do_abort_merge())
        editor_box = QWidget()
        editor_box_layout = QVBoxLayout(editor_box)
        editor_box_layout.setContentsMargins(0, 0, 0, 0)
        editor_box_layout.setSpacing(0)
        editor_box_layout.addWidget(self.conflict_bar)
        editor_box_layout.addWidget(self.tabs, 1)

        # Élő előnézet (Markdown / HTML) a szerkesztő mellett; alapból rejtett
        self.preview = PreviewPanel()
        self.preview.file_link_clicked.connect(self.open_path)
        self.preview.hide()
        self.editor_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.editor_splitter.addWidget(editor_box)
        self.editor_splitter.addWidget(self.preview)
        # Az előnézet a szerkesztővel egy magasságban kezdődjön, ne a fülsor mellett
        self.preview.align_top_to(self.tabs.findChild(QStackedWidget, "qt_tabwidget_stackedwidget"))
        # Magyarázat (Claude) – az Előnézet mellett; a def sorok ⓘ jele nyitja meg
        self.explain_panel = ExplainPanel()
        self.explain_panel.close_requested.connect(self.explain_panel.hide)
        self.explain_panel.goto_requested.connect(self._goto_from_ai)
        self.explain_panel.hide()
        self.editor_splitter.addWidget(self.explain_panel)
        self.editor_splitter.setCollapsible(0, False)
        self.editor_splitter.setCollapsible(1, False)  # az Előnézet ne tűnhessen el 0 szélességgel
        self.editor_splitter.setSizes([600, 400])

        self.terminal = TerminalWidget()
        self.terminal.shell_exited.connect(self._update_stop_action)

        self.problems = ProblemsPanel()
        self.problems.problem_activated.connect(self._goto_problem)
        self.problems.explain_requested.connect(self.explain_problem)
        self.problems.count_changed.connect(self._update_problems_title)

        # Alsó panel: Terminál és Problémák fül
        self.bottom_tabs = QTabWidget()
        self.bottom_tabs.setDocumentMode(True)
        self.bottom_tabs.addTab(self.terminal, "Terminál")
        self.bottom_tabs.addTab(self.problems, "Problémák")
        self.bottom_tabs.currentChanged.connect(self._on_bottom_tab_changed)

        self.right_splitter = QSplitter(Qt.Orientation.Vertical)
        self.right_splitter.addWidget(self.editor_splitter)
        self.right_splitter.addWidget(self.bottom_tabs)
        self.right_splitter.setStretchFactor(0, 3)
        self.right_splitter.setStretchFactor(1, 1)
        self.right_splitter.setCollapsible(0, False)

        self.main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.main_splitter.addWidget(self.project_tree)
        self.main_splitter.addWidget(self.right_splitter)
        # Git / Keresés nézetnél a fa annyira szélesedik, amennyi kell; vissza a Mappanézetre:
        # az előző (keskenyebb) szélesség jön vissza
        self._tree_width_before: int | None = None
        self.project_tree.views.currentChanged.connect(self._on_tree_view_changed)
        # Claude Code panel – a jobb szélen, teljes magasságban (Nézet → Claude Code panel)
        self.claude_panel = ClaudePanel()
        self.claude_panel.close_requested.connect(lambda: self.view_claude_action.setChecked(False))
        self.claude_panel.float_requested.connect(self._toggle_claude_floating)
        # Önálló ablakban van-e (Nézet → Claude Code panel ugyanabba az állapotba kapcsol vissza)
        self._claude_floating = str(_settings().value("layout/claude_floating", False)).lower() in ("true", "1")
        self._claude_window: ClaudeWindow | None = None
        self.claude_panel.goto_requested.connect(self._goto_from_ai)
        self.claude_panel.files_changed.connect(self._reload_changed_files)
        self.claude_panel.turn_finished.connect(lambda: self.git.refresh())
        self.claude_panel.terminal_requested.connect(self._run_claude_in_terminal)
        self.claude_panel.context_provider = self._claude_context
        self.claude_panel.hide()
        self.main_splitter.addWidget(self.claude_panel)
        # Be- / kijelentkezéskor a def-sorok jelei (Ⓒ) azonnal kövessék
        claude_account.signals.changed.connect(view_prefs.editor_prefs.changed.emit)
        # Az ablak átméretezésekor csak a szerkesztő nő / zsugorodik; a projektfa és a
        # Claude panel megtartja a szélességét
        self.main_splitter.setStretchFactor(0, 0)
        self.main_splitter.setStretchFactor(1, 1)
        self.main_splitter.setStretchFactor(2, 0)
        self.main_splitter.setCollapsible(1, False)
        self.main_splitter.setCollapsible(2, False)

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.main_splitter)
        self.setCentralWidget(container)

    # Alapméretek: szerkesztő ~72%, alsó panel ~28%; fa ~22%
    DEFAULT_RIGHT_SIZES = (560, 220)
    DEFAULT_MAIN_SIZES = (240, 960, 0)  # projektfa, szerkesztő, Claude panel (rejtve)
    # A fő elrendezés változata: ha a mentett ennél régebbi, egyszer az alapméretek jönnek
    # (2: keskeny projektfa, Claude panel a jobb szélen – a korábbi mentés elcsúszott arányai helyett)
    LAYOUT_VERSION = 2

    def _restore_layout(self, first_window: bool):
        settings = _settings()
        geometry = settings.value("layout/geometry")
        if first_window and geometry is not None:
            self.restoreGeometry(geometry)
        main_state = settings.value("layout/main_splitter")
        if int(settings.value("layout/version", 1) or 1) < self.LAYOUT_VERSION:
            main_state = None
            settings.setValue("layout/version", self.LAYOUT_VERSION)
        right_state = settings.value("layout/right_splitter")
        if main_state is None or not self.main_splitter.restoreState(main_state):
            self.main_splitter.setSizes(list(self.DEFAULT_MAIN_SIZES))
        if right_state is None or not self.right_splitter.restoreState(right_state):
            self.right_splitter.setSizes(list(self.DEFAULT_RIGHT_SIZES))
        bottom = settings.value("layout/bottom_tab")
        if bottom is not None:
            self.bottom_tabs.setCurrentIndex(int(bottom))
        editor_state = settings.value("layout/editor_splitter")
        if editor_state is not None:
            self.editor_splitter.restoreState(editor_state)

    def _save_layout(self):
        settings = _settings()
        settings.setValue("layout/geometry", self.saveGeometry())
        state = self.main_splitter.saveState()
        if self._tree_width_before is not None:
            # Git / Keresés nézetben zártuk be: a fa a Mappanézet szélességével induljon
            sizes = self.main_splitter.sizes()
            self.main_splitter.setSizes([self._tree_width_before, sizes[1] + sizes[0] - self._tree_width_before, *sizes[2:]])
            state = self.main_splitter.saveState()
            self.main_splitter.setSizes(sizes)
        settings.setValue("layout/main_splitter", state)
        self._remember_claude_width()
        settings.setValue("layout/right_splitter", self.right_splitter.saveState())
        settings.setValue("layout/bottom_tab", self.bottom_tabs.currentIndex())
        settings.setValue("layout/editor_splitter", self.editor_splitter.saveState())

    def _setup_menubar(self):
        menubar = self.menuBar()

        file_menu = self.file_menu = menubar.addMenu("Fájl")
        file_menu.addAction(self.new_project_action)
        file_menu.addAction(self.new_file_action)
        file_menu.addAction(self.new_folder_action)
        file_menu.addSeparator()
        file_menu.addAction(self.open_file_action)
        file_menu.addAction(self.open_folder_action)
        file_menu.addAction(self.clone_action)
        self.recent_menu = file_menu.addMenu("Legutóbbi projektek")
        self.recent_menu.aboutToShow.connect(self._fill_recent_menu)
        file_menu.addSeparator()
        file_menu.addAction(self.save_action)
        file_menu.addAction(self.save_as_action)
        file_menu.addAction(self.reload_action)
        file_menu.addAction(self.history_action)
        file_menu.addSeparator()
        file_menu.addAction(self.settings_action)
        file_menu.addSeparator()
        file_menu.addAction(self.exit_action)

        code_menu = menubar.addMenu("Kód")
        code_menu.addAction(self.find_action)
        code_menu.addAction(self.replace_action)
        code_menu.addAction(self.search_project_action)
        code_menu.addSeparator()
        code_menu.addAction(self.format_action)
        code_menu.addAction(self.fix_invisibles_action)

        view_menu = menubar.addMenu("Nézet")
        view_menu.addAction(self.view_tree_action)
        view_menu.addAction(self.view_panel_action)
        view_menu.addAction(self.view_statusbar_action)
        view_menu.addAction(self.preview_action)
        view_menu.addAction(self.view_claude_action)
        view_menu.addAction(self.view_minimap_action)
        zoom_menu = self.zoom_menu = view_menu.addMenu("Nagyítás")
        zoom_menu.addAction(self.zoom_in_action)
        zoom_menu.addAction(self.zoom_out_action)
        zoom_menu.addAction(self.zoom_reset_action)
        view_menu.addSeparator()
        toolbar_menu = self.toolbar_menu = view_menu.addMenu("Eszköztár")
        toolbar_menu.addAction(self.toolbar_standard_action)
        toolbar_menu.addAction(self.toolbar_ribbon_action)
        toolbar_menu.addSeparator()
        for action in self.toolbar_style_actions.values():
            toolbar_menu.addAction(action)
        view_menu.addSeparator()
        view_menu.addAction(self.view_ruff_action)
        view_menu.addAction(self.view_lens_action)
        view_menu.addAction(self.view_hover_action)
        view_menu.addAction(self.view_git_gutter_action)
        view_menu.addAction(self.view_completion_action)
        invisible_menu = self.invisible_menu = view_menu.addMenu("Láthatatlan karakterek")
        invisible_menu.setToolTipsVisible(True)
        for action in self.whitespace_actions.values():
            invisible_menu.addAction(action)
        invisible_menu.addSeparator()
        invisible_menu.addAction(self.unicode_action)
        invisible_menu.addSeparator()
        invisible_menu.addAction(self.fix_invisibles_action)

        run_menu = menubar.addMenu("Futtatás")
        run_menu.aboutToShow.connect(self._update_setup_script_action)
        run_menu.addAction(self.run_action)
        run_menu.addAction(self.stop_action)
        run_menu.addSeparator()
        run_menu.addAction(self.run_terminal_action)
        run_menu.addSeparator()
        run_menu.addAction(self.setup_script_action)
        run_menu.addSeparator()
        run_menu.addAction(self.package_action)
        run_menu.addAction(self.build_backup_action)
        run_menu.addSeparator()
        run_menu.addAction(self.open_terminal_action)
        run_menu.addAction(self.external_terminal_action)

        help_menu = menubar.addMenu("Súgó")
        help_menu.addAction(self.help_action)
        help_menu.addAction(self.legend_action)
        help_menu.addAction(self.log_action)
        help_menu.addSeparator()
        help_menu.addAction(self.about_action)

    # Az eszköztár tartalma adatként: egy későbbi szalagos (ribbon) mód is ebből
    # építkezhet (csoportok = a "|" közötti részek)
    TOOLBAR_LAYOUT = (
        "new_file_action",
        "open_folder_action",
        "open_file_action",
        "save_action",
        "|",
        "undo_action",
        "redo_action",
        "|",
        "run_action",
        "stop_action",
        "|",
        "open_terminal_action",
        "preview_action",
        "|",
        "package_action",
    )

    # Akció → (rendszertéma-ikon neve, saját SVG tartalék a ui/icons.py-ból)
    ACTION_ICONS: ClassVar[dict[str, tuple[str, str]]] = {
        "new_file_action": ("document-new", "document-open"),
        "new_folder_action": ("folder-new", "folder-open"),
        "new_project_action": ("project-development-new-template", "folder-open"),
        "save_as_action": ("document-save-as", "document-save"),
        "open_folder_action": ("folder-open", "folder-open"),
        "open_file_action": ("document-open", "document-open"),
        "save_action": ("document-save", "document-save"),
        "reload_action": ("view-refresh", "document-open"),
        "undo_action": ("edit-undo", "undo"),
        "redo_action": ("edit-redo", "redo"),
        "format_action": ("format-text-code", "format"),
        "run_action": ("media-playback-start", "run"),
        "package_action": ("package-x-generic", "document-save"),
        "stop_action": ("media-playback-stop", "stop"),
        "open_terminal_action": ("utilities-terminal", "terminal"),
        "preview_action": ("document-preview", "document-open"),
        "build_backup_action": ("hu.szabogergely.BuildGui", "document-save"),
        "settings_action": ("configure", "settings"),
        "exit_action": ("application-exit", "exit"),
        "about_action": ("help-about", "python"),
        "legend_action": ("help-contents", "python"),
    }

    def _setup_toolbar(self):
        self.toolbar = QToolBar("Fő eszköztár")
        self.toolbar.setMovable(False)
        self.addToolBar(self.toolbar)
        for name in self.TOOLBAR_LAYOUT:
            if name == "|":
                self.toolbar.addSeparator()
            else:
                action = getattr(self, name)
                self.toolbar.addAction(action)
                # Súgó a gyorsbillentyűvel (csak-ikon módban ebből tudható, mi mit csinál)
                shortcut = action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
                action.setToolTip(f"{action.text()} ({shortcut})" if shortcut else action.text())
        # Visszavonás / Mégis: a gomb maga egy lépés, a nyíl a lista (mint a Writerben)
        for action in (self.undo_action, self.redo_action):
            button = self.toolbar.widgetForAction(action)
            if isinstance(button, QToolButton):
                button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self._apply_icons()
        theme_signals.changed.connect(self._apply_icons)
        self._setup_ribbon()
        self.apply_toolbar_style()

    # Szalag (ribbon) mód: fülek → csoportok → akciók. A menüsor szalag módban rejtve van,
    # ezért MINDEN menüpontnak itt is szerepelnie kell (új menüpontnál ide is vedd fel).
    # Elem: akció neve ("-" előtaggal: kis gomb akkor is, ha van ikonja),
    # vagy "@menü_attribútum|Felirat" lenyíló gomb egy almenühöz.
    RIBBON_LAYOUT = (
        ("Kezdőlap", (
            ("Fájl", ("new_project_action", "new_file_action", "open_folder_action", "open_file_action", "save_action",
                      "reload_action")),
            ("Visszavonás", ("undo_action", "redo_action")),
            ("Futtatás", ("run_action", "stop_action")),
            ("Eszközök", ("open_terminal_action", "preview_action")),
            ("Kiadás", ("package_action",)),
        )),
        ("Kód", (
            ("Keresés", ("find_action", "replace_action", "search_project_action")),
            ("Javítás", ("format_action", "fix_invisibles_action")),
        )),
        ("Nézet", (
            ("Panelek", ("view_tree_action", "view_panel_action", "view_statusbar_action",
                         "-preview_action", "view_claude_action", "view_minimap_action")),
            ("Nagyítás", ("zoom_in_action", "zoom_out_action", "zoom_reset_action")),
            ("Kódsegítség", ("view_ruff_action", "view_lens_action", "view_hover_action",
                             "view_completion_action", "view_git_gutter_action",
                             "@invisible_menu|Láthatatlan karakterek")),
            ("Eszköztár", ("@toolbar_menu|Eszköztár mód",)),
        )),
        ("Futtatás", (
            ("Futtatás", ("run_action", "stop_action", "run_terminal_action")),
            ("Környezet", ("setup_script_action",)),
            ("Csomag", ("package_action", "build_backup_action")),
            ("Terminál", ("open_terminal_action", "external_terminal_action")),
        )),
        ("Súgó", (
            ("Súgó", ("help_action", "legend_action", "log_action", "about_action")),
        )),
    )

    def _setup_ribbon(self):
        """A szalag egy rögzített, saját eszköztárban (#ribbonToolBar) ül a menüsor helyén."""
        self._update_setup_script_action()  # a gomb már a végleges felirattal készüljön
        self.ribbon = RibbonBar()
        self.ribbon.set_file_menu(self.file_menu)
        for tab_title, groups in self.RIBBON_LAYOUT:
            page = self.ribbon.add_tab(tab_title)
            for group_title, names in groups:
                items = []
                for name in names:
                    if name.startswith("@"):
                        attr, label = name[1:].split("|", 1)
                        items.append((label, getattr(self, attr), None))
                    elif name.startswith("-"):
                        items.append(("small", getattr(self, name[1:])))
                    else:
                        items.append(getattr(self, name))
                self.ribbon.add_group(page, group_title, items)
        # A Futtatás fülön a venv-szkript neve / elérhetősége frissüljön (mint a menü megnyitásakor)
        self.ribbon.tab_changed.connect(
            lambda title: title == "Futtatás" and self._update_setup_script_action()
        )
        self.ribbon_toolbar = QToolBar("Szalag")
        self.ribbon_toolbar.setObjectName("ribbonToolBar")
        self.ribbon_toolbar.setMovable(False)
        self.ribbon_toolbar.setFloatable(False)
        self.ribbon_toolbar.toggleViewAction().setVisible(False)
        self.ribbon_toolbar.addWidget(self.ribbon)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.ribbon_toolbar)
        self.ribbon_toolbar.hide()
        # Rejtett menüsornál a gyorsbillentyűk csak akkor működnek, ha az akciók az ablakon is ott vannak
        for action in self._menu_actions(self.menuBar()):
            self.addAction(action)

    def _menu_actions(self, widget) -> list[QAction]:
        """A menük összes valódi akciója, almenükkel együtt (a tisztán almenüt nyitó
        „akciók” nélkül; a Visszavonás / Mégis menüjében lévő lépéslista sem kell)."""
        actions = []
        for action in widget.actions():
            if action.isSeparator():
                continue
            if action in (self.undo_action, self.redo_action) or action.menu() is None:
                actions.append(action)
            else:
                actions.extend(self._menu_actions(action.menu()))
        return actions

    def _set_toolbar_mode(self, mode: str):
        """Nézet → Eszköztár: standard vagy szalag – minden nyitott ablakban."""
        view_prefs.set_toolbar_mode(mode)
        for window in _windows:
            window.apply_toolbar_style()

    def apply_toolbar_style(self):
        self.toolbar.setToolButtonStyle(toolbar_style())
        self.toolbar.setIconSize(QSize(22, 22))
        # Mód: standard eszköztár + menüsor, vagy szalag (a menüsor helyett)
        if hasattr(self, "ribbon_toolbar"):
            ribbon = view_prefs.toolbar_mode() == "ribbon"
            self.toolbar.setVisible(not ribbon)
            self.menuBar().setVisible(not ribbon)
            self.ribbon_toolbar.setVisible(ribbon)
            (self.toolbar_ribbon_action if ribbon else self.toolbar_standard_action).setChecked(True)
        # A Nézet → Eszköztár menü pipája kövesse (a Beállításokból is változhat)
        key = app_settings().value("appearance/toolbar_style", "beside")
        if key in self.toolbar_style_actions:
            self.toolbar_style_actions[key].setChecked(True)

    # ---------------------------------------------------------------- Nézet

    def _restore_view(self):
        """A Nézet menü állapota a mentett beállításokból (jelzések nélkül)."""
        for action, key, apply in (
            (self.view_tree_action, view_prefs.PROJECT_TREE, self.project_tree.setVisible),
            (self.view_panel_action, view_prefs.BOTTOM_PANEL, self.bottom_tabs.setVisible),
            (self.view_statusbar_action, view_prefs.STATUSBAR, self.statusBar().setVisible),
            (self.view_ruff_action, view_prefs.RUFF, None),
            (self.view_lens_action, view_prefs.ERROR_LENS, None),
            (self.view_hover_action, view_prefs.HOVER, None),
            (self.preview_action, view_prefs.PREVIEW, self._show_preview),
            (self.view_claude_action, view_prefs.CLAUDE_PANEL, self._show_claude_panel),
            (self.view_minimap_action, view_prefs.MINIMAP, None),
            (self.view_git_gutter_action, view_prefs.GIT_GUTTER, None),
            (self.view_completion_action, view_prefs.COMPLETION, None),
        ):
            on = view_prefs.enabled(key)
            action.blockSignals(True)
            action.setChecked(on)
            action.blockSignals(False)
            if apply is not None:
                apply(on)
        self._update_ruff_label()
        self._sync_invisible_actions()

    def _sync_invisible_actions(self):
        """A Nézet → Láthatatlan karakterek pipái a beállítást kövessék (Beállításokból is)."""
        self.whitespace_actions[view_prefs.whitespace_mode()].setChecked(True)
        self.unicode_action.setChecked(view_prefs.unicode_highlight())

    def fix_invisibles_in_current(self):
        editor = self.tabs.currentWidget()
        if not isinstance(editor, CodeEditor):
            return
        new_text, count = fix_text(editor.toPlainText())
        if not count:
            self._flash("Nincs gyanús láthatatlan karakter ebben a fájlban", 4000)
            return
        editor.replace_text(new_text)  # egy lépésben: Ctrl+Z visszavonja
        self._flash(f"{count} láthatatlan karakter javítva (Ctrl+Z: visszavonás)", 6000)

    def _set_tree_visible(self, on: bool):
        self.project_tree.setVisible(on)
        view_prefs.set_enabled(view_prefs.PROJECT_TREE, on)

    def _set_panel_visible(self, on: bool):
        self.bottom_tabs.setVisible(on)
        view_prefs.set_enabled(view_prefs.BOTTOM_PANEL, on)
        if not on and self.bottom_tabs.isAncestorOf(QApplication.focusWidget()):
            editor = self.tabs.currentWidget()
            if editor is not None:
                editor.setFocus()

    def _share_side_panels(self):
        """A szerkesztő 55%, a jobb oldali panelek (Előnézet, Magyarázat) osztoznak a többin."""
        splitter = self.editor_splitter
        total = sum(splitter.sizes())
        side = [i for i in range(1, splitter.count()) if splitter.widget(i).isVisible()]
        if not side:
            return
        splitter.setSizes([int(total * 0.55)] + [
            int(total * 0.45 / len(side)) if i in side else 0 for i in range(1, splitter.count())
        ])

    def _show_preview(self, on: bool):
        self.preview.setVisible(on)
        if not on:
            return
        if self.isVisible():
            self._fit_preview()
        else:
            # Induláskor az ablak még nem kapta meg a végleges méretét – utána számolunk
            QTimer.singleShot(0, self._fit_preview)

    def _fit_preview(self):
        """Ha az előnézetnek nincs használható mentett szélessége (rejtve 0-ra állt, így
        a minimumára ugrana), kapjon rendes helyet; a beállított szélesség megmarad."""
        if not self.preview.isVisible():
            return
        self.editor_splitter.refresh()  # a most megjelent panel szélessége már most számolódjon ki
        if self.editor_splitter.sizes()[1] <= self.preview.minimumWidth():
            self._share_side_panels()

    def _set_preview_visible(self, on: bool):
        self._show_preview(on)
        view_prefs.set_enabled(view_prefs.PREVIEW, on)
        self._update_preview_source()

    def _update_preview_source(self):
        """Az előnézet az aktuális fület kövesse, ha az .md / .html. Ha nem (pl. a
        hozzá tartozó .css-t szerkeszted), a legutóbbi oldalnál marad – mentéskor
        frissül, így a CSS változása is azonnal látszik."""
        editor = self.tabs.currentWidget()
        if isinstance(editor, CodeEditor) and preview_kind(editor.file_path):
            self.preview.set_editor(editor)
            return
        shown = self.preview.current_editor()
        if shown is None or self.tabs.indexOf(shown) == -1:
            self.preview.set_editor(None)

    # ---------------------------------------------------------------- Claude Code panel

    CLAUDE_PANEL_WIDTH = 420

    def _set_claude_visible(self, on: bool):
        view_prefs.set_enabled(view_prefs.CLAUDE_PANEL, on)
        self._show_claude_panel(on)
        if on:
            self.claude_panel.focus_input()
        elif self.claude_panel.isAncestorOf(QApplication.focusWidget()):
            editor = self.tabs.currentWidget()
            if editor is not None:
                editor.setFocus()

    def _show_claude_panel(self, on: bool):
        self.claude_panel.set_project(self.project_root)
        if self._claude_floating:
            self._show_claude_window(on)
            return
        was_visible = self.claude_panel.isVisible()
        if not on and was_visible:
            self._remember_claude_width()
        self.claude_panel.setVisible(on)
        if not on or was_visible:
            return
        if self.isVisible():
            self._fit_claude_panel()
        else:
            # Induláskor az ablak még nem kapta meg a végleges méretét – utána számolunk
            QTimer.singleShot(0, self._fit_claude_panel)

    def _restyle(self) -> None:
        self.setPalette(current_palette())
        self.setStyleSheet(current_stylesheet())
        if self._claude_window is not None:  # az önálló ablak nem a főablak gyereke: külön kell
            self._claude_window.setPalette(current_palette())
            self._claude_window.setStyleSheet(current_stylesheet())

    def _toggle_claude_floating(self) -> None:
        """⧉ gomb: a panel önálló ablakba költözik, vagy vissza a főablak jobb szélére."""
        floating = not self._claude_floating
        if not floating:
            self._hide_claude_window()
        else:
            self._remember_claude_width()
        self._claude_floating = floating
        _settings().setValue("layout/claude_floating", floating)
        self.claude_panel.set_floating(floating)
        if floating:
            self._show_claude_window(True)
        else:
            self.main_splitter.addWidget(self.claude_panel)  # a harmadik elem: a jobb szél
            self.claude_panel.show()
            self._fit_claude_panel()
            self.claude_panel.focus_input()

    def _show_claude_window(self, on: bool) -> None:
        if not on:
            self._hide_claude_window()
            return
        if self._claude_window is None:
            self._claude_window = ClaudeWindow(self)
            self._claude_window.closed.connect(lambda: self.view_claude_action.setChecked(False))
        window = self._claude_window
        self.claude_panel.set_floating(True)
        window.adopt(self.claude_panel)
        root = self.project_root
        window.setWindowTitle(f"Claude Code – {root.name}" if root else "Claude Code")
        window.show()
        window.raise_()
        window.activateWindow()

    def _hide_claude_window(self) -> None:
        if self._claude_window is not None and self._claude_window.isVisible():
            self._claude_window.hide()

    def _on_tree_view_changed(self, index: int):
        # Egy körrel később: addigra a fa minimuma is az új nézethez igazodik (különben
        # a splitter a régi, szélesebb minimumot tartaná)
        QTimer.singleShot(0, lambda: self._apply_tree_width(index))

    def _apply_tree_width(self, index: int):
        sizes = self.main_splitter.sizes()
        if len(sizes) < 2 or not self.project_tree.isVisible():
            return
        need = self.project_tree.needed_width()
        if sizes[0] < need:
            if self._tree_width_before is None:
                self._tree_width_before = sizes[0]
            target = need
        elif index == 0 and self._tree_width_before is not None:
            target = max(need, self._tree_width_before)
            self._tree_width_before = None
        else:
            return
        sizes[1] = max(300, sizes[1] - (target - sizes[0]))
        sizes[0] = target
        self.main_splitter.setSizes(sizes)

    def _remember_claude_width(self):
        sizes = self.main_splitter.sizes()
        if len(sizes) == 3 and sizes[2] > 0 and self.claude_panel.isVisible():
            _settings().setValue("layout/claude_width", sizes[2])

    def _fit_claude_panel(self):
        """Megjelenéskor a panel a legutóbbi (vagy az alap-) szélességét kapja, a szerkesztőtől."""
        sizes = self.main_splitter.sizes()
        if not self.claude_panel.isVisible() or len(sizes) != 3:
            return
        try:
            width = int(_settings().value("layout/claude_width", self.CLAUDE_PANEL_WIDTH))
        except (TypeError, ValueError):
            width = self.CLAUDE_PANEL_WIDTH
        width = max(self.claude_panel.minimumSizeHint().width(), min(width, sum(sizes) // 2))
        sizes[1] = max(300, sizes[1] - (width - sizes[2]))
        sizes[2] = width
        self.main_splitter.setSizes(sizes)

    def _claude_context(self) -> tuple[str, int, int] | None:
        """@ Aktív fájl: (projekt-relatív út, első kijelölt sor, utolsó sor) – sor 0: nincs kijelölés."""
        rel = self._current_rel_file()
        if rel is None:
            return None
        editor = self.tabs.currentWidget()
        cursor = editor.textCursor()
        if not cursor.hasSelection():
            return rel, 0, 0
        doc = editor.document()
        first = doc.findBlock(cursor.selectionStart()).blockNumber() + 1
        end_block = doc.findBlock(cursor.selectionEnd())
        last = end_block.blockNumber() + 1
        if end_block.position() == cursor.selectionEnd() and last > first:
            last -= 1  # a kijelölés a következő sor elején ér véget
        return rel, first, last

    def reload_current_file(self):
        """Ctrl+R / Kezdőlap → Oldal újratöltése: csak az aktív fül töltődik újra a lemezről."""
        editor = self.tabs.currentWidget()
        if not isinstance(editor, CodeEditor):
            self._flash("Nincs megnyitott fájl")
            return
        name = editor.file_path.name
        if editor.is_dirty:
            if QMessageBox.question(
                self,
                "Oldal újratöltése",
                f"A(z) {name} fülön mentetlen változás van.\n\n"
                "Újratöltöm a lemezről? (A mostani szöveg a helyi előzményekbe kerül.)",
            ) != QMessageBox.StandardButton.Yes:
                return
            local_history.record(editor.file_path, editor.toPlainText(), "Újratöltés előtt")
        if not editor.file_path.exists():
            self._flash(f"{name}: a fájl nem létezik a lemezen")
            return
        changed = editor.reload_from_disk()
        self._update_tab_title(editor)
        self._update_preview_source()
        self.preview.refresh()  # a hivatkozott .css / kép változása az előnézetben is látsszon
        if changed:
            self.toast.show_message(f"⟳  {name} újratöltve")
        else:
            self.toast.show_message(f"{name}: nincs változás a lemezen", ok=False)

    def _reload_changed_files(self, paths: list):
        """Claude módosította a fájlt: a nyitott fül újratöltődik (ha nincs benne mentetlen változás)."""
        for path in paths:
            target = Path(path)
            for i in range(self.tabs.count()):
                editor = self.tabs.widget(i)
                if not isinstance(editor, CodeEditor) or editor.file_path.resolve() != target:
                    continue
                if editor.is_dirty:
                    if claude_panel.dirty_tab_mode() != "ask" or QMessageBox.question(
                        self,
                        "Claude módosította a fájlt",
                        f"Claude módosította: {target.name}\n\nA fülön mentetlen változás van. "
                        "Újratöltsem Claude változatával? (A mostani szöveg a helyi előzményekbe kerül.)",
                    ) != QMessageBox.StandardButton.Yes:
                        self._flash(
                            f"Claude módosította: {target.name} – a fülön mentetlen változás van, nem töltöm újra",
                            8000,
                        )
                        continue
                    local_history.record(editor.file_path, editor.toPlainText(), "Claude módosítása előtt")
                if editor.reload_from_disk():
                    self._update_tab_title(editor)

    def _run_claude_in_terminal(self, command: str):
        self.show_terminal_panel()
        self.terminal.run_command(command)

    def _set_statusbar_visible(self, on: bool):
        self.statusBar().setVisible(on)
        view_prefs.set_enabled(view_prefs.STATUSBAR, on)

    def _set_toolbar_style(self, key: str):
        app_settings().setValue("appearance/toolbar_style", key)
        for window in _windows:
            window.apply_toolbar_style()

    @staticmethod
    def _set_ruff_enabled(on: bool):
        """Globális: minden ablak minden szerkesztőjére vonatkozik."""
        view_prefs.set_enabled(view_prefs.RUFF, on)
        for window in _windows:
            window.view_ruff_action.blockSignals(True)
            window.view_ruff_action.setChecked(on)
            window.view_ruff_action.blockSignals(False)
            window._update_ruff_label()
            for i in range(window.tabs.count()):
                editor = window.tabs.widget(i)
                if isinstance(editor, CodeEditor):
                    editor.set_ruff_enabled(on)

    @staticmethod
    def _set_hover_enabled(on: bool):
        view_prefs.set_enabled(view_prefs.HOVER, on)
        for window in _windows:
            window.view_hover_action.blockSignals(True)
            window.view_hover_action.setChecked(on)
            window.view_hover_action.blockSignals(False)

    @staticmethod
    def _set_git_gutter_enabled(on: bool):
        """Nézet → Git-jelzés a sorszámoknál – minden ablakban, minden szerkesztőre."""
        view_prefs.set_enabled(view_prefs.GIT_GUTTER, on)
        for window in _windows:
            window.view_git_gutter_action.blockSignals(True)
            window.view_git_gutter_action.setChecked(on)
            window.view_git_gutter_action.blockSignals(False)
            for editor in window._all_editors():
                editor.update_git_marks()

    def _all_editors(self) -> list[CodeEditor]:
        return [w for i in range(self.tabs.count()) if isinstance(w := self.tabs.widget(i), CodeEditor)]

    def _git_base_key(self) -> object:
        """A szerkesztők HEAD-változatának gyorsítótár-kulcsa: commit / ágváltásra változik."""
        info = self.git.info
        return ("git", str(info.root), info.commit) if info else ("nincs-git", str(self.project_root))

    @staticmethod
    def _set_minimap_visible(on: bool):
        view_prefs.set_enabled(view_prefs.MINIMAP, on)
        for window in _windows:
            window.view_minimap_action.blockSignals(True)
            window.view_minimap_action.setChecked(on)
            window.view_minimap_action.blockSignals(False)
            for i in range(window.tabs.count()):
                editor = window.tabs.widget(i)
                if isinstance(editor, CodeEditor):
                    editor.set_minimap_visible(on)

    MAX_HISTORY_ITEMS = 40

    def _fill_history_menu(self, menu: QMenu, undo: bool):
        """Visszavonás ▾ / Mégis ▾ lista: a k. elemet választva k lépés történik egyszerre."""
        menu.clear()
        editor = self.tabs.currentWidget()
        if not isinstance(editor, CodeEditor):
            menu.addAction("Nincs megnyitott fájl").setEnabled(False)
            return
        history = editor.undo_history
        labels = history.undo_labels() if undo else history.redo_labels()
        self._menu_header(menu, "Visszavonandó műveletek" if undo else "Újra elvégezhető műveletek")
        if not labels:
            menu.addAction("    nincs").setEnabled(False)
            return
        for count, label in enumerate(labels[: self.MAX_HISTORY_ITEMS], start=1):
            action = menu.addAction(f"    {label}")
            action.setToolTip(
                f"{count} lépés {'visszavonása' if undo else 'újra elvégzése'} – idáig bezárólag"
            )
            if undo:
                action.triggered.connect(lambda _c=False, ed=editor, n=count: ed.undo_with_hint(n))
            else:
                action.triggered.connect(lambda _c=False, ed=editor, n=count: ed.redo_with_hint(n))
        if len(labels) > self.MAX_HISTORY_ITEMS:
            menu.addAction(f"    … és még {len(labels) - self.MAX_HISTORY_ITEMS} lépés").setEnabled(False)

    def show_project_search(self):
        """Ctrl+Shift+F: oldalsáv → Keresés; a kijelölt szöveg (ha egy soros) lesz a keresett."""
        if not self.view_tree_action.isChecked():
            self.view_tree_action.setChecked(True)
        self.project_tree.show_view(self.project_tree.view_index(self.search_panel))
        editor = self.tabs.currentWidget()
        selected = editor.textCursor().selectedText() if isinstance(editor, CodeEditor) else ""
        self.search_panel.focus_query(selected if "\u2029" not in selected else "")

    def _show_tag(self, name: str):
        """A Git panel commitlistájának tag-jelvényéről: Tag nézet, a tag kijelölve."""
        self.project_tree.show_view(self.project_tree.view_index(self.tag_panel))
        self.tag_panel.show_tag(name)

    def _on_tags_changed(self):
        """A .git/refs/tags változott (akár a terminálból): jelvények és a Tag nézet frissítése."""
        self.git_panel.mark_stale(self.git_panel.branch)
        self.tag_panel.refresh_later()

    def _open_at_match(self, path: Path, line: int, column: int, length: int):
        """Keresési találat: a fájl megnyitása, a találat kijelölve, középre görgetve."""
        self.open_file(path)
        editor = self.tabs.currentWidget()
        if not isinstance(editor, CodeEditor) or editor.file_path != path.resolve():
            return
        block = editor.document().findBlockByNumber(line - 1)
        if not block.isValid():
            return
        cursor = editor.textCursor()
        cursor.setPosition(block.position() + min(column, block.length() - 1))
        cursor.setPosition(
            block.position() + min(column + length, block.length() - 1), QTextCursor.MoveMode.KeepAnchor
        )
        editor.setTextCursor(cursor)
        editor.centerCursor()
        editor.setFocus()

    def _open_editor_texts(self) -> dict[Path, str]:
        return {
            self.tabs.widget(i).file_path.resolve(): self.tabs.widget(i).toPlainText()
            for i in range(self.tabs.count())
            if isinstance(self.tabs.widget(i), CodeEditor)
        }

    def _replace_in_open_editor(self, path: Path, text: str) -> bool:
        idx = self._tab_index_of(path)
        editor = self.tabs.widget(idx) if idx != -1 else None
        if not isinstance(editor, CodeEditor):
            return False
        editor.replace_text(text)  # egy visszavonható lépés; a fül *-gal jelzi a mentetlent
        return True

    def _with_editor(self, action):
        editor = self.tabs.currentWidget()
        if isinstance(editor, CodeEditor):
            action(editor)
        else:
            self._flash("Nincs megnyitott fájl")

    def _zoom(self, step: int):
        size = fonts.change_editor_zoom(step)
        percent = fonts.zoom_percent()
        note = " – eredeti méret" if percent == 100 else ""
        self._flash(f"Nagyítás: {percent}% ({size} pt){note}", 2500)

    def _update_zoom_label(self):
        percent = fonts.zoom_percent()
        self.zoom_button.setText(f"{percent}%")
        font = self.zoom_button.font()
        font.setBold(percent != 100)  # eltérő nagyításnál feltűnőbb
        self.zoom_button.setFont(font)

    @staticmethod
    def _set_error_lens_enabled(on: bool):
        view_prefs.set_enabled(view_prefs.ERROR_LENS, on)
        for window in _windows:
            window.view_lens_action.blockSignals(True)
            window.view_lens_action.setChecked(on)
            window.view_lens_action.blockSignals(False)
            for i in range(window.tabs.count()):
                editor = window.tabs.widget(i)
                if isinstance(editor, CodeEditor):
                    editor.refresh_error_lens()

    def _update_ruff_label(self):
        if ruff_command() is None:
            self.ruff_label.setText("Ruff ✖")
            self.ruff_label.setToolTip(
                "A Ruff nincs telepítve.\nTelepítés: sudo apt install pipx && pipx install ruff\n"
                "(utána indítsd újra a programot)"
            )
        elif not view_prefs.enabled(view_prefs.RUFF):
            self.ruff_label.setText("Ruff ki")
            self.ruff_label.setToolTip("A Ruff-ellenőrzés ki van kapcsolva (Nézet → Ruff-ellenőrzés)")
        else:
            self.ruff_label.setText("Ruff ✔")
            self.ruff_label.setToolTip(" ".join(ruff_command()))

    def _apply_icons(self):
        """Rendszertéma-ikonok (pl. Breeze); sötét módban világosra színezve.
        Ha a rendszer ikontémája nem érhető el, a saját SVG-ikonok lépnek be."""
        dark = is_dark()
        for name, (theme_name, fallback) in self.ACTION_ICONS.items():
            getattr(self, name).setIcon(
                themed_icon(theme_name, dark, lambda f=fallback: own_icon(f))
            )
        if hasattr(self, "git_button"):
            self.git_button.setIcon(themed_icon("vcs-branch", dark, lambda: own_icon("branch")))
        self.project_tree.set_view_icon(
            0, themed_icon("folder", dark, lambda: own_icon("folder-open"))
        )
        for panel, theme_name, fallback in (
            (self.search_panel, "edit-find", "document-open"),
            (self.git_panel, "vcs-branch", "branch"),
            (self.tag_panel, "tag", "tag"),
        ):
            self.project_tree.set_view_icon(
                self.project_tree.view_index(panel),
                themed_icon(theme_name, dark, lambda f=fallback: own_icon(f)),
            )
        if hasattr(self, "venv_button"):
            self._refresh_interpreter_status()  # a venv-ikon is a színmódhoz igazodjon
        if hasattr(self, "git"):
            self._update_git_badge(self.git.info)  # a pötty színe is a színmódhoz igazodjon

    def _setup_statusbar(self):
        bar = self.statusBar()

        # Bal oldal: git ág + állapot, mellette az átmeneti üzenetek helye
        self.git_menu = QMenu(self)
        self.git_menu.setToolTipsVisible(True)
        self.git_menu.aboutToShow.connect(self._build_git_menu)
        self.git_button = QToolButton()
        self.git_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.git_button.setIconSize(QSize(16, 16))
        self.git_button.setAutoRaise(True)
        self.git_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.git_button.setMenu(self.git_menu)
        # A gomb mindig a teljes feliratát kapja; az üzenet csak a maradék helyen él
        self.git_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.message_label = QLabel()
        self.message_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._message_timer = QTimer(self)
        self._message_timer.setSingleShot(True)
        self._message_timer.timeout.connect(self.message_label.clear)
        # GitHub-művelet folyamatban (szinkronizálás, feltöltés…): ide-oda futó csík + felirat
        self.remote_busy_box = QWidget()
        busy_layout = QHBoxLayout(self.remote_busy_box)
        busy_layout.setContentsMargins(6, 0, 6, 0)
        busy_layout.setSpacing(6)
        # Két változat (Beállítások → Megjelenés → Git nézet), a művelet elején választ
        self.remote_busy_bars = {"classic": ClassicProgress(), "knightrider": KnightRiderBar()}
        self.remote_busy_label = QLabel()
        self._remote_busy_text = ""
        for widget in self.remote_busy_bars.values():
            widget.hide()
            busy_layout.addWidget(widget)
        busy_layout.addWidget(self.remote_busy_label)
        self.remote_busy_box.hide()
        bar.addWidget(self.git_button)
        bar.addWidget(self.remote_busy_box)
        bar.addWidget(self.message_label, 1)
        self._on_git_info(None)

        self.cursor_label = QLabel()
        self.ruff_label = QLabel()

        # Sorvég (LF / CRLF): megnyitáskor felismerve, mentéskor megőrizve; kattintva váltható
        self.eol_menu = QMenu(self)
        self.eol_menu.aboutToShow.connect(self._build_eol_menu)
        self.eol_button = QToolButton()
        self.eol_button.setAutoRaise(True)
        self.eol_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.eol_button.setMenu(self.eol_menu)

        self.venv_menu = QMenu(self)
        self.venv_menu.aboutToShow.connect(self._build_interpreter_menu)
        self.venv_button = QToolButton()
        self.venv_button.setAutoRaise(True)
        self.venv_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.venv_button.setIconSize(QSize(16, 16))
        self.venv_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.venv_button.setMenu(self.venv_menu)

        # Csak akkor látszik, ha a projektnek még nincs venv-je: egy kattintással telepít
        self.venv_install_button = QToolButton()
        self.venv_install_button.setAutoRaise(True)
        self.venv_install_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.venv_install_button.setIconSize(QSize(16, 16))
        self.venv_install_button.setText("Telepítés")
        self.venv_install_button.clicked.connect(self.install_project_venv)

        # Nagyítás: [−] [100%] [+] – a százalékra kattintva vissza az eredeti méretre
        zoom_box = QWidget()
        zoom_layout = QHBoxLayout(zoom_box)
        zoom_layout.setContentsMargins(0, 0, 0, 0)
        zoom_layout.setSpacing(0)
        for text, tip, step in (
            ("−", "Kicsinyítés (Ctrl+-, Ctrl+görgő le)", -1),
            ("", "Szerkesztő nagyítása – kattintás: eredeti méret, 100% (Ctrl+0)", 0),
            ("+", "Nagyítás (Ctrl++, Ctrl+görgő fel)", 1),
        ):
            button = QToolButton()
            button.setAutoRaise(True)
            button.setText(text)
            button.setToolTip(tip)
            button.clicked.connect(lambda _c=False, st=step: self._zoom(st))
            zoom_layout.addWidget(button)
            if step == 0:
                self.zoom_button = button
        self._update_zoom_label()
        fonts.zoom_signals.changed.connect(lambda _size: self._update_zoom_label())

        bar.addPermanentWidget(self.cursor_label)
        bar.addPermanentWidget(self.eol_button)
        bar.addPermanentWidget(zoom_box)
        bar.addPermanentWidget(self.ruff_label)
        bar.addPermanentWidget(self.venv_button)
        bar.addPermanentWidget(self.venv_install_button)
        self._refresh_interpreter_status()
        self._update_cursor_label()
        self._apply_icons()  # a git gomb ikonja (az eszköztár előbb épült fel)

    def _show_remote_busy(self, text: str | None):
        """A Git panel hálózati művelete (ui/git_panel.py: _run_remote) – amíg fut, látszik."""
        if text:
            self._remote_busy_text = f"GitHub: {text}"
            self.remote_busy_label.setText(self._remote_busy_text)
            chosen = progress_style()
            for key, widget in self.remote_busy_bars.items():
                widget.set_percent(None)
                widget.setVisible(key == chosen)
        self.remote_busy_box.setVisible(bool(text))

    def _show_remote_progress(self, phase: str, percent: int, main: bool):
        """A git --progress százaléka: a felirat minden szakaszt mutat, a csík a főt."""
        self.remote_busy_label.setText(f"{self._remote_busy_text}  {phase} {percent}%")
        if main:
            for widget in self.remote_busy_bars.values():
                widget.set_percent(percent)

    def _flash(self, text: str, timeout_ms: int = 4000):
        """Átmeneti üzenet az állapotsoron (a git gomb mellett, azt nem takarja el)."""
        self.message_label.setText(text)
        self._message_timer.start(timeout_ms)

    def _activate(self):
        self.show()
        self.raise_()
        self.activateWindow()

    # ------------------------------------------------------ Projekt, ablakok

    @staticmethod
    def window_for_project(root: Path) -> "MiniIDE | None":
        for window in _windows:
            if window.project_root == root:
                return window
        return None

    @staticmethod
    def window_with_file(path: Path) -> "MiniIDE | None":
        for window in _windows:
            if window._tab_index_of(path) != -1:
                return window
        return None

    def set_project(self, root: Path):
        self.project_root = root.resolve()
        session.add_recent_project(self.project_root)
        self.project_tree.set_root_folder(self.project_root)
        self.setWindowTitle(f"{self.project_root.name} — {WINDOW_TITLE}")
        self._load_interpreter_choice()
        self._refresh_interpreter_status()
        self.git.set_path(self.project_root)
        self.search_panel.set_root(self.project_root)
        self.claude_panel.set_project(self.project_root)
        for i in range(self.tabs.count()):
            self._apply_tab_info(i)
        self._restart_terminal_if_running()

    def new_project(self) -> None:
        """Fájl → Új projekt… (ui/new_project.py) – helyben, kérésre a GitHubon is."""
        from ui.new_project import NewProjectDialog

        dialog = NewProjectDialog(self, session.recent_projects())
        accepted = dialog.exec() == NewProjectDialog.DialogCode.Accepted
        path = dialog.result_path
        if path is None:
            return
        session.add_recent_project(path)
        if not accepted:
            self._flash(f"Létrehozva: {path.name} (Fájl → Legutóbbi projektek)", 6000)
            return
        window = self.open_project_folder(path)
        window._flash(f"Új projekt: {path.name}")

    def open_from_github(self) -> None:
        """Fájl → Projekt letöltése a GitHubról… (ui/github_clone.py)."""
        from ui.github_clone import GitHubCloneDialog

        dialog = GitHubCloneDialog(self, session.recent_projects())
        dialog.exec()  # hiba esetén „Bezárás” – a sikeresek akkor is megvannak
        paths = dialog.result_paths
        if not paths:
            return
        for path in paths:
            session.add_recent_project(path)  # a Legutóbbi projektek között is ott legyen
        if not dialog.open_after:
            self._flash("Letöltve: " + ", ".join(p.name for p in paths) + " (Fájl → Legutóbbi projektek)", 6000)
            return
        for path in paths:
            window = self.open_project_folder(path)
            window._flash(f"Megnyitva: {path.name}")

    def open_project_folder(self, folder: Path) -> "MiniIDE":
        """Megnyitja a mappát: ha már nyitva van, oda vált; ha ez az ablak
        foglalt (másik projekt és nyitott fülek), új ablakot nyit."""
        folder = folder.resolve()
        existing = self.window_for_project(folder)
        if existing is not None:
            existing._activate()
            return existing
        if self.project_root is None or self.tabs.count() == 0:
            self.set_project(folder)
            return self
        window = MiniIDE()
        window.set_project(folder)
        window.show()
        return window

    def open_path(self, path: Path) -> "MiniIDE":
        """Fájl megnyitása a megfelelő ablakban: ha más projekthez tartozik, új ablakba."""
        path = path.resolve()

        owner = self.window_with_file(path)
        if owner is None:
            for window in _windows:
                if window.project_root and is_within(path, window.project_root):
                    owner = window
                    break
        if owner is not None:
            owner.open_file(path)
            owner._activate()
            return owner

        root = find_project_root(path)
        empty_here = self.project_root is None and self.tabs.count() == 0
        loose_here = self.project_root is None and root is None
        if empty_here or loose_here:
            if root is not None:
                self.set_project(root)
            self.open_file(path)
            return self

        window = MiniIDE()
        if root is not None:
            window.set_project(root)
        window.open_file(path)
        window.show()
        return window

    def open_single_file_dialog(self):
        start_dir = str(self.project_root or Path.home())
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Fájl megnyitása",
            start_dir,
            "Python fájlok (*.py);;Szöveges fájlok (*.txt *.md *.json *.toml);;Minden fájl (*)",
        )
        if file_path:
            self.open_path(Path(file_path))

    def open_folder(self):
        start_dir = str(self.project_root or Path.home())
        folder = self._choose_folder("Projekt mappa kiválasztása", start_dir)
        if folder:
            self.open_project_folder(Path(folder))

    # ---------------------------------------------------------- Fülek, fájlok

    def _choose_folder(self, title: str, start_dir: str) -> str:
        """Mappaválasztó. A "csak mappák" (ShowDirsOnly) kapcsoló nélkül a KDE a
        megszokott fájlablakot adja mappaválasztó módban (dupla kattintás = belépés);
        vele a régi fanézetes ablakot, ahol a dupla kattintás átnevezést indít."""
        return QFileDialog.getExistingDirectory(
            self, title, start_dir, QFileDialog.Option(0)
        )

    def _tab_index_of(self, path: Path) -> int:
        for i in range(self.tabs.count()):
            editor = self.tabs.widget(i)
            if isinstance(editor, CodeEditor) and editor.file_path == path:
                return i
        return -1

    def open_file(self, path: Path):
        path = path.resolve()
        idx = self._tab_index_of(path)
        if idx != -1:
            self.tabs.setCurrentIndex(idx)
            return

        try:
            content, eol = line_endings.read(path)
        except (OSError, UnicodeDecodeError) as exc:
            QMessageBox.warning(self, "Hiba", f"Nem sikerült megnyitni a fájlt:\n{exc}")
            return

        editor = CodeEditor(path)
        editor.eol = eol
        editor.setPlainText(content)
        editor.is_dirty = False
        editor.refresh_git_base(self._git_base_key())
        editor.document().modificationChanged.connect(
            lambda _modified, ed=editor: self._update_tab_title(ed)
        )
        editor.cursorPositionChanged.connect(self._update_cursor_label)
        editor.textChanged.connect(self._on_editor_text_changed)
        editor.explain_requested.connect(lambda line, ed=editor: self.explain_symbol(ed, line))
        editor.error_explain_requested.connect(lambda diag, ed=editor: self.explain_problem(ed.file_path, diag))
        if hasattr(editor, "hover_context"):
            editor.hover_context = lambda: (self.project_root, self.current_python())
        editor.diagnostics_changed.connect(
            lambda items, ed=editor: self.problems.set_problems(
                ed.file_path, items, self._location_label(ed.file_path)
            )
        )

        idx = self.tabs.addTab(editor, path.name)
        self._apply_tab_info(idx)
        self.tabs.setCurrentIndex(idx)

    def _apply_tab_info(self, idx: int):
        """A fül második sora és tooltipje: melyik projekthez (és almappához) tartozik."""
        editor = self.tabs.widget(idx)
        if not isinstance(editor, CodeEditor):
            return
        path = editor.file_path
        sub = self._location_label(path)
        inside = self.project_root is not None and is_within(path, self.project_root)
        project = self.project_root.name if inside else "—"
        self.tabs.tabBar().setTabData(idx, sub)
        tip = f"{path}\nProjekt: {project}"
        if editor.file_missing:
            tip += "\n\nA fájl nem létezik (törölve, vagy ezen az ágon nincs).\nMentéssel újra létrehozhatod."
        self.tabs.setTabToolTip(idx, tip)
        # A QTabBar gyorsítótárazza a fülméreteket; ez kikényszeríti az újraszámolást
        bar = self.tabs.tabBar()
        bar.setIconSize(bar.iconSize())

    def _location_label(self, path: Path) -> str:
        """Pl. "projA/ui" – a fül második sorához és a Problémák panelhez."""
        if self.project_root and is_within(path, self.project_root):
            rel_dir = path.parent.relative_to(self.project_root).as_posix()
            name = self.project_root.name
            return name if rel_dir == "." else f"{name}/{rel_dir}"
        return "projekten kívül"

    def _update_tab_title(self, editor: CodeEditor):
        idx = self.tabs.indexOf(editor)
        if idx != -1:
            # Törölt fájl (pl. ágváltás után ezen az ágon nincs): a fül áthúzva, pirosan
            missing = not editor.file_path.exists()
            changed = missing != editor.file_missing
            editor.file_missing = missing
            mark = " *" if editor.is_dirty else ""
            self.tabs.setTabText(idx, f"{editor.file_path.name}{mark}")
            if changed:
                self._apply_tab_info(idx)

    def _update_cursor_label(self):
        editor = self.tabs.currentWidget()
        if isinstance(editor, CodeEditor):
            cursor = editor.textCursor()
            line = cursor.blockNumber() + 1
            col = cursor.positionInBlock() + 1
            self.cursor_label.setText(f"Sor {line}, Oszlop {col}")
            self.eol_button.setText(line_endings.NAMES[editor.eol])
            self.eol_button.setToolTip(
                f"Sorvég: {line_endings.DESCRIPTIONS[editor.eol]}\n"
                "Mentéskor ezzel íródik vissza a fájl – kattintás: váltás"
            )
            self.eol_button.show()
        else:
            self.cursor_label.setText("")
            self.eol_button.hide()

    def _build_eol_menu(self):
        self.eol_menu.clear()
        editor = self.tabs.currentWidget()
        if not isinstance(editor, CodeEditor):
            return
        for eol, text in line_endings.DESCRIPTIONS.items():
            action = self.eol_menu.addAction(text)
            action.setCheckable(True)
            action.setChecked(editor.eol == eol)
            action.triggered.connect(lambda _c=False, ed=editor, e=eol: self._set_eol(ed, e))

    def _set_eol(self, editor: CodeEditor, eol: str):
        """Sorvég váltása: a fül módosítottnak számít, mentéskor íródik át a fájl."""
        if editor.eol == eol:
            return
        editor.eol = eol
        editor.is_dirty = True
        self._update_tab_title(editor)
        self._update_cursor_label()
        self._flash(f"Sorvég: {line_endings.NAMES[eol]} – mentéskor íródik át a fájl")

    def save_current_file(self) -> bool:
        editor = self.tabs.currentWidget()
        if not isinstance(editor, CodeEditor):
            return False
        return self.save_editor(editor)

    def save_editor(self, editor: CodeEditor, source: str = "mentés") -> bool:
        """Egy fül mentése; közben helyi előzmény-bejegyzés és a vészmentés törlése."""
        try:
            # Törölt fájl mentése: a mappája is eltűnhetett (pl. ágváltás után)
            editor.file_path.parent.mkdir(parents=True, exist_ok=True)
            text = editor.toPlainText()
            # Ami előtte a lemezen volt (eredeti tartalom, git / külső program írta), az se
            # vesszen el – a record() kihagyja, ha megegyezik a legutóbbi bejegyzéssel
            if editor.file_path.is_file():
                try:
                    previous = editor.file_path.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    previous = None
                if previous is not None and previous != text:
                    local_history.record(editor.file_path, previous, "előző állapot a lemezen")
            line_endings.write(editor.file_path, text, editor.eol)
            local_history.record(editor.file_path, text, source)
            local_history.remove_backup(editor.file_path)
            editor.is_dirty = False
            self._update_tab_title(editor)
            self.git.schedule()
            self.preview.refresh()  # pl. a .css mentése után a HTML-oldal is frissüljön
            return True
        except OSError as exc:
            QMessageBox.critical(self, "Mentési hiba", str(exc))
            return False

    # ------------------------------------------------------- Fájlműveletek

    def _check_new_name(self, folder: Path, name: str) -> Path | None:
        """Új fájl/mappa neve (almappával is: web/index.html) → teljes út, vagy None."""
        name = name.strip().strip("/")
        if not name:
            return None
        parts = Path(name).parts
        if Path(name).is_absolute() or any(p in ("..", ".") for p in parts):
            QMessageBox.warning(self, "Érvénytelen név", "A név nem lehet abszolút út, és nem tartalmazhat .. részt.")
            return None
        target = folder / name
        if target.exists():
            QMessageBox.warning(self, "Már létezik", f"Ilyen nevű elem már van:\n{target}")
            return None
        return target

    def _relative(self, path: Path) -> str:
        if self.project_root and is_within(path, self.project_root):
            rel = path.relative_to(self.project_root).as_posix()
            return f"{self.project_root.name}/{rel}" if rel != "." else self.project_root.name
        return str(path)

    def new_file(self, folder: Path | None = None):
        folder = folder or self.project_tree.selected_folder() or self.project_root
        if folder is None:
            file_path, _ = QFileDialog.getSaveFileName(self, "Új fájl", str(Path.home()))
            if not file_path:
                return
            target = Path(file_path)
        else:
            name, ok = QInputDialog.getText(
                self,
                "Új fájl",
                f"Az új fájl neve itt: {self._relative(folder)}\n"
                "Almappa is megadható, pl. web/index.html\n"
                "(.html, .md, .css, .sh, .py fájl kezdősablonnal indul)",
            )
            if not ok:
                return
            target = self._check_new_name(folder, name)
            if target is None:
                return
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(template_for(target), encoding="utf-8")
            if target.suffix.lower() in EXECUTABLE_SUFFIXES:
                target.chmod(target.stat().st_mode | 0o111)
        except OSError as exc:
            QMessageBox.critical(self, "Nem sikerült", str(exc))
            return
        self.open_path(target)
        QTimer.singleShot(300, lambda: self.project_tree.select_path(target))
        self._flash(f"Új fájl: {self._relative(target)}")

    def new_folder(self, folder: Path | None = None):
        folder = folder or self.project_tree.selected_folder() or self.project_root
        if folder is None:
            self._flash("Előbb nyiss meg egy projektmappát (Ctrl+O)")
            return
        name, ok = QInputDialog.getText(
            self, "Új mappa", f"Az új mappa neve itt: {self._relative(folder)}"
        )
        if not ok:
            return
        target = self._check_new_name(folder, name)
        if target is None:
            return
        try:
            target.mkdir(parents=True)
        except OSError as exc:
            QMessageBox.critical(self, "Nem sikerült", str(exc))
            return
        QTimer.singleShot(300, lambda: self.project_tree.select_path(target))
        self._flash(f"Új mappa: {self._relative(target)}")

    def save_as(self):
        editor = self.tabs.currentWidget()
        if not isinstance(editor, CodeEditor):
            return
        file_path, _ = QFileDialog.getSaveFileName(self, "Mentés másként", str(editor.file_path))
        if not file_path:
            return
        target = Path(file_path).resolve()
        if target == editor.file_path:
            self.save_current_file()
            return
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            line_endings.write(target, editor.toPlainText(), editor.eol)
        except OSError as exc:
            QMessageBox.critical(self, "Mentési hiba", str(exc))
            return
        local_history.record(target, editor.toPlainText(), "mentés másként")
        local_history.remove_backup(editor.file_path)
        # Az eredeti fül bezárul (változatlanul), az új helyen nyílik meg – így a
        # kiemelés és az ellenőrzés is az új kiterjesztéshez igazodik
        editor.is_dirty = False
        self._close_tab(self.tabs.indexOf(editor))
        self.open_path(target)
        self._flash(f"Elmentve: {self._relative(target)}")

    def _tree_shortcut(self, slot):
        path = self.project_tree.path_at(self.project_tree.tree.currentIndex())
        if path is not None:
            slot(path)

    def _editors_under(self, path: Path) -> list[CodeEditor]:
        return [
            self.tabs.widget(i)
            for i in range(self.tabs.count())
            if isinstance(self.tabs.widget(i), CodeEditor)
            and (self.tabs.widget(i).file_path == path or is_within(self.tabs.widget(i).file_path, path))
        ]

    def rename_path(self, path: Path):
        if path == self.project_root:
            return
        new_name, ok = QInputDialog.getText(self, "Átnevezés", "Új név:", text=path.name)
        new_name = new_name.strip()
        if not ok or not new_name or new_name == path.name:
            return
        if "/" in new_name or new_name in (".", ".."):
            QMessageBox.warning(self, "Érvénytelen név", "A név nem tartalmazhat perjelet.")
            return
        target = path.with_name(new_name)
        if target.exists():
            QMessageBox.warning(self, "Már létezik", f"Ilyen nevű elem már van:\n{target}")
            return
        try:
            path.rename(target)
        except OSError as exc:
            QMessageBox.critical(self, "Nem sikerült", str(exc))
            return
        # A nyitott fülek kövessék az új helyet
        for editor in self._editors_under(path):
            old = editor.file_path
            new = target / old.relative_to(path) if old != path else target
            if old.suffix.lower() != new.suffix.lower() and not editor.is_dirty:
                # Más kiterjesztés: újranyitjuk, hogy a kiemelés/ellenőrzés igazodjon
                self._close_tab(self.tabs.indexOf(editor))
                self.open_file(new)
                continue
            self.problems.remove_file(old)
            editor.file_path = new
            idx = self.tabs.indexOf(editor)
            self._apply_tab_info(idx)
            self._update_tab_title(editor)
            editor.refresh_error_lens()  # a Problémák panel az új útvonalra kerüljön
        self._update_preview_source()
        QTimer.singleShot(300, lambda: self.project_tree.select_path(target))
        self._flash(f"Átnevezve: {path.name} → {new_name}")

    def _move_to_trash(self, path: Path) -> bool:
        """Kukába helyezés (visszaállítható). Végleges törlés soha nem történik."""
        result = QFile.moveToTrash(str(path))
        if (result[0] if isinstance(result, tuple) else result) and not path.exists():
            return True
        for command in (["gio", "trash", str(path)], ["kioclient", "move", str(path), "trash:/"]):
            try:
                done = subprocess.run(command, capture_output=True, timeout=15, check=False)
            except (OSError, subprocess.TimeoutExpired):
                continue
            if done.returncode == 0 and not path.exists():
                return True
        return False

    def delete_path(self, path: Path):
        if path == self.project_root:
            return
        kind = "mappát" if path.is_dir() else "fájlt"
        reply = QMessageBox.question(
            self,
            "Áthelyezés a Kukába",
            f"Áthelyezed a Kukába ezt a {kind}?\n\n{self._relative(path)}\n\n"
            "A Kukából visszaállítható.",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        # Az érintett nyitott fülek bezárása (nem mentett változásnál rákérdez)
        for editor in self._editors_under(path):
            idx = self.tabs.indexOf(editor)
            if not self._confirm_discard(idx):
                return
            editor.is_dirty = False
            self._close_tab(self.tabs.indexOf(editor))
        if self._move_to_trash(path):
            self._flash(f"A Kukába került: {self._relative(path)}")
        else:
            QMessageBox.warning(
                self,
                "Nem sikerült",
                f"Nem sikerült a Kukába helyezni:\n{path}\n\n"
                "(Végleges törlést a program nem végez – szükség esetén a fájlkezelőben törölheted.)",
            )

    def _on_tree_context_menu(self, path: Path, global_pos):
        menu = QMenu(self)
        folder = path if path.is_dir() else path.parent
        is_root = path == self.project_root

        if path.is_file():
            menu.addAction("Megnyitás").triggered.connect(lambda: self.open_file(path))
            menu.addSeparator()
        menu.addAction(self.new_file_action.icon(), "Új fájl itt…").triggered.connect(
            lambda: self.new_file(folder)
        )
        menu.addAction(self.new_folder_action.icon(), "Új mappa itt…").triggered.connect(
            lambda: self.new_folder(folder)
        )
        if not is_root:
            menu.addSeparator()
            rename = menu.addAction("Átnevezés…")
            rename.setShortcut(QKeySequence("F2"))
            rename.triggered.connect(lambda: self.rename_path(path))
            delete = menu.addAction(themed_icon("user-trash", is_dark()), "Áthelyezés a Kukába")
            delete.setShortcut(QKeySequence("Del"))
            delete.triggered.connect(lambda: self.delete_path(path))
        menu.addSeparator()
        menu.addAction("Útvonal másolása").triggered.connect(
            lambda: QGuiApplication.clipboard().setText(str(path))
        )
        if self.project_root and is_within(path, self.project_root) and not is_root:
            menu.addAction("Relatív útvonal másolása").triggered.connect(
                lambda: QGuiApplication.clipboard().setText(
                    path.relative_to(self.project_root).as_posix()
                )
            )
        menu.addAction("Megnyitás a fájlkezelőben").triggered.connect(
            lambda: show_in_folder(path) if not is_root else open_path(path)
        )
        menu.addAction("Terminál ebben a mappában").triggered.connect(
            lambda: (self.show_terminal_panel(), self.terminal.run_command(f"cd {shlex.quote(str(folder))}"))
        )
        menu.exec(global_pos)

    def format_current_file(self):
        editor = self.tabs.currentWidget()
        if not isinstance(editor, CodeEditor) or editor.file_path.suffix != ".py":
            return
        old_text = editor.toPlainText()
        new_text = ruff_fix_and_format(old_text, editor.file_path)
        if new_text is None:
            self._flash("A formázás nem sikerült (szintaxishiba vagy nincs Ruff)", 5000)
            return
        if new_text == old_text:
            self._flash("A fájl már rendben van", 3000)
            return

        # Egy szerkesztési lépésben cseréljük, így egy Ctrl+Z visszavonja
        editor.replace_text(new_text)
        self._flash("Ruff: javítva és formázva", 3000)

    def _confirm_discard(self, index: int) -> bool:
        """Nem mentett fülnél rákérdez. True, ha a fül bezárható."""
        editor = self.tabs.widget(index)
        if not (isinstance(editor, CodeEditor) and editor.is_dirty):
            return True
        self.tabs.setCurrentIndex(index)
        reply = QMessageBox.question(
            self,
            "Nem mentett változások",
            f"Mented a változásokat bezárás előtt?\n({editor.file_path.name})",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
        )
        if reply == QMessageBox.StandardButton.Save:
            return self.save_current_file()
        return reply == QMessageBox.StandardButton.Discard

    def _close_tab(self, index: int):
        if not self._confirm_discard(index):
            return
        editor = self.tabs.widget(index)
        if editor is self._previous_editor:
            self._previous_editor = None
        self.tabs.removeTab(index)
        # A removeTab nem törli a widgetet, ezt nekünk kell megtenni
        if isinstance(editor, CodeEditor):
            local_history.remove_backup(editor.file_path)
            editor.shutdown()
            self.problems.remove_file(editor.file_path)
            if self.preview.current_editor() is editor:
                self.preview.set_editor(None)
                self._update_preview_source()
        if editor is not None:
            editor.deleteLater()

    def _goto_problem(self, path: Path, row: int, column: int):
        idx = self._tab_index_of(path)
        if idx == -1:
            return
        self.tabs.setCurrentIndex(idx)
        self.tabs.widget(idx).goto(row, column)

    def _update_problems_title(self, count: int):
        idx = self.bottom_tabs.indexOf(self.problems)
        self.bottom_tabs.setTabText(idx, f"Problémák ({count})" if count else "Problémák")

    # ------------------------------------------------- Értelmező (venv)

    def current_python(self) -> Path:
        if self.interpreter is not None and self.interpreter.exists():
            return self.interpreter
        if self.project_root is not None:
            venvs = find_project_venvs(self.project_root)
            if venvs:
                return venvs[0]
        return system_python()

    def _load_interpreter_choice(self):
        self.interpreter = None
        try:
            data = json.loads(_settings().value("interpreters", "{}") or "{}")
        except (TypeError, json.JSONDecodeError):
            data = {}
        saved = data.get(str(self.project_root))
        if saved and Path(saved).exists():
            self.interpreter = Path(saved)

    def _save_interpreter_choice(self):
        if self.project_root is None:
            return
        settings = _settings()
        try:
            data = json.loads(settings.value("interpreters", "{}") or "{}")
        except (TypeError, json.JSONDecodeError):
            data = {}
        key = str(self.project_root)
        if self.interpreter is None:
            data.pop(key, None)
        else:
            data[key] = str(self.interpreter)
        settings.setValue("interpreters", json.dumps(data))

    def _choose_interpreter(self, python: Path | None):
        self.interpreter = python
        self._save_interpreter_choice()
        self._refresh_interpreter_status()
        self._restart_terminal_if_running()

    def _refresh_interpreter_status(self):
        python = self.current_python()
        version = python_version(str(python)) or "?"
        label = interpreter_label(python, self.project_root)
        mode = "" if self.interpreter is not None else " (auto)"
        # Emoji helyett ikon: a rendszer betűtípusában nem mindig van emoji (üres négyzet)
        dark = is_dark()
        if venv_dir_of(python) is not None:
            self.venv_button.setIcon(
                themed_icon("text-x-python", dark, lambda: own_icon("python"))
            )
            self.venv_button.setText(f"{label} · Python {version}{mode}")
        else:
            self.venv_button.setIcon(themed_icon("dialog-warning", dark, lambda: QIcon()))
            self.venv_button.setText(f"Nincs venv · Python {version}{mode}")
        self.venv_button.setToolTip(f"Használt értelmező:\n{python}\n\nKattints a módosításhoz")
        self._refresh_venv_install_button()

    def _refresh_venv_install_button(self):
        """A „Telepítés” gomb: csak projektben, és csak ha még nincs venv-je."""
        root = self.project_root
        show = root is not None and not find_project_venvs(root)
        self.venv_install_button.setVisible(show)
        if not show:
            return
        script = find_setup_script(root)
        building = self._venv_watch.isActive()
        self.venv_install_button.setEnabled(not building)
        if building:
            text = "Telepítés folyamatban…"
        elif script is not None:
            text = f"Telepítés ({script.name})"
        else:
            text = "Telepítés"
        self.venv_install_button.setText(text)
        self.venv_install_button.setIcon(
            themed_icon("system-software-install", is_dark(), lambda: QIcon())
        )
        if script is not None:
            how = f"A projekt {script.name} szkriptjét futtatja a beépített terminálban."
        elif (root / "requirements.txt").exists():
            how = "Létrehozza a .venv mappát, és telepíti a requirements.txt csomagjait."
        else:
            how = "Létrehozza a .venv mappát (requirements.txt nincs a projektben)."
        self.venv_install_button.setToolTip(f"A projektnek még nincs virtuális környezete.\n{how}")

    def _menu_header(self, menu: QMenu, text: str):
        """Csoportcím a menüben: elválasztó + félkövér, színes felirat térközzel.
        (Letiltott menüpont helyett címke, mert azt a Qt halványan rajzolja.)"""
        menu.addSeparator()
        label = QLabel(text)
        label.setStyleSheet(
            f"font-weight: bold; color: {PALETTE['menu-header']};"
            "padding: 10px 12px 4px 12px;"
        )
        action = QWidgetAction(menu)
        action.setDefaultWidget(label)
        action.setEnabled(False)
        menu.addAction(action)

    def _add_interpreter_item(self, menu: QMenu, text: str, python: Path, current: Path):
        version = python_version(str(python)) or "?"
        action = menu.addAction(f"    {text}   —   Python {version}")
        action.setToolTip(str(python))
        action.setCheckable(True)
        action.setChecked(self.interpreter is not None and python == current)
        action.triggered.connect(lambda _c=False, p=python: self._choose_interpreter(p))

    def _build_interpreter_menu(self):
        menu = self.venv_menu
        menu.clear()
        menu.setToolTipsVisible(True)
        current = self.current_python()

        auto = menu.addAction(f"Automatikus felismerés (most: {interpreter_label(current, self.project_root)})")
        auto.setToolTip(
            "A projekt .venv, venv vagy env mappáját használja;\n"
            "ha egyik sincs, a rendszer Pythonját."
        )
        auto.setCheckable(True)
        auto.setChecked(self.interpreter is None)
        auto.triggered.connect(lambda: self._choose_interpreter(None))

        self._menu_header(menu, "A projekt virtuális környezetei")
        venvs = find_project_venvs(self.project_root) if self.project_root else []
        for python in venvs:
            self._add_interpreter_item(
                menu, interpreter_label(python, self.project_root), python, current
            )
        if not venvs:
            none = menu.addAction("    nincs – lent létrehozhatsz egyet")
            none.setEnabled(False)

        self._menu_header(menu, "Rendszer")
        sys_python = system_python()
        self._add_interpreter_item(menu, f"Rendszer Python ({sys_python})", sys_python, current)

        known = [*venvs, sys_python]
        if self.interpreter is not None and self.interpreter not in known:
            self._menu_header(menu, "Egyéni")
            venv = venv_dir_of(self.interpreter)
            text = str(venv) if venv is not None else str(self.interpreter)
            self._add_interpreter_item(menu, text, self.interpreter, current)

        menu.addSeparator()
        pick_venv = menu.addAction("Másik virtuális környezet (mappa) kiválasztása…")
        pick_venv.setToolTip("Egy venv mappáját kell kiválasztani, pl. ~/valahol/.venv")
        pick_venv.triggered.connect(self._pick_venv_folder)
        pick_python = menu.addAction("Python értelmező (fájl) kiválasztása…")
        pick_python.setToolTip("Egy python futtatható fájl, pl. /usr/bin/python3.12")
        pick_python.triggered.connect(self._pick_interpreter_file)

        menu.addSeparator()
        # Egy lépésben: létrehozás ÉS a csomagok telepítése (nem kell utána külön kattintani)
        root = self.project_root
        script = find_setup_script(root)
        if script is not None:
            text = f"Virtuális környezet létrehozása és telepítése ({script.name})"
            tip = f"A projekt {script.name} szkriptje: .venv + csomagok, egy menetben"
        elif root is not None and (root / "requirements.txt").exists():
            text = "Virtuális környezet létrehozása + requirements.txt telepítése"
            tip = "python -m venv .venv, majd pip install -r requirements.txt – egy menetben"
        else:
            text = "Virtuális környezet létrehozása a projektben (.venv)"
            tip = "python -m venv .venv (a projektben nincs requirements.txt)"
        create = menu.addAction(text)
        create.setToolTip(tip)
        create.setEnabled(root is not None and not (root / ".venv").exists())
        create.triggered.connect(self.create_venv)

        if self.project_root and (self.project_root / "requirements.txt").exists():
            install = menu.addAction("requirements.txt telepítése (frissítés)")
            install.setEnabled(venv_dir_of(current) is not None)
            install.setToolTip(f"pip install -r requirements.txt  ({current})")
            install.triggered.connect(self.install_requirements)

        self._update_setup_script_action()
        if self.setup_script_action.isEnabled():
            menu.addAction(self.setup_script_action)

        check = menu.addAction("Aktiválás ellenőrzése a terminálban")
        check.setToolTip(
            "which python + echo $VIRTUAL_ENV a beépített terminálban:\n"
            "aktivált venv-nél a projekt .venv mappájára mutatnak"
        )
        check.triggered.connect(self.check_venv_activation)

        menu.addAction(self.open_terminal_action)

    def _pick_venv_folder(self):
        start_dir = str(self.project_root or Path.home())
        folder = self._choose_folder(
            "Válaszd ki a virtuális környezet mappáját (pl. .venv) – amelyikben bin/python van",
            start_dir,
        )
        if not folder:
            return
        python = venv_python(Path(folder))
        if python is None:
            QMessageBox.warning(
                self,
                "Nem virtuális környezet",
                f"A kiválasztott mappában nincs bin/python:\n{folder}\n\n"
                "Magát a venv mappát válaszd (pl. a projekt .venv mappáját), "
                "ne a projektmappát.\nTipp: a rejtett (ponttal kezdődő) mappákat "
                "a fájlválasztóban Alt+. mutatja meg.",
            )
            return
        self._choose_interpreter(python)
        self._flash(f"Értelmező: {python}", 5000)

    def _pick_interpreter_file(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Python értelmező kiválasztása – pl. /usr/bin/python3 vagy <venv>/bin/python",
            "/usr/bin",
            "Python értelmező (python python3 python3.*);;Minden fájl (*)",
        )
        if not file_path:
            return
        python = Path(file_path)
        version = python_version(str(python))
        if version is None:
            QMessageBox.warning(
                self,
                "Nem Python értelmező",
                f"Ez a fájl nem futtatható Python értelmezőként:\n{python}\n\n"
                "Egy python / python3 nevű programot válassz (pl. /usr/bin/python3).",
            )
            return
        self._choose_interpreter(python)
        self._flash(f"Értelmező: {python} (Python {version})", 5000)

    def create_venv(self):
        """Venv-menü: létrehozás és telepítés egy lépésben (ugyanaz, mint az
        állapotsor „Telepítés” gombja)."""
        self.install_project_venv()

    def _new_venv_marker(self) -> str:
        """Jelzőfájl a terminálban futó venv-építéshez: a parancs a végén ide írja a
        kilépési kódját, így tudjuk, mikor van tényleg kész (a .venv/bin/pip már a
        csomagtelepítés előtt, vagy egy régi venv-nél már az elején is létezik)."""
        self._venv_done_file = Path(tempfile.gettempdir()) / f"pystudio-venv-{os.getpid()}.done"
        self._venv_done_file.unlink(missing_ok=True)
        return shlex.quote(str(self._venv_done_file))

    def _check_new_venv(self):
        """Akkor kész a venv, amikor a terminálban futó építő parancs véget ért."""
        self._venv_watch_left -= 1
        root = self.project_root
        marker = self._venv_done_file
        finished = marker is not None and marker.exists()
        if finished or self._venv_watch_left <= 0:
            self._venv_watch.stop()
            ok = False
            if finished:
                try:
                    ok = marker.read_text().strip() == "0"
                except OSError:
                    pass
                marker.unlink(missing_ok=True)
            python = venv_python(root / ".venv") if root is not None else None
            if ok and python is not None:
                self._activate_new_venv(root / ".venv")
            elif finished:
                self._flash("A venv építése nem sikerült – részletek a terminálban", 6000)
            self._refresh_interpreter_status()
            # A terminál már aktiválta; a későbbi újraindításokhoz is ez legyen a környezet
            self.terminal.set_start_env(self._terminal_env())

    def _activate_new_venv(self, venv: Path):
        """Az új venv legyen a használt értelmező akkor is, ha korábban kézzel másikat
        (pl. a rendszer Pythonját) választottak. A terminált nem indítjuk újra: abban
        még futhat a csomagtelepítés, és a végén ott is aktiválódik."""
        if self.interpreter is not None and venv_dir_of(self.interpreter) != venv:
            self.interpreter = None  # automatikus: a projekt .venv-je
            self._save_interpreter_choice()
        self._flash(f"Értelmező: {venv.name} (aktiválva)", 5000)

    def _update_setup_script_action(self):
        """A menüpont a projekt szkriptjének nevét mutatja; ha nincs ilyen, szürke."""
        script = find_setup_script(self.project_root)
        name = script.name if script else "build_venv.sh"
        self.setup_script_action.setText(f"{name} futtatása (venv építése)")
        self.setup_script_action.setEnabled(script is not None)

    def install_project_venv(self):
        """Az állapotsor „Telepítés” gombja: build_venv.sh, ha van; különben .venv +
        requirements.txt, egy menetben a beépített terminálban."""
        root = self.project_root
        if root is None:
            return
        if find_setup_script(root) is not None:
            self.run_setup_script()
        else:
            python = shlex.quote(str(system_python()))
            marker = self._new_venv_marker()
            steps = f"{python} -m venv .venv && source .venv/bin/activate"
            if (root / "requirements.txt").exists():
                steps += " && python -m pip install -r requirements.txt"
            command = (
                f"clear; cd {shlex.quote(str(root))} && {{ {steps} "
                "&& echo '✔ .venv kész és aktiválva'; }; "
                f"echo $? > {marker}"
            )
            self.show_terminal_panel()
            self.terminal.run_command(command)
            self._venv_watch_left = 600
            self._venv_watch.start()
        self._refresh_venv_install_button()

    def run_setup_script(self):
        """A projekt build_venv.sh-ja a beépített terminálban; utána frissül az értelmező."""
        script = find_setup_script(self.project_root)
        if script is None:
            self._flash("A projektben nincs build_venv.sh vagy install-venv.sh", 5000)
            return
        marker = self._new_venv_marker()
        self.show_terminal_panel()
        # bash-sel indítjuk, így a futtathatósági jog (chmod +x) sem kell hozzá
        self.terminal.run_command(
            f"clear; cd {shlex.quote(str(script.parent))} && bash {shlex.quote(script.name)}; "
            "code=$?; printf '\\n\\033[90m[Kilépési kód: %s]\\033[0m\\n' \"$code\"; "
            # Siker esetén a terminál is a kész venv-vel folytatódik (mint a source activate)
            "if [ \"$code\" -eq 0 ] && [ -f .venv/bin/activate ]; then "
            "source .venv/bin/activate && echo '✔ .venv aktiválva'; fi; "
            f"echo \"$code\" > {marker}"
        )
        self._venv_watch_left = 600
        self._venv_watch.start()

    def check_venv_activation(self):
        """A beépített terminálban kiírja, melyik Python és venv él (which python, $VIRTUAL_ENV)."""
        self.show_terminal_panel()
        self.terminal.run_command(
            "clear; echo \"which python:  $(which python 2>/dev/null || echo '(nincs)')\"; "
            "echo \"VIRTUAL_ENV:   ${VIRTUAL_ENV:-(nincs aktiválva)}\""
        )

    def install_requirements(self):
        if self.project_root is None:
            return
        python = shlex.quote(str(self.current_python()))
        self.show_terminal_panel()
        self.terminal.run_command(
            f"cd {shlex.quote(str(self.project_root))} && {python} -m pip install -r requirements.txt"
        )

    # ------------------------------------------------------------- Git

    # ------------------------------------------------ ütközés feloldása (merge)

    def _conflict_state(self) -> tuple[Path | None, list[str]]:
        """(repó, még javítandó ütköző fájlok) – üres lista, ha nincs áthozás folyamatban."""
        root = self.git.root
        if root is None or not git_ops.operation(root):
            return root, []
        return root, git_ops.unresolved_files(root)

    def _update_conflict_bar(self):
        if not hasattr(self, "conflict_bar"):
            return
        root, remaining = self._conflict_state()
        editor = self.tabs.currentWidget()
        rel = None
        if root is not None and isinstance(editor, CodeEditor) and is_within(editor.file_path, root):
            rel = editor.file_path.relative_to(root.resolve()).as_posix()
        if rel is None or rel not in git_ops.conflicted_files(root):
            self.conflict_bar.hide()
            return
        _ok, target = run_git(root, "branch", "--show-current")
        self.conflict_bar.show_for(
            editor.file_path.name, git_ops.operation_source(root), target or "HEAD", max(1, len(remaining))
        )

    def resolve_conflicts(self, files: list[str] | None = None):
        """Javítás: az ütköző fájlok megnyitása, a kurzor az első <<<<<<< sorra ugrik."""
        root, remaining = self._conflict_state()
        files = [f for f in (files or remaining) if f in remaining] or remaining
        if root is None or not files:
            self._update_conflict_bar()
            return
        for rel in reversed(files):  # a végén az első lesz elöl
            self.open_file(root / rel)
        editor = self.tabs.currentWidget()
        if isinstance(editor, CodeEditor):
            line = git_ops.first_conflict_line(editor.toPlainText())
            if line:
                editor.goto(line, 1)
        self._update_conflict_bar()

    def accept_conflict(self):
        """Elfogad: mentés → maradt-e ütközésjel → git add → következő fájl, vagy befejezés."""
        root = self.git.root
        editor = self.tabs.currentWidget()
        if root is None or not isinstance(editor, CodeEditor):
            return
        text = editor.toPlainText()
        if git_ops.has_conflict_markers(text):
            line = git_ops.first_conflict_line(text)
            if line:
                editor.goto(line, 1)
            QMessageBox.warning(
                self, "Még van ütközésjel",
                "A fájlban még vannak <<<<<<< / >>>>>>> jelek.\n\n"
                "Hagyd meg a jó változatot (vagy mindkettőt), és töröld a jelölő sorokat "
                "(<<<<<<<, =======, >>>>>>>), aztán újra Elfogad.",
            )
            return
        if editor.is_dirty and not self.save_current_file():
            return
        rel = editor.file_path.relative_to(root.resolve()).as_posix()
        ok, out = git_ops.mark_resolved(root, rel)
        if not ok:
            QMessageBox.warning(self, "Elfogadás nem sikerült", out)
            return

        remaining = git_ops.unresolved_files(root)
        if remaining:
            self._flash(f"Elfogadva: {editor.file_path.name} – még {len(remaining)} ütköző fájl")
            self.git.refresh()
            self.resolve_conflicts(remaining)
            return
        state, out = git_ops.finish_operation(root)
        if state == "conflict":
            # Kiválogatásnál a következő commit is ütközhet: azt is javítani kell
            self.git.refresh()
            self.git_panel.refresh()
            self._after_branch_change("Elfogadva – a következő commit is ütközik")
            self.resolve_conflicts(out.splitlines())
            return
        if state != "ok":
            QMessageBox.warning(self, "Az áthozás folytatása nem sikerült", out)
            self._update_conflict_bar()
            return
        self.git_panel.clear_message()
        self.conflict_bar.hide()
        self._after_git_panel_change(f"{out} – minden ütközés feloldva")

    def _on_git_info(self, info: GitInfo | None):
        self._update_conflict_bar()
        key = self._git_base_key()
        for editor in self._all_editors():
            editor.refresh_git_base(key)
        self._update_git_badge(info)
        if hasattr(self, "git_panel"):
            branch = info.branch if info else None
            if self.git_panel.root != self.git.root:
                self.git_panel.set_root(self.git.root, branch)
            else:
                self.git_panel.mark_stale(branch)
            if self.tag_panel.root != self.git.root:
                self.tag_panel.set_root(self.git.root, branch)
            else:
                self.tag_panel.mark_stale(branch)
        button = self.git_button
        if GIT is None:
            button.setText("Nincs git")
            button.setToolTip("A git nincs telepítve")
            return
        if info is None:
            button.setText("nincs git repó")
            button.setToolTip("A projekt nem git repó – kattints a létrehozáshoz")
            return

        name = info.branch or f"leválasztva @ {info.commit}"
        parts = [name]
        if info.conflicts:
            parts.append(f"⚠ {info.conflicts} ütközés")
        if info.changed:
            parts.append(f"● {info.changed}")
        if info.untracked:
            parts.append(f"+{info.untracked}")
        if info.clean:
            parts.append("✔")
        if info.upstream and (info.ahead or info.behind):
            parts.append(f"↑{info.ahead} ↓{info.behind}")
        button.setText("  ".join(parts))

        tip = [f"Ág: {name}", f"Repó: {info.root}"]
        tip.append(
            "Nincs módosítás"
            if info.clean
            else f"Módosított: {info.changed}, új (nem követett): {info.untracked}, "
            f"ütközés: {info.conflicts}"
        )
        if info.upstream:
            tip.append(f"Követett ág: {info.upstream} (előtte {info.ahead}, mögötte {info.behind})")
        tip.append("\nKattints az ágváltáshoz")
        button.setToolTip("\n".join(tip))

    def _update_git_badge(self, info: GitInfo | None):
        """Pötty a bal oldali Git ikonon: kék = nem commitolt változás, piros = ütközés."""
        index = self.project_tree.view_index(self.git_panel)
        if info is None or info.clean:
            self.project_tree.set_view_badge(index, None, "Git" + ("" if info is None else " – nincs változás"))
            return
        parts = []
        if info.conflicts:
            parts.append(f"{info.conflicts} ütközés")
        if info.changed:
            parts.append(f"{info.changed} módosított")
        if info.untracked:
            parts.append(f"{info.untracked} új")
        key = "diag-error" if info.conflicts else "menu-header"
        self.project_tree.set_view_badge(index, color(key), "Git – " + ", ".join(parts))

    def _build_git_menu(self):
        menu = self.git_menu
        menu.clear()
        root = self.git.root

        if GIT is None:
            menu.addAction("A git nincs telepítve").setEnabled(False)
            return
        if root is None:
            init = menu.addAction("Git repó létrehozása a projektben (git init)")
            init.setEnabled(self.project_root is not None)
            init.triggered.connect(self.git_init)
            return

        info = self.git.info
        current = info.branch if info else None
        branches = local_branches(root)

        self._add_branch_grid(menu, root, branches, current)

        menu.addSeparator()
        new = menu.addAction("Új ág létrehozása…")
        new.setToolTip(
            f"Új helyi ág a jelenlegi ágból ({current or (info.commit if info else '')}), az "
            "előzményeivel együtt (VSCode: Create Branch…)"
        )
        new.triggered.connect(self.create_branch)
        new_from = menu.addAction("Új ág innen…")
        new_from.setToolTip(
            "Új helyi ág egy választott ágból indítva – pl. javítás a main-ből, miközben a dev-en "
            "vagy (VSCode: Create Branch From…)"
        )
        new_from.setEnabled(bool(branches))
        new_from.triggered.connect(lambda: self.create_branch(choose_base=True))
        # Ág törlése…: halvány piros (saját menüelem – a QAction színe nem állítható)
        # A Klasszikus stílusban a natív Fusion menü beljebb kezdi a szöveget
        delete_item = DangerMenuItem(
            "Ág törlése…", color("danger-soft"), left=19 if style_mode() == "classic" else 4
        )
        delete_item.setToolTip(
            "Helyi ág(ak) törlése, kérésre a GitHubon lévő párjukkal együtt. "
            "A jelenlegi ág nem törölhető."
        )
        delete_item.clicked.connect(lambda: (menu.close(), QTimer.singleShot(0, self.delete_branches)))
        delete_action = QWidgetAction(menu)
        delete_action.setDefaultWidget(delete_item)
        menu.addAction(delete_action)
        menu.addAction("Állapot frissítése").triggered.connect(self.git.refresh)

    def _add_branch_grid(self, menu: QMenu, root: Path, branches: list[str], current: str | None):
        """Két oszlop (ui/branch_grid.py): bal oldalt a helyi ágak (váltás), jobb oldalt a
        távoli ágak csak támpontként – kattintani ott csak a CSAK fent lévő ágra lehet."""
        remote = git_ops.remote_name(root)
        mode = remote_mode()
        if mode == "hidden":
            remote = None
        remote_list = git_ops.remote_branches(root, remote) if remote else []
        states = {
            b: git_ops.ahead_behind(root, b, f"{remote}/{b}") for b in remote_list if b in branches
        }
        grid = BranchGrid(branches, current, remote, remote_list, states, remote_actions=mode == "on")

        def later(func, *args):
            # Előbb bezárul a menü, utána jön a git-művelet (párbeszédablak is jöhet)
            menu.close()
            QTimer.singleShot(0, lambda: func(*args))

        grid.switch_requested.connect(lambda b: later(self.switch_branch, b))
        if remote:
            grid.track_requested.connect(lambda b: later(self._track_remote_branch, remote, b))
        grid.fetch_requested.connect(lambda: later(self.git_panel.do_fetch))
        if remote:
            grid.compare_requested.connect(lambda b: later(self._compare_with_remote, remote, b))

        action = QWidgetAction(menu)
        action.setDefaultWidget(grid)
        menu.addAction(action)

    def _compare_with_remote(self, remote: str, branch: str):
        """ⓘ az ágmenüben: a helyi ág és a GitHubon lévő párja közti eltérő commitok."""
        root = self.git.root
        if root is not None:
            BranchCompareDialog(self, root, branch, remote).exec()

    def _track_remote_branch(self, remote: str, branch: str):
        root = self.git.root
        if root is None or not self._save_all_before_git():
            return
        ok, output = run_git(root, "switch", "-c", branch, "--track", f"{remote}/{branch}")
        if not ok:
            QMessageBox.warning(self, "Nem sikerült", output)
            return
        self._after_branch_change(f"Új helyi ág a GitHubról: {branch} ({remote}/{branch})")

    def _save_all_before_git(self) -> bool:
        """Ágváltás előtt minden nyitott, módosított fájlt menteni kell. True = mehet."""
        dirty = [
            self.tabs.widget(i)
            for i in range(self.tabs.count())
            if isinstance(self.tabs.widget(i), CodeEditor) and self.tabs.widget(i).is_dirty
        ]
        if not dirty:
            return True
        names = "\n".join(f"  • {ed.file_path.name}   ({self._location_label(ed.file_path)})" for ed in dirty)
        reply = QMessageBox.question(
            self,
            "Nem mentett fájlok",
            "Ezeknek a füleknek a tartalma a szerkesztőben eltér a lemezen lévőtől "
            "(a fülön * jelzi). A git – és a commit – csak a mentett állapotot látja, ezért "
            f"ezek a változások még nincsenek commitolva:\n\n{names}\n\n"
            "Mentés: lemezre írja őket (utána a Változások között látszanak).\n"
            "Elvetés: a szerkesztő visszatölti a lemezen lévő változatot.",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
        )
        if reply == QMessageBox.StandardButton.Discard:
            for editor in dirty:
                if editor.file_path.exists():
                    editor.reload_from_disk()
                editor.is_dirty = False
            return True
        if reply != QMessageBox.StandardButton.Save:
            return False
        for editor in dirty:
            self.tabs.setCurrentWidget(editor)
            if not self.save_current_file():
                return False
        return True

    def switch_branch(self, branch: str):
        """Ágváltás. A nem commitolt változások kezelése a Beállítások → Git szerint:
        vscode (alap) / ask / autostash – a fogalmakat lásd: ui/git_ops.py."""
        root = self.git.root
        if root is None:
            return
        other = git_ops.worktree_using(root, branch)
        if other is not None:
            QMessageBox.warning(
                self, "Ágváltás nem sikerült",
                f"A(z) <b>{branch}</b> ág már ki van véve egy másik munkamappában "
                f"(git worktree):<br><br><code>{other}</code><br><br>"
                "A git egy ágat egyszerre csak egy helyen enged használni. Ha arra a mappára "
                "már nincs szükség, töröld így, és utána át tudsz váltani:<br><br>"
                f"<code>git worktree remove \"{other}\"</code>",
            )
            return
        if not self._save_all_before_git():
            return
        current = (self.git.info.branch if self.git.info else None) or "HEAD"
        dirty = len(git_ops.changes(root))
        mode = branch_switch_mode()

        if dirty and mode == "autostash":
            ok, out = git_ops.stash_and_switch(root, current, branch)
            note = f"{dirty} változás félretéve a(z) {current} ághoz (git stash)"
        elif dirty and mode == "ask":
            ok, out, note = self._switch_with_choice(root, current, branch, dirty, conflict="")
        else:
            ok, out = git_ops.switch(root, branch)
            note = (f"{dirty} nem commitolt változás átjött a(z) {current} ágról (git switch)"
                    if dirty and ok else "")
            if not ok and dirty:
                # Ütközés: a VSCode itt kérdez (Stash & Checkout / Migrate / Force)
                ok, out, note = self._switch_with_choice(root, current, branch, dirty, conflict=out)

        if not ok:
            if out:
                QMessageBox.warning(
                    self, "Ágváltás nem sikerült",
                    f"Nem sikerült átváltani erre: {branch}\n\n{out}",
                )
            return
        if out:  # sikerült, de van mit jelezni (pl. Migrate utáni ütközés)
            QMessageBox.information(self, "Ágváltás", out)

        note = "; ".join(filter(None, [note, self._restore_stash_for(root, branch, mode)]))
        self._after_branch_change(f"Átváltva: {branch}" + (f" – {note}" if note else ""))

    def _switch_with_choice(
        self, root: Path, current: str, branch: str, dirty: int, conflict: str
    ) -> tuple[bool, str, str]:
        """Kérdés: mi legyen a nem commitolt változásokkal? (siker, üzenet, állapotsor-szöveg).
        Mégse esetén (False, "", "")."""
        if conflict:
            text = (
                f"A(z) <b>{current}</b> ágon {dirty} nem commitolt változás van, és ezek "
                f"ütköznének a(z) <b>{branch}</b> ág fájljaival – ezért a git nem vált át magától."
            )
        else:
            text = (
                f"A(z) <b>{current}</b> ágon {dirty} nem commitolt változás van. "
                f"Mi legyen velük, ha átváltasz erre: <b>{branch}</b>?"
            )
        options = []
        if not conflict:
            options.append((
                "carry", "Viszem magammal (git switch)",
                "A git alapviselkedése: a változások az új ágon folytatódnak.",
            ))
        options += [
            ("stash", "Félretétel és váltás (Stash & Checkout)",
             (f"A változások a félretevő tárolóba (git stash) kerülnek; ha visszajössz "
             f"a(z) {current} ágra, visszakapod őket.")),
            ("migrate", "Változások átvitele (Migrate Changes)",
             "Félreteszi, átvált, és az új ágon visszarakja (git stash → switch → stash pop)."),
            ("force", "Eldobás és váltás (Force Checkout)",
             ("A változások eltűnnek a munkamappából (biztonságból egy „eldobva” stash-be "
             "kerülnek).")),
        ]
        dialog = BranchSwitchDialog(
            self, text, options, default_key="stash" if conflict else "carry", details=conflict
        )
        dialog.exec()
        chosen = dialog.choice

        if chosen == "carry":
            ok, out = git_ops.switch(root, branch)
            if not ok:  # mégis ütközik: kérdezzünk újra, már az ütközés ismeretében
                return self._switch_with_choice(root, current, branch, dirty, conflict=out)
            return True, "", f"{dirty} változás átjött a(z) {current} ágról (git switch)"
        if chosen == "stash":
            ok, out = git_ops.stash_and_switch(root, current, branch)
            return ok, out, f"{dirty} változás félretéve a(z) {current} ághoz (git stash)"
        if chosen == "migrate":
            ok, out = git_ops.migrate_and_switch(root, current, branch)
            return ok, out, f"{dirty} változás átvive (Migrate Changes)"
        if chosen == "force":
            sure = QMessageBox.warning(
                self, "Eldobás és váltás (Force Checkout)",
                f"A(z) {dirty} nem commitolt változás eltűnik a munkamappából.\n\n"
                "Biztonságból a PyStudio egy „eldobva” stash-be teszi őket, így szükség "
                "esetén a terminálból visszahozhatók (git stash list → git stash pop).",
                QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            )
            if sure != QMessageBox.StandardButton.Discard:
                return False, "", ""
            ok, out = git_ops.force_switch(root, current, branch)
            return ok, out, f"{dirty} változás eldobva (Force Checkout, stash-ben megvan)"
        return False, "", ""

    def _restore_stash_for(self, root: Path, branch: str, mode: str) -> str:
        """Ha erre az ágra van PyStudio által félretett munka: autostash módban magától,
        egyébként kérdésre visszakerül (git stash pop). Az állapotsor-szöveget adja vissza."""
        ref = git_ops.find_stash(root, branch)
        if ref is None:
            return ""
        if mode != "autostash":
            reply = QMessageBox.question(
                self, "Félretett változások",
                f"Erre az ágra ({branch}) korábban félretett változások vannak (git stash).\n\n"
                "Visszahozzam őket? (git stash pop)",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return "a félretett változások a stash-ben maradtak"
        ok, out = git_ops.stash_pop(root, ref)
        if not ok:
            QMessageBox.warning(
                self, "Visszahozás ütközéssel",
                f"A félretett változások visszarakása (git stash pop) ütközött:\n\n{out}\n\n"
                "Az ütköző fájlokban <<<<<<< / >>>>>>> jelek vannak; a stash megmaradt.",
            )
            return "a visszahozás ütközött"
        return "félretett változások visszahozva (git stash pop)"

    def delete_branches(self):
        """Ágmenü → Ág törlése…: ablak (ui/branch_delete_dialog.py), utána megerősítés arról,
        mi veszne el; a helyi ágak git branch -D-vel, a GitHubon lévők (ha kérted)
        git push --delete-tel, a háttérben."""
        root = self.git.root
        if root is None:
            return
        current = self.git.info.branch if self.git.info else None
        branches = local_branches(root)
        remote = git_ops.remote_name(root) if remote_mode() == "on" else None
        remote_list = git_ops.remote_branches(root, remote) if remote else []

        dialog = BranchDeleteDialog(self, branches, current, remote, remote_list)
        if not dialog.exec() or not dialog.selected:
            return
        selected = dialog.selected
        remote_targets = [b for b in selected if dialog.delete_remote and b in remote_list]

        # Ami megmarad: a többi helyi ág + a távoli ágak (kivéve a most fentről is törölteket)
        keep = [f"refs/heads/{b}" for b in branches if b not in selected]
        keep += [f"refs/remotes/{remote}/{b}" for b in remote_list if b not in remote_targets]
        lines = []
        for branch in selected:
            lost = git_ops.lost_commits(root, branch, keep)
            if lost is None:
                state = "nem tudom megállapítani, vész-e el commit"
            elif lost:
                state = f"⚠ {lost} commit CSAK ezen az ágon van – a törléssel elvész"
            else:
                state = "minden commitja megvan máshol is"
            extra = []
            if branch in IMPORTANT_BRANCHES:
                extra.append("⚠ az áthozási út (dev → preview → main) része")
            if branch in remote_targets:
                extra.append(f"a GitHubról is törlődik: {remote}/{branch}")
            elif remote and branch in remote_list:
                extra.append(f"a GitHubon megmarad: {remote}/{branch}")
            lines.append(f"• <b>{branch}</b> – {state}" + "".join(f"<br>&nbsp;&nbsp;&nbsp;{e}" for e in extra))

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Ág törlése")
        box.setTextFormat(Qt.TextFormat.RichText)
        text = "Biztosan törlöd?<br><br>" + "<br>".join(lines)
        if remote_targets:
            text += "<br><br>A GitHubról törölt ág nem hozható vissza a programból."
        box.setText(text)
        yes = box.addButton("Igen, törlöm", QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton("Mégse", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.exec()
        if box.clickedButton() is not yes:
            return

        deleted, failed = [], []
        for branch in selected:
            ok, out = git_ops.delete_local_branch(root, branch)
            (deleted if ok else failed).append(branch if ok else f"{branch}: {out}")
        if failed:
            QMessageBox.warning(self, "Ág törlése", "Nem sikerült törölni:\n\n" + "\n".join(failed))
        if deleted:
            self._flash(f"Ág törölve: {', '.join(deleted)}", 6000)
        self.git.refresh()

        if remote_targets:
            def done(ok, out):
                if ok:
                    self._flash(f"A GitHubról is törölve: {', '.join(remote_targets)}", 6000)
                else:
                    self.git_panel._remote_failed("Törlés a GitHubról nem sikerült", out)

            self.git_panel._run_remote(
                ["push", remote, "--delete", *remote_targets],
                f"törlés ({', '.join(remote_targets)})…", done,
            )

    def create_branch(self, choose_base: bool = False):
        """Új helyi ág – a jelenlegi ágból, vagy (choose_base) egy választott ágból.
        Mindkét esetben az előzményekkel együtt ágazik le, és rögtön át is vált rá."""
        root = self.git.root
        if root is None:
            return
        current = self.git.info.branch if self.git.info else None
        base = None
        if choose_base:
            dialog = NewBranchDialog(self, local_branches(root), current)
            if not dialog.exec():
                return
            name, base = dialog.name, dialog.base
        else:
            name, ok = QInputDialog.getText(
                self,
                "Új helyi ág",
                f"Az új ág neve (pl. feature/uj-funkcio):\n"
                f"A(z) {current or 'jelenlegi'} ágból jön létre, az előzményeivel együtt, "
                "és rögtön át is vált rá.",
            )
            if not ok:
                return
        name = name.strip()
        if not name:
            return
        if not is_valid_branch_name(root, name):
            QMessageBox.warning(self, "Érvénytelen név", f"Ez nem lehet ág neve: {name!r}")
            return
        if name in local_branches(root):
            QMessageBox.warning(self, "Már létezik", f"Már van ilyen nevű ág: {name}")
            return
        if not self._save_all_before_git():
            return
        ok, output = run_git(root, "switch", "-c", name, *([base] if base else []))
        if not ok:
            QMessageBox.warning(
                self, "Nem sikerült",
                output + ("\n\nTipp: a nem commitolt változások ütköznek a kiinduló ággal – "
                          "commitold vagy tedd félre (Pillanatkép) őket." if base else ""),
            )
            return
        source = f" (innen: {base})" if base else ""
        self._after_branch_change(f"Új ág létrehozva és kiválasztva: {name}{source}")

    def git_init(self):
        if self.project_root is None:
            return
        ok, output = run_git(self.project_root, "init")
        if not ok:
            QMessageBox.warning(self, "git init nem sikerült", output)
            return
        self.git.set_path(self.project_root)
        self._flash("Git repó létrehozva")

    def _after_git_panel_change(self, message: str):
        """Commit / visszaállítás után: a fájlok tartalma változhatott."""
        self._after_branch_change(message)

    def launch_build_backup(self):
        """A Build and Backup külön program – csak elindítjuk (telepítve vagy forrásból)."""
        exe = shutil.which("build-gui")
        # Forrásból: a PyStudio melletti Build-GUI mappa (akármi a szülőmappa neve),
        # vagy a ~/Projects/Build-GUI
        candidates = [
            Path(__file__).resolve().parents[2] / "Build-GUI" / "main.py",
            Path.home() / "Projects" / "Build-GUI" / "main.py",
        ]
        source = next((c for c in candidates if c.is_file()), None)
        if exe:
            ok = QProcess.startDetached(exe, [])
        elif source is not None:
            ok = QProcess.startDetached("python3", [str(source)], str(source.parent))
        else:
            ok = False
        ok = ok[0] if isinstance(ok, tuple) else ok
        if not ok:
            places = ", ".join(str(c) for c in dict.fromkeys(candidates))
            QMessageBox.warning(
                self, "Build and Backup",
                "Nem találom a Build and Backup programot (build-gui).\n"
                f"Keresett helyek: build-gui parancs, {places}",
            )

    def _after_branch_change(self, message: str):
        """Ágváltás után a nyitott fájlok a lemezről újratöltődnek. Ami ezen az ágon nem
        létezik, az – a VSCode-hoz hasonlóan – nyitva marad, áthúzott piros füllel;
        mentéssel újra létrehozható, visszaváltáskor pedig magától visszaáll."""
        reloaded, missing = 0, []
        for i in reversed(range(self.tabs.count())):
            editor = self.tabs.widget(i)
            if not isinstance(editor, CodeEditor):
                continue
            if not editor.file_path.exists():
                missing.append(editor.file_path.name)
            elif editor.reload_from_disk():
                reloaded += 1
            self._update_tab_title(editor)
        extra = []
        if reloaded:
            extra.append(f"{reloaded} fájl újratöltve")
        if missing:
            extra.append(f"ezen az ágon nincs (áthúzva): {', '.join(missing)}")
        self._flash(message + (" – " + "; ".join(extra) if extra else ""), 8000)
        self.git.refresh()

    def changeEvent(self, event):
        # Ha visszatérsz az ablakba (pl. külső terminálból), frissül a git állapot
        if event.type() == QEvent.Type.ActivationChange:
            self.git.set_active(self.isActiveWindow())
            if not self.isActiveWindow():
                self._autosave_all("focus")
        super().changeEvent(event)

    # --------------------------------------------------------- Futtatás

    def _current_runnable_editor(self) -> CodeEditor | None:
        editor = self.tabs.currentWidget()
        message = None
        if not isinstance(editor, CodeEditor):
            message = "Nincs megnyitott fájl a futtatáshoz"
        elif editor.file_path.suffix not in RUNNABLE_SUFFIXES:
            message = "Csak .py és .sh fájl futtatható"
        elif editor.is_dirty and not self.save_current_file():
            message = "A mentés nem sikerült, a futtatás elmarad"
        if message:
            self._flash(message, 5000)
            return None
        return editor

    def _runner_for(self, editor: CodeEditor) -> str:
        """Mivel fut a fájl: .sh → bash, .py → a kiválasztott Python."""
        if editor.file_path.suffix == ".sh":
            return "bash"
        return str(self.current_python())

    def _work_dir_for(self, editor: CodeEditor) -> Path:
        if self.project_root and is_within(editor.file_path, self.project_root):
            return self.project_root
        return editor.file_path.parent

    def run_current(self):
        """F5: a Beállításokban választott helyen futtat."""
        if run_mode() == "external":
            self.run_in_terminal()
        else:
            self.run_in_panel_terminal()

    def _terminal_env(self) -> dict[str, str | None]:
        """A venv "aktiválása" környezeti változókkal (mint a source activate)."""
        venv = venv_dir_of(self.current_python())
        if venv is None:
            return {}
        bin_dir = venv / ("Scripts" if os.name == "nt" else "bin")
        return {
            "VIRTUAL_ENV": str(venv),
            "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
            "PYTHONHOME": None,
        }

    def _ensure_terminal(self):
        if not self.terminal.running:
            env = self._terminal_env()
            self.terminal.set_start_env(env)
            self.terminal.start(self.project_root or Path.home(), env)
        self._update_stop_action()

    def _restart_terminal_if_running(self):
        if self.terminal.running:
            self.terminal.stop()
            self._ensure_terminal()

    def show_terminal_panel(self):
        if not self.view_panel_action.isChecked():
            self.view_panel_action.setChecked(True)  # elrejtett alsó panel előhozása
        self.bottom_tabs.setCurrentWidget(self.terminal)
        self._ensure_terminal()
        self.terminal.setFocus()

    def _on_bottom_tab_changed(self, _index: int):
        if self.bottom_tabs.currentWidget() is self.terminal and self.isVisible():
            self._ensure_terminal()

    def run_in_panel_terminal(self):
        editor = self._current_runnable_editor()
        if editor is None:
            return
        self.show_terminal_panel()
        work_dir = self._work_dir_for(editor)
        python = self._runner_for(editor)
        # Fejléc (mi fut, hol) és a végén a kilépési kód – egy grafikus program (pl. PySide)
        # semmit nem ír a terminálba, így legalább látszik, hogy fut, és mikor fejeződött be
        header = f"▶ {Path(python).name} {editor.file_path.name}   ({work_dir})"
        command = (
            f"clear; cd {shlex.quote(str(work_dir))} && "
            f"{{ printf '\\033[90m%s\\033[0m\\n\\n' {shlex.quote(header)}; "
            f"{shlex.quote(python)} {shlex.quote(str(editor.file_path))}; "
            "printf '\\n\\033[90m[Kilépési kód: %s]\\033[0m\\n' \"$?\"; }"
        )
        self.terminal.run_command(command)

    def run_in_terminal(self):
        editor = self._current_runnable_editor()
        if editor is None:
            return
        # A paramétereket $1/$2-ként adjuk át, így nem kell idézőjelezni az útvonalakat
        script = (
            'echo "▶ $1 $2"; echo; "$1" "$2"; code=$?; echo; '
            'read -r -p "[Kilépési kód: $code] Enter a bezáráshoz…" _'
        )
        command = ["bash", "-c", script, "bash", self._runner_for(editor), str(editor.file_path)]
        if not launch_in_terminal(command, self._work_dir_for(editor), external_terminal()):
            self._flash("Nem sikerült külső terminált indítani", 5000)

    def open_terminal(self):
        work_dir = self.project_root or Path.home()
        venv = venv_dir_of(self.current_python())
        command = None
        if venv is not None and (venv / "bin" / "activate").exists():
            command = [
                "bash",
                "-c",
                'source "$1"; exec "${SHELL:-bash}" -i',
                "bash",
                str(venv / "bin" / "activate"),
            ]
        if not launch_in_terminal(command, work_dir, external_terminal()):
            self._flash("Nem sikerült külső terminált indítani", 5000)

    def stop_running_script(self):
        if self.terminal.running:
            self.terminal.interrupt()  # Ctrl+C a terminálban futó programnak

    def _update_stop_action(self):
        self.stop_action.setEnabled(self.terminal.running)

    def build_package(self):
        """Futtatás → Csomag készítése a projektből (formátumválasztó + varázsló)."""
        if self.project_root is None:
            self._flash("Előbb nyiss meg egy projektmappát (Ctrl+O)")
            return
        if any(
            isinstance(self.tabs.widget(i), CodeEditor) and self.tabs.widget(i).is_dirty
            for i in range(self.tabs.count())
        ) and not self._save_all_before_git():
            return
        from ui.packager.wizard import run_package_wizard  # lusta import: ritkán kell

        run_package_wizard(self.project_root, self)

    def open_settings(self):
        SettingsDialog(
            self,
            on_appearance_changed=self._apply_appearance_everywhere,
            on_reset_layout=self._reset_layout_everywhere,
        ).exec()
        # A Git beállítások (pl. GitHub használata) a Git panelen azonnal látszódjanak
        for window in _windows:
            window.git_panel.mark_stale(window.git.info.branch if window.git.info else None)
            window.tag_panel.refresh_later()

    @staticmethod
    def _apply_appearance_everywhere():
        """Téma és eszköztár azonnal, minden nyitott ablakban."""
        apply_theme(QApplication.instance())
        for window in _windows:
            window.apply_toolbar_style()

    @staticmethod
    def _reset_layout_everywhere():
        settings = _settings()
        for key in ("layout/main_splitter", "layout/right_splitter"):
            settings.remove(key)
        for window in _windows:
            sizes = list(window.DEFAULT_MAIN_SIZES)
            sizes[1] = max(300, sum(window.main_splitter.sizes()) - sizes[0])
            window.main_splitter.setSizes(sizes)
            window.right_splitter.setSizes(list(window.DEFAULT_RIGHT_SIZES))
            window._fit_claude_panel()
        if _windows:
            _windows[0]._flash("Panelméretek visszaállítva")

    def showEvent(self, event):
        super().showEvent(event)
        if self.bottom_tabs.currentWidget() is self.terminal:
            self._ensure_terminal()

    # ------------------------------------------------------------ Munkamenet

    _quitting = False
    _quit_states: ClassVar[list[dict]] = []

    def session_state(self) -> dict:
        """Ennek az ablaknak a visszaállítható állapota (ui/session.py)."""
        files, cursors = [], {}
        for i in range(self.tabs.count()):
            editor = self.tabs.widget(i)
            if isinstance(editor, CodeEditor) and editor.file_path.exists():
                path = str(editor.file_path)
                files.append(path)
                cursor = editor.textCursor()
                cursors[path] = [cursor.blockNumber(), cursor.positionInBlock()]
        current = self.tabs.currentWidget()
        return {
            "project": str(self.project_root) if self.project_root else None,
            "files": files,
            "current": files.index(str(current.file_path)) if isinstance(current, CodeEditor)
            and str(current.file_path) in files else 0,
            "cursors": cursors,
        }

    def restore_state(self, state: dict, with_files: bool) -> bool:
        """Állapot visszatöltése; False, ha nincs mit (a projekt és a fájlok eltűntek)."""
        project = Path(state["project"]) if state.get("project") else None
        if project is not None and not project.is_dir():
            project = None
        files = [Path(f) for f in state.get("files", []) if Path(f).is_file()] if with_files else []
        if project is None and not files:
            return False
        if project is not None:
            self.set_project(project)
        for path in files:
            self.open_file(path)
            editor = self.tabs.currentWidget()
            line, column = state.get("cursors", {}).get(str(path), [0, 0])
            if isinstance(editor, CodeEditor):
                block = editor.document().findBlockByNumber(min(line, editor.blockCount() - 1))
                cursor = QTextCursor(block)
                cursor.movePosition(QTextCursor.MoveOperation.Right, n=min(column, block.length() - 1))
                editor.setTextCursor(cursor)
                QTimer.singleShot(0, editor.centerCursor)
        if files:
            self.tabs.setCurrentIndex(min(int(state.get("current", 0)), self.tabs.count() - 1))
        return True

    @staticmethod
    def restore_session(first: "MiniIDE") -> None:
        """Induláskor (Beállítások → Általános → Indításkor szerint)."""
        mode = session.startup_mode()
        if mode == "none":
            return
        window: MiniIDE | None = first
        for state in session.load_session():
            target = window or MiniIDE()
            if target.restore_state(state, with_files=mode == "all"):
                if target is not first:
                    target.show()
                window = None
            elif target is not first:
                target.close()

    @staticmethod
    def quit_all(states: list[dict] | None = None) -> None:
        """Fájl → Kilépés: minden ablak bezárása; mindegyik visszajön induláskor.
        states: kilépéskori feltöltés után (az addigra bezárt ablakok állapota is megmarad)."""
        states = states if states is not None else [window.session_state() for window in _windows]
        MiniIDE._quit_states = states
        MiniIDE._quitting = True
        try:
            # Másolaton megyünk végig: a bezárt ablak kikerül a _windows listából
            for window in _windows.copy():
                if not window.close():
                    return  # Mégse egy nem mentett fülnél: a többi ablak marad
            session.save_session(states)
        finally:
            MiniIDE._quitting = False

    @staticmethod
    def emergency_quit() -> None:
        """Leállítási jelre (SIGTERM…): kérdezés nélkül, de semmi sem vész el – a nem
        mentett szöveg vészmentésbe kerül (induláskor visszaállítható), a munkamenet
        elmentődik, majd a program kilép."""
        try:
            session.save_session([window.session_state() for window in _windows])
            for window in _windows:
                window._write_backups()
                window.claude_panel.shutdown()
                window.explain_panel.shutdown()
                window.terminal.stop()
        finally:
            QApplication.quit()

    def _fill_recent_menu(self):
        self.recent_menu.clear()
        projects = session.recent_projects()
        for root in projects:
            action = self.recent_menu.addAction(f"{root.name}    —    {root}")
            action.triggered.connect(lambda _c=False, r=root: self.open_project_folder(r))
        if not projects:
            self.recent_menu.addAction("(még nincs)").setEnabled(False)
            return
        self.recent_menu.addSeparator()
        self.recent_menu.addAction("Lista törlése").triggered.connect(session.clear_recent_projects)

    # ------------------------------------- Helyi előzmények, automatikus mentés

    def show_local_history(self, editor: CodeEditor | None = None):
        editor = editor or self.tabs.currentWidget()
        if not isinstance(editor, CodeEditor):
            self._flash("Nincs megnyitott fájl", 3000)
            return
        dialog = LocalHistoryDialog(self, editor)
        if dialog.exec() and dialog.restored:
            self._flash(f"Visszaállítva egy korábbi változatra: {editor.file_path.name} – "
                        "mentéssel lesz végleges (Ctrl+Z: visszavonás)", 8000)

    def explain_symbol(self, editor: CodeEditor, line: int):
        """ⓘ a def / class sor végén: Claude részletes magyarázata jobb oldalt."""
        symbol = explain.symbol_at_line(editor.toPlainText(), line)
        if symbol is None:
            self._flash("Ebben a sorban nem találok def / class definíciót", 4000)
            return
        name, source = symbol
        if not self.explain_panel.isVisible():
            self.explain_panel.show()
            self._share_side_panels()
        inside = self.project_root is not None and is_within(editor.file_path, self.project_root)
        label = self._relative(editor.file_path) if self.project_root else editor.file_path.name
        qualname = explain.qualified_name(editor.toPlainText(), line)
        rel_path = editor.file_path.relative_to(self.project_root).as_posix() if inside else None
        self.explain_panel.explain(
            name, source, editor.toPlainText(), str(label), self.project_root,
            qualname=qualname, rel_path=rel_path,
        )

    # ------------------------------------------------------------ ✨ AI (ui/ai.py)

    def _show_ai_panel(self):
        if not self.explain_panel.isVisible():
            self.explain_panel.show()
            self._share_side_panels()

    def explain_problem(self, path: Path, diag: dict):
        """✨ Mit jelent? – a Ruff- / Python-hiba magyarázata a környező kód alapján."""
        path = Path(path)
        idx = self._tab_index_of(path.resolve())
        editor = self.tabs.widget(idx) if idx != -1 else None
        if isinstance(editor, CodeEditor):
            text = editor.toPlainText()
        else:
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                self._flash("A fájl nem olvasható")
                return
        label = path.relative_to(self.project_root).as_posix() if (
            self.project_root and is_within(path, self.project_root)) else path.name
        code = diag.get("code") or ""
        rule = ai.ruff_rule_text(code) if diag.get("source", "ruff") == "ruff" else ""
        prompt = ai.error_prompt(diag, label, text, rule)
        self._show_ai_panel()
        title = f"✨ Mit jelent? – {code + ': ' if code else ''}{diag['message']}"
        self.explain_panel.run_ai(title[:140], prompt, "error",
                                  question=f"{label}, {diag['location']['row']}. sor")

    def run_ai_review(self, title: str, prompt: str, question: str = ""):
        self._show_ai_panel()
        self.explain_panel.run_ai(title, prompt, None, question=question)

    def _current_rel_file(self) -> str | None:
        editor = self.tabs.currentWidget()
        if isinstance(editor, CodeEditor) and self.project_root and is_within(editor.file_path, self.project_root):
            return editor.file_path.relative_to(self.project_root).as_posix()
        return None

    def _goto_from_ai(self, rel_path: str, line: int):
        """A ✨ válaszban kattintott `fájl:sor` hivatkozás megnyitása."""
        candidates = []
        if self.project_root:
            candidates.append(self.project_root / rel_path)
            candidates += sorted(self.project_root.rglob(Path(rel_path).name))[:5]
        target = next((c for c in candidates if c.is_file() and str(c).endswith(rel_path)), None)
        target = target or next((c for c in candidates if c.is_file()), None)
        if target is None:
            self._flash(f"Nem találom: {rel_path}")
            return
        self.open_file(target)
        editor = self.tabs.currentWidget()
        if isinstance(editor, CodeEditor):
            editor.goto(line, 1)

    def _tab_context_menu(self, pos):
        index = self.tabs.tabBar().tabAt(pos)
        editor = self.tabs.widget(index)
        if not isinstance(editor, CodeEditor):
            return
        menu = QMenu(self)
        menu.addAction("Helyi előzmények…").triggered.connect(lambda: self.show_local_history(editor))
        menu.addSeparator()
        menu.addAction("Bezárás").triggered.connect(lambda: self._close_tab(self.tabs.indexOf(editor)))
        menu.exec(self.tabs.tabBar().mapToGlobal(pos))

    def _on_editor_text_changed(self):
        self._backup_timer.start()
        if local_history.autosave_mode() == "delay":
            self._autosave_timer.start(local_history.autosave_delay() * 1000)

    def _on_tab_switched(self, _index: int):
        previous, self._previous_editor = self._previous_editor, self.tabs.currentWidget()
        if (local_history.autosave_mode() == "focus" and isinstance(previous, CodeEditor)
                and self.tabs.indexOf(previous) != -1):
            self._autosave(previous)

    def _autosave_all(self, mode: str):
        if local_history.autosave_mode() != mode:
            return
        for i in range(self.tabs.count()):
            editor = self.tabs.widget(i)
            if isinstance(editor, CodeEditor):
                self._autosave(editor)

    def _autosave(self, editor: CodeEditor):
        # Törölt / ezen az ágon nem létező fájlt nem hoz létre magától
        if editor.is_dirty and not editor.file_missing and editor.file_path.exists():
            self.save_editor(editor, "automatikus mentés")

    def _write_backups(self):
        """Vészmentés: a nem mentett szöveg a lemezre (összeomlás után visszahozható)."""
        for i in range(self.tabs.count()):
            editor = self.tabs.widget(i)
            if isinstance(editor, CodeEditor):
                if editor.is_dirty:
                    local_history.write_backup(editor.file_path, editor.toPlainText())
                else:
                    local_history.remove_backup(editor.file_path)

    @staticmethod
    def offer_recovery(window: "MiniIDE") -> None:
        """Induláskor: az előző futás összeomlás miatt elveszett, nem mentett szövegei."""
        found = local_history.backups()
        if not found:
            return
        names = "\n".join(
            f"  • {b.path}   ({local_history.describe_time(b.time)})" for b in found
        )
        box = QMessageBox(window)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Nem mentett változások visszaállítása")
        box.setText("A PyStudio legutóbb nem szabályosan állt le (összeomlás vagy kilövés). "
                    f"Ezeknek a fájloknak a nem mentett szövege megmaradt:\n\n{names}")
        box.setInformativeText(
            "Visszaállítás: a fájlok megnyílnak a megmaradt szöveggel (* jelzi, hogy még nincs "
            "mentve) – nézd át, és mentsd. Elvetés: a megmaradt szöveg törlődik, a fájlok a "
            "lemezen lévő állapotukban maradnak."
        )
        restore = box.addButton("Visszaállítás", QMessageBox.ButtonRole.AcceptRole)
        discard = box.addButton("Elvetés", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Később", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(restore)
        box.exec()
        if box.clickedButton() is discard:
            for backup in found:
                backup.file.unlink(missing_ok=True)
            return
        if box.clickedButton() is not restore:
            return
        for backup in found:
            if not backup.path.parent.is_dir():
                continue
            if not backup.path.exists():
                backup.path.write_text("", encoding="utf-8")  # törölt fájl: üresen jön létre
            owner = window.open_path(backup.path)
            editor = owner.tabs.currentWidget()
            if isinstance(editor, CodeEditor) and editor.file_path == backup.path.resolve():
                local_history.record(backup.path, editor.toPlainText(), "összeomlás előtti lemezállapot")
                editor.replace_text(backup.text)
                editor.is_dirty = True

    _uploading_on_exit = False

    def _confirm_close(self) -> bool:
        """Kilépés előtti kérdések (ui/exit_dialogs.py). True = az ablak most bezárható;
        False = marad (Mégse, mentési hiba, vagy feltölt a háttérben, és utána maga zár be)."""
        dirty = [w for w in map(self.tabs.widget, range(self.tabs.count()))
                 if isinstance(w, CodeEditor) and w.is_dirty]
        if not dirty:
            return True
        dialog = UnsavedOnExitDialog(self, [self._relative(e.file_path) for e in dirty])
        dialog.exec()
        if dialog.choice == CANCEL:
            return False
        if dialog.choice == DISCARD:
            return True
        for editor in dirty:
            self.tabs.setCurrentWidget(editor)
            if not self.save_editor(editor):
                return False
        return not self._upload_on_exit([e.file_path for e in dirty])

    def _upload_on_exit(self, saved: list[Path]) -> bool:
        """Mentés után: commit + feltöltés (git push), ha kéri. True = a feltöltés elindult,
        a végén az ablak magától bezárul (Fájl → Kilépésnél a többi is)."""
        panel = self.git_panel
        root, branch = panel.root, panel.branch
        if root is None or not branch or git_ops.operation(root) or panel._remote_job is not None:
            return False
        remote = git_ops.remote_name(root)
        if remote is None:
            return False
        root = Path(root).resolve()
        changed = [c.path for c in git_ops.changes(root)]
        paths = [p.relative_to(root).as_posix() for p in saved if is_within(p, root)]
        paths = [p for p in paths if p in changed]
        if not paths:
            return False
        dialog = UploadOnExitDialog(self, branch, git_ops.remote_url(root, remote) or remote,
                                    paths, len(changed) - len(paths))
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        ok, out = git_ops.commit(root, dialog.title(), paths)
        if not ok:
            QMessageBox.warning(self, "A commit nem sikerült",
                                f"{out}\n\nA fájlok mentve vannak; feltöltés nélkül lépek ki.")
            return False
        quitting = MiniIDE._quitting
        states = list(MiniIDE._quit_states)

        def finish():
            self._uploading_on_exit = False
            if quitting:
                MiniIDE.quit_all(states)
            else:
                self.close()

        def done(pushed: bool, output: str):
            if pushed:
                finish()
                return
            panel._remote_failed("A feltöltés nem sikerült", output)
            reply = QMessageBox.question(
                self, "Kilépés feltöltés nélkül?",
                "A commit itt megvan, csak a feltöltés maradt el – később a Git panel "
                "Szinkronizálás / Feltöltés gombjával felteheted.\n\nKilépsz most?",
            )
            self._uploading_on_exit = False
            if reply == QMessageBox.StandardButton.Yes:
                finish()

        args = ["push"] + ([] if git_ops.has_upstream(root, branch) else ["-u"]) + [remote, branch]
        self._uploading_on_exit = True
        panel._run_remote(args, f"feltöltés ({branch}), utána kilépés…", done)
        self._flash(f"Commit kész, feltöltés a GitHubra ({branch}) – utána kilép")
        return True

    def closeEvent(self, event):
        if self._uploading_on_exit:
            # A git push még fut: bezáráskor megszakadna – a végén magától kilép
            self._flash("Feltöltés folyamatban – a végén magától kilép")
            event.ignore()
            return
        # Bezárás előtt a nem mentett fülekre rákérdezünk (mentés esetén a feltöltésre is)
        if not self._confirm_close():
            event.ignore()
            return
        # Az utolsó ablak bezárásakor ennek az állapota jön vissza induláskor
        # (Fájl → Kilépésnél a quit_all már mindegyik ablakét elmentette)
        if not MiniIDE._quitting and _windows == [self]:
            session.save_session([self.session_state()])
        self._backup_timer.stop()
        self._autosave_timer.stop()
        self.explain_panel.shutdown()
        self.claude_panel.shutdown()
        if self._claude_window is not None:
            self._claude_window.shutdown()
        for i in range(self.tabs.count()):
            editor = self.tabs.widget(i)
            if isinstance(editor, CodeEditor):
                local_history.remove_backup(editor.file_path)
                editor.shutdown()
        self._venv_watch.stop()
        self.git.stop()
        self.terminal.stop()
        self._save_layout()
        if self in _windows:
            _windows.remove(self)
        event.accept()
