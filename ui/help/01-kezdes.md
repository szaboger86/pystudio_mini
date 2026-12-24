# Első lépések

A **PyStudio Mini** egy könnyű Python fejlesztőkörnyezet a VS Code kiváltására:
projektfa, szerkesztő Ruff-ellenőrzéssel, beépített terminál, git és GitHub, előnézet,
csomagkészítés és célzott AI-segédek.

## Projekt megnyitása

- **Fájl → Mappa megnyitása** (Ctrl+O): a mappa lesz a projekt. Projektenként egy ablak
  nyílik; több projekt egyszerre is nyitva lehet.
- **Fájl → Új projekt…** (Ctrl+Alt+N): név és hely (pl. `~/Projects` – a projekt ott saját
  almappát kap), kezdőfájlok (readme.md, .gitignore, main.py, app_version.py 0.1.0), git-repó
  main és dev ággal. **Feltöltés GitHubra** pipával a tárolót is létrehozza a GitHubon
  (böngésző nélkül), összeköti és feltölti – lásd [Git és GitHub](help:git).
- **Fájl → Fájl megnyitása** (Ctrl+Shift+O): egyetlen fájl, projekt nélkül is.
- **Fájl → Projekt letöltése a GitHubról…**: a másik gépen elkezdett projekt ide is
  átkerül – lásd [Git és GitHub](help:git).
- Indításkor a legutóbbi munkamenet (nyitott fájlok, fülek) visszaáll – Beállítások → Általános.

## A képernyő részei

| Rész | Mire való |
|---|---|
| Bal szélső ikonsor | Mappanézet · Keresés és csere, az elválasztó alatt: Git · Tag |
| Szerkesztő (középen) | fülek, alattuk a fájl helye a projektben |
| Alsó panel | Terminál és Problémák (Ctrl+J: ki/be) |
| Jobb oldal | Előnézet (Markdown, HTML) és Magyarázat / ✨ AI |
| Állapotsor | git-ág, üzenetek, sor/oszlop, sorvég (LF/CRLF), nagyítás, Ruff, venv |

## Eszköztár: standard vagy szalag

**Nézet → Eszköztár**, vagy Beállítások → Megjelenés → Általános:

- **Standard eszköztár** (alapértelmezett): menüsor + egysoros eszköztár, a választott
  stílus (Breeze, Modern, Klasszikus) színeivel.
- **Szalag (ribbon)**: MS Office-szerű, hófehér szalag a menüsor helyén. Bal felül a
  **Fájl** gomb (a Fájl menü), mellette a fülek: *Kezdőlap* (a leggyakoribb műveletek),
  *Kód*, *Nézet*, *Futtatás*, *Súgó* – minden menüpont megtalálható rajta. A gombok
  csoportokban vannak, alattuk a csoport neve. **Dupla kattintás egy fülön**: a szalag
  összecsukása / kinyitása. Vissza a standard módba: *Nézet* fül → *Eszköztár mód ▾*.

Csak a szalag fehér – a program többi része marad a választott stílusban. Sötét
színmódban a szalag is sötét (a világos ikonok fehér háttéren nem látszanának).
A gyorsbillentyűk mindkét módban ugyanúgy működnek.

## Mappanézet: mi látszik és mi nem

A mappanézet a **rejtett (ponttal kezdődő) fájlokat is mutatja** – pl. `.gitignore`,
`.env`, `.github/`, `.editorconfig` –, mert ezeket szerkeszteni szokás.

Néhány **gépi mappát** viszont szándékosan elrejt, akkor is, ha a nevük nem ponttal kezdődik:

| Mappa | Mi van benne |
|---|---|
| `.git` | a git saját adatbázisa (előzmények, ágak) – a Git nézet kezeli |
| `.venv`, `venv` | a projekt Python-környezete, több ezer csomagfájl |
| `__pycache__` | a Python lefordított (.pyc) fájljai |
| `.ruff_cache`, `.mypy_cache` | az ellenőrzők gyorsítótára |
| `node_modules` | JavaScript-csomagok |

Ezeket a programok maguk írják, kézzel szinte soha nem kell beléjük nyúlni, és sok
fájljukkal teleszemetelnék a fát – a VS Code is így tesz. A lemezen természetesen
megvannak; ha mégis bele kell nézni, a fájlkezelőben (pl. Dolphin, Ctrl+H) láthatók.

Lásd még: [Szerkesztés](help:szerkeszto), [Futtatás és terminál](help:futtatas),
[Jelek és rövidítések](legend:).
