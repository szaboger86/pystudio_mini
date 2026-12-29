# version_info.py
# ---------------
"""
A program verziója a git-tagből számolódik – nincs kézzel emelt verziószám.

    legutóbbi tag: v0.16.0, azóta 3 commit (merge nélkül)  →  0.16.0+3
    pont a taggelt commit                    →  0.16.0

A .deb építése (packaging/deb/build_deb.sh) a kiszámolt verziót a csomagba írja
(_build_version.py), mert a telepített programnak nincs .git mappája. Forrásból futtatva
a git-ből jön. Ez a fájl minden ágon ugyanaz (normál merge), nem ágspecifikus.

Parancssorból: `python3 version_info.py` kiírja a verziót (a build script így kéri el).
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
_TAG = re.compile(r"v\d+\.\d+\.\d+")


def _git(root: Path, *args: str) -> str | None:
    try:
        done = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def git_version(root: Path = _ROOT) -> str | None:
    """A verzió a legutóbbi v<szám> tagből; None, ha nincs git / nincs ilyen tag.
    A +N a tag óta készült commitok száma, a merge commitok (Áthozás, Frissítés) nélkül –
    így mindhárom ágon ugyanannyi."""
    tag = _git(root, "describe", "--tags", "--abbrev=0", "--match", "v[0-9]*")
    if not tag or not _TAG.fullmatch(tag):
        return None
    count = _git(root, "rev-list", "--count", "--no-merges", f"{tag}..HEAD")
    if count is None or not count.isdigit():
        return None
    base = tag[1:]
    return base if count == "0" else f"{base}+{count}"


def compute_version() -> str:
    try:
        from _build_version import VERSION  # a .deb építése írja
        return VERSION
    except ImportError:
        return git_version() or "0.0.0"


if __name__ == "__main__":
    version = git_version()
    if version is None:
        raise SystemExit("Nincs v<szám> tag (pl. v0.16.0) – a verzió nem számolható")
    print(version)
