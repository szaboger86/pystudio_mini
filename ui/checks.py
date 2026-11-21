# ui/checks.py
# ------------

"""
A Python saját ellenőrzése (a Problémák panel "Python" csoportja).

A beépített compile() fut a szerkesztő tartalmán – külső eszköz nélkül, helyben:
  - SyntaxError / IndentationError / TabError → hiba (piros)
  - SyntaxWarning (pl. érvénytelen escape: "\\d") → figyelmeztetés (sárga)

Típusellenőrzés (Pylance-szerű) ehhez külső program kellene (pyright / mypy);
a Problémák panel csoportos szerkezete úgy készült, hogy később egy újabb
forrásként (source) beköthető legyen.
"""

import warnings


def _item(kind: str, message: str, severity: str, row: int, col: int, end_row: int, end_col: int):
    return {
        "source": "python",
        "code": kind,
        # "level", nem "severity": a Ruff JSON-ja is ad "severity" mezőt (mindig "error"),
        # a kettő ne keveredjen
        "level": severity,
        "message": message,
        "location": {"row": max(1, row), "column": max(1, col)},
        "end_location": {"row": max(1, end_row), "column": max(1, end_col)},
    }


def python_check(text: str, filename: str) -> list[dict]:
    items: list[dict] = []
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            compile(text, filename, "exec", dont_inherit=True)
        except SyntaxError as exc:  # IndentationError és TabError is ide tartozik
            row = exc.lineno or 1
            col = exc.offset or 1
            end_row = getattr(exc, "end_lineno", None) or row
            end_col = getattr(exc, "end_offset", None) or col + 1
            if (end_row, end_col) <= (row, col):
                end_row, end_col = row, col + 1
            items.append(_item(type(exc).__name__, exc.msg, "error", row, col, end_row, end_col))
        except ValueError as exc:  # pl. NUL bájt a forrásban
            items.append(_item("ValueError", str(exc), "error", 1, 1, 1, 2))

    for warning in caught:
        if issubclass(warning.category, SyntaxWarning):
            row = warning.lineno or 1
            items.append(
                _item("SyntaxWarning", str(warning.message), "warning", row, 1, row, 2)
            )
    return items
