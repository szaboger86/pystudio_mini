"""✨ AI-segédek – célzott, egy kattintásos feladatok (nem chat).

    ✨ Commit üzenet      Git panel: a kipipált változások diffjéből cím + felsorolás
    ✨ Mit jelent?        Problémák panel / szerkesztő: a Ruff- vagy Python-hiba magyarul,
                          a környező kód alapján (pl. „a raktar változóra gondoltál?”)
    ✨ Ellenőrzés         Git panel: a kipipált változások átnézése commit előtt – csak
                          rámutat (kattintható fájl:sor), kódot nem ír

Mind a gépen lévő Claude Code-ot hívja (`claude -p`), ugyanúgy, mint a kódmagyarázó
(ui/explain.py): a felhasználó saját előfizetéséből, eszközök NÉLKÜL – Claude csak a
neki átadott szöveget látja, nem olvas, nem ír fájlt, nem futtat parancsot.
Előtte rákérdez (Beállítások → Claude → AI-segédek → „Kérdezzen…”). A hiba-magyarázatokat
megjegyzi (ugyanarra a hibára ugyanabban a kódban nem kérdez újra).
"""

from __future__ import annotations

import hashlib
import html
import re
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QTimer, Signal
from PySide6.QtWidgets import QCheckBox, QMessageBox, QWidget

from ui import explain, git_ops, local_history

TIMEOUT_MS = 180_000
MAX_DIFF_CHARS = 40_000
MAX_NEW_FILE_LINES = 120
CONTEXT_LINES = 15

SYSTEM_PROMPT = (
    "Egy Python fejlesztőkörnyezetbe (PyStudio Mini) épített segéd vagy. Mindig magyarul "
    "válaszolj, tömören; a kódban szereplő neveket hagyd eredeti formában. Csak a kapott "
    "szöveg alapján dolgozz; ha valami nem derül ki belőle, mondd ki. Ne köszönj, ne "
    "foglald össze a feladatot, rögtön az eredménnyel kezdd."
)


# ------------------------------------------------------------------ futtatás


