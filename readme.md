
# Project szerkezete:

pystudio_mini/
├── main.py                  # Indítás (QApplication + MiniIDE); argumentum: mappa vagy fájl
├── icons/                   # Alkalmazásikon (pystudio-mini.svg)
├── packaging/deb/           # build_deb.sh, control.in, .desktop
├── teszt/                   # teszt.html + teszt.css + teszt.md az előnézet kipróbálásához
├── app_version.py           # Ág-identitás: név, verzió, csatorna (EGYETLEN hely, ágonként eltér)
└── ui/
    ├── __init__.py
    ├── highlighter.py         # PythonHighlighter (szintaxis-kiemelés, többsoros stringek)
    ├── editor.py              # LineNumberArea + CodeEditor
    ├── linter.py              # RuffLinter (élő ellenőrzés) + ruff_fix_and_format
    ├── interpreter.py         # venv / Python értelmező és projektgyökér felderítése
    ├── terminal.py            # Külső terminál (Konsole, GNOME Terminal, ...) indítása
    ├── terminal_widget.py     # Beépített terminál (pty + pyte), venv aktiválva
    ├── settings.py            # Beállítások (QSettings) + Beállítások ablak
    ├── theme.py               # Stílus + színmód + szerkesztő-téma betöltése, Python-oldali színek
    ├── color_scheme.py        # to_dark_qss (sötét a világosból), paletták, rendszerikonok
    ├── icons.py               # Saját SVG-ikonok – csak tartalék, ha nincs rendszer-ikontéma
    ├── about_dialog.py        # Névjegy (verzió, csatorna, futtatókörnyezet)
    ├── fonts.py               # Szerkesztő/terminál betűtípus (KDE fixed → JetBrains Mono → Hack …)
    ├── styles/
    │   ├── breeze_style.qss   # Stílusok (világos); a sötétet a program állítja elő
    │   ├── modern_style.qss
    │   ├── classic_style.qss
    │   ├── *_style_dark.qss   # kézi finomhangolás sötét módhoz
    │   └── icons/             # nyíl / bezáró SVG-k ({{ARROW_DOWN}}, {{CLOSE}} helyőrzők)
    ├── problems.py            # Problémák: fájl → Python / Ruff → hibák (összecsukható)
    ├── checks.py              # A Python saját ellenőrzése (compile: szintaxis, SyntaxWarning)
    ├── preview.py             # Élő Markdown / HTML előnézet (QtWebEngine; tartalék: QTextBrowser)
    ├── view_prefs.py          # A Nézet menü pipálható beállításai
    ├── templates.py           # Új fájlok kezdősablonjai (.html, .md, .css, .sh, .py)
    ├── packager/              # Csomag készítése a projektből: deb, rpm, Arch, Flatpak (varázsló)
    ├── git.py                 # Git állapot + helyi ágak (csak helyi műveletek, nincs push)
    ├── git_ops.py             # Commit, pillanatkép, előzmények, visszavonás, visszaállás
    ├── git_panel.py           # Git nézet az oldalsávban
    ├── desktop.py             # Fájlok/mappák/linkek megnyitása (xdg-open, fájlkezelő)
    ├── tabs.py                # Kétsoros fülek (fájlnév + projekt/almappa)
    ├── project_tree.py        # ProjectFilterProxy + ProjectTreeWidget
    └── main_window.py         # MiniIDE főablak, ablakkezelés, állapotsor, futtatás



# Telepítés: 

  `.venv/bin/pip install -r requirements.txt`
  `Indítás:   .venv/bin/python main.py [mappa vagy fájl]`


# Gyorsbillentyűk:

  Ctrl+N         Új fájl (sablonnal)       Ctrl+Shift+N   Új mappa
  Ctrl+O         Mappa megnyitása          Ctrl+Shift+O   Fájl megnyitása
  Ctrl+S         Mentés                    Ctrl+Shift+S   Mentés másként
  F2 / Del       Átnevezés / Kukába (fa)   Ctrl+Shift+I   Ruff: javítás és formázás
  F5             Futtatás (Beállítások)    Ctrl+F5        Futtatás külső terminálban
  Shift+F5       Leállítás / Ctrl+C
  Ctrl+,         Beállítások               Ctrl+Shift+C/V Másolás/beillesztés a terminálban
  Ctrl+J         Alsó panel ki/be          Ctrl+Shift+V   Előnézet (Markdown, HTML)
  Ctrl+Shift+J   Terminál



