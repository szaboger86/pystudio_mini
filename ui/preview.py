# ui/preview.py
# -------------

"""
Élő előnézet Markdown és HTML fájlokhoz (oldalsó panel a szerkesztő mellett).

- Megjelenítő: QtWebEngine (valódi böngészőmotor: HTML + CSS + JavaScript).
  Ha nem érhető el, a Qt beépített QTextBrowser-e (egyszerűbb HTML, Markdown).
- Markdown → HTML: a "markdown" Python-csomag (Debian: python3-markdown) a
  táblázat-, kódblokk- stb. kiterjesztésekkel; ha nincs telepítve, a Qt saját
  Markdown-olvasója (QTextDocument). A megjelenést a saját CSS adja.
- HTML: a fájl mappája az alap-URL, így a relatív CSS/kép/JS hivatkozások működnek.
- Linkek: a webes linkek a rendszer böngészőjében nyílnak, a helyi fájlok az
  IDE-ben (file_link_clicked jelzés) – az előnézet sosem navigál el.
"""

import re
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QTimer, QUrl, Signal
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import QLabel, QStackedWidget, QTextBrowser, QVBoxLayout, QWidget

from ui.desktop import open_url
from ui.theme import is_dark, theme_signals

MARKDOWN_SUFFIXES = {".md", ".markdown", ".mdown", ".mkd"}
HTML_SUFFIXES = {".html", ".htm", ".xhtml"}

try:  # a WebEngine nehéz modul: csak itt, egy helyen töltjük be
    from PySide6.QtWebEngineCore import QWebEnginePage
    from PySide6.QtWebEngineWidgets import QWebEngineView

    HAS_WEBENGINE = True
except ImportError:  # pragma: no cover – tartalék út
    HAS_WEBENGINE = False


def preview_kind(path: Path | None) -> str | None:
    if path is None:
        return None
    suffix = path.suffix.lower()
    if suffix in MARKDOWN_SUFFIXES:
        return "markdown"
    if suffix in HTML_SUFFIXES:
        return "html"
    return None


def _markdown_css(dark: bool) -> str:
    fg, bg, muted, border, code_bg, link = (
        ("#e6e6e6", "#1d1f21", "#a0a0a0", "#3a3d41", "#2a2d31", "#4fb3f0")
        if dark
        else ("#1f2328", "#ffffff", "#59636e", "#d1d9e0", "#f2f4f6", "#0969da")
    )
    return f"""
body {{ font-family: "Noto Sans", "Segoe UI", sans-serif; font-size: 15px; line-height: 1.6;
       color: {fg}; background: {bg}; max-width: 860px; margin: 0 auto; padding: 20px 28px; }}
h1, h2 {{ border-bottom: 1px solid {border}; padding-bottom: .3em; }}
h1, h2, h3, h4 {{ margin-top: 1.4em; }}
a {{ color: {link}; text-decoration: none; }}
a:hover {{ text-decoration: underline; }}
code, pre {{ font-family: "JetBrains Mono", "Hack", "DejaVu Sans Mono", monospace; font-size: 13px; }}
code {{ background: {code_bg}; padding: .15em .35em; border-radius: 4px; }}
pre {{ background: {code_bg}; padding: 12px 14px; border-radius: 6px; overflow-x: auto; }}
pre code {{ background: transparent; padding: 0; }}
blockquote {{ color: {muted}; border-left: 4px solid {border}; margin: 0; padding: 0 1em; }}
table {{ border-collapse: collapse; }}
th, td {{ border: 1px solid {border}; padding: 6px 12px; }}
img {{ max-width: 100%; }}
hr {{ border: none; border-top: 1px solid {border}; }}
"""


_FENCE_RE = re.compile(r"^(```|~~~).*?^\1[ \t]*$", re.MULTILINE | re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
_STRIKE_RE = re.compile(r"~~(?=\S)(.+?)(?<=\S)~~")


def _strikethrough(text: str) -> str:
    """~~áthúzott~~ → <del> (a GitHub-féle bővítés; a "markdown" csomag alapból nem
    ismeri). Kódblokkban és `inline kódban` nem cserélünk."""

    def outside_code(segment: str) -> str:
        parts = _INLINE_CODE_RE.split(segment)
        codes = _INLINE_CODE_RE.findall(segment)
        out = []
        for i, part in enumerate(parts):
            out.append(_STRIKE_RE.sub(r"<del>\1</del>", part))
            if i < len(codes):
                out.append(codes[i])
        return "".join(out)

    result, last = [], 0
    for fence in _FENCE_RE.finditer(text):
        result.append(outside_code(text[last : fence.start()]))
        result.append(fence.group(0))
        last = fence.end()
    result.append(outside_code(text[last:]))
    return "".join(result)


def _markdown_body(text: str) -> str:
    try:
        import markdown
    except ImportError:
        # Tartalék: a Qt saját átalakítója (egyszerűbb, a kódblokkokat soronként tördeli)
        document = QTextDocument()
        document.setMarkdown(text)
        return document.toHtml()
    return markdown.markdown(
        _strikethrough(text),
        extensions=["extra", "sane_lists"],
        output_format="html",
    )


def markdown_to_html(text: str, dark: bool) -> str:
    body = _markdown_body(text)
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        f"<style>{_markdown_css(dark)}</style></head><body>"
        f"{body}</body></html>"
    )


