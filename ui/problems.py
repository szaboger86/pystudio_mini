"""Problémák panel: a megnyitott fájlok hibái fájlonként, azon belül forrásonként.

    main.py   Retro-Game-Launcher   (2)
        Python (1)
            ● SyntaxError: invalid syntax   [12:5]
        Ruff (1)
            ▲ I001: Import block is un-sorted or un-formatted   [1:1]

Minden szint külön összecsukható; az összecsukott állapot frissítéskor megmarad.
Új forrás (pl. később pyright típusellenőrzés) a SOURCES listába vehető fel.
"""

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush
from PySide6.QtWidgets import QMenu, QTreeWidget, QTreeWidgetItem

from ui.linter import is_error
from ui.theme import color, theme_signals

PATH_ROLE = Qt.ItemDataRole.UserRole
LOCATION_ROLE = Qt.ItemDataRole.UserRole + 1
KEY_ROLE = Qt.ItemDataRole.UserRole + 2
DIAG_ROLE = Qt.ItemDataRole.UserRole + 3

# (forrás kulcs, megjelenített név) – ebben a sorrendben jelennek meg
SOURCES = (("python", "Python"), ("ruff", "Ruff"))


class ProblemsPanel(QTreeWidget):
    # (fájl útvonala, sor, oszlop) – mindkettő 1-től számozva
    problem_activated = Signal(Path, int, int)
    count_changed = Signal(int)
    # ✨ Mit jelent? – a hiba magyarázata magyarul (ui/ai.py): fájl, a hiba adatai
    explain_requested = Signal(Path, dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHeaderHidden(True)
        self.setRootIsDecorated(True)
        self.setUniformRowHeights(True)
        self._problems: dict[Path, list[dict]] = {}
        self._labels: dict[Path, str] = {}
        # Az összecsukott csomópontok kulcsai: str(path) vagy f"{path}|{forrás}"
        self._collapsed: set[str] = set()
        self.itemActivated.connect(self._on_activated)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)
        self.itemCollapsed.connect(lambda item: self._collapsed.add(item.data(0, KEY_ROLE)))
        self.itemExpanded.connect(lambda item: self._collapsed.discard(item.data(0, KEY_ROLE)))
        theme_signals.changed.connect(self._rebuild)

    def set_problems(self, path: Path, items: list[dict], label: str = ""):
        if items:
            self._problems[path] = items
            self._labels[path] = label
        else:
            self._problems.pop(path, None)
            self._labels.pop(path, None)
        self._rebuild()

    def remove_file(self, path: Path):
        if self._problems.pop(path, None) is not None:
            self._labels.pop(path, None)
            self._rebuild()

    def total(self) -> int:
        return sum(len(items) for items in self._problems.values())

    @staticmethod
    def _bold(item: QTreeWidgetItem):
        font = item.font(0)
        font.setBold(True)
        item.setFont(0, font)

    def _node(self, parent, text: str, key: str, path: Path) -> QTreeWidgetItem:
        node = QTreeWidgetItem([text])
        node.setData(0, PATH_ROLE, path)
        node.setData(0, KEY_ROLE, key)
        if isinstance(parent, QTreeWidget):
            parent.addTopLevelItem(node)
        else:
            parent.addChild(node)
        return node

    def _rebuild(self):
        self.blockSignals(True)  # az újraépítés ne írja felül az összecsukott állapotot
        self.clear()

        for path in sorted(self._problems, key=lambda p: p.name.lower()):
            all_items = self._problems[path]
            label = self._labels.get(path, "")
            file_key = str(path)
            file_node = self._node(
                self, f"{path.name}   {label}   ({len(all_items)})", file_key, path
            )
            file_node.setToolTip(0, str(path))
            self._bold(file_node)

            for source, source_label in SOURCES:
                items = sorted(
                    (d for d in all_items if d.get("source", "ruff") == source),
                    key=lambda d: (d["location"]["row"], d["location"]["column"]),
                )
                if not items:
                    continue
                source_key = f"{path}|{source}"
                source_node = self._node(
                    file_node, f"{source_label} ({len(items)})", source_key, path
                )
                for diag in items:
                    error = is_error(diag)
                    row, col = diag["location"]["row"], diag["location"]["column"]
                    icon = "●" if error else "▲"
                    code = diag.get("code")
                    message = f"{code}: {diag['message']}" if code else diag["message"]
                    child = QTreeWidgetItem([f"{icon}  {message}   [{row}:{col}]"])
                    child.setForeground(
                        0, QBrush(color("diag-error" if error else "diag-warning"))
                    )
                    child.setData(0, PATH_ROLE, path)
                    child.setData(0, LOCATION_ROLE, (row, col))
                    child.setData(0, DIAG_ROLE, diag)
                    child.setToolTip(0, diag["message"] + "\n\nJobb klikk → ✨ Mit jelent? (magyarázat magyarul)")
                    source_node.addChild(child)
                source_node.setExpanded(source_key not in self._collapsed)

            file_node.setExpanded(file_key not in self._collapsed)

        self.blockSignals(False)
        self.count_changed.emit(self.total())

    def _context_menu(self, pos):
        item = self.itemAt(pos)
        diag = item.data(0, DIAG_ROLE) if item is not None else None
        if not diag:
            return
        menu = QMenu(self)
        menu.addAction("Ugrás a hibára").triggered.connect(lambda: self._on_activated(item, 0))
        explain = menu.addAction("✨ Mit jelent? – magyarázat magyarul")
        explain.triggered.connect(lambda: self.explain_requested.emit(item.data(0, PATH_ROLE), diag))
        menu.exec(self.viewport().mapToGlobal(pos))

    def _on_activated(self, item: QTreeWidgetItem, _column: int):
        location = item.data(0, LOCATION_ROLE)
        if location is None:
            item.setExpanded(not item.isExpanded())
            return
        row, col = location
        self.problem_activated.emit(item.data(0, PATH_ROLE), row, col)
