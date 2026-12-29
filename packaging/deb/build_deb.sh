#!/usr/bin/env bash
# PyStudio Mini – .deb csomag készítése (a Pénzügyi Napló build_deb.sh mintájára).
#
# Futtatás: bash packaging/deb/build_deb.sh   (vagy a Build and Backup programból)
# Kimenet:  build/pystudio-mini.deb  és a "==> Built:" sor
# Telepítés: sudo apt install ./build/pystudio-mini.deb
#
# A csomag a RENDSZER PySide6-ját használja (python3-pyside6.* Debian-csomagok),
# nem a fejlesztői .venv pip-es PySide6-ját.
set -euo pipefail

APP_NAME="pystudio-mini"

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BUILD_DIR="$ROOT_DIR/build"

CONTROL_TEMPLATE="$ROOT_DIR/packaging/deb/control.in"
DESKTOP_FILE="$ROOT_DIR/packaging/deb/pystudio-mini.desktop"
APP_ICON="$ROOT_DIR/icons/pystudio-mini.svg"

# A verzió a git-tagből jön (legutóbbi vX.Y.Z tag + azóta készült commitok: 0.16.0+3),
# nem kézzel emelt szám – lásd version_info.py és CLAUDE.md.
VERSION="$(cd "$ROOT_DIR" && python3 version_info.py)" || {
  echo "HIBA: nincs v<szám> tag (pl. git tag v0.16.0) – a verzió nem számolható" >&2
  exit 1
}

# --- Ruff: a Debianban nincs csomagja, ezért a bináris a csomagba kerül -------
# Keresési sorrend: RUFF_BIN környezeti változó → a projekt .venv-je → PATH →
# ~/.local/bin/ruff (pipx). A Ruff egyetlen, önálló bináris (MIT licenc), ezért a
# csomag ilyenkor architektúrafüggő (pl. amd64). Ha nincs Ruff, a csomag "all"
# marad, és a program a gépen telepített Ruffot keresi.
RUFF_SRC=""
for candidate in "${RUFF_BIN:-}" "$ROOT_DIR/.venv/bin/ruff" "$(command -v ruff || true)" "$HOME/.local/bin/ruff"; do
  if [ -n "$candidate" ] && [ -x "$candidate" ]; then
    RUFF_SRC="$(readlink -f "$candidate")"
    break
  fi
done
if [ -n "$RUFF_SRC" ] && RUFF_VERSION="$("$RUFF_SRC" --version 2>/dev/null)"; then
  ARCH="$(dpkg --print-architecture)"
else
  RUFF_SRC=""
  ARCH="all"
fi

PKG_DIR="$BUILD_DIR/${APP_NAME}_${VERSION}_${ARCH}"

# A végleges kimeneti .deb fájl -- MINDIG fix nevű, verziószám nélkül,
# hogy a telepítő parancs soha ne változzon.
DEB_FILE="$BUILD_DIR/${APP_NAME}.deb"

echo "==> Root: $ROOT_DIR"
echo "==> Version: $VERSION"
echo "==> Package dir: $PKG_DIR"
echo "==> Output deb: $DEB_FILE"
if [ -n "$RUFF_SRC" ]; then
  echo "==> Ruff a csomagba: $RUFF_VERSION ($RUFF_SRC)"
else
  echo "==> FIGYELEM: nem találtam Ruffot – a csomag nélküle készül (a gépen telepített Ruffot használja)" >&2
fi

for required in "$CONTROL_TEMPLATE" "$DESKTOP_FILE" "$APP_ICON"; do
  if [ ! -f "$required" ]; then
    echo "HIBA: hiányzik: $required" >&2
    exit 1
  fi
done

rm -rf "$PKG_DIR"

mkdir -p "$PKG_DIR/DEBIAN"
mkdir -p "$PKG_DIR/usr/share/$APP_NAME"
mkdir -p "$PKG_DIR/usr/bin"
mkdir -p "$PKG_DIR/usr/share/applications"
mkdir -p "$PKG_DIR/usr/share/icons/hicolor/scalable/apps"

