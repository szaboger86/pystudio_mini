# ui/commit_graph.py
# ------------------
"""
Commit-gráf külön ablakban: a projekt commitjai (alapból minden ágé) színes vonalakkal,
ahogy az ágak elágaznak és összeérnek – mellette a címek, ágak / tagek jelvényei, szerző, idő.

    ┌ Commit-gráf – pystudio_mini ──────────────────────────────────────────────┐
    │ [x] Minden ág                                          legutóbbi 500  ⟳   │
    │ ●─┐  [dev] [v0.16.0]  chore: a verzió +N száma …      Szabó    2 órája   │
    │ │ ●  [main]  Áthozás: preview → main (…)               Szabó    2 órája   │
    │ ●─┘  feat: típus-legördülő a Git panel címe előtt …    Szabó    tegnap    │
    └───────────────────────────────────────────────────────────────────────────┘

Dupla kattintás egy soron: a commit változásai. A sávkiosztás (layout_rows) tiszta függvény:
a commitok sorrendjéből (a gyerek a szülője előtt) oszlopokat (lane) rendel a vonalakhoz.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui import git_ops
from ui.commit_view import ChangesDialog, commit_content

LIMIT = 500
LANE_WIDTH = 14
ROW_HEIGHT = 24
MAX_LANES = 8  # ennél szélesebb gráfot levág (a legtöbb projektnél 2–5 sáv elég)
GRAPH_ROLE = Qt.ItemDataRole.UserRole + 21
REFS_ROLE = Qt.ItemDataRole.UserRole + 22
SHA_ROLE = Qt.ItemDataRole.UserRole + 23

LANE_COLORS = ("#3B82F6", "#22A06B", "#E5873C", "#B45FD0", "#D6477F", "#14A3B8", "#C9A227", "#6B7FD7")


@dataclass
class GraphCommit:
    sha: str
    parents: list[str]
    short: str
    title: str
    when: str
    author: str
    refs: list[tuple[str, str]]  # (név, fajta: head / branch / remote / tag)


@dataclass
class GraphRow:
    col: int                 # a commit pontjának sávja
    top: list[str | None]    # a sor tetején futó sávok (melyik commit felé tartanak)
    bottom: list[str | None]  # a sor alján futó sávok
    ends: list[int]          # a sávok, amik ebben a commitban végződnek (a gyerekek felől)
    parent_cols: list[int]   # a szülők sávjai a sor alján
    merge: bool              # több szülője van (összefésülő commit)


def layout_rows(commits: list[GraphCommit]) -> list[GraphRow]:
    """Sávkiosztás: a commitok sorrendje gyerek → szülő (git log --topo-order)."""
    lanes: list[str | None] = []
    rows: list[GraphRow] = []

    def free_slot() -> int:
        for index, value in enumerate(lanes):
            if value is None:
                return index
        lanes.append(None)
        return len(lanes) - 1

    for commit in commits:
        top = list(lanes)
        ends = [i for i, sha in enumerate(lanes) if sha == commit.sha]
        col = ends[0] if ends else free_slot()
        for i in ends[1:]:
            lanes[i] = None
        parent_cols: list[int] = []
        lanes[col] = commit.parents[0] if commit.parents else None
        if commit.parents:
            parent_cols.append(col)
            for parent in commit.parents[1:]:
                if parent in lanes:
                    parent_cols.append(lanes.index(parent))
                else:
                    slot = free_slot()
                    lanes[slot] = parent
                    parent_cols.append(slot)
        while lanes and lanes[-1] is None:
            lanes.pop()
        rows.append(GraphRow(col, top, list(lanes), ends, parent_cols, len(commit.parents) > 1))
    return rows


def _parse_refs(text: str) -> list[tuple[str, str]]:
    refs: list[tuple[str, str]] = []
    for part in (p.strip() for p in text.split(",")):
        if not part or part == "HEAD":
            continue
        if part.startswith("HEAD -> "):
            refs.append((part[8:], "head"))
        elif part.startswith("tag: "):
            refs.append((part[5:], "tag"))
        elif part.startswith("refs/"):
            continue
        elif "/" in part and part.split("/", 1)[0] in ("origin", "upstream"):
            refs.append((part, "remote"))
        else:
            refs.append((part, "branch"))
    return refs


def load_commits(root: Path, all_branches: bool = True, limit: int = LIMIT) -> list[GraphCommit]:
    fmt = "%x1e%H%x1f%P%x1f%h%x1f%s%x1f%at%x1f%an%x1f%D"
    args = ["log", "--topo-order", f"-n{limit}", f"--format={fmt}"]
    if all_branches:
        args.insert(1, "--all")
    ok, out = git_ops.run_git(root, *args, strip=False)
    if not ok:
        return []
    commits = []
    for record in out.split("\x1e"):
        fields = record.strip("\n").split("\x1f", 6)
        if len(fields) != 7 or not fields[0].strip():
            continue
        sha, parents, short, title, when, author, refs = fields
        commits.append(GraphCommit(
            sha.strip(), parents.split(), short, title,
            git_ops.human_time(int(when)) if when.isdigit() else when, author, _parse_refs(refs),
        ))
    return commits


_REF_COLORS = {"head": "#2563EB", "branch": "#1E8449", "remote": "#6B7280", "tag": "#B7791F"}


class GraphDelegate(QStyledItemDelegate):
    """A gráf oszlopa: a sor vonalai és a commit pontja."""

    def paint(self, painter: QPainter, option, index) -> None:
        row: GraphRow | None = index.data(GRAPH_ROLE)
        style = option.widget.style() if option.widget else None
        if style is not None:  # kijelölés / rámutatás háttere
            background = type(option)(option)
            self.initStyleOption(background, index)
            background.text = ""
            style.drawControl(style.ControlElement.CE_ItemViewItem, background, painter, option.widget)
        if row is None:
            return
        rect = option.rect
        painter.save()
        painter.setClipRect(rect)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        def x(lane: int) -> float:
            return rect.left() + 10 + min(lane, MAX_LANES) * LANE_WIDTH

        def lane_color(lane: int) -> QColor:
            return QColor(LANE_COLORS[lane % len(LANE_COLORS)])

        y_top, y_mid, y_bottom = rect.top(), rect.top() + rect.height() / 2, rect.bottom() + 1
        for lane, sha in enumerate(row.top):
            if sha is None or lane >= MAX_LANES:
                continue
            painter.setPen(QPen(lane_color(lane), 2))
            if lane in row.ends:  # ez a vonal ebben a commitban ér véget
                painter.drawLine(QPointF(x(lane), y_top), QPointF(x(row.col), y_mid))
            elif lane < len(row.bottom) and row.bottom[lane] == sha:  # átmenő vonal
                painter.drawLine(QPointF(x(lane), y_top), QPointF(x(lane), y_bottom))
        for lane in row.parent_cols:
            if lane >= MAX_LANES:
                continue
            painter.setPen(QPen(lane_color(lane), 2))
            painter.drawLine(QPointF(x(row.col), y_mid), QPointF(x(lane), y_bottom))
        if row.col < MAX_LANES:
            center = QPointF(x(row.col), y_mid)
            painter.setPen(QPen(lane_color(row.col), 2))
            painter.setBrush(option.palette.base() if row.merge else lane_color(row.col))
            painter.drawEllipse(center, 4.5, 4.5)
        painter.restore()


class MessageDelegate(QStyledItemDelegate):
    """A cím oszlopa: elöl az ágak és tagek színes jelvényei, utána a cím."""

    def paint(self, painter: QPainter, option, index) -> None:
        style = option.widget.style() if option.widget else None
        background = type(option)(option)
        self.initStyleOption(background, index)
        text = background.text
        background.text = ""
        if style is not None:
            style.drawControl(style.ControlElement.CE_ItemViewItem, background, painter, option.widget)
        painter.save()
        painter.setClipRect(option.rect)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        metrics = QFontMetrics(option.font)
        height = min(option.rect.height() - 6, metrics.height() + 2)
        left = option.rect.left() + 4.0
        top = option.rect.top() + (option.rect.height() - height) / 2
        for name, kind in index.data(REFS_ROLE) or []:
            width = metrics.horizontalAdvance(name) + 12
            rect = QRectF(left, top, width, height)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(_REF_COLORS.get(kind, "#6B7280")))
            painter.drawRoundedRect(rect, 4, 4)
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, name)
            left += width + 4
        selected = bool(option.state & style.StateFlag.State_Selected) if style is not None else False
        painter.setPen(option.palette.highlightedText().color() if selected else option.palette.text().color())
        text_rect = option.rect.adjusted(int(left - option.rect.left()) + 2, 0, -4, 0)
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(10, text_rect.width())))
        painter.restore()


class CommitGraphDialog(QDialog):
    """Külön, nem modális ablak: a commit-gráf. Dupla kattintás → a commit változásai."""

    def __init__(self, parent: QWidget | None, root: Path) -> None:
        super().__init__(parent)
        self._root = root
        self.setWindowFlag(Qt.WindowType.Window, True)
        self.setWindowTitle(f"Commit-gráf – {root.name}")
        self.resize(1050, 640)
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        self.all_box = QCheckBox("Minden ág")
        self.all_box.setChecked(True)
        self.all_box.setToolTip("Be: a helyi és a GitHubról ismert ágak, tagek – az összes. "
                                "Ki: csak az éppen kiválasztott ág előzménye.")
        self.all_box.toggled.connect(lambda _on: self.reload())
        top.addWidget(self.all_box)
        self.info = QLabel()
        self.info.setObjectName("settingsDescriptionLabel")
        top.addWidget(self.info, 1)
        refresh = QPushButton("⟳ Frissítés")
        refresh.clicked.connect(self.reload)
        top.addWidget(refresh)
        layout.addLayout(top)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Gráf", "Commit", "Szerző", "Mikor", "Azonosító"])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(ROW_HEIGHT)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setItemDelegateForColumn(0, GraphDelegate(self.table))
        self.table.setItemDelegateForColumn(1, MessageDelegate(self.table))
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for column in (2, 3, 4):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemDoubleClicked.connect(lambda item: self._show(self.table.item(item.row(), 1)))
        layout.addWidget(self.table, 1)

        hint = QLabel("Dupla kattintás: a commit változásai · ● egy commit · körgyűrű: összefésülés (merge) · "
                      "színes jelvény: ág (zöld), jelenlegi ág (kék), GitHub-ág (szürke), tag (sárga)")
        hint.setObjectName("settingsDescriptionLabel")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.reload()

    def reload(self) -> None:
        commits = load_commits(self._root, self.all_box.isChecked())
        rows = layout_rows(commits)
        lanes = max((max(len(r.top), len(r.bottom), r.col + 1) for r in rows), default=1)
        self.table.setColumnWidth(0, 20 + min(lanes, MAX_LANES) * LANE_WIDTH)
        self.table.setRowCount(len(commits))
        for index, (commit, row) in enumerate(zip(commits, rows, strict=True)):
            graph = QTableWidgetItem()
            graph.setData(GRAPH_ROLE, row)
            message = QTableWidgetItem(commit.title)
            message.setData(REFS_ROLE, commit.refs)
            message.setData(SHA_ROLE, commit.sha)
            message.setToolTip(f"{commit.short} – {commit.title}")
            self.table.setItem(index, 0, graph)
            self.table.setItem(index, 1, message)
            self.table.setItem(index, 2, QTableWidgetItem(commit.author))
            self.table.setItem(index, 3, QTableWidgetItem(commit.when))
            self.table.setItem(index, 4, QTableWidgetItem(commit.short))
        limited = f"legutóbbi {LIMIT}" if len(commits) >= LIMIT else f"{len(commits)}"
        self.info.setText(f"{limited} commit" + (" · lejjebb a régebbiek nincsenek betöltve" if len(commits) >= LIMIT else ""))

    def _show(self, item: QTableWidgetItem | None) -> None:
        if item is None:
            return
        sha = item.data(SHA_ROLE)
        ChangesDialog(self, f"Commit {sha[:7]}", **commit_content(self._root, sha)).exec()
