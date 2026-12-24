"""Shell-kiemelés (.sh, .bash, sh / bash shebang) a szerkesztőhöz és az összehasonlító nézethez.

Színek: a többi kiemelővel közös syntax-* kulcsok (ui/theme.py) –
kulcsszó: félkövér | beépített parancs, függvénynév, --kapcsoló (dőlt): definíció színe |
$változó, ${…}, $(…) jelei és a számok: szám színe | "szöveg", 'szöveg', heredoc: string színe.

A shellben a szerkezetek egymásba ágyazhatók és több sorosak lehetnek, pl.
    X="$(cd "$(dirname "$0")" && pwd)"   # az idézőjelek nem egymást zárják
ezért a sorelemző (scan_line) vermet vezet. A sor végi állapot egy tuple; a Qt blokk-állapota
csak egész szám lehet, ezért az állapotokat sorszámozzuk (ShellHighlighter._states).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import NamedTuple

from PySide6.QtGui import QFont, QSyntaxHighlighter, QTextCharFormat

from ui.theme import color, theme_signals

SHELL_SUFFIXES = (".sh", ".bash")
SHEBANG = re.compile(r"#!\s*(?:\S*/)?(?:env\s+(?:-\S+\s+)*(?:\S*/)?)?(?:ba|da)?sh(?:\s|$)")


def is_shell(path: str | Path, text: str | None = None) -> bool:
    """Shell-szkript-e: kiterjesztés alapján, kiterjesztés nélkül a shebang dönt.
    text: a fájl tartalma, ha már megvan (pl. egy régi git-változat); None = a lemezről."""
    path = Path(path)
    if path.suffix:
        return path.suffix.lower() in SHELL_SUFFIXES
    if text is None:
        try:
            with path.open("rb") as file:
                text = file.read(200).decode("utf-8", errors="replace")
        except OSError:
            return False
    return SHEBANG.match(text) is not None


# --------------------------------------------------------------- sorelemző

BLOCK_KEYWORDS = {"if", "then", "elif", "else", "while", "until", "do", "time", "!", "{"}  # utána parancs jön
KEYWORDS = BLOCK_KEYWORDS | {
    "fi", "for", "done", "case", "esac", "select", "function", "coproc", "}", "[[",
}
DECLARE = {"declare", "export", "local", "readonly", "typeset"}
BUILTINS = DECLARE | {
    ".", ":", "[", "alias", "bg", "break", "builtin", "cd", "command", "continue", "dirs", "disown",
    "echo", "enable", "eval", "exec", "exit", "false", "fg", "getopts", "hash", "help", "history",
    "jobs", "kill", "let", "logout", "mapfile", "popd", "printf", "pushd", "pwd", "read", "readarray",
    "return", "set", "shift", "shopt", "source", "suspend", "test", "times", "trap", "true", "type",
    "ulimit", "umask", "unalias", "unset", "wait",
}

# Hol tartunk a parancson belül (mode)
CMD = "cmd"  # parancsnév vagy kulcsszó jöhet
ARG = "arg"  # paraméterek
DECL = "decl"  # export / local … után: NÉV=érték párok
VALUE = "value"  # NÉV= után az érték; szóköz után újra CMD
DECL_VALUE = "decl-value"  # ugyanez export / local után
FOR = "for"  # for / select után, az „in” előtt
CASE = "case"  # case után, az „in” előtt
FUNC = "func"  # function után a név

# Verem-elemek: (fajta, a külső mode). Fajták: "$(" "(" "((" "p" (zárójel számolásban)
# "list" (tömb, minta) "case" "`" "{" (${…}) '"' "'" "$'"
CODE_FRAMES = {"$(", "(", "list", "case", "`"}
HEREDOC = "heredoc"

WORD = re.compile(r"[^\s;&|()<>\"'`$\\]+")
ASSIGN = re.compile(r"[A-Za-z_]\w*(?:\[[^\]]*\])?\+?=")
FUNCTION = re.compile(r"([^\s;&|()<>\"'`$\\=]+)\s*\(\s*\)")
OPTION = re.compile(r"--?[A-Za-z0-9?][\w-]*|\+[A-Za-z]+$")
NUMBER = re.compile(r"\d+$")
VARIABLE = re.compile(r"\$(?:[A-Za-z_]\w*|[0-9@*#?$!-])")
BRACE_VARIABLE = re.compile(r"\$\{[#!]?(?:\w+|[@*#?$!-])?")
HEREDOC_START = re.compile(r"<<(-?)[ \t]*((?:\"[^\"]*\"|'[^']*'|\\.|[^\s\"'\\;&|<>()`])+)")
REDIRECT = re.compile(r"&>>?|<<<|<>|[<>]&|>>|>\||<(?![<(])|>(?!\()")
ARITH_NUMBER = re.compile(r"\b\d[\w#]*")
CLOSED_SINGLE = re.compile(r"'[^'}]*'")
# Összefésülési ütközés jelei: nem heredoc (<<), nem átirányítás
CONFLICT = re.compile(r"(?:<{7}|\|{7}|>{7})(?: .*)?$|={7}$")


class Heredoc(NamedTuple):
    delimiter: str
    strip_tabs: bool  # <<-EOF
    expand: bool  # idézőjeles határolónál ('EOF') nincs változó-behelyettesítés


class State(NamedTuple):
    stack: tuple[tuple[str, str], ...] = ()
    mode: str = CMD
    heredocs: tuple[Heredoc, ...] = ()  # megkezdett vagy a következő sorban kezdődő heredocok
    body: tuple[tuple[str, str], ...] | None = None  # heredoc szövegében: az ottani verem


Span = tuple[int, int, str]  # kezdet, vég, formátum neve


def scan_line(text: str, state: State) -> tuple[list[Span], State]:
    """Egy sor elemzése: a színezendő részek (a később jövő felülírja a korábbit) és az új állapot."""
    if CONFLICT.match(text):
        return [(0, len(text), "conflict")], state

    if state.body is not None:
        doc = state.heredocs[0]
        if (text.lstrip("\t") if doc.strip_tabs else text) == doc.delimiter:
            rest = state.heredocs[1:]
            return [(0, len(text), "delimiter")], state._replace(
                heredocs=rest, body=((HEREDOC, ARG),) if rest else None
            )
        if not doc.expand:
            return [(0, len(text), "string")], state
        line = _Line(text, state.body, ARG)
        line.run()
        return line.spans, state._replace(body=tuple(line.stack))

    line = _Line(text, state.stack, state.mode)
    line.run()
    heredocs = state.heredocs + tuple(line.heredocs)
    mode = line.mode
    if not line.continued and line.in_code():
        mode = ARG if line.top() == "list" else CMD
    body = ((HEREDOC, ARG),) if heredocs and not line.continued else None
    return line.spans, State(tuple(line.stack), mode, heredocs, body)


class _Line:
    def __init__(self, text: str, stack: tuple[tuple[str, str], ...], mode: str):
        self.text = text
        self.stack = list(stack)
        self.mode = mode
        self.pos = 0
        self.spans: list[Span] = []
        self.heredocs: list[Heredoc] = []
        self.continued = False  # a sor végi \ miatt a parancs a következő sorban folytatódik

    # ---------------------------------------------------------- segédek

    def top(self) -> str:
        return self.stack[-1][0] if self.stack else ""

    def in_code(self) -> bool:
        return not self.stack or self.top() in CODE_FRAMES

    def mark(self, end: int, name: str) -> None:
        """A pos-tól end-ig tartó rész színezése és átlépése."""
        end = min(end, len(self.text))
        self.spans.append((self.pos, end, name))
        self.pos = end

    def push(self, kind: str, inner_mode: str | None = None) -> None:
        self.stack.append((kind, self.mode))
        if inner_mode is not None:
            self.mode = inner_mode

    def pop(self) -> None:
        self.mode = self.stack.pop()[1]

    def run(self) -> None:
        while self.pos < len(self.text):
            kind = self.top()
            if kind in ("'", "$'"):
                self.single_quoted(kind)
            elif kind in ('"', HEREDOC):
                self.double_quoted(kind)
            elif kind == "{":
                self.braces()
            elif kind in ("((", "p"):
                self.arithmetic(kind)
            else:
                self.code()

    # ------------------------------------------------- idézőjelek, $…

    def single_quoted(self, kind: str) -> None:
        pattern = r"(?:[^'\\]|\\.?)*" if kind == "$'" else r"[^']*"
        end = re.compile(pattern).match(self.text, self.pos).end()
        if end < len(self.text):
            end += 1
            self.pop()
        self.mark(end, "string")

    def double_quoted(self, kind: str) -> None:
        text, char = self.text, self.text[self.pos]
        if char == '"' and kind == '"':
            self.mark(self.pos + 1, "string")
            self.pop()
        elif char == "\\":
            self.mark(self.pos + 2, "string")
        elif char == "`":
            self.backtick()
        elif char == "$" and self.dollar():
            pass
        else:
            end = self.pos + 1
            while end < len(text) and text[end] not in '"\\`$':
                end += 1
            self.mark(end, "string")

    def backtick(self) -> None:
        if any(kind == "`" for kind, _mode in self.stack):
            while self.top() != "`":
                self.pop()
            self.pop()
            self.mark(self.pos + 1, "variable")
        else:
            self.mark(self.pos + 1, "variable")
            self.push("`", CMD)

    def dollar(self) -> bool:
        """$NÉV, ${…}, $(…), $((…)); False: magában álló $ jel."""
        text, pos = self.text, self.pos
        if text.startswith("$((", pos) and "))" in text[pos:]:
            self.mark(pos + 3, "variable")
            self.push("((")
        elif text.startswith("$(", pos):
            self.mark(pos + 2, "variable")
            self.push("$(", CMD)
        elif text.startswith("${", pos):
            self.mark(BRACE_VARIABLE.match(text, pos).end(), "variable")
            self.push("{")
        elif match := VARIABLE.match(text, pos):
            self.mark(match.end(), "variable")
        else:
            return False
        return True

    def braces(self) -> None:
        """${VAR…} belseje: a # itt minta (${VAR#minta}), nem megjegyzés."""
        char = self.text[self.pos]
        if char == "}":
            self.mark(self.pos + 1, "variable")
            self.pop()
        elif char == "\\":
            self.mark(self.pos + 2, "variable")
        elif char == '"':
            self.mark(self.pos + 1, "string")
            self.push('"')
        elif char == "'":
            self.brace_apostrophe()
        elif char == "`":
            self.backtick()
        elif char != "$" or not self.dollar():
            self.mark(self.pos + 1, "variable")

    def brace_apostrophe(self) -> None:
        # "${X:-it's}": idézőjelen belül az aposztróf sima betű, hacsak nincs párja
        outer = next((kind for kind, _mode in reversed(self.stack) if kind != "{"), "")
        if outer not in ('"', HEREDOC):
            self.mark(self.pos + 1, "string")
            self.push("'")
        elif match := CLOSED_SINGLE.match(self.text, self.pos):
            self.mark(match.end(), "string")
        else:
            self.mark(self.pos + 1, "variable")

    def arithmetic(self, kind: str) -> None:
        """$((…)) és ((…)): a << itt léptetés, a # számrendszer (16#ff)."""
        text, char = self.text, self.text[self.pos]
        if kind == "((" and text.startswith("))", self.pos):
            self.mark(self.pos + 2, "variable")
            self.pop()
        elif char == ")" and kind == "p":
            self.pos += 1
            self.pop()
        elif char == "(":
            self.pos += 1
            self.push("p")
        elif char in "\"'":
            self.mark(self.pos + 1, "string")
            self.push(char)
        elif char == "`":
            self.backtick()
        elif char == "$" and self.dollar():
            pass
        elif match := ARITH_NUMBER.match(text, self.pos):
            self.mark(match.end(), "number")
        else:
            self.pos += 1

    # ------------------------------------------------------------- kód

    def code(self) -> None:
        text, pos, char = self.text, self.pos, self.text[self.pos]
        word_start = pos == 0 or text[pos - 1] in " \t;&|()<>`"

        if char.isspace():
            self.mode = {VALUE: CMD, DECL_VALUE: DECL}.get(self.mode, self.mode)
            self.pos += 1
        elif char == "#" and word_start:
            end = text.find("`", pos) if self.top() == "`" else -1
            self.mark(len(text) if end == -1 else end, "comment")
        elif char == "\\":
            self.continued = pos == len(text) - 1
            self.pos += 2
            if not self.continued:
                self.begin_word(word_start)
        elif char in "\"'":
            self.begin_word(word_start)
            self.mark(pos + 1, "string")
            self.push(char)
        elif char == "`":
            self.begin_word(word_start)
            self.backtick()
        elif char == "$":
            self.begin_word(word_start)
            if text.startswith(("$'", '$"'), pos):
                self.mark(pos + 2, "string")
                self.push("$'" if text[pos + 1] == "'" else '"')
            elif not self.dollar():
                self.pos += 1
        elif char in ";&|()<>":
            self.operator(char, word_start)
        else:
            self.word(WORD.match(text, pos).group(), word_start)

    def begin_word(self, word_start: bool) -> None:
        """Idézőjellel vagy $-ral kezdődő szó: ha itt parancs jöhetett, ez volt az."""
        if word_start and self.mode == CMD:
            self.mode = ARG

    def operator(self, char: str, word_start: bool) -> None:
        text, pos = self.text, self.pos
        if match := REDIRECT.match(text, pos):
            self.pos = match.end()
            return
        if text.startswith("<<", pos):
            match = HEREDOC_START.match(text, pos)
            if match is None:
                self.pos += 2
                return
            raw = match.group(2)
            delimiter = re.sub(r"\\(.)|[\"']", r"\1", raw)
            self.heredocs.append(Heredoc(delimiter, bool(match.group(1)), raw == delimiter))
            self.pos = match.start(2)
            self.mark(match.end(), "delimiter")
            return
        if char in "<>":  # <(parancs), >(parancs)
            self.mark(pos + 2, "variable")
            self.push("$(", CMD)
        elif char == "(":
            # Számolás csak akkor, ha a )) is ebben a sorban van – különben két alhéj: ((a; b) | c)
            if text.startswith("((", pos) and self.mode in (CMD, FOR) and "))" in text[pos:]:
                self.mark(pos + 2, "variable")
                self.push("((")
                return
            self.pos += 1
            # Szóhoz tapadó zárójel: tömb=(…), !(minta|minta), =~ ^(a|b)
            if word_start:
                self.push("(", CMD)
            else:
                self.push("list", ARG)
        elif char == ")":
            kind = self.top()
            if kind == "$(":
                self.mark(pos + 1, "variable")
                self.pop()
            else:
                self.pos += 1
                if kind in ("(", "list"):
                    self.pop()
                elif kind == "case":  # a minta vége: „-h|--help)”
                    self.mode = CMD
        else:  # ; & |
            self.pos += 1
            if self.top() != "list":
                self.mode = CMD

    def word(self, word: str, word_start: bool) -> None:
        end = self.pos + len(word)
        if not word_start:
            self.pos = end
            return
        mode = self.mode

        if mode in (CMD, DECL) and (match := ASSIGN.match(self.text, self.pos)):
            self.mark(match.end() - (2 if match.group().endswith("+=") else 1), "variable")
            self.pos = match.end()
            self.mode = VALUE if mode == CMD else DECL_VALUE
            return
        if mode == FUNC:
            self.mark(end, "function")
            self.mode = ARG if self.text[end:].lstrip().startswith("(") else CMD
            if match := re.compile(r"\s*\(\s*\)").match(self.text, end):
                self.pos = match.end()
                self.mode = CMD
            return
        if mode in (FOR, CASE) and word == "in":
            self.mark(end, "keyword")
            self.mode = CMD if mode == CASE else ARG
            return
        if mode == CMD and self.command(word, end):
            return
        if word == "]]":
            self.mark(end, "keyword")
        elif match := OPTION.match(word):
            self.mark(self.pos + match.end(), "option")
        elif NUMBER.match(word):
            self.mark(end, "number")
        self.pos = end

    def command(self, word: str, end: int) -> bool:
        """Parancshelyen álló szó; True, ha színezve lett."""
        in_case = self.top() == "case"
        # case-minta („if)”, „start)”) nem kulcsszó – az esac viszont $(case … esac) végén is az
        if in_case and word != "esac" and self.text[end:].lstrip().startswith(")"):
            return False
        if match := FUNCTION.match(self.text, self.pos):
            self.mark(match.end(1), "function")
            self.pos = match.end()
            return True
        if word in KEYWORDS:
            self.mark(end, "keyword")
            if word == "case":
                self.push("case", CASE)
            elif word == "esac":
                if in_case:
                    self.stack.pop()
                self.mode = ARG
            elif word in ("for", "select"):
                self.mode = FOR
            elif word == "function":
                self.mode = FUNC
            elif word not in BLOCK_KEYWORDS:
                self.mode = ARG
            return True
        self.mode = DECL if word in DECLARE else ARG
        if word in BUILTINS:
            self.mark(end, "builtin")
            return True
        return False


