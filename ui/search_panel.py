"""Keresés és csere a teljes projektben – oldalsáv → Keresés (Ctrl+Shift+F).

    ┌ Keresés ─────────────────────────────┐
    │ [ keresett szöveg        ] Aa ab .*  │
    │ [ csere                  ] [Mind ↺]  │
    │ [ fájlok: pl. *.py, ui/  ]           │
    │ 12 találat 4 fájlban                 │
    │ ▾ ui/editor.py (5)                   │
    │     78  self.screen = …              │  ← kattintás: a fájl megnyílik, a találat kijelölve
    │ ▾ main.py (1)                        │
    └──────────────────────────────────────┘

A git-repóban a követett és az új (nem ignorált) fájlok közt keres (git ls-files),
máskor a mappában, a szokásos szemét (.venv, __pycache__, build …) nélkül.
A nyitott fájloknál a szerkesztő (akár még nem mentett) tartalmát nézi; a csere
ott a szerkesztőben történik (visszavonható), a többi fájlt a lemezen írja át.
"""

from __future__ import annotations

import fnmatch
import os
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui.theme import color

SKIP_DIRS = {".git", ".pystudio", ".venv", "venv", "__pycache__", "build", "dist", "node_modules", ".ruff_cache",
             ".mypy_cache", ".pytest_cache", ".idea", ".vscode"}
MAX_FILE_SIZE = 2 * 1024 * 1024
MAX_MATCHES = 5000
PREVIEW_CHARS = 160
MATCH_ROLE = Qt.ItemDataRole.UserRole  # (útvonal, sor 1-től, oszlop 0-tól, hossz)


@dataclass
class Match:
    path: Path
    line: int  # 1-től
    column: int  # 0-tól
    length: int
    text: str  # a teljes sor


def project_files(root: Path) -> list[Path]:
    """Keresendő fájlok: git-repóban a git szerint (ignorált nélkül), máskor bejárással."""
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            capture_output=True, timeout=10, check=False,
        )
        if result.returncode == 0:
            names = [n for n in result.stdout.decode("utf-8", "replace").split("\0") if n]
            return [root / n for n in names if not (set(Path(n).parts) & SKIP_DIRS)]
    except (OSError, subprocess.TimeoutExpired):
        pass
    files = []
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        files.extend(Path(folder) / n for n in sorted(names))
    return files


def read_text(path: Path) -> str | None:
    """Szövegfájl tartalma; bináris / túl nagy / olvashatatlan fájlnál None."""
    try:
        if path.stat().st_size > MAX_FILE_SIZE:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def build_pattern(text: str, case: bool, word: bool, regex: bool) -> re.Pattern | None:
    if not text:
        return None
    source = text if regex else re.escape(text)
    if word:
        source = rf"\b(?:{source})\b"
    try:
        return re.compile(source, 0 if case else re.IGNORECASE)
    except re.error:
        return None


def matches_filter(rel: str, filters: list[str]) -> bool:
    """Fájlszűrő: vesszővel elválasztott minták (*.py, ui/, !teszt/ = kizárás)."""
    include = [f for f in filters if not f.startswith("!")]
    exclude = [f[1:] for f in filters if f.startswith("!")]

    def hit(pattern: str) -> bool:
        if pattern.endswith("/"):
            return rel.startswith(pattern) or f"/{pattern}" in f"/{rel}"
        return fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(Path(rel).name, pattern)

    if any(hit(p) for p in exclude):
        return False
    return not include or any(hit(p) for p in include)


