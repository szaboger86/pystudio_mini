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
  - merge_into_current / abort_merge: áthozás egy másik helyi ágból (git merge;
    távoli tárolónál ez lenne a pull); az app_version.py a célág sajátja marad
  - merge_into_other: átvitel a jelenlegi ágból egy másik helyi ágba, ágváltás nélkül
    (git merge-tree); pick_into_other: ugyanez kiválogatott commitokkal (cherry-pick); send_steps: a hátralévő út (dev → preview → main)
  - incoming_details / pick_commits: csak a kijelölt commitok áthozása (git cherry-pick)
  - operation / finish_operation / abort_operation: félbemaradt áthozás vagy kiválogatás
  - switch / stash_and_switch / migrate_and_switch / force_switch: ágváltás
    nem commitolt változásokkal (VSCode: Stash & Checkout, Migrate Changes,
    Force Checkout); find_stash / stash_pop: a félretett munka visszahozása
"""

from __future__ import annotations

import json
import re
import tempfile
import time
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from ui.git import local_branches, run_git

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
    message: str = ""  # a teljes üzenet (cím + leírás)

    @property
    def title(self) -> str:
        """Csak az üzenet első sora. (A subject – git %s – a leírást is hozzáfűzi, ha a
        cím után nincs üres sor.)"""
        lines = self.message.strip().splitlines()
        return lines[0].strip() if lines else self.subject

    @property
    def description(self) -> str:
        """Az üzenet a cím nélkül ("" = nincs leírás)."""
        return "\n".join(self.message.strip().splitlines()[1:]).strip()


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
    if is_merging(root):
        # Félbemaradt áthozás (merge) lezárása: a git itt nem enged részleges commitot
        return run_git(root, "commit", "-m", message)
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
    # --topo-order: ugyanaz a sorrend, amin a commit-gráf (ui/commit_graph.py) a sávokat kiosztja
    return _log(root, "--topo-order", f"-n{limit}")


def commit_info(root: Path, sha: str) -> CommitInfo | None:
    return next(iter(_log(root, "-n1", sha)), None)


def commits_between(root: Path, base: str, tip: str, limit: int = 1000) -> list[CommitInfo]:
    """A tip-ben megvan, a base-ben nincs (git log base..tip) – a legújabb elöl.
    Pl. commits_between(root, "origin/dev", "dev") = ami csak helyben van (↑)."""
    return _log(root, f"-n{limit}", f"{base}..{tip}")


def _log(root: Path, *args: str) -> list[CommitInfo]:
    # Az üzenet (%B) többsoros, ezért a commitokat "\x1e" választja el, nem a sorvég
    fmt = "%x1e%H%x1f%h%x1f%s%x1f%at%x1f%an%x1f%D%x1f%B"
    # strip=False: a "\x1f" a Pythonban szóköznek számít, így a strip() levágná az utolsó
    # sor üres %D mezőjének elválasztóját – és vele eltűnne a legrégebbi commit
    ok, out = run_git(root, "log", *args, f"--format={fmt}", strip=False)
    if not ok:
        return []
    commits = []
    for record in out.split("\x1e"):
        fields = record.split("\x1f", 6)
        if len(fields) == 7:
            fields[3] = human_time(int(fields[3])) if fields[3].isdigit() else fields[3]
            commits.append(CommitInfo(*fields))
    return commits


# Ágonként saját verziófájlok (verziószám, csatorna): az ezeket egyedül módosító commit
# nem „új munka” – az Áthozás számlálója és a kiválogató lista nem mutatja.
VERSION_FILES = frozenset({"app_version.py", "version_info.py"})


def new_work(root: Path, target: str, source: str) -> list[str] | None:
    """A source ág valódi új munkája a target-hez képest (SHA-k, a legújabb elöl). Kimarad:
    - aminek tartalomra azonos másolata már megvan a target-en (git --cherry-pick),
    - az összefésülő (merge) commit – a tartalma a beszámolt commitokból jön,
    - ami csak a verziófájlt módosítja (VERSION_FILES – ágonként saját),
    - aminek a verziófájlon kívüli része már megvan a target-en (pl. a fejlesztesi-allapot.md
      dátumsora egy „Verzió x.y.z” commitban),
    - amit a PyStudio már kiválogatott ide (picked_commits)."""
    ok, out = run_git(root, "log", "--right-only", "--cherry-pick", "--no-merges", "--name-only",
                      "--format=%x1e%H", f"{target}...{source}", strip=False)
    if not ok:
        return None
    picked = picked_commits(root, target)
    shas = []
    for record in out.split("\x1e"):
        lines = [line for line in record.strip().splitlines() if line]
        if not lines:
            continue
        sha, files = lines[0], lines[1:]
        if sha in picked or (files and all(f in VERSION_FILES for f in files)):
            continue
        shas.append(sha)
    if shas:
        # A verziócommit a verziófájl mellett mást is módosíthat (pl. a fejlesztesi-allapot.md
        # dátumsorát). A git --cherry-pick ezt nem ismeri fel másolatként, mert a verziófájl
        # ágonként eltér – ezért a verziófájlok nélkül is összevetjük a két oldalt.
        already = set(_fingerprints(root, "--left-only", target, source).values())
        own = _fingerprints(root, "--right-only", target, source)
        shas = [sha for sha in shas if own.get(sha) not in already]
    return shas


def _fingerprints(root: Path, side: str, target: str, source: str) -> dict[str, tuple[str, ...]]:
    """Commitonként a változás „ujjlenyomata” a verziófájlok nélkül: csak a fájlnevek és a
    hozzáadott / törölt sorok (-U0: a környező sorok és a sorszámok nem számítanak).
    Ha egy commit a verziófájlokon kívül semmit nem módosít, nem kerül bele.
    --full-history: útvonal-szűrésnél a git különben kihagyhatna oldalági commitokat."""
    excludes = [f":(exclude){name}" for name in sorted(VERSION_FILES)]
    ok, out = run_git(root, "log", side, "--no-merges", "--full-history", "-p", "-U0", "--no-color", "--no-ext-diff",
                      "--format=%x1e%H", f"{target}...{source}", "--", ".", *excludes, strip=False)
    if not ok:
        return {}
    prints = {}
    for record in out.split("\x1e"):
        lines = record.split("\n")
        sha = lines[0].strip()
        if not sha:
            continue
        body = tuple(line for line in lines[1:] if line[:1] in "+-" and line)
        if body:
            prints[sha] = body
    return prints


def ahead_count(root: Path, source: str, target: str) -> int | None:
    """Hány valódi új commit van a source ágban a target-hez képest (lásd new_work)."""
    shas = new_work(root, target, source)
    return None if shas is None else len(shas)


def branch_path(root: Path, branches: list[str]) -> list[tuple[str, str, int | None]]:
    """A dev → preview → main út azon része, amelyik ág létezik:
    [(forrás, cél, várakozó commitok száma), …]."""
    present = [b for b in FLOW if b in branches]
    return [(a, b, ahead_count(root, a, b)) for a, b in pairwise(present)]


def commit_files(root: Path, sha: str) -> list[str]:
    ok, out = run_git(root, "show", "--name-only", "--format=", sha)
    return [line for line in out.splitlines() if line] if ok else []


@dataclass
class FileChange:
    """Egy fájl változása két állapot között. status: A (új), M (módosult), D (törölt),
    R (átnevezve), C (másolva). old_path csak átnevezésnél / másolásnál tér el."""

    status: str
    path: str
    old_path: str


def commit_parent(root: Path, sha: str) -> str | None:
    """Az első szülő (merge commitnál: a célág előző állapota); a legelső commitnál None."""
    ok, out = run_git(root, "rev-parse", "--verify", "--quiet", f"{sha}^1")
    return out if ok and out else None


def is_merge_commit(root: Path, sha: str) -> bool:
    ok, out = run_git(root, "rev-parse", "--verify", "--quiet", f"{sha}^2")
    return ok and bool(out)


def commit_summary(root: Path, sha: str) -> str:
    """Fejléc + fájlonkénti összesítés (merge commitnál az első szülőhöz képest)."""
    ok, out = run_git(root, "show", "--stat", "--diff-merges=first-parent", "--format=fuller", sha)
    return out if ok else f"Hiba: {out}"


def changed_files(root: Path, old: str | None, new: str) -> list[FileChange]:
    """A két állapot között változott fájlok (old=None: a legelső commit)."""
    args = ["diff-tree", "-r", "-M", "--name-status", "-z"]
    args += [old, new] if old else ["--root", new]
    ok, out = run_git(root, *args, strip=False)
    if not ok:
        return []
    tokens = out.split("\0")
    if tokens and len(tokens[0]) == 40 and not old:
        tokens = tokens[1:]  # --root: az első elem maga a commit azonosítója
    result, i = [], 0
    while i < len(tokens) and tokens[i]:
        status = tokens[i][0]
        if status in "RC":
            result.append(FileChange(status, tokens[i + 2], tokens[i + 1]))
            i += 3
        else:
            result.append(FileChange(status, tokens[i + 1], tokens[i + 1]))
            i += 2
    return result


def file_at(root: Path, rev: str | None, path: str) -> str | None:
    """Egy fájl tartalma egy adott állapotban (nincs ilyen fájl / rev=None: None)."""
    if rev is None:
        return None
    ok, out = run_git(root, "show", f"{rev}:{path}", strip=False)
    return out if ok else None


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


def worktree_using(root: Path, branch: str) -> Path | None:
    """Egy ág egyszerre csak egy munkamappában (git worktree) lehet kivéve.
    Ha a(z) branch-et egy MÁSIK, még létező munkamappa használja, annak útja; különben None.
    Előtte a már nem létező munkamappák bejegyzéseit takarítja (git worktree prune),
    így a törölt ideiglenes mappák (pl. /tmp alatt) nem akadályozzák a váltást."""
    run_git(root, "worktree", "prune")
    ok, out = run_git(root, "worktree", "list", "--porcelain")
    if not ok:
        return None
    here = root.resolve()
    path: Path | None = None
    for line in out.splitlines():
        if line.startswith("worktree "):
            path = Path(line[len("worktree "):])
        elif line == f"branch refs/heads/{branch}" and path is not None:
            if path.resolve() != here:
                return path
    return None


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


# ------------------------------------------------------- félretett változások (stash)
#
# A Git panel „Félretett változások” része: lista, megtekintés, visszaállítás, eldobás.
# Egy stash-bejegyzés valójában egy commit (W): 1. szülője az akkori HEAD (az alap),
# a 2. az index, a 3. (ha van) a nem követett fájlok külön commitja (--include-untracked).
# A hivatkozás (stash@{n}) törléskor eltolódik, ezért a műveletek az azonosítóból (SHA)
# keresik meg az aktuálisat.


@dataclass
class StashEntry:
    ref: str  # stash@{n}
    sha: str
    branch: str  # melyik ágon tették félre
    message: str
    when: str  # pl. „2 napja”
    epoch: int = 0


_STASH_SUBJECT = re.compile(r"^(?:WIP on|On) ([^:]+): (.*)$")


def stash_list(root: Path) -> list[StashEntry]:
    """A félretett változások, a legutóbbi elöl."""
    ok, out = run_git(root, "stash", "list", "--format=%gd%x00%H%x00%gs%x00%cr%x00%ct")
    entries = []
    for line in out.splitlines() if ok else []:
        parts = line.split("\0")
        if len(parts) < 5:
            continue
        ref, sha, subject, when, epoch = parts[:5]
        found = _STASH_SUBJECT.match(subject)
        branch, message = (found.group(1), found.group(2)) if found else ("?", subject)
        # A PyStudio saját címkéiből érthetőbb szöveg
        if message.startswith(STASH_LABEL):
            message = "félretéve ágváltáskor"
        elif message.startswith(DISCARD_LABEL):
            message = "eldobva ágváltáskor (Force Checkout) – biztonsági másolat"
        elif found and subject.startswith("WIP on"):
            message = "félretéve (" + message.split(" ", 1)[-1] + ")"
        entries.append(StashEntry(ref, sha, branch, message, _hu_age(when), int(epoch or 0)))
    return entries


def _hu_age(text: str) -> str:
    """A git angol relatív időpontja magyarul („2 days ago” → „2 napja”)."""
    units = {"second": "másodperce", "minute": "perce", "hour": "órája", "day": "napja",
             "week": "hete", "month": "hónapja", "year": "éve"}
    found = re.match(r"(\d+) (second|minute|hour|day|week|month|year)s? ago", text)
    if found and found.group(2) == "second":
        return "most"
    return f"{found.group(1)} {units[found.group(2)]}" if found else text


def stash_ref(root: Path, sha: str) -> str | None:
    """Az azonosítóhoz tartozó mostani hivatkozás (stash@{n}); ha már nincs: None."""
    for entry in stash_list(root):
        if entry.sha == sha:
            return entry.ref
    return None


def stash_untracked(root: Path, sha: str) -> str | None:
    ok, out = run_git(root, "rev-parse", "--verify", "--quiet", f"{sha}^3")
    return out if ok and out else None


def stash_content(root: Path, entry: StashEntry) -> dict:
    """A ChangesDialog-hoz: mi változott az alaphoz képest (+ a nem követett új fájlok)."""
    base = f"{entry.sha}^1"
    files = changed_files(root, base, entry.sha)
    untracked_sha = stash_untracked(root, entry.sha)
    untracked = changed_files(root, None, untracked_sha) if untracked_sha else []
    untracked_paths = {f.path for f in untracked}
    files += [f for f in untracked if f.path not in {g.path for g in files}]

    def load(f: FileChange):
        if f.path in untracked_paths:
            return None, file_at(root, untracked_sha, f.path)
        return file_at(root, base, f.old_path), file_at(root, entry.sha, f.path)

    labels = {"A": "új", "M": "módosult", "D": "törölve", "R": "átnevezve", "C": "másolva"}
    lines = [f"{entry.ref} – {entry.message}", f"Ág: {entry.branch} · {entry.when}", "",
             f"{len(files)} fájl" + (f" (ebből {len(untracked)} új, nem követett):" if untracked else ":")]
    for f in files:
        kind = "új, nem követett" if f.path in untracked_paths else labels.get(f.status, f.status)
        lines.append(f"  {f.status}  {f.path}   ({kind})")
    lines += ["", "Összehasonlítás fül: fájlonként, a félretétel előtti és a félretett állapot egymás mellett."]
    summary = "\n".join(lines)
    return {
        "summary": summary,
        "files": files,
        "load": load,
        "old_label": "Félretétel előtt (az akkori commit)",
        "new_label": "Félretett állapot",
        "note": "",
    }


def stash_restore(root: Path, sha: str, keep: bool) -> tuple[str, str]:
    """Visszaállítás a munkamappába. keep=False: utána törlődik a listából (git stash pop),
    keep=True: megmarad (git stash apply). Ütközésnél a stash mindig megmarad.
    Állapot: ok / conflict / error."""
    ref = stash_ref(root, sha)
    if ref is None:
        return "error", "Ez a félretett változás már nincs meg (közben törölték)."
    ok, out = run_git(root, "stash", "apply" if keep else "pop", ref)
    if ok:
        return "ok", ""
    conflicts = conflicted_files(root)
    if conflicts:
        return "conflict", "\n".join(conflicts)
    return "error", out


def stash_drop(root: Path, sha: str) -> tuple[bool, str]:
    """Végleges törlés a listából (git stash drop) – nem vonható vissza."""
    ref = stash_ref(root, sha)
    if ref is None:
        return False, "Ez a félretett változás már nincs meg."
    return run_git(root, "stash", "drop", ref)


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


# ------------------------------------------------------------------ áthozás (merge)
#
# Áthozás = git merge: a másik ág új commitjai bekerülnek az aktuális ágba.
# (Távoli tárolónál a "pull" ugyanez: fetch + merge. A PyStudio csak helyben dolgozik.)
# VSCode-ban: "Git: Merge Branch…".
#
# Az ág-identitás fájlja (app_version.py) a CÉLÁG saját változata marad – így a
# dev → preview → main úton minden ág megtartja a nevét, verzióját, csatornáját.

BRANCH_OWN_FILES = ("app_version.py",)


def is_merging(root: Path) -> bool:
    ok, out = run_git(root, "rev-parse", "-q", "--verify", "MERGE_HEAD")
    return ok and bool(out)


def conflicted_files(root: Path) -> list[str]:
    ok, out = run_git(root, "diff", "--name-only", "--diff-filter=U")
    return out.splitlines() if ok and out else []


def incoming_commits(root: Path, source: str, target: str = "HEAD") -> list[str]:
    """A source ág azon commitjai (rövid formában), amik a target (alapból az aktuális) ágon még nincsenek."""
    ok, out = run_git(root, "log", "--format=%h  %s", "--right-only", "--cherry-pick", f"{target}...{source}")
    return out.splitlines() if ok and out else []


def _in_head(root: Path, path: str) -> bool:
    return run_git(root, "cat-file", "-e", f"HEAD:{path}")[0]


def merge_into_current(root: Path, source: str, target: str) -> tuple[str, str]:
    """Áthozás: (állapot, üzenet). Állapot: "ok" | "uptodate" | "conflict" | "error".
    Ütközésnél a merge félbe marad: a fájlokat rendbe kell tenni, majd Commit
    (vagy abort_merge)."""
    if changes(root):
        return "error", ("Előbb commitold (vagy tedd félre) a nem commitolt változásokat – "
                         "a git csak tiszta munkamappába hoz át.")
    if not incoming_commits(root, source):
        return "uptodate", f"Nincs mit áthozni: a(z) {target} ág már tartalmazza a(z) {source} ágat."

    # --no-ff --no-commit: mindig merge commit lesz, és előtte még visszaállíthatjuk
    # a célág saját fájljait
    ok, out = run_git(root, "merge", "--no-ff", "--no-commit", source)
    if not ok and not is_merging(root):
        return "error", out

    for path in BRANCH_OWN_FILES:
        if _in_head(root, path):
            run_git(root, "checkout", "HEAD", "--", path)  # ütközés esetén is a miénk

    conflicts = conflicted_files(root)
    if conflicts:
        return "conflict", "\n".join(conflicts)
    ok, out = run_git(root, "commit", "-m", f"Áthozás: {source} → {target}")
    return ("ok", "") if ok else ("error", out)


def send_steps(branches: list[str], current: str | None) -> list[tuple[str, str]]:
    """A dev → preview → main út hátralévő lépései a jelenlegi ágtól: [(forrás, cél), …]."""
    present = [b for b in FLOW if b in branches]
    return list(pairwise(present[present.index(current):])) if current in present else []


def _merged_tree(root: Path, ours: str, theirs: str, base: str | None = None) -> tuple[str, str]:
    """A két commit összefésült fája a munkamappa érintése nélkül (git merge-tree); az "ours" saját
    fájljai (BRANCH_OWN_FILES) maradnak. base: a közös alap (cherry-picknél a commit szülője).
    ("ok", fa) | ("conflict", ütköző fájlok) | ("error", üzenet)."""
    ok, out = run_git(root, "merge-tree", "--write-tree", "--name-only", "--no-messages", "-z",
                      *([f"--merge-base={base}"] if base else []), ours, theirs)
    # Kimenet: a fa azonosítója, utána (ütközésnél, 1-es kilépési kóddal) az ütköző fájlok
    tree, *conflicts = [part for part in out.split("\0") if part] or [""]
    if not re.fullmatch(r"[0-9a-f]{40,64}", tree):
        return "error", out
    own = {}
    for path in BRANCH_OWN_FILES:
        found, entry = run_git(root, "ls-tree", ours, "--", path)
        if found and entry:
            mode, _kind, blob = entry.split("\t")[0].split()
            own[path] = f"{mode},{blob},{path}"
    conflicts = [path for path in conflicts if path not in own]
    if conflicts:
        return "conflict", "\n".join(conflicts)
    if not ok and not own:
        return "error", out
    if not own:
        return "ok", tree
    # A saját fájlok vissza a fába – ideiglenes indexben, a valódihoz nem nyúlva
    with tempfile.TemporaryDirectory(prefix="pystudio-git-") as folder:
        env = {"GIT_INDEX_FILE": str(Path(folder) / "index")}
        for args in (["read-tree", tree],
                     *(["update-index", "--add", "--cacheinfo", entry] for entry in own.values()),
                     ["write-tree"]):
            ok, out = run_git(root, *args, env=env)
            if not ok:
                return "error", out
    return "ok", out


def _send_target(root: Path, target: str) -> tuple[bool, str]:
    """(True, a célág commitja), ha az ág innen módosítható; különben (False, miért nem)."""
    other = worktree_using(root, target)
    if other is not None:
        return False, (f"A(z) {target} ág ki van véve egy másik munkamappában (git worktree):\n{other}\n\n"
                       "Amíg ott használatban van, innen nem módosítható.")
    return run_git(root, "rev-parse", "--verify", f"refs/heads/{target}")


def merge_into_other(root: Path, source: str, target: str) -> tuple[str, str]:
    """Átvitel: a source ág összefésülése egy NEM kivett target ágba, ágváltás nélkül. A munkamappa
    és a nem commitolt változások érintetlenek; a target saját fájljai (BRANCH_OWN_FILES) maradnak.
    Állapot: "ok" | "uptodate" | "conflict" | "error". Ütközésnél semmi nem változik."""
    ok, old = _send_target(root, target)
    if not ok:
        return "error", old
    ok, new = run_git(root, "rev-parse", "--verify", f"refs/heads/{source}")
    if not ok:
        return "error", new
    if not incoming_commits(root, source, target):
        return "uptodate", f"Nincs mit átvinni: a(z) {target} ág már tartalmazza a(z) {source} ágat."
    count = ahead_count(root, source, target) or 0
    state, tree = _merged_tree(root, old, new)
    if state != "ok":
        return state, tree
    ok, commit_sha = run_git(root, "commit-tree", tree, "-p", old, "-p", new,
                             "-m", f"Áthozás: {source} → {target} ({count} commit)")
    if not ok:
        return "error", commit_sha
    # Az "old" miatt csak akkor lép, ha az ág közben nem változott
    ok, out = run_git(root, "update-ref", "-m", f"átvitel: {source}", f"refs/heads/{target}", commit_sha, old)
    return ("ok", str(count)) if ok else ("error", out)


EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"  # az első (szülő nélküli) commit alapja


def pick_into_other(root: Path, shas: list[str], source: str, target: str) -> tuple[str, str]:
    """Kiválogatás (cherry-pick) egy NEM kivett target ágba, ágváltás nélkül; a legrégebbi előbb.
    Az eredeti üzenet és szerző megmarad. Mindet vagy semmit: ütközésnél a target nem változik.
    Állapot: "ok" (összegzés) | "conflict" (ütköző fájlok) | "error"."""
    ok, old = _send_target(root, target)
    if not ok:
        return "error", old
    tip, done, skipped = old, 0, []
    for sha in shas:
        has_parent, parent = run_git(root, "rev-parse", "--verify", "-q", f"{sha}^")
        state, tree = _merged_tree(root, tip, sha, parent if has_parent else EMPTY_TREE)
        if state != "ok":
            return state, tree
        if run_git(root, "rev-parse", f"{tip}^{{tree}}") == (True, tree):
            skipped.append(sha[:7])  # pl. csak az app_version.py-t módosította – az a célágé marad
            continue
        ok, info = run_git(root, "log", "-1", "--format=%an%x1f%ae%x1f%aI%x1f%B", sha)
        if not ok:
            return "error", info
        name, email, date, message = info.split("\x1f", 3)
        ok, out = run_git(root, "commit-tree", tree, "-p", tip, "-m", message.strip(),
                          env={"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_AUTHOR_DATE": date})
        if not ok:
            return "error", out
        tip = out
        done += 1
    if tip != old:
        ok, out = run_git(root, "update-ref", "-m", f"kiválogatás: {source}", f"refs/heads/{target}", tip, old)
        if not ok:
            return "error", out
    for sha in shas:
        _remember_picked(root, target, sha)
    summary = f"{done} commit átkerült: {source} → {target}"
    if skipped:
        summary += f" (kihagyva, mert a célágon nem változtatna: {', '.join(skipped)})"
    return "ok", summary


def abort_merge(root: Path) -> tuple[bool, str]:
    """Félbemaradt áthozás megszakítása: minden visszaáll az áthozás előtti állapotra."""
    return run_git(root, "merge", "--abort")


# ------------------------------------------------------------ ütközés feloldása
#
# Ütközésnél a git mindkét változatot beírja a fájlba:
#     <<<<<<< HEAD        ← az aktuális ág (ide hozunk át)
#     ...
#     =======
#     ...
#     >>>>>>> preview     ← a másik ág (ahonnan áthozunk)
# Feloldás: a jelek közül megtartod, ami kell, a jeleket törlöd, majd "git add"
# (= elfogadod). Ha minden fájl kész, a commit lezárja az áthozást.

_CONFLICT_MARK_RE = re.compile(r"^(<<<<<<<|>>>>>>>)( |$)", re.MULTILINE)


def has_conflict_markers(text: str) -> bool:
    return _CONFLICT_MARK_RE.search(text) is not None


def first_conflict_line(text: str) -> int | None:
    """Az első <<<<<<< sor száma (1-től), vagy None."""
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith("<<<<<<<"):
            return number
    return None


def file_has_markers(root: Path, path: str) -> bool:
    try:
        return has_conflict_markers((root / path).read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return False


def unresolved_files(root: Path) -> list[str]:
    """Ütköző fájlok, amikben még ütközésjelek vannak (ezeket kell javítani)."""
    return [f for f in conflicted_files(root) if file_has_markers(root, f)]


def mark_resolved(root: Path, path: str) -> tuple[bool, str]:
    """Elfogadás: a javított fájl feloldottnak jelölése (git add)."""
    return run_git(root, "add", "--", path)


def merge_source(root: Path) -> str:
    """Melyik ágból hozunk át éppen (a MERGE_HEAD ágneve)."""
    # Előbb helyi ág, aztán távoli (a Frissítésnél a forrás pl. origin/main)
    for refs, prefix in (("refs/heads/*", "heads/"), ("refs/remotes/*", "remotes/")):
        ok, out = run_git(root, "name-rev", "--name-only", f"--refs={refs}", "MERGE_HEAD")
        if ok and out and out != "undefined":
            return re.split(r"[~^]", out.removeprefix(prefix))[0]
    return "?"


def finish_merge(root: Path) -> tuple[bool, str]:
    """Az áthozás befejezése: a feloldott fájlok elfogadása (git add) és a commit."""
    remaining = unresolved_files(root)
    if remaining:
        return False, "Még vannak ütközésjelek ezekben: " + ", ".join(remaining)
    for path in conflicted_files(root):
        ok, out = mark_resolved(root, path)
        if not ok:
            return False, out
    _ok, target = run_git(root, "branch", "--show-current")
    return run_git(root, "commit", "-m", merge_message(root, target or "HEAD"))


def merge_message(root: Path, target: str) -> str:
    """A lezáró commit üzenete. Ha a beolvasztást a program indította saját üzenettel
    (pl. „Frissítés: origin/main → main”), az marad – különben „Áthozás: <forrás> → <cél>”."""
    ok, git_dir = run_git(root, "rev-parse", "--absolute-git-dir")
    if ok:
        try:
            first = (Path(git_dir) / "MERGE_MSG").read_text(encoding="utf-8").splitlines()[0].strip()
        except (OSError, IndexError):
            first = ""
        if first.startswith(("Frissítés:", "Áthozás:")) and "?" not in first:
            return first
    return f"Áthozás: {merge_source(root)} → {target}"


# ------------------------------------------------------- kiválogatás (cherry-pick)
#
# Kiválogatás = git cherry-pick: csak a kijelölt commitok MÁSOLATA kerül át (új
# azonosítóval, de ugyanazzal a címmel, tartalommal és szerzővel). VSCode: "Cherry Pick".
# A teljes áthozás (merge) ezzel szemben az ág minden commitját egyszerre hozza.
#
# Egyenként, --no-commit-tal hozzuk át őket, hogy a célág saját fájljai
# (app_version.py) itt is megmaradjanak. A sor egy állapotfájlban van, így
# ütközésnél a feloldás után onnan folytatódik.


@dataclass
class IncomingCommit:
    sha: str
    short: str
    subject: str       # cím: az üzenet első sora
    body: str          # tartalom: a további sorok (lehet üres)
    when: str
    is_merge: bool     # összefésülő commit – csak a teljes áthozással jön át


def incoming_details(root: Path, source: str, target: str) -> list[IncomingCommit]:
    """A source ág commitjai, amik a target ágon még nincsenek, a legújabb elöl."""
    fmt = "%H%x1f%h%x1f%s%x1f%b%x1f%at%x1f%P%x1e"
    ok, out = run_git(root, "log", f"--format={fmt}", "--right-only", "--cherry-pick",
                      f"{target}...{source}", strip=False)
    if not ok:
        return []
    # Csak a valódi új munka (mint az Áthozás számlálója): másolat, merge, csak-verzió nélkül
    wanted = set(new_work(root, target, source) or [])
    items = []
    for record in out.split("\x1e"):
        fields = record.strip("\n").split("\x1f")
        if len(fields) != 6:
            continue
        sha, short, subject, body, at, parents = fields
        if sha not in wanted:
            continue
        when = human_time(int(at)) if at.isdigit() else at
        items.append(IncomingCommit(sha, short, subject, body.strip(), when, len(parents.split()) > 1))
    return items


def _picked_file(root: Path) -> Path:
    return root / ".git" / "pystudio-picked.json"


def picked_commits(root: Path, target: str) -> set[str]:
    """A target ágra a PyStudio által már kiválogatott commitok (eredeti SHA-k).
    Kell, mert ha a célág saját fájlja (app_version.py) kimaradt, a másolat nem
    pontosan egyezik, és a git magától nem ismerné fel."""
    try:
        data = json.loads(_picked_file(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return set(data.get(target, []))


def _remember_picked(root: Path, target: str, sha: str) -> None:
    try:
        data = json.loads(_picked_file(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data.setdefault(target, [])
    if sha not in data[target]:
        data[target].append(sha)
    _picked_file(root).write_text(json.dumps(data), encoding="utf-8")


def _forget_picked(root: Path, target: str, shas: list[str]) -> None:
    try:
        data = json.loads(_picked_file(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    data[target] = [s for s in data.get(target, []) if s not in shas]
    _picked_file(root).write_text(json.dumps(data), encoding="utf-8")


def _pick_state_file(root: Path) -> Path:
    return root / ".git" / "pystudio-pick.json"


def _load_pick(root: Path) -> dict | None:
    try:
        return json.loads(_pick_state_file(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _save_pick(root: Path, state: dict) -> None:
    _pick_state_file(root).write_text(json.dumps(state), encoding="utf-8")


def is_picking(root: Path) -> bool:
    return _pick_state_file(root).exists()


def operation(root: Path) -> str | None:
    """Félbemaradt művelet: "merge" (áthozás), "pick" (kiválogatás) vagy None."""
    if is_picking(root):
        return "pick"
    return "merge" if is_merging(root) else None


def operation_source(root: Path) -> str:
    state = _load_pick(root)
    return state.get("source", "?") if state else merge_source(root)


def _restore_own_files(root: Path) -> None:
    for path in BRANCH_OWN_FILES:
        if _in_head(root, path):
            run_git(root, "checkout", "HEAD", "--", path)


def _nothing_staged(root: Path) -> bool:
    return run_git(root, "diff", "--cached", "--quiet")[0]


def _commit_pick(root: Path, sha: str, state: dict) -> tuple[bool, str]:
    """Az aktuális kiválogatott commit lezárása az eredeti üzenettel és szerzővel."""
    if _nothing_staged(root):
        # pl. csak az app_version.py-t módosította – az itt a célágé marad
        state["skipped"].append(sha[:7])
        state["picked_now"].append(sha)
        _remember_picked(root, state["target"], sha)
        return True, ""
    ok, out = run_git(root, "commit", "--no-verify", "-C", sha)
    if ok:
        state["done"] += 1
        state["picked_now"].append(sha)
        _remember_picked(root, state["target"], sha)
    return ok, out


def _continue_picks(root: Path, state: dict) -> tuple[str, str]:
    while state["queue"]:
        sha = state["queue"].pop(0)
        state["current"] = sha
        _save_pick(root, state)
        ok, out = run_git(root, "cherry-pick", "--no-commit", sha)
        _restore_own_files(root)
        if not ok and conflicted_files(root):
            if unresolved_files(root):
                return "conflict", "\n".join(unresolved_files(root))
            # csak az app_version.py ütközött – az a miénk, mehet tovább
            for path in conflicted_files(root):
                mark_resolved(root, path)
        elif not ok:
            run_git(root, "reset", "--hard", "-q", "HEAD")  # csak ezt a félkész commitot dobja el
            _pick_state_file(root).unlink(missing_ok=True)
            return "error", f"A(z) {sha[:7]} commit nem hozható át:\n{out}"
        ok, out = _commit_pick(root, sha, state)
        if not ok:
            _save_pick(root, state)
            return "error", out
    _pick_state_file(root).unlink(missing_ok=True)
    summary = f"{state['done']} commit áthozva: {state['source']} → {state['target']}"
    if state["skipped"]:
        summary += f" (kihagyva, mert csak a célág saját fájljait érintette: {', '.join(state['skipped'])})"
    return "ok", summary


def pick_commits(root: Path, shas: list[str], source: str, target: str) -> tuple[str, str]:
    """Kiválogatás: a megadott commitok áthozása (a sorrend: a legrégebbi előbb).
    (állapot, üzenet); állapot: "ok" | "conflict" | "error"."""
    if changes(root):
        return "error", ("Előbb commitold (vagy tedd félre) a nem commitolt változásokat – "
                         "a git csak tiszta munkamappába hoz át.")
    _ok, start = run_git(root, "rev-parse", "HEAD")
    state = {"source": source, "target": target, "start": start, "queue": list(shas),
             "current": "", "done": 0, "skipped": [], "picked_now": []}
    _save_pick(root, state)
    return _continue_picks(root, state)


def finish_operation(root: Path) -> tuple[str, str]:
    """A félbemaradt áthozás / kiválogatás folytatása a feloldás után.
    (állapot, üzenet); állapot: "ok" | "conflict" | "error"."""
    if operation(root) == "merge":
        source = merge_source(root)  # a commit után a MERGE_HEAD már nincs meg
        ok, out = finish_merge(root)
        return ("ok", f"Áthozás kész: {source}") if ok else ("error", out)
    state = _load_pick(root)
    if state is None:
        return "error", "Nincs folyamatban áthozás."
    remaining = unresolved_files(root)
    if remaining:
        return "error", "Még vannak ütközésjelek ezekben: " + ", ".join(remaining)
    for path in conflicted_files(root):
        mark_resolved(root, path)
    ok, out = _commit_pick(root, state["current"], state)
    if not ok:
        return "error", out
    return _continue_picks(root, state)


def abort_operation(root: Path) -> tuple[bool, str]:
    """Megszakítás: minden visszaáll az áthozás / kiválogatás előtti állapotra."""
    state = _load_pick(root)
    if state is None:
        return abort_merge(root)
    ok, out = run_git(root, "reset", "--hard", "-q", state["start"])
    if ok:
        # a megszakított körben átvitt commitok is visszavonódtak
        _forget_picked(root, state["target"], state.get("picked_now", []))
        _pick_state_file(root).unlink(missing_ok=True)
    return ok, out


# ------------------------------------------------------------------ távoli tároló (GitHub)
#
# A hálózati műveletek (fetch / push) a Git panelen QProcess-szel, háttérben futnak
# (lásd ui/git_panel.py: RemoteJob) – itt csak a gyors, helyi lekérdezések vannak.
# Felülírás (force push) SOHA nincs: ha a GitHubon újabb van, előbb Frissítés kell.

# Jelszót / felhasználónevet ne kérjen (a program nem tud válaszolni rá, megakadna):
# SSH-kulccsal vagy elmentett hitelesítéssel működik; különben érthető hibát ad.
# Új gépen a GitHub gépkulcsát az első kapcsolódáskor elfogadja és megjegyzi
# (accept-new) – egy már ismert, de megváltozott gépkulcsot továbbra is elutasít.
REMOTE_ENV = {
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_SSH_COMMAND": "ssh -o BatchMode=yes -o ConnectTimeout=15 -o StrictHostKeyChecking=accept-new",
}


# Folyamatjelzés: a git --progress sorai (pl. „Writing objects:  45% (9/20)”).
# A csík csak a fő szakaszt méri (fel: Writing, le: Receiving); a felirat mindet mutatja.
PROGRESS_PHASES = {
    "Enumerating objects": "számolás",
    "Counting objects": "számolás",
    "Compressing objects": "tömörítés",
    "Writing objects": "feltöltés",
    "Receiving objects": "letöltés",
    "Resolving deltas": "feldolgozás",
}
MAIN_PHASES = ("Writing objects", "Receiving objects")
_PROGRESS_RE = re.compile(r"^(?:remote: )?([A-Za-z ]+?):\s+(\d{1,3})%")


def parse_progress(text: str) -> tuple[str, int, bool] | None:
    """A kimenet utolsó folyamatsora: (magyar szakasznév, százalék, fő szakasz-e)."""
    for line in reversed(re.split(r"[\r\n]+", text)):
        match = _PROGRESS_RE.match(line.strip())
        if match and match.group(1) in PROGRESS_PHASES:
            phase = match.group(1)
            return PROGRESS_PHASES[phase], min(100, int(match.group(2))), phase in MAIN_PHASES
    return None


def strip_progress(text: str) -> str:
    """A kimenet a folyamatsorok nélkül – a hibaüzenetekbe csak a lényeg kerüljön."""
    lines = []
    for line in re.split(r"[\r\n]+", text):
        match = _PROGRESS_RE.match(line.strip())
        if not (match and match.group(1) in PROGRESS_PHASES):
            lines.append(line)
    return "\n".join(lines).strip()


def is_auth_error(output: str) -> bool:
    """A GitHub nem engedte be a gépet (nincs / ismeretlen SSH-kulcs, vagy https-cím jelszóval)."""
    text = output.lower()
    return ("permission denied (publickey)" in text or "could not read username" in text
            or "authentication failed" in text or "password authentication is not supported" in text)


def remote_name(root: Path) -> str | None:
    """Az elsődleges távoli tároló neve (origin, ha van; különben az első)."""
    ok, out = run_git(root, "remote")
    names = out.split() if ok else []
    if not names:
        return None
    return "origin" if "origin" in names else names[0]


def remote_url(root: Path, remote: str) -> str:
    ok, out = run_git(root, "remote", "get-url", remote)
    return out if ok else ""


def remote_branches(root: Path, remote: str) -> list[str]:
    """A távoli ágak rövid neve (pl. dev, main) – a legutóbbi letöltés (fetch) szerint."""
    ok, out = run_git(root, "for-each-ref", "--format=%(refname:strip=3)", f"refs/remotes/{remote}")
    return [b for b in out.splitlines() if b and b != "HEAD"] if ok else []


def ahead_behind(root: Path, local: str, remote_ref: str) -> tuple[int, int] | None:
    """(↑ mennyi van csak helyben, ↓ mennyi csak a távolin); None, ha nem összevethető."""
    ok, out = run_git(root, "rev-list", "--left-right", "--count", f"{local}...{remote_ref}")
    if not ok:
        return None
    try:
        ahead, behind = (int(x) for x in out.split())
    except ValueError:
        return None
    return ahead, behind


def has_upstream(root: Path, branch: str) -> bool:
    return run_git(root, "rev-parse", "--abbrev-ref", f"{branch}@{{upstream}}")[0]


# ------------------------------------------------------------------ ág törlése
#
# Ágmenü → Ág törlése…: helyi ág(ak), kérésre a GitHubon lévő párjuk is.
# A jelenlegi ág nem törölhető (a git sem engedi) – előbb át kell váltani.


def lost_commits(root: Path, branch: str, keep_refs: list[str]) -> int | None:
    """Hány commit érhető el CSAK erről az ágról – vagyis a keep_refs (a megmaradó helyi
    és távoli ágak) egyikéből sem. Ennyi veszne el a törléssel; None, ha nem számolható."""
    ok, out = run_git(root, "rev-list", "--count", f"refs/heads/{branch}", "--not", *keep_refs)
    try:
        return int(out) if ok else None
    except ValueError:
        return None


def delete_local_branch(root: Path, branch: str) -> tuple[bool, str]:
    """Helyi ág törlése. -D: a figyelmeztetést (nem beolvasztott commitok) már a felület
    megadta, és a felhasználó megerősítette."""
    return run_git(root, "branch", "-D", branch)


# ------------------------------------------------------------------ szinkronizálás
#
# ⇅ Szinkronizálás = a projekt MINDEN ága egyszerre (nem csak a jelenlegi):
#   ↓ ahol csak a GitHubon van új → a helyi ág előrelép (semmit nem ír felül)
#   + ami csak a GitHubon van → létrejön a helyi párja
#   ↑ ahol csak itt van új (vagy még nincs fent) → egyetlen push-sal fel
#   ⚠ ahol mindkét helyen van új → a jelenlegi ágon beolvasztás (kérdez), a többin jelzés
# A program mentő ágai (mentes/…) kimaradnak.

SYNC_SKIP_PREFIXES = ("mentes/",)


@dataclass
class SyncItem:
    branch: str
    # ok / pull / push / new_local (csak itt) / new_remote (csak fent) / diverged / unknown
    action: str
    ahead: int = 0  # ↑ csak itt
    behind: int = 0  # ↓ csak fent


def sync_plan(root: Path, remote: str) -> list[SyncItem]:
    """Minden ág teendője a legutóbbi letöltés (fetch) szerint."""
    local = [b for b in local_branches(root) if not b.startswith(SYNC_SKIP_PREFIXES)]
    on_remote = set(remote_branches(root, remote))
    items = []
    for branch in local:
        if branch not in on_remote:
            items.append(SyncItem(branch, "new_local"))
            continue
        state = ahead_behind(root, branch, f"{remote}/{branch}")
        if state is None:
            items.append(SyncItem(branch, "unknown"))
            continue
        ahead, behind = state
        if ahead and behind:
            action = "diverged"
        elif ahead:
            action = "push"
        elif behind:
            action = "pull"
        else:
            action = "ok"
        items.append(SyncItem(branch, action, ahead, behind))
    for branch in sorted(on_remote - set(local_branches(root))):
        if not branch.startswith(SYNC_SKIP_PREFIXES):
            items.append(SyncItem(branch, "new_remote"))
    return items


def sync_counts(items: list[SyncItem]) -> tuple[int, int]:
    """(↓ letöltendő, ↑ feltöltendő) commitok / ágak száma a gomb feliratához."""
    down = sum(i.behind for i in items) + sum(1 for i in items if i.action == "new_remote")
    up = sum(i.ahead for i in items) + sum(1 for i in items if i.action == "new_local")
    return down, up


def commit_bodies(root: Path, shas: list[str]) -> dict[str, str]:
    """A commitok leírása (az üzenet első sora utáni rész) egyetlen git-hívással: {sha: szöveg}."""
    if not shas:
        return {}
    ok, out = run_git(root, "log", "--no-walk", "--format=%H%x1f%b%x1e", *shas, strip=False)
    bodies: dict[str, str] = {}
    if ok:
        for record in out.split("\x1e"):
            sha, _, body = record.strip("\n").partition("\x1f")
            if sha.strip():
                bodies[sha.strip()] = body.strip()
    return bodies


def sync_commits(root: Path, remote: str) -> tuple[list[tuple[CommitInfo, list[str]]], list[tuple[CommitInfo, list[str]]]]:
    """(lejön, felmegy): a szinkronizálás commitjai EGYSZER felsorolva – ugyanaz a commit, ami
    több ágon is rajta van, nem számít többször (az ágszámlálók ágonként összegeznek). Mindegyik
    mellett az érintett ágak nevei; az azonos üzenetű commit egy sor; az összefésülő (merge) commitok kimaradnak, a legújabb elöl."""
    down: dict[str, tuple[CommitInfo, list[str]]] = {}
    up: dict[str, tuple[CommitInfo, list[str]]] = {}

    def collect(target: dict, branch: str, commits: list[CommitInfo]) -> None:
        for commit in commits:
            # Azonos üzenet = ugyanaz a funkció (pl. a „Verzió 0.9.3” ágonként külön hash-t kap)
            names = target.setdefault(commit.subject, (commit, []))[1]
            if branch not in names:
                names.append(branch)

    for item in sync_plan(root, remote):
        ref = f"{remote}/{item.branch}"
        if item.action == "new_local":
            collect(up, item.branch, _log(root, "--no-merges", item.branch, "--not", f"--remotes={remote}"))
        elif item.action == "new_remote":
            collect(down, item.branch, _log(root, "--no-merges", ref, "--not", "--branches"))
        else:
            if item.behind:
                collect(down, item.branch, _log(root, "--no-merges", f"{item.branch}..{ref}"))
            if item.ahead:
                collect(up, item.branch, _log(root, "--no-merges", f"{ref}..{item.branch}"))
    return list(down.values()), list(up.values())


def fast_forward_branch(root: Path, branch: str, remote_ref: str, current: bool) -> tuple[bool, str]:
    """A helyi ág előreléptetése a távolira – csak előre (fast-forward), felülírás nélkül.
    A jelenlegi ágnál merge --ff-only (a munkamappa is frissül); a többinél egy helyi
    fetch, ami nem-előre-lépést (adatvesztést) elutasít."""
    if current:
        return run_git(root, "merge", "--ff-only", remote_ref)
    return run_git(root, "fetch", ".", f"refs/remotes/{remote_ref}:refs/heads/{branch}")


def merge_remote_elsewhere(root: Path, branch: str, remote_ref: str) -> tuple[str, str]:
    """Elágazott, NEM a jelenlegi ág beolvasztása ágváltás nélkül (git merge-tree): ha
    nincs ütközés, létrejön a merge commit, és az ág rá lép. Állapot: ok / conflict / error.
    Ütközésnél semmi nem változik – arra az ágra átváltva a megszokott módon javítható."""
    ok, old = run_git(root, "rev-parse", f"refs/heads/{branch}")
    if not ok:
        return "error", old
    ok, out = run_git(root, "merge-tree", "--write-tree", "--name-only", "--no-messages",
                      f"refs/heads/{branch}", f"refs/remotes/{remote_ref}")
    if not ok:
        lines = out.splitlines()
        # Ütközésnél az első sor a fa, utána az ütköző fájlok (kilépési kód 1)
        return ("conflict", "\n".join(lines[1:]) or out) if lines and re.fullmatch(r"[0-9a-f]{40,64}", lines[0]) \
            else ("error", out)
    tree = out.splitlines()[0]
    ok, commit = run_git(root, "commit-tree", tree, "-p", old, "-p", f"refs/remotes/{remote_ref}",
                         "-m", f"Frissítés: {remote_ref} → {branch}")
    if not ok:
        return "error", commit
    ok, out = run_git(root, "update-ref", f"refs/heads/{branch}", commit, old)
    return ("ok", "") if ok else ("error", out)


def track_remote_branch(root: Path, branch: str, remote: str) -> tuple[bool, str]:
    """Csak a GitHubon lévő ág helyi párja (követéssel)."""
    return run_git(root, "branch", "--track", branch, f"{remote}/{branch}")


def fast_forward(root: Path, remote_ref: str) -> tuple[bool, str]:
    """Frissítés, ha helyben nincs új commit: a helyi ág előrelép (semmit nem ír felül)."""
    return run_git(root, "merge", "--ff-only", remote_ref)


def merge_remote(root: Path, remote_ref: str, branch: str) -> tuple[str, str]:
    """Frissítés elágazás esetén: a távoli változat beolvasztása (merge commit).
    Az ág saját fájljai (app_version.py) itt NEM maradnak a helyiek – ugyanannak az
    ágnak a másik gépen készült változata jön. Állapot: ok / conflict / error."""
    if changes(root):
        return "error", ("Előbb commitold (vagy tedd félre) a nem commitolt változásokat – "
                         "a git csak tiszta munkamappába hoz át.")
    ok, out = run_git(root, "merge", "--no-ff", "-m", f"Frissítés: {remote_ref} → {branch}", remote_ref)
    if ok:
        return "ok", ""
    conflicts = conflicted_files(root)
    if conflicts:
        return "conflict", "\n".join(conflicts)
    return "error", out


def explain_remote_error(output: str) -> str:
    """A git hálózati hibaüzenetéből érthető magyar tanács."""
    text = output.lower()
    if is_auth_error(output):
        return ("A GitHub nem engedte be a gépet. SSH-kulcs kell: a ~/.ssh/id_ed25519.pub tartalmát "
                "add hozzá a GitHubon (Settings → SSH and GPG keys → New SSH key, Authentication Key), "
                "és a távoli cím legyen git@github.com:… formájú. A „GitHubra tétel / beállítás” "
                "ablak lépésről lépésre végigvezet (és a címet is átállítja).")
    if "host key verification failed" in text or "remote host identification has changed" in text:
        return ("Az SSH nem ismerte fel a GitHub gépkulcsát (~/.ssh/known_hosts). Ha a GitHub "
                "valóban kulcsot cserélt: ssh-keygen -R github.com, utána újra.")
    if "repository not found" in text:
        return ("A GitHubon nincs ilyen tároló (vagy ez a kulcs nem fér hozzá). Ellenőrizd a címet: "
                "Git panel → GitHub-beállítás.")
    if "non-fast-forward" in text or "fetch first" in text or "[rejected]" in text:
        return ("A GitHubon újabb commit van, mint itt. Előbb Frissítés (pull), utána a Feltöltés – "
                "felülírás (force push) nincs, így semmi nem vész el.")
    if "could not resolve host" in text or "connection timed out" in text or "network is unreachable" in text:
        return "Nincs kapcsolat a GitHubbal (hálózat?)."
    return ""
