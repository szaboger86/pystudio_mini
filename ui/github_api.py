# ui/github_api.py
# ----------------

"""
GitHub REST API – a saját tárolók listája (Projekt letöltése a GitHubról ablakhoz) és
új tároló létrehozása böngésző nélkül (Új projekt, GitHubra tétel varázsló).

Egy „fine-grained” token kell (Repository access: All repositories), jogosultságok:
  - Metadata: Read-only (a listához – magától benne van)
  - Administration: Read and write (tároló létrehozásához; a régi, csak olvasó token a
    GitHubon utólag bővíthető: Edit → Permissions)
A fájlok fel- és letöltése (git push / clone) továbbra is SSH-kulccsal megy.

A token helye: a beállítások mappája mellett, külön fájlban (~/.config/PyStudioMini/
github_token), csak a felhasználó olvashatja (0600) – mint a gh CLI hosts.yml-je.
"""

from __future__ import annotations

import json
import os
import re
import socket
import urllib.error
import urllib.request
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlencode

from PySide6.QtCore import QObject, QSettings, Signal

from app_version import APP_ID
from ui.git import run_git
from ui.github_setup import parse_github_url

API = "https://api.github.com"
TOKEN_PAGE = "https://github.com/settings/personal-access-tokens/new"
TOKEN_LIST_PAGE = "https://github.com/settings/personal-access-tokens"
MAX_PAGES = 10  # 10 × 100 tároló
TIMEOUT = 20


class GitHubError(Exception):
    """Érthető, magyar hibaüzenettel."""

    def __init__(self, message: str, auth: bool = False, status: int = 0) -> None:
        super().__init__(message)
        self.auth = auth  # a token a hiba oka (érvénytelen / lejárt / kevés jog)
        self.status = status  # HTTP-állapotkód (0: nem HTTP-hiba)


@dataclass
class Repo:
    full_name: str  # tulajdonos/név
    name: str
    owner: str
    private: bool
    archived: bool
    fork: bool
    description: str
    updated: datetime | None
    ssh_url: str
    html_url: str

    @property
    def key(self) -> str:
        return self.full_name.lower()


# ------------------------------------------------------------------------ token


def _config_dir() -> Path:
    return Path(QSettings(APP_ID, APP_ID).fileName()).parent


def token_path() -> Path:
    return _config_dir() / "github_token"


def load_token() -> str:
    try:
        return token_path().read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def save_token(token: str) -> None:
    path = token_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Létrehozás eleve 0600-zal (nem utólag szűkítve)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(token.strip() + "\n")
    os.chmod(path, 0o600)


def delete_token() -> None:
    token_path().unlink(missing_ok=True)


def looks_like_token(text: str) -> bool:
    """github_pat_… (fine-grained) vagy ghp_… (klasszikus) – szóköz nélkül."""
    return bool(re.fullmatch(r"(github_pat_|ghp_|gho_)[A-Za-z0-9_]{20,}", text.strip()))


def new_token_page() -> str:
    """A token-létrehozó oldal, a névvel és leírással előre kitöltve."""
    query = {
        "name": f"PyStudio Mini – {socket.gethostname()}",
        "description": "Tárolók listája és új tároló létrehozása (Metadata: read, Administration: write)",
    }
    return f"{TOKEN_PAGE}?{urlencode(query)}"


# A token létrehozásának lépései (Projekt letöltése / Új projekt ablak)
TOKEN_STEPS_HTML = (
    "<ol>"
    "<li><b>Token létrehozása ↗</b> – a GitHub oldala nyílik meg, a név már kitöltve.</li>"
    "<li>Ott: <b>Expiration</b> – ameddig szeretnéd (pl. <i>No expiration</i> vagy 1 év); "
    "<b>Repository access</b>: <i>All repositories</i>; lejjebb <b>Permissions → Repository "
    "permissions</b>: <i>Administration</i> → <b>Read and write</b> (ezzel a <i>Metadata: "
    "Read-only</i> magától bekerül). Ez kell a privát tárolók listájához és ahhoz, hogy a program "
    "böngésző nélkül hozhasson létre tárolót.</li>"
    "<li>Lent: <b>Generate token</b>, majd a <code>github_pat_…</code> kezdetű szöveg "
    "másolása (a GitHub csak egyszer mutatja meg).</li>"
    "<li>Beillesztés ide.</li></ol>"
)


# -------------------------------------------------------------------------- API


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)  # Python 3.11+: a „Z” végződést is érti
    except ValueError:
        return None


