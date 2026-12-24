# ui/git_tags.py
# --------------

"""
Tagek (git tag) – műveletek a Tag nézethez (ui/tag_panel.py) és a Git panelhez.

  - tags():        minden tag, a legújabb elöl (üzenet, commit, ág, GitHub-állapot)
  - create() / delete_local() / add_from_remote(): helyi műveletek
  - fetch_args():  git fetch, ami a GitHub tagjeit is megjegyzi
  - suggest_name(): javasolt név az ág és a verziószám alapján

Elnevezés: a main tagje v0.13.2, a többi ágé utótaggal: v0.13.2-dev, v0.13.2-preview
(egy tagnév csak egyetlen commitra mutathat, a verziószám viszont ágonként ismétlődik).

A git a távoli tagekről nem tart külön nyilvántartást (mint az ágaknál az origin/…), ezért a
letöltés a GitHub tagjeit a refs/pystudio/remote-tags/ alá is beírja. Ebből látszik hálózat
nélkül, mi van fent. Ez csak ezen a gépen létezik, a GitHubra nem kerül fel.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from ui.git import local_branches, run_git
from ui.git_ops import FLOW, file_at, human_time

REMOTE_TAGS = "refs/pystudio/remote-tags"
STABLE_BRANCHES = ("main", "master")

# A tag helyzete a GitHubhoz képest (a legutóbbi letöltés szerint)
SYNCED, LOCAL_ONLY, REMOTE_ONLY, DIFFERENT = "synced", "local", "remote", "different"


@dataclass
class TagInfo:
    name: str
    commit: str        # a megjelölt commit
    obj: str           # maga a tag-objektum (egyszerű tagnél = commit)
    annotated: bool    # van saját üzenete és dátuma (git tag -a)
    created: int       # a tag dátuma (egyszerű tagnél a commité)
    commit_time: int   # a megjelölt commit dátuma
    message: str       # a tag üzenete ("" = egyszerű tag)
    state: str = LOCAL_ONLY
    branch: str = ""   # melyik ághoz tartozik ("" = nem dönthető el)

    @property
    def title(self) -> str:
        return self.message.splitlines()[0].strip() if self.message else ""

    @property
    def when(self) -> str:
        return human_time(self.created)


def _read(root: Path, prefix: str) -> dict[str, TagInfo]:
    """A prefix alatti tagek név szerint, a legújabb elöl. A nem commitra mutatók kimaradnak."""
    depth = prefix.count("/") + 1
    fields = (
        f"%(refname:strip={depth})", "%(objecttype)", "%(objectname)", "%(*objecttype)", "%(*objectname)",
        "%(creatordate:unix)", "%(committerdate:unix)", "%(*committerdate:unix)",
        "%(contents:subject)", "%(contents:body)",
    )
    ok, out = run_git(root, "for-each-ref", "--sort=-version:refname", "--sort=-creatordate",
                      "--format=" + "%1f".join(fields) + "%1e", prefix, strip=False)
    result: dict[str, TagInfo] = {}
    for record in out.split("\x1e") if ok else []:
        parts = record.lstrip("\n").split("\x1f")
        if len(parts) != len(fields):
            continue
        name, kind, obj, target_kind, target, created, own_time, target_time, subject, body = parts
        annotated = kind == "tag"
        if (target_kind if annotated else kind) != "commit":
            continue
        commit_time = target_time if annotated else own_time
        result[name] = TagInfo(
            name, target if annotated else obj, obj, annotated,
            int(created) if created.isdigit() else 0,
            int(commit_time) if commit_time.isdigit() else 0,
            f"{subject}\n\n{body}".strip() if annotated else "",
        )
    return result


def tags(root: Path, with_branches: bool = True) -> list[TagInfo]:
    """A helyi és a csak a GitHubon lévő tagek együtt, a legújabb elöl."""
    local, remote = _read(root, "refs/tags"), _read(root, REMOTE_TAGS)
    for name, tag in local.items():
        if name in remote:
            tag.state = SYNCED if remote[name].commit == tag.commit else DIFFERENT
    for name, tag in remote.items():
        if name not in local:
            tag.state = REMOTE_ONLY
            local[name] = tag
    result = sorted(local.values(), key=lambda t: t.created, reverse=True)
    if with_branches and result:
        _assign_branches(root, result)
    return result


def _suffix(branch: str) -> str:
    return "-" + branch.replace("/", "-")


def _assign_branches(root: Path, items: list[TagInfo]) -> None:
    """Melyik ághoz tartozik a tag: előbb az utótag (-dev) dönt, különben az az ág, amelyiken
    a commit rajta van – a stabil ág elöl, mert oda minden kiadott commit átkerül."""
    branches = [b for b in local_branches(root) if not b.startswith("mentes/")]
    by_length = sorted(branches, key=len, reverse=True)
    for tag in items:
        tag.branch = next((b for b in by_length if tag.name.endswith(_suffix(b))), "")
    order = [b for b in (*STABLE_BRANCHES, *reversed(FLOW)) if b in branches]
    order = list(dict.fromkeys([*order, *branches]))
    for branch in order:
        waiting = [t for t in items if not t.branch]
        if not waiting:
            break
        ok, out = run_git(root, "for-each-ref", f"--merged=refs/heads/{branch}",
                          "--format=%(refname)", "refs/tags", REMOTE_TAGS)
        merged = set(out.splitlines()) if ok else set()
        for tag in waiting:
            # Ütköző névnél a helyi számít – a teljes hivatkozás különbözteti meg a kettőt
            prefix = REMOTE_TAGS if tag.state == REMOTE_ONLY else "refs/tags"
            if f"{prefix}/{tag.name}" in merged:
                tag.branch = branch


def previous(tag: TagInfo, items: list[TagInfo]) -> TagInfo | None:
    """Ugyanannak az ágnak az előző tagje, a megjelölt commitok ideje szerint."""
    older = [t for t in items if t.branch == tag.branch and t.commit != tag.commit
             and t.commit_time <= tag.commit_time]
    return max(older, key=lambda t: t.commit_time, default=None)


# ------------------------------------------------------------------ új tag

_VERSION_SOURCES = (
    ("app_version.py", re.compile(r"""^(?:APP_VERSION|VERSION|__version__)\s*=\s*["']([^"']+)["']""", re.MULTILINE)),
    ("version_info.py", re.compile(r"""^(?:APP_VERSION|VERSION|__version__)\s*=\s*["']([^"']+)["']""", re.MULTILINE)),
    ("pyproject.toml", re.compile(r"""^version\s*=\s*["']([^"']+)["']""", re.MULTILINE)),
)


def version_at(root: Path, sha: str) -> str:
    """A projekt verziószáma az adott commitban ("" = nem található)."""
    for path, pattern in _VERSION_SOURCES:
        match = pattern.search(file_at(root, sha, path) or "")
        if match:
            return match.group(1).strip()
    return ""


def suggest_name(root: Path, sha: str, branch: str | None) -> str:
    version = version_at(root, sha)
    if not version:
        return ""
    name = version if version.startswith("v") else f"v{version}"
    if branch and branch not in STABLE_BRANCHES:
        name += _suffix(branch)
    return name


def name_problem(root: Path, name: str) -> str:
    """Miért nem jó a név ("" = jó)."""
    if not name:
        return "Adj nevet a tagnek."
    if name.startswith("-") or not run_git(root, "check-ref-format", f"refs/tags/{name}", timeout=5)[0]:
        return "Ez a név nem használható (pl. szóköz vagy ~ ^ : ? * nem lehet benne)."
    if run_git(root, "show-ref", "--verify", "--quiet", f"refs/tags/{name}", timeout=5)[0]:
        return "Ilyen nevű tag már van."
    if run_git(root, "show-ref", "--verify", "--quiet", f"{REMOTE_TAGS}/{name}", timeout=5)[0]:
        return "Ilyen nevű tag már van a GitHubon."
    if name in local_branches(root):
        return "Ilyen nevű ág van – a tag neve legyen más."
    return ""


def create(root: Path, name: str, sha: str, message: str) -> tuple[bool, str]:
    """Annotált tag. --cleanup=whitespace: a #-tel kezdődő sorok is megmaradnak."""
    return run_git(root, "tag", "-a", name, "--cleanup=whitespace", "-m", message, sha)


