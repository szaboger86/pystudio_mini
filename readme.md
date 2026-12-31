<p align="center">
  <img src="icons/pystudio-mini.svg" alt="PyStudio Mini ikon" width="96">
</p>

<h1 align="center">PyStudio Mini</h1>

<p align="center">
  Könnyű, magyar nyelvű Python fejlesztőkörnyezet Linuxra, beépített Git- és GitHub-kezeléssel.
</p>

![A PyStudio Mini főablaka: Git nézet, szerkesztő és beépített terminál](docs/kepernyokep.png)

A PyStudio Mini egy saját fejlesztésű Python IDE, amely a VS Code kiváltására készül,
elsősorban Debian és KDE Plasma alá. A projekt aktív fejlesztés alatt áll.

> **Megjegyzés az AI-közreműködésről:** A kód nagy része AI (Claude) segítségével
> készült, emberi tervezés, irányítás és folyamatos ellenőrzés mellett. A
> funkcionalitásért és a projekt irányáért a szerző felel.

## Mit tud?

| Terület | Mit kínál |
|---|---|
| **Szerkesztő** | Szintaxiskiemelés, kódkiegészítés, keresés és csere, minimap, helyi előzmények |
| **Ellenőrzés** | Élő Python- és Ruff-ellenőrzés a sorok végén, formázás egy gombbal |
| **Futtatás** | Beépített terminál, a projekt virtuális környezetének (venv) felismerése |
| **Git** | Commit, ágak, tagek, félretett változások, ütközések feloldása grafikus felületen |
| **GitHub** | Új tároló létrehozása, projekt letöltése, minden ág szinkronizálása egy gombbal |
| **Előnézet** | Élő Markdown- és HTML-előnézet |
| **Csomagkészítés** | Varázsló `.deb`, `.rpm`, Arch és Flatpak csomaghoz |
| **AI-segédek** | Kódmagyarázat, commitüzenet-javaslat és Claude Code panel (nem kötelező) |
| **Megjelenés** | Breeze, Modern és Klasszikus stílus, világos és sötét mód |

A funkciók részletes listája: [fejlesztesi-allapot.md](fejlesztesi-allapot.md)

## Telepítés

```bash
git clone https://github.com/szaboger86/pystudio_mini.git
cd pystudio_mini
```

### Futtatás forrásból

