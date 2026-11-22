# ui/git_ops.py
# -------------

"""
Git-műveletek a Git panelhez – kizárólag HELYI műveletek (nincs push / fetch / pull).

  - changes():        a munkamappa változásai (módosított, új, törölt, átnevezett)
  - commit():         a kijelölt fájlok commitolása
  - snapshot():       gyors pillanatkép (minden változás egy "WIP:" commitban)
  - history():        az aktuális ág commitjai
  - branch_path():    a dev → preview → main út (hány commit vár a következő szintre)
  - revert / restore_file / reset_to: visszaállítások; a reset előtt mindig
    mentő ág készül (mentes/<ág>-<időpont>), így semmi nem vész el
  - switch / stash_and_switch / migrate_and_switch / force_switch: ágváltás
    nem commitolt változásokkal (VSCode: Stash & Checkout, Migrate Changes,
    Force Checkout); find_stash / stash_pop: a félretett munka visszahozása
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from ui.git import run_git

# A szokásos fejlesztési út: amelyik ág létezik ezek közül, az kerül az útba
FLOW = ("dev", "preview", "main")
STATUS_LABELS = {
    "M": "módosított", "A": "új (hozzáadva)", "D": "törölt", "R": "átnevezett",
    "C": "másolt", "?": "új (nem követett)", "U": "ütközés", "T": "típusváltás",
}


@dataclass
class Change:
    path: str          # a repóhoz relatív útvonal
    status: str        # M / A / D / R / ? / U …
    old_path: str = ""  # átnevezésnél a régi név

    @property
    def label(self) -> str:
        return STATUS_LABELS.get(self.status, self.status)


@dataclass
class CommitInfo:
    sha: str
    short: str
    subject: str
    when: str          # emberi formában: "2 órája"
    author: str
    refs: str          # ág- és címkenevek (pl. "HEAD -> dev, preview")


def changes(root: Path) -> list[Change]:
    ok, out = run_git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all", strip=False)
    if not ok:
        return []
    items: list[Change] = []
    parts = out.split("\0")
    i = 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if len(entry) < 4:
            continue
        index, worktree, path = entry[0], entry[1], entry[3:]
        status = "?" if index == "?" else ("U" if "U" in (index, worktree) else (index if index != " " else worktree))
        old = ""
        if index in ("R", "C") and i < len(parts):
            old = parts[i]
            i += 1
        items.append(Change(path, status, old))
    return sorted(items, key=lambda c: c.path.lower())


def commit(root: Path, message: str, paths: list[str]) -> tuple[bool, str]:
    """Csak a megadott fájlok kerülnek a commitba (a többi változás marad)."""
    if not paths:
        return False, "Nincs kijelölt fájl."
    ok, out = run_git(root, "add", "-A", "--", *paths)
    if not ok:
        return False, out
    return run_git(root, "commit", "-m", message, "--", *paths)


def snapshot(root: Path) -> tuple[bool, str]:
    """Gyors pillanatkép: minden változás egy commitba."""
    ok, out = run_git(root, "add", "-A")
    if not ok:
        return False, out
    stamp = time.strftime("%Y-%m-%d %H:%M")
    return run_git(root, "commit", "-m", f"WIP: pillanatkép {stamp}")


def human_time(timestamp: int, now: float | None = None) -> str:
    """Magyar relatív idő: "most", "5 perce", "2 órája", "tegnap", "3 napja", dátum."""
    now = time.time() if now is None else now
    seconds = max(0, int(now - timestamp))
    if seconds < 60:
        return "most"
    if seconds < 3600:
        return f"{seconds // 60} perce"
    if seconds < 86400:
        return f"{seconds // 3600} órája"
    days = seconds // 86400
    if days == 1:
        return "tegnap"
    if days < 7:
        return f"{days} napja"
    return time.strftime("%Y. %m. %d.", time.localtime(timestamp))


def history(root: Path, limit: int = 200) -> list[CommitInfo]:
    fmt = "%H%x1f%h%x1f%s%x1f%at%x1f%an%x1f%D"
    ok, out = run_git(root, "log", f"-n{limit}", f"--format={fmt}")
    if not ok:
        return []
    commits = []
    for line in out.splitlines():
        fields = line.split("\x1f")
        if len(fields) == 6:
            fields[3] = human_time(int(fields[3])) if fields[3].isdigit() else fields[3]
            commits.append(CommitInfo(*fields))
    return commits


def ahead_count(root: Path, source: str, target: str) -> int | None:
    """Hány commit van a source ágban, ami a target ágban még nincs."""
    ok, out = run_git(root, "rev-list", "--count", f"{target}..{source}")
    return int(out) if ok and out.isdigit() else None


def branch_path(root: Path, branches: list[str]) -> list[tuple[str, str, int | None]]:
    """A dev → preview → main út azon része, amelyik ág létezik:
    [(forrás, cél, várakozó commitok száma), …]."""
    present = [b for b in FLOW if b in branches]
    return [(a, b, ahead_count(root, a, b)) for a, b in pairwise(present)]


def commit_files(root: Path, sha: str) -> list[str]:
    ok, out = run_git(root, "show", "--name-only", "--format=", sha)
    return [line for line in out.splitlines() if line] if ok else []


def show(root: Path, sha: str) -> str:
    ok, out = run_git(root, "show", "--stat", "--patch", "--format=fuller", sha)
    return out if ok else f"Hiba: {out}"


def working_diff(root: Path, path: str) -> str:
    """Egy fájl nem commitolt változásai (új fájlnál a teljes tartalom)."""
    ok, out = run_git(root, "diff", "HEAD", "--", path)
    if ok and out:
        return out
    full = root / path
    if full.is_file():
        try:
            text = full.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        return f"Új fájl: {path}\n\n" + "\n".join("+" + line for line in text.splitlines())
    return out or "Nincs különbség."


def discard(root: Path, change: Change) -> tuple[bool, str]:
    """Egy fájl változásainak elvetése (új, nem követett fájlnál: törlés helyett hiba)."""
    if change.status == "?":
        return False, "Új, még nem követett fájl – ezt a projektfában a Kukába teheted."
    return run_git(root, "restore", "--staged", "--worktree", "--source=HEAD", "--", change.path)


def revert(root: Path, sha: str) -> tuple[bool, str]:
    """Egy commit visszavonása egy új commitban (semmi nem vész el)."""
    return run_git(root, "revert", "--no-edit", sha)


def restore_file(root: Path, sha: str, path: str) -> tuple[bool, str]:
    """Egy fájl visszaállítása egy commit állapotára (a munkamappába; utána commitolható)."""
    return run_git(root, "restore", f"--source={sha}", "--", path)


def new_branch_at(root: Path, name: str, sha: str) -> tuple[bool, str]:
    return run_git(root, "switch", "-c", name, sha)


def reset_to(root: Path, branch: str | None, sha: str) -> tuple[bool, str]:
    """Visszaállás egy commitra. Előtte: pillanatkép (ha van változás) és mentő ág a
    jelenlegi állapotra – így a "későbbi" commitok sem vesznek el."""
    if changes(root):
        ok, out = snapshot(root)
        if not ok:
            return False, f"A pillanatkép nem sikerült: {out}"
    backup = f"mentes/{branch or 'head'}-{time.strftime('%Y%m%d-%H%M%S')}"
    ok, out = run_git(root, "branch", backup)
    if not ok:
        return False, f"A mentő ág nem jött létre: {out}"
    ok, out = run_git(root, "reset", "--hard", sha)
    if not ok:
        return False, out
    return True, backup


# ------------------------------------------------------------------ ágváltás
#
# Fogalmak (a VSCode elnevezéseivel):
#   git switch         – ágváltás; a nem commitolt változások JÖNNEK az új ágra
#                        (ha nem ütköznek az ott lévő fájlokkal)
#   git stash          – "félretevő tároló": a változások elmentődnek, a munkamappa
#                        tiszta lesz; később visszahozhatók (git stash pop)
#   Stash & Checkout   – félretétel, aztán váltás
#   Migrate Changes    – félretétel, váltás, majd visszarakás az új ágon
#   Force Checkout     – váltás a változások eldobásával (itt biztonságból
#                        mégis stash-be kerülnek, így visszahozhatók)

STASH_LABEL = "PyStudio – félretéve: "
DISCARD_LABEL = "PyStudio – eldobva (Force Checkout): "


def switch(root: Path, branch: str) -> tuple[bool, str]:
    """Sikernél üres üzenet (a git a magával vitt fájlokat listázná ki), hibánál a git szövege."""
    ok, out = run_git(root, "switch", branch)
    return ok, "" if ok else out


def stash_push(root: Path, message: str) -> tuple[bool, str]:
    """Minden változás (a nem követett fájlokkal együtt) a stash-be."""
    return run_git(root, "stash", "push", "--include-untracked", "-m", message)


def find_stash(root: Path, branch: str) -> str | None:
    """A(z) <branch> ágon PyStudio által félretett stash hivatkozása (pl. stash@{0})."""
    ok, out = run_git(root, "stash", "list", "--format=%gd%x00%s")
    if not ok:
        return None
    for line in out.splitlines():
        ref, _, subject = line.partition("\0")
        if subject.endswith(STASH_LABEL + branch):
            return ref
    return None


def stash_pop(root: Path, ref: str) -> tuple[bool, str]:
    """Visszarakás; ütközésnél a git megtartja a stash-t, a fájlokba ütközésjelek kerülnek."""
    return run_git(root, "stash", "pop", ref)


def stash_and_switch(root: Path, current: str, branch: str, label: str = STASH_LABEL) -> tuple[bool, str]:
    """Stash & Checkout. Ha a váltás mégsem sikerül, a változások visszakerülnek."""
    if not changes(root):
        # Nincs mit félretenni (és így nem jön létre stash, amit tévedésből visszaraknánk)
        return switch(root, branch)
    ok, out = stash_push(root, label + current)
    if not ok:
        return False, f"A félretétel (git stash) nem sikerült:\n{out}"
    ok, out = switch(root, branch)
    if not ok:
        stash_pop(root, "stash@{0}")
        return False, out
    return True, ""


def migrate_and_switch(root: Path, current: str, branch: str) -> tuple[bool, str]:
    """Migrate Changes: stash → switch → stash pop. (True, üzenet): ütközésnél is
    átváltott, de az üzenet jelzi, hogy kézzel kell rendbe tenni."""
    if not changes(root):
        return switch(root, branch)
    ok, out = stash_and_switch(root, current, branch)
    if not ok:
        return False, out
    ok, out = stash_pop(root, "stash@{0}")
    if not ok:
        return True, (
            "Átváltottam, de a változások visszarakása (git stash pop) ütközött:\n"
            f"{out}\n\nAz ütköző fájlokban <<<<<<< / >>>>>>> jelek vannak; a félretett "
            "változat megmaradt a stash-ben."
        )
    return True, ""


def force_switch(root: Path, current: str, branch: str) -> tuple[bool, str]:
    """Force Checkout – de semmi nem vész el: a változások egy "eldobva" stash-be kerülnek."""
    return stash_and_switch(root, current, branch, label=DISCARD_LABEL)
