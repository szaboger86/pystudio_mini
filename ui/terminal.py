"""Külső terminál (Konsole, GNOME Terminal, ...) indítása."""

import shutil
from pathlib import Path

from PySide6.QtCore import QProcess

# (program, a munkamappát beállító argumentumok, a parancs előtti kapcsoló)
TERMINALS = (
    ("konsole", ["--workdir", "{dir}"], "-e"),
    ("gnome-terminal", ["--working-directory={dir}"], "--"),
    ("ptyxis", ["--working-directory={dir}"], "--"),
    ("kgx", ["--working-directory={dir}"], "--"),
    ("xfce4-terminal", ["--working-directory={dir}"], "-x"),
    ("xterm", [], "-e"),
)


def available_terminals() -> list[str]:
    return [program for program, _, _ in TERMINALS if shutil.which(program)]


def find_terminal() -> str | None:
    found = available_terminals()
    return found[0] if found else None


def launch_in_terminal(
    command: list[str] | None, work_dir: Path, preferred: str | None = None
) -> bool:
    """Új terminálablakot nyit a megadott mappában; ha van parancs, azt futtatja benne."""
    order = sorted(TERMINALS, key=lambda t: t[0] != preferred)
    for program, dir_args, exec_flag in order:
        exe = shutil.which(program)
        if not exe:
            continue
        args = [a.replace("{dir}", str(work_dir)) for a in dir_args]
        if command:
            args += [exec_flag, *command]
        result = QProcess.startDetached(exe, args, str(work_dir))
        return result[0] if isinstance(result, tuple) else bool(result)
    return False
