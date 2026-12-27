"""Tests for af-man: one notebook per file, written by the disk alone (2026-11-02).

    python3 test_af_man.py

Offscreen, no window. The app's settings and cache go to a temporary
directory, removed at the end: the real ~/.config/af-man and ~/.cache/af-man
are never touched. AF_MAN=path tests another copy of the script (a
deliberately broken one, to see a test fail).
"""

import atexit
import base64
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

# Before PyQt6 and af-man are loaded: both read these once. The subprocesses
# below inherit them.
_SCRATCH = tempfile.mkdtemp(prefix="af-man-test-")
atexit.register(shutil.rmtree, _SCRATCH, ignore_errors=True)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["XDG_CONFIG_HOME"] = os.path.join(_SCRATCH, "config")
os.environ["XDG_CACHE_HOME"] = os.path.join(_SCRATCH, "cache")
os.environ["AF_MAN_LIBRARY"] = os.path.join(_SCRATCH, "library")
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
sys.dont_write_bytecode = True

from PyQt6.QtCore import QBuffer, QEvent, QIODevice, QTimer, QUrl  # noqa: E402
from PyQt6.QtGui import QColor, QImage, QShortcut, QTextCursor, QTextDocument  # noqa: E402
from PyQt6.QtWidgets import QApplication, QLineEdit, QMessageBox  # noqa: E402

AF_MAN = os.environ.get("AF_MAN", str(Path(__file__).resolve().with_name("af-man")))

_loader = importlib.machinery.SourceFileLoader("afman", AF_MAN)
af = importlib.util.module_from_spec(importlib.util.spec_from_loader("afman", _loader))
_loader.exec_module(af)

app = QApplication.instance() or QApplication([])
SAVE, NO, CANCEL, OK = (QMessageBox.StandardButton.Save, QMessageBox.StandardButton.Discard,
                        QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Ok)


def png(w, h, color="#336699"):
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor(color))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return buf.data().data()


def hashed(data, suffix=".png"):
    return hashlib.sha1(data).hexdigest()[:16] + suffix


def notebook(html="<p>one</p>"):
    return {"version": 3, "images": {}, "groups": [{
        "id": "g1", "name": "G", "pages": [], "sections": [{
            "id": "s1", "name": "S", "pages": [{"id": "p1", "name": "P1", "html": html},
                                               {"id": "p2", "name": "P2", "html": "<p>two</p>"}],
            "branches": [{"id": "b1", "name": "B", "pages": []}]}]}]}


def press(button):
    return lambda box: box.button(button).click()


def titles(*texts):
    """The titles of the message boxes a test expects: Qt shows none on macOS."""
    return [""] * len(texts) if af.MAC else list(texts)


class Answerer:
    """Answers the dialogs that come up, one answer each, in order. A dialog no
    answer was given for is recorded and closed, and so is one still up 3 s
    after its answer: a test fails instead of hanging."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.seen, self.unexpected, self.stuck = [], [], []
        self.current, self.since = None, 0.0
        self.timer = QTimer()
        self.timer.timeout.connect(self.poll)
        self.timer.start(100)

    def poll(self):
        dlg = QApplication.activeModalWidget()
        if dlg is None:
            return
        if dlg is self.current:
            if time.monotonic() - self.since > 3:
                self.stuck.append(dlg.windowTitle())
                dlg.reject()
            return
        self.current, self.since = dlg, time.monotonic()
        self.seen.append(dlg.windowTitle())
        if self.answers:
            # From a timer of its own: an answer that opens another dialog (a
            # question inside QFileDialog.accept) would otherwise block poll(),
            # which Qt does not run again while it is still running.
            QTimer.singleShot(0, lambda act=self.answers.pop(0): act(dlg))
        else:
            self.unexpected.append(dlg.windowTitle())
            dlg.reject()

    def stop(self):
        self.timer.stop()
        return self


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()       # macOS: /var is a link
        af.CONFIG_FILE.unlink(missing_ok=True)
        shutil.rmtree(af.LIBRARY_DIR, ignore_errors=True)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, data, name="n.json"):
        p = self.tmp / name
        p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return p

    def window(self, path):
        win = af.MainWindow(af.Store(path))
        win.show()
        self.addCleanup(self.force_close, win)
        return win

    @staticmethod
    def force_close(win):
        """A test's leftover window, closed without the question."""
        win.view.document().setModified(False)
        win.store.modified = False
        win.close()

    @staticmethod
    def read(path):
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def type_into_page(win, text):
        cur = win.view.textCursor()
        cur.movePosition(QTextCursor.MoveOperation.End)
        cur.insertText(text)


class OneFilePerNotebook(Base):
    def test_a_new_file_opens_empty_and_is_written_on_save(self):
        p = self.tmp / "notes.json"
        win = self.window(p)
        self.assertEqual(win.store.groups, [])
        self.assertIs(win.stack.currentWidget(), win.empty)
        self.assertFalse(win.save_btn.isEnabled(), "nothing to save yet")
        win._ask_name = lambda *a, **k: "G1"
        win.new_group()
        self.assertFalse(p.exists(), "a change alone writes nothing")
        self.assertTrue(win.save_btn.isEnabled())
        self.assertTrue(win.isWindowModified())
        self.assertTrue(win.save_file())
        data = self.read(p)
        self.assertEqual(data["version"], 3)
        self.assertEqual([g["name"] for g in data["groups"]], ["G1"])
        self.assertFalse(win.save_btn.isEnabled())
        self.assertFalse(win.isWindowModified())

    def test_a_second_file_opens_empty_too(self):
        a = af.Store(self.tmp / "a.json")
        a.groups.append({"id": "g", "name": "A's group", "pages": [], "sections": []})
        a.save()
        (self.tmp / "elsewhere").mkdir()
        b = af.Store(self.tmp / "elsewhere" / "FILE02")
        self.assertEqual(b.groups, [])
        self.assertFalse(b.modified)
        self.assertFalse((self.tmp / "elsewhere" / "FILE02").exists())

    def test_an_empty_file_opens_as_an_empty_notebook(self):
        p = self.tmp / "touched.json"
        p.write_bytes(b"")
        self.assertEqual(af.Store(p).groups, [])
        self.assertEqual(p.read_bytes(), b"")

    def test_an_existing_notebook_is_read_and_not_rewritten(self):
        p = self.write(notebook())
        before = p.read_bytes()
        store = af.Store(p)
        self.assertEqual(store.groups, notebook()["groups"])
        self.assertFalse(store.modified)
        self.assertEqual(p.read_bytes(), before)

    def test_a_file_that_is_not_a_notebook_is_refused_and_left_alone(self):
        foreign = {
            "json object": b'{"name": "x", "version": 1}',
            "groups not a list": b'{"groups": "x"}',
            "section without a name": b'{"groups": [{"id": "g", "name": "g", "sections": [{"id": "s", "pages": []}]}]}',
            "section without pages": b'{"groups": [{"id": "g", "name": "g", "sections": [{"id": "s", "name": "s"}]}]}',
            "page without html": b'{"groups": [{"id": "g", "name": "g", "sections": [], "pages": [{"id": "p", "name": "p"}]}]}',
            "images not a map": b'{"groups": [], "images": []}',
            "json list": b"[1, 2]",
            "text": b"hello\n",
            "binary": png(2, 2),
        }
        for i, (name, raw) in enumerate(foreign.items()):
            with self.subTest(name):
                p = self.tmp / f"f{i}.json"
                p.write_bytes(raw)
                with self.assertRaises(af.NotANotebook):
                    af.Store(p)
                self.assertEqual(p.read_bytes(), raw)
                self.assertFalse((self.tmp / f"f{i}.json.bak").exists())


