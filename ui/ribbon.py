"""Szalag (ribbon) eszköztár – a Pénzügyi Napló RibbonBar-jának mintájára, MS Office-szerűen.

Felépítés:
    RibbonBar (#ribbonBar – hófehér, a ui/styles/ribbon.qss rajzolja)
      ├─ felső sor: „Fájl” gomb (a Fájl menü) + fülek (QTabBar #ribbonTabs)
      └─ QStackedWidget (#ribbonStack): fülenként egy oldal
           └─ csoportok (#ribbonGroup): gombok + alattuk a csoport neve (#ribbonGroupTitle)

A gombok a főablak QAction-jeit használják (setDefaultAction), így a szöveg, az ikon,
a pipa és az engedélyezettség mindig ugyanaz, mint a menüben. Ikonos akció = nagy gomb
(ikon fölül, szöveg alatta), ikon nélküli = kis gomb; a kis gombok hármasával egymás alá
kerülnek, mint az Office-ban. Dupla kattintás egy fülön: a szalag összecsukása / kinyitása.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QSizePolicy,
    QStackedWidget,
    QTabBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

LARGE_ICON = QSize(32, 32)
SMALL_ICON = QSize(16, 16)
SMALL_PER_COLUMN = 3


class RibbonBar(QWidget):
    toggled = Signal(bool)  # True = kinyitva, False = összecsukva
    tab_changed = Signal(str)  # az aktív fül címe

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ribbonBar")
        # A háttérszínt a QSS adja: ehhez kell, hogy a sima QWidget is kirajzolja
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self.file_button = QToolButton(self)
        self.file_button.setObjectName("ribbonFileButton")
        self.file_button.setText("Fájl")
        self.file_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.file_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)

        self.tabbar = QTabBar(self)
        self.tabbar.setObjectName("ribbonTabs")
        self.tabbar.setExpanding(False)
        self.tabbar.setDrawBase(False)

        self.stack = QStackedWidget(self)
        self.stack.setObjectName("ribbonStack")

        top_row = QWidget(self)
        top_row.setObjectName("ribbonTopRow")
        top_layout = QHBoxLayout(top_row)
        top_layout.setContentsMargins(6, 4, 6, 0)
        top_layout.setSpacing(6)
        top_layout.addWidget(self.file_button, 0, Qt.AlignmentFlag.AlignBottom)
        top_layout.addWidget(self.tabbar, 1, Qt.AlignmentFlag.AlignBottom)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(top_row)
        root.addWidget(self.stack)

        self.tabbar.currentChanged.connect(self._on_tab_changed)
        self.tabbar.tabBarDoubleClicked.connect(lambda _i: self.set_expanded(not self._expanded))
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._expanded = True

    # ------------------------------------------------------------ felépítés

    def set_file_menu(self, menu: QMenu) -> None:
        self.file_button.setMenu(menu)

    def add_tab(self, title: str) -> QWidget:
        """Új fül; a visszaadott oldalra add_group()-pal kerülnek a csoportok."""
        page = QWidget(self.stack)
        page.setObjectName("ribbonPage")
        layout = QHBoxLayout(page)
        layout.setContentsMargins(4, 4, 4, 2)
        layout.setSpacing(0)
        layout.addStretch(1)
        self.stack.addWidget(page)
        self.tabbar.addTab(title)
        return page

    def add_group(self, page: QWidget, title: str, items: list) -> None:
        """Csoport: items elemei QAction-ök, („small”, QAction) – ikonos akció is kis gombként –,
        vagy (felirat, QMenu, ikon-akció | None) lenyílók."""
        group = QFrame(page)
        group.setObjectName("ribbonGroup")
        outer = QVBoxLayout(group)
        outer.setContentsMargins(6, 0, 6, 0)
        outer.setSpacing(2)
        row = QHBoxLayout()
        row.setSpacing(2)
        row.setContentsMargins(0, 0, 0, 0)

        column: QVBoxLayout | None = None
        for item in items:
            if isinstance(item, tuple) and item[0] == "small":
                button = self._action_button(group, item[1], small=True)
            elif isinstance(item, tuple):
                button = self._menu_button(group, *item)
            else:
                button = self._action_button(group, item)
            if button.property("ribbonSize") == "large":
                column = None
                row.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
                continue
            if column is None or column.count() >= SMALL_PER_COLUMN:
                column = QVBoxLayout()
                column.setSpacing(0)
                column.setContentsMargins(0, 0, 0, 0)
                column.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
                row.addLayout(column)
            column.addWidget(button, 0, Qt.AlignmentFlag.AlignLeft)
        row.addStretch(1)
        outer.addLayout(row, 1)

        label = QLabel(title, group)
        label.setObjectName("ribbonGroupTitle")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        outer.addWidget(label)

        layout = page.layout()
        layout.insertWidget(layout.count() - 1, group)

    def _action_button(self, parent: QWidget, action: QAction, small: bool = False) -> QToolButton:
        button = QToolButton(parent)
        button.setDefaultAction(action)
        button.setAutoRaise(True)
        # Ha az akció szövege később változik (pl. „build_venv.sh futtatása”), a gomb mérete is kövesse
        # (a QToolButton a mérettippjét csak setText()-re számolja újra)
        action.changed.connect(lambda b=button, a=action: (b.setText(a.text()), b.updateGeometry()))
        large = not small and not action.icon().isNull()
        if large:
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            button.setIconSize(LARGE_ICON)
            button.setMinimumWidth(56)
            button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)
        else:
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            button.setIconSize(SMALL_ICON)
            button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        button.setProperty("ribbonSize", "large" if large else "small")
        # A Visszavonás / Mégis listája (vagy más akció-menü) a gomb nyilán
        if action.menu() is not None:
            button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        return button

    def _menu_button(self, parent: QWidget, text: str, menu: QMenu, icon_action=None) -> QToolButton:
        """Lenyíló gomb egy almenühöz (pl. Láthatatlan karakterek ▾)."""
        button = QToolButton(parent)
        button.setText(f"{text} ▾")
        button.setMenu(menu)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        button.setAutoRaise(True)
        if icon_action is not None and not icon_action.icon().isNull():
            button.setIcon(icon_action.icon())
            button.setIconSize(LARGE_ICON)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)
            button.setProperty("ribbonSize", "large")
        else:
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
            button.setProperty("ribbonSize", "small")
        return button

    # ------------------------------------------------------------ viselkedés

    def _on_tab_changed(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        if not self._expanded:
            self.set_expanded(True)
        self.tab_changed.emit(self.tabbar.tabText(index))

    @property
    def expanded(self) -> bool:
        return self._expanded

    def set_expanded(self, on: bool) -> None:
        """Összecsukva csak a fülsor látszik (dupla kattintás egy fülön, vagy fülváltás nyitja)."""
        self._expanded = on
        self.stack.setVisible(on)
        self.toggled.emit(on)
