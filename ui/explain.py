# ui/explain.py
# -------------

"""
Részletes kódmagyarázat Claude-dal (a gépen lévő Claude Code parancson keresztül).

    def _fill_tree(self, select=None) -> None:   ⓘ   ← kattintás: jobb oldalt a Magyarázat panel

- A `claude -p` (Claude Code, nem interaktív mód) a felhasználó saját bejelentkezésével
  fut: előfizetésnél a keretéből, plusz költség nélkül. Ha nincs `claude` parancs,
  vagy nincs bejelentkezve / előfizetése, a panel ezt megírja – minden más működik.
- Biztonság: `--tools ""` – Claude semmilyen eszközt nem kap (nem olvas, nem ír fájlt,
  nem futtat parancsot), csak a neki átadott szöveget látja, és szöveget ad vissza.
- Mit kap: a függvény / osztály kódját, a fájl import-sorait és (beállítható) a
  projekt readme.md-jét – abból érti, mire való a program.
- A válasz megmarad. Alapból a PROJEKTBEN (.pystudio/explain/<fájl>/<név>.md) – így
  gittel a többi gépre is átkerül, és olvasható Markdownként a GitHubon is. Ha a kód
  azóta változott, a régi magyarázat „⚠ elavult” jelzéssel látszik (Újra = friss).
  Beállítások → Claude → Kódmagyarázat → Hova mentse: „csak ezen a gépen” módban a régi helyen,
  a ~/.local/share/PyStudioMini/explain/ mappában (projekten kívüli fájloknál is ott).
"""

from __future__ import annotations

import ast
import hashlib
import html
import re
import shutil
import time
from pathlib import Path

from PySide6.QtCore import QProcess, QSettings, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app_version import APP_ID
from ui import local_history

try:
    import markdown
except ImportError:
    markdown = None

DETAIL_LEVELS = {
    "detailed": ("Részletes (alapértelmezett)", "Mit csinál, hogyan, miért így – a nem nyilvánvaló részekkel."),
    "short": ("Rövid", "3–5 mondat: mit csinál és mire kell figyelni."),
}
SOURCES = {
    "readme_then_claude": ("Először a readme.md, ha ott nincs leírás, akkor Claude (alapértelmezett)",
                           ("ⓘ (kék): helyi leírás a readme-ből – nem fogy token. Ⓒ (narancs): a readme-ben "
                           "nincs róla szó, Claude magyarázza – előtte megkérdezi.")),
    "readme": ("Csak a readme.md – Claude nélkül",
               "Soha nem fogy token. Jel csak ott van, ahol a readme leírja a függvényt / osztályt."),
    "claude": ("Mindig Claude",
               "Minden def / class sornál Ⓒ: Claude magyarázza (a readme-t is megkapja)."),
}
DEFAULT_SOURCE = "readme_then_claude"
MAX_README = 8000
MAX_README_ANSWER = 4000
MAX_CODE_LINES = 400
TIMEOUT_MS = 180_000

SYSTEM_PROMPT = (
    "Egy Python fejlesztőkörnyezetbe (PyStudio Mini) épített kódmagyarázó vagy. A felhasználó "
    "a saját projektjén dolgozik, és egy függvényt vagy osztályt szeretne megérteni. Mindig "
    "magyarul válaszolj; a kódban szereplő neveket, függvényeket hagyd eredeti formában. "
    "Markdown formátumot használj, rövid szakaszokkal. Ne másold vissza hosszan a kódot. "
    "Csak a kapott szöveg alapján dolgozz; ha valami a kontextusból nem derül ki, mondd ki."
)

DETAIL_PROMPTS = {
    "detailed": (
        "Magyarázd el ezt a kódrészletet ebben a szerkezetben:\n"
        "1. **Röviden** – mit csinál (1–2 mondat).\n"
        "2. **Hogyan működik** – lépésenként, a lényeges sorokra hivatkozva.\n"
        "3. **Miért így** – a nem nyilvánvaló részek (pl. Qt-sajátosságok, jelzések, "
        "szélső esetek), és mire kell figyelni, ha módosítják.\n"
        "4. **Kapcsolódás** – mit használ és mire hat a programban, ha a kontextusból kiderül."
    ),
    "short": "Magyarázd el 3–5 mondatban: mit csinál ez a kódrészlet, és mire kell figyelni benne.",
}