if HAS_WEBENGINE:

    class _PreviewPage(QWebEnginePage):
        """Az előnézet nem navigál el: a linkkattintást mi kezeljük."""

        link_clicked = Signal(QUrl)

        def acceptNavigationRequest(self, url, nav_type, is_main_frame):
            if nav_type == QWebEnginePage.NavigationType.NavigationTypeLinkClicked:
                self.link_clicked.emit(url)
                return False
            return super().acceptNavigationRequest(url, nav_type, is_main_frame)


class PreviewPanel(QWidget):
    """Az aktuális szerkesztő Markdown / HTML tartalmának élő előnézete."""

    MIN_WIDTH = 240

    file_link_clicked = Signal(Path)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("previewPanel")
        self.setMinimumWidth(self.MIN_WIDTH)
        self._editor = None
        self._pending_scroll = None
        self._align_area = None

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(350)  # gépelés közben ne frissítsen minden leütésre
        self._timer.timeout.connect(self.refresh)

        self.placeholder = QLabel(
            "Nincs előnézet ehhez a fájltípushoz.\n\n"
            "Nyiss meg egy Markdown (.md) vagy HTML (.html) fájlt."
        )
        self.placeholder.setObjectName("previewPlaceholder")
        self.placeholder.setWordWrap(True)
        self.placeholder.setMargin(16)

        if HAS_WEBENGINE:
            self.view = QWebEngineView()
            page = _PreviewPage(self.view)
            page.link_clicked.connect(self._on_link)
            self.view.setPage(page)
            self.view.loadFinished.connect(self._restore_scroll)
        else:
            self.view = QTextBrowser()
            self.view.setOpenLinks(False)
            self.view.anchorClicked.connect(self._on_link)

        self.stack = QStackedWidget()
        self.stack.addWidget(self.placeholder)
        self.stack.addWidget(self.view)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.stack)

        if HAS_WEBENGINE:
            # A böngészőmotor felülete az első betöltéskor jön létre. Ha ez már a látható
            # ablakban történne, a Qt az egész ablakot újra létrehozná (eltűnik és újra
            # megnyílik) – ezért egy üres oldalt még az ablak megjelenése előtt betöltünk.
            self.view.setHtml("")

        theme_signals.changed.connect(self.refresh)

    # ----------------------------------------------------------- igazítás

    def align_top_to(self, area: QWidget) -> None:
        """A tartalom az area (a fülek alatti szerkesztőterület) tetejénél kezdődjön,
        ne a fülsor mellett. Követi a fülsor magasságát és az ütközéssáv megjelenését is."""
        self._align_area = area
        area.installEventFilter(self)
        self._align_top()

    def eventFilter(self, watched, event):
        if watched is self._align_area and event.type() in (QEvent.Type.Move, QEvent.Type.Resize):
            self._align_top()
        return super().eventFilter(watched, event)

    def _align_top(self):
        host = self.parentWidget()
        if self._align_area is None or host is None or not host.isAncestorOf(self._align_area):
            return
        top = max(0, self._align_area.mapTo(host, QPoint(0, 0)).y())
        self.layout().setContentsMargins(0, top, 0, 0)

    # ------------------------------------------------------------ követés

    def set_editor(self, editor) -> None:
        """A megjelenítendő szerkesztő (vagy None); a fülváltást a főablak jelzi."""
        if self._editor is editor:
            return
        if self._editor is not None:
            try:
                self._editor.textChanged.disconnect(self._schedule)
            except (RuntimeError, TypeError):
                pass
        self._editor = editor
        if editor is not None and preview_kind(editor.file_path):
            editor.textChanged.connect(self._schedule)
        self._pending_scroll = None
        self.refresh()

    def current_editor(self):
        return self._editor

    def _schedule(self):
        if self.isVisible():
            self._timer.start()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()  # elrejtve nem frissített, most pótoljuk

    # ---------------------------------------------------------- megjelenítés

    def refresh(self):
        editor = self._editor
        kind = preview_kind(editor.file_path) if editor is not None else None
        if kind is None or not self.isVisible():
            if kind is None:
                self.stack.setCurrentWidget(self.placeholder)
            return
        self.stack.setCurrentWidget(self.view)
        text = editor.toPlainText()
        base = QUrl.fromLocalFile(str(editor.file_path.parent) + "/")

        if kind == "markdown":
            html = markdown_to_html(text, is_dark())
        else:
            html = text

        if HAS_WEBENGINE:
            # A setHtml a görgetést az elejére tenné: elmentjük és betöltés után visszaállítjuk
            self._pending_scroll = self.view.page().scrollPosition()
            self.view.setHtml(html, base)
        else:
            bar = self.view.verticalScrollBar()
            position = bar.value()
            self.view.document().setBaseUrl(base)
            if kind == "markdown":
                self.view.setMarkdown(text)
            else:
                self.view.setHtml(text)
            bar.setValue(position)

    def _restore_scroll(self, _ok: bool):
        position = self._pending_scroll
        self._pending_scroll = None
        if position is not None and (position.x() or position.y()):
            self.view.page().runJavaScript(
                f"window.scrollTo({position.x():.0f}, {position.y():.0f});"
            )

    def _on_link(self, url: QUrl):
        if url.isLocalFile():
            path = Path(url.toLocalFile())
            if path.is_file():
                self.file_link_clicked.emit(path)
                return
        if url.scheme() in ("http", "https", "mailto"):
            open_url(url)
