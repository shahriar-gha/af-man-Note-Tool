# af-man

A graphical notebook for commands and technical notes. Pages read like a
manual: a term followed by its description.

## Features

- Notes in a tree of groups, sections and branches, each with its own pages (tabs)
- Rich text: fonts, sizes, colours, bold, alignment and a format painter
- Code boxes and inline code, with your own word highlighting
- Pictures inside the pages
- Search in all pages, or in entry titles only
- JSON export and import
- Adjustable colour theme
- Right-to-left and left-to-right text
- Each notebook is one JSON file, kept in any directory

## Install (Debian, Ubuntu and derivatives)

Download the `.deb` file from the Releases page, then:

```bash
sudo apt install ./af-man_1.0.0_all.deb
```

Installation was tested on Ubuntu 24.04 and 26.04, and on Debian 12 and 13.

### Verify the download

Download `SHA256SUMS`, `SHA256SUMS.asc` and `af-man-public-key.asc` from the
same release:

```bash
gpg --import af-man-public-key.asc
gpg --verify SHA256SUMS.asc SHA256SUMS
sha256sum -c SHA256SUMS
```

The key's fingerprint must be:

```
2C89 AFB0 36EC 5031 5C45  4689 F7A2 4377 8506 9DC3
```

## Usage

```bash
af-man notes.json   # open a notebook, or start a new one
af-man              # read all your notebooks together (read-only)
```

A new notebook is written to its file on the first save (Ctrl+S). That save also
puts a link to it into `~/.af-man-library`, which is what `af-man` without a
file name shows.

## Run from source

Needs Python 3 and PyQt6 with Qt's SVG plugin:

```bash
sudo apt install python3-pyqt6 qt6-svg-plugins fonts-noto-core
./af-man notes.json
```

On older releases (Ubuntu 24.04, Debian 12) replace `qt6-svg-plugins` with `libqt6svg6`.

## Tests

```bash
python3 test_af_man.py
```

## Build the package

```bash
mkdir -p build/af-man/DEBIAN build/af-man/usr/bin
install -m 644 packaging/control build/af-man/DEBIAN/control
install -m 755 af-man build/af-man/usr/bin/af-man
dpkg-deb --build --root-owner-group build/af-man af-man_1.0.0_all.deb
```
