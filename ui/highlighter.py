import re

from PySide6.QtGui import QFont, QSyntaxHighlighter, QTextCharFormat

from ui.theme import color, theme_signals

# Blokk-állapotok a többsoros (triple-quoted) stringekhez
STATE_NORMAL = 0
STATE_TRIPLE_DOUBLE = 1
STATE_TRIPLE_SINGLE = 2

TRIPLE_DELIMS = {STATE_TRIPLE_DOUBLE: '"""', STATE_TRIPLE_SINGLE: "'''"}

# Stringek és kommentek balról jobbra: ami előbb kezdődik, az nyer
# (így pl. egy stringen belüli "#" nem lesz komment).
TOKEN_RE = re.compile(
    r'(?P<triple>"""|\'\'\')'
    r'|(?P<string>"(?:[^"\\]|\\.)*"?|\'(?:[^\'\\]|\\.)*\'?)'
    r"|(?P<comment>#.*)"
)


class PythonHighlighter(QSyntaxHighlighter):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_rules()
        theme_signals.changed.connect(self._on_theme_changed)

    def _on_theme_changed(self):
        self._build_rules()
        self.rehighlight()

    def _build_rules(self):
        self.rules = []

        kw_format = QTextCharFormat()
        kw_format.setForeground(color("syntax-keyword"))
        kw_format.setFontWeight(QFont.Weight.Bold)
        keywords = [
            "and", "as", "assert", "async", "await", "break", "class",
            "continue", "def", "del", "elif", "else", "except", "False",
            "finally", "for", "from", "global", "if", "import", "in",
            "is", "lambda", "None", "nonlocal", "not", "or", "pass",
            "raise", "return", "True", "try", "while", "with", "yield",
        ]
        pattern = r"\b(?:" + "|".join(keywords) + r")\b"
        self.rules.append((re.compile(pattern), 0, kw_format))

        num_format = QTextCharFormat()
        num_format.setForeground(color("syntax-number"))
        self.rules.append((re.compile(r"\b[0-9]+(\.[0-9]+)?\b"), 0, num_format))

        # Csak a függvény/osztály nevét színezzük, a kulcsszó kék marad
        def_format = QTextCharFormat()
        def_format.setForeground(color("syntax-definition"))
        self.rules.append((re.compile(r"\b(?:def|class)\s+([A-Za-z_][A-Za-z0-9_]*)"), 1, def_format))

        self.str_format = QTextCharFormat()
        self.str_format.setForeground(color("syntax-string"))

        self.comment_format = QTextCharFormat()
        self.comment_format.setForeground(color("syntax-comment"))

    def highlightBlock(self, text: str):
        for pattern, group, fmt in self.rules:
            for match in pattern.finditer(text):
                start, end = match.span(group)
                self.setFormat(start, end - start, fmt)

        self._highlight_strings_and_comments(text)

    def _highlight_strings_and_comments(self, text: str):
        pos = 0
        state = self.previousBlockState()

        # Folytatódó többsoros string az előző sorból
        if state in TRIPLE_DELIMS:
            close = text.find(TRIPLE_DELIMS[state])
            if close == -1:
                self.setFormat(0, len(text), self.str_format)
                self.setCurrentBlockState(state)
                return
            pos = close + 3
            self.setFormat(0, pos, self.str_format)

        while True:
            match = TOKEN_RE.search(text, pos)
            if match is None:
                break
            start = match.start()

            if match.group("triple"):
                delim = match.group("triple")
                close = text.find(delim, match.end())
                if close == -1:
                    self.setFormat(start, len(text) - start, self.str_format)
                    new_state = STATE_TRIPLE_DOUBLE if delim == '"""' else STATE_TRIPLE_SINGLE
                    self.setCurrentBlockState(new_state)
                    return
                pos = close + 3
                self.setFormat(start, pos - start, self.str_format)
            elif match.group("string"):
                pos = match.end()
                self.setFormat(start, pos - start, self.str_format)
            else:
                self.setFormat(start, len(text) - start, self.comment_format)
                break

        self.setCurrentBlockState(STATE_NORMAL)


