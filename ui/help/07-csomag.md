# Csomagkészítés

## Csomag a projektből

**Futtatás → Csomag készítése a projektből…**: formátumválasztó (deb / rpm / Arch /
Flatpak), majd varázsló: adatok → függőségek → tartalom → összegzés → készítés.
A forrás lehet a munkamappa vagy egy git-ág commitolt állapota; deb-nél a projekt saját
`build_deb.sh`-ja is választható.

Szükséges eszközök: deb – `dpkg-deb`; rpm – `sudo apt install rpm`; Arch – `zstd`;
Flatpak – `sudo apt install flatpak-builder`.

## Build and Backup

Futtatás menü / eszköztár: a külön **Build and Backup** programot indítja.

## A PyStudio Mini saját csomagja

`bash packaging/deb/build_deb.sh` → `build/pystudio-mini.deb`, telepítés:
`sudo apt install ./build/pystudio-mini.deb`. A csomag a rendszer PySide6-ját használja.