class SavingByTheDisk(Base):
    def test_a_change_reaches_the_file_only_by_the_disk(self):
        p = self.write(notebook())
        before = p.read_bytes()
        win = self.window(p)
        win._ask_name = lambda *a, **k: "Renamed"
        win.rename_group("g1")
        self.assertEqual(p.read_bytes(), before)
        self.assertTrue(win.save_btn.isEnabled())
        self.assertTrue(win.isWindowModified())
        win.save_file()
        self.assertEqual(self.read(p)["groups"][0]["name"], "Renamed")
        self.assertEqual(json.loads((self.tmp / "n.json.bak").read_bytes()), json.loads(before))
        self.assertFalse(win.save_btn.isEnabled())

    def test_ctrl_s_is_the_disk(self):
        p = self.write(notebook())
        win = self.window(p)
        win._ask_name = lambda *a, **k: "Renamed"
        win.rename_group("g1")
        (shortcut,) = [s for s in win.findChildren(QShortcut) if s.key().toString() == "Ctrl+S"]
        shortcut.activated.emit()
        self.assertEqual(self.read(p)["groups"][0]["name"], "Renamed")

    def test_page_edits_stay_in_the_notebook_until_saved(self):
        p = self.write(notebook())
        before = p.read_bytes()
        win = self.window(p)
        win.set_section("s1", select_pid="p1")
        win.toggle_edit()
        self.type_into_page(win, " more")
        self.assertTrue(win.save_btn.isEnabled())
        ans = Answerer()
        win.toggle_edit()                       # leaving edit mode asks nothing
        ans.stop()
        self.assertEqual(ans.seen, [])
        self.assertFalse(win.editing)
        self.assertIn("more", win.store.page("s1", "p1")["html"])
        self.assertEqual(p.read_bytes(), before)
        win.save_file()
        self.assertIn("more", self.read(p)["groups"][0]["sections"][0]["pages"][0]["html"])

    def test_the_disk_takes_the_page_being_edited_too(self):
        p = self.write(notebook())
        win = self.window(p)
        win.set_section("s1", select_pid="p1")
        win.toggle_edit()
        self.type_into_page(win, " typed")
        win.save_file()
        self.assertTrue(win.editing, "saving does not end editing")
        self.assertIn("typed", self.read(p)["groups"][0]["sections"][0]["pages"][0]["html"])
        self.assertFalse(win.save_btn.isEnabled())

    def test_folding_the_tree_is_no_change(self):
        p = self.write(notebook())
        win = self.window(p)
        win._item_of("g", "g1").setExpanded(False)
        self.assertFalse(win.store.modified)
        self.assertFalse(win.save_btn.isEnabled())
        win._ask_name = lambda *a, **k: "Renamed"     # kept with the next real save
        win.rename_group("g1")
        win.save_file()
        self.assertTrue(self.read(p)["groups"][0]["collapsed"])

    def test_deleting_another_page_keeps_the_open_pages_edits(self):
        p = self.write(notebook())
        win = self.window(p)
        win.set_section("s1", select_pid="p1")
        win.toggle_edit()
        self.type_into_page(win, " edited")
        win._confirm = lambda *a, **k: True
        win.delete_page("p2")
        self.assertIn("edited", win.store.page("s1", "p1")["html"])

    def test_a_failed_write_leaves_the_file_as_it_was(self):
        p = self.write(notebook())
        before = p.read_bytes()
        (self.tmp / "n.json.tmp").mkdir()          # the .tmp cannot be written
        store = af.Store(p)
        store.groups[0]["name"] = "changed"
        store.modified = True
        with self.assertRaises(OSError):
            store.save()
        self.assertEqual(p.read_bytes(), before)
        self.assertTrue(store.modified)


class ClosingAsks(Base):
    def changed_window(self):
        p = self.write(notebook())
        before = p.read_bytes()
        win = self.window(p)
        win._ask_name = lambda *a, **k: "Renamed"
        win.rename_group("g1")
        return p, before, win

    def test_nothing_to_save_closes_without_asking(self):
        win = self.window(self.write(notebook()))
        ans = Answerer()
        closed = win.close()
        ans.stop()
        self.assertTrue(closed)
        self.assertEqual(ans.seen, [])

    def test_save_writes_and_closes(self):
        p, _, win = self.changed_window()
        ans = Answerer(press(SAVE))
        closed = win.close()
        ans.stop()
        self.assertEqual(ans.seen, titles("Unsaved changes"))
        self.assertTrue(closed)
        self.assertEqual(self.read(p)["groups"][0]["name"], "Renamed")

    def test_no_drops_the_changes_and_closes(self):
        p, before, win = self.changed_window()
        ans = Answerer(press(NO))
        closed = win.close()
        ans.stop()
        self.assertEqual(ans.seen, titles("Unsaved changes"))
        self.assertTrue(closed)
        self.assertEqual(p.read_bytes(), before)

    def test_cancel_keeps_the_window_and_the_changes(self):
        p, before, win = self.changed_window()
        ans = Answerer(press(CANCEL))
        closed = win.close()
        ans.stop()
        self.assertEqual(ans.seen, titles("Unsaved changes"))
        self.assertFalse(closed)
        self.assertTrue(win.isVisible())
        self.assertTrue(win.store.modified)
        self.assertEqual(p.read_bytes(), before)

    def test_text_typed_into_a_page_counts(self):
        p = self.write(notebook())
        win = self.window(p)
        win.set_section("s1", select_pid="p1")
        win.toggle_edit()
        self.type_into_page(win, " unsaved words")
        ans = Answerer(press(SAVE))
        closed = win.close()
        ans.stop()
        self.assertEqual(ans.seen, titles("Unsaved changes"))
        self.assertTrue(closed)
        self.assertIn("unsaved words", self.read(p)["groups"][0]["sections"][0]["pages"][0]["html"])

    def test_a_save_that_fails_does_not_close(self):
        p, before, win = self.changed_window()
        os.chmod(self.tmp, 0o500)                 # the folder takes no new file
        try:
            ans = Answerer(press(SAVE), press(OK))
            closed = win.close()
            ans.stop()
        finally:
            os.chmod(self.tmp, 0o700)
        self.assertEqual(ans.seen, titles("Unsaved changes", "Not saved"))
        self.assertFalse(closed)
        self.assertTrue(win.store.modified)
        self.assertEqual(p.read_bytes(), before)



class Export(Base):
    def test_export_keeps_the_whole_tree_and_leaves_the_notebook_alone(self):
        img = png(3, 3)
        nb = notebook(f'<p>یک خط</p><p><img src="images/{hashed(img)}" /></p>')
        nb["groups"][0]["pages"] = [{"id": "gp", "name": "GP", "html": "<p>group page</p>"}]
        nb["groups"][0]["sections"][0]["branches"][0]["pages"] = [{"id": "bp", "name": "BP", "html": "<p>branch</p>"}]
        nb["groups"].append({"id": "g2", "name": "Empty", "pages": [], "sections": []})
        nb["images"] = {hashed(img): base64.b64encode(img).decode()}
        p = self.write(nb)
        before = p.read_bytes()
        win = self.window(p)
        win.show_page("p2")
        win.toggle_edit()
        self.type_into_page(win, " typed")                  # still in the editor: exported too
        target = self.tmp / "out"
        from unittest import mock
        with mock.patch.object(af.QFileDialog, "getSaveFileName", return_value=(str(target), "")):
            self.assertTrue(win.export_json())
        d = self.read(self.tmp / "out.json")
        self.assertEqual(p.read_bytes(), before, "the notebook file is not touched")
        self.assertEqual([g["name"] for g in d["groups"]], ["G", "Empty"])
        g = d["groups"][0]
        self.assertEqual([t["name"] for t in g["tabs"]], ["GP"])
        sec = g["sections"][0]
        self.assertEqual((sec["name"], [t["name"] for t in sec["tabs"]]), ("S", ["P1", "P2"]))
        self.assertEqual(sec["tabs"][0]["text"], f"یک خط\n[picture: {hashed(img)}]")
        self.assertEqual(sec["tabs"][1]["text"], "two typed")
        self.assertEqual(sec["tabs"][0]["html"], nb["groups"][0]["sections"][0]["pages"][0]["html"])
        br = sec["branches"][0]
        self.assertEqual((br["name"], [(t["name"], t["text"]) for t in br["tabs"]]), ("B", [("BP", "branch")]))
        self.assertEqual(d["groups"][1], {"id": "g2", "name": "Empty", "tabs": [], "sections": []})
        self.assertEqual(d["images"], nb["images"])

    def test_text_mode_is_names_and_texts_only(self):
        img = png(3, 3)
        nb = notebook(f'<p>یک خط</p><p><img src="images/{hashed(img)}" /></p>')
        nb["groups"][0]["sections"][0]["branches"][0]["pages"] = [{"id": "bp", "name": "BP", "html": "<p>branch</p>"}]
        nb["images"] = {hashed(img): base64.b64encode(img).decode()}
        p = self.write(nb)
        win = self.window(p)
        target = self.tmp / "t.json"
        from unittest import mock
        with mock.patch.object(af.QFileDialog, "getSaveFileName", return_value=(str(target), "")) as ask:
            self.assertTrue(win.export_json("text"))
        self.assertTrue(ask.call_args[0][2].endswith("n-text.json"))
        self.assertEqual(self.read(target), {"groups": [{
            "name": "G", "tabs": [], "sections": [{
                "name": "S", "tabs": [{"name": "P1", "text": f"یک خط\n[picture: {hashed(img)}]"},
                                      {"name": "P2", "text": "two"}],
                "branches": [{"name": "B", "tabs": [{"name": "BP", "text": "branch"}]}]}]}]})

    def test_the_export_menu_has_both_modes(self):
        win = self.window(self.write(notebook()))
        self.assertEqual([a.text().split("…")[0] for a in win.export_btn.menu().actions()], ["Text", "Text + format", "All"])

    def test_the_notebooks_own_file_is_refused(self):
        p = self.write(notebook())
        before = p.read_bytes()
        win = self.window(p)
        ans = Answerer(press(OK))
        from unittest import mock
        with mock.patch.object(af.QFileDialog, "getSaveFileName", return_value=(str(p), "")):
            self.assertFalse(win.export_json())
        ans.stop()
        self.assertEqual(ans.seen, titles("Not exported"))
        self.assertEqual(p.read_bytes(), before)