# ------------------------------------------------------------------ beállítások

def _settings() -> QSettings:
    return QSettings(APP_ID, APP_ID)


def enabled() -> bool:
    return bool(_settings().value("explain/enabled", True, type=bool))


def use_readme() -> bool:
    return bool(_settings().value("explain/readme", True, type=bool))


def source() -> str:
    value = str(_settings().value("explain/source", DEFAULT_SOURCE))
    return value if value in SOURCES else DEFAULT_SOURCE


def confirm_claude() -> bool:
    """Kérdezzen-e, mielőtt Claude-ot hívná (a keretből fogy)."""
    return bool(_settings().value("explain/confirm", True, type=bool))


def detail() -> str:
    value = str(_settings().value("explain/detail", "detailed"))
    return value if value in DETAIL_LEVELS else "detailed"


def set_value(key: str, value) -> None:
    _settings().setValue(key, value)


STORE_MODES = {
    "project": ("A projektben – .pystudio/explain/ (alapértelmezett)",
                ("A magyarázatok a projekt mappájába kerülnek, fájlonként és függvényenként egy-egy "
                 ".md fájlba. Commitolva a GitHubon keresztül a többi gépen is megvannak (ott nem "
                 "fogy rájuk újra a keret), és a GitHubon is olvashatók.")),
    "local": ("Csak ezen a gépen",
              "~/.local/share/PyStudioMini/explain/ – nem kerül a projektbe / gitbe."),
}
PROJECT_DIR = Path(".pystudio") / "explain"


# Modell: modell nélkül a Claude Code az alapértelmezett (legerősebb, hosszan gondolkodó)
# modellt használja – egy nagy diffre ez percekig tart. A Sonnet ugyanerre ~7 mp.
MODELS = {
    "sonnet": ("Sonnet – gyors és alapos (alapértelmezett)", "Pár másodperc, a legtöbb feladatra bőven elég."),
    "haiku": ("Haiku – a leggyorsabb", "Egyszerű kérdésekre (commit üzenet, hibaüzenet) is jó; néha felületesebb."),
    "opus": ("Opus – a legalaposabb, de lassú", "Bonyolult kódnál; egy nagy diffre akár percekig is gondolkodhat."),
}
DEFAULT_MODEL = "sonnet"


def model() -> str:
    value = str(_settings().value("explain/model", DEFAULT_MODEL))
    return value if value in MODELS else DEFAULT_MODEL


def model_args(effort: str = "low") -> list[str]:
    """A claude -p modell- és gondolkodási kapcsolói (effort: low / medium / high)."""
    return ["--model", model(), "--effort", effort]


def store_mode() -> str:
    value = str(_settings().value("explain/store", "project"))
    return value if value in STORE_MODES else "project"


def claude_command() -> str | None:
    """A Claude Code parancs (PATH, vagy a hivatalos telepítő helye: ~/.local/bin/claude)."""
    found = shutil.which("claude")
    if found:
        return found
    local = Path.home() / ".local" / "bin" / "claude"
    return str(local) if local.is_file() else None


def active() -> bool:
    """Látszódjanak-e a jelek (ⓘ / Ⓒ) – a jel fajtáját a mark_kind() dönti el."""
    return enabled()


def mark_kind(project_root: Path | None, name: str) -> str | None:
    """Melyik jel kerüljön a def / class sor végére:
    "readme" (ⓘ – helyi leírás, nem fogy token), "claude" (Ⓒ – Claude, a keretből), vagy None."""
    mode = source()
    if mode != "claude" and readme_has(project_root, name):
        return "readme"
    if mode == "readme" or claude_command() is None:
        return None
    from ui import claude_account  # körkörös import elkerülése

    if not claude_account.ready():
        return None  # bejelentkezés nélkül csak a readme-s (ⓘ) jel
    return "claude"


# ------------------------------------------------------- leírás a readme-ből

_readme_cache: dict[str, tuple[float, str, dict[str, bool]]] = {}


def _readme_path(project_root: Path | None) -> Path | None:
    if project_root is None:
        return None
    for name in ("readme.md", "README.md", "Readme.md", "README.txt", "README"):
        path = project_root / name
        if path.is_file():
            return path
    return None


