# Keresés és csere

## A nyitott fájlban – Ctrl+F

A szerkesztő jobb felső sarkában nyílik meg.

- **Enter** / **F3**: következő találat, **Shift+Enter** / **Shift+F3**: előző, **Esc**: bezár.
- **Aa**: kis- és nagybetű számít · **ab**: csak egész szó · **.\***: reguláris kifejezés.
- **Ctrl+H** vagy **▸**: csere. *Csere* = az aktuális találat, *Mind* = az összes
  (egy lépésben visszavonható). Reguláris kifejezésnél `\1`, `\2` a csoportokra hivatkozik.

## A teljes projektben – Ctrl+Shift+F

Bal oldali ikonsor → **Keresés és csere**.

- A találatok fájlonként csoportosítva; kattintásra a fájl megnyílik, a találat kijelölve.
- **Fájlok** mező: `*.py` (csak Python), `ui/` (csak az ui mappa), `!teszt/` (kihagyás),
  vesszővel elválasztva.
- A git által figyelmen kívül hagyott fájlokat (pl. `.venv`, `build`) és a
  `.pystudio` mappát kihagyja.
- **Mind cseréje**: előtte rákérdez. Nyitott fájlban a szerkesztőben cserél
  (visszavonható, menteni kell), a többi fájlt a lemezen írja át.