Python 3.11 vagy újabb és a `python3-venv` csomag kell hozzá.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python main.py
```

Indításkor megadható egy mappa vagy fájl is: `.venv/bin/python main.py ~/Projects/projektem`

### Debian csomagból

```bash
bash packaging/deb/build_deb.sh
sudo apt install ./build/pystudio-mini.deb
```

A csomag a rendszer PySide6-ját használja, ezért olyan kiadás kell hozzá, amelynek a
tárolójában megvannak a `python3-pyside6` csomagok (például Debian 13).

## Gyakori gyorsbillentyűk

| Billentyű | Művelet |
|---|---|
| `Ctrl+O` | Mappa megnyitása projektként |
| `Ctrl+Alt+N` | Új projekt |
| `Ctrl+S` | Mentés |
| `Ctrl+R` | Oldal újratöltése (az aktív fül a lemezről) |
| `F5` / `Shift+F5` | Futtatás / leállítás |
| `Ctrl+Shift+F` | Keresés a projektben |
| `Ctrl+Shift+I` | Ruff: javítás és formázás |
| `Ctrl+Shift+V` | Markdown- vagy HTML-előnézet |
| `Ctrl+J` | Alsó panel ki/be |
| `Ctrl+Alt+C` | Claude Code panel |
| `Shift+F1` | Súgó |

A teljes lista: [Gyorsbillentyűk](ui/help/08-billentyuk.md)

## Súgó

A programban a **Súgó → Témakörök** alatt, vagy itt a GitHubon:

- [Első lépések](ui/help/01-kezdes.md)
- [Szerkesztő](ui/help/02-szerkeszto.md)
- [Keresés](ui/help/03-kereses.md)
- [Futtatás](ui/help/04-futtatas.md)
- [Git és GitHub](ui/help/05-git.md)
- [AI-segédek](ui/help/06-ai.md)
- [Csomagkészítés](ui/help/07-csomag.md)

## Licenc

Copyright (c) 2026 Szabó Gergely

Ez a projekt a **CC BY-NC-SA 4.0** licenc alatt áll. Szabadon használható,
módosítható és ingyenesen továbbadható a szerző feltüntetésével, ugyanezen
licenc alatt, de **nem értékesíthető**. Részletek: [LICENSE.md](LICENSE.md)

A `fonts/` mappában lévő betűtípusok a saját licencük (SIL OFL) alatt állnak.

## Fejlesztőknek

A részek kattintásra nyílnak le. A függvényleírásokat maga a PyStudio is olvassa: a
szerkesztőben a kék **ⓘ** jel ezeket mutatja meg, ezért a címsoraikat ne nevezd át.

<details markdown="1">
<summary><b>A projekt szerkezete</b></summary>

```text
pystudio_mini/
├── main.py                  # Indítás (QApplication + MiniIDE); argumentum: mappa vagy fájl
├── icons/                   # Alkalmazásikon (pystudio-mini.svg)
├── fonts/                   # Beépített kódbetűk (JetBrains Mono, Cascadia Code, Fira Code, Source Code Pro; SIL OFL)
├── packaging/deb/           # build_deb.sh, control.in, .desktop
├── teszt/                   # teszt.html + teszt.css + teszt.md az előnézet kipróbálásához
├── app_version.py           # Ág-identitás: név, verzió, csatorna (EGYETLEN hely, ágonként eltér)
└── ui/
    ├── __init__.py
    ├── highlighter.py         # PythonHighlighter (szintaxis-kiemelés, többsoros stringek)
    ├── shell_highlighter.py   # ShellHighlighter (.sh, .bash, shebang) – az összehasonlító nézetben is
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
    ├── legend_dialog.py       # Súgó → Jelek és rövidítések (F1): M/A/D, ↑ ↓, ✔ … magyarázata
    ├── log_window.py          # Súgó → Napló…: a napló élőben; induláskor jelzés, ha az előző futás nem szabályosan ért véget
    ├── help_topics.py         # Súgó → Témakörök (Shift+F1); tartalom: ui/help/*.md
    ├── claude_account.py      # Claude-fiók: állapot (claude auth status), telepítés, bejelentkező ablak
    ├── claude_mcp.py          # MCP-szerverek állapota (claude mcp list), Node.js telepítése (pkexec apt)
    ├── ai.py                  # ✨ AI-segédek: commit üzenet, ellenőrzés, Mit jelent? (claude -p)
    ├── claude_panel.py        # Claude Code panel (jobb szél): beszélgetés, engedélykérés, token-jelző
    ├── claude_history.py      # Claude Code panel: korábbi beszélgetések projektenként (a cím ▾ menüje)
    ├── find_bar.py            # Ctrl+F / Ctrl+H: keresés és csere a fájlban
    ├── search_panel.py        # Ctrl+Shift+F: keresés és csere a projektben (oldalsáv)
    ├── minimap.py             # Nézet → Minimap (kódtérkép)
    ├── completion.py          # Kódkiegészítés (jedi), Tab-gyorstipp
    ├── indent.py              # Tab-szélesség fájltípusonként
    ├── undo_history.py        # Visszavonás leírással: Ctrl+Z tooltip, Visszavonás ▾ lista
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
    ├── git_ops.py             # Commit, pillanatkép, áthozás (merge / cherry-pick), stash, visszaállás
    ├── git_panel.py           # Git nézet az oldalsávban
    ├── tag_panel.py           # Tag nézet az oldalsávban (lista, Új tag ablak, jelvény a commitlistában)
    ├── git_tags.py            # git tag műveletek, javasolt név, GitHub-állapot
    ├── github_setup.py        # GitHubra tétel: SSH-kulcs, belépés, tároló (tokennel / böngészőben), feltöltés
    ├── github_api.py          # GitHub REST: tárolók listája, új tároló (token), helyi klónok
    ├── new_project.py         # Fájl → Új projekt: mappa, kezdőfájlok, git (main + dev), kérésre GitHub
    ├── github_clone.py        # Fájl → Projekt letöltése a GitHubról (lista → git clone → megnyitás)
    ├── merge_dialog.py        # Kiválogatás egyesével (cherry-pick) – jelölőnégyzetes commitlista
    ├── conflict_bar.py        # Sárga ütközéssáv a szerkesztő fölött (Elfogad / megszakítás)
    ├── branch_switch_dialog.py # Ágváltás kérdőablak + „Új ág innen…” ablak
    ├── commit_view.py         # Commit / változás megtekintése: Összesítés + Összehasonlítás
    ├── session.py             # Munkamenet visszaállítása induláskor + Legutóbbi projektek
    ├── ribbon.py              # Szalag (ribbon) eszköztár – hófehér, Office-szerű (styles/ribbon.qss)
    ├── git_gutter.py          # Git-jelzés a sorszámoknál (új / módosított / törölt sor a HEAD-hez képest)
    ├── line_endings.py        # Sorvég (LF / CRLF) felismerése és megőrzése mentéskor
    ├── app_log.py             # Napló (~/.local/share/PyStudioMini/logs): indulás/kilépés, kivételek, Qt-üzenetek, SIGTERM, faulthandler
    ├── local_history.py       # Helyi előzmények, automatikus mentés, vészmentés (összeomlás)
    ├── history_dialog.py      # Helyi előzmények ablak (összehasonlítás, visszaállítás)
    ├── invisibles.py          # Láthatatlan / álcázott karakterek felismerése és javítása
    ├── hover.py               # Súgó rámutatáskor (jedi: aláírás, docstring, megjegyzés)
    ├── explain.py             # Kódmagyarázat: ⓘ readme-ből (helyi) / Ⓒ Claude Code-dal
    ├── desktop.py             # Fájlok/mappák/linkek megnyitása (xdg-open, fájlkezelő)
    ├── tabs.py                # Kétsoros fülek (fájlnév + projekt/almappa)
    ├── project_tree.py        # ProjectFilterProxy + ProjectTreeWidget
    └── main_window.py         # MiniIDE főablak, ablakkezelés, állapotsor, futtatás
