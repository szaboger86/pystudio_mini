# ui/packager/deps.py
# -------------------

"""
Függőségek felderítése és rendszercsomag-nevekre fordítása.

Források: requirements*.txt, pyproject.toml ([project] dependencies) és a
forráskód import-jai (a szabványos könyvtár és a projekt saját moduljai nélkül).
A Python (pip) neveket formátumonként a disztribúció csomagnevére fordítjuk;
ismeretlen csomagnál a szokásos névadás szerinti tipp készül (a varázslóban
szerkeszthető).
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

try:  # Python 3.11+
    import tomllib
except ImportError:  # pragma: no cover
    tomllib = None

# Formátumok sorrendje a táblázatokban
DEB, RPM, ARCH = "deb", "rpm", "arch"

# pip név (kisbetűs) → (Debian, Fedora/RPM, Arch)
KNOWN: dict[str, tuple[str, str, str]] = {
    "pyte": ("python3-pyte", "python3-pyte", "python-pyte"),
    "markdown": ("python3-markdown", "python3-markdown", "python-markdown"),
    "requests": ("python3-requests", "python3-requests", "python-requests"),
    "pillow": ("python3-pil", "python3-pillow", "python-pillow"),
    "pyyaml": ("python3-yaml", "python3-pyyaml", "python-yaml"),
    "numpy": ("python3-numpy", "python3-numpy", "python-numpy"),
    "odfpy": ("python3-odf", "python3-odfpy", "python-odfpy"),
    "psutil": ("python3-psutil", "python3-psutil", "python-psutil"),
    "beautifulsoup4": ("python3-bs4", "python3-beautifulsoup4", "python-beautifulsoup4"),
    "lxml": ("python3-lxml", "python3-lxml", "python-lxml"),
    "matplotlib": ("python3-matplotlib", "python3-matplotlib", "python-matplotlib"),
    "pyqt5": ("python3-pyqt5", "python3-qt5", "python-pyqt5"),
    "pyqt6": ("python3-pyqt6", "python3-pyqt6", "python-pyqt6"),
    "dbus-python": ("python3-dbus", "python3-dbus", "python-dbus"),
    "wcwidth": ("python3-wcwidth", "python3-wcwidth", "python-wcwidth"),
    "openpyxl": ("python3-openpyxl", "python3-openpyxl", "python-openpyxl"),
    "jinja2": ("python3-jinja2", "python3-jinja2", "python-jinja"),
}

# import név → pip név (ahol eltér)
IMPORT_TO_PIP = {
    "PIL": "pillow",
    "yaml": "pyyaml",
    "bs4": "beautifulsoup4",
    "odf": "odfpy",
    "dbus": "dbus-python",
    "PyQt5": "pyqt5",
    "PyQt6": "pyqt6",
    "PySide6": "pyside6",
    "cv2": "opencv-python",
    "markdown": "markdown",
    "jinja2": "jinja2",
}

# Fejlesztői eszközök: futáshoz nem kellenek, kihagyjuk
DEV_ONLY = {
    "ruff", "mypy", "pytest", "black", "flake8", "pylint", "isort", "pyinstaller",
    "pip", "setuptools", "wheel", "build", "twine", "coverage", "pre-commit",
    "types-requests", "pyside6-stubs", "shiboken6",
}

_IMPORT_RE = re.compile(r"^\s*(?:from\s+([A-Za-z_][\w.]*)\s+import|import\s+([A-Za-z_][\w.]*))", re.MULTILINE)
_REQ_NAME_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")

# Mappák, amelyekben nem keresünk importot
_SKIP_DIRS = {".git", ".venv", "venv", "env", "build", "dist", "__pycache__", "node_modules",
              ".mypy_cache", ".ruff_cache", ".tox", "site-packages"}


@dataclass
class Dependency:
    pip_name: str            # pl. "markdown", "pyside6"
    source: str              # "requirements" | "pyproject" | "import"
    known: bool              # ismert-e a csomagnév-fordítás (különben tipp)


def _norm(name: str) -> str:
    return name.strip().lower().replace("_", "-")


def requirements_names(root: Path) -> set[str]:
    names: set[str] = set()
    for req in sorted(root.glob("requirements*.txt")):
        if "dev" in req.name:
            continue
        try:
            lines = req.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.split("#", 1)[0].strip()
            if not line or line.startswith("-"):
                continue
            match = _REQ_NAME_RE.match(line)
            if match:
                names.add(_norm(match.group(1)))
    return names


def pyproject_names(root: Path) -> set[str]:
    path = root / "pyproject.toml"
    if tomllib is None or not path.is_file():
        return set()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    names = set()
    for spec in data.get("project", {}).get("dependencies", []) or []:
        match = _REQ_NAME_RE.match(spec)
        if match:
            names.add(_norm(match.group(1)))
    return names


def _python_files(root: Path, include: list[str] | None):
    tops = [root / name for name in include] if include else [root]
    for top in tops:
        if top.is_file() and top.suffix == ".py":
            yield top
        elif top.is_dir():
            for path in top.rglob("*.py"):
                if not any(part in _SKIP_DIRS for part in path.relative_to(root).parts):
                    yield path


def scan_imports(root: Path, include: list[str] | None = None) -> tuple[set[str], set[str]]:
    """(külső felső szintű modulok, használt PySide6 almodulok pl. {"QtCore", "QtSvg"})."""
    # A projekt összes saját modulja és csomagja helyinek számít – almappákban is
    # (pl. app/main.py "import config" egy sys.path-bővítéssel)
    local = {p.name for p in root.iterdir() if p.is_dir()}
    for path in _python_files(root, None):
        local.add(path.stem)
        local.update(path.relative_to(root).parts[:-1])
    stdlib = set(sys.stdlib_module_names)
    modules: set[str] = set()
    qt_modules: set[str] = set()
    for path in _python_files(root, include):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in _IMPORT_RE.finditer(text):
            full = match.group(1) or match.group(2)
            top = full.split(".")[0]
            if top == "PySide6":
                parts = full.split(".")
                if len(parts) > 1:
                    qt_modules.add(parts[1])
                modules.add(top)
            elif top not in stdlib and top not in local and not top.startswith("_"):
                modules.add(top)
    # "from PySide6 import QtCore" alak
    for path in _python_files(root, include):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in re.finditer(r"from\s+PySide6\s+import\s+([\w\s,()]+)", text):
            for name in re.findall(r"Qt\w+", match.group(1)):
                qt_modules.add(name)
    return modules, qt_modules


def collect(root: Path, include: list[str] | None = None) -> tuple[list[Dependency], set[str]]:
    """Az összes futási függőség (pip néven) + a használt PySide6 almodulok."""
    found: dict[str, Dependency] = {}
    for name in sorted(requirements_names(root)):
        found.setdefault(name, Dependency(name, "requirements", name in KNOWN or name == "pyside6"))
    for name in sorted(pyproject_names(root)):
        found.setdefault(name, Dependency(name, "pyproject", name in KNOWN or name == "pyside6"))
    modules, qt_modules = scan_imports(root, include)
    for module in sorted(modules):
        pip = _norm(IMPORT_TO_PIP.get(module, module))
        found.setdefault(pip, Dependency(pip, "import", pip in KNOWN or pip == "pyside6"))
    # A PySide6 alcsomagjai (pyside6-essentials / -addons) a PySide6 részei
    for name in [n for n in found if n.startswith("pyside6-")]:
        found.pop(name)
        found.setdefault("pyside6", Dependency("pyside6", "requirements", True))
    deps = [d for name, d in sorted(found.items()) if name not in DEV_ONLY]
    if any(d.pip_name == "pyside6" for d in deps) and not qt_modules:
        qt_modules = {"QtCore", "QtGui", "QtWidgets"}
    return deps, qt_modules


def system_packages(dep: Dependency, fmt: str, qt_modules: set[str]) -> list[str]:
    """Egy függőség rendszercsomag-nevei a választott formátumhoz."""
    name = dep.pip_name
    if name == "pyside6":
        if fmt == DEB:
            # Debianon a PySide6 modulonként külön csomag
            return [f"python3-pyside6.{m.lower()}" for m in sorted(qt_modules)]
        return ["python3-pyside6"] if fmt == RPM else ["pyside6"]
    if name in KNOWN:
        deb, rpm, arch = KNOWN[name]
        return [{DEB: deb, RPM: rpm, ARCH: arch}[fmt]]
    # Tipp a szokásos névadás szerint
    return [{DEB: f"python3-{name}", RPM: f"python3-{name}", ARCH: f"python-{name}"}[fmt]]


PYTHON_PACKAGE = {DEB: "python3 (>= 3.11)", RPM: "python3 >= 3.11", ARCH: "python>=3.11"}