# Megjelenés (a Pénzügyi Napló mintájára): Beállítások (Ctrl+,) → Megjelenés.

  Stílus (Breeze / Modern / Klasszikus) = ui/styles/<név>_style.qss, világos színekkel.
  Sötét színmód: a program a világos QSS-ből állítja elő (to_dark_qss), utána jön
  a <név>_style_dark.qss. Ikonok: rendszertéma (Breeze; sötétben breeze-dark).
  A szerkesztő színei külön választhatók (ui/theme.py EDITOR).

Git (állapotsor bal oldala): ág neve, ● módosított, +új fájlok, ✔ tiszta, ⚠ ütközés.
Kattintásra: helyi ágak (perjeles ágak almenüben), váltás, új ág, git init.
Ágváltáskor a nem mentett fájlokat menteni kell; utána a nyitott fájlok újratöltődnek.
Nem commitolt változások ágváltáskor (Beállítások → Git), alapból VSCode-szerűen:
  a változások jönnek az új ágra (git switch); ütközésnél kérdez:
  Félretétel és váltás (Stash & Checkout) / Változások átvitele (Migrate Changes) /
  Eldobás és váltás (Force Checkout – biztonságból mégis stash-be kerül).
  Választható még: „Mindig kérdezzen” és „Ágonkénti automatikus félretétel (auto-stash)”.

Csomagolás (.deb) – a Pénzügyi Napló mintájára:
  bash packaging/deb/build_deb.sh        → build/pystudio-mini.deb
  (vagy a Build and Backup programból: a projekt „(alap)” változata)
  sudo apt install ./build/pystudio-mini.deb
A csomag a RENDSZER PySide6-ját (python3-pyside6.*, Qt 6.8) és a python3-pyte-t
használja; a fejlesztői .venv (pip-es PySide6) nem kerül bele. A Ruff nincs a Debian
tárolókban, ezért a build a gépen talált Ruff binárist a csomagba teszi (/usr/lib/pystudio-mini/ruff;
a csomag ettől amd64 lesz). Ha a gépen is van Ruff (pl. pipx install ruff), a program azt használja.
Wayland-ikon: telepítve a .desktop fájlból (setDesktopFileName), fejlesztés közben
a setWindowIcon-ból (xdg-toplevel-icon protokoll, KWin 6.2+).

Nézet menü: projektfa, alsó panel, állapotsor, előnézet ki/be; eszköztár stílusa;
Ruff-ellenőrzés és ErrorLens (hibaüzenet a sor végén) ki/be. Az állapotuk megmarad.
QSS ≠ CSS: a QSS a Qt-ablakokat formázza (ui/styles/*.qss), a CSS a HTML-oldalakat.

Csomag készítése a projektből (Futtatás menü): formátumválasztó (deb / rpm / Arch / Flatpak),
majd varázsló: adatok → függőségek → tartalom → összegzés → készítés. Forrás lehet a munkamappa
vagy egy git-ág commitolt állapota; deb-nél a projekt saját build_deb.sh-ja is választható.
Szükséges eszközök: deb – dpkg-deb; rpm – sudo apt install rpm; Arch – zstd;
Flatpak – sudo apt install flatpak-builder (az első építés ~1–2 GB futtatókörnyezetet tölt le).

Oldalsáv: bal szélén függőleges ikonsor – Mappanézet / Git. A Git nézetben: commit üzenet +
Commit (csak a kipipált fájlok) / Pillanatkép, Változások (dupla klikk: különbség), Ágak útja
(dev →(n)→ preview →(m)→ main), Commitok (jobb klikk: megtekintés, fájl visszaállítása,
visszavonás új commitban, új ág innen, visszaállás – előtte mentő ág: mentes/<ág>-<idő>).
Build and Backup: Futtatás menü / eszköztár – a külön programot indítja (build-gui).



# A Pillanatkép gomb:

 (self.snapshot_button → do_snapshot()) egy gyors lokális commitot hoz létre a munkamappa aktuális változásaiból, külön commit-üzenet begépelése nélkül:   

  - Ellenőrzés (git_panel.py): Megnézi, van-e egyáltalán módosított/új/törölt fájl a repóban (git_ops.changes(self.root)). Ha nincs, kiírja, hogy nincs mit       menteni.   
  
  - Mentés előtti visszahívás (before_git()): Ha van változás, meghívja a főablak before_git() callbackjét (például a nyitott szerkesztőfülek mentése miatt).   
  - Minden változás színpadra állítása és commitolása (git_ops.snapshot(root)):   
          - Lefuttatja a git add -A parancsot (tehát az összes változást és új fájlt is felveszi).   
          - Egy időbélyeges commitot csinál WIP: pillanatkép ÉÉÉÉ-HH-NN ÓÓ:PP üzenettel (git commit -m ...).   
          
  - Visszajelzés és frissítés: Frissíti a panel nézetét (refresh()), és üzenettel jelzi, hogy elkészült a pillanatkép.   