class Import(Base):
    def run_import(self, win, data, *answers):
        src = self.tmp / "in.json"
        src.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        ans = Answerer(*(answers or (press(OK),)))
        from unittest import mock
        with mock.patch.object(af.QFileDialog, "getOpenFileName", return_value=(str(src), "")):
            ok = win.import_json()
        ans.stop()
        return ok, ans

    def test_text_import_merges_by_name_and_replaces_nothing(self):
        p = self.write(notebook())
        before = p.read_bytes()
        win = self.window(p)
        ok, ans = self.run_import(win, {"groups": [
            {"name": "G", "tabs": [{"name": "GP", "text": "سلام\n= x + 1"}], "sections": [
                {"name": "S", "tabs": [{"name": "P1", "text": "one"},          # same: left out
                                       {"name": "P2", "text": "changed"},      # another text: added beside
                                       {"name": "P3", "text": "three"}],
                 "branches": [{"name": "B", "tabs": [{"name": "BP", "text": "branch"}]},
                              {"name": "B2"}]},
                {"name": "S2", "tabs": [{"name": "T", "text": ""}]}]},
            {"name": "New", "sections": [{"name": "NS", "branches": [{"name": "NB", "tabs": [{"name": "x", "text": "y"}]}]}]}]})
        self.assertTrue(ok)
        self.assertEqual(ans.seen, titles("Imported"))
        self.assertTrue(win.store.modified)
        self.assertEqual(p.read_bytes(), before, "only the disk writes the file")
        st = win.store
        self.assertEqual([g["name"] for g in st.groups], ["G", "New"])
        g = st.groups[0]
        self.assertEqual([(x["name"], af.page_text(x["html"])) for x in g["pages"]], [("GP", "سلام\n= x + 1")])
        doc = QTextDocument()
        doc.setHtml(g["pages"][0]["html"])
        self.assertEqual(af.block_direction(doc.begin().next()), af.Qt.LayoutDirection.LeftToRight)
        sec = g["sections"][0]
        self.assertEqual([(x["name"], af.page_text(x["html"])) for x in sec["pages"]],
                         [("P1", "one"), ("P2", "two"), ("P2", "changed"), ("P3", "three")])
        self.assertEqual([b["name"] for b in sec["branches"]], ["B", "B2"])
        self.assertEqual([(x["name"], af.page_text(x["html"])) for x in sec["branches"][0]["pages"]], [("BP", "branch")])
        self.assertEqual([s["name"] for s in g["sections"]], ["S", "S2"])
        self.assertEqual(g["sections"][1]["pages"][0]["html"], "")
        nb = st.groups[1]["sections"][0]["branches"][0]
        self.assertEqual((nb["name"], [x["name"] for x in nb["pages"]]), ("NB", ["x"]))
        self.assertTrue(af.is_notebook(st.data))
        ids = [x["id"] for x in st.holders] + [pg["id"] for x in st.holders for pg in x["pages"]]
        self.assertEqual(len(ids), len(set(ids)))
        # the tree shows them
        names = []
        it = af.QTreeWidgetItemIterator(win.tree)
        while it.value():
            names.append(it.value().text(0))
            it += 1
        self.assertEqual(names, ["G", "S", "B", "B2", "S2", "New", "NS", "NB"])

    def test_importing_its_own_text_export_adds_nothing(self):
        p = self.write(notebook("<p>one</p><p>two lines</p>"))
        win = self.window(p)
        ok, _ = self.run_import(win, af.export_data(win.store, mode="text"))
        self.assertTrue(ok)
        self.assertFalse(win.store.modified)

    def test_an_all_export_keeps_html_and_pictures(self):
        img = png(3, 3)
        src = notebook(f'<p><b>bold</b></p><p><img src="images/{hashed(img)}" /></p>')
        src["images"] = {hashed(img): base64.b64encode(img).decode()}
        exported = af.export_data(af.Store(self.write(src, "src.json")), mode="all")
        win = self.window(self.write({"version": 3, "images": {}, "groups": []}))
        ok, _ = self.run_import(win, exported)
        self.assertTrue(ok)
        page = win.store.groups[0]["sections"][0]["pages"][0]
        self.assertEqual(page["html"], src["groups"][0]["sections"][0]["pages"][0]["html"])
        self.assertEqual(win.store.images, src["images"])

    def test_text_plus_format_keeps_the_look_through_an_edit(self):
        formats = [af.new_code_format(2, "SQL")]
        src = self.write({"version": 3, "images": {}, "groups": [{"id": "g", "name": "G", "pages": [], "sections": [
            {"id": "s", "name": "S", "branches": [], "pages": [{"id": "p", "name": "P", "html": ""}]}]}]}, "src.json")
        store = af.Store(src)
        doc = QTextDocument()
        cur = QTextCursor(doc)
        cur.setBlockFormat(af.text_block_format(left=True))
        term = af._tag_format("term", "")
        cur.insertText("\u00a0SELECT\u00a0", term)
        cur.insertText("\tpicks <b> & more", af.QTextCharFormat())
        cur.insertBlock(af.code_box_format(), af.code_char_format())
        cur.block().setUserState(2)
        cur.insertText("SELECT *\u2028FROM t;", af.code_char_format())
        cur.insertBlock(af.text_block_format(), af.QTextCharFormat())
        cur.insertText("سلام ", af.QTextCharFormat())
        cur.insertText("رنگی", af._span_format('color="#ff6b6b" bg="#1f4d2b" size="16" italic'))
        cur.insertText(" و ", af.QTextCharFormat())
        cur.insertText("x()", af.code_char_format(inline=True))
        store.groups[0]["sections"][0]["pages"][0]["html"] = re.sub(r'<body style="[^"]*">', "<body>", doc.toHtml())
        data = af.export_data(store, mode="format", formats=formats)
        self.assertIn("markup_help", data)
        tab = data["groups"][0]["sections"][0]["tabs"][0]
        self.assertEqual(set(tab), {"name", "formatted"})
        mk = tab["formatted"]
        self.assertEqual(mk.split("\n"), [
            "<left><term>\u00a0SELECT\u00a0</term>\tpicks &lt;b> & more",
            '<box format="SQL">', "SELECT *", "FROM t;", "</box>",
            'سلام <span italic color="#ff6b6b" bg="#1f4d2b" size="16">رنگی</span> و <code>x()</code>'])
        tab["formatted"] = mk.replace("SELECT *", "SELECT id")      # an edit by hand
        win = self.window(self.write({"version": 3, "images": {}, "groups": []}))
        win.code_formats = formats
        ok, _ = Import.run_import(self, win, data)
        self.assertTrue(ok)
        page = win.store.groups[0]["sections"][0]["pages"][0]
        self.assertEqual(af.page_markup(page["html"], formats), tab["formatted"])
        d = QTextDocument()
        d.setHtml(page["html"])
        b = d.begin()
        self.assertTrue(af.is_left_aligned(b))
        self.assertTrue(af.is_title(b.begin().fragment().charFormat()))
        b = b.next()
        self.assertTrue(af.is_code_box(b))
        self.assertEqual(b.userState(), 2)
        self.assertEqual(b.text(), "SELECT id\u2028FROM t;")
        self.assertEqual(af.block_direction(b.next()), af.Qt.LayoutDirection.RightToLeft)
        # imported again: the same, left out
        ok, _ = Import.run_import(self, win, data)
        self.assertEqual(len(win.store.groups[0]["sections"][0]["pages"]), 1)

    def test_a_file_that_is_not_an_export_changes_nothing(self):
        p = self.write(notebook())
        win = self.window(p)
        before = json.dumps(win.store.data)
        for bad in ({"name": "x"}, {"groups": [{"tabs": []}]}, {"groups": [{"name": "G", "tabs": [{"name": "t", "text": 3}]}]},
                    {"groups": [{"name": "G", "sections": "S"}]}):
            ok, ans = self.run_import(win, bad)
            self.assertFalse(ok)
            self.assertEqual(ans.seen, titles("Not imported"))
        self.assertEqual(json.dumps(win.store.data), before)
        self.assertFalse(win.store.modified)


class Pictures(Base):
    def test_a_picture_is_kept_inside_the_file(self):
        p = self.tmp / "pics.json"
        win = self.window(p)
        names = iter(["G", "P"])
        win._ask_name = lambda *a, **k: next(names)
        win.new_group()
        win.new_page()
        self.assertTrue(win.editing)
        img = png(900, 300)
        win.view.insert_image(img, ".png")
        pasted = QImage(10, 10, QImage.Format.Format_RGB32)
        pasted.fill(QColor("#aa0000"))
        win.view.insert_image(pasted)                    # a paste: a QImage, no file
        win.save_file()
        data = self.read(p)
        html = data["groups"][0]["pages"][0]["html"]
        self.assertEqual(base64.b64decode(data["images"][hashed(img)]), img)
        self.assertIn(f'src="images/{hashed(img)}"', html)
        (other,) = set(data["images"]) - {hashed(img)}
        self.assertIn(f'src="images/{other}"', html)
        self.assertEqual(QImage.fromData(base64.b64decode(data["images"][other])).size().width(), 10)
        self.assertFalse((self.tmp / "images").exists(), "nothing beside the file")
        # shown from the file itself after reopening it
        view = af.ManView()
        view.store = af.Store(p)
        shown = view.loadResource(QTextDocument.ResourceType.ImageResource.value, QUrl(f"images/{hashed(img)}"))
        self.assertEqual((shown.width(), shown.height()), (900, 300))

    def test_pictures_no_page_shows_are_dropped_on_opening(self):
        used, unused = png(3, 3), png(4, 4, "#00ff00")
        nb = notebook(f'<p><img src="images/{hashed(used)}" /></p>')
        nb["images"] = {hashed(used): base64.b64encode(used).decode(), hashed(unused): base64.b64encode(unused).decode()}
        self.assertEqual(set(af.Store(self.write(nb)).images), {hashed(used)})


