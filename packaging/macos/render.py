"""render.py OUT.png: a picture of af-man's window with a sample page."""
import importlib.machinery
import importlib.util
import sys
import tempfile
from pathlib import Path

from PyQt6.QtGui import QFontInfo

sys.dont_write_bytecode = True
script = Path(__file__).resolve().parents[2] / "af-man"
loader = importlib.machinery.SourceFileLoader("afman", str(script))
af = importlib.util.module_from_spec(importlib.util.spec_from_loader("afman", loader))
loader.exec_module(af)

SAMPLE = {"groups": [{"name": "Linux", "sections": [{"name": "Files", "tabs": [{
    "name": "commands", "formatted": "\n".join([
        "<left><term>\u00a0cp:\u00a0</term> copies a file", "<left>Inline code: <code>cp a b</code>",
        "<box>", "cp -r source target", "ls -la", "</box>",
        "<term>\u00a0cp:\u00a0</term> \u06cc\u06a9 \u0641\u0627\u06cc\u0644 \u0631\u0627 \u06a9\u067e\u06cc \u0645\u06cc\u200c\u06a9\u0646\u062f"])}],
    "branches": [{"name": "Links", "tabs": []}]}]}]}


def main(out):
    app = af.QApplication([])
    app.setStyle("Fusion")
    if af.MAC:
        af.mac_fonts()
    font = af.QFont()
    font.setFamilies(af.UI_FONTS)
    font.setPointSizeF(10)
    app.setFont(font)
    af.write_arrow_icons()
    app.setStyleSheet(af.themed(af.QSS))
    with tempfile.TemporaryDirectory() as tmp:
        store = af.Store(Path(tmp) / "sample.json")
        af.import_data(store, SAMPLE, [])
        win = af.MainWindow(store)
        win.show()
        for _ in range(20):
            app.processEvents()
        pm = win.grab()
    if pm.isNull() or not pm.save(out):
        sys.exit(f"{out} was not written")
    print(out, pm.width(), pm.height())
    # sizes in pixels, as a note on the workflow run's page
    px = {name: QFontInfo(f).pixelSize() for name, f in (
        ("page", win.view.document().defaultFont()), ("sidebar", win.tree.font()), ("tabs", win.tabs.font()))}
    print(f"::notice title=Window::{win.width()}x{win.height()} ratio {pm.devicePixelRatio()} text {px} "
          f"font box {win.font_box.currentText()!r}")


main(*sys.argv[1:])