def _readme_text(project_root: Path | None) -> tuple[str, dict[str, bool]]:
    """A readme szövege (gyorsítótárazva, a módosítási idő alapján) + név → van-e leírás."""
    path = _readme_path(project_root)
    if path is None:
        return "", {}
    key = str(path)
    mtime = path.stat().st_mtime
    cached = _readme_cache.get(key)
    if cached is None or cached[0] != mtime:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        cached = (mtime, text, {})
        _readme_cache[key] = cached
    return cached[1], cached[2]


def _mentions(line: str, name: str, heading: bool) -> bool:
    """A név kódként (`_restore_view`, `MiniIDE._restore_view()`) vagy címsorban szerepel-e."""
    word = rf"(?<![\w]){re.escape(name)}(?!\w)"
    if heading:
        # Fájlnév (pl. „## ui/explain.py”) nem számít: a név után nem jöhet .kiterjesztés
        return re.search(rf"(?<![\w/]){re.escape(name)}(?!\w|\.\w)", line) is not None
    return any(re.search(word, span) for span in re.findall(r"`([^`]+)`", line))


def readme_has(project_root: Path | None, name: str) -> bool:
    text, memo = _readme_text(project_root)
    if not text:
        return False
    if name not in memo:
        memo[name] = any(_mentions(line, name, line.lstrip().startswith("#")) for line in text.splitlines())
    return memo[name]


def readme_section(project_root: Path | None, name: str) -> str:
    """A readme azon része, amelyik a nevet leírja: a címsoros szakasz egészben,
    különben azok a bekezdések (a szakaszcímmel), amelyekben kódként szerepel."""
    text, _memo = _readme_text(project_root)
    if not text:
        return ""
    lines = text.splitlines()
    # 1) Címsor a névvel → a teljes szakasz a következő, nem mélyebb címsorig.
    #    Elsőbbsége van a pontosan a névvel kezdődő címsornak (### _restore_view,
    #    ### `MiniIDE._restore_view`), utána jöhet az, amelyikben csak szerepel.
    def exact(stripped: str) -> bool:
        title = stripped.lstrip("#").strip().strip("`")
        return re.match(rf"(?:\w+\.)?{re.escape(name)}(?!\w)", title) is not None

    headings = [i for i, line in enumerate(lines)
                if line.lstrip().startswith("#") and _mentions(line.lstrip(), name, heading=True)]
    headings.sort(key=lambda i: not exact(lines[i].lstrip()))
    for i in headings[:1]:
        stripped = lines[i].lstrip()
        level = len(stripped) - len(stripped.lstrip("#"))
        end = i + 1
        while end < len(lines):
            nxt = lines[end].lstrip()
            if nxt.startswith("#") and len(nxt) - len(nxt.lstrip("#")) <= level:
                break
            end += 1
        return "\n".join(lines[i:end]).strip()[:MAX_README_ANSWER]
    # 2) Bekezdések, amelyekben kódként szerepel
    parts, heading, block = [], "", []

    def flush():
        if block and any(_mentions(b, name, heading=False) for b in block):
            parts.append((heading, "\n".join(block)))

    for line in lines + [""]:
        if line.lstrip().startswith("#"):
            flush()
            block, heading = [], line.strip()
        elif not line.strip():
            flush()
            block = []
        else:
            block.append(line)
    out, last = [], None
    for head, para in parts:
        if head and head != last:
            out.append(head)
            last = head
        out.append(para)
    return "\n\n".join(out).strip()[:MAX_README_ANSWER]


# ---------------------------------------------------------------- kódrészlet

def symbol_at_line(text: str, line: int) -> tuple[str, str] | None:
    """A line. sorban kezdődő def / class: (név, teljes forrás a dekorátorokkal)."""
    lines = text.splitlines()
    try:
        tree = ast.parse(text)
    except SyntaxError:
        tree = None
    if tree is not None:
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.lineno == line:
                start = min([d.lineno for d in node.decorator_list] + [node.lineno])
                end = node.end_lineno or node.lineno
                return node.name, "\n".join(lines[start - 1:end])
    # Szintaxishiba esetén: a def sortól a következő, nem beljebb kezdődő sorig
    if not 0 < line <= len(lines):
        return None
    head = lines[line - 1]
    stripped = head.lstrip()
    if not stripped.startswith(("def ", "async def ", "class ")):
        return None
    indent = len(head) - len(stripped)
    end = line
    while end < len(lines) and (not lines[end].strip() or len(lines[end]) - len(lines[end].lstrip()) > indent):
        end += 1
    name = stripped.split("(")[0].split(":")[0].split()[-1]
    return name, "\n".join(lines[line - 1:end])