class Version2(Base):
    def make_v2(self, theme):
        d = self.tmp / "old"
        (d / "images").mkdir(parents=True)
        used, unused = png(5, 7), png(6, 6, "#ffffff")
        (d / "images" / hashed(used)).write_bytes(used)
        (d / "images" / hashed(unused)).write_bytes(unused)
        v2 = notebook(f'<p>a <img src="images/{hashed(used)}" width="5" height="7" /> b</p>')
        del v2["images"]
        v2.update(version=2, settings={"theme": theme})
        p = d / "af-man.json"
        p.write_text(json.dumps(v2, ensure_ascii=False), encoding="utf-8")
        return p, v2, used

    def test_version_2_becomes_version_3_on_save_with_its_pictures_inside(self):
        p, v2, used = self.make_v2({"hue": 11, "intensity": 20})
        before = p.read_bytes()
        store = af.Store(p)
        self.assertEqual(p.read_bytes(), before, "opening writes nothing")
        self.assertTrue(store.modified, "the conversion is a change to save")
        self.assertEqual(store.legacy_settings, {"theme": {"hue": 11, "intensity": 20}})
        store.save()
        data = self.read(p)
        self.assertEqual(data["version"], 3)
        self.assertNotIn("settings", data)
        self.assertEqual(data["groups"], v2["groups"])
        self.assertEqual(set(data["images"]), {hashed(used)})
        self.assertEqual(base64.b64decode(data["images"][hashed(used)]), used)
        self.assertEqual(json.loads((p.parent / "af-man.json.bak").read_text(encoding="utf-8")), v2)

    def test_the_theme_becomes_the_apps_once(self):
        p, _, _ = self.make_v2({"hue": 11, "intensity": 20})
        self.assertEqual(af.app_settings(af.Store(p)), {"theme": {"hue": 11, "intensity": 20}})
        self.assertEqual(json.loads(af.CONFIG_FILE.read_text()), {"theme": {"hue": 11, "intensity": 20}})
        v2 = notebook()
        del v2["images"]
        v2.update(version=2, settings={"theme": {"hue": 90, "intensity": 140}})
        q = self.write(v2, "q.json")
        self.assertEqual(af.app_settings(af.Store(q)), {"theme": {"hue": 11, "intensity": 20}})

    def test_a_new_notebook_does_not_touch_the_apps_settings(self):
        self.assertEqual(af.app_settings(af.Store(self.tmp / "new.json")), {})
        self.assertFalse(af.CONFIG_FILE.exists())


class ParagraphDirection(Base):
    def editing(self, html):
        win = self.window(self.write(notebook(html)))
        win.set_section("s1", select_pid="p1")
        win.toggle_edit()
        win.view.setFocus()
        win.view.moveCursor(QTextCursor.MoveOperation.End)
        return win

    def typed(self, win, text):
        # key events sent by hand: QTest's keyClicks aborts outside a QTest run
        from PyQt6.QtCore import QEvent, Qt
        from PyQt6.QtGui import QKeyEvent

        def key(k, t=""):
            for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
                app.sendEvent(win.view, QKeyEvent(kind, k, Qt.KeyboardModifier.NoModifier, t))
            app.processEvents()
        key(Qt.Key.Key_Return, "\r")
        for ch in text:
            key(Qt.Key.Key_unknown, ch)
        return win.view.textCursor().block()

    def test_the_page_does_not_jump_while_writing_in_a_scrolled_page(self):
        from PyQt6.QtCore import QMimeData
        for where in ("end", "middle"):
            for edit in ("enter", "turn", "paste"):
                with self.subTest(where=where, edit=edit):
                    win = self.editing("".join(f"<p>سطر {i}</p>" for i in range(200)))
                    win.resize(900, 600)
                    win.show()
                    app.processEvents()
                    view, bar = win.view, win.view.verticalScrollBar()
                    if where == "middle":
                        view.setTextCursor(QTextCursor(view.document().findBlockByNumber(100)))
                    view.ensureCursorVisible()
                    app.processEvents()
                    before = bar.value()
                    self.assertGreater(before, 500)
                    if edit == "paste":
                        mime = QMimeData()
                        mime.setText("abc")
                        view.insertFromMimeData(mime)
                    else:
                        self.typed(win, "= x" if edit == "turn" else "")
                    app.processEvents()
                    self.assertLess(abs(bar.value() - before), 200)
                    self.assertTrue(view.viewport().rect().contains(view.cursorRect().center()))
                    view.document().setModified(False)
                    win.hide()

    def test_a_latin_line_starting_with_a_sign_keeps_the_sign_first(self):
        from PyQt6.QtCore import Qt
        win = self.editing("<p>سلام دنیا</p>")
        block = self.typed(win, "= value")
        self.assertEqual(block.text(), "= value")
        self.assertEqual(block.blockFormat().layoutDirection(), Qt.LayoutDirection.LeftToRight)
        line = block.layout().lineAt(0)
        self.assertLess(line.cursorToX(0)[0], line.cursorToX(2)[0])     # "=" left of "v"
        self.assertEqual(win.view.document().firstBlock().blockFormat().layoutDirection(),
                         Qt.LayoutDirection.RightToLeft)

    def test_a_persian_sentence_starting_with_a_latin_word_stays_right_to_left(self):
        from PyQt6.QtCore import Qt
        win = self.editing("<p>one</p>")
        block = self.typed(win, "Python یک زبان است")
        self.assertEqual(block.blockFormat().layoutDirection(), Qt.LayoutDirection.RightToLeft)

    def test_undo_takes_the_direction_with_the_typing_and_redo_still_works(self):
        from PyQt6.QtCore import Qt
        win = self.editing("<p>سلام</p>")
        self.typed(win, "= x")
        doc = win.view.document()
        steps = 0
        while doc.isUndoAvailable() and steps < 10:
            doc.undo()
            steps += 1
            for b in (doc.firstBlock(), doc.lastBlock()):     # never a wrong direction between steps
                self.assertEqual(b.blockFormat().layoutDirection(), af.block_direction(b), b.text())
        self.assertEqual(doc.toPlainText(), "سلام")
        while doc.isRedoAvailable() and steps:
            doc.redo()
            steps -= 1
        self.assertEqual(doc.lastBlock().text(), "= x")
        self.assertEqual(doc.lastBlock().blockFormat().layoutDirection(), Qt.LayoutDirection.LeftToRight)

    def test_typed_letters_still_make_one_undo_step(self):
        from PyQt6.QtCore import QEvent, Qt
        from PyQt6.QtGui import QKeyEvent
        for html, words in (("<p>one</p>", " more words"), ("<p>سلام</p>", " دنیای خوب")):
            win = self.editing(html)
            doc = win.view.document()
            before = doc.availableUndoSteps()
            for ch in words:
                for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
                    app.sendEvent(win.view, QKeyEvent(kind, Qt.Key.Key_unknown, Qt.KeyboardModifier.NoModifier, ch))
            self.assertEqual(doc.availableUndoSteps() - before, 1)

    def test_the_direction_survives_saving_and_opening(self):
        from PyQt6.QtCore import Qt
        win = self.editing("<p>سلام</p>")
        self.typed(win, "= a + b")
        win.toggle_edit()
        win.save_file()
        again = self.window(win.store.path)
        again.set_section("s1", select_pid="p1")
        block = again.view.document().lastBlock()
        self.assertEqual(block.text(), "= a + b")
        self.assertEqual(block.blockFormat().layoutDirection(), Qt.LayoutDirection.LeftToRight)


BASH = {"id": 1, "name": "bash",
        "command": {"words": ["cp", "mv"], "style": {"color": "#ff0000", "bold": True}},
        "switch": {"words": ["-r"], "style": {"color": "#00ff00"}},
        "specific": {"words": ["sudo"], "style": {"background": "#0000ff", "italic": True}}}