class SearchPanel(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("searchPanel")
        self.root: Path | None = None
        # A főablak állítja be
        self.open_at: Callable[[Path, int, int, int], None] = lambda *_a: None
        self.open_texts: Callable[[], dict[Path, str]] = dict
        self.replace_in_editor: Callable[[Path, str], bool] = lambda _p, _t: False
        self.flash: Callable[[str], None] = lambda _m: None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        title = QLabel("Keresés és csere")
        title.setStyleSheet(f"font-weight: bold; color: {color('menu-header').name()};")
        layout.addWidget(title)

        row = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setPlaceholderText("Keresés a projektben")
        self.query.setClearButtonEnabled(True)
        self.query.returnPressed.connect(self.search)
        self.query.textChanged.connect(lambda: self._timer.start())
        row.addWidget(self.query, 1)
        self.case_button = self._tool("Aa", "Kis- és nagybetű számít")
        self.word_button = self._tool("ab", "Csak egész szó")
        self.regex_button = self._tool(".*", "Reguláris kifejezés (Python re)")
        for button in (self.case_button, self.word_button, self.regex_button):
            button.toggled.connect(lambda _on: self._timer.start())
            row.addWidget(button)
        layout.addLayout(row)

        replace_row = QHBoxLayout()
        self.replacement = QLineEdit()
        self.replacement.setPlaceholderText("Csere erre (üresen: törlés)")
        replace_row.addWidget(self.replacement, 1)
        self.replace_all_button = QPushButton("Mind cseréje")
        self.replace_all_button.setToolTip(
            "Az összes találat cseréje. Nyitott fájlban a szerkesztőben (visszavonható, "
            "mentés kell), a többiben a lemezen."
        )
        self.replace_all_button.clicked.connect(self.replace_all)
        replace_row.addWidget(self.replace_all_button)
        layout.addLayout(replace_row)

        self.file_filter = QLineEdit()
        self.file_filter.setPlaceholderText("Fájlok: pl. *.py, ui/, !teszt/")
        self.file_filter.setToolTip(
            "Vesszővel elválasztva. *.py = csak Python-fájlok, ui/ = csak az ui mappa, "
            "!teszt/ = a teszt mappa kihagyása. Üresen: minden fájl."
        )
        self.file_filter.returnPressed.connect(self.search)
        self.file_filter.textChanged.connect(lambda: self._timer.start())
        layout.addWidget(self.file_filter)

        self.summary = QLabel("")
        self.summary.setObjectName("settingsDescriptionLabel")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)

        self.results = QTreeWidget()
        self.results.setHeaderHidden(True)
        self.results.setUniformRowHeights(True)
        self.results.itemActivated.connect(self._open_item)
        self.results.itemClicked.connect(self._open_item)
        layout.addWidget(self.results, 1)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(450)
        self._timer.timeout.connect(self.search)
        self._matches: list[Match] = []

    def _tool(self, text: str, tip: str) -> QToolButton:
        button = QToolButton()
        button.setText(text)
        button.setToolTip(tip)
        button.setCheckable(True)
        button.setAutoRaise(True)
        return button

    def set_root(self, root: Path | None) -> None:
        self.root = root
        self.results.clear()
        self.summary.setText("" if root else "Nyiss meg egy projektmappát a kereséshez.")

    def focus_query(self, text: str = "") -> None:
        if text:
            self.query.setText(text)
        self.query.setFocus()
        self.query.selectAll()

    # ------------------------------------------------------------ keresés

    def _pattern(self) -> re.Pattern | None:
        return build_pattern(
            self.query.text(), self.case_button.isChecked(),
            self.word_button.isChecked(), self.regex_button.isChecked(),
        )

    def _filters(self) -> list[str]:
        return [f.strip() for f in self.file_filter.text().split(",") if f.strip()]

    def _candidates(self) -> list[tuple[Path, str]]:
        """(fájl, tartalom) – a nyitott fájloknál a szerkesztő tartalma."""
        if self.root is None:
            return []
        open_texts = self.open_texts()
        filters = self._filters()
        out = []
        for path in project_files(self.root):
            rel = path.relative_to(self.root).as_posix()
            if filters and not matches_filter(rel, filters):
                continue
            text = open_texts.get(path.resolve())
            if text is None:
                text = read_text(path)
            if text is not None:
                out.append((path, text))
        return out

    def search(self) -> None:
        self._timer.stop()
        self.results.clear()
        self._matches = []
        if self.root is None:
            self.summary.setText("Nyiss meg egy projektmappát a kereséshez.")
            return
        if not self.query.text():
            self.summary.setText("")
            return
        pattern = self._pattern()
        if pattern is None:
            self.summary.setText("Hibás reguláris kifejezés.")
            return
        files_with_hits = 0
        truncated = False
        bold = QFont(self.results.font())
        bold.setBold(True)
        name_hits = self._add_name_hits(pattern, bold)
        for path, text in self._candidates():
            file_matches = []
            for number, line in enumerate(text.splitlines(), start=1):
                for found in pattern.finditer(line):
                    if found.end() == found.start():
                        continue
                    file_matches.append(Match(path, number, found.start(), found.end() - found.start(), line))
            if not file_matches:
                continue
            if len(self._matches) + len(file_matches) > MAX_MATCHES:
                file_matches = file_matches[: MAX_MATCHES - len(self._matches)]
                truncated = True
            self._matches.extend(file_matches)
            files_with_hits += 1
            rel = path.relative_to(self.root).as_posix()
            parent = QTreeWidgetItem([f"{rel}  ({len(file_matches)})"])
            parent.setFont(0, bold)
            parent.setToolTip(0, str(path))
            self.results.addTopLevelItem(parent)
            for match in file_matches:
                preview = match.text.strip()
                if len(preview) > PREVIEW_CHARS:
                    preview = preview[:PREVIEW_CHARS] + " …"
                child = QTreeWidgetItem([f"{match.line:>5}   {preview}"])
                child.setData(0, MATCH_ROLE, (str(match.path), match.line, match.column, match.length))
                child.setToolTip(0, match.text.strip())
                parent.addChild(child)
            parent.setExpanded(True)
            if truncated:
                break
        total = len(self._matches)
        names = f", {name_hits} fájlnév" if name_hits else ""
        if total == 0 and not name_hits:
            self.summary.setText("Nincs találat.")
        elif total == 0:
            self.summary.setText(f"{name_hits} fájlnév egyezik (a fájlok tartalmában nincs találat)")
        else:
            more = f" (az első {MAX_MATCHES})" if truncated else ""
            self.summary.setText(f"{total} találat {files_with_hits} fájlban{more}{names}")

    def _add_name_hits(self, pattern: re.Pattern, bold: QFont) -> int:
        """Azok a fájlok, amiknek a NEVE (útvonala) egyezik a kereséssel – a tartalmuktól függetlenül.
        Így egy fájl akkor is megtalálható név szerint, ha a szövege sosem említi a nevét."""
        filters = self._filters()
        hits = []
        for path in project_files(self.root):
            rel = path.relative_to(self.root).as_posix()
            if (not filters or matches_filter(rel, filters)) and pattern.search(rel):
                hits.append((rel, path))
        if not hits:
            return 0
        parent = QTreeWidgetItem([f"Fájlnév egyezik  ({len(hits)})"])
        parent.setFont(0, bold)
        self.results.addTopLevelItem(parent)
        for rel, path in sorted(hits)[:200]:
            child = QTreeWidgetItem([rel])
            child.setData(0, MATCH_ROLE, (str(path), 1, 0, 0))  # megnyitás, a fájl elején
            child.setToolTip(0, str(path))
            parent.addChild(child)
        parent.setExpanded(True)
        return len(hits)

    def _open_item(self, item: QTreeWidgetItem, _column: int = 0) -> None:
        data = item.data(0, MATCH_ROLE)
        if data:
            path, line, column, length = data
            self.open_at(Path(path), line, column, length)

    # ------------------------------------------------------------ csere

    def replace_all(self) -> None:
        pattern = self._pattern()
        if self.root is None or pattern is None:
            return
        self.search()
        if not self._matches:
            return
        files = sorted({m.path for m in self._matches})
        new_text = self.replacement.text()
        answer = QMessageBox.question(
            self,
            "Csere a projektben",
            f"{len(self._matches)} találat cseréje {len(files)} fájlban erre: „{new_text}”?\n\n"
            "A nyitott fájlokban a szerkesztőben cserél (Ctrl+Z-vel visszavonható, utána "
            "menteni kell); a többi fájlt rögtön a lemezen írja át (a git Változások "
            "között látszik, onnan elvethető).",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        # Reguláris kifejezésnél \1, \g<név> visszahivatkozás; sima szövegnél szó szerint
        replacement = new_text if self.regex_button.isChecked() else new_text.replace("\\", "\\\\")
        open_texts = self.open_texts()
        changed, failed = 0, []
        for path in files:
            resolved = path.resolve()
            text = open_texts.get(resolved)
            on_disk = text is None
            if on_disk:
                text = read_text(path)
            if text is None:
                failed.append(path.name)
                continue
            try:
                result = pattern.sub(replacement, text)
            except (re.error, IndexError) as exc:
                QMessageBox.warning(self, "Hibás csere", f"A cseremintában hiba van:\n{exc}")
                return
            if result == text:
                continue
            if on_disk:
                try:
                    path.write_text(result, encoding="utf-8")
                except OSError:
                    failed.append(path.name)
                    continue
            elif not self.replace_in_editor(resolved, result):
                failed.append(path.name)
                continue
            changed += 1
        self.flash(f"Csere kész: {changed} fájl" + (f" – nem sikerült: {', '.join(failed)}" if failed else ""))
        self.search()
