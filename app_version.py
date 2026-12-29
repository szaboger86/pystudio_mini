# Az ág identitása - EZ AZ EGYETLEN HELY, ahol ágonként (main / preview /
# dev) eltérő értékek vannak. Minden más fájl innen olvas:
#   - settings / theme : APP_ID -> QSettings név
#   - main_window.py   : APP_NAME (ablakcím; forrásból futtatva + " : Fejlesztői")
#   - Névjegy ablak    : APP_NAME, APP_VERSION, APP_CHANNEL, BUILD_INFO, DEV_STATE
#   - csomagolás       : APP_VERSION (a git-tagből: version_info.py, nincs kézi emelés)
#
# Merge-nél (dev -> preview -> main) ennek a fájlnak a CÉLÁG szerinti
# változata marad meg.

# Itt szerkeszd

from version_info import compute_version

APP_NAME = "PyStudio Mini"
APP_VERSION = compute_version()  # a git-tagből (version_info.py), nem kézzel emelt
APP_CHANNEL = "Fejlesztői verzió"

# Belső azonosító: QSettings szervezet/alkalmazás név (~/.config/<APP_ID>/).
# FIGYELEM: megváltoztatása = új, üres beállítások!
APP_ID = "PyStudioMini"

BUILD_INFO = "Fejlesztés alatt - 2026. novembertől"

DEV_STATE = (
    "Aktuális fejlesztési állapot:\n"
    "Python IDE (Ruff, venv, terminál, AI-segédek) – Git és GitHub: ⇅ Szinkronizálás két gép között\n"
    "További részletek: fejlesztesi-allapot.md"
)
