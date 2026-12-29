"""Súgó → Jelek és rövidítések (F1): a programban látható jelek és betűk magyarázata.

    ┌ Jelek és rövidítések ─────────────────────────────────────────────────────┐
    │ [ Keresés: pl. D, ↑, ütközés … ]                                          │
    │ Mind               │ Jel │ Jelentés             │ Angolul   │ Hol látod   │
    │ Fájlállapot (git) ▸│ M   │ módosított           │ Modified  │ Változások… │
    │ Állapotsor         │ A   │ új (hozzáadva)       │ Added     │ …           │
    │ Ágmenü             │ D   │ törölt               │ Deleted   │ …           │
    └────────────────────┴─────┴──────────────────────┴───────────┴─────────────┘

Nem modális: nyitva maradhat a munka mellett. A git fájlállapotok magyar neve a
git_ops.STATUS_LABELS-ből jön, így ha ott bővül, a súgó magától követi.
Más ablakból is nyitható egy adott témakörnél: show_legend(widget, "status").
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui.git_ops import STATUS_LABELS


@dataclass(frozen=True)
class Section:
    key: str
    title: str
    rows: tuple[tuple[str, str, str, str], ...]  # (jel, jelentés, angolul, hol látod)


_CHANGES = "Git panel → Változások; commit / eltérés ablak fájllistája"

# Angol név és rövid hely a git fájlállapotokhoz (a magyar név: STATUS_LABELS)
_STATUS_EXTRA = {
    "M": ("Modified", _CHANGES),
    "A": ("Added", _CHANGES),
    "D": ("Deleted", _CHANGES),
    "R": ("Renamed", _CHANGES),
    "C": ("Copied", "commit / eltérés ablak fájllistája"),
    "?": ("Untracked", "Git panel → Változások (még sosem volt commitolva)"),
    "U": ("Unmerged", "Git panel → Változások, áthozás (merge) ütközésnél"),
    "T": ("Type change", _CHANGES + " (pl. fájlból szimbolikus link lett)"),
}


def _sections() -> list[Section]:
    status_rows = tuple(
        (code, label, *_STATUS_EXTRA.get(code, ("", _CHANGES)))
        for code, label in STATUS_LABELS.items()
    )
    return [
        Section("status", "Fájlállapot (git)", status_rows),
        Section(
            "statusbar",
            "Állapotsor",
            (
                (
                    "●",
                    "nem commitolt, módosított fájlok száma",
                    "modified",
                    "bal alul, az ág neve mellett",
                ),
                (
                    "+",
                    "új, még nem követett fájlok száma",
                    "untracked",
                    "bal alul, az ág neve mellett",
                ),
                (
                    "✔",
                    "tiszta: nincs nem commitolt változás",
                    "clean",
                    "bal alul, az ág neve mellett",
                ),
                (
                    "⚠",
                    "ütközés: áthozás (merge) közben kézi döntés kell",
                    "conflict",
                    "bal alul",
                ),
                (
                    "↑ ↓",
                    "ennyivel jár előrébb / van lemaradva a követett távoli ághoz képest",
                    "ahead / behind",
                    "bal alul, ha az ág követ egy GitHub-ágat",
                ),
                (
                    "Ruff ✔",
                    "a Ruff nem talált hibát a nyitott fájlban",
                    "",
                    "jobb alul",
                ),
                (
                    "Ruff ✖",
                    "a Ruff hibát vagy figyelmeztetést talált (Problémák fül)",
                    "",
                    "jobb alul",
                ),
            ),
        ),
        Section(
            "branches",
            "Ágmenü",
            (
                (
                    "●",
                    "az aktuális ág (ezen dolgozol)",
                    "current branch",
                    "ágmenü, bal oszlop",
                ),
                (
                    "✔ egyezik",
                    "a helyi ág és a GitHubon lévő párja ugyanott tart",
                    "up to date",
                    "ágmenü, jobb oszlop",
                ),
                (
                    "↑ csak itt",
                    "ennyi commit van helyben, ami a GitHubon még nincs (Feltöltés)",
                    "ahead",
                    "ágmenü, jobb oszlop; Git panel",
                ),
                (
                    "↓ csak fent",
                    "ennyi commit van a GitHubon, ami helyben még nincs (Frissítés)",
                    "behind",
                    "ágmenü, jobb oszlop; Git panel",
                ),
                ("—", "ennek az ágnak a másik oldalon nincs párja", "", "ágmenü"),
                (
                    "nincs fent",
                    "a helyi ág még nincs feltöltve a GitHubra",
                    "not pushed",
                    "ágmenü, jobb oszlop",
                ),
                (
                    "+ origin/<ág>",
                    "csak a GitHubon lévő ág – kattintásra létrejön a helyi párja",
                    "track remote branch",
                    "ágmenü, jobb oszlop",
                ),
                (
                    "ⓘ",
                    "az eltérő commitok egyenként, összehasonlítással",
                    "",
                    "ágmenü, eltérő soroknál",
                ),
                (
                    "⇣ Letöltés",
                    "megnézi, mi van a GitHubon; a helyi ágakhoz nem nyúl",
                    "fetch",
                    "ágmenü fejléce; Git panel",
                ),
                (
                    "⇣ Frissítés",
                    "letöltés, és a helyi ág előrelép a GitHubon lévőre",
                    "pull",
                    "Git panel",
                ),
                (
                    "⇡ Feltöltés",
                    "a helyi commitok felküldése a GitHubra (felülírás nincs)",
                    "push",
                    "Git panel",
                ),
                (
                    "origin",
                    "a GitHubon lévő tároló szokásos neve",
                    "remote",
                    "ágmenü, Git panel",
                ),
            ),
        ),
        Section(
            "flow",
            "Ágak útja",
            (
                (
                    "dev →(2)→ preview",
                    "a dev-ben 2 commit van, ami a preview-ba még nem került át",
                    "",
                    "Git panel → Ágak útja",
                ),
                (
                    "→(0)→",
                    "nincs mit áthozni: a két ág ebben az irányban rendben van",
                    "",
                    "Git panel → Ágak útja",
                ),
                (
                    "Áthozás",
                    "egy másik ág commitjainak átvétele az aktuális ágba",
                    "merge",
                    "Git panel → Áthozás másik ágból",
                ),
                (
                    "Átvitel",
                    "az aktuális ág commitjai egy másik ágba, ágváltás nélkül",
                    "merge / cherry-pick",
                    "Git panel → Átvitel",
                ),
                (
                    "mentes/<ág>-<idő>",
                    "mentő ág visszaállítás előtt – ebből bármikor visszahozható",
                    "backup branch",
                    "ágmenü, helyi ágak",
                ),
            ),
        ),
        Section(
            "commit",
            "Commit típusok",
            (
                (
                    "feat",
                    "új funkció, amit a felhasználó lát vagy használ – kiadáskor minor ↑ (0.16 → 0.17)",
                    "feature",
                    "Git panel → típus legördülő; pl. „Képek csatolása a Claude panelben”",
                ),
                (
                    "fix",
                    "hiba javítása – csak a verzió +N száma nő (0.16.0+3)",
                    "bug fix",
                    "Git panel → típus legördülő; pl. „a vízszintes görgetés nem ugrik el”",
                ),
                (
                    "docs",
                    "csak szöveg: readme, súgó, tooltip, leírás",
                    "documentation",
                    "Git panel → típus legördülő; pl. „a Szinkronizálás gomb tooltipje”",
                ),
                (
                    "refactor",
                    "a kód átszervezése, tisztítása – a működés nem változik",
                    "refactoring",
                    "Git panel → típus legördülő; pl. hosszú függvény szétbontása",
                ),
                (
                    "chore",
                    "háztartás: csomagolás, build script, függőségek, formázás, takarítás",
                    "chore (tennivaló)",
                    "Git panel → típus legördülő; pl. a build_deb.sh módosítása",
                ),
                (
                    "feat!:",
                    "törés: visszafelé nem kompatibilis változás – kiadáskor major ↑ (a típust a címbe kell írni)",
                    "breaking change",
                    "Git panel → Cím mező",
                ),
                (
                    "0.16.0+3",
                    "verzió: a legutóbbi kiadás (tag) 0.16.0, azóta 3 commit – a program magától számolja",
                    "",
                    "Névjegy, a telepített csomag verziója",
                ),
            ),
        ),
        Section(
            "compare",
            "Összehasonlítás",
            (
                (
                    "piros sor",
                    "kikerült (az előtte állapotban még megvolt)",
                    "removed",
                    "Összehasonlítás fül",
                ),
                (
                    "zöld sor",
                    "bekerült (az utána állapotban jelent meg)",
                    "added",
                    "Összehasonlítás fül",
                ),
                (
                    "csíkozott terület",
                    "azon az oldalon nincs ilyen sor (a két oldal igazítása)",
                    "",
                    "Összehasonlítás fül",
                ),
                (
                    "+5 −3",
                    "5 sor bekerült, 3 kikerült ebben a fájlban",
                    "insertions / deletions",
                    "commit / eltérés ablak fájllistája",
                ),
                (
                    "Előtte / Utána",
                    "a commit előtti (szülő) és utáni állapot",
                    "before / after",
                    "Összehasonlítás fül",
                ),
                (
                    "Csak itt / Csak fent",
                    "commit, ami csak helyben / csak a GitHubon van meg",
                    "ahead / behind",
                    "ⓘ eltérés ablak",
                ),
            ),
        ),
        Section(
            "editor",
            "Szerkesztő",
            (
                ("*", "a fülön: nem mentett változás", "unsaved", "szerkesztő fülei"),
                (
                    "áthúzott piros fül",
                    "ezen az ágon nincs ilyen fájl (mentéssel újra létrehozható)",
                    "",
                    "szerkesztő fülei, ágváltás után",
                ),
                ("●", "hiba (a program így nem futna le)", "error", "Problémák fül"),
                (
                    "▲",
                    "figyelmeztetés (lefut, de érdemes javítani)",
                    "warning",
                    "Problémák fül",
                ),
                (
                    "I001, F401 stb.",
                    "a Ruff szabályának kódja – rámutatva látszik a leírása",
                    "rule code",
                    "szerkesztő sorvége, Problémák fül",
                ),
                (
                    "ⓘ",
                    "kódmagyarázat Claude-dal a függvény / osztály mellett",
                    "",
                    "szerkesztő, def / class sor",
                ),
                (
                    "✨",
                    "AI-segéd (Claude): commit üzenet, ellenőrzés commit előtt, hiba magyarázata",
                    "",
                    "Git panel; Problémák / szerkesztő jobb klikk",
                ),
            ),
        ),
    ]


ALL = "Mind"


class LegendDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Jelek és rövidítések")
        self.setModal(False)
        self.resize(1000, 560)
        self._sections = _sections()

        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Keresés: pl. D, ↑, ütközés, push …")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._refresh)
        layout.addWidget(self.search)

        split = QSplitter(Qt.Orientation.Horizontal)
        self.topics = QListWidget()
        self.topics.addItem(ALL)
        for section in self._sections:
            self.topics.addItem(section.title)
        self.topics.currentRowChanged.connect(self._refresh)
        split.addWidget(self.topics)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(
            ["Jel", "Jelentés", "Angolul", "Hol látod"]
        )
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setWordWrap(True)
        # Az oszlopszélesség kézzel állítható (a fejléc elválasztóját húzva); az utolsó
        # oszlop kitölti a maradékot. Az induló szélességeket a tartalomhoz igazítjuk.
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        header.setToolTip(
            "Az oszlopok szélessége a fejléc elválasztóinak húzásával állítható"
        )
        header.sectionResized.connect(lambda *_: self.table.resizeRowsToContents())
        self._widths_set = False
        split.addWidget(self.table)
        split.setStretchFactor(1, 1)
        split.setSizes([190, 800])
        layout.addWidget(split, 1)

        bottom = QHBoxLayout()
        self.count = QLabel()
        self.count.setObjectName("settingsDescriptionLabel")
        bottom.addWidget(self.count)
        bottom.addStretch(1)
        close = QPushButton("Bezárás")
        close.clicked.connect(self.close)
        bottom.addWidget(close)
        layout.addLayout(bottom)

        self.topics.setCurrentRow(0)

    def show_section(self, key: str | None) -> None:
        """Egy témakör kiválasztása (None: Mind); a keresést törli."""
        self.search.clear()
        row = next((i + 1 for i, s in enumerate(self._sections) if s.key == key), 0)
        self.topics.setCurrentRow(row)
        self._refresh()

    def _refresh(self, *_args) -> None:
        query = self.search.text().strip().casefold()
        # Kereséskor minden témakörben keres
        chosen = self.topics.currentRow()
        sections = (
            self._sections if query or chosen <= 0 else [self._sections[chosen - 1]]
        )
        show_topic = query or chosen <= 0

        self.table.setRowCount(0)
        bold = QFont(self.table.font())
        bold.setBold(True)
        for section in sections:
            for sym, meaning, english, where in section.rows:
                if query and not any(
                    query in field.casefold()
                    for field in (sym, meaning, english, where)
                ):
                    continue
                if query and len(query) == 1 and query not in sym.casefold().split():
                    # Egybetűs keresés (pl. "D") a jelre szűr, ne minden "d"-t tartalmazó szóra
                    continue
                row = self.table.rowCount()
                self.table.insertRow(row)
                place = f"{section.title}: {where}" if show_topic else where
                for col, text in enumerate((sym, meaning, english, place)):
                    item = QTableWidgetItem(text)
                    if col == 0:
                        item.setFont(bold)
                    self.table.setItem(row, col, item)
        if not self._widths_set and self.table.rowCount():
            self._initial_widths()
        self.table.resizeRowsToContents()
        found = self.table.rowCount()
        self.count.setText(f"{found} találat" if query else f"{found} jel")

    def _initial_widths(self) -> None:
        """Első kitöltéskor: Jel és Angolul a tartalmához (felső korláttal), a Jelentés
        a maradék nagyobb része; utána a felhasználó húzása dönt."""
        self._widths_set = True
        self.table.resizeColumnsToContents()
        for col, limit in ((0, 190), (2, 180)):
            self.table.setColumnWidth(col, min(self.table.columnWidth(col) + 12, limit))
        rest = (
            self.table.viewport().width()
            - self.table.columnWidth(0)
            - self.table.columnWidth(2)
        )
        self.table.setColumnWidth(1, max(260, int(rest * 0.55)))


def show_legend(anchor: QWidget, section: str | None = None) -> LegendDialog:
    """Megnyitja (vagy előhozza) a jelmagyarázatot az anchor ablaka fölött.
    Ablakonként egy példány: modális ablakból (pl. commit-nézet) nyitva annak a gyereke,
    különben a modális ablak letiltaná."""
    window = anchor.window()
    dialog = window.findChild(
        LegendDialog, options=Qt.FindChildOption.FindDirectChildrenOnly
    )
    if dialog is None:
        dialog = LegendDialog(window)
    dialog.show_section(section)
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    return dialog