```

</details>

<details markdown="1">
<summary><b>Működési részletek</b></summary>

**Megjelenés**

- A stílusok a `ui/styles/<név>_style.qss` fájlokban vannak, világos színekkel. A sötét
  változatot a program állítja elő belőlük (`to_dark_qss`), erre jön rá a kézi finomhangolás
  (`<név>_style_dark.qss`).
- A szerkesztő színei külön választhatók (`ui/theme.py`, `EDITOR`).
- Wayland alatt az ikon telepítve a `.desktop` fájlból jön (`setDesktopFileName`), fejlesztés
  közben a `setWindowIcon` hívásból (KWin 6.2+).

**Ágváltás nem commitolt változásokkal**

- Alapból a változások átjönnek az új ágra. Ütközésnél a program kérdez: félretétel és váltás,
  változások átvitele, vagy eldobás és váltás (biztonságból ez is stash-be kerül).
- A Beállítások → Git alatt választható még: „Mindig kérdezzen” és „Ágonkénti automatikus
  félretétel”.

**Pillanatkép gomb**

- Gyors helyi commit a munkamappa összes változásából (`git add -A`), külön üzenet nélkül:
  `WIP: pillanatkép ÉÉÉÉ-HH-NN ÓÓ:PP`. Előtte menti a nyitott füleket.

**GitHub**

- A bejelentkezés SSH-kulccsal történik, jelszó nem kell. Felülírás (force push) nincs.
- A tárolók listájához és új tároló létrehozásához fine-grained token kell (Administration:
  Read and write). Helye: `~/.config/PyStudioMini/github_token`, 0600 jogosultsággal.
- A letöltött projektek célmappája a legutóbbi projektek leggyakoribb szülőmappája, a
  beállításokban átírható (`github/clone_dir`).

**Csomagolás**

- A Ruff nincs a Debian tárolóiban, ezért a build a gépen talált binárist teszi a csomagba
  (`/usr/lib/pystudio-mini/ruff`), a csomag emiatt amd64-es. Ha a gépen is van Ruff, a program
  azt használja.
- Az ág neve, verziója és csatornája egyetlen helyen szerepel: `app_version.py`.

**Kódmagyarázat**

- Ahol nincs leírás az alábbi függvénylistában, ott narancs **Ⓒ** jel látszik: azt Claude
  magyarázza el, előtte rákérdez.
- Claude válaszai a projektbe kerülnek (`.pystudio/explain/<fájl>/<Osztály.függvény>.md`),
  commitolhatók. Ha a kód azóta változott, „⚠ elavult” jelzést kapnak.

</details>

<details markdown="1">
<summary><b>Függvényleírások</b></summary>

## main.py – indítás

### main
Létrehozza a `QApplication`-t (Fusion stílus, magyar Qt-feliratok, alkalmazásikon, téma), majd az
első `MiniIDE` ablakot. Parancssori argumentum nélkül visszaállítja a legutóbbi munkamenetet
(`MiniIDE.restore_session`), argumentummal a megadott mappát / fájlt nyitja meg. A végén felajánlja
az összeomlás előtti, nem mentett szövegek visszaállítását (`MiniIDE.offer_recovery`).

### _install_qt_translation
A Qt saját szövegeit (OK / Mégse gombok, fájlválasztó…) magyarra állítja – a PySide6 saját
fordításaiból, nem a rendszeréből, így telepítve és fejlesztés közben is ugyanaz.


## ui/main_window.py – MiniIDE (a főablak)

### MiniIDE
A főablak: projektfa és Git nézet az oldalsávban, fülekkel a szerkesztők, alatta Terminál és
Problémák, jobb oldalt Előnézet és Magyarázat. Több ablak is lehet nyitva (projektenként egy); a
nyitott ablakokat a modulszintű `_windows` lista tartja életben.

### _create_actions
Létrehozza a menük és az eszköztár műveleteit (`QAction`): megnyitás, mentés, futtatás, csomagolás,
terminál… – mindegyikhez gyorsbillentyűt és a meghívandó függvényt köti. Csak létrehozza őket; a
menübe a `_setup_menubar`, az eszköztárba a `_setup_toolbar` teszi.

### _restore_view
A Nézet menü pipáit (projektfa, alsó panel, állapotsor, Ruff, ErrorLens, súgó, előnézet) a mentett
beállításokból állítja vissza. A `blockSignals(True)` azért kell, mert a `setChecked()` különben
elsütné a pipa jelzését, és az újra elmentené ugyanazt a beállítást. Ahol van, a hozzá tartozó
panelt is megjeleníti / elrejti.

### set_project
Beállítja az ablak projektgyökerét: projektfa, ablakcím, értelmező (venv) felismerése, git-figyelő,
fülfeliratok; a projekt a Legutóbbi projektek közé kerül, a beépített terminál újraindul a mappában.

### open_project_folder
Mappa megnyitása projektként. Ha már nyitva van egy ablakban, oda vált; ha ez az ablak foglalt
(másik projekt nyitott fülekkel), új ablakot nyit.

### open_path
Fájl megnyitása a megfelelő ablakban: ahol már nyitva van, vagy amelyik projekthez tartozik; ha
egyikhez sem, a fájl projektgyökerét megkeresve új ablakot nyithat.

### open_file
Egy fájl megnyitása fülként ebben az ablakban (ha már nyitva van, csak odavált). Bekötődik a
fülcím, a kurzorpozíció, a Problémák panel, a mentetlen-szöveg vészmentés, a súgó és a ⓘ / Ⓒ jelek.

### save_editor
Egy fül mentése. Mentés előtt a lemezen lévő előző állapotot, utána az új tartalmat a helyi
előzmények közé teszi, és törli a vészmentést. Az automatikus mentés is ezt hívja
(„automatikus mentés” forrással).

### save_current_file
Az aktuális fül mentése (Ctrl+S) – a `save_editor`-t hívja.

### switch_branch
Ágváltás a Beállítások → Git szerinti módon: VSCode-szerűen (a változások jönnek, ütközésnél
kérdez: Stash & Checkout / Migrate / Force), mindig kérdezve, vagy ágonkénti automatikus
félretétellel (auto-stash). Előtte a mentetlen fülekre rákérdez, utána újratölti a nyitott fájlokat.

### create_branch
Új helyi ág: a jelenlegi ágból („Új ág létrehozása…”), vagy `choose_base=True`-val egy választott
ágból („Új ág innen…”, `NewBranchDialog`). Mindkettő az előzményekkel együtt ágazik le, és át is vált.

### _after_branch_change
Ágváltás / git-művelet után újratölti a nyitott fájlokat a lemezről. Ami az új ágon nem létezik,
annak a füle nyitva marad, áthúzva, pirosan (mentéssel újra létrehozható).

### resolve_conflicts
Ütközésnél a „Javítás”: megnyitja az ütköző fájlokat, és az első `<<<<<<<` jelre ugrik; a
szerkesztő fölött megjelenik a sárga ütközéssáv.

### accept_conflict
Az ütközéssáv „Elfogad” gombja: ellenőrzi, maradt-e ütközésjel, ment, `git add`-dal feloldottnak
jelöli; az utolsó fájl után magától befejezi az áthozást / kiválogatást.

### session_state
Az ablak visszaállítható állapota: projekt, nyitott fájlok, aktív fül, kurzorpozíciók (a nem
mentett szöveg nem kerül bele).

### restore_session
Induláskor a Beállítások → Általános → Indításkor szerint visszanyitja a legutóbbi ablakokat
(projekt + fájlok, csak projekt, vagy semmi).

### quit_all
Fájl → Kilépés (Ctrl+Q): minden ablak állapotát elmenti, majd mindet bezárja. Ha egy ablakban a
mentésre rákérdezésnél Mégse a válasz, a kilépés megáll. Kilépés előtti feltöltés után újra
lefut, az eredeti állapotlistával.

### offer_recovery
Induláskor: ha az előző futásból vészmentés maradt (összeomlás, kilövés), felajánlja a nem mentett
szövegek visszaállítását (Visszaállítás / Elvetés / Később).

### show_local_history
Az aktuális (vagy megadott) fül helyi előzményei: `LocalHistoryDialog`.

### explain_symbol
A ⓘ / Ⓒ jelre kattintva: kiolvassa a sorban kezdődő függvény / osztály kódját, megnyitja jobb
oldalt a Magyarázat panelt, és átadja neki (az `ExplainPanel` dönti el: readme vagy Claude).

### fix_invisibles_in_current
Kód → Láthatatlan karakterek javítása: a szóköznek álcázott karaktereket (pl. NBSP) sima szóközre
cseréli, a láthatatlanokat (pl. nulla szélességű szóköz, BOM) törli – egy lépésben, Ctrl+Z-vel
visszavonható.

### format_current_file
Ruff: javítás és formázás (Ctrl+Shift+I) – a javítható hibákat kijavítja, majd formáz; egy
visszavonható lépésben cseréli a szöveget.

### current_python
A projekthez használt Python: a kézzel választott értelmező, vagy a projekt venv-je, vagy a
rendszer Pythonja.

### run_current
F5: a Beállítások → Futtatás szerint a beépített terminálban vagy külső terminálablakban futtatja
az aktuális .py fájlt, a projekt Pythonjával.

### _confirm_close
Kilépés előtt egy ablakban sorolja fel a nem mentett fájlokat: Mentés / Elvetés / Mégse
(`UnsavedOnExitDialog`, ui/exit_dialogs.py). Mentés után, ha a projektnek van GitHubos párja,
megkérdezi, feltöltse-e (`_upload_on_exit`).

### _upload_on_exit
A most mentett (és a git szerint változott) fájlok egy commitba kerülnek a megadott címmel, majd
`git push` a háttérben; a végén az ablak magától bezárul (Fájl → Kilépésnél a többi is). A többi
nem commitolt változás kimarad. Ha a feltöltés nem sikerül, a commit helyben megmarad, és rákérdez,
kilépjen-e. Félbemaradt áthozásnál vagy futó GitHub-műveletnél nem kérdez.

### closeEvent
Ablak bezárása: a mentetlen fülekre rákérdez (`_confirm_close`); amíg a kilépés előtti feltöltés
fut, nem zár be; az utolsó ablaknál elmenti a munkamenetet, törli a
vészmentéseket, leállítja a háttérfolyamatokat (git-figyelő, terminál, magyarázat).


## ui/editor.py – CodeEditor

### CodeEditor
A kódszerkesztő (`QPlainTextEdit`): sorszámok, szintaxis-kiemelés, élő Python- és Ruff-ellenőrzés
(aláhúzás + ErrorLens), láthatatlan karakterek jelzése, súgó rámutatáskor, ⓘ / Ⓒ jelek.

### toPlainText
A szöveg úgy, ahogy a fájlban van. A Qt saját változata a nem törhető szóközt (NBSP) csendben sima
szóközre cserélné – a mentés így észrevétlenül átírná a fájlt, a Python / Ruff sem látná a hibát.

### replace_text
A teljes szöveg cseréje egyetlen visszavonható lépésben, a kurzor és a görgetés megtartásával
(formázás, újratöltés, visszaállítás).

### reload_from_disk
Újratölti a fájlt a lemezről (pl. ágváltás után); True, ha változott a tartalom.

### _paint_invisibles
Szóköz ·, tabulátor → jelzése a választott mód szerint (sorvégi / kijelöléskor / mindig), és a
gyanús Unicode-karakterek piros keretezése.

### _paint_info_marks
A `def` / `class` sorok végén a jel: kék ⓘ, ha a readme leírja (helyi), narancs Ⓒ, ha Claude
magyarázná. Kattintásra az `explain_requested` jelzés indul.

### _request_hover
Rámutatáskor a név alatti szót a háttérben futó jedi-vel kereti meg (`hover.HoverService`); a
buborék akkor jelenik meg, ha az egér még ott van.


## ui/git_panel.py – Git nézet (GitHub)

### do_sync
⇅ Szinkronizálás: `git fetch --prune`, majd `git_ops.sync_plan` szerint minden ág (a `mentes/*`
kivételével): csak fent új → előreléptetés (`fast_forward_branch`: jelenleginél `merge --ff-only`,
a többinél helyi `fetch . origin/x:x`, ami nem-előre-lépést elutasít); csak fent lévő ág →
`branch --track`; elágazott jelenlegi ág → kérdés, `merge_remote` (ütközésnél a megszokott javítás,
a szinkronizálás ott megáll); elágazott másik ág → `merge_remote_elsewhere` (`git merge-tree
--write-tree` + `commit-tree` + `update-ref`, ágváltás nélkül; ütközésnél nem változik semmi,
csak jelzi). Végül egyetlen `git push -u origin <ágak>` mindarra, ami itt újabb / még nincs fent.
Eredmény: állapotsor-üzenet, ha volt teendő igénylő eset, összefoglaló ablak.

### _auto_fetch
Projekt megnyitásakor (projektenként egyszer) csendes `git fetch` – csak SSH-s címnél és
„használom” módban; hibát nem jelez. Utána a Szinkronizálás gomb mutatja a ↓ / ↑ számokat.

### push_tags / delete_remote_tag
A Tag nézet hálózati műveletei: `git push origin refs/tags/<név>`, illetve `--delete`. Felülírás nincs.

### do_fetch
⇣ Letöltés: `git fetch` a háttérben – megnézi, mi van a GitHubon; a helyi ágakhoz nem nyúl, csak
a ↑ / ↓ számok frissülnek.

### do_pull
⇣ Frissítés: letöltés, majd ha csak a GitHubon van új, a helyi ág előrelép; ha mindkét helyen van
új (két gépen dolgoztál), rákérdez, és beolvasztja (merge). Ütközésnél a megszokott Javítás / Elfogad
folyamat jön. Semmit nem ír felül.

### do_push
⇡ Feltöltés: `git push` a háttérben, előtte rákérdez (mennyi commit megy fel, hova). Felülírás
(force push) nincs: ha a GitHubon újabb van, a GitHub elutasítja, és a program a Frissítést javasolja.
Új ágnál a feltöltés létrehozza és összeköti a távoli ággal (`-u`).

### open_github_setup
⇡ GitHubra tétel… / 🔑 SSH-ra állítás… (és a belépési hibaablak „Beállítás lépésről lépésre…”
gombja): a `GitHubSetupDialog` (ui/github_setup.py) – valódi `QWizard` (lapok: `QWizardPage`,
a Tovább gomb az `isComplete()`-tel csak sikeres lépés után aktív): bal oldalt lépéssáv
(✔ / ① …) és összesített folyamatjelző, egyszerre egy oldal (Vissza / Tovább), alul ide-oda futó
csík, amíg a háttérben dolgozik vagy a böngészőre vár (eltelt idővel). Sikeres lépés után magától továbblép;
a tároló létrejöttekor a tálcán jelez és előre hozza az ablakot. Négy ellenőrzött lépés:
1. SSH-kulcs: `~/.ssh/id_ed25519|id_ecdsa|id_rsa`; ha nincs, `ssh-keygen -t ed25519 -N ""`
   (meglévőt soha nem ír felül).
2. Belépés: `ssh -T git@github.com` – a „Hi <név>!” válaszból a felhasználónév. Ha nem enged be:
   a nyilvános kulcs szövege, Kulcs másolása, GitHub kulcsoldal ↗, Újra ellenőrzés.
3. Tároló: `git ls-remote` – nincs / üres / van tartalom. Ha nincs és van token: a program
   létrehozza (`POST /user/repos`, csak a token gazdája alá – szervezetnél a böngésző). Különben
   (vagy „Inkább böngészőben ↗”): a kitöltött `github.com/new?name=…&visibility=private` oldal
   nyílik a böngészőben, a program 4 mp-enként ránéz (legfeljebb ~5 percig).
4. `git remote add` / `set-url` a `git@github.com:<tulajdonos>/<név>.git` címre, majd
   `git push -u` a kipipált ágakkal (a `mentes/*` ágak alapból nincsenek kipipálva). Ha a tárolóban
   már van tartalom, feltöltés helyett csak `fetch` – utána Frissítés, Feltöltés (felülírás nincs).

### _run_remote
A hálózati git-műveletek futtatója (QProcess, háttérben): jelszót nem kér (`GIT_TERMINAL_PROMPT=0`,
SSH BatchMode), így nem akad meg; a hibát érthető magyar tanáccsá alakítja (`explain_remote_error`).

## ui/tag_panel.py – Tag nézet

### TagPanel
A tagek listája (szűrés, ág, GitHub-állapot), részletek, új tag, összehasonlítás, törlés. A hálózati
részt a `GitPanel` végzi, így egyszerre egy GitHub-művelet fut.

### TagBadgeDelegate
A commitlista zöld tag-jelvényei; kattintásra a főablak `_show_tag` függvénye a Tag nézetre ugrik.

## ui/git_tags.py – tag-műveletek

### tags
A helyi és a GitHubon lévő tagek együtt. Az ágat előbb az utótag (`-dev`) dönti el, különben az, hogy
melyik ágon van rajta a commit (a main elöl).

### fetch_args
A `git fetch` paraméterei: az ágak mellett a GitHub tagjeit a `refs/pystudio/remote-tags/` alá írja
(a git magától nem tartja nyilván, mi van fent). Csak helyben létezik, nem töltődik fel.

### suggest_name
Javasolt név: main → `v0.13.2`, más ág → `v0.13.2-dev`; a verziószám a megjelölt commit fájljaiból.

## ui/git_ops.py – git-műveletek

### merge_into_current
Áthozás (`git merge --no-ff`) a jelenlegi ágba. Az ág saját fájljai (`BRANCH_OWN_FILES`, pl.
`app_version.py`) a célág változatában maradnak. Eredmény: ok / uptodate / conflict / error.

### merge_into_other
Átvitel a jelenlegi ágból egy másik helyi ágba, ágváltás nélkül (`git merge-tree` + `commit-tree`). A
munkamappához nem nyúl; a célág saját fájljai (`BRANCH_OWN_FILES`) maradnak. Ütközésnél semmi nem
változik. Eredmény: ok / uptodate / conflict / error.

### pick_into_other
Kiválogatás (`git cherry-pick`) egy másik helyi ágba, ágváltás nélkül. Az eredeti üzenet és szerző megmarad.
Mindet vagy semmit: ütközésnél a célág nem változik.

### send_steps
A `dev → preview → main` út hátralévő lépései a jelenlegi ágtól – ebből lesz a „⚡ Végig” menüpont.

### pick_commits
Kiválogatás (`git cherry-pick`) – a kijelölt commitokat egyenként, a legrégebbitől viszi át
ugyanazzal a címmel és tartalommal. Ütközésnél megáll; az ütközéssáv Elfogad gombja után folytatja.

### ahead_count
Hány commit hozható át egy másik ágból a célágba – a már kiválogatottak (cherry-pick) nélkül. Ebből
lesz az Áthozás menü „(N új commit)” felirata, és ha 0, a gomb inaktív.

### incoming_details
A Kiválogatás egyesével ablak listája: az áthozható commitok azonosítóval, címmel, tartalommal és
időponttal (a már kiválogatottak nélkül).

### changed_files
Két állapot között változott fájlok listája (új / módosult / törölt / átnevezett) a commit-nézethez.

### Félretett változások (git_panel.py: _refresh_stashes, _stash_menu)
A Változások alatt, csak ha van stash: `git_ops.stash_list` (ág, üzenet – a PyStudio saját
címkéi érthető szöveggel, idő magyarul). Megtekintés: `stash_content` → ChangesDialog (alap = a
stash 1. szülője; a nem követett fájlok a 3. szülőből). Visszaállítás: `stash_restore` (pop vagy
apply, az SHA-ból keresett aktuális stash@{n}-nel; ütközésnél a stash megmarad). Eldobás:
`stash_drop` megerősítés után. A Változások jobb klikk menüjében: összes félretétele (`stash_push`).

### stash_and_switch
Félretétel és váltás (Stash & Checkout): a változások az ághoz címkézett stash-be kerülnek;
visszaváltáskor visszakérhetők.


## ui/local_history.py – helyi előzmények, mentés

### record
Új helyi előzmény-bejegyzés egy fájlról (ha változott a tartalom). Automatikus mentésből
legfeljebb 5 percenként; a régi bejegyzéseket a beállított korlátok szerint törli.

### write_backup
Vészmentés: a nem mentett szöveg atomikusan a backup mappába kerül (a folyamat azonosítójával,
hogy egy párhuzamosan futó példány ne higgye összeomlásnak).

### backups
Az előző futásból megmaradt vészmentések – amit indításkor az `offer_recovery` felajánl.


## ui/explain.py – kódmagyarázat

### ExplainPanel
A jobb oldali Magyarázat panel. Először a readme-ben keres leírást (ⓘ, helyi); ha nincs, Claude
Code-ot kérdez (Ⓒ) – előtte rákérdez, mert az előfizetés keretéből megy. A válaszokat megjegyzi.

### readme_section
A projekt readme-jének az a része, amelyik a nevet leírja: a névvel kezdődő `###` szakasz, vagy
azok a bekezdések, amelyekben a név kódként szerepel.

### mark_kind
Melyik jel kerüljön a `def` sor végére: „readme” (ⓘ), „claude” (Ⓒ), vagy egyik sem – a
Beállítások → Claude → Kódmagyarázat → A magyarázat forrása szerint.


## ui/hover.py – súgó rámutatáskor

### HoverService
Egyetlen háttérszálon futtatja a jedi-t: egy névre mutatva megkeresi a definícióját, és visszaadja
az aláírást, a docstringet (ha nincs, a definíció fölötti `#` megjegyzést) és a helyét.

</details>
