# PyStudio Mini – fejlesztési állapot

Részletes lista arról, mit tud most a program. A Névjegy ablak rövid összefoglalója
(`app_version.py` → `DEV_STATE`) erre a fájlra hivatkozik. Bővebben: Súgó → Témakörök
(Shift+F1) és a `readme.md` (a kód felépítése).

Utolsó frissítés: 2026. december 29.

## Cél

Python IDE a VS Code kiváltására, magyar felülettel, Debian / KDE alatt. Két gép (ThinkPad,
LOQ) között is ott folytatható a munka, ahol abbahagytad – GitHubon keresztül.

## Szerkesztő

- Szintaxiskiemelés (Python, Markdown, CSS / QSS, shell), Breeze sötét / világos téma
- Kódkiegészítés és súgó rámutatáskor (jedi), zárójel-párosítás, minimap
- Keresés / csere (fájlban és a projektben), ugrás sorra
- Tab-beállítás, láthatatlan karakterek, nagyítás (Ctrl+görgő)
- Visszavonás leírással, helyi előzmények (a gittől függetlenül), összeomlás utáni visszaállítás
- Beépített kódbetűk (Source Code Pro)

## Futtatás és eszközök

- Futtatás a beépített terminálban (fejléc: mi fut, hol; kilépési kód), venv-kezelés
- `.sh` szkriptek futtatása (F5), a projekt `build_venv.sh` / `install-venv.sh` szkriptje a
  Futtatás menüből; venv nélküli projektnél „Telepítés” gomb az állapotsoron
- Ruff: ellenőrzés és formázás, ErrorLens (hiba a sor végén), Problémák panel
- Markdown / HTML élő előnézet
- Beépített terminál (görgetés, másolás / beillesztés, gyorsmenü)

## ✨ AI-segédek (Claude)

- Commit-üzenet javaslat a kipipált változásokból
- Ellenőrzés commit előtt (aktív fájl vagy a teljes változás) – csak rámutat
- Hiba / kód magyarázata, mentés a projektbe (`.pystudio/explain`), modellválasztás
- **Claude Code panel** (Nézet, Ctrl+Alt+C): beszélgetés a jobb szélen, a projektben dolgozik;
  engedélykérés (különbséggel), @ aktív fájl, módosított fájlok újratöltése, jelzők:
  kontextus, 5 órás és heti keret; korábbi beszélgetések (a cím ▾) – a ＋ nem dobja el az előzőt,
  vissza lehet térni rá (a megőrzött darabszám a Beállításokban)
  „Mindig” engedély projektszinten (.claude/settings.local.json) vagy csak a beszélgetésre;
  figyelmeztetés hibás Claude Code beállításfájlra (kattintásra megnyílik a hibás sornál)
  „Szerkeszthet” mód: parancsot is kérdés nélkül futtat, csak kockázatosnál kérdez (push, rm -r, sudo…)
- Beállítások → **Claude** (Fiók / Kódmagyarázat / AI-segédek / Claude Code panel): Claude Code
  telepítése és bejelentkezés terminál nélkül; fiók nélkül csak a readme-s (ⓘ) magyarázat
- Beállítások → Claude → **MCP-szerverek**: a Claude Code MCP-szervereinek állapota (✔ / ✘),
  hiányzó Node.js (npx) telepítése egy gombbal, grafikus jelszókéréssel

## Git

- Állapotsor: ág, módosított / új / ütköző fájlok, ↑ ↓ a GitHubhoz képest
- Git panel: commit (cím + leírás), pillanatkép, változások különbséggel
- Helyi ágak útja: dev → preview → main, helyi áthozás (merge) és kiválogatás (cherry-pick),
  **átvitel** másik ágba ágváltás nélkül (összes, kiválogatás, vagy végig az úton) –
  a számláló csak a valódi új munkát mutatja (másolat, merge, csak-verzió nélkül);
  az `app_version.py` ágonként saját (csatorna, verzió)
- Ágmenü: helyi | GitHub oszlop, eltérő commitok összehasonlítása, ág törlése
- **Tag nézet**: verziók megjelölése ágonként (`v0.13.2`, `v0.13.2-dev`), összehasonlítás az előző
  taggel, feltöltés; jelvény a commitlistában, a Szinkronizálás is viszi
- Ütközések feloldása a szerkesztőben, visszavonás, visszaállás mentő ággal (`mentes/…`)
- Félretett változások (stash): lista, megtekintés, visszaállítás (megtartva is), eldobás;
  összes változás félretétele a Változások menüből

## GitHub – két gép között

- **⇅ Szinkronizálás**: a projekt minden ága egy gombbal – ami fent újabb, lejön, ami itt
  újabb, felmegy; ha mindkét gépen változott, beolvasztja (felülírás nincs)
- Projekt megnyitásakor csendes ránézés a GitHubra (a gombon ↓ / ↑ jelzés)
- Szinkronizálás előtt megnézhető, mi jönne le / menne fel (▾ menü → ⓘ ág – commitonként)
- **Új projekt** (Fájl, Ctrl+Alt+N): név + hely (saját almappa), kezdőfájlok, git main + dev ággal;
  **Feltöltés GitHubra** pipával a tárolót is létrehozza (böngésző nélkül), összeköti, feltölti
- **GitHubra tétel** varázsló: SSH-kulcs, belépés, tároló létrehozása (tokennel böngésző nélkül,
  különben böngészőben), feltöltés
- **Projekt letöltése a GitHubról**: tárolólista (token: Administration – Read and write), több projekt egyszerre,
  célmappa, megnyitás letöltés után; össze nem kötött helyi példány összekötése
- GitHub-folyamatjelző az állapotsoron (csík vagy Knight Rider fénycsík)

## Csomagolás

- Csomagkészítő varázsló: deb / rpm / Arch / Flatpak (projektből vagy git-ágból)
- Saját .deb: `bash packaging/deb/build_deb.sh` (a Ruff a csomagban)

## Súgó

- Súgó → Témakörök (Shift+F1), Jelek és rövidítések (F1)
- Súgó → **Napló…**: indulás / kilépés, el nem kapott hibák, Qt-figyelmeztetések, a Claude Code
  indulása / leállása; leállítási jelre (SIGTERM) vészmentés és szabályos kilépés, a küldő
  kill / pkill parancs naplózásával; natív összeomlásnál faulthandler-nyom. Ha az előző futás nem
  szabályosan ért véget, induláskor ablak jelzi, mi történt

## Tervben / ötletek

- preview ág csatornája „Előzetes verzió” (ha kell – egy sor a preview `app_version.py`-ban)