# --------------------------------------------------------------- kiemelő


class ShellHighlighter(QSyntaxHighlighter):
    """Shell-kiemelés. A gutter a sorok elején álló, nem a fájlhoz tartozó karakterek száma
    (sorszám az összehasonlító nézetben, ui/commit_view.py); az ennél rövidebb sor
    kitöltősor: nem színezzük, és az állapot (pl. nyitott heredoc) átmegy rajta."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.gutter = 0
        self.enabled = True
        self._states: list[State] = [State()]
        self._numbers: dict[State, int] = {State(): 0}
        self._build_formats()
        theme_signals.changed.connect(self._on_theme_changed)

    def _on_theme_changed(self):
        self._build_formats()
        self.rehighlight()

    @staticmethod
    def _fmt(key: str, bold: bool = False, italic: bool = False) -> QTextCharFormat:
        fmt = QTextCharFormat()
        fmt.setForeground(color(key))
        if bold:
            fmt.setFontWeight(QFont.Weight.Bold)
        fmt.setFontItalic(italic)
        return fmt

    def _build_formats(self):
        self.formats = {
            "keyword": self._fmt("syntax-keyword", bold=True),
            "builtin": self._fmt("syntax-definition"),
            "function": self._fmt("syntax-definition", bold=True),
            "option": self._fmt("syntax-definition", italic=True),
            "variable": self._fmt("syntax-number"),
            "number": self._fmt("syntax-number"),
            "string": self._fmt("syntax-string"),
            "delimiter": self._fmt("syntax-string", bold=True),
            "comment": self._fmt("syntax-comment"),
            "conflict": self._fmt("syntax-keyword", bold=True),
        }

    def highlightBlock(self, text: str):
        if not self.enabled:
            return
        previous = max(self.previousBlockState(), 0)
        if len(text) < self.gutter:
            self.setCurrentBlockState(previous)
            return
        spans, state = scan_line(text[self.gutter:], self._states[previous])

        # A Qt UTF-16 egységekben számol: egy 😀 ott két karakter
        wide = [i for i, char in enumerate(text) if ord(char) > 0xFFFF]
        for start, end, name in spans:
            start, end = start + self.gutter, end + self.gutter
            if wide:
                start += sum(i < start for i in wide)
                end += sum(i < end for i in wide)
            self.setFormat(start, end - start, self.formats[name])

        if state not in self._numbers:
            self._numbers[state] = len(self._states)
            self._states.append(state)
        self.setCurrentBlockState(self._numbers[state])
