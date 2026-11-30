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

**Ág törlése…** (halvány piros pont az ágmenü alján): jelölőnégyzetekkel egyszerre több
helyi ág is törölhető. A **jelenlegi ág nem törölhető** – előbb válts át egy másikra.
Törlés előtt egy megerősítés megmutatja, hány commit veszne el (ami egyik megmaradó
ágon sincs meg), és külön jelzi a main / preview / dev ágat. **„A GitHubról is
törölje”** (alapból kikapcsolva): a kijelöltek GitHubon lévő párját is törli
(`git push --delete`) – ez visszafordíthatatlan.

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

Ha a projektnek van távoli tárolója, a fő gomb a **⇅ Szinkronizálás**: a projekt
**minden ágát** egyszerre hozza egyformára a GitHubbal – nem kell áganként feltölteni.

- ami a GitHubon újabb (pl. a másik gépen dolgoztál), lejön – minden ágon;
- ami csak a GitHubon van (új ág), annak létrejön a helyi párja;
- ami itt újabb (vagy még nincs fent), egyszerre felmegy (a `mentes/…` mentő ágak nem);
- ha egy ág mindkét gépen változott: a jelenlegi ágon rákérdez és beolvasztja, a többin
  magától összefésüli, ha nincs ütközés (ütközésnél szól: állj rá arra az ágra).

Felülírás (force push) nincs. A gomb felirata mutatja, mi vár: `↓3` lejönne, `↑2`
felmenne; ha a GitHubon újabb van, félkövér. Projekt megnyitásakor a program csendben
ránéz a GitHubra, így a másik gépen végzett munka rögtön látszik.

Ha a **jelenlegi ág még nincs fent** (pl. most hoztad létre), ugyanez a gomb
**⇡ Feltöltés: ágnév** feliratot kap: csak ezt az ágat tölti fel (előtte rákérdez), és
utána újra ⇅ Szinkronizálás lesz.

A **▾** menüben áganként: *Letöltés* (csak megnézi), *Frissítés* és *Feltöltés* (csak a
jelenlegi ág). **↗ GitHub**: a tároló oldala a böngészőben. Bejelentkezés SSH-kulccsal
(`git@github.com:…`).

Ha a projekt még nincs fent: **⇡ GitHubra tétel…** (ha a cím `https://…`:
**🔑 SSH-ra állítás…**). Varázsló: fent látszik, hol tartasz (✔ kész, ① … hátravan), és
minden sikeres lépés után magától továbblép:

1. **SSH-kulcs** – ha nincs a gépen, egy gombbal létrehozza.
2. **Beenged-e a GitHub** – ha nem: *Kulcs másolása*, *GitHub kulcsoldal ↗*
   (Authentication Key, beillesztés, Add SSH key), *Újra ellenőrzés*. Gépenként egyszer kell.
3. **Tároló** – *Létrehozás a GitHubon ↗*: kitöltve nyílik meg a böngészőben; ott csak
   *Create repository* (README nélkül). Amíg erre vár, narancs sáv jelzi: **Nézd meg a
   böngészőt!** A program magától észreveszi, és a tálcán jelez.
4. **Összekötés és feltöltés** – a kipipált ágak felmennek.

Másik gépen ugyanez az ablak köti össze a meglévő mappát (ha fent már van tartalom, csak
letölt – utána **⇣ Frissítés**).
Beállítások → Git: használom / csak megtekintés / rejtve.

## Ágváltás nem commitolt változásokkal

Alapból VS Code-szerűen: a változások jönnek az új ágra; ütközésnél kérdez
(félretétel és váltás / átvitel / eldobás – biztonságból akkor is félreteszi).
Beállítások → Git.