class PasteKeepsBlocks(Base):
    """Copy in one page, paste in another: code boxes and left-aligned paragraphs stay."""

    def setUp(self):
        super().setUp()
        af.save_settings({"code_formats": [BASH], "code_format_last": 1})
        doc = QTextDocument()
        cur = QTextCursor(doc)
        cur.setBlockFormat(af.text_block_format())
        cur.insertText("سلام", af.QTextCharFormat())
        for text, state in (("cp -r a b\u2028mv x y", 1), ("SELECT 1", -1)):
            cur.insertBlock(af.code_box_format(), af.code_char_format())
            cur.insertText(text)
            cur.block().setUserState(state)
            cur.insertBlock(af.text_block_format(left=True), af.QTextCharFormat())
            cur.insertText("note", af.QTextCharFormat())
        book = notebook(re.sub(r'<body style="[^"]*">', "<body>", doc.toHtml()))
        book["groups"][0]["sections"][0]["pages"][1]["html"] = "<p></p>"
        self.win = self.window(self.write(book))

    def copy(self, first, last):
        """Copy blocks first..last of page 1, whole; opens page 2 for editing."""
        win = self.win
        win.set_section("s1", select_pid="p1")
        doc = win.view.document()
        a, b = doc.findBlockByNumber(first), doc.findBlockByNumber(last)
        cur = QTextCursor(doc)
        cur.setPosition(a.position())
        cur.setPosition(b.position() + b.length() - 1, QTextCursor.MoveMode.KeepAnchor)
        win.view.setTextCursor(cur)
        mime = win.view.createMimeDataFromSelection()
        win.set_section("s1", select_pid="p2")
        win.toggle_edit()
        return mime

    def blocks(self):
        app.processEvents()
        block, out = self.win.view.document().begin(), []
        while block.isValid():
            kind = "box" if af.is_code_box(block) else "left" if af.is_left_aligned(block) else "right"
            fmt = block.blockFormat()
            want = af.Qt.AlignmentFlag.AlignRight if kind == "right" else af.Qt.AlignmentFlag.AlignLeft
            self.assertEqual(fmt.alignment(), want | af.Qt.AlignmentFlag.AlignAbsolute, block.text())
            if kind != "right":       # drawn at the left edge as well
                self.assertLess(block.layout().lineAt(0).naturalTextRect().x(), 20, block.text())
            if kind == "box":
                self.assertEqual(fmt.layoutDirection(), af.Qt.LayoutDirection.LeftToRight)
            out.append((kind, block.text(), block.userState()))
            block = block.next()
        return out

    ALL = [("right", "سلام", -1), ("box", "cp -r a b\u2028mv x y", 1), ("left", "note", -1),
           ("box", "SELECT 1", -1), ("left", "note", -1)]

    def test_a_whole_page(self):
        self.win.view.insertFromMimeData(self.copy(0, 4))
        self.assertEqual(self.blocks(), self.ALL)
        self.win.save_file()
        self.win.set_section("s1", select_pid="p1")
        self.win.set_section("s1", select_pid="p2")
        self.assertEqual(self.blocks(), self.ALL)

    def test_through_the_clipboard_with_the_keys(self):
        from PyQt6.QtGui import QKeyEvent
        app.clipboard().setMimeData(self.copy(0, 4))
        self.win.view.setFocus()
        app.sendEvent(self.win.view, QKeyEvent(QEvent.Type.KeyPress, af.Qt.Key.Key_V,
                                               af.Qt.KeyboardModifier.ControlModifier, "\x16"))
        self.assertEqual(self.blocks(), self.ALL)

    def test_one_box_alone_and_a_left_paragraph_first(self):
        self.win.view.insertFromMimeData(self.copy(1, 1))
        self.assertEqual(self.blocks(), self.ALL[1:2])
        self.assertTrue(self.win.left_btn.isChecked())
        self.win.view.document().undo()
        self.assertEqual(self.win.view.document().toPlainText(), "")
        self.win.view.document().setModified(False)
        self.win.toggle_edit()
        self.win.view.document().setModified(False)
        mime = self.copy(2, 3)
        self.win.view.selectAll()
        self.win.view.insertFromMimeData(mime)
        self.assertEqual(self.blocks(), self.ALL[2:4])

    def test_into_a_line_with_text_the_line_keeps_its_own_kind(self):
        mime = self.copy(1, 1)
        self.win.view.insertPlainText("متن ")
        self.win.view.insertFromMimeData(mime)
        self.assertEqual([b[0] for b in self.blocks()], ["right"])

    def test_undo_and_redo_take_the_whole_paste(self):
        self.win.view.insertFromMimeData(self.copy(0, 4))
        doc = self.win.view.document()
        doc.undo()
        self.assertEqual(doc.toPlainText(), "")
        doc.redo()
        self.assertEqual([b[:2] for b in self.blocks()], [b[:2] for b in self.ALL])

    def test_the_left_button_repairs_a_box(self):
        self.win.view.insertFromMimeData(self.copy(1, 1))
        cur = self.win.view.textCursor()
        fmt = cur.blockFormat()
        fmt.clearProperty(af.QTextFormat.Property.BlockAlignment)
        fmt.clearProperty(af.QTextFormat.Property.LayoutDirection)
        cur.setBlockFormat(fmt)
        self.win._sync_format()
        self.assertTrue(self.win.left_btn.isEnabled())
        self.assertFalse(self.win.left_btn.isChecked())
        self.win.left_btn.click()
        self.assertEqual(self.blocks(), self.ALL[1:2])
        self.assertTrue(self.win.left_btn.isChecked())


