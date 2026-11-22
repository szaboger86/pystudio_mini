"""Kétsoros fülek: felül a fájlnév, alatta halványan a projekt (és almappa)."""

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPalette
from PySide6.QtWidgets import (
    QStyle,
    QStyleOptionTab,
    QStylePainter,
    QTabBar,
    QTabWidget,
)


class ProjectTabBar(QTabBar):
    def _small_font(self):
        font = self.font()
        font.setPointSizeF(max(6.0, font.pointSizeF() * 0.82))
        return font

    def tabSizeHint(self, index):
        size = super().tabSizeHint(index)
        main_fm = self.fontMetrics()
        small_fm = QFontMetrics(self._small_font())
        sub = self.tabData(index) or ""
        extra = small_fm.horizontalAdvance(sub) - main_fm.horizontalAdvance(self.tabText(index))
        if extra > 0:
            size.setWidth(size.width() + extra)
        size.setHeight(max(size.height(), main_fm.height() + small_fm.height() + 12))
        return size

    def paintEvent(self, _event):
        painter = QStylePainter(self)
        small_font = self._small_font()
        for i in range(self.count()):
            opt = QStyleOptionTab()
            self.initStyleOption(opt, i)
            title = opt.text
            opt.text = ""
            painter.drawControl(QStyle.ControlElement.CE_TabBarTab, opt)

            rect = self.style().subElementRect(QStyle.SubElement.SE_TabBarTabText, opt, self)
            half = rect.height() // 2
            top = QRect(rect.left(), rect.top(), rect.width(), half)
            bottom = QRect(rect.left(), rect.top() + half, rect.width(), rect.height() - half)

            # Törölt fájl (VSCode-szerűen): áthúzott, piros fájlnév
            widget = self.parentWidget().widget(i) if self.parentWidget() else None
            missing = getattr(widget, "file_missing", False)
            font = self.font()
            font.setStrikeOut(missing)
            color = QColor("#E5534B") if missing else opt.palette.color(QPalette.ColorRole.WindowText)
            painter.setPen(color)
            painter.setFont(font)
            text = self.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, top.width())
            painter.drawText(top, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom, text)

            sub = self.tabData(i) or ""
            if sub:
                dim = opt.palette.color(QPalette.ColorRole.PlaceholderText)
                painter.setPen(dim)
                painter.setFont(small_font)
                fm = painter.fontMetrics()
                sub = fm.elidedText(sub, Qt.TextElideMode.ElideLeft, bottom.width())
                painter.drawText(
                    bottom, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, sub
                )


class ProjectTabWidget(QTabWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setTabBar(ProjectTabBar(self))
        self.setTabsClosable(True)
        self.setMovable(True)
        self.setDocumentMode(True)
