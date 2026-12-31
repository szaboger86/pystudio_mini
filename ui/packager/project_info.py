# ui/packager/project_info.py
# ---------------------------

"""
A csomagoláshoz szükséges projektadatok felderítése és tárolása.

A felderítés a projekt saját szokásait követi (mint a Build and Backup):
  - verzió:    app_version.py / version_info.py / config.py (gyökérben vagy egy
               szinttel lejjebb, APP_VERSION),
               különben pyproject.toml [project] version
  - név:       APP_NAME, különben a mappa neve
  - leírás:    pyproject description, különben a README első bekezdése
  - indítás:   main.py / app.py / __main__.py / <projekt>.py
  - ikon:      icons/ / assets/ / packaging/icons alatti .svg / .png
  - karbantartó: git config user.name / user.email
A varázslóban minden mező felülírható; a választások projektenként megmaradnak.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path

from PySide6.QtCore import QSettings

from app_version import APP_ID

try:
    import tomllib
except ImportError:  # pragma: no cover
    tomllib = None

# A csomagba alapból nem kerülő felső szintű elemek
DEFAULT_EXCLUDE = {
    ".git", ".venv", "venv", "env", "build", "dist", "__pycache__", ".mypy_cache",
    ".ruff_cache", ".pytest_cache", ".tox", ".vscode", ".idea", ".claude", "packaging",
    "tests", "test", "teszt", "node_modules", ".gitignore", ".gitattributes",
}
DEFAULT_EXCLUDE_SUFFIXES = {".zip", ".tar", ".gz", ".deb", ".rpm", ".zst", ".flatpak", ".pyc"}

CATEGORIES = {
    "Development": "Fejlesztés",
    "Office": "Iroda",
    "Utility": "Segédprogram",
    "AudioVideo": "Multimédia",
    "Graphics": "Grafika",
    "Network": "Internet",
    "Game": "Játék",
    "Education": "Oktatás",
    "System": "Rendszer",
}


@dataclass
class PackageInfo:
    root: str
    slug: str
    display_name: str
    version: str
    summary: str
    maintainer: str
    license: str = "Proprietary"
    category: str = "Utility"
    entry: str = "main.py"
    icon: str = ""
    terminal: bool = False
    include: list[str] = field(default_factory=list)
    depends: list[str] = field(default_factory=list)     # rendszercsomag-nevek
    flatpak_id: str = ""
    out_dir: str = ""
    git_ref: str = ""        # "" = munkamappa, különben ág neve (commitolt állapot)
    use_own_script: bool = False  # a projekt saját packaging/deb/build_deb.sh-ja (deb)

    @property
    def root_path(self) -> Path:
        return Path(self.root)


def slugify(name: str) -> str:
    table = str.maketrans("áéíóöőúüűÁÉÍÓÖŐÚÜŰ", "aeiooouuuAEIOOOUUU")
    slug = name.translate(table).lower()
    slug = re.sub(r"[^a-z0-9.+-]+", "-", slug).strip("-.")
    return slug or "projekt"


def _read_assignment(path: Path, name: str) -> str | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = re.search(rf'^{name}\s*=\s*["\']([^"\']+)["\']', text, re.MULTILINE)
    return match.group(1) if match else None


def _version_files(root: Path) -> list[Path]:
    files = [root / "app_version.py", root / "version_info.py", root / "config.py"]
    for name in ("app_version.py", "version_info.py", "config.py"):
        files += sorted(root.glob(f"*/{name}"))
    return [f for f in files if f.is_file()]


def _pyproject(root: Path) -> dict:
    path = root / "pyproject.toml"
    if tomllib is None or not path.is_file():
        return {}
    try:
        return tomllib.loads(path.read_text(encoding="utf-8")).get("project", {}) or {}
    except (OSError, ValueError):
        return {}


def _control_summary(root: Path) -> str:
    """A projekt saját .deb leírása (packaging/deb/control.in), ha van."""
    for path in sorted(root.glob("packaging/deb/control*")):
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for i, line in enumerate(lines):
            if line.startswith("Description:"):
                for follow in lines[i + 1 :]:
                    if follow.startswith(" ") and follow.strip() not in ("", "."):
                        return follow.strip()
                return line.split(":", 1)[1].strip()
    return ""


def _readme_summary(root: Path) -> str:
    """A README első "rendes" bekezdése: nem címsor, nem kód, nem fa-ábra, nem licenc."""
    for name in ("README.md", "readme.md", "README", "README.txt"):
        path = root / name
        if not path.is_file():
            continue
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        paragraphs: list[str] = []
        current: list[str] = []
        in_code = False
        for line in [*lines, ""]:
            text = line.strip()
            if text.startswith("```"):
                in_code = not in_code
                continue
            skip = (
                in_code
                or not text
                or text.startswith(("#", "|", "!", "[", "---", "===", "<", ">", "├", "└", "│"))
                or text.endswith("/")
            )
            if skip:
                if current:
                    paragraphs.append(" ".join(current))
                    current = []
                continue
            current.append(re.sub(r"[*_`]", "", text))
        for para in paragraphs:
            lower = para.lower()
            if len(para) < 15 or "licenc" in lower or "license" in lower or ":" in para[:25]:
                continue
            return para if len(para) <= 120 else para[:117].rsplit(" ", 1)[0] + "…"
    return ""


def _git(root: Path, *args: str) -> str:
    try:
        result = subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                                text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def git_branches(root: Path) -> list[str]:
    out = _git(root, "for-each-ref", "--format=%(refname:short)", "refs/heads")
    return [b for b in out.splitlines() if b]


def current_branch(root: Path) -> str:
    """A kiválasztott (HEAD) ág neve; üres, ha nem git-projekt vagy detached HEAD."""
    return _git(root, "branch", "--show-current")


def _entry_point(root: Path, slug: str) -> str:
    """A belépési pont a projekthez képest (pl. "main.py" vagy "app/main.py")."""
    names = ("main.py", "app.py", "__main__.py", f"{slug}.py", f"{slug.replace('-', '_')}.py")
    for name in names:
        if (root / name).is_file():
            return name
    # Egy szinttel lejjebb (pl. Filmek-Adatbázis: app/main.py)
    for name in names:
        found = sorted(p for p in root.glob(f"*/{name}") if p.parent.name not in DEFAULT_EXCLUDE)
        if found:
            return found[0].relative_to(root).as_posix()
    scripts = sorted(p.name for p in root.glob("*.py"))
    return scripts[0] if scripts else "main.py"


def _icon(root: Path, slug: str) -> str:
    candidates: list[Path] = []
    for folder in ("icons", "packaging/icons", "assets", "assets/icons", "ikonok"):
        base = root / folder
        if base.is_dir():
            candidates += sorted(base.glob("*.svg")) + sorted(base.glob("*.png"))
    if not candidates:
        return ""
    # A projekt nevére hasonlító, illetve a nagyobb felbontású előnyben
    def score(path: Path) -> tuple:
        name = path.stem.lower()
        return (slug.split("-")[0] not in name, path.suffix != ".svg", "dev" in name, -len(name))
    return str(min(candidates, key=score))


# Erőforrás-mappák, amelyek alapból a csomagba kerülnek
RESOURCE_DIRS = {
    "assets", "icons", "ikonok", "images", "img", "data", "resources", "res",
    "themes", "styles", "translations", "locale", "i18n", "sounds", "fonts",
}
# Python-kódot tartalmazó, de jellemzően fejlesztői mappák
DEV_DIRS = {"tools", "scripts", "dev-data", "dev", "docs", "examples", "benchmarks"}


def _has_python(folder: Path) -> bool:
    return any(p for p in folder.rglob("*.py") if "__pycache__" not in p.parts)


def top_level_entries(root: Path) -> list[str]:
    """A varázslóban felkínált felső szintű elemek (a nyilvánvaló szemét nélkül)."""
    names = []
    for path in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if path.name in DEFAULT_EXCLUDE or path.name.startswith("."):
            continue
        if path.suffix.lower() in DEFAULT_EXCLUDE_SUFFIXES:
            continue
        names.append(path.name)
    return names


def default_top_level(root: Path, entry: str = "main.py") -> list[str]:
    """Engedélyező lista (mint a Pénzügyi Napló build_deb.sh-ja): a belépési pont, a
    Python-modulok és -csomagok, az erőforrás-mappák és a licenc. Minden más csak
    a varázslóban pipálható be."""
    chosen = []
    for name in top_level_entries(root):
        path = root / name
        lower = name.lower()
        if path.is_file():
            is_module = path.suffix == ".py" and name not in ("setup.py", "noxfile.py")
            if name == entry or is_module or lower.startswith(("license", "licence", "copying")):
                chosen.append(name)
        elif (
            name == entry.split("/")[0]
            or lower in RESOURCE_DIRS
            or (lower not in DEV_DIRS and _has_python(path))
        ):
            chosen.append(name)
    return chosen


def detect(root: Path) -> PackageInfo:
    project = _pyproject(root)
    display_name = None
    version = None
    for path in _version_files(root):
        display_name = display_name or _read_assignment(path, "APP_NAME")
        version = version or _read_assignment(path, "APP_VERSION")
    display_name = display_name or project.get("name") or root.name
    version = version or project.get("version") or "0.1.0"
    slug = slugify(root.name)
    name = _git(root, "config", "user.name") or "Ismeretlen"
    email = _git(root, "config", "user.email")
    maintainer = f"{name} <{email}>" if email else name
    summary = (
        _control_summary(root) or project.get("description") or _readme_summary(root) or display_name
    )
    camel = re.sub(r"[^A-Za-z0-9]", "", display_name.title()) or "App"
    return PackageInfo(
        root=str(root),
        slug=slug,
        display_name=display_name,
        version=version,
        summary=summary,
        maintainer=maintainer,
        entry=_entry_point(root, slug),
        icon=_icon(root, slug),
        include=default_top_level(root, _entry_point(root, slug)),
        flatpak_id=f"io.github.{slugify(name).replace('-', '')}.{camel}",
        out_dir=str(root / "build"),
        use_own_script=(root / "packaging" / "deb" / "build_deb.sh").is_file(),
    )


# --------------------------------------------- projektenkénti megjegyzés

def _settings() -> QSettings:
    return QSettings(APP_ID, APP_ID)


def load(root: Path) -> PackageInfo:
    """A felderített adatok, a korábban a varázslóban megadottakkal felülírva."""
    info = detect(root)
    raw = _settings().value(f"packaging/{root.as_posix()}", "")
    if raw:
        try:
            saved = json.loads(raw)
        except (TypeError, ValueError):
            saved = {}
        current = asdict(info)
        # A projekt verzióját mindig frissen olvassuk (az app_version.py változhat)
        for key, value in saved.items():
            if key in current and key not in ("root", "version"):
                setattr(info, key, value)
        info.include = [n for n in info.include if (root / n).exists()]
    return info


def save(info: PackageInfo) -> None:
    _settings().setValue(f"packaging/{Path(info.root).as_posix()}", json.dumps(asdict(info)))