class CodeBoxFormats(Base):
    def setUp(self):
        super().setUp()
        af.save_settings({"code_formats": [BASH], "code_format_last": 1})

    def with_box(self, text="sudo cp -r a b; cpx file.cp"):
        win = self.window(self.write(notebook()))
        win.set_section("s1", select_pid="p1")
        win.toggle_edit()
        cur = win.view.textCursor()
        cur.movePosition(QTextCursor.MoveOperation.End)
        win.view.setTextCursor(cur)
        win.toggle_code_box()
        win.view.textCursor().insertText(text)
        return win, win.view.textCursor().block()

    @staticmethod
    def painted(block):
        """(start, length, foreground, background) of what the highlighter laid over the block."""
        return sorted((r.start, r.length, r.format.foreground().color().name() if r.format.hasProperty(
            af.QTextFormat.Property.ForegroundBrush) else None, r.format.background().color().name()
            if r.format.hasProperty(af.QTextFormat.Property.BackgroundBrush) else None)
            for r in block.layout().formats())

    def test_a_new_box_has_no_format(self):
        win, block = self.with_box()
        self.assertTrue(af.is_code_box(block))
        self.assertEqual(block.userState(), af.NO_FORMAT)
        self.assertEqual(self.painted(block), [])

    def test_a_format_paints_whole_words_of_each_kind(self):
        win, block = self.with_box()
        win.set_box_format(block.blockNumber(), 1)
        self.assertEqual(self.painted(block), [(0, 4, None, "#0000ff"), (5, 2, "#ff0000", None),
                                               (8, 2, "#00ff00", None)])     # not cpx, not file.cp

    def test_the_format_is_kept_in_the_page_and_comes_back(self):
        win, block = self.with_box()
        win.set_box_format(block.blockNumber(), 1)
        win.toggle_edit()
        self.assertIn("-qt-user-state:1", win.store.page("s1", "p1")["html"])
        win.save_file()
        again = self.window(win.store.path)
        again.set_section("s1", select_pid="p1")
        block = again.view.document().lastBlock()
        self.assertEqual(block.userState(), 1)
        self.assertEqual(len(self.painted(block)), 3)

    def test_outside_edit_mode_a_format_goes_into_the_notebook_at_once(self):
        win, block = self.with_box()
        win.toggle_edit()
        win.save_file()
        self.assertFalse(win.store.modified)
        win.set_box_format(win.view.document().lastBlock().blockNumber(), 1)
        self.assertTrue(win.store.modified)
        self.assertIn("-qt-user-state:1", win.store.page("s1", "p1")["html"])

    def test_a_box_turned_back_into_text_forgets_its_format(self):
        win, block = self.with_box()
        win.set_box_format(block.blockNumber(), 1)
        win.toggle_code_box()
        self.assertFalse(af.is_code_box(win.view.textCursor().block()))
        self.assertTrue(all(b.userState() == af.NO_FORMAT for b in (win.view.document().firstBlock(),
                                                                       win.view.document().lastBlock())))

    def test_the_arrow_of_a_box_asks_for_its_menu(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtTest import QTest
        win, block = self.with_box()
        win.resize(1200, 800)
        win.view.boxMenuRequested.disconnect()
        asked = []
        win.view.boxMenuRequested.connect(lambda n, pos: asked.append(n))
        win.view.viewport().grab()                      # paints, and so places the button
        self.assertEqual(len(win.view._box_buttons), 1)
        rect, number = win.view._box_buttons[0]
        QTest.mouseClick(win.view.viewport(), Qt.MouseButton.LeftButton, pos=rect.center().toPoint())
        self.assertEqual(asked, [block.blockNumber()])

    def test_a_word_with_a_space_is_one_word(self):
        sql = {"id": 2, "name": "SQL", "command": {"words": ["GROUP BY", "SELECT"], "style": {"color": "#ff0000"}}}
        af.save_settings({"code_formats": [BASH, sql], "code_format_last": 2})
        win, block = self.with_box("SELECT a FROM t GROUP  BY a; GROUP x; BY y")
        win.set_box_format(block.blockNumber(), 2)
        self.assertEqual([(a, n) for a, n, *_ in self.painted(block)], [(0, 6), (16, 9)])

    def test_more_specific_kinds_paint_too_and_a_later_one_wins(self):
        multi = {"id": 3, "name": "multi", "specific": {"words": ["SELECT"], "style": {"color": "#ff0000"}},
                 "more": [{"words": ["FROM", "SELECT"], "style": {"color": "#00ff00"}},
                          {"words": ["WHERE"], "style": {"color": "#0000ff"}}]}
        af.save_settings({"code_formats": [multi], "code_format_last": 3})
        win, block = self.with_box("SELECT a FROM t WHERE b")
        win.set_box_format(block.blockNumber(), 3)
        self.assertEqual(self.painted(block), [(0, 6, "#00ff00", None), (9, 4, "#00ff00", None),
                                               (16, 5, "#0000ff", None)])

    def test_a_word_of_signs_alone_is_found_inside_words_too(self):
        signs = {"id": 4, "name": "signs", "command": {"words": ["FROM"], "style": {"color": "#ff0000"}},
                 "specific": {"words": ["_", "%", "-"], "style": {"color": "#00ff00"}}}
        af.save_settings({"code_formats": [signs], "code_format_last": 4})
        win, block = self.with_box("A_i '%e%' a-b FROM_x FROM")
        win.set_box_format(block.blockNumber(), 4)
        self.assertEqual([(a, n) for a, n, *_ in self.painted(block)],
                         [(1, 1), (5, 1), (7, 1), (11, 1), (18, 1), (21, 4)])    # not the FROM of FROM_x

    def test_the_longest_word_wins_where_rules_meet(self):
        sql = {"id": 5, "name": "SQL", "command": {"words": ["SELECT", "DATE"], "style": {"color": "#ff0000"}},
               "more": [{"words": ["_", "="], "style": {"color": "#00ff00"}},
                        {"words": ["CURRENT_DATE"], "style": {"color": "#0000ff"}}]}
        af.save_settings({"code_formats": [sql], "code_format_last": 5})
        win, block = self.with_box("SELECT CURRENT_DATE = A_i, DATE")
        win.set_box_format(block.blockNumber(), 5)
        self.assertEqual([(a, n, fg) for a, n, fg, _bg in self.painted(block)],
                         [(0, 6, "#ff0000"), (7, 12, "#0000ff"), (20, 1, "#00ff00"), (23, 1, "#00ff00"),
                          (27, 4, "#ff0000")])

    def test_deleted_format_means_none(self):
        win, block = self.with_box()
        win.set_box_format(block.blockNumber(), 1)
        win.code_formats = []
        win.highlighter.set_formats([])
        self.assertEqual(self.painted(block), [])
        self.assertIsNone(win.format_name(block.userState()))


class CodeFormatDialogs(Base):
    def test_new_format_words_and_look(self):
        dlg = af.CodeFormatsDialog(None, [], 4)
        old = af.QInputDialog.getText
        af.QInputDialog.getText = staticmethod(lambda *a, **k: ("bash", True))
        try:
            dlg.new_format()
            ans = Answerer(press(OK))
            dlg.new_format()                            # the same name again: refused
            ans.stop()
        finally:
            af.QInputDialog.getText = old
        self.assertEqual(ans.seen, titles("New format"))
        self.assertEqual([(f["id"], f["name"]) for f in dlg.formats], [(5, "bash")])
        words = af.WordsDialog(None, "t", ["cp"], "hint")
        words.edit.setPlainText("mv\n  GROUP   BY \n\ncp\nORDER BY")
        words.add_typed()
        self.assertEqual(words.words(), ["cp", "mv", "GROUP BY", "ORDER BY"])
        self.assertEqual(words.edit.toPlainText(), "")
        look = af.StyleDialog(None, "t", {"color": "#ff0000"}, ["cp"])
        look.checks["bold"].setChecked(True)
        look.checks["strike"].setChecked(True)
        self.assertEqual(look.style(), {"color": "#ff0000", "bold": True, "strike": True})

    def test_specific_kinds_can_be_added_and_removed(self):
        dlg = af.CodeFormatsDialog(None, [af.new_code_format(1, "SQL")], 1)
        dlg.add_kind()
        dlg.add_kind()
        app.processEvents()
        self.assertEqual(dlg.more_btn.text(), "Add Specific 4")
        self.assertEqual([e[0] for e in af.kind_entries(dlg.current())],
                         ["Command", "Switch", "Specific", "Specific 2", "Specific 3"])
        menu = dlg.cards.findChildren(af.QToolButton, "kindBtn")[0].menu()
        self.assertEqual([a.text() for a in menu.actions() if not a.isSeparator()], ["Add to the list…", "Set a format…", "Rename…"])
        dlg.current()["more"][1]["words"] = ["x"]
        dlg.remove_kind(0, "Specific 2")                # no words: no question
        self.assertEqual(dlg.current()["more"], [{"words": ["x"], "style": {}}])
        ans = Answerer(press(QMessageBox.StandardButton.No))
        dlg.remove_kind(0, "Specific 2")                # words: asks first
        ans.stop()
        self.assertEqual(ans.seen, titles("Remove Specific 2"))
        self.assertEqual(len(dlg.current()["more"]), 1)
        self.assertEqual(af.clean_code_formats(dlg.formats)[0]["more"], [{"words": ["x"], "style": {}}])

    def test_a_selected_word_can_be_renamed(self):
        words = af.WordsDialog(None, "t", ["cp", "mv", "ls"], "hint")
        self.assertFalse(words.rename_btn.isEnabled())             # nothing selected
        words.list.item(0).setSelected(True)
        words.list.item(1).setSelected(True)
        self.assertFalse(words.rename_btn.isEnabled())             # two selected
        self.assertFalse(words.rename_selected())
        words.list.item(0).setSelected(False)
        self.assertTrue(words.rename_btn.isEnabled())
        answers = iter([("  GROUP   BY ", True), ("ls", True), ("x", False), ("   ", True)])
        old = af.QInputDialog.getText
        af.QInputDialog.getText = staticmethod(lambda *a, **k: next(answers))
        try:
            self.assertTrue(words.rename_selected())
            self.assertEqual(words.words(), ["cp", "GROUP BY", "ls"])
            ans = Answerer(press(OK))
            self.assertFalse(words.rename_selected())               # "ls" is there already
            ans.stop()
            self.assertEqual(ans.seen, titles("Rename word"))
            self.assertFalse(words.rename_selected())               # cancelled
            self.assertFalse(words.rename_selected())               # empty
        finally:
            af.QInputDialog.getText = old
        self.assertEqual(words.words(), ["cp", "GROUP BY", "ls"])

    def test_a_word_of_another_kind_of_the_format_is_refused(self):
        words = af.WordsDialog(None, "t", ["CREATE"], "hint", {"ADD": "DML-Command", "GROUP BY": "Specific"})
        words.edit.setPlainText("ADD\nALTER\n  GROUP    BY\nadd\nADD COLUMN")
        ans = Answerer(press(OK))
        self.assertFalse(words.add_typed())
        ans.stop()
        self.assertEqual(ans.seen, titles("Not added"))
        self.assertEqual(words.words(), ["CREATE", "ALTER", "add", "ADD COLUMN"])   # other case, other length: fine
        self.assertEqual(words.edit.toPlainText(), "ADD\nGROUP BY")                # the refused stay in the box
        ans = Answerer(press(OK))
        words.accept()                                                             # refused: stays open
        ans.stop()
        self.assertEqual(words.result(), 0)
        self.assertEqual(ans.seen, titles("Not added"))
        words.edit.clear()
        words.list.item(1).setSelected(True)
        old = af.QInputDialog.getText
        af.QInputDialog.getText = staticmethod(lambda *a, **k: ("ADD", True))
        try:
            ans = Answerer(press(OK))
            self.assertFalse(words.rename_selected())
            ans.stop()
        finally:
            af.QInputDialog.getText = old
        self.assertEqual(ans.seen, titles("Rename word"))
        self.assertEqual(words.words(), ["CREATE", "ALTER", "add", "ADD COLUMN"])

    def test_the_formats_dialog_tells_the_words_of_the_other_kinds(self):
        f = af.new_code_format(1, "SQL")
        f["command"]["words"] = ["ADD"]
        f["more"] = [{"words": ["DROP"], "style": {}, "label": "DML-Command"}]
        dlg = af.CodeFormatsDialog(None, [f], 1)
        seen = {}
        old = af.WordsDialog.exec
        af.WordsDialog.exec = lambda self: seen.update(self.taken) or 0
        try:
            dlg.add_words(dlg.current()["command"], "Command", "")
        finally:
            af.WordsDialog.exec = old
        self.assertEqual(seen, {"DROP": "DML-Command"})

    def test_every_kind_can_be_renamed(self):
        dlg = af.CodeFormatsDialog(None, [af.new_code_format(1, "SQL")], 1)
        dlg.add_kind()
        f = dlg.current()
        names = iter([("Keyword", True), ("Operator", True), ("Table", True), ("Column", True),
                      ("Keyword", True),            # taken by another kind: refused
                      ("", True),                   # empty: the default name again
                      ("Nope", False)])             # cancelled
        old = af.QInputDialog.getText
        af.QInputDialog.getText = staticmethod(lambda *a, **k: next(names))
        try:
            for label, _, _, entry, _ in af.kind_entries(f):
                self.assertTrue(dlg.rename_kind(entry, label))
            self.assertEqual([e[0] for e in af.kind_entries(f)], ["Keyword", "Operator", "Table", "Column"])
            ans = Answerer(press(OK))
            self.assertFalse(dlg.rename_kind(f["switch"], "Operator"))
            ans.stop()
            self.assertEqual(ans.seen, titles("Rename Operator"))
            self.assertTrue(dlg.rename_kind(f["switch"], "Operator"))
            self.assertFalse(dlg.rename_kind(f["command"], "Keyword"))
        finally:
            af.QInputDialog.getText = old
        self.assertEqual([e[0] for e in af.kind_entries(f)], ["Keyword", "Switch", "Table", "Column"])
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)     # the old cards are gone
        buttons = [b.text() for b in dlg.cards.findChildren(af.QToolButton, "kindBtn")]
        self.assertEqual(buttons, ["Keyword", "Switch", "Table", "Column"])
        kept = af.clean_code_formats(dlg.formats)[0]
        self.assertEqual([e[0] for e in af.kind_entries(kept)], ["Keyword", "Switch", "Table", "Column"])
        self.assertNotIn("label", kept["switch"])
        # the name stays with its kind when one before it is removed
        dlg.add_kind()
        f["more"][1]["label"] = "Alias"
        dlg.remove_kind(0, "Column")
        self.assertEqual([e[0] for e in af.kind_entries(f)], ["Keyword", "Switch", "Table", "Alias"])

    def test_malformed_formats_are_left_out(self):
        got = af.clean_code_formats([BASH, {"id": 1, "name": "dup"}, {"id": "x", "name": "a"}, "junk",
                                     {"id": 2, "name": " zsh ", "command": {"words": ["ls", 3, " "],
                                                                           "style": {"bold": "yes", "size": 12}}}])
        self.assertEqual([f["name"] for f in got], ["bash", "zsh"])
        self.assertEqual(got[1]["command"], {"words": ["ls"], "style": {"size": 12}})
        self.assertEqual(got[0]["more"], [])