sed -e "s/@VERSION@/$VERSION/g" -e "s/@ARCH@/$ARCH/g" "$CONTROL_TEMPLATE" > "$PKG_DIR/DEBIAN/control"

# Csak a futáshoz szükséges fájlok kerülnek a csomagba (engedélyező lista).
# Minden más - fejlesztői fájlok (.venv, requirements.txt, readme.md,
# packaging/, build/ ...) - kimarad. Ha a program futás közben új
# gyökérszintű fájlt/mappát kezd használni, IDE kell felvenni.
PACKAGE_CONTENT=(
  "main.py"
  "app_version.py"
  "version_info.py"
  "ui"
  "icons"
  "fonts"
)

for item in "${PACKAGE_CONTENT[@]}"; do
  if [ ! -e "$ROOT_DIR/$item" ]; then
    echo "HIBA: hiányzik a csomagolandó elem: $ROOT_DIR/$item" >&2
    exit 1
  fi
done

rsync -a \
  --exclude "__pycache__" \
  --exclude "*.pyc" \
  "${PACKAGE_CONTENT[@]/#/$ROOT_DIR/}" "$PKG_DIR/usr/share/$APP_NAME/"

# A telepítettnek nincs .git mappája: a kiszámolt verzió a csomagba íródik (version_info.py olvassa)
printf 'VERSION = "%s"\n' "$VERSION" > "$PKG_DIR/usr/share/$APP_NAME/_build_version.py"

# Ruff: /usr/lib/pystudio-mini/ruff (ui/linter.py: ruff_command() utolsó lehetősége)
if [ -n "$RUFF_SRC" ]; then
  mkdir -p "$PKG_DIR/usr/lib/$APP_NAME" "$PKG_DIR/usr/share/doc/$APP_NAME"
  cp "$RUFF_SRC" "$PKG_DIR/usr/lib/$APP_NAME/ruff"
  # A licenc a pip / pipx telepítés mellől (ha megtalálható)
  ruff_license="$(find "$(dirname "$RUFF_SRC")/.." -path "*ruff-*.dist-info/licenses/LICENSE" 2>/dev/null | head -n 1)"
  if [ -n "$ruff_license" ]; then
    cp "$ruff_license" "$PKG_DIR/usr/share/doc/$APP_NAME/ruff-LICENSE"
  fi
fi

cp "$DESKTOP_FILE" "$PKG_DIR/usr/share/applications/$APP_NAME.desktop"
cp "$APP_ICON" "$PKG_DIR/usr/share/icons/hicolor/scalable/apps/$APP_NAME.svg"

# MEGJEGYZÉS: ez a csomag tudatosan NEM tartalmaz APT szoftverforrást.
# A telepítés helyi .deb-ből történik (pl. a Build and Backup programmal):
#   sudo apt install ./build/pystudio-mini.deb

# Indító: a parancssori argumentumok (fájl / mappa) relatív útvonalai is
# működjenek, ezért NEM váltunk mappát, hanem teljes úttal indítunk.
cat > "$PKG_DIR/usr/bin/$APP_NAME" <<EOF_BIN
#!/usr/bin/env bash
exec python3 /usr/share/$APP_NAME/main.py "\$@"
EOF_BIN

find "$PKG_DIR" -type d -exec chmod 755 {} \;
find "$PKG_DIR" -type f -exec chmod 644 {} \;
chmod 755 "$PKG_DIR/DEBIAN"
chmod 644 "$PKG_DIR/DEBIAN/control"
chmod +x "$PKG_DIR/usr/bin/$APP_NAME"
if [ -n "$RUFF_SRC" ]; then
  chmod 755 "$PKG_DIR/usr/lib/$APP_NAME/ruff"
fi

dpkg-deb --root-owner-group -Zgzip --build "$PKG_DIR" "$DEB_FILE"

echo "==> Built: $DEB_FILE"
