# ui/hover.py
# -----------

"""
Súgó rámutatáskor (mint a VSCode-ban a Pylance): egy hívásra / névre mutatva
buborékban megjelenik, ami a definíciójánál le van írva.

    def _restore_view()
    A Nézet menü állapota a mentett beállításokból (jelzések nélkül).
    Teljes név: ui.main_window.MiniIDE._restore_view   ·   main_window.py, 518. sor

A keresést a jedi könyvtár végzi (Debian: python3-jedi; fejlesztéskor a .venv-ben).
Ha nincs docstring, a definíció fölötti (vagy a sor végi) # megjegyzés jelenik meg.
A jedi első lekérdezése lassú (betölti pl. a PySide6 típusleírásait), ezért minden
egy háttérszálon fut; az eredmény jelzésként (ready) érkezik vissza.
"""

from __future__ import annotations

import contextlib
import html
import itertools
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QObject, Signal

try:
    import jedi
except ImportError:  # a súgó ilyenkor egyszerűen nem jelenik meg
    jedi = None

MAX_DOC = 1500
# A teljes lista kell: a további gépelés ebből szűr (pl. PySide6. → QtWidgets ábécében hátul van)
MAX_COMPLETIONS = 3000


def available() -> bool:
    return jedi is not None


class HoverService(QObject):
    """Egyetlen háttérszál: a kérések sorban futnak, a régieket a hívó eldobja."""

    ready = Signal(int, str)  # kérés azonosítója, HTML ("" = nincs mit mutatni)
    # Kódkiegészítés: kérés azonosítója, [(név, fajta), …] – ui/completion.py
    completions_ready = Signal(int, list)

    def __init__(self) -> None:
        super().__init__()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="hover")
        self._ids = itertools.count(1)
        self._environments: dict[str, object] = {}
        if jedi is not None:
            self._pool.submit(self._warm_up)

    def request(self, code: str, path: Path, project_root: Path | None, python: Path | None,
                line: int, column: int) -> int:
        request_id = next(self._ids)
        self._pool.submit(self._run, request_id, code, path, project_root, python, line, column)
        return request_id

    def complete(self, code: str, path: Path, project_root: Path | None, python: Path | None,
                 line: int, column: int) -> int:
        """Kódkiegészítés a (line 1-től, column 0-tól) helyen; az eredmény: completions_ready."""
        request_id = next(self._ids)
        self._pool.submit(self._run_complete, request_id, code, path, project_root, python, line, column)
        return request_id

    # ------------------------------------------------------------ háttérszál

    def _run_complete(self, request_id, code, path, project_root, python, line, column) -> None:
        items: list[tuple[str, str]] = []
        try:
            project = jedi.Project(path=str(project_root)) if project_root else None
            script = jedi.Script(code=code, path=str(path), project=project,
                                 environment=self._environment(python))
            for completion in script.complete(line, column)[:MAX_COMPLETIONS]:
                items.append((completion.name, completion.type))
        except Exception:  # noqa: BLE001 – a jedi ritkán elhasal; ilyenkor nincs lista
            items = []
        self.completions_ready.emit(request_id, items)

    def _warm_up(self) -> None:
        with contextlib.suppress(Exception):  # a bemelegítés hibája nem érdekes
            jedi.Script("from PySide6 import QtCore, QtGui, QtWidgets\nQtCore.QObject").help(2, 8)

    def _environment(self, python: Path | None):
        if python is None:
            return None
        key = str(python)
        if key not in self._environments:
            try:
                self._environments[key] = jedi.create_environment(key, safe=False)
            except Exception:  # noqa: BLE001 – pl. törölt venv: a saját Python marad
                self._environments[key] = None
        return self._environments[key]

    def _run(self, request_id, code, path, project_root, python, line, column) -> None:
        try:
            text = self._describe(code, path, project_root, python, line, column)
        except Exception:  # noqa: BLE001 – a jedi ritkán, de elhasal; ilyenkor nincs buborék
            text = ""
        self.ready.emit(request_id, text)

    def _describe(self, code, path, project_root, python, line, column) -> str:
        project = jedi.Project(path=str(project_root)) if project_root else None
        script = jedi.Script(code=code, path=str(path), project=project,
                             environment=self._environment(python))
        names = script.help(line, column)
        if not names:
            return ""
        name = names[0]
        if name.type == "keyword":
            return ""
        # A definíció saját során (def open_settings…) fölösleges: a leírás ott áll alatta
        if name.module_path and Path(name.module_path) == Path(path) and name.line == line:
            return ""
        doc = name.docstring()
        signature, _, body = doc.partition("\n\n") if doc else ("", "", "")
        if not signature:
            signature = name.name
        if not body.strip():
            body = _comment_near(name)
        parts = [f"<pre style='margin:0'>{html.escape(_signature_line(name, signature))}</pre>"]
        if body.strip():
            short = body.strip()
            if len(short) > MAX_DOC:
                short = short[:MAX_DOC].rstrip() + " …"
            parts.append(f"<p style='margin-top:6px'>{html.escape(short).replace(chr(10), '<br>')}</p>")
        where = []
        if name.full_name:
            where.append(f"<b>Teljes név:</b> {html.escape(name.full_name)}")
        if name.module_path:
            place = html.escape(Path(name.module_path).name)
            if name.line and name.type != "module":
                place += f", {name.line}. sor"
            where.append(f"<b>Hely:</b> {place}")
        if where:
            parts.append(f"<p style='margin-top:6px'>{'<br>'.join(where)}</p>")
        return "".join(parts)


def _signature_line(name, signature: str) -> str:
    """def / class előtag, ahogy a VSCode is mutatja; változónál a definíció sora."""
    if name.type == "function":
        return f"def {signature}"
    if name.type == "class":
        return f"class {signature}"
    if name.type in ("statement", "param") and name.module_path and name.line:
        source = _source_lines(Path(name.module_path))
        if 0 < name.line <= len(source):
            # A sor végi megjegyzés lent, a leírásban jelenik meg – itt ne legyen kétszer
            return source[name.line - 1].split("  # ", 1)[0].strip()
    return signature


def _source_lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return []


def _comment_near(name) -> str:
    """Docstring híján: a definíció fölötti # megjegyzéssorok, vagy a sor végi # megjegyzés."""
    if not name.module_path or not name.line:
        return ""
    source = _source_lines(Path(name.module_path))
    index = name.line - 1
    if not 0 <= index < len(source):
        return ""
    # A dekorátorok (@…) fölé is felnézünk
    above, i = [], index - 1
    while i >= 0 and source[i].strip().startswith("@"):
        i -= 1
    while i >= 0 and source[i].strip().startswith("#"):
        above.insert(0, source[i].strip().lstrip("#").strip())
        i -= 1
    if above:
        return "\n".join(above)
    code_line = source[index]
    if "  # " in code_line:
        return code_line.split("  # ", 1)[1].strip()
    return ""
