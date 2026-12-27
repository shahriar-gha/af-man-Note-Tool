#!/bin/bash
# Builds dist/af-man_<version>_macos_<arch>.dmg. Runs on macOS only, with
# PyQt6, pyinstaller and pillow installed for `python`.
set -euo pipefail
cd "$(dirname "$0")/../.."
version=$(sed -n 's/^Version: //p' packaging/control)
arch=$(uname -m)

rm -rf build dist
mkdir -p build
QT_QPA_PLATFORM=offscreen python packaging/macos/render.py icon build/icon.png
pyinstaller --noconfirm --windowed --name af-man --icon "$PWD/build/icon.png" \
    --osx-bundle-identifier io.github.shahriar-gha.af-man --specpath build af-man

app=dist/af-man.app
plutil -replace CFBundleShortVersionString -string "$version" "$app/Contents/Info.plist"
plutil -replace CFBundleVersion -string "$version" "$app/Contents/Info.plist"
codesign --force --deep --sign - "$app"      # ad hoc: the plist changed after PyInstaller signed it
codesign --verify --deep --strict "$app"

mkdir build/dmg
cp -R "$app" build/dmg/
ln -s /Applications build/dmg/Applications
dmg="dist/af-man_${version}_macos_${arch}.dmg"
for try in 1 2 3; do        # hdiutil now and then finds the disk image busy
    hdiutil create -volname af-man -srcfolder build/dmg -format UDZO -ov "$dmg" && break
    [ "$try" = 3 ] && exit 1
    sleep 5
done
echo "$dmg"
