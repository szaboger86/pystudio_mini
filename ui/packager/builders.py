# ui/packager/builders.py
# -----------------------

"""
Csomagkészítők: deb, rpm, Arch (.pkg.tar.zst) és Flatpak.

Közös telepítési elrendezés (deb / rpm / Arch):
    /usr/share/<név>/...                 a program (a kiválasztott felső szintű elemek)
    /usr/bin/<név>                       indító: python3 /usr/share/<név>/<belépési pont>
    /usr/share/applications/<név>.desktop
    /usr/share/icons/hicolor/.../<név>.svg|png

A forrás a munkamappa, vagy git-projektnél egy ág COMMITOLT állapota
(git archive – a nyitott munkamásolatot nem érinti, mint a Build and Backup-nál).
Minden lépés a log() visszahívással naplóz; hiba esetén BuildError.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from ui.packager.project_info import PackageInfo

Log = Callable[[str], None]

FORMATS = {
    "deb": "Debian / Ubuntu csomag (.deb)",
    "rpm": "Fedora / openSUSE csomag (.rpm)",
    "arch": "Arch Linux csomag (.pkg.tar.zst)",
    "flatpak": "Flatpak csomag (.flatpak) – kísérleti",
}

# Formátum → (szükséges program, Debian-csomag, amiben van)
REQUIRED_TOOLS = {
    "deb": [("dpkg-deb", "dpkg")],
    "rpm": [("rpmbuild", "rpm")],
    "arch": [("zstd", "zstd")],
    "flatpak": [("flatpak", "flatpak"), ("flatpak-builder", "flatpak-builder")],
}

_SKIP = {"__pycache__", ".mypy_cache", ".ruff_cache", ".pytest_cache"}


class BuildError(RuntimeError):
    pass


def missing_tools(fmt: str) -> list[tuple[str, str]]:
    return [(tool, pkg) for tool, pkg in REQUIRED_TOOLS[fmt] if shutil.which(tool) is None]


def install_command(fmt: str) -> str:
    missing = missing_tools(fmt)
    return f"sudo apt install {' '.join(sorted({p for _t, p in missing}))}" if missing else ""


def _run(cmd: list[str], log: Log, cwd: Path | None = None, env: dict | None = None) -> None:
    log("$ " + " ".join(cmd) + "\n")
    proc = subprocess.Popen(
        cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL, text=True, errors="replace",
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        log(line)
    if proc.wait() != 0:
        raise BuildError(f"A parancs hibával állt le (kód: {proc.returncode}): {cmd[0]}")


# ------------------------------------------------------------- forrás

def export_source(info: PackageInfo, work: Path, log: Log) -> Path:
    """A csomagolandó forrás: a munkamappa, vagy a választott git-ág commitolt állapota."""
    root = info.root_path
    if not info.git_ref:
        return root
    target = work / "source"
    target.mkdir(parents=True)
    log(f"Git-mód: a(z) '{info.git_ref}' ág COMMITOLT állapotából építünk "
        "(a nyitott munkamásolatot nem érinti)\n")
    archive = subprocess.run(
        ["git", "-C", str(root), "archive", "--format=tar", info.git_ref],
        capture_output=True, check=False,
    )
    if archive.returncode != 0:
        raise BuildError(archive.stderr.decode(errors="replace") or "git archive hiba")
    with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
        tar.extractall(target, filter="data")
    return target


# ----------------------------------------------------------- elrendezés

def _launcher(info: PackageInfo, prefix: str) -> str:
    return (
        "#!/usr/bin/env bash\n"
        "# A parancssori argumentumok relatív útvonalai is működjenek: nem váltunk mappát\n"
        f'exec python3 {prefix}/share/{info.slug}/{info.entry} "$@"\n'
    )


def _desktop(info: PackageInfo, exec_name: str, icon_name: str) -> str:
    comment = info.summary.replace("\n", " ")
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={info.display_name}\n"
        f"Comment={comment}\n"
        f"Exec={exec_name} %F\n"
        f"Icon={icon_name}\n"
        f"Terminal={'true' if info.terminal else 'false'}\n"
        f"Categories={info.category};\n"
        "StartupNotify=true\n"
        f"StartupWMClass={info.slug}\n"
    )


def _copy_tree(src: Path, dst: Path) -> None:
    if src.is_dir():
        shutil.copytree(src, dst, ignore=shutil.ignore_patterns(*_SKIP, "*.pyc"), symlinks=True)
    else:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def stage(info: PackageInfo, source: Path, root: Path, log: Log, prefix: str = "/usr",
          app_id: str | None = None) -> None:
    """A csomag fájlrendszerének összeállítása a root mappában."""
    share = root / prefix.lstrip("/") / "share"
    app_dir = share / info.slug
    app_dir.mkdir(parents=True)
    for name in info.include:
        src = source / name
        if not src.exists():
            raise BuildError(f"Hiányzik a csomagolandó elem: {name}")
        log(f"  + {name}\n")
        _copy_tree(src, app_dir / name)
    if not (app_dir / info.entry).is_file():
        raise BuildError(f"A belépési pont nincs a csomagban: {info.entry}")

    exec_name = info.slug
    icon_name = app_id or info.slug
    bin_dir = root / prefix.lstrip("/") / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    (bin_dir / exec_name).write_text(_launcher(info, prefix), encoding="utf-8")

    apps = share / "applications"
    apps.mkdir(parents=True, exist_ok=True)
    (apps / f"{app_id or info.slug}.desktop").write_text(
        _desktop(info, exec_name, icon_name), encoding="utf-8"
    )

    if info.icon and Path(info.icon).is_file():
        icon = Path(info.icon)
        size_dir = "scalable" if icon.suffix.lower() == ".svg" else "256x256"
        target = share / "icons" / "hicolor" / size_dir / "apps" / f"{icon_name}{icon.suffix.lower()}"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(icon, target)
        log(f"  + ikon: {icon.name}\n")

    # Jogosultságok: mappák 755, fájlok 644, az indító és a .sh fájlok futtathatók
    for path in root.rglob("*"):
        if path.is_symlink():
            continue
        if path.is_dir():
            path.chmod(0o755)
        else:
            path.chmod(0o755 if path.suffix == ".sh" or path.parent == bin_dir else 0o644)


def _installed_size_kib(root: Path) -> int:
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file() and not p.is_symlink()) // 1024


# ------------------------------------------------------------------ deb

def _deb_version(version: str) -> str:
    version = version.strip().replace(" ", "")
    return version if version[:1].isdigit() else f"0.0.0~{version or 'dev'}"


def _run_own_deb_script(info: PackageInfo, log: Log) -> Path:
    """A projekt saját packaging/deb/build_deb.sh-ja. Csak az INDÍTÁS UTÁN létrejött
    .deb fogadható el – bárhová is teszi a szkript (build/, dist/, ...). A kimenet
    soraiban említett .deb útvonal az elsődleges ("==> Built: …", "Fájl: …")."""
    root = info.root_path
    script = root / "packaging" / "deb" / "build_deb.sh"
    log(f"A projekt saját csomagolóját használjuk: {script}\n")
    started = time.time() - 1
    lines: list[str] = []
    _run(["bash", str(script)], lambda line: (lines.append(line), log(line)), cwd=root)

    def fresh(path: Path) -> bool:
        return path.is_file() and path.suffix == ".deb" and path.stat().st_mtime >= started

    for line in reversed(lines):
        for match in re.findall(r"(/[^\s:]+\.deb)\b", line):
            if fresh(Path(match)):
                return Path(match)
    skip = {".git", ".venv", "venv", "env", "node_modules"}
    candidates = [
        p for p in root.rglob("*.deb")
        if not any(part in skip for part in p.relative_to(root).parts) and fresh(p)
        and "package" not in p.relative_to(root).parts[:-1]
    ]
    if candidates:
        return max(candidates, key=lambda p: p.stat().st_mtime)
    raise BuildError("A saját csomagoló lefutott, de nem találtam általa most készített .deb fájlt")


def build_deb(info: PackageInfo, log: Log) -> Path:
    out_dir = Path(info.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if info.use_own_script and not info.git_ref:
        return _run_own_deb_script(info, log)

    with tempfile.TemporaryDirectory(prefix="pystudio-deb-") as tmp:
        work = Path(tmp)
        source = export_source(info, work, log)
        root = work / "pkg"
        log("Fájlok összeállítása…\n")
        stage(info, source, root, log)
        debian = root / "DEBIAN"
        debian.mkdir()
        depends = ", ".join(info.depends)
        long_desc = f" {info.display_name} – {info.summary}"
        control = (
            f"Package: {info.slug}\n"
            f"Version: {_deb_version(info.version)}\n"
            f"Section: {'devel' if info.category == 'Development' else 'utils'}\n"
            "Priority: optional\n"
            "Architecture: all\n"
            f"Maintainer: {info.maintainer}\n"
            f"Installed-Size: {_installed_size_kib(root)}\n"
            + (f"Depends: {depends}\n" if depends else "")
            + f"Description: {info.summary}\n{long_desc}\n"
        )
        (debian / "control").write_text(control, encoding="utf-8")
        postinst = debian / "postinst"
        postinst.write_text(
            "#!/bin/sh\n"
            "# a KDE menü frissítése a háttérben, hogy az új indító azonnal megjelenjen\n"
            "if [ \"$1\" = configure ]; then\n"
            "    (command -v update-desktop-database >/dev/null 2>&1 "
            "&& update-desktop-database -q /usr/share/applications || true) >/dev/null 2>&1\n"
            "    for c in kbuildsycoca6 kbuildsycoca5; do\n"
            "        if command -v \"$c\" >/dev/null 2>&1; then\n"
            "            (nohup \"$c\" >/dev/null 2>&1 &) ; break\n"
            "        fi\n"
            "    done\n"
            "fi\n"
            "exit 0\n",
            encoding="utf-8",
        )
        postinst.chmod(0o755)
        debian.chmod(0o755)
        target = out_dir / f"{info.slug}.deb"
        _run(["dpkg-deb", "--root-owner-group", "-Zgzip", "--build", str(root), str(target)], log)
    return target


# ------------------------------------------------------------------ rpm

def _rpm_version(version: str) -> str:
    version = re.sub(r"[^A-Za-z0-9._+~^]", "~", version.strip())
    return version if version[:1].isdigit() else f"0.0.0~{version or 'dev'}"


def build_rpm(info: PackageInfo, log: Log) -> Path:
    out_dir = Path(info.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pystudio-rpm-") as tmp:
        work = Path(tmp)
        source = export_source(info, work, log)
        root = work / "pkg"
        log("Fájlok összeállítása…\n")
        stage(info, source, root, log)
        files = sorted("/" + p.relative_to(root).as_posix() for p in root.rglob("*")
                       if p.is_file() or p.is_symlink())
        top_dirs = [f"%dir /usr/share/{info.slug}"]
        requires = "".join(f"Requires: {dep}\n" for dep in info.depends)
        spec = (
            f"Name: {info.slug}\n"
            f"Version: {_rpm_version(info.version)}\n"
            "Release: 1\n"
            f"Summary: {info.summary}\n"
            f"License: {info.license or 'Proprietary'}\n"
            "BuildArch: noarch\n"
            "AutoReqProv: no\n"
            f"{requires}\n"
            f"%description\n{info.display_name} – {info.summary}\n\n"
            "%install\n"
            f"cp -a {root}/. %{{buildroot}}/\n\n"
            "%files\n" + "\n".join(top_dirs + [f'"{f}"' for f in files]) + "\n"
        )
        spec_path = work / f"{info.slug}.spec"
        spec_path.write_text(spec, encoding="utf-8")
        topdir = work / "rpmbuild"
        _run([
            "rpmbuild", "-bb", str(spec_path),
            "--define", f"_topdir {topdir}",
            # Debianon a Fedora-specifikus utófeldolgozó szkriptek hiányoznak
            "--define", "__os_install_post %{nil}",
            "--define", "_build_id_links none",
            "--define", "debug_package %{nil}",
        ], log)
        built = sorted((topdir / "RPMS").rglob("*.rpm"))
        if not built:
            raise BuildError("Az rpmbuild lefutott, de nem találom az .rpm fájlt")
        target = out_dir / f"{info.slug}.rpm"
        shutil.copy2(built[-1], target)
    return target


# ----------------------------------------------------------------- Arch

def _arch_version(version: str) -> str:
    version = re.sub(r"[^A-Za-z0-9._+]", "_", version.strip())
    return version if version[:1].isdigit() else f"0.0.0.{version or 'dev'}"


def _mtree(root: Path, entries: list[Path], now: int) -> bytes:
    """A pacman .MTREE fájlja (gzip-pel tömörített mtree lista)."""
    lines = ["#mtree", "/set type=file uid=0 gid=0 mode=644"]
    for path in entries:
        rel = "./" + path.relative_to(root).as_posix()
        if path.is_symlink():
            lines.append(f"{rel} time={now}.0 mode=777 type=link link={os.readlink(path)}")
        elif path.is_dir():
            lines.append(f"{rel} time={now}.0 mode={oct(path.stat().st_mode & 0o777)[2:]} type=dir")
        else:
            data = path.read_bytes()
            mode = oct(path.stat().st_mode & 0o777)[2:]
            lines.append(
                f"{rel} time={now}.0 mode={mode} size={len(data)} "
                f"md5digest={hashlib.md5(data).hexdigest()} "
                f"sha256digest={hashlib.sha256(data).hexdigest()}"
            )
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb", mtime=now) as gz:
        gz.write(("\n".join(lines) + "\n").encode())
    return buffer.getvalue()


def build_arch(info: PackageInfo, log: Log) -> Path:
    out_dir = Path(info.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    pkgver = _arch_version(info.version)
    now = int(time.time())
    with tempfile.TemporaryDirectory(prefix="pystudio-arch-") as tmp:
        work = Path(tmp)
        source = export_source(info, work, log)
        root = work / "pkg"
        log("Fájlok összeállítása…\n")
        stage(info, source, root, log)

        pkginfo = [
            "# Generated by PyStudio Mini",
            f"pkgname = {info.slug}",
            f"pkgbase = {info.slug}",
            f"pkgver = {pkgver}-1",
            f"pkgdesc = {info.summary}",
            f"builddate = {now}",
            f"packager = {info.maintainer}",
            f"size = {_installed_size_kib(root) * 1024}",
            "arch = any",
            f"license = {info.license or 'custom'}",
        ] + [f"depend = {dep}" for dep in info.depends]
        (root / ".PKGINFO").write_text("\n".join(pkginfo) + "\n", encoding="utf-8")

        (root / ".PKGINFO").chmod(0o644)
        entries = sorted(p for p in root.rglob("*") if p.name != ".MTREE")
        (root / ".MTREE").write_bytes(_mtree(root, entries, now))
        (root / ".MTREE").chmod(0o644)

        tar_path = work / "pkg.tar"
        with tarfile.open(tar_path, "w", format=tarfile.GNU_FORMAT) as tar:
            def owner(ti: tarfile.TarInfo) -> tarfile.TarInfo:
                ti.uid = ti.gid = 0
                ti.uname = ti.gname = "root"
                ti.mtime = now
                return ti
            # A pacman a metaadatokat várja elöl
            for meta in (".PKGINFO", ".MTREE"):
                tar.add(root / meta, arcname=meta, filter=owner)
            for path in sorted(root.iterdir()):
                if path.name not in (".PKGINFO", ".MTREE"):
                    tar.add(path, arcname=path.name, filter=owner)

        target = out_dir / f"{info.slug}-{pkgver}-1-any.pkg.tar.zst"
        _run(["zstd", "-q", "-19", "-f", str(tar_path), "-o", str(target)], log)

    # PKGBUILD mellé – ha Archon szeretnéd a makepkg-gal is felépíteni
    depends = " ".join(f"'{d}'" for d in info.depends)
    pkgbuild = (
        "# PyStudio Mini által készítve – Archon: makepkg -si\n"
        f"pkgname={info.slug}\npkgver={pkgver}\npkgrel=1\n"
        f"pkgdesc='{info.summary.replace(chr(39), '')}'\narch=('any')\n"
        f"license=('{info.license or 'custom'}')\ndepends=({depends})\n\n"
        "package() {\n"
        f'  install -d "$pkgdir/usr/share/{info.slug}"\n'
        f'  cp -a "$startdir/src/." "$pkgdir/usr/share/{info.slug}/"\n'
        f'  install -Dm755 /dev/stdin "$pkgdir/usr/bin/{info.slug}" <<EOF\n'
        f'#!/usr/bin/env bash\nexec python3 /usr/share/{info.slug}/{info.entry} "\\$@"\nEOF\n'
        "}\n"
    )
    (out_dir / "PKGBUILD").write_text(pkgbuild, encoding="utf-8")
    log(f"PKGBUILD is készült: {out_dir / 'PKGBUILD'}\n")
    return target


# -------------------------------------------------------------- Flatpak

FLATPAK_RUNTIME = ("org.kde.Platform", "org.kde.Sdk", "6.8")
FLATPAK_BASE = ("io.qt.PySide.BaseApp", "6.8")


def flatpak_manifest(info: PackageInfo, staged: Path, pip_packages: list[str]) -> dict:
    app_id = info.flatpak_id
    modules = []
    if pip_packages:
        modules.append({
            "name": "python-deps",
            "buildsystem": "simple",
            # Egyszerűsítés: a pip a Flathub-os építéshez offline forrásokat kérne;
            # helyi építésnél a hálózat engedélyezve van
            "build-options": {"build-args": ["--share=network"]},
            "build-commands": [
                "pip3 install --prefix=/app --no-cache-dir " + " ".join(pip_packages)
            ],
        })
    modules.append({
        "name": info.slug,
        "buildsystem": "simple",
        "sources": [{"type": "dir", "path": str(staged)}],
        "build-commands": ["cp -a app/. /app/"],
    })
    return {
        "id": app_id,
        "runtime": FLATPAK_RUNTIME[0],
        "runtime-version": FLATPAK_RUNTIME[2],
        "sdk": FLATPAK_RUNTIME[1],
        "base": FLATPAK_BASE[0],
        "base-version": FLATPAK_BASE[1],
        "command": info.slug,
        "finish-args": [
            "--share=ipc", "--socket=wayland", "--socket=fallback-x11",
            "--device=dri", "--filesystem=home",
        ],
        "modules": modules,
    }


def build_flatpak(info: PackageInfo, log: Log, pip_packages: list[str] | None = None) -> Path:
    out_dir = Path(info.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    flatpak_dir = out_dir / "flatpak"
    if flatpak_dir.exists():
        shutil.rmtree(flatpak_dir)
    flatpak_dir.mkdir(parents=True)

    with tempfile.TemporaryDirectory(prefix="pystudio-flatpak-src-") as tmp:
        source = export_source(info, Path(tmp), log)
        staged = flatpak_dir / "staged"
        log("Fájlok összeállítása…\n")
        stage(info, source, staged / "app", log, prefix="/", app_id=info.flatpak_id)
        # A Flatpakban a program a /app alatt van
        launcher = staged / "app" / "bin" / info.slug
        launcher.write_text(_launcher(info, "/app"), encoding="utf-8")
        launcher.chmod(0o755)

    manifest = flatpak_manifest(info, staged, pip_packages or [])
    manifest_path = flatpak_dir / f"{info.flatpak_id}.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    log(f"Flatpak jegyzék (manifest): {manifest_path}\n")

    if shutil.which("flatpak-builder") is None:
        raise BuildError(
            "A jegyzék elkészült, de az építéshez kell a flatpak-builder:\n"
            "  sudo apt install flatpak-builder\n"
            f"Kézi építés:\n  flatpak-builder --user --install-deps-from=flathub "
            f"--force-clean --repo={flatpak_dir / 'repo'} {flatpak_dir / 'build'} {manifest_path}"
        )
    log("Figyelem: az első építés letölti a KDE- és PySide-futtatókörnyezetet (~1–2 GB).\n")
    _run([
        "flatpak-builder", "--user", "--install-deps-from=flathub", "--force-clean",
        f"--repo={flatpak_dir / 'repo'}", str(flatpak_dir / "build"), str(manifest_path),
    ], log)
    target = out_dir / f"{info.slug}.flatpak"
    _run(["flatpak", "build-bundle", str(flatpak_dir / "repo"), str(target), info.flatpak_id], log)
    return target


BUILDERS = {"deb": build_deb, "rpm": build_rpm, "arch": build_arch, "flatpak": build_flatpak}

# Telepítő parancs a kész csomaghoz
INSTALL_HINTS = {
    "deb": "sudo apt install {path}",
    "rpm": "sudo dnf install {path}   (Fedora)  /  sudo zypper install {path}   (openSUSE)",
    "arch": "sudo pacman -U {path}",
    "flatpak": "flatpak install --user {path}",
}
