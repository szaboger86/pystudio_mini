# PyStudio Mini – verziózás és commitok

## A verzió a git-tagből jön, kézzel nem emeljük

- Kiadás = egy `vX.Y.Z` tag (pl. `v0.16.0`). Nincs „Verzió x.y.z” commit, nincs kézi `APP_VERSION`.
- A program verziója: legutóbbi tag + azóta készült commitok száma, pl. `0.16.0+3`
  (`version_info.py`; a .deb építése a csomagba írja: `packaging/deb/build_deb.sh`).
  Így minden commit utáni build új, nagyobb verzió, az apt magától frissít (`--reinstall` nem kell).
- A `dev` ágnak nincs külön verziója: ugyanaz a számolás fut rajta, a tag az előzményekből jön.
- A tag olyan commitra kerül, ami mindhárom ág előzménye (a `dev`-en lévő, már áthozott commit),
  NEM egy csak a `main`-en vagy `preview`-n létező commitra. A +N a merge commitokat nem számolja,
  így mindhárom ágon ugyanannyi. Ha egy ág előzménye eltér (régi „Verzió” commitok), előbb
  `git merge --no-ff main` a `dev`-be (az `app_version.py` csatornája a dev-é marad), és a tag
  ide kerül.
- Pusholni csak kérésre (`Projects/CLAUDE.md`); a tagek felmenetelét a ⇅ Szinkronizálás intézi.

## Commit típusok (a cím előtt: `típus: cím`)

| Típus | Mit jelent | Verzióhatás |
|---|---|---|
| `feat` | új funkció, amit a felhasználó lát vagy használ | minor ↑ |
| `fix` | hiba javítása | csak `+N` |
| `docs` | csak szöveg: readme, súgó, tooltip, leírás | csak `+N` |
| `refactor` | kód átszervezése, a működés nem változik | csak `+N` |
| `chore` | háztartás: csomagolás, build script, függőségek, formázás, takarítás | csak `+N` |

- Törés (visszafelé nem kompatibilis változás): `feat!:` vagy `BREAKING` a leírásban → major ↑.
- Az automatikus címek (`Áthozás: …`, merge commitok, `WIP: pillanatkép`) kivételek, nincs típusuk.
- Claude is így ír commitot: `típus: cím` (magyarul), a leírás opcionális.

## Kiadás (amikor a felhasználó kéri: „kiadás”, „új verzió”, „tag”)

1. `git describe --tags --match "v[0-9]*" --abbrev=0` – a legutóbbi tag.
2. `git log <tag>..HEAD --format=%s` – az azóta készült commitok átnézése.
3. Javaslat: van `feat` → minor ↑ (0.16.0 → 0.17.0); `!`/BREAKING → major ↑; csak `fix`/`docs`/
   `refactor`/`chore` → nem kell új tag, a `+N` magától nő. A típus nélküli régi commitokat a
   tartalmuk alapján sorold be.
4. Írd ki a javasolt verziót és az indoklást (commitonként), és **várd meg a jóváhagyást**.
5. Jóváhagyás után: tag a megfelelő commitra (`git tag vX.Y.Z <sha>`), pusholás nélkül.

## Ágak

`dev` (rolling, itt fejlesztünk) → `preview` → `main`. Áthozás `--no-ff` merge-dzsel,
„Áthozás: dev → preview (…)” címmel. Az `app_version.py` ágonként saját (csak `APP_CHANNEL`
tér el), a `version_info.py` mindenhol ugyanaz.
