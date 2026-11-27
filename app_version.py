# Az ág identitása - EZ AZ EGYETLEN HELY, ahol ágonként (main / preview /
# dev) eltérő értékek vannak. Minden más fájl innen olvas:
#   - settings / theme : APP_ID -> QSettings név
#   - main_window.py   : WINDOW_TITLE
#   - Névjegy ablak    : APP_NAME, APP_VERSION, APP_CHANNEL, BUILD_INFO, DEV_STATE
#   - csomagolás       : APP_VERSION (később: packaging/deb)
#
# Merge-nél (dev -> preview -> main) ennek a fájlnak a CÉLÁG szerinti
# változata marad meg.

# Itt szerkeszd

APP_NAME = "PyStudio Mini"
APP_VERSION = "0.2.0"
APP_CHANNEL = "Fejlesztői verzió"

# Belső azonosító: QSettings szervezet/alkalmazás név (~/.config/<APP_ID>/).
# FIGYELEM: megváltoztatása = új, üres beállítások!
APP_ID = "PyStudioMini"

# Főablak címe (projekt megnyitásakor elé kerül a projekt neve).
WINDOW_TITLE = f"{APP_NAME} : {APP_CHANNEL}"

BUILD_INFO = "Fejlesztés alatt - 2026. novembertől"

DEV_STATE = (
    "Aktuális fejlesztési állapot:\n"
    "Python IDE a VSCode kiváltására (Ruff, venv, git, beépített terminál)"
)
