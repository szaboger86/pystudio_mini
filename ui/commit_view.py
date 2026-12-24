# ui/commit_view.py
# -----------------

"""
Változások megtekintése – commit (Git panel → Commitok → Megtekintés) vagy egy nem
commitolt fájl (Változások → dupla klikk).

    ┌ [ Összesítés ] [ Összehasonlítás ] ──────────────────────────────────────┐
    │ M  apps/version_info.py  +3 −0 │ Előtte (73ee0ef)    │ Utána (26758af)   │
    │ A  docs/uj.md            +12   │  10  x = 1          │  10  x = 1        │
    │                                │  11  y = 2          │  11  y = 3        │  ← piros / zöld
    │                                │                     │  12  z = 4        │  ← új sor
    └──────────────────────────────────────────────────────────────────────────┘

Összefésülő (merge) commitnál a bal oldal az első szülő = a célág előző állapota,
így az látszik, mi jött át ténylegesen (a sima `git show` ilyenkor üres).
"""

from __future__ import annotations

import difflib
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QSyntaxHighlighter,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ui import git_ops
from ui.git_ops import FileChange
from ui.legend_dialog import show_legend
from ui.settings import diff_layout, git_tab_width
from ui.shell_highlighter import ShellHighlighter, is_shell
from ui.theme import color

STATUS_NAMES = {
    "A": "új fájl",
    "M": "módosult",
    "D": "törölve",
    "R": "átnevezve",
    "C": "másolva",
}
STATUS_COLORS = {"A": "ansi-green", "D": "diag-error", "R": "menu-header", "C": "menu-header"}


def _mono_font() -> QFont:
    font = QFont("Monospace", 10)
    font.setStyleHint(QFont.StyleHint.Monospace)
    return font


def _blend(top: str, alpha: float) -> QColor:
    """Áttetsző színréteg a szerkesztő hátterén (világos és sötét témában is olvasható)."""
    base, over = color("editor-background"), color(top)
    mix = lambda a, b: round(a * (1 - alpha) + b * alpha)
    return QColor(mix(base.red(), over.red()), mix(base.green(), over.green()), mix(base.blue(), over.blue()))


class DiffHighlighter(QSyntaxHighlighter):
    """Egyszerű diff-színezés: + zöld, - piros, @@ kék, fejléc félkövér."""

    def highlightBlock(self, text: str):
        fmt = QTextCharFormat()
        if text.startswith(("+++", "---", "diff ", "index ", "commit ")):
            fmt.setFontWeight(QFont.Weight.Bold)
        elif text.startswith("+"):
            fmt.setForeground(color("ansi-green"))
        elif text.startswith("-"):
            fmt.setForeground(color("diag-error"))
        elif text.startswith("@@"):
            fmt.setForeground(color("menu-header"))
        else:
            return
        self.setFormat(0, len(text), fmt)


def align(old: list[str], new: list[str]) -> list[tuple[int | None, str, int | None, str, str]]:
    """Egymás mellé igazított sorok: (bal sorszám, bal szöveg, jobb sorszám, jobb szöveg, fajta).
    fajta: equal | delete | insert | replace – a hiányzó oldal sorszáma None (üres kitöltősor)."""
    rows = []
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            rows += [(i1 + k + 1, old[i1 + k], j1 + k + 1, new[j1 + k], "equal") for k in range(i2 - i1)]
            continue
        for k in range(max(i2 - i1, j2 - j1)):
            left = (i1 + k + 1, old[i1 + k]) if i1 + k < i2 else (None, "")
            right = (j1 + k + 1, new[j1 + k]) if j1 + k < j2 else (None, "")
            rows.append((*left, *right, tag))
    return rows


