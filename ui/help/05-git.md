# Git és GitHub

## Állapotsor

Bal alul az ág neve, mellette: `●` módosított, `+` új fájlok, `✔` tiszta, `⚠` ütközés,
`↑ ↓` előrébb / lemaradva a GitHubhoz képest. Kattintásra az **ágmenü** nyílik.

## Ágmenü

Két oszlop: **bal oldalt a helyi ágak** – ezek között lehet váltani (mindig helyi ágon
dolgozol); **jobb oldalt a GitHubon lévők** – csak támpont: `✔ egyezik`, `↑2 csak itt`,
`↓1 csak fent`, `nincs fent`. Kattintani ott csak a **csak fent lévő** ágra lehet
(`+ origin/<ág>` – létrejön a helyi párja). Eltérésnél **ⓘ**: az eltérő commitok
egyenként, összehasonlítással. A fejlécben **⇣ Letöltés**.

## Git panel (bal ikonsor → Git)

- **Cím** (kötelező) + **Leírás**, **Commit** – csak a kipipált fájlok kerülnek bele.
  **✨** a Cím mellett: commit üzenet javaslat, **✨ Ellenőrzés**: átnézés commit előtt
  (lásd [AI-segédek](help:ai)).
- **Pillanatkép**: minden változás egy kattintással egy „WIP: pillanatkép” commitba.
- **Változások**: dupla klikk = különbség (előtte / utána).
- **Ágak útja**: `dev →(2)→ preview →(0)→ main` – ennyi commit vár áthozásra;
  **Áthozás**: egy másik ág commitjainak átvétele (merge).
- **Commitok**: dupla klikk = megtekintés; jobb klikk: fájl visszaállítása, visszavonás
  új commitban, új ág innen, visszaállás (előtte mentő ág: `mentes/<ág>-<idő>`).

## GitHub

Ha a projektnek van távoli tárolója: **⇣ Letöltés** (fetch – csak megnézi),
**⇣ Frissítés** (pull – a helyi ág előrelép), **⇡ Feltöltés** (push – előtte
rákérdez; felülírás nincs). Bejelentkezés SSH-kulccsal (`git@github.com:…`).
Beállítások → Git: használom / csak megtekintés / rejtve.

## Ágváltás nem commitolt változásokkal

Alapból VS Code-szerűen: a változások jönnek az új ágra; ütközésnél kérdez
(félretétel és váltás / átvitel / eldobás – biztonságból akkor is félreteszi).
Beállítások → Git.
