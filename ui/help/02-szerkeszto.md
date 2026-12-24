# Szerkesztés

## Behúzás (Tab)

- A **Tab** mindig szóközöket szúr be. Egy Tab szélessége fájltípusonként állítható:
  Beállítások → Megjelenés → *Behúzás (Tab)* (Python, Web, minden más; alapból 4).
- **Több sor kijelölve + Tab**: a sorok beljebb kerülnek; **Shift+Tab**: kijjebb.
- **Backspace** a sor eleji behúzásban egy teljes behúzásnyit töröl.
- **Enter** megtartja a behúzást; Pythonban `:` után eggyel beljebb kezd,
  `{}` között a záró zárójel a következő sorba kerül.

## Zárójelek és idézőjelek

- `(` `[` `{` mellé rögtön bekerül a párja; ha a záró jel már ott áll, a program átlépi.
- Idézőjelet csak zárójelen / listán belül párosít (pl. `print("…")`), így a
  `"""docstring"""` gond nélkül begépelhető.
- Kijelölt szöveg + nyitójel: a pár a kijelölés köré kerül.
- A kurzor melletti zárójel **párja kiemelve** látszik; pár nélküli zárójel piros.

## Kódkiegészítés

Gépelés közben (két betű után, vagy pont után) a program felajánlja a lehetséges
neveket (jedi). A javaslat hiányzó része **szürkén, gyorstippként** a kurzor után is
látszik – a **Tab** (vagy Enter) beírja. ↑ ↓: választás, Esc: bezár.
Megjegyzésben és szövegben nem jelenik meg. Nézet → *Kódkiegészítés gépelés közben*.

## Visszavonás

- **Ctrl+Z** / **Ctrl+Y**: utána a kurzornál tooltip mutatja, mi lett visszavonva és
  mi jön legközelebb (pl. *Beírás: „raise ValueError” – 255. sor*).
- Eszköztár **Visszavonás ▾** / **Mégis ▾**: a nyílra kattintva a lépések listája;
  egy elemet választva egyszerre több lépés történik.

## Nagyítás

Ctrl+görgő, Ctrl++ / Ctrl+- / Ctrl+0, vagy az állapotsorban a **− 100% +** – a
százalékra kattintva vissza az eredeti méretre. Minden szerkesztőre hat.

## Sorvég (LF / CRLF)

Az állapotsorban a sor/oszlop mellett: **LF** (Linux, macOS) vagy **CRLF** (Windows).
Megnyitáskor a PyStudio felismeri a fájl sorvégét, és mentéskor azzal írja vissza –
így egy Windowson készült fájlban egy betű átírása nem változtatja meg az összes sort
(a git sem látja úgy, mintha minden sor módosult volna). Rákattintva átváltható; a
váltás a következő mentéskor kerül a fájlba. Vegyes sorvégnél a többségi változat nyer.

## Minimap

Nézet → *Minimap (kódtérkép)*: a fájl kicsinyített képe a jobb szélen; kattintva vagy
húzva oda ugrik a szerkesztő.

## Láthatatlan karakterek

Nézet → *Láthatatlan karakterek*: szóközök (·) és tabulátorok (→) jelzése, gyanús
Unicode-karakterek (NBSP, nulla szélességű szóköz) kiemelése és javítása (Kód menü).

## Markdown

A `.md` fájlokban a címsorok, **félkövér**, *dőlt*, `kód`, idézet, felsorolás, hivatkozás
és ``` kódblokk kiemelve látszik; a formázott nézet: Előnézet (Ctrl+Shift+V).

## Shell-szkriptek

A `.sh` és `.bash` fájlok (kiterjesztés nélkül a `#!/bin/sh` vagy `bash` kezdősorúak) színezve
látszanak a szerkesztőben és az Összehasonlítás nézetben is.
