import sys
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QLibraryInfo, QLocale, Qt, QTranslator
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from ui import app_log
from ui.log_window import show_previous_problems
from ui.main_window import MiniIDE
from ui.theme import apply_theme


def _install_qt_translation(app: QApplication):
    """A Qt saját szövegei (OK/Mégse gombok, fájlválasztó...) magyarul.
    A PySide6 saját fordításait használjuk, nem a rendszerét."""
    translator = QTranslator(app)
    folder = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if translator.load(QLocale("hu_HU"), "qtbase", "_", folder):
        app.installTranslator(translator)


def main():
    # Napló (Súgó → Napló…): indulás/kilépés, kivételek, leállítási jelek, összeomlás
    app_log.setup()
    # A QtWebEngine (Markdown/HTML előnézet) igényli, hogy ez az alkalmazás előtt legyen beállítva
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName("PyStudio Mini")
    # Wayland alatt ez köti össze az ablakot a .desktop fájllal (tálca-ikon, név)
    app.setDesktopFileName("pystudio-mini")
    # Telepítve a hicolor témából, fejlesztés közben a projekt icons/ mappájából
    app.setWindowIcon(
        QIcon.fromTheme(
            "pystudio-mini", QIcon(str(Path(__file__).resolve().parent / "icons" / "pystudio-mini.svg"))
        )
    )
    _install_qt_translation(app)
    # SIGTERM / SIGHUP / SIGINT: naplózás + vészmentés + szabályos kilépés
    app_log.install_qt(app, lambda _name: MiniIDE.emergency_quit())
    apply_theme(app)

    window = MiniIDE()
    # Parancssori argumentumok: mappa → projekt, fájl → megnyitás (szükség esetén új ablakban);
    # nélkülük a legutóbbi munkamenet jön vissza (Beállítások → Általános → Indításkor)
    if len(app.arguments()) == 1:
        MiniIDE.restore_session(window)
    for arg in app.arguments()[1:]:
        path = Path(arg)
        if path.is_dir():
            window.open_project_folder(path)
        elif path.is_file():
            window.open_path(path)
    window.show()
    # Összeomlás után: a nem mentett szövegek visszaállítása (ui/local_history.py)
    MiniIDE.offer_recovery(window)
    # Ha az előző futás összeomlott / kilőtték: mi történt (részletek a naplóban)
    show_previous_problems(window)
    code = app.exec()
    app_log.mark_exit(code)
    sys.exit(code)


if __name__ == "__main__":
    main()
