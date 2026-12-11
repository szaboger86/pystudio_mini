"""Sorvégek (LF / CRLF) felismerése és megőrzése.

A szerkesztő belül mindig "\\n"-nel dolgozik; megnyitáskor megjegyezzük, milyen sorvége
volt a fájlnak, és mentéskor azzal írjuk vissza. Így egy Windowson készült (CRLF) fájl
egyetlen betűjének átírása nem változtatja meg a fájl összes sorát a git szemében.
Vegyes sorvégnél a többségi változat nyer (mentéskor az egész fájl arra áll át).
"""

from pathlib import Path

LF = "\n"
CRLF = "\r\n"
NAMES = {LF: "LF", CRLF: "CRLF"}
DESCRIPTIONS = {LF: "LF – Linux, macOS", CRLF: "CRLF – Windows"}


def detect(raw: str) -> str:
    """A nyers (átalakítatlan) szöveg sorvége; sortörés nélküli fájlnál LF."""
    crlf = raw.count("\r\n")
    lf = raw.count("\n") - crlf
    return CRLF if crlf > lf else LF


def read(path: Path) -> tuple[str, str]:
    """(szöveg "\\n" sorvégekkel, eredeti sorvég). OSError / UnicodeDecodeError továbbmegy."""
    with open(path, encoding="utf-8", newline="") as handle:
        raw = handle.read()
    return raw.replace("\r\n", "\n").replace("\r", "\n"), detect(raw)


def write(path: Path, text: str, eol: str = LF) -> None:
    """A "\\n" sorvégű szöveg kiírása a megadott sorvéggel."""
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text.replace("\n", eol) if eol != LF else text)
