from pathlib import Path

from PySide6.QtCore import QDir, QPoint, QSize, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QButtonGroup,
    QFileSystemModel,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QTreeView,
    QVBoxLayout,
    QWidget,
)


class ProjectFilterProxy(QSortFilterProxyModel):
    IGNORED = frozenset(
        {".git", "__pycache__", ".venv", "venv", ".ruff_cache", ".mypy_cache", "node_modules"}
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.root_path = ""

    def set_root_path(self, root_path: str):
        self.root_path = root_path
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent) -> bool:
        model = self.sourceModel()
        index = model.index(source_row, 0, source_parent)
        # Csak a projekten belüli elemeket szűrjük; a gyökér és a szülőmappái
        # mindig maradjanak, különben a fa üres lenne (pl. ".../venv/projekt")
        file_path = model.filePath(index)
        if not self.root_path or not file_path.startswith(self.root_path + "/"):
            return True
        return model.fileName(index) not in self.IGNORED


class ActivityButton(QToolButton):
    """Az oldalsáv ikonsorának gombja; jobb felső sarkában jelzőpötty is lehet
    (pl. a Git ikonon: nem commitolt változás van – lásd set_view_badge)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.badge: QColor | None = None

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.badge is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        size = 9
        x, y = self.width() - size - 4, 4
        # Vékony, a háttérrel egyező keret: bármilyen ikonon jól elválik
        painter.setPen(QPen(self.palette().window().color(), 1.5))
        painter.setBrush(self.badge)
        painter.drawEllipse(x, y, size, size)
        painter.end()


class ProjectTreeWidget(QWidget):
    """Oldalsáv: fölül a projekt neve, alatta balra függőleges ikonsor (Mappanézet,
    Keresés | Git, Tag), jobbra a kiválasztott nézet. A fájlfa az első nézet."""

    file_activated = Signal(Path)
    view_changed = Signal(int)
    # Jobb klikk: (a kattintott elem útvonala – vagy a projektgyökér, globális pozíció)
    context_menu_requested = Signal(Path, QPoint)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.fs_model = QFileSystemModel()
        # A rejtett (ponttal kezdődő) fájlok is látszanak: .gitignore, .env, .github/…
        # (a zajos mappákat – .git, .venv, gyorsítótárak – a ProjectFilterProxy.IGNORED rejti)
        self.fs_model.setFilter(QDir.Filter.AllEntries | QDir.Filter.NoDotAndDotDot | QDir.Filter.Hidden)

        self.proxy_model = ProjectFilterProxy()
        self.proxy_model.setSourceModel(self.fs_model)

        self.tree = QTreeView()
        self.tree.setModel(self.proxy_model)
        self.tree.setHeaderHidden(True)
        for col in range(1, 4):
            self.tree.hideColumn(col)
        self.tree.doubleClicked.connect(self._on_double_clicked)
        # Dupla kattintás: mappát nyit/zár, fájlt megnyit – soha ne kezdjen átnevezésbe
        self.tree.setEditTriggers(QTreeView.EditTrigger.NoEditTriggers)
        self.tree.hide()  # projekt nélkül ne a fájlrendszer gyökerét mutassa
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._on_context_menu)
        self.root: Path | None = None

        # Fejléc: a projekt neve (tooltipben a teljes útvonal) + "mind becsukása"
        header = QFrame()
        header.setObjectName("projectTreeHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(8, 4, 4, 4)
        header_layout.setSpacing(4)
        self.title = QLabel("Nincs megnyitott projekt")
        self.title.setObjectName("projectTreeTitle")
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.collapse_button = QToolButton()
        self.collapse_button.setObjectName("projectTreeCollapse")
        self.collapse_button.setText("⊟")
        self.collapse_button.setToolTip("Minden mappa becsukása")
        self.collapse_button.setAutoRaise(True)
        self.collapse_button.clicked.connect(self.tree.collapseAll)
        self.collapse_button.hide()
        header_layout.addWidget(self.title, 1)
        header_layout.addWidget(self.collapse_button)

        self.placeholder = QLabel("Nyiss meg egy mappát:\nFájl → Mappa megnyitása (Ctrl+O)")
        self.placeholder.setObjectName("projectTreePlaceholder")
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setWordWrap(True)

        files_page = QWidget()
        files_layout = QVBoxLayout(files_page)
        files_layout.setContentsMargins(0, 0, 0, 0)
        files_layout.setSpacing(0)
        files_layout.addWidget(self.tree, 1)
        files_layout.addWidget(self.placeholder, 1)

        # Függőleges ikonsor (VSCode "activity bar") + nézetek
        self.activity_bar = QFrame()
        self.activity_bar.setObjectName("activityBar")
        self._activity_layout = QVBoxLayout(self.activity_bar)
        self._activity_layout.setContentsMargins(2, 4, 2, 4)
        self._activity_layout.setSpacing(2)
        self._activity_layout.addStretch(1)
        self._activity_group = QButtonGroup(self)
        self._activity_group.setExclusive(True)
        self.views = QStackedWidget()
        # A QStackedWidget a legszélesebb nézet igényét venné alapul (a Git panel ~300 px),
        # így a Mappanézet sem lehetne keskenyebb – csak a látható nézet számítson
        self.views.currentChanged.connect(self._fit_views)
        self.add_view(files_page, "Mappanézet")

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self.activity_bar)
        body.addWidget(self.views, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(header)
        layout.addLayout(body, 1)

    def add_separator(self) -> None:
        """Elválasztó az ikonsorban: fölötte a helyi, alatta a gites nézetek."""
        line = QFrame()
        line.setObjectName("activitySeparator")
        line.setFixedHeight(1)
        self._activity_layout.insertSpacing(self._activity_layout.count() - 1, 4)
        self._activity_layout.insertWidget(self._activity_layout.count() - 1, line)
        self._activity_layout.insertSpacing(self._activity_layout.count() - 1, 4)

    def add_view(self, widget: QWidget, tooltip: str) -> QToolButton:
        """Új nézet az oldalsávba; a gomb ikonját a hívó állítja be (set_view_icon)."""
        index = self.views.addWidget(widget)
        self._fit_views(self.views.currentIndex())
        button = ActivityButton()
        button.setObjectName("activityButton")
        button.setCheckable(True)
        button.setAutoRaise(True)
        button.setToolTip(tooltip)
        button.setIconSize(QSize(22, 22))
        button.setFixedSize(34, 34)
        button.clicked.connect(lambda: self.show_view(index))
        self._activity_group.addButton(button, index)
        self._activity_layout.insertWidget(self._activity_layout.count() - 1, button)  # a nyújtás elé
        if index == 0:
            button.setChecked(True)
        return button

    def _fit_views(self, current: int) -> None:
        for i in range(self.views.count()):
            policy = QSizePolicy.Policy.Preferred if i == current else QSizePolicy.Policy.Ignored
            self.views.widget(i).setSizePolicy(policy, policy)
        self.views.updateGeometry()
        if self.layout() is not None:
            self.layout().invalidate()  # a minimumSizeHint() már az új nézet szerint számoljon

    def needed_width(self) -> int:
        """A látható nézet legkisebb szélessége az oldalsávval együtt (a minimumSizeHint
        nézetváltás után egy ideig még a régi nézet szerint számolna)."""
        page = self.views.currentWidget()
        page_min = page.minimumSizeHint().width() if page is not None else 0
        return self.activity_bar.sizeHint().width() + max(0, page_min)

    def view_index(self, widget: QWidget) -> int:
        return self.views.indexOf(widget)

    def set_view_icon(self, index: int, icon) -> None:
        button = self._activity_group.button(index)
        if button is not None:
            button.setIcon(icon)

    def set_view_badge(self, index: int, badge: QColor | None, tooltip: str) -> None:
        """Jelzőpötty az ikonon (None: nincs) és a hozzá tartozó tooltip."""
        button = self._activity_group.button(index)
        if isinstance(button, ActivityButton):
            button.badge = badge
            button.setToolTip(tooltip)
            button.update()

    def show_view(self, index: int) -> None:
        self.views.setCurrentIndex(index)
        button = self._activity_group.button(index)
        if button is not None:
            button.setChecked(True)
        # A "mind becsukása" csak a fájlfához tartozik
        self.collapse_button.setVisible(index == 0 and self.root is not None)
        self.view_changed.emit(index)

    def set_root_folder(self, folder: Path):
        resolved = folder.resolve()
        self.root = resolved
        self.title.setText(resolved.name)
        self.title.setToolTip(str(resolved))
        self.collapse_button.setVisible(self.views.currentIndex() == 0)
        self.placeholder.hide()
        self.tree.show()
        self.proxy_model.set_root_path(resolved.as_posix())
        source_index = self.fs_model.setRootPath(str(resolved))
        proxy_index = self.proxy_model.mapFromSource(source_index)
        self.tree.setRootIndex(proxy_index)
        self.tree.expand(proxy_index)

    def path_at(self, proxy_index) -> Path | None:
        if not proxy_index.isValid():
            return None
        source_index = self.proxy_model.mapToSource(proxy_index)
        return Path(self.fs_model.filePath(source_index))

    def selected_folder(self) -> Path | None:
        """A kijelölt mappa – vagy a kijelölt fájl mappája; kijelölés nélkül a gyökér."""
        path = self.path_at(self.tree.currentIndex()) if self.tree.isVisible() else None
        if path is None:
            return self.root
        return path if path.is_dir() else path.parent

    def select_path(self, path: Path):
        """Az elem kijelölése és láthatóvá tétele (pl. új fájl létrehozása után)."""
        source_index = self.fs_model.index(str(path))
        proxy_index = self.proxy_model.mapFromSource(source_index)
        if proxy_index.isValid():
            self.tree.setCurrentIndex(proxy_index)
            self.tree.scrollTo(proxy_index)

    def _on_context_menu(self, pos):
        if self.root is None:
            return
        path = self.path_at(self.tree.indexAt(pos)) or self.root
        self.context_menu_requested.emit(path, self.tree.viewport().mapToGlobal(pos))

    def _on_double_clicked(self, proxy_index):
        source_index = self.proxy_model.mapToSource(proxy_index)
        path = Path(self.fs_model.filePath(source_index))
        if path.is_file():
            self.file_activated.emit(path)