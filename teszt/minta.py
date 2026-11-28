"""Minta Python-fájl a PyStudio Mini szerkesztőjének kipróbálásához.

Egy kis raktárnyilvántartás: termékek, készlet, rendelések, összesítés.
Futtatás (F5): kiírja a raktár állapotát a terminálba, a végén a kilépési kóddal.
Futtatás --ablak kapcsolóval: egy PySide6 üzenetablakban is megmutatja az összegzést.

Mit érdemes kipróbálni rajta:
  * Ctrl+F  – keress rá: termek  (sok találat), majd Aa / ab / .* kapcsolókkal
  * Ctrl+H  – cseréld a "darab" szót "db"-re, aztán Ctrl+Z-vel vissza
  * Ctrl+Shift+F – keress a teljes projektben: Raktar
  * Nézet → Minimap – a fájl elég hosszú, hogy legyen értelme ugrálni benne
  * zárójelek – kattints egy ( [ { elé: kiemelődik a párja (a lenti JELENTES_SABLON-ban
    sok egymásba ágyazott zárójel van)
  * Tab / Shift+Tab – jelölj ki több sort valamelyik függvényben
  * kódkiegészítés – a fájl végén, a "Gyakorlás" résznél: gépeld be: QMessa, raktar.oss,
    Termek(, datetime.da
  * Ctrl+görgő – nagyítás
"""

from __future__ import annotations

import datetime
import sys
from dataclasses import dataclass, field

# --- Alapadatok -------------------------------------------------------------

AFA_KULCS = 0.27
FIGYELMEZTETESI_SZINT = 5  # ennyi darab alatt a termék "fogyóban" van
PENZNEM = "Ft"

KATEGORIAK = {
    "iroda": ["toll", "papír", "tűzőgép", "irattartó"],
    "elektronika": ["egér", "billentyűzet", "monitor", "kábel"],
    "konyha": ["bögre", "kávé", "tea", "cukor"],
}

JELENTES_SABLON = {
    "fejlec": ("Raktárjelentés", {"datum": None, "keszitette": "PyStudio Mini"}),
    "oszlopok": [("Név", 18), ("Kategória", 12), ("Darab", 7), ("Egységár", 10), ("Érték", 12)],
    "lablec": {"osszesen": ["netto", "afa", "brutto"], "figyelmeztetes": [(1, "fogyóban")]},
}


# --- Adatszerkezetek --------------------------------------------------------


@dataclass
class Termek:
    """Egy termék a raktárban."""

    nev: str
    kategoria: str
    darab: int
    egysegar: int  # nettó, forintban

    @property
    def ertek(self) -> int:
        """A készlet nettó értéke (darab × egységár)."""
        return self.darab * self.egysegar

    @property
    def fogyoban(self) -> bool:
        return self.darab < FIGYELMEZTETESI_SZINT

    def kivesz(self, mennyiseg: int) -> None:
        if mennyiseg <= 0:
            raise ValueError("A mennyiségnek pozitívnak kell lennie")
        if mennyiseg > self.darab:
            raise ValueError(f"Nincs elég {self.nev}: {self.darab} darab van, {mennyiseg} kellene")
        self.darab -= mennyiseg

    def betesz(self, mennyiseg: int) -> None:
        if mennyiseg <= 0:
            raise ValueError("A mennyiségnek pozitívnak kell lennie")
        self.darab += mennyiseg


@dataclass
class Rendeles:
    """Egy rendelés: termék neve → darab."""

    azonosito: str
    tetelek: dict[str, int]
    datum: datetime.date = field(default_factory=datetime.date.today)


@dataclass
class Raktar:
    """A teljes raktár: termékek és a teljesített rendelések naplója."""

    termekek: dict[str, Termek] = field(default_factory=dict)
    naplo: list[str] = field(default_factory=list)

    # --- termékek

    def felvesz(self, termek: Termek) -> None:
        if termek.nev in self.termekek:
            self.termekek[termek.nev].betesz(termek.darab)
            self.naplo.append(f"+{termek.darab} {termek.nev} (meglévő termék)")
        else:
            self.termekek[termek.nev] = termek
            self.naplo.append(f"új termék: {termek.nev} ({termek.darab} darab)")

    def keres(self, reszlet: str) -> list[Termek]:
        """Termékek, amelyek nevében szerepel a részlet (kis- és nagybetű nem számít)."""
        reszlet = reszlet.lower()
        return [t for t in self.termekek.values() if reszlet in t.nev.lower()]

    def kategoriankent(self) -> dict[str, list[Termek]]:
        csoportok: dict[str, list[Termek]] = {}
        for termek in self.termekek.values():
            csoportok.setdefault(termek.kategoria, []).append(termek)
        return csoportok

    # --- rendelések

    def teljesit(self, rendeles: Rendeles) -> bool:
        """Teljesíti a rendelést, ha minden tételből van elég; különben semmit nem vesz ki."""
        hianyzik = [
            nev
            for nev, darab in rendeles.tetelek.items()
            if nev not in self.termekek or self.termekek[nev].darab < darab
        ]
        if hianyzik:
            self.naplo.append(f"{rendeles.azonosito}: nem teljesíthető, hiányzik: {', '.join(hianyzik)}")
            return False
        for nev, darab in rendeles.tetelek.items():
            self.termekek[nev].kivesz(darab)
        self.naplo.append(f"{rendeles.azonosito}: teljesítve ({sum(rendeles.tetelek.values())} darab)")
        return True

    # --- összesítés

    def osszes_netto(self) -> int:
        return sum(t.ertek for t in self.termekek.values())

    def osszes_brutto(self) -> int:
        return round(self.osszes_netto() * (1 + AFA_KULCS))

    def fogyoban_levok(self) -> list[Termek]:
        return sorted((t for t in self.termekek.values() if t.fogyoban), key=lambda t: t.darab)