def _imports(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if line.startswith(("import ", "from ")))


def _readme(project_root: Path | None) -> str:
    return _readme_text(project_root)[0][:MAX_README]


def build_prompt(name: str, source: str, file_text: str, file_label: str,
                 project_root: Path | None, level: str, with_readme: bool) -> str:
    code_lines = source.splitlines()
    if len(code_lines) > MAX_CODE_LINES:
        source = "\n".join(code_lines[:MAX_CODE_LINES]) + "\n# … (a többi sor kimaradt)"
    parts = [DETAIL_PROMPTS[level], ""]
    readme = _readme(project_root) if with_readme else ""
    if readme:
        parts += ["## A projekt leírása (readme)", readme, ""]
    imports = _imports(file_text)
    if imports:
        parts += [f"## A fájl ({file_label}) importjai", "```python", imports, "```", ""]
    parts += [f"## A magyarázandó kód: `{name}` ({file_label})", "```python", source, "```"]
    return "\n".join(parts)


# ------------------------------------------------------- tárolás a projektben

def qualified_name(text: str, line: int) -> str | None:
    """A line. sorban kezdődő def / class teljes neve, pl. "CodeEditor._shift_lines"."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None

    def walk(node, prefix: str) -> str | None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = f"{prefix}{child.name}"
                if child.lineno == line:
                    return name
                found = walk(child, f"{name}.")
                if found:
                    return found
        return None

    return walk(tree, "")


def code_key(source: str, level: str) -> str:
    """A kód (sorvégi szóközök nélkül) és a részletesség lenyomata – ez dönti el, hogy a
    mentett magyarázat még friss-e. A readme és az importok szándékosan nincsenek benne:
    egy readme-javítás miatt ne „avuljon el” minden magyarázat."""
    normalized = "\n".join(line.rstrip() for line in source.strip().splitlines())
    return hashlib.sha1(f"{level}\n{normalized}".encode()).hexdigest()


def project_file(project_root: Path, rel_path: str, qualname: str) -> Path:
    """.pystudio/explain/ui/editor.py/CodeEditor._shift_lines.md"""
    safe = re.sub(r"[^\w.\-]", "_", qualname)
    return project_root / PROJECT_DIR / rel_path / f"{safe}.md"


_HEADER_START = "<!-- pystudio-explain"


def write_saved(path: Path, rel_path: str, qualname: str, key: str, level: str, answer: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d %H:%M")
    header = (
        f"{_HEADER_START}\nfájl: {rel_path}\nnév: {qualname}\nkód: {key}\n"
        f"részletesség: {level}\ndátum: {stamp}\n-->\n"
    )
    path.write_text(f"{header}# `{qualname}` – {rel_path}\n\n{answer.strip()}\n", encoding="utf-8")
    readme = path.parents[len(Path(rel_path).parts)] / "README.md"
    if not readme.exists():
        readme.write_text(
            "# Kódmagyarázatok (PyStudio Mini)\n\n"
            "A PyStudio Mini Ⓒ Claude-magyarázatai: fájlonként egy mappa, függvényenként / "
            "osztályonként egy `.md` fájl. A program innen mutatja meg őket újra (nem kérdezi "
            "újra Claude-ot); ha a kód azóta változott, „elavult” jelzéssel.\n\n"
            "Nyugodtan commitolható (más gépen is megvannak), vagy törölhető – akkor szükség "
            "esetén újra elkészülnek.\n",
            encoding="utf-8",
        )


def read_saved(path: Path) -> tuple[dict[str, str], str] | None:
    """(fejléc-mezők, magyarázat szövege) – a fejléc és a címsor nélkül."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    meta: dict[str, str] = {}
    body = text
    if text.startswith(_HEADER_START):
        head, _sep, body = text.partition("-->")
        for line in head.splitlines()[1:]:
            key, sep, value = line.partition(":")
            if sep:
                meta[key.strip()] = value.strip()
    body = body.lstrip("\n")
    if body.startswith("# "):
        body = body.split("\n", 1)[1] if "\n" in body else ""
    return meta, body.strip()


