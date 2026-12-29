# Git és GitHub

## Állapotsor

Bal alul az ág neve, mellette: `●` módosított, `+` új fájlok, `✔` tiszta, `⚠` ütközés,
`↑ ↓` előrébb / lemaradva a GitHubhoz képest. Kattintásra az **ágmenü** nyílik.

A bal szélső ikonsorban a **Git ikonon pötty** jelzi, ha nem commitolt változás van:
**kék** = módosított vagy új fájl, **piros** = ütközés. Rámutatva kiírja, hány fájlról van szó.

## Jelzés a sorszámoknál

A szerkesztőben a sorszámok mellett színes jel mutatja, mi változott **az utolsó commit
óta** (a még nem mentett szöveggel együtt, gépelés közben frissül):

- **zöld csík** – új sor,
- **kék csík** – módosított sor,
- **piros háromszög** – a két sor között sorok törlődtek.

Rámutatva a tipp megmutatja, mi volt ott az utolsó commitban. A minimapon is látszik.
Commit vagy ágváltás után magától frissül. Még soha nem commitolt (új) fájlnál és git
repón kívül nincs jelzés. Ki-be: **Nézet → Git-jelzés a sorszámoknál**.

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

- **Típus** (feat, fix, docs, refactor, chore) – a cím előtti legördülő; amíg nincs kiválasztva, a Cím és a
  Leírás zárolt. A commit „típus: cím” alakú lesz; a jelentésük: [Jelek és rövidítések](legend:commit).
  A verziót ebből és a tagekből számolja a program, kézzel nem kell emelni. Kikapcsolható: Beállítások → Git.
- **Cím** (kötelező) + **Leírás**, **Commit** – csak a kipipált fájlok kerülnek bele.
  **✨** a Cím mellett: commit üzenet javaslat, **✨ Ellenőrzés**: átnézés commit előtt
  (lásd [AI-segédek](help:ai)).
- A **Commitok** lista bal szélén a jelenlegi ág gráfja látszik (vonalak: ágak elágazása és összeérése).
- **⑂ Gráf** (a „Commitok” cím mellett): az összes ág commitjai gráfon, külön ablakban – látszik, hol ágaztak
  el és értek össze, ágak / tagek jelvényekkel. Dupla kattintás: a commit változásai.
- **Pillanatkép**: minden változás egy kattintással egy „WIP: pillanatkép” commitba.
- **Változások**: dupla klikk = különbség (előtte / utána). Jobb klikk → *Összes változás
  félretétele (stash)…*: a munkamappa tiszta lesz, a változások a lenti listába kerülnek.
- **Félretett változások (n)** (csak ha van): a félretett, nem commitolt munka – pl. amit
  ágváltáskor tett félre a program. Dupla klikk: megtekintés (fájlonként, egymás mellett).
  A lista alatt (és jobb klikkel): **Visszaállítás** – vissza a munkamappába, és kikerül
  a listából; a gomb **▾** részén: **Visszaállítás, de a listában is megmarad** (pl. több
  ágra, vagy biztonsági másolatnak); **Eldobás…** – megerősítés után, végleges.
  A másik ágon félretett szürke, mellette az ág neve; ha ütközik a mostani munkával,
  ütközésjelek kerülnek a fájlba, és a félretett példány megmarad.
- **Helyi ágak – git merge / cherry-pick**: `dev →(2)→ preview →(0)→ main` – ennyi valódi új commit
  vár **helyi** áthozásra (a GitHubhoz nem nyúl; a már átvitt másolatok, az összefésülő és a
  csak verziót módosító commitok nem számítanak bele);
  **⇣ Áthozás**: egy másik ág commitjainak átvétele *ide* (merge).
- **⇢ Átvitel**: a jelenlegi ág commitjai *innen* egy másik ágba, **ágváltás nélkül** – a munkamappa és
  a nyitott fájlok nem változnak, a nem commitolt munka itt marad. A menüben:
  **Összes** (`git merge`) vagy **Kiválogatás egyesével…** (`git cherry-pick`, jelölőnégyzetes lista) az út
  következő ágába (ajánlott); **Átvitel másik ágba…**; és **⚡ Végig**: `dev → preview → main` egy
  kattintással (`git merge`).
  Az `app_version.py` a célágé marad. Ütközésnél a célág nem változik: a program felajánlja, hogy
  átvált rá, és ott a megszokott módon javítható. A GitHubra a ⇅ Szinkronizálás tölt fel.
- **Commitok**: a listában a címük (előtte zöld jelvényként a tagek), a leírás rámutatva; dupla klikk = megtekintés; jobb klikk: fájl visszaállítása, visszavonás
  új commitban, új ág innen, visszaállás (előtte mentő ág: `mentes/<ág>-<idő>`).

## Tagek (bal ikonsor → Tag)

A **tag** egy commit állandó neve, pl. egy kiadott verzióé. Az ág továbblép a következő
committal, a tag a helyén marad – így később is pontosan megtalálható, mi volt a 0.13.2.

