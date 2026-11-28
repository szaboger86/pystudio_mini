"""Ágválasztó a státuszsor git-menüjében, két oszlopban.

    ┌─ Helyi ágak ───────┬─ GitHub (origin)            ⇣ ─┐
    │ ● dev              │   origin/dev        ✔ egyezik  │
    │   main             │   origin/main     ↑1 csak itt  │
    │   kiserlet         │   —                nincs fent  │
    │   —                │ + origin/javitas   létrehozás  │
    └────────────────────┴────────────────────────────────┘

Bal oldal: a helyi ágak – ezek között lehet váltani (mindig helyi ágon dolgozol).
Jobb oldal: a távoli ágak a legutóbbi letöltés (fetch) szerint – csak támpont,
összehasonlításként. Ahol az ágnak van helyi párja, a sor nem jelölhető ki és nem
kattintható. Kattintani csak a CSAK fent lévő ágra lehet: ilyenkor létrejön a helyi
párja (git switch -c <ág> --track <remote>/<ág>) és átvált rá.
A fejléc ⇣ gombja letölti a GitHub állapotát (git fetch) – a helyi ágakhoz nem nyúl.
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QWidget,
)

from ui.theme import PALETTE

# A jobb oszlop halvány sávja: mindkét színmódban látszik, de nem "letiltott" kinézetű
REMOTE_BAND = "rgba(127, 127, 127, 0.10)"
MUTED = "rgba(127, 127, 127, 0.95)"


def state_text(state: tuple[int, int] | None) -> str:
    """(↑ csak helyben, ↓ csak fent) → rövid felirat."""
    if state is None:
        return ""
    ahead, behind = state
    if ahead == 0 and behind == 0:
        return "✔ egyezik"
    parts = []
    if ahead:
        parts.append(f"↑{ahead} csak itt")
    if behind:
        parts.append(f"↓{behind} csak fent")
    return "  ".join(parts)


def row_order(local: list[str], remote_only: list[str]) -> list[str]:
    """Sorrend: a helyi ágak (a legutóbb használt elöl), utánuk a csak fent lévők ABC-ben."""
    return list(local) + sorted(remote_only)


class BranchGrid(QWidget):
    """A git-menü ág-része. Nem végez git-műveletet, csak jelez a főablaknak."""

    switch_requested = Signal(str)  # helyi ágra váltás
    track_requested = Signal(str)  # csak fent lévő ág: helyi pár létrehozása + váltás
    fetch_requested = Signal()  # ⇣ Letöltés a GitHubról
    compare_requested = Signal(str)  # ⓘ: a helyi ág és a távoli pár eltérő commitjai

    def __init__(
        self,
        local: list[str],
        current: str | None,
        remote: str | None = None,
        remote_list: list[str] | None = None,
        states: dict[str, tuple[int, int] | None] | None = None,
        remote_actions: bool = True,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setObjectName("branchGrid")
        self.setStyleSheet(
            f"""
            QLabel#branchHeader {{
                font-weight: bold; color: {PALETTE["menu-header"]}; padding: 8px 12px 4px 12px;
            }}
            QLabel#remoteCell, QWidget#remoteHeader, QWidget#remoteRow {{
                background: {REMOTE_BAND};
            }}
            QLabel#remoteCell, QLabel#remoteName, QLabel#localCell, QLabel#currentCell {{ padding: 5px 12px; }}
            QLabel#remoteState {{ padding: 5px 12px 5px 16px; }}
            QLabel#muted {{ padding: 5px 12px; color: {MUTED}; }}
            QLabel#currentCell {{ font-weight: bold; }}
            QLabel#remoteCell, QLabel#remoteName, QLabel#remoteState, QLabel#localCell,
            QLabel#currentCell {{
                color: {PALETTE["window-text"]};
            }}
            QPushButton#branchRow, QPushButton#remoteCreate {{
                text-align: left; padding: 5px 12px; border: none; border-radius: 3px;
                background: transparent; min-width: 0px;
                color: {PALETTE["window-text"]};
            }}
            QPushButton#remoteCreate {{ background: {REMOTE_BAND}; border-radius: 0px; }}
            QPushButton#branchRow:hover, QPushButton#remoteCreate:hover,
            QPushButton#branchRow:focus, QPushButton#remoteCreate:focus {{
                background: palette(highlight); color: palette(highlighted-text);
            }}
            QToolButton#fetchButton {{ border: none; padding: 2px 8px; font-weight: bold; }}
            QToolButton#fetchButton:hover {{
                background: palette(highlight); color: palette(highlighted-text); border-radius: 3px;
            }}
            QToolButton#infoButton {{
                border: none; padding: 0px 6px; margin-right: 6px; color: {PALETTE["menu-header"]};
                font-weight: bold;
            }}
            QToolButton#infoButton:hover {{
                background: palette(highlight); color: palette(highlighted-text); border-radius: 3px;
            }}
            """
        )

        remote_list = remote_list or []
        states = states or {}
        show_remote = remote is not None
        local_set = set(local)
        remote_set = set(remote_list)
        remote_only = [b for b in remote_list if b not in local_set]

        grid = QGridLayout(self)
        grid.setContentsMargins(4, 0, 4, 0)
        grid.setHorizontalSpacing(0)
        grid.setVerticalSpacing(0)

        # --- fejléc
        grid.addWidget(self._label("Helyi ágak", "branchHeader"), 0, 0)
        if show_remote:
            header = QWidget()
            header.setObjectName("remoteHeader")
            header.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            box = QHBoxLayout(header)
            box.setContentsMargins(0, 0, 4, 0)
            box.addWidget(self._label(f"GitHub ({remote})", "branchHeader"))
            box.addStretch(1)
            fetch = QToolButton()
            fetch.setObjectName("fetchButton")
            fetch.setText("⇣ Letöltés")
            fetch.setToolTip(
                "git fetch – megnézi, mi van a GitHubon; a helyi ágakhoz nem nyúl"
            )
            fetch.setCursor(Qt.CursorShape.PointingHandCursor)
            fetch.setEnabled(remote_actions)
            fetch.clicked.connect(self.fetch_requested.emit)
            box.addWidget(fetch)
            grid.addWidget(header, 0, 1)

        # --- sorok
        row = 1
        if not local and not remote_only:
            grid.addWidget(self._label("még nincs commit", "muted"), row, 0)
            if show_remote:
                grid.addWidget(self._label("", "remoteCell"), row, 1)
            row += 1

        for name in row_order(local, remote_only):
            grid.addWidget(self._local_cell(name, name in local_set, current), row, 0)
            if show_remote:
                grid.addWidget(
                    self._remote_cell(
                        name,
                        remote,
                        name in local_set,
                        name in remote_set,
                        states.get(name),
                        remote_actions,
                    ),
                    row,
                    1,
                )
            row += 1

        if show_remote and not remote_list:
            grid.addWidget(self._label("", "localCell"), row, 0)
            grid.addWidget(
                self._label("még nincs letöltve – ⇣ Letöltés", "remoteCell"), row, 1
            )
            row += 1

        grid.setColumnStretch(0, 0)
        grid.setColumnStretch(1, 1)

    # ------------------------------------------------------------ cellák

    @staticmethod
    def _label(text: str, name: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName(name)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        return label

    def _local_cell(self, name: str, exists: bool, current: str | None) -> QWidget:
        if not exists:
            label = self._label("—", "muted")
            label.setToolTip(
                "Ez az ág helyben nincs meg – a jobb oldali sorral hozható létre"
            )
            return label
        if name == current:
            label = self._label(f"● {name}", "currentCell")
            label.setToolTip("Ez az aktuális ág")
            return label
        button = QPushButton(f"   {name}")
        button.setObjectName("branchRow")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setToolTip(f"Váltás erre: {name}")
        button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        button.clicked.connect(lambda _c=False, b=name: self.switch_requested.emit(b))
        return button

    def _remote_cell(
        self,
        name: str,
        remote: str,
        has_local: bool,
        on_remote: bool,
        state: tuple[int, int] | None,
        remote_actions: bool,
    ) -> QWidget:
        if not on_remote:
            label = self._label("—", "remoteName")
            label.setToolTip(
                f"A(z) {name} ág még nincs fent a GitHubon (Git panel → Feltöltés)"
            )
            return self._remote_row(label, "nincs fent")

        if has_local:
            # Csak információ: nincs kijelölés, nincs kattintás
            label = self._label(f"{remote}/{name}", "remoteName")
            label.setToolTip(
                f"{remote}/{name}: a GitHub állapota a legutóbbi letöltéskor – csak támpont.\n"
                "↑ = itt van, még nincs feltöltve · ↓ = a GitHubon van, itt még nincs\n"
                "Frissítés / feltöltés: Git panel"
            )
            differs = state is not None and state != (0, 0)
            return self._remote_row(label, state_text(state), name if differs else None)

        # Csak fent van: ez az egyetlen kattintható sor a jobb oldalon
        if not remote_actions:
            label = self._label(f"{remote}/{name}", "remoteName")
            label.setToolTip("Csak megtekintés mód (Beállítások → Git)")
            return self._remote_row(label, "helyben nincs")
        button = QPushButton(f"+ {remote}/{name}    helyi ág létrehozása")
        button.setObjectName("remoteCreate")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setToolTip(
            f"Helyi {name} ág létrehozása a(z) {remote}/{name} alapján, és váltás rá\n"
            f"(git switch -c {name} --track {remote}/{name})"
        )
        button.clicked.connect(lambda _c=False, b=name: self.track_requested.emit(b))
        return button

    def _remote_row(
        self, name_label: QLabel, state: str, compare: str | None = None
    ) -> QWidget:
        """Távoli sor: név balra, állapot jobbra – egy összefüggő, halvány sávban."""
        row = QWidget()
        row.setObjectName("remoteRow")
        row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        row.setToolTip(name_label.toolTip())
        box = QHBoxLayout(row)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        box.addWidget(name_label)
        box.addStretch(1)
        box.addWidget(self._label(state, "remoteState"))
        if compare is not None:
            # Eltérésnél ⓘ: a sor maga továbbra sem kattintható, csak ez a gomb
            info = QToolButton()
            info.setObjectName("infoButton")
            info.setText("ⓘ")
            info.setCursor(Qt.CursorShape.PointingHandCursor)
            info.setToolTip("Az eltérő commitok egyenként, összehasonlítással")
            info.clicked.connect(
                lambda _c=False, b=compare: self.compare_requested.emit(b)
            )
            box.addWidget(info)
        return row