def _cache_file(prompt: str) -> Path:
    key = hashlib.sha1(prompt.encode("utf-8")).hexdigest()
    return local_history.data_dir() / "explain" / f"{key}.md"


def clear_cache() -> int:
    folder = local_history.data_dir() / "explain"
    files = list(folder.glob("*.md")) if folder.is_dir() else []
    for f in files:
        f.unlink(missing_ok=True)
    return len(files)


def render_markdown(text: str) -> str:
    if markdown is None:
        return f"<pre>{html.escape(text)}</pre>"
    return markdown.markdown(text, extensions=["fenced_code", "tables"])


# --------------------------------------------------------------------- panel

class ExplainPanel(QWidget):
    """Jobb oldali panel (az Előnézet mellett): a Claude-magyarázat és a ✨ AI-feladatok
    (hiba magyarázata, commit előtti ellenőrzés – ui/ai.py) eredménye."""

    close_requested = Signal()
    # A válaszban lévő `fájl:sor` hivatkozásra kattintva (projekt-relatív út, sor 1-től)
    goto_requested = Signal(str, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("explainPanel")
        self._process: QProcess | None = None
        self._request: dict | None = None
        self._started = 0.0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(6)
        top = QHBoxLayout()
        self.title = QLabel("Magyarázat")
        self.title.setStyleSheet("font-weight: bold;")
        self.title.setWordWrap(True)
        top.addWidget(self.title, 1)
        self.again_button = QPushButton("Újra")
        self.again_button.setToolTip("Friss magyarázat kérése (a megjegyzett helyett)")
        self.again_button.clicked.connect(self._again)
        self.again_button.setEnabled(False)
        top.addWidget(self.again_button)
        close = QPushButton("✕")
        close.setToolTip("A Magyarázat panel bezárása")
        close.setFixedWidth(32)
        close.clicked.connect(self.close_requested)
        top.addWidget(close)
        layout.addLayout(top)

        self.status = QLabel()
        self.status.setObjectName("settingsDescriptionLabel")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        # „Claude-ot kérdezzem?” – a keretből fogy, ezért előtte rákérdez (kikapcsolható)
        self.confirm_box = QFrame()
        self.confirm_box.setObjectName("conflictBar")
        confirm = QVBoxLayout(self.confirm_box)
        confirm.setContentsMargins(10, 8, 10, 8)
        self.confirm_label = QLabel()
        self.confirm_label.setObjectName("conflictBarLabel")
        self.confirm_label.setWordWrap(True)
        confirm.addWidget(self.confirm_label)
        row = QHBoxLayout()
        self.ask_button = QPushButton("Kérdezd Claude-ot")
        self.ask_button.clicked.connect(self._confirmed)
        cancel = QPushButton("Mégse")
        cancel.clicked.connect(self._declined)
        self.never_ask = QCheckBox("Ne kérdezd többet")
        self.never_ask.setToolTip("Visszakapcsolható: Beállítások → Claude → AI-segédek")
        row.addWidget(self.ask_button)
        row.addWidget(cancel)
        row.addStretch(1)
        row.addWidget(self.never_ask)
        confirm.addLayout(row)
        self.confirm_box.hide()
        layout.addWidget(self.confirm_box)
        self.view = QTextBrowser()
        self.view.setOpenLinks(False)
        self.view.anchorClicked.connect(self._on_link)
        layout.addWidget(self.view, 1)
        self._ai_task: tuple[str, str, str | None] | None = None
        self._ai_job = None

        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._update_wait)
        self._show_intro()

    def _show_intro(self) -> None:
        self.title.setText("Magyarázat (Claude)")
        self.status.setText("")
        self.view.setHtml(
            "<p>Kattints egy <b>def</b> vagy <b>class</b> sor végén a jelre:</p>"
            "<p><b style='color:#2980B9'>ⓘ</b> – helyi leírás a projekt readme.md-jéből "
            "(nem fogy token)<br>"
            "<b style='color:#F67400'>Ⓒ</b> – Claude magyarázza, mit csinál, hogyan és miért így "
            "(a Claude-előfizetésed keretéből; előtte megkérdezi)</p>"
            "<p>Beállítások → Claude → Kódmagyarázat.</p>"
        )

    # -------------------------------------------------------------- kérés

    def explain(self, name: str, code: str, file_text: str, file_label: str,
                project_root: Path | None, qualname: str | None = None,
                rel_path: str | None = None) -> None:
        """rel_path: a fájl útja a projekten belül (pl. ui/editor.py); None = projekten kívül."""
        self._ai_task = None
        if self._ai_job is not None:
            self._ai_job.stop()
        level = detail()
        saved_path = None
        if store_mode() == "project" and project_root is not None and rel_path:
            saved_path = project_file(project_root, rel_path, qualname or name)
        self._request = {
            "name": name, "label": file_label, "qualname": qualname or name, "rel": rel_path,
            "prompt": build_prompt(name, code, file_text, file_label, project_root,
                                   level, use_readme()),
            "key": code_key(code, level), "level": level, "saved": saved_path,
        }
        self._stop()
        self.confirm_box.hide()
        self.title.setText(f"{name}  –  {file_label}")
        mode = source()
        local = readme_section(project_root, name) if mode != "claude" else ""
        if local:
            self.status.setText("Forrás: a projekt readme.md-je – helyi leírás, nem fogy token.")
            self.view.setHtml(render_markdown(local))
            self.again_button.setEnabled(False)
            return
        if mode == "readme":
            self.status.setText("Forrás: csak a readme.md (Claude kikapcsolva).")
            self.view.setHtml(
                f"<p>A readme.md-ben nincs leírás erről: <b>{html.escape(name)}</b>.</p>"
                "<p>Ha leírod (pl. egy <tt>### " + html.escape(name) + "</tt> címsor alatt, vagy "
                "egy bekezdésben <tt>`" + html.escape(name) + "`</tt> formában), itt megjelenik.</p>"
            )
            self.again_button.setEnabled(False)
            return
        self._start(force=False)

    def _start(self, force: bool) -> None:
        if self._request is None:
            return
        self._stop()
        name, label, prompt = self._request["name"], self._request["label"], self._request["prompt"]
        self.title.setText(f"{name}  –  {label}")
        saved_path = self._request["saved"]
        if saved_path is not None and not force:
            saved = read_saved(saved_path) if saved_path.is_file() else None
            if saved is not None:
                meta, answer = saved
                when = meta.get("dátum", "")
                rel = f"{PROJECT_DIR.as_posix()}/{self._request['rel']}/{saved_path.name}"
                if meta.get("kód") == self._request["key"]:
                    self.status.setText(f"Mentett magyarázat ({when}) – a kód azóta nem változott. "
                                        f"Helye a projektben: {rel}. Friss válaszhoz: Újra.")
                    self.view.setHtml(render_markdown(answer))
                else:
                    self.status.setText(
                        f"⚠ Elavult: a kód (vagy a részletesség) {when} óta változott – ez a "
                        "korábbi magyarázat. Friss válaszhoz: Újra (a keretből fogy)."
                    )
                    self.view.setHtml(
                        "<p style='color:#F67400'><b>⚠ Ez a magyarázat a kód egy korábbi "
                        "változatához készült.</b></p>" + render_markdown(answer)
                    )
                self.again_button.setEnabled(True)
                return
        cache = _cache_file(prompt)
        if saved_path is None and cache.is_file() and not force:
            when = local_history.describe_time(cache.stat().st_mtime)
            self.status.setText(f"Korábbi magyarázat ({when}) – a kód azóta nem változott. "
                                "Friss válaszhoz: Újra.")
            self.view.setHtml(render_markdown(cache.read_text(encoding="utf-8")))
            self.again_button.setEnabled(True)
            return
        from ui import claude_account  # körkörös import elkerülése

        if claude_command() is None or not claude_account.ensure_ready(self, "Ⓒ Kódmagyarázat"):
            self._fail("Claude-magyarázathoz bejelentkezés kell (Beállítások → Claude → Fiók); "
                       "addig a readme-s (ⓘ) leírás és a rámutatásos súgó működik.")
            return
        if not force and confirm_claude() and not getattr(self, "_confirmed_once", False):
            self._ask_first()
            return
        self._confirmed_once = False
        command = claude_command()
        self.view.setHtml("")
        self.again_button.setEnabled(False)
        self._started = time.time()
        self._update_wait()
        self._tick.start()

        process = QProcess(self)
        process.setProgram(command)
        process.setArguments([
            "-p",                        # nem interaktív: válasz és kilépés
            "--tools", "",               # semmilyen eszköz: nem olvas, nem ír, nem futtat
            "--strict-mcp-config",       # MCP-szerverek nélkül
            "--no-session-persistence",  # ne kerüljön a Claude Code munkamenetei közé
            "--output-format", "text",
            *model_args("medium"),  # gyors modell: a magyarázat pár másodperc
            "--append-system-prompt", SYSTEM_PROMPT,
        ])
        # Semleges munkamappa: a projekt CLAUDE.md-je ne kerüljön bele a kérdésbe
        workdir = local_history.data_dir() / "explain"
        workdir.mkdir(parents=True, exist_ok=True)
        process.setWorkingDirectory(str(workdir))
        process.finished.connect(lambda code, _status, p=process, c=cache: self._finished(p, code, c))
        process.errorOccurred.connect(lambda _e, p=process: self._failed_to_start(p))
        self._process = process
        process.start()
        process.write(prompt.encode("utf-8"))
        process.closeWriteChannel()
        QTimer.singleShot(TIMEOUT_MS, lambda p=process: self._timeout(p))

    # ------------------------------------------------------------ ✨ AI-feladatok

    def _on_link(self, url) -> None:
        text = url.toString()
        if text.startswith("goto:"):
            target = text[5:]
            path, sep, line = target.rpartition(":")
            if not sep or not line.isdigit():
                path, line = target, "1"
            # Csak projekten belüli, relatív út (a modell válaszából jön – ne vigyen ki)
            if path and not path.startswith("/") and ".." not in Path(path).parts:
                self.goto_requested.emit(path, int(line))
        elif url.scheme() in ("http", "https"):
            from PySide6.QtGui import QDesktopServices

            QDesktopServices.openUrl(url)

    def run_ai(self, title: str, prompt: str, kind: str | None, force: bool = False,
               question: str = "", effort: str = "low") -> None:
        """Egy ✨ AI-feladat (ui/ai.py) futtatása; az eredmény itt jelenik meg.
        kind: a megjegyzés fajtája (pl. "error") – None: nem jegyzi meg (pl. ellenőrzés)."""
        from ui import ai

        self._stop()
        if self._ai_job is not None:
            self._ai_job.stop()
        self.confirm_box.hide()
        self._request = None
        self._ai_task = (title, prompt, kind)
        self.title.setText(title)
        if kind and not force:
            saved = ai.cached(kind, prompt)
            if saved:
                self.status.setText("Korábbi válasz – nem fogyott token. Friss válaszhoz: Újra.")
                self.view.setHtml(ai.render(saved))
                self.again_button.setEnabled(True)
                return
        if not ai.confirm(self, title.lstrip("✨ "), question):
            self.status.setText("Nem kérdeztem Claude-ot – nem fogyott token.")
            self.view.setHtml("")
            self.again_button.setEnabled(True)
            return
        job = ai.ClaudeJob(self)
        job.done.connect(lambda answer, j=job: self._ai_done(j, answer))
        job.failed.connect(lambda message, details, j=job: self._ai_failed(j, message, details))
        self._ai_job = job
        self.view.setHtml("")
        self.again_button.setEnabled(False)
        if job.start(prompt, effort=effort):
            self._started = job.started_at
            self._update_wait()
            self._tick.start()

    def _ai_done(self, job, answer: str) -> None:
        from ui import ai

        if job is not self._ai_job or self._ai_task is None:
            return
        self._tick.stop()
        _title, prompt, kind = self._ai_task
        if kind:
            ai.remember(kind, prompt, answer)
        seconds = int(time.time() - job.started_at)
        self.status.setText(f"Claude válasza ({seconds} mp alatt)."
                            + (" Megjegyezve – ugyanerre nem kérdez újra." if kind else ""))
        self.view.setHtml(ai.render(answer))
        self.again_button.setEnabled(True)

    def _ai_failed(self, job, message: str, details: str) -> None:
        if job is self._ai_job:
            self._fail(message, details)
            self.again_button.setEnabled(True)

    def _again(self) -> None:
        if self._ai_task is not None and self._request is None:
            title, prompt, kind = self._ai_task
            self.run_ai(title, prompt, kind, force=True)
            return
        if confirm_claude():
            self._ask_first()
            self._force_next = True
        else:
            self._start(force=True)

    def _ask_first(self) -> None:
        self.status.setText("")
        self.view.setHtml("")
        self.confirm_label.setText(
            "<b>Ⓒ Claude-magyarázat</b> – a readme.md-ben nincs leírás erről. Claude-ot "
            "kérdezzem? <b>A Claude-előfizetésed keretéből megy</b> (egy rövid kérdésnyi); "
            "a választ megjegyzi, ugyanerre többet nem kérdez."
        )
        self.never_ask.setChecked(False)
        self.confirm_box.show()

    def _confirmed(self) -> None:
        if self.never_ask.isChecked():
            set_value("explain/confirm", False)
        self.confirm_box.hide()
        self._confirmed_once = True
        force, self._force_next = getattr(self, "_force_next", False), False
        self._start(force=force)

    def _declined(self) -> None:
        self.confirm_box.hide()
        self.status.setText("Nem kérdeztem Claude-ot – nem fogyott token.")

    def _update_wait(self) -> None:
        seconds = int(time.time() - self._started)
        self.status.setText(f"Claude gondolkodik… {seconds} mp (általában 5–30 másodperc)")

    def _finished(self, process: QProcess, code: int, cache: Path) -> None:
        if process is not self._process:
            return
        self._tick.stop()
        self._process = None
        out = bytes(process.readAllStandardOutput()).decode("utf-8", "replace").strip()
        err = bytes(process.readAllStandardError()).decode("utf-8", "replace").strip()
        if code != 0 or not out:
            self._fail(
                "A Claude Code nem adott választ. Gyakori ok: nincs bejelentkezve (futtasd "
                "egyszer a terminálban: claude), vagy elfogyott / nincs aktív előfizetés.",
                err or out,
            )
            return
        request = self._request or {}
        saved_path = request.get("saved")
        where = ""
        try:
            if saved_path is not None:
                write_saved(saved_path, request["rel"], request["qualname"], request["key"],
                            request["level"], out)
                where = f" Mentve a projektbe: {PROJECT_DIR.as_posix()}/{request['rel']}/{saved_path.name}"
            else:
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_text(out, encoding="utf-8")
        except OSError:
            pass
        seconds = int(time.time() - self._started)
        self.status.setText(f"Claude válasza ({seconds} mp alatt). Megjegyezve: amíg a kód nem "
                            f"változik, legközelebb azonnal itt lesz.{where}")
        self.view.setHtml(render_markdown(out))
        self.again_button.setEnabled(True)

    def _failed_to_start(self, process: QProcess) -> None:
        if process is self._process and process.state() == QProcess.ProcessState.NotRunning:
            self._tick.stop()
            self._process = None
            self._fail("A Claude Code nem indult el.", process.errorString())

    def _timeout(self, process: QProcess) -> None:
        if process is self._process:
            self._stop()
            self._fail("A Claude Code 3 percen belül nem válaszolt – megszakítva.")

    def _fail(self, message: str, details: str = "") -> None:
        self._tick.stop()
        self.status.setText("")
        body = f"<p><b>{html.escape(message)}</b></p>"
        if details:
            body += f"<pre>{html.escape(details[:2000])}</pre>"
        self.view.setHtml(body)
        self.again_button.setEnabled(self._request is not None)

    def _stop(self) -> None:
        self._tick.stop()
        process, self._process = self._process, None
        if process is not None and process.state() != QProcess.ProcessState.NotRunning:
            process.kill()
            process.waitForFinished(1000)

    def shutdown(self) -> None:
        self._stop()


# A szerkesztő az ⓘ jelet ezzel rajzolja / ennek alapján ismeri fel a sorokat
DEF_PREFIXES = ("def ", "async def ", "class ")
INFO_MARK = "ⓘ"     # helyi leírás a readme-ből
CLAUDE_MARK = "Ⓒ"   # Claude-magyarázat (a keretből)
CURSOR_ON_MARK = Qt.CursorShape.PointingHandCursor