**Elnevezés:** egy név csak egy commitra mutathat, ezért ágonként más: a main tagje
`v0.13.2`, a többié utótagos: `v0.13.2-dev`, `v0.13.2-preview`. Az *Új tag* ablak ezt
magától ajánlja (a verziószám az `app_version.py`, `version_info.py` vagy `pyproject.toml`
fájlból jön); átírható.

- **+ Új tag…**: a jelenlegi ág utolsó commitját jelöli meg, üzenettel (`git tag -a`).
  Régebbi commithoz: Git nézet → *Commitok* → jobb klikk → **Tag ide…**
- **Lista**: név, ág, dátum és a GitHub-állapot: `✓` fent van, `⇡` csak itt, `⇣` csak a
  GitHubon, `⚠` ugyanaz a név a két helyen más commitra mutat. Szűrhető névre, üzenetre, ágra.
- **Dupla klikk**: a commit változásai. **Jobb klikk**: összehasonlítás az ág előző
  tagjével (mi változott két verzió között), új ág innen, törlés.
- **⇡ Feltöltés (n)**: csak a tagek; a **⇅ Szinkronizálás** is felviszi és lehozza őket.
- **Törlés**: csak a jelölés tűnik el, a commit megmarad. A GitHubról külön pipára törli.
  Ha a másik gépen is megvan a tag, ott is töröld, különben az a gép újra feltölti.

A Git nézet commitlistájában a tag **zöld jelvény** a cím előtt; rákattintva a Tag nézetre
ugrik. `⚠` esetén a program egyik oldalt sem írja felül: töröld azt, amelyik rossz.

## GitHub

Ha a projektnek van távoli tárolója, a fő gomb a **⇅ Szinkronizálás**: a projekt
**minden ágát és tagjét** egyszerre hozza egyformára a GitHubbal – nem kell áganként feltölteni.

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

A **▾** menü tetején: **mi jönne le / menne fel** ágonként (`ⓘ main: ↓4 lejönne – commitok
megtekintése…`) – kattintásra commitonként, összehasonlítással; semmit nem tölt le.
Alatta áganként: *Letöltés* (csak megnézi), *Frissítés* és *Feltöltés* (csak a
jelenlegi ág). **↗ GitHub**: a tároló oldala a böngészőben. Bejelentkezés SSH-kulccsal
(`git@github.com:…`).

Ha a projekt még nincs fent: **⇡ GitHubra tétel…** (ha a cím `https://…`:
**🔑 SSH-ra állítás…**). Varázsló: fent látszik, hol tartasz (✔ kész, ① … hátravan), és
minden sikeres lépés után magától továbblép:

1. **SSH-kulcs** – ha nincs a gépen, egy gombbal létrehozza.
2. **Beenged-e a GitHub** – ha nem: *Kulcs másolása*, *GitHub kulcsoldal ↗*
   (Authentication Key, beillesztés, Add SSH key), *Újra ellenőrzés*. Gépenként egyszer kell.
3. **Tároló** – ha van GitHub-token (lásd lent), *Létrehozás a GitHubon*: a program maga
   hozza létre, böngésző nélkül. Token nélkül (vagy *Inkább böngészőben ↗*): kitöltve nyílik
   meg a böngészőben; ott csak *Create repository* (README nélkül). Amíg erre vár, narancs
   sáv jelzi: **Nézd meg a böngészőt!** A program magától észreveszi, és a tálcán jelez.
4. **Összekötés és feltöltés** – a kipipált ágak felmennek.

Másik gépen ugyanez az ablak köti össze a meglévő mappát (ha fent már van tartalom, csak
letölt – utána **⇣ Frissítés**).
Beállítások → Git: használom / csak megtekintés / rejtve.

## Új projekt egyből a GitHubon

**Fájl → Új projekt…** (Ctrl+Alt+N), **Feltöltés GitHubra** kipipálva (+ *privát*): a
program létrehozza a tárolót a GitHubon (a neve a projektnévből, ékezet és szóköz nélkül,
pl. *Filmek Adatbázis* → `Filmek-Adatbazis`), elkészíti a helyi projektet, összeköti
(`git@github.com:…`) és feltölti a main és dev ágat. Utána rögtön megy a **⇅ Szinkronizálás**.
Ha a név már foglalt, semmi nem készül el. Ha a feltöltés nem sikerül (pl. ezen a gépen még
nincs SSH-kulcs), a projekt és a tároló megmarad: megnyitás után **⇡ GitHubra tétel…** befejezi.

## Projekt letöltése a GitHubról

Ha az egyik gépen új projektet kezdtél és feltöltötted (**⇡ GitHubra tétel…**), a másik
gépen: **Fájl → Projekt letöltése a GitHubról…**. A lista a GitHubon lévő összes
tárolódat mutatja; alapból csak azokat, amelyek **ezen a gépen még nincsenek meg**
(a meglévők mellett `✔` és a mappájuk – ott a gomb: *Megnyitás*). Kiválasztod,
**⇣ Letöltés és megnyitás** – a projekt a megszokott mappába kerül (pl.
`~/Projects/`; *Másik mappa…*-val átállítható, megjegyzi), és rögtön megnyílik.
Utána a **⇅ Szinkronizálás** ugyanúgy működik, mint a többinél.