class Theme(Base):
    def setUp(self):
        super().setUp()
        self.addCleanup(af.THEME.update, dict(af.THEME_DEFAULT))

    def test_brightness_and_invert(self):
        self.assertEqual(af.tc("#0e1016"), "#0e1016")                       # default: as it is
        self.assertEqual(af.tc("#204060", invert=True), "#dfbf9f")
        self.assertEqual(af.tc("#000000", invert=True), "#000000", "kept colours stay")
        light = QColor(af.tc("#0e1016", brightness=50)).lightnessF()
        dark = QColor(af.tc("#e7e9f0", brightness=-50)).lightnessF()
        self.assertGreater(light, QColor("#0e1016").lightnessF() + 0.4)
        self.assertLess(dark, QColor("#e7e9f0").lightnessF() - 0.4)
        af.THEME.update(invert=True)
        self.assertIn(af.tc(af.BG), af.themed(af.QSS))

    def test_the_theme_of_the_settings_is_cleaned(self):
        self.assertEqual(af.clean_theme({"hue": 30, "brightness": 500, "invert": "yes", "intensity": True}),
                         {"hue": 30, "intensity": 100, "brightness": af.BRIGHTNESS_RANGE[1], "invert": False})
        self.assertEqual(af.clean_theme(None), af.THEME_DEFAULT)
        self.assertEqual(af.clean_theme({"hue": 0, "intensity": 100}), af.THEME_DEFAULT)   # older settings

    def test_icons_follow_the_theme(self):
        ic = af.icon("search", color="#808080")
        def centre_dark():
            img = ic.pixmap(48, 48).toImage()
            return max(QColor(img.pixel(x, y)).lightness() for x in range(48) for y in range(48)
                       if QColor.fromRgba(img.pixel(x, y)).alpha() == 255)
        before = centre_dark()
        af.THEME.update(brightness=60)
        self.assertGreater(centre_dark(), before)

    def test_a_dragged_slider_restyles_now_and_then_and_ends_on_its_value(self):
        win = self.window(self.write(notebook()))
        dlg = af.ThemeDialog(win)
        calls = []
        dlg.changed.connect(lambda: calls.append(af.THEME["hue"]))
        for v in range(1, 31):
            dlg.hue.setValue(v)                 # 30 steps at once: none applied yet
        self.assertEqual(calls, [])
        deadline = time.monotonic() + 2
        while not calls and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        self.assertEqual(calls, [30], "one re-style, with the last value")
        dlg.bright.setValue(20)
        dlg.invert.setChecked(True)
        dlg.accept()                            # closing applies what is still waiting
        self.assertEqual(calls[-1], 30)
        self.assertEqual(af.theme_key(), (30, 100, 20, True))
        dlg2 = af.ThemeDialog(win)
        dlg2.set_values(0, 100, 0, False)       # Reset
        self.assertEqual(af.theme_key(), (0, 100, 0, False))


class SidebarWall(Base):
    def drag_wall(self, win, dx):
        from PyQt6.QtCore import QPoint, Qt
        from PyQt6.QtTest import QTest
        handle = win.body_split.handle(1)
        mid = QPoint(handle.width() // 2, handle.height() // 2)
        QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=mid)
        QTest.mouseMove(handle, mid + QPoint(dx // 2, 0))
        QTest.mouseMove(handle, mid + QPoint(dx, 0))
        QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, pos=mid + QPoint(dx, 0))

    def test_dragging_the_wall_widens_the_sidebar_and_is_remembered(self):
        path = self.tmp / "n.json"
        win = self.window(path)
        win.resize(1400, 800)
        app.processEvents()
        self.assertEqual(win.body_split.sizes()[0], af.SIDEBAR_WIDTH)
        self.drag_wall(win, 160)
        app.processEvents()
        width = win.body_split.sizes()[0]
        self.assertGreater(width, af.SIDEBAR_WIDTH + 100)
        win.close()                         # a pending save is written on closing
        self.assertEqual(json.loads(af.CONFIG_FILE.read_text())["sidebar_width"], width)
        again = self.window(path)
        again.resize(1400, 800)
        app.processEvents()
        self.assertEqual(again.body_split.sizes()[0], width)

    def test_the_wall_stops_at_its_limits(self):
        win = self.window(self.tmp / "n.json")
        win.resize(1400, 800)
        app.processEvents()
        self.drag_wall(win, -500)
        app.processEvents()
        self.assertEqual(win.body_split.sizes()[0], af.SIDEBAR_MIN)


class Library(Base):
    def linked(self, name, group, html="<p>one</p>", images=None, prefix=""):
        """A notebook in a directory of its own, linked into the library."""
        nb = notebook(html)
        nb["groups"][0]["name"] = group
        nb["images"] = images or {}
        if prefix:
            for x in (nb["groups"][0], nb["groups"][0]["sections"][0]):
                x["id"] = prefix + x["id"]
        (self.tmp / name).mkdir()
        p = self.write(nb, f"{name}/{name}.json").resolve()
        af.link_into_library(p)
        return p

    def library(self):
        win = af.MainWindow(af.LibraryStore(af.LIBRARY_DIR))
        win.show()
        self.addCleanup(self.force_close, win)
        return win

    @staticmethod
    def shown(win):
        """The tree's two upper levels: {file: [group, ...]}."""
        top = [win.tree.topLevelItem(i) for i in range(win.tree.topLevelItemCount())]
        return {f.text(0): [f.child(k).text(0) for k in range(f.childCount())] for f in top}

    def test_files_come_first_and_a_click_opens_the_groups(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtTest import QTest
        a = self.linked("a", "A")
        self.linked("b", "B")
        win = self.library()
        app.processEvents()
        files = [win.tree.topLevelItem(i) for i in range(2)]
        self.assertEqual([(f.text(0), f.isExpanded()) for f in files], [("a.json", False), ("b.json", False)])
        self.assertIs(win.stack.currentWidget(), win.empty)

        def click(item):
            QTest.mouseClick(win.tree.viewport(), Qt.MouseButton.LeftButton,
                             pos=win.tree.visualItemRect(item).center())
        click(files[0])
        self.assertEqual([f.isExpanded() for f in files], [True, False])
        self.assertEqual(win.foot.toolTip(), str(a))
        click(files[0].child(0))
        self.assertEqual(win.store.path_names(win.cur_sid), ["a.json", "A"])
        click(files[0])                 # selects the file, stays open
        click(files[0])                 # and again: folds it
        self.assertFalse(files[0].isExpanded())
        self.assertFalse(win.unsaved())

    def test_the_first_save_of_a_new_notebook_links_it(self):
        p = self.tmp / "new.json"
        win = self.window(p)
        win._ask_name = lambda *a, **k: "G"
        win.new_group()
        self.assertFalse(af.LIBRARY_DIR.exists())
        win.save_file()
        link = af.LIBRARY_DIR / "new.json"
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.resolve(), p.resolve())
        link.unlink()                           # taken out by hand: later saves leave it out
        win.new_group()
        win.save_file()
        self.assertFalse(link.is_symlink())

    def test_an_existing_notebook_is_not_linked(self):
        win = self.window(self.write(notebook()))
        win.mark_changed()
        win.save_file()
        self.assertFalse(af.LIBRARY_DIR.exists())

    def test_two_notebooks_of_one_name_both_get_a_link(self):
        for d in ("a", "b", "a"):
            (self.tmp / d).mkdir(exist_ok=True)
            af.link_into_library(self.write(notebook(), f"{d}/n.json"))
        self.assertEqual(sorted(f.name for f in af.LIBRARY_DIR.iterdir()), ["n-2.json", "n.json"])

    def test_all_are_shown_even_with_the_same_ids(self):
        _, b = self.linked("a", "A"), self.linked("b", "B", "<p>zwei</p>")      # the same ids in both
        win = self.library()
        self.assertEqual(self.shown(win), {"a.json": ["A"], "b.json": ["B"]})
        self.assertFalse(win.unsaved())
        sec = win.store.groups[1]["sections"][0]
        win.set_section(sec["id"])
        self.assertIn("zwei", win.view.toPlainText())
        self.assertEqual(win.foot.toolTip(), str(b))

    def test_the_library_is_read_only(self):
        from PyQt6.QtCore import QPoint, Qt
        from PyQt6.QtGui import QKeyEvent
        from PyQt6.QtWidgets import QAbstractItemView
        a = self.linked("a", "A")
        before = a.read_bytes()
        win = self.library()
        win.set_section(win.store.groups[0]["sections"][0]["id"])
        app.processEvents()
        for w in (win.save_btn, win.import_btn, win.side_add, win.add_page_btn, win.edit_btn, win.add_btn):
            self.assertFalse(w.isVisible())
        self.assertTrue(win.search_btn.isVisible() and win.export_btn.isVisible())
        for s in win.findChildren(QShortcut):
            if s.key().toString() in ("Ctrl+E", "Ctrl+S", "Ctrl+B"):
                s.activated.emit()
        self.assertFalse(win.editing)
        self.assertTrue(win.view.isReadOnly())
        text = win.view.toPlainText()
        app.sendEvent(win.view, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_X, Qt.KeyboardModifier.NoModifier, "x"))
        self.assertEqual(win.view.toPlainText(), text)
        self.assertEqual(win.tree.dragDropMode(), QAbstractItemView.DragDropMode.NoDragDrop)
        self.assertFalse(win.tabs.isMovable())
        menus = []
        timer = QTimer()                        # a menu that opens would block: close and record it
        timer.timeout.connect(lambda: (m := QApplication.activePopupWidget()) and (menus.append(m), m.close()))
        timer.start(50)
        win.tree_menu(win.tree.visualItemRect(win.tree.topLevelItem(0)).center())
        win.tree_menu(QPoint(5, win.tree.height() - 5))
        win.page_menu(win.tabs.tabRect(0).center())
        timer.stop()
        self.assertEqual(menus, [])
        ans = Answerer()
        self.assertTrue(win.close())
        ans.stop()
        self.assertEqual(ans.seen, [])
        self.assertEqual(a.read_bytes(), before)
        self.assertEqual([f.name for f in a.parent.iterdir()], ["a.json"])

    def test_a_code_box_shows_its_format_without_a_menu(self):
        af.save_settings({"code_formats": [af.new_code_format(1, "bash")]})
        doc = QTextDocument()
        cur = QTextCursor(doc)
        cur.setBlockFormat(af.code_box_format())
        cur.insertText("ls", af.code_char_format())
        cur.block().setUserState(1)
        self.linked("a", "A", doc.toHtml())
        win = self.library()
        win.set_section(win.store.groups[0]["sections"][0]["id"])
        app.processEvents()
        self.assertTrue(af.is_code_box(win.view.document().firstBlock()))
        win.view.grab()
        self.assertEqual(win.view._box_buttons, [])

    def test_everything_is_folded_at_first(self):
        nb = notebook()
        nb["groups"][0]["collapsed"] = nb["groups"][0]["sections"][0]["collapsed"] = False
        p = self.write(nb)
        af.link_into_library(p)
        before = p.read_bytes()
        win = self.library()
        f = win.tree.topLevelItem(0)
        g = f.child(0)
        s = g.child(0)
        self.assertEqual([x.isExpanded() for x in (f, g, s)], [False] * 3)
        f.setExpanded(True)
        self.assertEqual([x.isExpanded() for x in (f, g, s)], [True, False, False])
        g.setExpanded(True)
        self.assertEqual([x.isExpanded() for x in (f, g, s)], [True, True, False])
        win.goto("b1", None, 0, "")             # a search result opens its way down
        self.assertTrue(s.isExpanded())
        self.assertFalse(win.unsaved())
        self.assertEqual(p.read_bytes(), before)

    def test_files_of_one_name_show_their_directory(self):
        for d in ("a", "b"):
            (self.tmp / d).mkdir()
            af.link_into_library(self.write(notebook(), f"{d}/n.json"))
        self.assertEqual(sorted(self.shown(self.library())), ["n.json  (a)", "n.json  (b)"])

    def test_bad_links_are_left_out(self):
        self.linked("a", "A")
        (af.LIBRARY_DIR / "gone.json").symlink_to(self.tmp / "gone.json")
        (af.LIBRARY_DIR / "loop.json").symlink_to(af.LIBRARY_DIR / "loop.json")
        (self.tmp / "x.json").write_text("[1]")
        (af.LIBRARY_DIR / "x.json").symlink_to(self.tmp / "x.json")
        store = af.LibraryStore(af.LIBRARY_DIR)
        self.assertEqual([g["name"] for g in store.groups], ["A"])
        self.assertEqual([f.name for f, _ in store.skipped], ["gone.json", "loop.json", "x.json"])

    def test_search_finds_in_every_file(self):
        self.linked("a", "A", "<p>needle</p>")
        self.linked("b", "B", "<p>needle</p>")
        win = self.library()
        win.search.open_at("needle")
        self.assertEqual(win.search.results.count(), 2)
        win.search._fill_scope_menu()
        win.search.set_scope(("f", str(win.store.members[1].path)))
        self.assertEqual(win.search.results.count(), 1)
        win.search.hide()

    def test_an_empty_library_opens(self):
        win = self.library()
        self.assertIn("library is empty", win.empty.text())


