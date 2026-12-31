# ui/packager/wizard.py
# ---------------------

"""
Csomag készítése a projektből – formátumválasztó párbeszédablak + varázsló.

A varázsló a Filmek-Adatbázis varázslóinak mintáját követi:
  - oldalazonosítók IntEnum-ban, üdvözlő oldal illusztrációval és magyarázattal
  - minden oldal címmel és alcímmel, a végén összegzés
  - magyar gombfeliratok, wizardErrorLabel / wizardWarningLabel objectName-ek

Oldalak: Üdvözlés → Csomag adatai → Függőségek → Tartalom → Összegzés → Készítés
(az utolsó oldalon a kész csomag helye, megnyitás, mappa, telepítő parancs).
"""

from __future__ import annotations

import re
from enum import IntEnum
from pathlib import Path

from PySide6.QtCore import QRegularExpression, Qt, QThread, Signal
from PySide6.QtGui import (
    QFont,
    QGuiApplication,
    QPixmap,
    QRegularExpressionValidator,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
    QWizard,
    QWizardPage,
)

from ui.desktop import open_path, show_in_folder
from ui.packager import deps as dep_tools
from ui.packager import project_info
from ui.packager.builders import (
    BUILDERS,
    FORMATS,
    INSTALL_HINTS,
    BuildError,
    install_command,
    missing_tools,
)
from ui.packager.project_info import CATEGORIES, PackageInfo

ILLUSTRATION_SIZE = 128
APP_ICON = Path(__file__).resolve().parents[2] / "icons" / "pystudio-mini.svg"

FORMAT_DETAILS = {
    "deb": "Debian, Ubuntu, Linux Mint, KDE neon… Telepítés: apt.",
    "rpm": "Fedora, openSUSE, RHEL… Telepítés: dnf / zypper.",
    "arch": "Arch Linux, Manjaro, EndeavourOS… Telepítés: pacman. Mellé PKGBUILD is készül.",
    "flatpak": "Bármely disztribúció, elszigetelt futás. Az első építés letölti a "
               "KDE + PySide futtatókörnyezetet (~1–2 GB).",
}


class PageId(IntEnum):
    WELCOME = 0
    DETAILS = 1
    DEPENDENCIES = 2
    CONTENTS = 3
    SUMMARY = 4
    BUILD = 5


def _set_hungarian_button_texts(wiz: QWizard) -> None:
    wiz.setButtonText(QWizard.WizardButton.NextButton, "Tovább")
    wiz.setButtonText(QWizard.WizardButton.BackButton, "Vissza")
    wiz.setButtonText(QWizard.WizardButton.CancelButton, "Mégse")
    wiz.setButtonText(QWizard.WizardButton.FinishButton, "Befejezés")


def _illustration(path: str | Path) -> QLabel:
    label = QLabel()
    pix = QPixmap(str(path))
    if not pix.isNull():
        label.setPixmap(pix.scaled(ILLUSTRATION_SIZE, ILLUSTRATION_SIZE,
                                   Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation))
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return label