Több projekt egyszerre: pipáld ki őket (vagy **Összes kijelölése** alul) – egymás után
töltődnek le. A **Hova:** mező mutatja (és átírható), melyik mappába kerülnek;
*Tallózás…*-sal is választható. **Megnyitás letöltés után**: kikapcsolva csak letölt
(a projektek a Legutóbbi projektek között lesznek). Ami már megvan a gépen, nem
pipálható – dupla kattintásra megnyílik.

Ha a gépen már van egy azonos nevű, de a GitHubbal **össze nem kötött** példány (pl. a
projektet régebben mindkét gépen külön kezdted), a listában `⚠ … – nincs összekötve`
áll, a gomb pedig **⇄ Összekötés és megnyitás**: beállítja a GitHub-címet és letölti a
GitHub állapotát – a helyi ágakhoz, fájlokhoz nem nyúl. Utána a **⇅ Szinkronizálás**
hozza egyformára (ahol mindkét helyen változott, beolvasztja). Tipp: a csak itt lévő,
régi ágakat előtte érdemes törölni (ágmenü → Ág törlése…), különben a Szinkronizálás
feltölti őket.

## GitHub-token

Első használatkor (letöltés vagy új tároló) a program egy **tokent** kér: *Token
létrehozása ↗* – a GitHub oldala kitöltve nyílik –, ott *Repository access: All
repositories* és *Repository permissions: Administration → Read and write* (ezzel a
*Metadata: Read-only* is bekerül; jogosultság nélkül a GitHub visszaállítja *Public
repositories*-ra), *Generate token*, a `github_pat_…` szöveget beilleszted. Gépenként
egyszer kell. A tárolók listájához és új tároló létrehozásához kell – fájlokat nem tölt
fel (az az SSH-kulccsal megy). A letöltés ablakának ⚙ menüjében cserélhető, törölhető.

A régebbi, **csak olvasó** token listázni tud, tárolót létrehozni nem – a program ilyenkor
szól. Nem kell újat készíteni: GitHubon *Tokenek* → a token → *Edit* → *Administration:
Read and write* → *Update* (a token szövege nem változik).

## Ágváltás nem commitolt változásokkal

Alapból VS Code-szerűen: a változások jönnek az új ágra; ütközésnél kérdez
(félretétel és váltás / átvitel / eldobás – biztonságból akkor is félreteszi).
Beállítások → Git.

## Félretett változások (stash)

**Mi ez?** A *stash* (félretevő tároló) a még **nem commitolt** munka ideiglenes helye.
Félretételkor a változások (az új, még nem követett fájlokkal együtt) elmentődnek, a
munkamappa pedig tiszta lesz – mintha a legutóbbi commit óta semmit nem csináltál volna.
Később bármikor visszahozhatók. Nem commit: nem kerül a commitok közé, és a GitHubra
sem megy fel (a ⇅ Szinkronizálás sem viszi át) – **csak ezen a gépen** van meg.

**Mikor jó?**
- Ágváltásnál: félbehagyott munkával kell átmenni egy másik ágra (a program ilyenkor
  magától is félreteheti – lásd fent: *Ágváltás nem commitolt változásokkal*).
- Gyorsan ki kell próbálni valamit tiszta állapotból, de a mostani munka még nem kész
  commitra.
- Biztonsági másolat: a „Force Checkout” (eldobás ágváltáskor) is ide teszi a változásokat,
  így visszahozhatók.

**Hol látom?** Git panel → a *Változások* alatt: **Félretett változások (n)** – mindig
látszik; ha nincs, a doboz üres („Nincs félretett változás”), a gombok szürkék. Másik gépen készült stash itt nem jelenik meg – az csak ott van.
Minden bejegyzésnél: mi az (pl. „félretéve ágváltáskor”, vagy a saját megjegyzésed), mikor
készült, és ha másik ágon tették félre, szürkén az ág neve.

**Műveletek:**
- **Félretétel**: *Változások* → jobb klikk → *Összes változás félretétele (stash)…*
  (egy rövid megjegyzés adható hozzá).
- **Megtekintés**: dupla klikk – fájlonként, a félretétel előtti és a félretett állapot
  egymás mellett.
- **Visszaállítás** (`git stash pop`): a változások visszakerülnek a munkamappába, a
  bejegyzés kikerül a listából.
- **Visszaállítás, de a listában is megmarad** (`git stash apply`, a gomb ▾ részén):
  ugyanez, de a félretett példány is megmarad – pl. ha több ágra is rá akarod tenni,
  vagy amíg kipróbálod, jó-e így.
- **Eldobás…** (`git stash drop`): végleges törlés, megerősítés után.

**Ha ütközik:** ha a visszaállított változások ugyanazt a részt érintik, mint a mostani
munka vagy egy azóta készült commit, az ütköző fájlokba `<<<<<<<` / `>>>>>>>` jelek
kerülnek (javítás: Git panel, mint áthozásnál), a félretett példány pedig megmarad a
listában. Tipp: visszaállítás előtt érdemes commitolni vagy félretenni a mostani munkát.