def delete_local(root: Path, name: str) -> tuple[bool, str]:
    return run_git(root, "tag", "-d", name)


# ------------------------------------------------------------------ GitHub


def fetch_args(root: Path, remote: str) -> list[str]:
    """git fetch: a szokásos ágak + a GitHub tagjei a saját nyilvántartásba. --no-tags: helyi
    tag letöltéstől nem jön létre, csak a Szinkronizálástól."""
    ok, out = run_git(root, "config", "--get-all", f"remote.{remote}.fetch")
    refspecs = out.split() if ok else []
    return ["fetch", "--prune", "--no-tags", remote,
            *(refspecs or [f"+refs/heads/*:refs/remotes/{remote}/*"]), f"+refs/tags/*:{REMOTE_TAGS}/*"]


def push_refs(names: list[str]) -> list[str]:
    return [f"refs/tags/{name}" for name in names]


def mark_pushed(root: Path, names: list[str]) -> None:
    """Sikeres feltöltés után: a tag fent van (újabb letöltés nélkül is látszódjon)."""
    for name in names:
        run_git(root, "update-ref", f"{REMOTE_TAGS}/{name}", f"refs/tags/{name}")


def mark_deleted(root: Path, name: str) -> None:
    run_git(root, "update-ref", "-d", f"{REMOTE_TAGS}/{name}")


def add_from_remote(root: Path, name: str) -> tuple[bool, str]:
    """A csak a GitHubon lévő tag helyi párja. A csupa nulla: csak akkor, ha itt még nincs."""
    return run_git(root, "update-ref", f"refs/tags/{name}", f"{REMOTE_TAGS}/{name}", "0" * 40)