def _warning(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName("wizardWarningLabel")
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


# ======================================================= formátumválasztó

class FormatDialog(QDialog):
    """Első lépés: a csomagformátum kiválasztása (alapértelmezett: deb)."""

    def __init__(self, project_name: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Csomag készítése a projektből")
        self.setObjectName("packageFormatDialog")
        self.setMinimumWidth(520)

        title = QLabel(f"Milyen csomagot készítsünk a(z) <b>{project_name}</b> projektből?")
        title.setWordWrap(True)

        self.group = QButtonGroup(self)
        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addSpacing(6)
        for key, label in FORMATS.items():
            radio = QRadioButton(label)
            radio.setProperty("format", key)
            self.group.addButton(radio)
            detail = QLabel(FORMAT_DETAILS[key])
            detail.setWordWrap(True)
            detail.setContentsMargins(26, 0, 0, 6)
            detail.setObjectName("settingsDescriptionLabel")
            layout.addWidget(radio)
            layout.addWidget(detail)
            missing = missing_tools(key)
            if missing:
                note = _warning(
                    f"Hiányzik: {', '.join(t for t, _p in missing)} – telepítés: {install_command(key)}"
                    + (" (a jegyzék enélkül is elkészül)" if key == "flatpak" else "")
                )
                note.setContentsMargins(26, 0, 0, 6)
                layout.addWidget(note)
                if key != "flatpak":
                    radio.setEnabled(False)
            if key == "deb":
                radio.setChecked(True)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Tovább")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addSpacing(8)
        layout.addWidget(buttons)

    def selected_format(self) -> str:
        button = self.group.checkedButton()
        return button.property("format") if button else "deb"


# ================================================================ oldalak

class WelcomePage(QWizardPage):
    def __init__(self, wizard: PackageWizard):
        super().__init__(wizard)
        self.setTitle("Üdvözli a Csomagkészítő Varázsló")
        self.setSubTitle(f"Formátum: {FORMATS[wizard.fmt]}")
        info = wizard.info
        text = QLabel(
            f"A varázsló a(z) <b>{info.display_name}</b> projektből telepíthető csomagot készít.<br><br>"
            "A következő oldalakon ellenőrizheted a csomag adatait, a függőségeket és azt, "
            "hogy mely fájlok kerüljenek bele. Az adatokat a program felderítette – "
            "a választásaidat projektenként megjegyzi.<br><br>"
            f"<i>{FORMAT_DETAILS[wizard.fmt]}</i>"
        )
        text.setWordWrap(True)
        row = QHBoxLayout()
        row.addWidget(_illustration(info.icon or APP_ICON), 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(text, 1, Qt.AlignmentFlag.AlignVCenter)
        layout = QVBoxLayout(self)
        layout.addStretch()
        layout.addLayout(row)
        command = install_command(wizard.fmt)
        if command:
            layout.addSpacing(12)
            layout.addWidget(_warning(
                f"Az építéshez szükséges program hiányzik. Telepítés:\n{command}"
                + ("\n(A Flatpak jegyzék ettől még elkészül.)" if wizard.fmt == "flatpak" else "")
            ))
        layout.addStretch()


# Erről az ágról nem készül csomag: folyamatosan változó fejlesztői ág, nincs rajta kiadott állapot
BLOCKED_BRANCH = "dev"


class DetailsPage(QWizardPage):
    def __init__(self, wizard: PackageWizard):
        super().__init__(wizard)
        self.wiz = wizard
        info = wizard.info
        self.setTitle("A csomag adatai")
        self.setSubTitle("A felderített értékek szerkeszthetők; a csomagnév csak kisbetű, szám, . + - lehet.")

        self.display_name = QLineEdit(info.display_name)
        self.slug = QLineEdit(info.slug)
        self.slug.setValidator(QRegularExpressionValidator(QRegularExpression(r"[a-z0-9][a-z0-9.+-]*")))
        self.version = QLineEdit(info.version)
        self.summary = QLineEdit(info.summary)
        self.maintainer = QLineEdit(info.maintainer)
        self.license = QLineEdit(info.license)
        self.category = QComboBox()
        for key, label in CATEGORIES.items():
            self.category.addItem(f"{label} ({key})", key)
        self.category.setCurrentIndex(max(0, self.category.findData(info.category)))

        root = info.root_path
        self.entry = QComboBox()
        self.entry.setEditable(True)
        candidates = sorted(
            p.relative_to(root).as_posix()
            for p in list(root.glob("*.py")) + list(root.glob("*/*.py"))
            if p.name in ("main.py", "app.py", "__main__.py") or p.parent == root
        )
        self.entry.addItems(candidates or [info.entry])
        self.entry.setCurrentText(info.entry)

        self.icon = QLineEdit(info.icon)
        self.icon_preview = QLabel()
        self.icon_preview.setFixedSize(40, 40)
        browse = QPushButton("Tallózás…")
        browse.clicked.connect(self._browse_icon)
        icon_row = QHBoxLayout()
        icon_row.addWidget(self.icon_preview)
        icon_row.addWidget(self.icon, 1)
        icon_row.addWidget(browse)
        self.icon.textChanged.connect(self._update_preview)
        self._update_preview()

        self.terminal = QCheckBox("Terminálban fusson (parancssoros program)")
        self.terminal.setChecked(info.terminal)

        form = QFormLayout(self)
        form.addRow("Megjelenő név:", self.display_name)
        form.addRow("Csomagnév:", self.slug)
        form.addRow("Verzió:", self.version)
        form.addRow("Rövid leírás:", self.summary)
        form.addRow("Karbantartó:", self.maintainer)
        form.addRow("Licenc:", self.license)
        form.addRow("Menükategória:", self.category)
        form.addRow("Belépési pont:", self.entry)
        form.addRow("Ikon:", icon_row)
        form.addRow("", self.terminal)

        self.flatpak_id = QLineEdit(info.flatpak_id)
        if wizard.fmt == "flatpak":
            form.addRow("Flatpak azonosító:", self.flatpak_id)

        # Forrás: munkamappa vagy git-ág commitolt állapota (mint a Build and Backup)
        self.source = QComboBox()
        self.source.addItem("Munkamappa (a jelenlegi állapot, mentetlen nélkül)", "")
        for branch in project_info.git_branches(root):
            self.source.addItem(f"Git-ág: {branch} (commitolt állapot)", branch)
        self.source.setCurrentIndex(max(0, self.source.findData(info.git_ref)))
        if self.source.count() > 1:
            form.addRow("Forrás:", self.source)

        self.own_script = QCheckBox("A projekt saját packaging/deb/build_deb.sh csomagolója")
        self._own_available = (
            wizard.fmt == "deb" and (root / "packaging" / "deb" / "build_deb.sh").is_file()
        )
        self.own_script.setChecked(info.use_own_script and self._own_available)
        if self._own_available:
            form.addRow("Csomagoló:", self.own_script)
            self.own_script.toggled.connect(self._own_script_toggled)

        self.error = QLabel()
        self.error.setObjectName("wizardErrorLabel")
        self.error.setWordWrap(True)  # a hosszú indoklás tördelődjön, ne tágítsa az ablakot
        form.addRow("", self.error)

        self.source.currentIndexChanged.connect(self._refresh_block)

    def _blocked_branch(self) -> str:
        """A „dev" ág neve, ha a csomag forrása az (munkamappánál: a most kiválasztott ág); különben üres."""
        ref = self.source.currentData() or project_info.current_branch(self.wiz.info.root_path)
        return ref if ref == BLOCKED_BRANCH else ""

    def _refresh_block(self):
        blocked = self._blocked_branch()
        if blocked:
            reason = (
                f"A „{blocked}” ágból nem készíthető csomag: ez a folyamatosan változó fejlesztői ág, "
                "nincs rajta kiadott, megbízható állapot. Válts a preview vagy a main ágra "
                "(vagy másik, pl. teszt ágra), esetleg válaszd forrásnak azt."
            )
            self.error.setText(reason)
        else:
            reason = ""
            self.error.clear()
        next_button = self.wiz.button(QWizard.WizardButton.NextButton)
        if next_button is not None:
            # Rich text: a tooltip is tördelődik (sima szöveg egy sorban maradna)
            next_button.setToolTip(f"<div style='width: 320px'>{reason}</div>" if reason else "")
        self.completeChanged.emit()

    def isComplete(self) -> bool:
        return not self._blocked_branch()

    def _own_script_toggled(self, on: bool):
        # A saját csomagoló mindent maga intéz: az adatmezők ilyenkor nem számítanak
        for widget in (self.display_name, self.slug, self.version, self.summary, self.maintainer,
                       self.license, self.category, self.entry, self.icon, self.terminal):
            widget.setEnabled(not on)

    def _uses_own_script(self) -> bool:
        return self._own_available and self.own_script.isChecked()

    def initializePage(self):
        self._own_script_toggled(self._uses_own_script())
        self._refresh_block()

    def cleanupPage(self):
        next_button = self.wiz.button(QWizard.WizardButton.NextButton)
        if next_button is not None:
            next_button.setToolTip("")  # a Vissza gombbal elhagyva ne maradjon ott a tooltip
        super().cleanupPage()

    def _browse_icon(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Ikon kiválasztása", self.wiz.info.root, "Képek (*.svg *.png)"
        )
        if path:
            self.icon.setText(path)

    def _update_preview(self):
        pix = QPixmap(self.icon.text())
        self.icon_preview.setPixmap(
            pix.scaled(40, 40, Qt.AspectRatioMode.KeepAspectRatio,
                       Qt.TransformationMode.SmoothTransformation) if not pix.isNull() else QPixmap()
        )

    def validatePage(self) -> bool:
        if self._blocked_branch():
            return False
        info = self.wiz.info
        info.use_own_script = self._uses_own_script()
        info.git_ref = self.source.currentData() or ""
        if info.use_own_script:
            return True
        if not self.slug.text() or not self.version.text().strip():
            self.error.setText("A csomagnév és a verzió nem lehet üres.")
            return False
        if not (info.root_path / self.entry.currentText()).is_file() and not info.git_ref:
            self.error.setText(f"A belépési pont nem létezik: {self.entry.currentText()}")
            return False
        if self.wiz.fmt == "flatpak" and not re.fullmatch(r"[A-Za-z][\w-]*(\.[A-Za-z][\w-]*){2,}",
                                                           self.flatpak_id.text()):
            self.error.setText("A Flatpak azonosító fordított domain formátumú kell legyen (pl. io.github.nev.Program).")
            return False
        info.display_name = self.display_name.text().strip()
        info.slug = self.slug.text().strip()
        info.version = self.version.text().strip()
        info.summary = self.summary.text().strip() or info.display_name
        info.maintainer = self.maintainer.text().strip()
        info.license = self.license.text().strip() or "Proprietary"
        info.category = self.category.currentData()
        info.entry = self.entry.currentText().strip()
        info.icon = self.icon.text().strip()
        info.terminal = self.terminal.isChecked()
        info.flatpak_id = self.flatpak_id.text().strip()
        self.error.clear()
        return True

    def nextId(self) -> int:
        return PageId.SUMMARY if self._uses_own_script() else PageId.DEPENDENCIES


class DependenciesPage(QWizardPage):
    def __init__(self, wizard: PackageWizard):
        super().__init__(wizard)
        self.wiz = wizard
        self.setTitle("Függőségek")
        flatpak = wizard.fmt == "flatpak"
        self.setSubTitle(
            "A Flatpak a PySide6-ot a futtatókörnyezetből kapja; a többi Python-csomagot pip telepíti."
            if flatpak else
            "A requirements.txt, a pyproject.toml és a kód import-jai alapján. "
            "A rendszercsomag neve szerkeszthető; a sárga sorok csak tippek."
        )
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(
            ["Python-csomag", "Honnan", "pip-csomag" if flatpak else "Rendszercsomag"]
        )
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)

        add = QPushButton("Sor hozzáadása")
        add.clicked.connect(lambda: self._add_row("", "kézi", "", True))
        remove = QPushButton("Kijelölt törlése")
        remove.clicked.connect(lambda: [self.table.removeRow(r.row()) for r in
                                        sorted(self.table.selectionModel().selectedRows(), reverse=True)])
        buttons = QHBoxLayout()
        buttons.addWidget(add)
        buttons.addWidget(remove)
        buttons.addStretch()

        layout = QVBoxLayout(self)
        layout.addWidget(self.table)
        layout.addLayout(buttons)

    def _add_row(self, pip: str, source: str, system: str, known: bool):
        row = self.table.rowCount()
        self.table.insertRow(row)
        for col, text in enumerate((pip, source, system)):
            item = QTableWidgetItem(text)
            if col < 2:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            if not known:
                item.setBackground(Qt.GlobalColor.yellow)
                item.setForeground(Qt.GlobalColor.black)
                item.setToolTip("Ismeretlen csomag: a név csak tipp, ellenőrizd!")
            self.table.setItem(row, col, item)

    def initializePage(self):
        info, fmt = self.wiz.info, self.wiz.fmt
        self.table.setRowCount(0)
        found, qt_modules = dep_tools.collect(info.root_path, info.include)
        self.wiz.pip_dependencies = [d.pip_name for d in found if d.pip_name != "pyside6"]
        if fmt == "flatpak":
            for dep in found:
                if dep.pip_name != "pyside6":
                    self._add_row(dep.pip_name, dep.source, dep.pip_name, True)
            return
        self._add_row("python", "—", dep_tools.PYTHON_PACKAGE[fmt], True)
        for dep in found:
            for package in dep_tools.system_packages(dep, fmt, qt_modules):
                self._add_row(dep.pip_name, dep.source, package, dep.known)

    def validatePage(self) -> bool:
        values = []
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 2)
            text = item.text().strip() if item else ""
            if text and text not in values:
                values.append(text)
        if self.wiz.fmt == "flatpak":
            self.wiz.pip_dependencies = values
        else:
            self.wiz.info.depends = values
        return True


class ContentsPage(QWizardPage):
    def __init__(self, wizard: PackageWizard):
        super().__init__(wizard)
        self.wiz = wizard
        self.setTitle("A csomag tartalma")
        self.setSubTitle(
            "Mely felső szintű fájlok és mappák kerüljenek a csomagba. Alapból: a belépési pont, "
            "a Python-modulok és -csomagok, az erőforrás-mappák és a licenc."
        )
        self.list = QListWidget()
        self.error = QLabel()
        self.error.setObjectName("wizardErrorLabel")
        layout = QVBoxLayout(self)
        layout.addWidget(self.list)
        layout.addWidget(self.error)

    def initializePage(self):
        info = self.wiz.info
        self.list.clear()
        for name in project_info.top_level_entries(info.root_path):
            item = QListWidgetItem(name + ("/" if (info.root_path / name).is_dir() else ""))
            item.setData(Qt.ItemDataRole.UserRole, name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if name in info.include else Qt.CheckState.Unchecked)
            self.list.addItem(item)

    def validatePage(self) -> bool:
        chosen = [
            self.list.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self.list.count())
            if self.list.item(i).checkState() == Qt.CheckState.Checked
        ]
        entry_top = self.wiz.info.entry.split("/")[0]
        if entry_top not in chosen:
            self.error.setText(f"A belépési pontot ({self.wiz.info.entry}) tartalmazó elem nincs kijelölve.")
            return False
        self.wiz.info.include = chosen
        self.error.clear()
        return True