class ChooseDialog(Base):
    """The menu launcher's way in: `af-man --choose` asks for FILE."""

    @staticmethod
    def type_name(path):
        """What a person does: go to the folder, type the name, press Open."""
        def act(dlg):
            dlg.setDirectory(str(path.parent))
            dlg.findChild(QLineEdit, "fileNameEdit").setText(path.name)
            dlg.accept()
        return act

    def test_a_typed_new_name_is_the_file(self):
        target = self.tmp / "picked.json"
        ans = Answerer(self.type_name(target))
        got = af.choose_file()
        ans.stop()
        self.assertEqual(got, str(target))
        self.assertEqual(ans.unexpected + ans.stuck, [])
        self.assertFalse(target.exists())

    def test_an_existing_notebook_is_opened_not_replaced(self):
        target = self.write(notebook(), "kept.json")
        before = target.read_bytes()
        ans = Answerer(self.type_name(target))
        got = af.choose_file()
        ans.stop()
        self.assertEqual(ans.unexpected + ans.stuck, [], "no replace question for an existing file")
        self.assertEqual(got, str(target))
        self.assertEqual(target.read_bytes(), before)

    def test_cancel_is_no_file(self):
        ans = Answerer(lambda dlg: dlg.reject())
        got = af.choose_file()
        ans.stop()
        self.assertEqual(got, "")


class OnAMac(Base):
    def test_the_app_asks_what_to_open(self):
        def click(text):
            return lambda box: next(b for b in box.buttons() if text in b.text()).click()
        for text, want in (("notebook", "file"), ("Library", "library"), ("Cancel", "")):
            with self.subTest(text):
                ans = Answerer(click(text))
                got = af.ask_start()
                ans.stop()
                self.assertEqual((got, ans.unexpected + ans.stuck), (want, []))

    def test_shortcuts_are_named_for_the_system(self):
        was = af.MAC
        self.addCleanup(setattr, af, "MAC", was)
        af.MAC = True
        self.assertEqual(af.keys("Save (Ctrl+S)"), "Save (\u2318S)")
        af.MAC = False
        self.assertEqual(af.keys("Save (Ctrl+S)"), "Save (Ctrl+S)")


class FontBox(Base):
    def test_a_font_this_computer_lacks_keeps_its_name(self):
        win = self.window(self.write(notebook(
            '<p><span style="font-family:\'No Such Font\'">one</span></p>')))
        win.set_section("s1", select_pid="p1")
        win.toggle_edit()
        win.view.moveCursor(QTextCursor.MoveOperation.End)
        self.assertEqual(win.font_box.currentText(), "No Such Font")
        for family in [f for f in af.QFontDatabase.families() if not af.QFontDatabase.isPrivateFamily(f)][:40]:
            with self.subTest(family):          # aliases such as Monospace among them
                win.view.selectAll()
                win.apply_font_family(family)
                self.assertEqual(win.font_box.currentText(), family)


class CommandLine(Base):
    def run_af_man(self, *args):
        return subprocess.run([sys.executable, AF_MAN, *args], capture_output=True, text=True,
                              timeout=60, cwd=self.tmp, env=dict(os.environ))

    def test_without_a_file_the_library_opens(self):
        af.LIBRARY_DIR.mkdir()
        (af.LIBRARY_DIR / "gone.json").symlink_to(self.tmp / "gone.json")
        with self.assertRaises(subprocess.TimeoutExpired) as r:     # it stays open
            subprocess.run([sys.executable, AF_MAN], capture_output=True, timeout=4, cwd=self.tmp)
        self.assertIn(b"gone.json left out", r.exception.stderr)

    def test_a_foreign_file_is_refused(self):
        p = self.tmp / "package.json"
        raw = b'{"name": "x", "dependencies": {}}'
        p.write_bytes(raw)
        r = self.run_af_man("package.json")
        self.assertEqual(r.returncode, 2)
        self.assertIn("is not an af-man notebook", r.stderr)
        self.assertEqual(p.read_bytes(), raw)

    def test_a_directory_is_refused(self):
        r = self.run_af_man(".")
        self.assertEqual(r.returncode, 2)
        self.assertIn("is a directory", r.stderr)

    def test_a_new_file_opens_and_stays_unwritten(self):
        proc = subprocess.Popen([sys.executable, AF_MAN, "fresh.json"], cwd=self.tmp,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            for _ in range(50):         # up to 5 s: an early exit is a failure
                if proc.poll() is not None:
                    self.fail(f"af-man exited with {proc.returncode}: {proc.stderr.read()}")
                time.sleep(0.1)
        finally:
            proc.kill()
            proc.communicate()
        self.assertFalse((self.tmp / "fresh.json").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
