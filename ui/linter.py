import functools
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

from ui import view_prefs

BUNDLED_RUFF = Path("/usr/lib/pystudio-mini/ruff")


@functools.cache
def ruff_command() -> list[str] | None:
    """A Ruff indítóparancsa, sorrendben:
    1. az IDE saját Pythonjában lévő modul (fejlesztői .venv),
    2. a PATH-on lévő bináris,
    3. ~/.local/bin/ruff (pipx install ruff) – akkor is, ha a menüből indított
       program PATH-jában nincs benne ez a mappa,
    4. a .deb csomaggal érkező bináris (/usr/lib/pystudio-mini/ruff – a Debianban
       nincs Ruff-csomag, lásd packaging/deb/build_deb.sh)."""
    if importlib.util.find_spec("ruff") is not None:
        return [sys.executable, "-m", "ruff"]
    exe = shutil.which("ruff")
    if exe:
        return [exe]
    pipx_ruff = Path.home() / ".local" / "bin" / "ruff"
    if pipx_ruff.is_file() and os.access(pipx_ruff, os.X_OK):
        return [str(pipx_ruff)]
    if BUNDLED_RUFF.is_file() and os.access(BUNDLED_RUFF, os.X_OK):
        return [str(BUNDLED_RUFF)]
    return None


def is_error(diag: dict) -> bool:
    """Hiba-e (piros), vagy csak figyelmeztetés (sárga).
    A Python-ellenőrzés (ui/checks.py) "level" mezőt ad. A Ruff saját "severity"
    mezője NEM használható (az újabb Ruff minden találatra "error"-t ír); nála a
    szintaxishiba a régebbi változatban kód nélkül, az újabban "invalid-syntax"."""
    if "level" in diag:
        return diag["level"] == "error"
    return diag.get("code") in (None, "invalid-syntax")


class RuffLinter(QObject):
    """Háttérben lefuttatja a Ruffot a szerkesztő tartalmán."""

    results_ready = Signal(list)

    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.process: QProcess | None = None
        self.available = ruff_command() is not None
        self._snapshot = ""

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(700)
        self.timer.timeout.connect(self.run)

    def schedule(self):
        # Minden gépelésnél újraindul a számláló, így csak szünetnél fut a Ruff
        if self.available and view_prefs.enabled(view_prefs.RUFF):
            self.timer.start()

    def run(self):
        if not self.available:
            return
        if self.process is not None:
            # Még fut az előző ellenőrzés, kicsit később próbáljuk újra
            self.timer.start()
            return

        self._snapshot = self.editor.toPlainText()

        self.process = QProcess(self)
        self.process.finished.connect(self._on_finished)
        self.process.errorOccurred.connect(self._on_error)
        program, *base_args = ruff_command()
        self.process.start(
            program,
            [
                *base_args,
                "check",
                "--output-format=json",
                "--stdin-filename", str(self.editor.file_path),
                "-",
            ],
        )
        self.process.write(self._snapshot.encode("utf-8"))
        self.process.closeWriteChannel()

    def stop(self):
        """Leállítja az időzítőt és a futó folyamatot (pl. fül bezárásakor)."""
        self.timer.stop()
        if self.process is not None:
            self.process.blockSignals(True)
            self.process.kill()
            self.process.waitForFinished(500)
            self.process.deleteLater()
            self.process = None

    def _on_error(self, error):
        # Ha a Ruff el sem indul, a "finished" jel nem érkezik meg,
        # ezért itt kell felszabadítani a folyamatot és kikapcsolni a lintert.
        if error == QProcess.ProcessError.FailedToStart and self.process is not None:
            self.process.deleteLater()
            self.process = None
            self.available = False

    def _on_finished(self, *_):
        if self.process is None:
            return
        raw = bytes(self.process.readAllStandardOutput()).decode("utf-8", errors="replace")
        err = bytes(self.process.readAllStandardError()).decode("utf-8", errors="replace")
        self.process.deleteLater()
        self.process = None

        if "No module named ruff" in err:
            self.available = False
            return
        # Ha közben változott a szöveg, a pozíciók elcsúsznának: újrafuttatjuk
        if self.editor.toPlainText() != self._snapshot:
            self.timer.start()
            return

        try:
            items = json.loads(raw) if raw.strip() else []
        except json.JSONDecodeError:
            items = []
        # A szintaxishibákat a Python saját ellenőrzése adja (Problémák → Python),
        # itt csak a Ruff saját szabályai maradnak
        items = [dict(item, source="ruff") for item in items if not is_error(item)]
        self.results_ready.emit(items)


def ruff_fix_and_format(text: str, file_path) -> str | None:
    """Kijavítja a javítható hibákat (pl. import sorrend), majd formáz.
    Siker esetén az új szöveget adja vissza, hiba esetén None-t."""
    base = ruff_command()
    if base is None:
        return None
    steps = [
        ["check", "--fix", "--exit-zero", "--stdin-filename", str(file_path), "-"],
        ["format", "--stdin-filename", str(file_path), "-"],
    ]
    for step in steps:
        try:
            result = subprocess.run(
                base + step,
                input=text.encode("utf-8"),
                capture_output=True,
                timeout=15,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if result.returncode != 0:
            return None
        text = result.stdout.decode("utf-8")
    return text