class ClaudeJob(QObject):
    """Egy `claude -p` hívás a háttérben. done(szöveg) vagy failed(üzenet, részletek)."""

    done = Signal(str)
    failed = Signal(str, str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._process: QProcess | None = None
        self.started_at = 0.0

    @property
    def running(self) -> bool:
        return self._process is not None

    def start(self, prompt: str, system_prompt: str = SYSTEM_PROMPT, effort: str = "low") -> bool:
        """effort: a gondolkodás mértéke – low (commit üzenet, hiba), medium (ellenőrzés)."""
        from ui import claude_account  # körkörös import elkerülése

        command = explain.claude_command()
        if command is None or not claude_account.ready():
            self.failed.emit(
                "Nincs bejelentkezve a Claude-fiókba – Beállítások → Claude → Fiók.",
                "A Claude Code telepítése és a bejelentkezés után működik.",
            )
            return False
        self.stop()
        process = QProcess(self)
        process.setProgram(command)
        process.setArguments(
            [
                "-p",
                "--tools",
                "",
                "--strict-mcp-config",
                "--no-session-persistence",
                "--output-format",
                "text",
                *explain.model_args(effort),
                "--append-system-prompt",
                system_prompt,
            ]
        )
        # Semleges munkamappa: a projekt CLAUDE.md-je ne kerüljön bele a kérdésbe
        workdir = local_history.data_dir() / "ai"
        workdir.mkdir(parents=True, exist_ok=True)
        process.setWorkingDirectory(str(workdir))
        process.finished.connect(
            lambda code, _status, p=process: self._finished(p, code)
        )
        process.errorOccurred.connect(lambda _e, p=process: self._error(p))
        self._process = process
        self.started_at = time.time()
        process.start()
        process.write(prompt.encode("utf-8"))
        process.closeWriteChannel()
        QTimer.singleShot(TIMEOUT_MS, lambda p=process: self._timeout(p))
        return True

    def stop(self) -> None:
        process, self._process = self._process, None
        if process is not None and process.state() != QProcess.ProcessState.NotRunning:
            process.kill()
            process.waitForFinished(300)

    def _finished(self, process: QProcess, code: int) -> None:
        if process is not self._process:
            return
        self._process = None
        out = bytes(process.readAllStandardOutput()).decode("utf-8", "replace").strip()
        err = bytes(process.readAllStandardError()).decode("utf-8", "replace").strip()
        if code != 0 or not out:
            self.failed.emit(
                "A Claude Code nem adott választ. Gyakori ok: nincs bejelentkezve (futtasd "
                "egyszer a terminálban: claude), vagy elfogyott / nincs aktív előfizetés.",
                err or out,
            )
            return
        self.done.emit(out)

    def _error(self, process: QProcess) -> None:
        if (
            process is self._process
            and process.state() == QProcess.ProcessState.NotRunning
        ):
            self._process = None
            self.failed.emit("A Claude Code nem indult el.", process.errorString())

    def _timeout(self, process: QProcess) -> None:
        if process is self._process:
            self.stop()
            self.failed.emit(
                "A Claude Code 3 percen belül nem válaszolt – megszakítva.", ""
            )


def confirm(parent: QWidget, what: str, detail: str = "") -> bool:
    """Rákérdezés Claude hívása előtt (a keretből fogy); kikapcsolható. Bejelentkezés
    nélkül előbb a bejelentkezést ajánlja fel."""
    from ui import claude_account  # körkörös import elkerülése

    if not claude_account.ensure_ready(parent, f"✨ {what}"):
        return False
    if not explain.confirm_claude():
        return True
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle(f"✨ {what}")
    box.setText(f"<b>✨ {html.escape(what)}</b> – Claude-ot kérdezzem?")
    box.setInformativeText(
        (detail + "\n\n" if detail else "")
        + "A Claude-előfizetésed keretéből megy (egy rövid kérdésnyi). Claude csak a neki "
        "átadott szöveget látja, fájlt nem olvas és nem ír."
    )
    never = QCheckBox("Ne kérdezd többet (Beállítások → Claude → AI-segédek)")
    box.setCheckBox(never)
    box.setStandardButtons(
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel
    )
    box.button(QMessageBox.StandardButton.Yes).setText("Kérdezd Claude-ot")
    box.button(QMessageBox.StandardButton.Cancel).setText("Mégse")
    answer = box.exec()
    if answer == QMessageBox.StandardButton.Yes and never.isChecked():
        explain.set_value("explain/confirm", False)
    return answer == QMessageBox.StandardButton.Yes


# ------------------------------------------------------------------ gyorsítótár


def cache_file(kind: str, prompt: str) -> Path:
    key = hashlib.sha1(prompt.encode("utf-8")).hexdigest()
    return local_history.data_dir() / "ai" / kind / f"{key}.md"


def cached(kind: str, prompt: str) -> str | None:
    path = cache_file(kind, prompt)
    try:
        return path.read_text(encoding="utf-8") if path.is_file() else None
    except OSError:
        return None


def remember(kind: str, prompt: str, answer: str) -> None:
    path = cache_file(kind, prompt)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(answer, encoding="utf-8")
    except OSError:
        pass


# ------------------------------------------------------------------ adatgyűjtés


def checked_diff(root: Path, paths: list[str]) -> tuple[str, bool]:
    """A kipipált fájlok változásai egy szövegben (új fájlnál az eleje). (diff, levágva-e)"""
    parts = []
    for path in paths:
        ok, out = git_ops.run_git(root, "diff", "HEAD", "--", path)
        if ok and out:
            parts.append(out)
            continue
        full = root / path
        if full.is_file():
            try:
                lines = full.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            shown = lines[:MAX_NEW_FILE_LINES]
            more = (
                f"\n… (még {len(lines) - len(shown)} sor)"
                if len(lines) > len(shown)
                else ""
            )
            parts.append(
                f"Új fájl: {path} ({len(lines)} sor)\n"
                + "\n".join("+" + s for s in shown)
                + more
            )
        else:
            parts.append(f"Törölt fájl: {path}")
    text = "\n\n".join(parts)
    if len(text) > MAX_DIFF_CHARS:
        return text[:MAX_DIFF_CHARS] + "\n… (a diff többi része kimaradt)", True
    return text, False


def recent_subjects(root: Path, count: int = 10) -> list[str]:
    ok, out = git_ops.run_git(root, "log", f"-n{count}", "--format=%s")
    return out.splitlines() if ok and out else []


def ruff_rule_text(code: str) -> str:
    """A Ruff saját (angol) szabályleírása – helyben, ingyen: `ruff rule F821`."""
    from ui.linter import ruff_command

    command = ruff_command()
    if not command or not re.fullmatch(r"[A-Z]+[0-9]+", code or ""):
        return ""
    try:
        result = subprocess.run(
            [*command, "rule", code], capture_output=True, timeout=5, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return (
        result.stdout.decode("utf-8", "replace")[:3000]
        if result.returncode == 0
        else ""
    )


def numbered_context(text: str, row: int, around: int = CONTEXT_LINES) -> str:
    lines = text.splitlines()
    start, end = max(1, row - around), min(len(lines), row + around)
    return "\n".join(
        f"{'>>' if n == row else '  '}{n:>5}  {lines[n - 1]}"
        for n in range(start, end + 1)
    )


# ------------------------------------------------------------------ promptok


def commit_prompt(diff: str, subjects: list[str], truncated: bool) -> str:
    examples = "\n".join(f"- {s}" for s in subjects) or "- (még nincs korábbi commit)"
    note = (
        "\nA diff hosszú volt, csak az eleje szerepel; ezt vedd figyelembe."
        if truncated
        else ""
    )
    return (
        "Írj git commit üzenetet az alábbi változásokhoz.\n\n"
        "Formátum PONTOSAN így, más szöveg nélkül:\n"
        "1. sor: a cím, legfeljebb 72 karakter, a korábbi commitok stílusában, a típussal kezdve: "
        "„típus: cím” – a típus feat (új funkció), fix (hibajavítás), docs (csak szöveg/súgó/tooltip), "
        "refactor (átszervezés, működés nélkül) vagy chore (build, csomagolás, takarítás) lehet\n"
        "2. sor: üres\n"
        "utána 1–6 rövid felsoroláspont („- ”-tel), hogy mi változott és miért.\n"
        "Ne használj Markdown-kiemelést, idézőjelet a cím körül, és ne írj „Co-Authored-By” sort."
        f"{note}\n\n## A korábbi commitok címei (stílusminta)\n{examples}\n\n## A változások (diff)\n{diff}"
    )


def split_commit_message(answer: str) -> tuple[str, str]:
    """Claude válasza → (cím, leírás). A kódblokk-kerítéseket és a „Cím:” előtagot levágja."""
    text = answer.strip().strip("`").strip()
    lines = [line.rstrip() for line in text.splitlines()]
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        return "", ""
    title = re.sub(
        r"^(cím|title)\s*:\s*", "", lines[0].strip(), flags=re.IGNORECASE
    ).strip("\"'„”")
    body = "\n".join(lines[1:]).strip()
    return title[:120], body


def error_prompt(diag: dict, file_label: str, file_text: str, rule_text: str) -> str:
    row = diag["location"]["row"]
    code = diag.get("code") or ""
    source = "Ruff" if diag.get("source", "ruff") == "ruff" else "Python"
    imports = "\n".join(
        line for line in file_text.splitlines() if line.startswith(("import ", "from "))
    )
    parts = [
        (
            "Magyarázd el egy kezdő programozónak ezt a hibát, a konkrét kód alapján:\n"
            "1. **Mit jelent** – egy-két mondatban, szakzsargon nélkül.\n"
            "2. **Itt mi okozza** – a kód alapján (pl. elírt név, hiányzó import, és ha a "
            "környezetben van hasonló nevű változó / függvény, mondd meg, melyikre gondolhatott).\n"
            "3. **Javítás** – mit érdemes tenni; ha kell, egy rövid kódsor.\n"
            "Legyél rövid. A >> jel a hibás sort mutatja."
        ),
        (
            f"\n## A hiba ({source})\n{code + ': ' if code else ''}{diag['message']}\n"
            f"Hely: {file_label}, {row}. sor, {diag['location']['column']}. oszlop"
        ),
    ]
    if rule_text:
        parts.append(f"\n## A szabály hivatalos (angol) leírása\n{rule_text}")
    if imports:
        parts.append(f"\n## A fájl importjai\n```python\n{imports}\n```")
    parts.append(f"\n## A környező kód\n```\n{numbered_context(file_text, row)}\n```")
    return "\n".join(parts)


def review_prompt(diff: str, truncated: bool) -> str:
    note = "\nA diff hosszú volt, csak az eleje szerepel." if truncated else ""
    return (
        "Nézd át ezeket a változásokat commit előtt, és CSAK mutass rá a lehetséges "
        "problémákra – kódot ne írj át.\n\n"
        "Formátum:\n"
        "- az első sor: „N potenciális probléma:” (vagy „Nem találtam problémát.”)\n"
        "- utána pontonként: **rövid megnevezés** – `fájl:sor` – egy mondat, miért gond.\n"
        "Figyelj például: nem használt import / változó, ittmaradt print / debug, ismétlődő "
        "kód, túl hosszú függvény, elírás, kezeletlen szélső eset, félrevezető név, hiányzó "
        "fordítás vagy magyar szöveg hibája. Stílusapróságot (amit a Ruff úgyis jelez) ne "
        f"sorolj. A sorszám a változás utáni fájl sora legyen (a diff @@ fejlécéből).{note}\n\n"
        f"## A változások (diff)\n{diff}"
    )


def file_review_prompt(rel_path: str, text: str) -> str:
    """Egy (nem változott) fájl átnézése – sorszámozva, így a fájl:sor hivatkozás pontos."""
    numbered = "\n".join(f"{n:>5}  {line}" for n, line in enumerate(text.splitlines(), start=1))
    if len(numbered) > MAX_DIFF_CHARS:
        numbered = numbered[:MAX_DIFF_CHARS] + "\n… (a fájl többi része kimaradt)"
    return (
        f"Nézd át a(z) `{rel_path}` fájlt, és CSAK mutass rá a lehetséges problémákra – kódot ne írj át.\n\n"
        "Formátum:\n"
        "- az első sor: „N potenciális probléma:” (vagy „Nem találtam problémát.”)\n"
        f"- utána pontonként: **rövid megnevezés** – `{rel_path}:sor` – egy mondat, miért gond.\n"
        "Figyelj például: nem használt import / változó, ittmaradt print / debug, ismétlődő "
        "kód, túl hosszú függvény, elírás, kezeletlen szélső eset, félrevezető név. "
        "Stílusapróságot (amit a Ruff úgyis jelez) ne sorolj. A sorszámok a bal oldali számok.\n\n"
        f"## A fájl (sorszámozva)\n{numbered}"
    )


def change_size(diff: str) -> tuple[int, int]:
    """(hozzáadott, törölt) sorok száma egy diffben – a rákérdezéshez."""
    added = sum(1 for line in diff.splitlines() if line.startswith("+") and not line.startswith("+++"))
    removed = sum(1 for line in diff.splitlines() if line.startswith("-") and not line.startswith("---"))
    return added, removed


# ------------------------------------------------------------------ megjelenítés

LOCATION_RE = re.compile(
    r"`?([\w./-]+\.(?:py|md|qss|sh|txt|toml|json|html|css|js)):(\d+)`?"
)


def link_locations(rendered_html: str) -> str:
    """A válaszban szereplő `fájl:sor` hivatkozások kattinthatók lesznek (goto:fájl:sor)."""
    return LOCATION_RE.sub(
        lambda m: (
            f'<a href="goto:{m.group(1)}:{m.group(2)}">{m.group(1)}:{m.group(2)}</a>'
        ),
        rendered_html,
    )


def render(answer: str) -> str:
    return link_locations(explain.render_markdown(answer))


Callback = Callable[[str], None]