# --------------------------------------------------------------- Markdown

STATE_FENCE = 10  # ``` kódblokk belsejében

MD_HEADING = re.compile(r"^(#{1,6})\s.*$")
MD_QUOTE = re.compile(r"^\s*>.*$")
MD_LIST = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s")
MD_RULE = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")
MD_FENCE = re.compile(r"^\s*(```|~~~)")
MD_INLINE = re.compile(
    r"(?P<code>`[^`]+`)"
    r"|(?P<bold>\*\*[^*]+\*\*|__[^_]+__)"
    r"|(?P<italic>(?<![*\w])\*[^*\s][^*]*\*(?!\*)|(?<![_\w])_[^_\s][^_]*_(?!\w))"
    r"|(?P<link>!?\[[^\]]*\]\([^)]*\))"
)
MD_LINK_PARTS = re.compile(r"(!?\[[^\]]*\])(\([^)]*\))")


class MarkdownHighlighter(QSyntaxHighlighter):
    """Markdown-kiemelés (README.md és társai): címsorok, **félkövér**, *dőlt*, `kód`,
    idézet, felsorolásjel, hivatkozás, ``` kódblokk – a VSCode Markdown-nézetéhez hasonlóan."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_formats()
        theme_signals.changed.connect(self._on_theme_changed)

    def _on_theme_changed(self):
        self._build_formats()
        self.rehighlight()

    @staticmethod
    def _fmt(key: str, bold: bool = False, italic: bool = False, underline: bool = False) -> QTextCharFormat:
        fmt = QTextCharFormat()
        if key:
            fmt.setForeground(color(key))
        if bold:
            fmt.setFontWeight(QFont.Weight.Bold)
        fmt.setFontItalic(italic)
        fmt.setFontUnderline(underline)
        return fmt

    def _build_formats(self):
        self.heading = self._fmt("syntax-definition", bold=True)
        self.heading_mark = self._fmt("syntax-comment", bold=True)
        self.bold = self._fmt("", bold=True)
        self.italic = self._fmt("", italic=True)
        self.code = self._fmt("syntax-string")
        self.quote = self._fmt("syntax-comment", italic=True)
        self.list_mark = self._fmt("syntax-number", bold=True)
        self.rule = self._fmt("syntax-comment")
        self.link_text = self._fmt("syntax-keyword", underline=True)
        self.link_url = self._fmt("syntax-comment")
        self.fence = self._fmt("syntax-comment")

    def highlightBlock(self, text: str):
        in_fence = self.previousBlockState() == STATE_FENCE
        if MD_FENCE.match(text):
            self.setFormat(0, len(text), self.fence)
            self.setCurrentBlockState(0 if in_fence else STATE_FENCE)
            return
        if in_fence:
            self.setFormat(0, len(text), self.code)
            self.setCurrentBlockState(STATE_FENCE)
            return
        self.setCurrentBlockState(0)

        heading = MD_HEADING.match(text)
        if heading:
            self.setFormat(0, len(text), self.heading)
            self.setFormat(0, len(heading.group(1)), self.heading_mark)
            return
        if MD_RULE.match(text):
            self.setFormat(0, len(text), self.rule)
            return
        if MD_QUOTE.match(text):
            self.setFormat(0, len(text), self.quote)
        marker = MD_LIST.match(text)
        if marker:
            self.setFormat(0, marker.end(), self.list_mark)

        for match in MD_INLINE.finditer(text):
            start, end = match.span()
            kind = match.lastgroup
            if kind == "link":
                parts = MD_LINK_PARTS.match(match.group())
                if parts:
                    self.setFormat(start, len(parts.group(1)), self.link_text)
                    self.setFormat(start + len(parts.group(1)), len(parts.group(2)), self.link_url)
                continue
            fmt = {"code": self.code, "bold": self.bold, "italic": self.italic}[kind]
            if MD_QUOTE.match(text) and kind != "code":
                fmt = QTextCharFormat(fmt)
                fmt.merge(self.quote)
            self.setFormat(start, end - start, fmt)
