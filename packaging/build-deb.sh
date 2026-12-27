#!/bin/bash
# Builds dist/af-man_<version>_all.deb.
set -euo pipefail
cd "$(dirname "$0")/.."
version=$(sed -n 's/^Version: //p' packaging/control)
root=build/deb
rm -rf "$root"
install -d -m 755 "$root" "$root/DEBIAN" "$root/usr" "$root/usr/bin" dist
install -m 644 packaging/control "$root/DEBIAN/control"
install -m 755 af-man "$root/usr/bin/af-man"
dpkg-deb --build --root-owner-group -Zxz "$root" "dist/af-man_${version}_all.deb"
