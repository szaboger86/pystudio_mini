# ui/desktop.py
# -------------

"""
Fájlok, mappák és webcímek megnyitása a rendszer alapértelmezett programjával.

Miért nem QDesktopServices.openUrl? A pip-ből telepített PySide6 (Qt 6.12)
Wayland alatt az xdg-desktop-portálon keresztül próbál megnyitni, amit a portál
egy nem csomagolt (nem Flatpak) programnál csendben elutasít – a Qt közben
"sikert" jelez. Ezért közvetlenül a rendszer megnyitóját hívjuk (xdg-open, KDE
alatt ez a beállított programot indítja: Discover, Dolphin, böngésző…), és csak
végső esetben a Qt-t.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import QProcess, QUrl
from PySide6.QtGui import QDesktopServices

# Sorrendben próbált megnyitók (a parancs után jön a cím)
_OPENERS = (["xdg-open"], ["kde-open"], ["gio", "open"])


def _start(command: list[str]) -> bool:
    exe = shutil.which(command[0])
    if exe is None:
        return False
    result = QProcess.startDetached(exe, command[1:])
    return result[0] if isinstance(result, tuple) else bool(result)


def open_url(url: str | QUrl) -> bool:
    """Webcím vagy file:// cím megnyitása. True, ha sikerült elindítani."""
    text = url.toString() if isinstance(url, QUrl) else url
    for opener in _OPENERS:
        if _start([*opener, text]):
            return True
    return QDesktopServices.openUrl(QUrl(text))


def open_path(path: Path) -> bool:
    """Fájl vagy mappa megnyitása az alapértelmezett programmal."""
    return open_url(QUrl.fromLocalFile(str(path)).toString())


def show_in_folder(path: Path) -> bool:
    """A fájlkezelő megnyitása a fájl mappájában, a fájlt kijelölve
    (org.freedesktop.FileManager1 – Dolphin, Nautilus…); ha nem megy, csak a mappa."""
    if path.exists() and shutil.which("dbus-send"):
        uri = QUrl.fromLocalFile(str(path)).toString()
        if _start([
            "dbus-send", "--session", "--print-reply",
            "--dest=org.freedesktop.FileManager1", "--type=method_call",
            "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1.ShowItems",
            f"array:string:{uri}", "string:",
        ]):
            return True
    return open_path(path if path.is_dir() else path.parent)
