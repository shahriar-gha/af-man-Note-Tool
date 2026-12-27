"""Pictures made with af-man itself.

    render.py icon OUT.png          the app icon
    render.py window OUT.png        the window with a sample page
"""
import importlib.machinery
import importlib.util
import sys
import tempfile
from pathlib import Path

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


def main(what, out):
    app = af.QApplication([])
    app.setStyle("Fusion")
    if what == "icon":
        pm = af.logo_pixmap(1024)
    else:
        if af.MAC:
            af.mac_fonts()
        font = af.QFont()
        font.setFamilies(af.UI_FONTS)
        font.setPointSizeF(13 if af.MAC else 10)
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


main(*sys.argv[1:])
