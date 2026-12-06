"""Python értelmezők és virtuális környezetek felderítése."""

import functools
import os
import subprocess
import sys
from pathlib import Path

VENV_NAMES = (".venv", "venv", "env")

# Ezek közül bármelyik jelenléte egy mappában projektgyökérre utal
PROJECT_MARKERS = (
    ".git",
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "requirements.txt",
    ".venv",
    "venv",
)


def is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def venv_python(venv_dir: Path) -> Path | None:
    for candidate in (venv_dir / "bin" / "python", venv_dir / "Scripts" / "python.exe"):
        if candidate.exists():
            return candidate
    return None


def venv_dir_of(python: Path) -> Path | None:
    """Ha az értelmező egy venv része, visszaadja a venv mappáját.
    (Szándékosan nem resolve()-oljuk: a venv python egy symlink a rendszerére.)"""
    venv = python.parent.parent
    return venv if (venv / "pyvenv.cfg").exists() else None


# A projekt saját venv-építő szkriptjei (pl. build_venv.sh), ebben a sorrendben keresve
SETUP_SCRIPTS = ("build_venv.sh", "install-venv.sh")


def find_setup_script(root: Path | None) -> Path | None:
    """A projektgyökérben lévő venv-építő szkript, ha van."""
    if root is None:
        return None
    for name in SETUP_SCRIPTS:
        script = root / name
        if script.is_file():
            return script
    return None


def find_project_venvs(root: Path) -> list[Path]:
    found = []
    for name in VENV_NAMES:
        python = venv_python(root / name)
        if python is not None:
            found.append(python)
    return found


@functools.cache
def system_python() -> Path:
    """A rendszer Pythonja. Minden venv-et kihagyunk – az IDE saját .venv-jét is,
    akkor is, ha aktivált venv-ből indították (ilyenkor az van elöl a PATH-on)."""
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        for name in ("python3", "python"):
            candidate = Path(folder) / name
            if candidate.is_file() and os.access(candidate, os.X_OK) and venv_dir_of(candidate) is None:
                return candidate
    # Végső eset: az IDE-t futtató venv alapértelmezője (pl. /usr/bin/python3)
    base = Path(sys.base_prefix) / "bin" / "python3"
    return base if base.exists() else Path(sys.executable)


def interpreter_label(python: Path, project_root: Path | None) -> str:
    venv = venv_dir_of(python)
    if venv is None:
        return "Rendszer"
    if project_root is not None and is_within(venv, project_root):
        return venv.relative_to(project_root).as_posix()
    return f"{venv.name} (külső)"


@functools.cache
def python_version(python: str) -> str | None:
    try:
        result = subprocess.run(
            [python, "-c", "import sys; print('%d.%d.%d' % sys.version_info[:3])"],
            capture_output=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.decode().strip() or None


def find_project_root(path: Path) -> Path | None:
    """Felfelé haladva megkeresi a fájlhoz tartozó projektgyökeret.
    A home mappát és a gyökérkönyvtárat nem tekintjük projektnek."""
    home = Path.home()
    start = path if path.is_dir() else path.parent
    for folder in (start, *start.parents):
        if folder in (home, folder.parent):
            return None
        if any((folder / marker).exists() for marker in PROJECT_MARKERS):
            return folder
    return None
