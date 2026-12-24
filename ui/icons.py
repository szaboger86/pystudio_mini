"""Saját SVG-ikonok – TARTALÉK.

Az eszköztár és a menük rendszertéma-ikonokat használnak (Breeze, sötétben
breeze-dark; lásd ui/color_scheme.py: themed_icon). Ezek az ikonok csak akkor
lépnek be, ha a rendszer ikontémája nem érhető el. SVG-sablonok, a színeket a
téma palettájából kapják ({fg} = szövegszín, {accent} = kiemelőszín).
"""

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap

from ui.theme import PALETTE

GREEN = "#27AE60"
RED = "#DA4453"

_STROKE = 'fill="none" stroke="{fg}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"'

SVG_ICONS: dict[str, str] = {
    "folder-open": f"""
        <path {_STROKE} d="M3 18.5V5.5h5.5l1.5 1.8H18v2.7"/>
        <path fill="none" stroke="{{accent}}" stroke-width="1.6" stroke-linejoin="round"
              d="M3 18.5 5.8 10h15.4l-2.8 8.5z"/>""",
    "document-open": f"""
        <path {_STROKE} d="M6 3h7.5L18 7.5V21H6z"/>
        <path {_STROKE} d="M13.5 3v4.5H18"/>
        <path fill="none" stroke="{{accent}}" stroke-width="1.6" stroke-linecap="round"
              d="M9 12h6M9 15h6M9 18h4"/>""",
    "document-save": f"""
        <path {_STROKE} d="M4 4h12.5L20 7.5V20H4z"/>
        <path {_STROKE} d="M8 4v4.5h7V4"/>
        <path fill="none" stroke="{{accent}}" stroke-width="1.6" stroke-linejoin="round"
              d="M7 20v-6h10v6"/>""",
    "undo": f"""
        <path {_STROKE} d="M9 14 4 9l5-5"/>
        <path fill="none" stroke="{{accent}}" stroke-width="1.6" stroke-linecap="round"
              d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/>""",
    "redo": f"""
        <path {_STROKE} d="m15 14 5-5-5-5"/>
        <path fill="none" stroke="{{accent}}" stroke-width="1.6" stroke-linecap="round"
              d="M20 9H9.5a5.5 5.5 0 0 0 0 11H13"/>""",
    "run": f"""<path fill="{GREEN}" d="M7 4.5 19.5 12 7 19.5z"/>""",
    "stop": f"""<rect x="6" y="6" width="12" height="12" rx="1.8" fill="{RED}"/>""",
    "terminal": f"""
        <rect {_STROKE} x="3" y="4.5" width="18" height="15" rx="2"/>
        <path fill="none" stroke="{{accent}}" stroke-width="1.6" stroke-linecap="round"
              stroke-linejoin="round" d="M7 9.5 10 12l-3 2.5M12 15h5"/>""",
    "settings": f"""
        <circle {_STROKE} cx="12" cy="12" r="6.2"/>
        <circle fill="none" stroke="{{accent}}" stroke-width="1.6" cx="12" cy="12" r="2.4"/>
        <path {_STROKE} d="M12 2.5v3.3M12 18.2v3.3M2.5 12h3.3M18.2 12h3.3M5.3 5.3l2.3 2.3M16.4 16.4l2.3 2.3M5.3 18.7l2.3-2.3M16.4 7.6l2.3-2.3"/>""",
    "format": f"""
        <path fill="none" stroke="{{accent}}" stroke-width="1.6" stroke-linejoin="round"
              d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/>
        <path {_STROKE} d="M18.5 15.5v5M16 18h5"/>""",
    "branch": f"""
        <circle {_STROKE} cx="7" cy="5.5" r="2"/>
        <circle {_STROKE} cx="7" cy="18.5" r="2"/>
        <circle fill="none" stroke="{{accent}}" stroke-width="1.6" cx="17" cy="7.5" r="2"/>
        <path {_STROKE} d="M7 7.5v9"/>
        <path fill="none" stroke="{{accent}}" stroke-width="1.6" stroke-linecap="round"
              d="M17 9.5c0 4.5-10 3-10 7"/>""",
    "tag": f"""
        <path {_STROKE} d="M3.5 4.5v7l9 9 8-8-9-9h-7z"/>
        <circle fill="none" stroke="{{accent}}" stroke-width="1.6" cx="8" cy="9" r="1.6"/>""",
    "python": f"""
        <path {_STROKE} d="M12 3c-4 0-4 1.5-4 3v2h4.5v1H6c-2 0-3 1.5-3 4s1 4 3 4h1.5v-2.5c0-1.5 1-2.5 2.5-2.5h4.5c1.4 0 2.5-1.1 2.5-2.5V6c0-1.5-1-3-5-3z"/>
        <path fill="none" stroke="{{accent}}" stroke-width="1.6" stroke-linejoin="round"
              d="M12 21c4 0 4-1.5 4-3v-2h-4.5v-1H18c2 0 3-1.5 3-4s-1-4-3-4h-1.5"/>""",
    "exit": f"""
        <path {_STROKE} d="M13 4H5v16h8"/>
        <path fill="none" stroke="{{accent}}" stroke-width="1.6" stroke-linecap="round"
              stroke-linejoin="round" d="M10 12h10M17 8.5 20.5 12 17 15.5"/>""",
}

_cache: dict[tuple[str, str, str], QIcon] = {}


def _render(svg: str, size: int) -> QPixmap:
    # Lusta import: ezek csak tartalék ikonok (ha nincs rendszer-ikontéma), a
    # QtSvg hiánya ne akadályozza a program indulását
    from PySide6.QtSvg import QSvgRenderer

    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()
    return pixmap


def icon(name: str) -> QIcon:
    """Az ikon az aktuális téma színeivel (témaváltás után újra kell kérni).
    Ha a QtSvg nem érhető el, üres ikont ad (a szöveg akkor is látszik)."""
    try:
        import PySide6.QtSvg  # noqa: F401
    except ImportError:
        return QIcon()
    fg = PALETTE.get("window-text", "#232629")
    accent = PALETTE.get("menu-header", "#2980B9")
    key = (name, fg, accent)
    if key not in _cache:
        body = SVG_ICONS[name].replace("{fg}", fg).replace("{accent}", accent)
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">{body}</svg>'
        result = QIcon()
        for size in (16, 22, 24, 32, 48, 64):
            result.addPixmap(_render(svg, size))
        _cache[key] = result
    return _cache[key]
