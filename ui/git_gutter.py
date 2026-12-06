"""Git-jelzés a sorszámoknál (gutter), a VSCode mintájára.

A szerkesztő szövegét (a még nem mentett változásokkal együtt) az utolsó commit
(HEAD) változatához hasonlítjuk:
    - új sor        → zöld csík
    - módosított    → kék csík
    - törölt sor(ok) → piros háromszög a két megmaradt sor határán

A számítás a Python difflib-jével, helyben fut (gépelési szünetben); a HEAD-változatot
csak megnyitáskor és commit / ágváltás után kérjük le a gittől (git show HEAD:<fájl>).
Követetlen (még soha nem commitolt) fájlnál és git repón kívül nincs jelzés.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from pathlib import Path

from ui.git import find_repo_root, run_git

ADDED = "added"
MODIFIED = "modified"
# A VSCode gutter-színei: világos és sötét szerkesztőn is jól látszanak
COLORS = {ADDED: "#48985D", MODIFIED: "#2090D3", "deleted": "#E51400"}


@dataclass
class GutterMarks:
    # 0-tól számozott sor → ADDED / MODIFIED
    lines: dict[int, str] = field(default_factory=dict)
    # Módosított sor → a régi (HEAD-beli) sorok, amelyek helyére került (tipphez)
    old_text: dict[int, list[str]] = field(default_factory=dict)
    # Törlés: a sor, amely ELÉ esik a törölt rész (len(sorok) = a fájl végén) → törölt sorok
    deleted: dict[int, list[str]] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return bool(self.lines or self.deleted)


def head_text(path: Path) -> str | None:
    """A fájl tartalma az utolsó commitban ("\\n" sorvégekkel); None: nincs git repó,
    nincs még commit, vagy a fájl nincs a commitban (követetlen)."""
    root = find_repo_root(path.parent)
    if root is None:
        return None
    try:
        rel = path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None
    ok, out = run_git(root, "show", f"HEAD:{rel}", strip=False)
    if not ok:
        return None
    return out.replace("\r\n", "\n").replace("\r", "\n")


def compute(base: str | None, current: str) -> GutterMarks:
    """A jelzések a HEAD-változat (base) és a szerkesztő szövege között."""
    marks = GutterMarks()
    if base is None or base == current:
        return marks
    old = base.split("\n")
    new = current.split("\n")
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "insert":
            for j in range(j1, j2):
                marks.lines[j] = ADDED
        elif tag == "replace":
            for j in range(j1, j2):
                marks.lines[j] = MODIFIED
                marks.old_text[j] = old[i1:i2]
        elif tag == "delete":
            marks.deleted[j1] = old[i1:i2]
    return marks


def tooltip(marks: GutterMarks, line: int, limit: int = 12) -> str | None:
    """Rámutatáskor: mi volt ott az utolsó commitban."""

    def shown(lines: list[str]) -> str:
        cut = lines[:limit]
        text = "\n".join(f"  {line_text}" for line_text in cut)
        return text + (f"\n  … (+{len(lines) - limit} sor)" if len(lines) > limit else "")

    parts = []
    kind = marks.lines.get(line)
    if kind == ADDED:
        parts.append("Új sor – még nincs commitolva")
    elif kind == MODIFIED:
        parts.append("Módosítva – az utolsó commitban ez volt:\n" + shown(marks.old_text.get(line, [])))
    for at in (line, line + 1):
        if at in marks.deleted:
            removed = marks.deleted[at]
            parts.append(f"Törölve {len(removed)} sor – az utolsó commitban:\n" + shown(removed))
            break
    return "\n\n".join(parts) if parts else None