class SummaryPage(QWizardPage):
    def __init__(self, wizard: PackageWizard):
        super().__init__(wizard)
        self.wiz = wizard
        self.setTitle("Összegzés")
        self.setSubTitle("Ellenőrizd az adatokat. A „Csomag készítése” gombbal indul az építés.")
        # Oldalszintű felirat: a QWizard lapváltáskor a globális feliratot visszaállítaná
        self.setButtonText(QWizard.WizardButton.NextButton, "Csomag készítése")
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.out_dir = QLineEdit()
        browse = QPushButton("Tallózás…")
        browse.clicked.connect(self._browse)
        out_row = QHBoxLayout()
        out_row.addWidget(QLabel("Kimeneti mappa:"))
        out_row.addWidget(self.out_dir, 1)
        out_row.addWidget(browse)
        layout = QVBoxLayout(self)
        layout.addWidget(self.text)
        layout.addStretch()
        layout.addLayout(out_row)

    def _browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Kimeneti mappa", self.out_dir.text(),
                                                  QFileDialog.Option(0))
        if folder:
            self.out_dir.setText(folder)

    def initializePage(self):
        info, fmt = self.wiz.info, self.wiz.fmt
        self.out_dir.setText(info.out_dir)
        if info.use_own_script:
            self.text.setText(
                f"<b>Formátum:</b> {FORMATS[fmt]}<br>"
                "<b>Csomagoló:</b> a projekt saját packaging/deb/build_deb.sh-ja "
                "(a kimenet a projekt build/ mappájába kerül)"
            )
            self.out_dir.setEnabled(False)
            return
        self.out_dir.setEnabled(True)
        depends = self.wiz.pip_dependencies if fmt == "flatpak" else info.depends
        source = f"git-ág: {info.git_ref} (commitolt állapot)" if info.git_ref else "munkamappa"
        self.text.setText(
            f"<b>Formátum:</b> {FORMATS[fmt]}<br>"
            f"<b>Név:</b> {info.display_name} &nbsp; <b>Csomag:</b> {info.slug} &nbsp; "
            f"<b>Verzió:</b> {info.version}<br>"
            f"<b>Leírás:</b> {info.summary}<br>"
            f"<b>Karbantartó:</b> {info.maintainer.replace('<', '&lt;')} &nbsp; <b>Licenc:</b> {info.license}<br>"
            f"<b>Indítás:</b> {info.entry} &nbsp; <b>Menü:</b> {CATEGORIES.get(info.category, info.category)}<br>"
            f"<b>Forrás:</b> {source}<br>"
            f"<b>Tartalom:</b> {', '.join(info.include)}<br>"
            f"<b>{'pip-csomagok' if fmt == 'flatpak' else 'Függőségek'}:</b> "
            f"{', '.join(depends) or '—'}"
        )

    def validatePage(self) -> bool:
        self.wiz.info.out_dir = self.out_dir.text().strip() or str(self.wiz.info.root_path / "build")
        project_info.save(self.wiz.info)
        return True


