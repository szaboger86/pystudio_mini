# ui/commit_types.py
# ------------------
"""
Commit típusok: a Git panel cím előtti legördülője ( `típus: cím` ). A típusból látszik,
mi változott, és a kiadáskor ebből dől el a verzió (lásd CLAUDE.md):

    feat → új funkció (minor ↑) · fix, docs, refactor, chore → csak a +N nő

Beállítás: Beállítások → Git → „Commit típus választása” (alapértelmezett: be).
Az automatikus címek (Áthozás: …, WIP: pillanatkép) kivételek, nincs típusuk.
"""

from __future__ import annotations

from ui.settings import app_settings

# (típus, rövid, konkrét leírás a tooltiphez)
TYPES: tuple[tuple[str, str], ...] = (
    ("feat", "Új funkció, amit a felhasználó lát vagy használ. Új verziót (minor) ad."),
    ("fix", "Hiba javítása: a program újra helyesen működik."),
    ("docs", "Csak szöveg: readme, súgó, tooltip, leírás."),
    ("refactor", "A kód átszervezése, tisztítása – a működés nem változik."),
    ("chore", "Háztartás: csomagolás, build, függőségek, formázás, takarítás."),
)
KEYS = tuple(key for key, _ in TYPES)

# Ezekkel kezdődő címek automatikusak: típus nélkül mennek
EXEMPT_PREFIXES = ("Áthozás:", "WIP:", "Merge", "Revert", "Módosítás:")


def types_enabled() -> bool:
    return str(app_settings().value("git/commit_types", True)).lower() not in ("false", "0")


def split_type(title: str) -> tuple[str, str]:
    """„feat: Valami” → („feat”, „Valami”); „feat!: …” is; ha nincs típus: („”, cím)."""
    head, sep, rest = title.partition(":")
    key = head.strip().rstrip("!")
    if sep and key in KEYS:
        return head.strip(), rest.strip()
    return "", title.strip()


def is_exempt(title: str) -> bool:
    return title.strip().startswith(EXEMPT_PREFIXES)
