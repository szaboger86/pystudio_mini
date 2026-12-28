"""Claude Code panel – korábbi beszélgetések projektenként.

A ＋ (új beszélgetés) nem dobja el az előzőt: a panel ide menti, és a panel tetején a
beszélgetés címére (▾) kattintva vissza lehet térni rá. Visszatéréskor a korábbi üzenetek
újra látszanak, és a beszélgetés ugyanabban a Claude Code munkamenetben folytatódik
(claude --resume <azonosító>).

Tárolás: <adatmappa>/claude_chats/<projekt-kulcs>.json – egy lista, a legutóbbi elöl:
  {"id": munkamenet-azonosító, "title": első kérdés, "updated": epoch, "entries": [...]}
A megőrzött beszélgetések száma: Beállítások → Claude → Claude Code panel (alap: 10).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from ui import local_history

DEFAULT_MAX = 10
MAX_LIMIT = 100
TITLE_LENGTH = 60
RESULT_LIMIT = 4000  # egy eszköz-eredményből ennyi karaktert őrzünk meg


def max_count() -> int:
    try:
        value = int(local_history._settings().value("claude_panel/history_max", DEFAULT_MAX))
    except (TypeError, ValueError):
        return DEFAULT_MAX
    return min(max(value, 1), MAX_LIMIT)


def set_max_count(value: int) -> None:
    local_history.set_value("claude_panel/history_max", int(value))


def _file(root: Path) -> Path:
    return local_history.data_dir() / "claude_chats" / f"{local_history._key(root)}.json"


def load(root: Path) -> list[dict]:
    """A projekt beszélgetései, a legutóbbi elöl."""
    try:
        data = json.loads(_file(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [r for r in data if isinstance(r, dict) and r.get("id") and isinstance(r.get("entries"), list)]


def _write(root: Path, records: list[dict]) -> None:
    path = _file(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def title_of(entries: list[dict]) -> str:
    first = next((e.get("text", "") for e in entries if e.get("kind") == "user"), "")
    line = " ".join(first.split())
    if not line:
        return "(üres beszélgetés)"
    return line if len(line) <= TITLE_LENGTH else line[: TITLE_LENGTH - 1] + "…"


def _clean(entries: list[dict]) -> list[dict]:
    """Mentésre szánt másolat: a félbemaradt állapotjelzők és a túl hosszú eredmények nélkül."""
    out = []
    for entry in entries:
        entry = {k: v for k, v in entry.items() if k != "streamed"}
        if entry.get("kind") == "tool":
            if entry.get("state") == "running":
                entry["state"] = "stopped"
            result = str(entry.get("result", ""))
            if len(result) > RESULT_LIMIT:
                entry["result"] = result[:RESULT_LIMIT] + "\n…"
        out.append(entry)
    return out


def save(root: Path, session_id: str, entries: list[dict]) -> None:
    """Elmenti (vagy frissíti) a beszélgetést, és a legrégebbieket elhagyja a beállított számon túl."""
    records = [r for r in load(root) if r["id"] != session_id]
    records.insert(0, {
        "id": session_id,
        "title": title_of(entries),
        "updated": time.time(),
        "entries": _clean(entries),
    })
    try:
        _write(root, records[: max_count()])
    except OSError:
        pass


def remove(root: Path, session_id: str) -> None:
    records = load(root)
    kept = [r for r in records if r["id"] != session_id]
    if len(kept) != len(records):
        try:
            _write(root, kept)
        except OSError:
            pass