def parse_repos(items: list[dict]) -> list[Repo]:
    repos = []
    for item in items:
        if not isinstance(item, dict) or "full_name" not in item:
            continue
        owner = (item.get("owner") or {}).get("login") or item["full_name"].split("/")[0]
        repos.append(Repo(
            full_name=item["full_name"],
            name=item.get("name") or item["full_name"].split("/")[-1],
            owner=owner,
            private=bool(item.get("private")),
            archived=bool(item.get("archived")),
            fork=bool(item.get("fork")),
            description=item.get("description") or "",
            updated=_parse_time(item.get("pushed_at") or item.get("updated_at")),
            ssh_url=item.get("ssh_url") or f"git@github.com:{item['full_name']}.git",
            html_url=item.get("html_url") or f"https://github.com/{item['full_name']}",
        ))
    return repos


def _request(url: str, token: str, method: str = "GET", body: dict | None = None):
    """Egy kérés: (JSON válasz, a fejlécek). Hibánál GitHubError, magyar üzenettel."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers={
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "PyStudio-Mini",
        **({"Content-Type": "application/json"} if data is not None else {}),
    })
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return json.loads(response.read().decode("utf-8") or "null"), response.headers
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise GitHubError("A GitHub nem fogadta el a tokent (érvénytelen vagy lejárt). "
                              "Készíts újat, és illeszd be.", auth=True) from exc
        if exc.code == 403:
            raise GitHubError("A GitHub elutasította a kérést (403) – a tokennek kevés a joga, "
                              "vagy túl sok kérés ment rövid idő alatt. Próbáld újra később.",
                              auth=True, status=403) from exc
        if exc.code == 422 and method == "POST":
            raise GitHubError(_validation_message(exc), status=422) from exc
        raise GitHubError(f"A GitHub hibát adott: HTTP {exc.code}", status=exc.code) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise GitHubError(f"Nincs kapcsolat a GitHubbal (hálózat?) – {exc}") from exc
    except ValueError as exc:
        raise GitHubError("A GitHub válasza nem értelmezhető.") from exc


def _validation_message(exc: urllib.error.HTTPError) -> str:
    """422-es válasz (pl. foglalt név) érthető szövege."""
    try:
        payload = json.loads(exc.read().decode("utf-8"))
    except (OSError, ValueError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    texts = [e.get("message", "") for e in payload.get("errors") or [] if isinstance(e, dict)]
    if any("already exists" in t for t in texts):
        return "Ilyen nevű tárolód már van a GitHubon – válassz másik nevet."
    detail = "; ".join(t for t in texts if t) or payload.get("message", "")
    return f"A GitHub nem fogadta el: {detail or 'érvénytelen adat'}"


def _get(url: str, token: str) -> tuple[list[dict], str | None]:
    """Egy oldal a listából: (elemek, a következő oldal címe vagy None)."""
    data, headers = _request(url, token)
    found = re.search(r'<([^>]+)>;\s*rel="next"', headers.get("Link", ""))
    return (data if isinstance(data, list) else []), (found.group(1) if found else None)


def fetch_repos(token: str) -> list[Repo]:
    """A token gazdájának elérhető tárolói, a legutóbb módosított elöl."""
    query = urlencode({"per_page": 100, "sort": "pushed",
                       "affiliation": "owner,collaborator,organization_member"})
    url: str | None = f"{API}/user/repos?{query}"
    items: list[dict] = []
    for _ in range(MAX_PAGES):
        if url is None:
            break
        page, url = _get(url, token)
        items.extend(page)
    repos = parse_repos(items)
    repos.sort(key=lambda r: r.updated or datetime.min.replace(tzinfo=UTC), reverse=True)
    return repos


CREATE_DENIED = (
    "A token nem hozhat létre tárolót – kell neki az <b>Administration: Read and write</b> jog. "
    f"<a href='{TOKEN_LIST_PAGE}'>Tokenek a GitHubon ↗</a> → a token → <b>Edit</b> → "
    "<i>Repository permissions</i> → <b>Administration</b>: <i>Read and write</i> → <b>Update</b>. "
    "(A token szövege nem változik, újra beilleszteni nem kell.)"
)


def create_repo(token: str, name: str, private: bool = True, description: str = "") -> Repo:
    """Új, üres tároló a token gazdájánál (README / licenc nélkül – a feltöltés tölti meg)."""
    body = {"name": name, "private": private, "description": description, "auto_init": False}
    try:
        data, _headers = _request(f"{API}/user/repos", token, method="POST", body=body)
    except GitHubError as exc:
        if exc.status == 403:
            raise GitHubError(CREATE_DENIED, auth=True) from exc
        raise
    repos = parse_repos([data] if isinstance(data, dict) else [])
    if not repos:
        raise GitHubError("A GitHub válasza nem értelmezhető.")
    return repos[0]


class RepoCreator(QObject):
    """Tároló létrehozása háttérszálon. finished(Repo | None, hibaüzenet, token-hiba-e)"""

    finished = Signal(object, str, bool)

    def start(self, token: str, name: str, private: bool, description: str = "") -> None:
        import threading

        def work():
            try:
                repo = create_repo(token, name, private, description)
            except GitHubError as exc:
                self.finished.emit(None, str(exc), exc.auth)
                return
            self.finished.emit(repo, "", False)

        threading.Thread(target=work, daemon=True).start()


class RepoFetcher(QObject):
    """A lista lekérése háttérszálon (a felület nem akad meg).
    finished(list[Repo] | None, hibaüzenet, token-hiba-e)"""

    finished = Signal(object, str, bool)

    def start(self, token: str) -> None:
        import threading

        def work():
            try:
                repos = fetch_repos(token)
            except GitHubError as exc:
                self.finished.emit(None, str(exc), exc.auth)
                return
            self.finished.emit(repos, "", False)

        threading.Thread(target=work, daemon=True).start()


# ------------------------------------------------------------- helyi tárolók


def default_clone_dir(recent: list[Path]) -> Path:
    """Hova kerüljön az új projekt: a legutóbbi projektek leggyakoribb szülőmappája
    (pl. ~/Projects); ha nincs ilyen: ~/Projects."""
    parents = Counter(p.parent for p in recent if p.parent.is_dir())
    if parents:
        return parents.most_common(1)[0][0]
    return Path.home() / "Projects"


def local_clones(folders: list[Path]) -> dict[str, Path]:
    """A gépen lévő GitHub-tárolók: {"tulajdonos/név" (kisbetűvel): mappa}.
    A megadott mappák (a projektmappák és szülőik) közvetlen almappáit nézi végig –
    így a máshogy elnevezett mappát is felismeri (pl. pystudio_mini ↔ PyStudio-Mini)."""
    found: dict[str, Path] = {}
    seen: set[Path] = set()
    candidates: list[Path] = []
    for folder in folders:
        if not folder.is_dir():
            continue
        candidates.append(folder)
        try:
            candidates.extend(sorted(p for p in folder.iterdir() if p.is_dir()))
        except OSError:
            continue
    for path in candidates:
        path = path.resolve()
        if path in seen or not (path / ".git").exists():
            continue
        seen.add(path)
        ok, out = run_git(path, "remote", "-v", timeout=5)
        for line in out.splitlines() if ok else []:
            parts = line.split()
            parsed = parse_github_url(parts[1]) if len(parts) > 1 else None
            if parsed:
                found.setdefault(f"{parsed[0]}/{parsed[1]}".lower(), path)
    return found


def local_unlinked(folders: list[Path]) -> dict[str, Path]:
    """Git-tárolók, amelyeknek NINCS GitHub-címük: {mappanév (kisbetűvel): mappa} – a
    tárolónévhez illesztve (ékezet / szóköz nélkül is, pl. „Google Naptár app” ↔
    Google-Naptar-app). Ilyenkor ugyanaz a projekt külön, összekötés nélkül van meg itt."""
    from ui.github_setup import repo_name_for

    found: dict[str, Path] = {}
    for folder in folders:
        if not folder.is_dir():
            continue
        try:
            children = sorted(p for p in folder.iterdir() if p.is_dir())
        except OSError:
            continue
        for path in [folder, *children]:
            if not (path / ".git").exists():
                continue
            ok, out = run_git(path, "remote", "-v", timeout=5)
            if ok and any(parse_github_url(line.split()[1]) for line in out.splitlines() if len(line.split()) > 1):
                continue
            for key in (path.name.lower(), repo_name_for(path.name).lower()):
                found.setdefault(key, path.resolve())
    return found


def relative_age(when: datetime | None, now: datetime | None = None) -> str:
    """„ma”, „tegnap”, „5 napja”, „3 hónapja”, „2 éve”."""
    if when is None:
        return ""
    now = now or datetime.now(UTC)
    days = (now.date() - when.astimezone(now.tzinfo).date()).days
    if days <= 0:
        return "ma"
    if days == 1:
        return "tegnap"
    if days < 31:
        return f"{days} napja"
    if days < 365:
        return f"{days // 30} hónapja"
    return f"{days // 365} éve"