# --- Megjelenítés -----------------------------------------------------------


def penz(osszeg: int) -> str:
    """1234567 → '1 234 567 Ft'"""
    return f"{osszeg:,}".replace(",", " ") + f" {PENZNEM}"


def tablazat(raktar: Raktar) -> str:
    oszlopok = JELENTES_SABLON["oszlopok"]
    fejlec = "".join(nev.ljust(szelesseg) for nev, szelesseg in oszlopok)
    sorok = [fejlec, "-" * len(fejlec)]
    for kategoria, termekek in sorted(raktar.kategoriankent().items()):
        for termek in sorted(termekek, key=lambda t: t.nev):
            jel = " !" if termek.fogyoban else ""
            sorok.append(
                termek.nev.ljust(oszlopok[0][1])
                + kategoria.ljust(oszlopok[1][1])
                + str(termek.darab).rjust(oszlopok[2][1] - 2).ljust(oszlopok[2][1])
                + penz(termek.egysegar).rjust(oszlopok[3][1])
                + penz(termek.ertek).rjust(oszlopok[4][1])
                + jel
            )
    return "\n".join(sorok)


def osszegzes(raktar: Raktar) -> str:
    netto = raktar.osszes_netto()
    sorok = [
        f"Termékek száma: {len(raktar.termekek)}",
        f"Nettó érték:    {penz(netto)}",
        f"ÁFA ({AFA_KULCS:.0%}):      {penz(raktar.osszes_brutto() - netto)}",
        f"Bruttó érték:   {penz(raktar.osszes_brutto())}",
    ]
    fogyo = raktar.fogyoban_levok()
    if fogyo:
        sorok.append("Fogyóban: " + ", ".join(f"{t.nev} ({t.darab} darab)" for t in fogyo))
    return "\n".join(sorok)


# --- Mintaadatok ------------------------------------------------------------


def minta_raktar() -> Raktar:
    raktar = Raktar()
    arak = {
        "toll": 250, "papír": 2490, "tűzőgép": 3990, "irattartó": 890,
        "egér": 5990, "billentyűzet": 12990, "monitor": 64990, "kábel": 1490,
        "bögre": 1990, "kávé": 3490, "tea": 1290, "cukor": 590,
    }
    darabok = [40, 12, 3, 25, 8, 4, 2, 30, 15, 6, 9, 1]
    nevek = [nev for termekek in KATEGORIAK.values() for nev in termekek]
    for nev, darab in zip(nevek, darabok, strict=True):
        kategoria = next(k for k, lista in KATEGORIAK.items() if nev in lista)
        raktar.felvesz(Termek(nev, kategoria, darab, arak[nev]))
    return raktar


def minta_rendelesek() -> list[Rendeles]:
    return [
        Rendeles("R-001", {"toll": 10, "papír": 2}),
        Rendeles("R-002", {"monitor": 1, "kábel": 2, "egér": 1}),
        Rendeles("R-003", {"cukor": 5}),  # ebből nincs elég
        Rendeles("R-004", {"kávé": 2, "bögre": 4, "tea": 3}),
    ]


# --- Program ----------------------------------------------------------------


def ablakban_mutat(szoveg: str) -> None:
    """--ablak: az összegzés egy PySide6 üzenetablakban is (bezárás után kilép)."""
    from PySide6.QtWidgets import QApplication, QMessageBox

    app = QApplication.instance() or QApplication(sys.argv)
    QMessageBox.information(None, "Raktárjelentés", szoveg)
    app.quit()


def main(argv: list[str]) -> int:
    raktar = minta_raktar()
    print(f"Raktárjelentés – {datetime.date.today():%Y. %m. %d.}\n")

    for rendeles in minta_rendelesek():
        raktar.teljesit(rendeles)

    print(tablazat(raktar))
    print()
    print(osszegzes(raktar))
    print("\nNapló:")
    for bejegyzes in raktar.naplo:
        print(f"  • {bejegyzes}")

    if "--ablak" in argv:
        ablakban_mutat(osszegzes(raktar))

    # Kilépési kód: 1, ha van fogyóban lévő termék (a terminálban látszik: [Kilépési kód: 1])
    return 1 if raktar.fogyoban_levok() else 0


# --- Gyakorlás: kódkiegészítés ---------------------------------------------
# Az alábbi üres függvénybe gépeld be (Tab-bal fogadd el a szürke gyorstippet):
#   raktar = minta_r        → minta_raktar
#   raktar.oss              → osszes_netto / osszes_brutto (↑ ↓ váltás)
#   datetime.da             → date / datetime
#   from PySide6.QtWidgets import QMessa   → QMessageBox


def gyakorlas() -> None:
    pass


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