class SideBySide(QWidget):
    """Két, együtt görgő, csak olvasható szövegmező: előtte | utána."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._change_rows: list[int] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        top = QHBoxLayout()
        self.info = QLabel()
        self.info.setObjectName("settingsDescriptionLabel")
        top.addWidget(self.info, 1)
        self.prev_button = QPushButton("▲ Előző változás")
        self.next_button = QPushButton("▼ Következő változás")
        for button, step in ((self.prev_button, -1), (self.next_button, 1)):
            button.setAutoDefault(False)
            button.clicked.connect(lambda _c=False, s=step: self._jump(s))
            top.addWidget(button)
        layout.addLayout(top)

        # Beállítások → Megjelenés → Git nézet: egymás mellett (alap) vagy egymás alatt;
        # a két rész közti elválasztó húzható
        stacked = diff_layout() == "stacked"
        panes = QSplitter(Qt.Orientation.Vertical if stacked else Qt.Orientation.Horizontal)
        panes.setChildrenCollapsible(False)
        self.left_label, self.right_label = QLabel(), QLabel()
        self.left, self.right = QPlainTextEdit(), QPlainTextEdit()
        for label, view in ((self.left_label, self.left), (self.right_label, self.right)):
            holder = QWidget()
            column = QVBoxLayout(holder)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(2)
            label.setStyleSheet("font-weight: bold;")
            column.addWidget(label)
            view.setReadOnly(True)
            view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            view.setFont(_mono_font())
            view.setStyleSheet(
                f"QPlainTextEdit {{ background: {color('editor-background').name()}; "
                f"color: {color('editor-foreground').name()}; }}"
            )
            column.addWidget(view)
            panes.addWidget(holder)
        # Shell-szkriptek színezése (a set_texts kapcsolja be, a fájl neve / shebangje alapján)
        self._highlighters = [ShellHighlighter(view.document()) for view in (self.left, self.right)]
        panes.setSizes([1, 1])
        layout.addWidget(panes, 1)

        # Együtt görgetés (függőlegesen és vízszintesen is)
        for a, b in ((self.left, self.right), (self.right, self.left)):
            a.verticalScrollBar().valueChanged.connect(b.verticalScrollBar().setValue)
            a.horizontalScrollBar().valueChanged.connect(b.horizontalScrollBar().setValue)

    def show_message(self, text: str) -> None:
        for highlighter in self._highlighters:
            highlighter.enabled = False
        self.left.setPlainText(text)
        self.right.setPlainText(text)
        self.info.setText("")
        self._change_rows = []
        self._update_buttons()

    def set_texts(
        self, old: str | None, new: str | None, old_label: str, new_label: str, path: str | Path = ""
    ) -> tuple[int, int]:
        """Összehasonlítás kirajzolása; visszaadja: (hozzáadott, törölt) sorok száma.
        path: a fájl neve – ebből derül ki, kell-e színezés."""
        self.left_label.setText(old_label)
        self.right_label.setText(new_label)
        if (old and "\0" in old) or (new and "\0" in new):
            self.show_message("Bináris fájl – szövegként nem hasonlítható össze.")
            return 0, 0
        old_lines = old.splitlines() if old is not None else []
        new_lines = new.splitlines() if new is not None else []
        rows = align(old_lines, new_lines)
        width = len(str(max(len(old_lines), len(new_lines), 1)))

        def line(number: int | None, text: str) -> str:
            return f"{number:>{width}}  {text}" if number is not None else ""

        for highlighter, text in zip(self._highlighters, (old, new)):
            highlighter.enabled = is_shell(path, text or "")
            highlighter.gutter = width + 2  # a line() sorszáma és a két szóköz
        self.left.setPlainText("\n".join(line(r[0], r[1]) for r in rows))
        self.right.setPlainText("\n".join(line(r[2], r[3]) for r in rows))

        removed_bg, added_bg = _blend("diag-error", 0.22), _blend("ansi-green", 0.22)
        # A másik oldalon nem létező sorok helye: ferdén csíkozott (mint a VSCode-ban)
        stripe = QColor(color("gutter-foreground"))
        stripe.setAlpha(70)
        pad_bg = QBrush(stripe, Qt.BrushStyle.BDiagPattern)
        self._change_rows = []
        added = removed = 0
        previous = "equal"
        for index, (lno, _lt, rno, _rt, kind) in enumerate(rows):
            if kind != "equal":
                if previous == "equal":
                    self._change_rows.append(index)
                removed += lno is not None
                added += rno is not None
                self._paint(self.left, index, removed_bg if lno is not None else pad_bg)
                self._paint(self.right, index, added_bg if rno is not None else pad_bg)
            previous = kind

        if old is None:
            self.info.setText(f"Új fájl – {added} sor")
        elif new is None:
            self.info.setText(f"Törölt fájl – {removed} sor")
        elif not self._change_rows:
            self.info.setText("A tartalom nem változott (pl. csak átnevezés vagy jogosultság).")
        else:
            self.info.setText(
                f"{len(self._change_rows)} változási hely: +{added} új / −{removed} törölt sor "
                "(piros: kikerült, zöld: bekerült)"
            )
        self._current = -1
        self._update_buttons()
        if self._change_rows:
            self._jump(1)
        return added, removed

    @staticmethod
    def _paint(view: QPlainTextEdit, row: int, background: QColor | QBrush) -> None:
        block = view.document().findBlockByNumber(row)
        cursor = QTextCursor(block)
        fmt = QTextBlockFormat()
        fmt.setBackground(background)
        cursor.setBlockFormat(fmt)

    def _jump(self, step: int) -> None:
        if not self._change_rows:
            return
        self._current = max(0, min(len(self._change_rows) - 1, self._current + step))
        row = self._change_rows[self._current]
        # A változás előtt pár sor környezet is látszódjon
        self.left.verticalScrollBar().setValue(max(0, row - 3))
        self._update_buttons()

    def _update_buttons(self) -> None:
        current = getattr(self, "_current", -1)
        self.prev_button.setEnabled(current > 0)
        self.next_button.setEnabled(current < len(self._change_rows) - 1)


def fit_to_window(dialog: QWidget, parent: QWidget | None) -> None:
    """Induláskor a főablak ~90%-a: kényelmesen elfér a két oldal egymás mellett."""
    window = parent.window() if parent is not None else None
    if window is not None:
        size = window.size()
        dialog.resize(max(900, int(size.width() * 0.9)), max(600, int(size.height() * 0.9)))
    else:
        dialog.resize(1200, 760)


def commit_content(root: Path, sha: str) -> dict:
    """Egy commit megjelenítéséhez kellő adatok (ChangesView.set_content / ChangesDialog).
    Merge commitnál a bal oldal az első szülő – így az látszik, mi jött át."""
    parent = git_ops.commit_parent(root, sha)
    note = ""
    if git_ops.is_merge_commit(root, sha):
        note = (
            f"<b>Összefésülő (merge) commit.</b> A bal oldal a célág áthozás előtti állapota "
            f"(első szülő, {parent[:7]}), a jobb az áthozás utáni – így az látszik, mi jött át."
        )
    return {
        "summary": git_ops.commit_summary(root, sha),
        "files": git_ops.changed_files(root, parent, sha),
        "load": lambda f: (git_ops.file_at(root, parent, f.old_path), git_ops.file_at(root, sha, f.path)),
        "old_label": f"Előtte ({parent[:7]})" if parent else "Előtte (üres – ez az első commit)",
        "new_label": f"Utána ({sha[:7]})",
        "note": note,
    }


class ChangesView(QWidget):
    """Összesítés + Összehasonlítás fül, újratölthető tartalommal (set_content).
    load(fájl) → (régi tartalom, új tartalom); None = az adott oldalon nincs ilyen fájl.
    Használja: ChangesDialog (egy commit / egy fájl) és BranchCompareDialog (ui/branch_compare.py)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._files: list[FileChange] = []
        self._load: Callable[[FileChange], tuple[str | None, str | None]] = lambda _f: (None, None)
        self._old_label = self._new_label = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setObjectName("settingsDescriptionLabel")
        self.hint.hide()
        layout.addWidget(self.hint)

        self.tabs = QTabWidget()
        # Beállítások → Megjelenés → Git nézet: széles (fele-fele) vagy keskeny fülek
        self._wide_tabs = git_tab_width() == "wide"
        self.tabs.tabBar().setExpanding(self._wide_tabs)
        layout.addWidget(self.tabs, 1)

        # --- Összesítés: a git saját kimenete; dupla klikk egy fájl sorára → összehasonlítás
        self.summary = QPlainTextEdit()
        self.summary.setReadOnly(True)
        self.summary.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.summary.setFont(_mono_font())
        self.summary.setToolTip("Dupla kattintás egy fájl sorára: az Összehasonlítás fülön nyílik meg")
        self.summary.mouseDoubleClickEvent = self._summary_double_click
        self._highlighter = DiffHighlighter(self.summary.document())
        self.tabs.addTab(self.summary, "Összesítés")

        # --- Összehasonlítás: fájllista | előtte – utána
        compare = QSplitter(Qt.Orientation.Horizontal)
        files_box = QWidget()
        files_layout = QVBoxLayout(files_box)
        files_layout.setContentsMargins(0, 0, 0, 0)
        files_layout.setSpacing(2)
        legend = QLabel('<a href="status">ⓘ Mit jelent az M, A, D…?</a>')
        legend.setToolTip("Súgó → Jelek és rövidítések (F1)")
        legend.linkActivated.connect(lambda key: show_legend(self, key))
        files_layout.addWidget(legend)
        self.file_list = QListWidget()
        self.file_list.currentRowChanged.connect(self._show_file)
        files_layout.addWidget(self.file_list, 1)
        compare.addWidget(files_box)
        self.side = SideBySide()
        compare.addWidget(self.side)
        compare.setStretchFactor(1, 1)
        compare.setSizes([260, 1000])
        self.tabs.addTab(compare, "Összehasonlítás")

    def set_content(
        self,
        summary: str,
        files: list[FileChange],
        load: Callable[[FileChange], tuple[str | None, str | None]],
        old_label: str,
        new_label: str,
        note: str = "",
        start_on_compare: bool | None = None,
    ) -> None:
        """Új tartalom (pl. másik commit). start_on_compare=None: a fül marad, ahol volt."""
        self._files, self._load = files, load
        self._old_label, self._new_label = old_label, new_label
        self.hint.setText(note)
        self.hint.setVisible(bool(note))
        self.summary.setPlainText(summary)

        self.file_list.blockSignals(True)
        self.file_list.clear()
        for change in files:
            item = QListWidgetItem(self._file_text(change))
            item.setToolTip(
                f"{change.path}\n{STATUS_NAMES.get(change.status, change.status)}"
                + (f" (korábban: {change.old_path})" if change.old_path != change.path else "")
            )
            if change.status in STATUS_COLORS:
                item.setForeground(color(STATUS_COLORS[change.status]))
            self.file_list.addItem(item)
        self.file_list.blockSignals(False)
        self.tabs.setTabText(1, f"Összehasonlítás ({len(files)} fájl)")

        if files:
            self.file_list.setCurrentRow(0)
            self._show_file(0)
        else:
            self.side.show_message("Nincs változott fájl.")
        if start_on_compare is not None:
            self.tabs.setCurrentIndex(1 if start_on_compare else 0)

    def show_message(self, text: str) -> None:
        """Üres állapot (nincs mit mutatni)."""
        self._files = []
        self.hint.hide()
        self.summary.setPlainText(text)
        self.file_list.clear()
        self.tabs.setTabText(1, "Összehasonlítás")
        self.side.show_message(text)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if not self._wide_tabs:
            return
        # A fülsáv a tartalmához méreteződik – a fülek szélességét az ablakhoz igazítjuk
        bar = self.tabs.tabBar()
        bar.setStyleSheet("QTabBar::tab { width: 100px; }")
        extra = bar.tabRect(0).width() - 100  # a téma belső margója / kerete
        width = max(120, self.tabs.width() // max(1, self.tabs.count()) - extra)
        bar.setStyleSheet(f"QTabBar::tab {{ width: {width}px; }}")

    @staticmethod
    def _file_text(change: FileChange, counts: tuple[int, int] | None = None) -> str:
        text = f"{change.status}   {change.path}"
        if counts is not None:
            text += f"   +{counts[0]} −{counts[1]}"
        return text

    def _show_file(self, row: int) -> None:
        if row < 0 or row >= len(self._files):
            return
        change = self._files[row]
        old, new = self._load(change)
        old_label = self._old_label + (f" – {change.old_path}" if change.old_path != change.path else "")
        counts = self.side.set_texts(old, new, old_label, self._new_label, change.path)
        self.file_list.item(row).setText(self._file_text(change, counts))

    def _summary_double_click(self, event) -> None:
        line = self.summary.cursorForPosition(event.position().toPoint()).block().text()
        if "|" in line:
            name = line.split("|")[0].strip().removeprefix("...")
            for row, change in enumerate(self._files):
                if change.path.endswith(name):
                    self.file_list.setCurrentRow(row)
                    self.tabs.setCurrentIndex(1)
                    return
        QPlainTextEdit.mouseDoubleClickEvent(self.summary, event)


class ChangesDialog(QDialog):
    """Egy commit vagy egy nem commitolt fájl változásai külön ablakban (ChangesView + Bezárás)."""

    def __init__(
        self,
        parent: QWidget | None,
        title: str,
        summary: str,
        files: list[FileChange],
        load: Callable[[FileChange], tuple[str | None, str | None]],
        old_label: str,
        new_label: str,
        note: str = "",
        start_on_compare: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        fit_to_window(self, parent)

        layout = QVBoxLayout(self)
        self.view = ChangesView()
        layout.addWidget(self.view, 1)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        close = QPushButton("Bezárás")
        close.clicked.connect(self.reject)
        bottom.addWidget(close)
        layout.addLayout(bottom)

        self.view.set_content(summary, files, load, old_label, new_label, note, start_on_compare)