class BuildWorker(QThread):
    log = Signal(str)
    done = Signal(bool, str)  # (siker, csomag útvonala vagy hibaüzenet)

    def __init__(self, fmt: str, info: PackageInfo, pip_packages: list[str], parent=None):
        super().__init__(parent)
        self.fmt, self.info, self.pip_packages = fmt, info, pip_packages

    def run(self):
        try:
            if self.fmt == "flatpak":
                result = BUILDERS["flatpak"](self.info, self.log.emit, self.pip_packages)
            else:
                result = BUILDERS[self.fmt](self.info, self.log.emit)
        except BuildError as exc:
            self.done.emit(False, str(exc))
        except Exception as exc:  # noqa: BLE001 – a varázsló ne omoljon össze
            self.done.emit(False, f"Váratlan hiba: {exc}")
        else:
            self.done.emit(True, str(result))


class BuildPage(QWizardPage):
    def __init__(self, wizard: PackageWizard):
        super().__init__(wizard)
        self.wiz = wizard
        self.setTitle("Csomag készítése")
        self.setSubTitle("A napló alább látható. Az építés közben a varázsló nem zárható be.")
        self._done = False
        self._result: Path | None = None
        self.worker: BuildWorker | None = None

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        font = QFont("Monospace", 9)
        font.setStyleHint(QFont.StyleHint.Monospace)
        self.log.setFont(font)

        self.result = QLabel()
        self.result.setWordWrap(True)
        self.result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self.open_button = QPushButton("Megnyitás")
        self.open_button.setToolTip("A csomag megnyitása az alapértelmezett programmal (KDE: Discover)")
        self.open_button.clicked.connect(lambda: self._report(open_path(self._result), "a csomagot"))
        self.folder_button = QPushButton("Mappa megnyitása")
        self.folder_button.setToolTip("A fájlkezelő megnyitása, a kész csomag kijelölve")
        self.folder_button.clicked.connect(
            lambda: self._report(show_in_folder(self._result), "a mappát")
        )
        self.command = QLineEdit()
        self.command.setReadOnly(True)
        self.copy_button = QPushButton("Másolás")
        self.copy_button.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.command.text()))

        self.result_box = QWidget()
        box = QVBoxLayout(self.result_box)
        box.setContentsMargins(0, 0, 0, 0)
        buttons = QHBoxLayout()
        buttons.addWidget(self.open_button)
        buttons.addWidget(self.folder_button)
        buttons.addStretch()
        command_row = QHBoxLayout()
        command_row.addWidget(QLabel("Telepítés:"))
        command_row.addWidget(self.command, 1)
        command_row.addWidget(self.copy_button)
        box.addLayout(buttons)
        box.addLayout(command_row)
        self.result_box.hide()

        layout = QVBoxLayout(self)
        layout.addWidget(self.progress)
        layout.addWidget(self.log, 1)
        layout.addWidget(self.result)
        layout.addWidget(self.result_box)

    def _report(self, ok: bool, what: str):
        if not ok:
            self.result.setText(
                self.result.text() + f"\n\nNem sikerült megnyitni {what} – nincs xdg-open? "
                "(sudo apt install xdg-utils)"
            )

    def initializePage(self):
        self._done = False
        self._result = None
        self.log.clear()
        self.result.clear()
        self.result.setObjectName("")
        self.result_box.hide()
        self.progress.show()
        self.wiz.button(QWizard.WizardButton.BackButton).setEnabled(False)
        self.wiz.button(QWizard.WizardButton.CancelButton).setEnabled(False)
        self.worker = BuildWorker(self.wiz.fmt, self.wiz.info, self.wiz.pip_dependencies, self)
        self.worker.log.connect(self._append)
        self.worker.done.connect(self._finished)
        self.worker.start()

    def _append(self, text: str):
        self.log.moveCursor(self.log.textCursor().MoveOperation.End)
        self.log.insertPlainText(text)
        self.log.ensureCursorVisible()

    def _finished(self, ok: bool, message: str):
        self._done = True
        self.progress.hide()
        self.wiz.button(QWizard.WizardButton.CancelButton).setEnabled(True)
        self.wiz.button(QWizard.WizardButton.BackButton).setEnabled(True)
        if ok:
            self._result = Path(message)
            self.result.setObjectName("wizardSuccessLabel")
            self.result.setText(f"✔ Kész! A csomag ide került:\n{self._result}")
            self.command.setText(INSTALL_HINTS[self.wiz.fmt].format(path=self._result))
            self.result_box.show()
        else:
            self.result.setObjectName("wizardErrorLabel")
            self.result.setText(f"✖ Nem sikerült:\n{message}")
            if self.wiz.fmt == "flatpak":
                manifest_dir = Path(self.wiz.info.out_dir) / "flatpak"
                if manifest_dir.is_dir():
                    self._result = manifest_dir / f"{self.wiz.info.flatpak_id}.json"
                    self.folder_button.show()
                    self.open_button.hide()
                    self.result_box.show()
                    self.command.setText(install_command("flatpak"))
        self.result.style().unpolish(self.result)
        self.result.style().polish(self.result)
        self.completeChanged.emit()

    def isComplete(self) -> bool:
        return self._done


