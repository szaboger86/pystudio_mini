# Futtatás és terminál

## Futtatás

- **F5**: a nyitott `.py` fájl futtatása a kiválasztott Pythonnal, egy `.sh` szkripté
  bash-sel – a Beállítások → Futtatás szerint a beépített
  terminálban (alapértelmezett) vagy külső terminálablakban (**Ctrl+F5**).
- A terminálban a futás elején szürke fejléc mutatja, **mi fut és hol**, a végén a
  **kilépési kódot** (`0` = hibátlan). Egy grafikus program (pl. PySide-ablak) magától
  semmit nem ír ki – a fejléc így is jelzi, hogy fut.
- **Shift+F5**: leállítás (Ctrl+C a futó programnak).

## Virtuális környezet (venv)

Az állapotsor jobb szélén: melyik Python fut. A projekt `.venv` mappáját magától
felismeri; kattintásra választható másik értelmező, vagy új venv hozható létre –
**egy lépésben a csomagokkal együtt** (a projekt `build_venv.sh`-jával, ha van, különben
a `requirements.txt` alapján). A *requirements.txt telepítése (frissítés)* pont a már
meglévő venv frissítésére való. Ha elkészült, a program **magától aktiválja**: ez lesz a
használt értelmező (akkor is, ha előtte kézzel másikat választottál), és a terminál is
ezzel folytatódik. Ha a telepítés hibával áll le, nem vált.
A terminál a venv-et aktiválva indul.

**Telepítés gomb:** ha a projektnek még nincs venv-je, az állapotsoron a Python mellett
megjelenik a **Telepítés** gomb. Ha a projektben van `build_venv.sh` vagy
`install-venv.sh`, azt futtatja (a gombon a neve is látszik); ha nincs, létrehozza a
`.venv`-et, és telepíti a `requirements.txt` csomagjait. Amint elkészült a venv, a gomb
eltűnik, és a program átáll rá.

**Venv-építő szkript:** ha a projekt gyökerében van `build_venv.sh` (vagy
`install-venv.sh`), a **Futtatás** menüből és az értelmező-menüből is elindítható
(*build_venv.sh futtatása*). A beépített terminálban fut, utána a program magától
átáll az elkészült `.venv`-re. Futtatási jog (`chmod +x`) nem kell hozzá, és a
`.desktop`-indítóval ellentétben nem számít, hol van a projektmappa.

## A beépített terminál

- **Másolás**: kijelölés, majd **Ctrl+C** (kijelölés nélkül a Ctrl+C megszakít) vagy
  Ctrl+Shift+C. **Beillesztés**: Ctrl+V / Ctrl+Shift+V / középső gomb.
- **Jobb klikk**: Másolás, Beillesztés, Mindent kijelöl (a teljes előzménnyel).
- **Konzol színe**: sötét (Breeze) vagy fehér – jobb klikk → *Konzol színe*, vagy
  Beállítások → Megjelenés → Színek. Csak a konzolra hat, a felület többi részére nem.
- **Görgetés**: egérgörgő, görgetősáv, **Shift+PageUp/PageDown**, Shift+Home/End.
- **Kijelölés visszafelé**: húzd a kijelölést a panel teteje fölé – magától görget.
  Dupla klikk: egy szó.
