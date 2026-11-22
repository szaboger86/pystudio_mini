# ui/invisibles.py
# ----------------

"""
Láthatatlan és „álcázott” karakterek felismerése.

Tipikus fejfájás: weboldalról / PDF-ből / chatből bemásolt kódban egy nem törhető
szóköz (U+00A0) vagy nulla szélességű szóköz (U+200B) bújik meg. Szemre ugyanolyan,
mint a sima szóköz (vagy semmi sem látszik), a Python mégis SyntaxError-t ad, vagy
két „egyforma” szöveg nem egyenlő.

    suspicious(ch)  → magyar leírás, ha gyanús; különben None
    fix_text(text)  → (javított szöveg, cserék száma): a szóközféléket sima szóközre
                      cseréli, a láthatatlan vezérlőket törli
"""

from __future__ import annotations

import re
import unicodedata

# Szóköznek látszó, de nem sima szóköz → javításkor sima szóköz lesz belőle
SPACE_LIKE = {
    0x00A0: "nem törhető szóköz (NBSP) – gyakran weboldalról / Wordből másolva",
    0x1680: "ogham szóköz",
    0x2000: "fél kvirt szóköz", 0x2001: "kvirt szóköz", 0x2002: "en szóköz",
    0x2003: "em szóköz", 0x2004: "harmad-em szóköz", 0x2005: "negyed-em szóköz",
    0x2006: "hatod-em szóköz", 0x2007: "számjegy szélességű szóköz",
    0x2008: "írásjel szélességű szóköz", 0x2009: "keskeny szóköz",
    0x200A: "hajszálszóköz", 0x202F: "keskeny nem törhető szóköz",
    0x205F: "matematikai szóköz", 0x3000: "széles (ideografikus) szóköz",
    0x3164: "hangul kitöltő (üresnek látszik)", 0xFFA0: "félszélességű hangul kitöltő",
}

# Egyáltalán nem látszó karakterek → javításkor törlődnek
ZERO_WIDTH = {
    0x00AD: "feltételes elválasztójel (soft hyphen)",
    0x034F: "összekapcsoló grafémajel",
    0x061C: "arab betűjel (írásirány)",
    0x115F: "hangul kitöltő", 0x1160: "hangul kitöltő",
    0x17B4: "khmer magánhangzó-jel", 0x17B5: "khmer magánhangzó-jel",
    0x180E: "mongol magánhangzó-elválasztó",
    0x200B: "nulla szélességű szóköz (ZWSP)",
    0x200C: "nulla szélességű nem-összekötő (ZWNJ)",
    0x200D: "nulla szélességű összekötő (ZWJ)",
    0x200E: "balról jobbra jel (LRM)", 0x200F: "jobbról balra jel (RLM)",
    0x2028: "sorelválasztó (LS)", 0x2029: "bekezdéselválasztó (PS)",
    0x202A: "írásirány-vezérlő (LRE)", 0x202B: "írásirány-vezérlő (RLE)",
    0x202C: "írásirány-vezérlő (PDF)", 0x202D: "írásirány-felülíró (LRO)",
    0x202E: "írásirány-felülíró (RLO) – „Trojan Source” támadásra is használják",
    0x2060: "szókapcsoló (word joiner)", 0x2061: "láthatatlan függvényjel",
    0x2062: "láthatatlan szorzásjel", 0x2063: "láthatatlan elválasztó",
    0x2064: "láthatatlan pluszjel",
    0x2066: "írásirány-elkülönítő (LRI)", 0x2067: "írásirány-elkülönítő (RLI)",
    0x2068: "írásirány-elkülönítő (FSI)", 0x2069: "írásirány-elkülönítő vége (PDI)",
    0xFEFF: "BOM / nulla szélességű nem törhető szóköz – a fájl elején is gondot okozhat",
    0xFFF9: "interlineáris jel", 0xFFFA: "interlineáris jel", 0xFFFB: "interlineáris jel",
}


def suspicious(ch: str) -> str | None:
    """Magyar leírás, ha a karakter gyanús (láthatatlan / szóköznek álcázott)."""
    code = ord(ch)
    text = SPACE_LIKE.get(code) or ZERO_WIDTH.get(code)
    if text is None:
        # Egyéb vezérlőkarakter (a tabulátor kivételével) is gyanús
        if ch in "\t\n\r" or unicodedata.category(ch) not in ("Cc", "Cf"):
            return None
        text = "vezérlőkarakter"
    name = unicodedata.name(ch, "")
    return f"U+{code:04X} {name}".rstrip() + f"\n{text}"


def is_space_like(ch: str) -> bool:
    return ord(ch) in SPACE_LIKE


def fix_text(text: str) -> tuple[str, int]:
    """A szóközféléket sima szóközre cseréli, a láthatatlan vezérlőket törli."""
    out, count = [], 0
    for ch in text:
        if ch in "\t\n":
            out.append(ch)
        elif is_space_like(ch):
            out.append(" ")
            count += 1
        elif suspicious(ch):
            count += 1
        else:
            out.append(ch)
    return "".join(out), count


def _build_pattern() -> re.Pattern[str]:
    codes = sorted(SPACE_LIKE) + sorted(ZERO_WIDTH)
    chars = "".join(re.escape(chr(c)) for c in codes)
    # + vezérlőkarakterek a tabulátor és a sortörés kivételével
    return re.compile(f"[{chars}\\x00-\\x08\\x0b-\\x1f\\x7f-\\x9f]")


SUSPICIOUS_RE = _build_pattern()
