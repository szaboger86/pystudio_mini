# about_dialog.py
# --------------------

"""Névjegy: név, verzió, csatorna, build-infó és a futtatókörnyezet verziói."""

import platform
import subprocess

import PySide6
from PySide6.QtCore import Qt, qVersion
from PySide6.QtWidgets import QDialog, QFrame, QLabel, QPushButton, QVBoxLayout

from app_version import APP_CHANNEL, APP_NAME, APP_VERSION, BUILD_INFO, DEV_STATE
from ui.linter import ruff_command


def _ruff_version() -> str:
    command = ruff_command()
    if command is None:
        return "nincs telepítve"
    try:
        result = subprocess.run(
            [*command, "--version"], capture_output=True, timeout=5, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return "?"
    return result.stdout.decode().strip().removeprefix("ruff ") or "?"


def _pyte_version() -> str:
    try:
        from importlib.metadata import version

        return version("pyte")
    except Exception:  # noqa: BLE001 – csak tájékoztató adat
        return "?"


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)

        self.setWindowTitle("Névjegy")
        self.setMinimumWidth(380)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(10)

        title = QLabel(APP_NAME)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 20px; font-weight: bold;")

        version = QLabel(f"Verzió: {APP_VERSION}")
        version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        version.setStyleSheet("font-size: 14px;")

        channel = QLabel(APP_CHANNEL)
        channel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        channel.setStyleSheet("font-size: 13px; font-weight: bold;")

        state = QLabel(DEV_STATE)
        state.setAlignment(Qt.AlignmentFlag.AlignCenter)
        state.setWordWrap(True)

        build = QLabel(f"Build időszak: <b>{BUILD_INFO}</b>")
        build.setAlignment(Qt.AlignmentFlag.AlignCenter)

        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setFrameShadow(QFrame.Shadow.Sunken)

        sysinfo = QLabel(
            f"Python: {platform.python_version()}\n"
            f"PySide6: {PySide6.__version__}  (Qt {qVersion()})\n"
            f"Ruff: {_ruff_version()}\n"
            f"pyte (terminál): {_pyte_version()}"
        )
        sysinfo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sysinfo.setStyleSheet("font-size: 12px;")
        sysinfo.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        btn_close = QPushButton("Bezár")
        btn_close.setFixedWidth(120)
        btn_close.clicked.connect(self.accept)

        layout.addWidget(title)
        layout.addWidget(version)
        layout.addWidget(channel)
        layout.addSpacing(6)
        layout.addWidget(state)
        layout.addWidget(build)
        layout.addWidget(line)
        layout.addWidget(sysinfo)
        layout.addSpacing(10)
        layout.addWidget(btn_close, alignment=Qt.AlignmentFlag.AlignCenter)
