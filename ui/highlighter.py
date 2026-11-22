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