class PackageWizard(QWizard):
    def __init__(self, root: Path, fmt: str, parent=None):
        super().__init__(parent)
        self.setObjectName("packageWizard")
        self.setWindowTitle("Csomag készítése a projektből")
        self.setWizardStyle(QWizard.WizardStyle.ModernStyle)
        self.setOption(QWizard.WizardOption.NoBackButtonOnLastPage, True)
        self.resize(760, 680)
        _set_hungarian_button_texts(self)
        self.fmt = fmt
        self.info = project_info.load(root)
        self.pip_dependencies: list[str] = []

        self.setPage(PageId.WELCOME, WelcomePage(self))
        self.setPage(PageId.DETAILS, DetailsPage(self))
        self.setPage(PageId.DEPENDENCIES, DependenciesPage(self))
        self.setPage(PageId.CONTENTS, ContentsPage(self))
        self.setPage(PageId.SUMMARY, SummaryPage(self))
        self.setPage(PageId.BUILD, BuildPage(self))
        self.setStartId(PageId.WELCOME)

    def reject(self):
        build_page = self.page(PageId.BUILD)
        if build_page.worker is not None and build_page.worker.isRunning():
            return  # építés közben nem zárható be
        super().reject()


def run_package_wizard(root: Path, parent=None) -> None:
    """Belépési pont a főablakból: formátumválasztó, majd a varázsló."""
    dialog = FormatDialog(root.name, parent)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return
    wizard = PackageWizard(root, dialog.selected_format(), parent)
    wizard.exec()
