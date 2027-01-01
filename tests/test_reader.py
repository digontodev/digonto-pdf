"""Digonto PDF as a reader: find, select, copy, mark, links, page box - used with the mouse and keys like a person does."""
import json
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
H = tempfile.mkdtemp()
os.environ.update(HOME=H, XDG_CONFIG_HOME=H + "/c", DIGONTO_BASE=H + "/b")
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
import pymupdf  # noqa: E402
from PySide6.QtCore import QEventLoop, QPoint, QPointF, Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import digonto_pdf as m  # noqa: E402
import digonto_ui as ui  # noqa: E402
import pdf_ops as ops  # noqa: E402

app = QApplication.instance() or QApplication([])
app.setOrganizationName("DigontoPDF")
ui.apply_theme(app)
bad = 0


def ck(name, ok, x=""):
    global bad
    bad += not ok
    print(("PASS " if ok else "FAIL ") + name, "" if ok else x, flush=True)


def spin(ms=80):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def make(path, rot=0, pages=6):
    d = pymupdf.open()
    for i in range(pages):
        p = d.new_page()
        p.insert_text((60, 80), f"Annual report page {i + 1}", fontsize=20)
        p.insert_text((60, 120), "First line of words", fontsize=12)
        p.insert_text((60, 140), "Second line here", fontsize=12)
        if i == 3:
            p.insert_text((60, 700), "Needle", fontsize=12)
    d[0].insert_link({"kind": pymupdf.LINK_GOTO, "page": 4, "from": pymupdf.Rect(60, 200, 160, 220), "to": pymupdf.Point(0, 0)})
    d[0].insert_link({"kind": pymupdf.LINK_URI, "uri": "https://digonto.dev", "from": pymupdf.Rect(60, 230, 160, 250)})
    d[0].insert_link({"kind": pymupdf.LINK_LAUNCH, "file": "evil.exe", "from": pymupdf.Rect(60, 260, 160, 280)})
    for p in d:
        p.set_rotation(rot)
    d.save(path)
    return path


def at(t, x, y):
    """a place before rotation -> the pixel in the page view"""
    q = pymupdf.Point(x, y) * t.page().rotation_matrix
    return t.view.mapFromScene(QPointF(q.x, q.y))


def drag(t, a, b):
    vp = t.view.viewport()
    QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, a)
    for k in range(1, 6):
        QTest.mouseMove(vp, a + (b - a) * k / 5)
        spin(5)
    QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, b)
    spin(20)


w = m.MainWindow([])
w.resize(1280, 820)
w.show()
spin(300)
ck("nothing open: page box empty, undo off", not w.page_top.box.isEnabled() and not w.rail.button("undo").isEnabled())
for rot in (0, 90, 180, 270):
    w.open_path(make(f"{H}/r{rot}.pdf", rot))
    spin(300)
    t = w._cur()
    drag(t, at(t, 62, 116), at(t, 100, 136))
    txt = t.reader.text()
    ck(f"rotation {rot}: drag selects over two lines", txt.startswith("First line of words") and txt.split()[-1] in ("Second", "line"), txt)
    t.reader.copy()
    ck(f"rotation {rot}: copy", QApplication.clipboard().text() == txt)
    t.reader.mark("highlight")
    spin(30)
    pg = t.page()
    an = list(pg.annots())
    ck(f"rotation {rot}: highlight lies on the text", len(an) == 1 and pymupdf.Rect(60, 104, 150, 125).intersects(pymupdf.Quad(an[0].vertices[:4]).rect),
       [a.rect for a in an])
    ck(f"rotation {rot}: marked -> changed and undo on", t.modified and w.rail.button("undo").isEnabled())
    q = pymupdf.Point(70, 117) * t.page().rotation_matrix
    x = t.reader.mark_at(QPointF(q.x, q.y))
    ck(f"rotation {rot}: mark found under the mouse", x is not None)
    t.reader.unmark(x)
    ck(f"rotation {rot}: mark removed", not list(t.page().annots()))
    t.undo()
    ck(f"rotation {rot}: undo brings it back", len(list(t.page().annots())) == 1)
    t.undo()
    t.reader.open_find()
    t.reader.bar.box.setText("needle")
    spin(500)
    ck(f"rotation {rot}: find jumps to page 4", t.cur == 3 and len(t.reader.hits) == 1 and t.reader.bar.info.text() == "1 / 1", t.reader.bar.info.text())
    b = t.reader.hit_items[0].mapToScene(t.reader.hit_items[0].boundingRect()).boundingRect()
    un = pymupdf.Rect(b.left(), b.top(), b.right(), b.bottom()) * t.page().derotation_matrix
    ck(f"rotation {rot}: the yellow box lies on the word", abs(un.normalize().x0 - 60) < 3 and 685 < un.normalize().y0 < 700, un)
    ck(f"rotation {rot}: and is on screen", t.view.viewport().rect().contains(t.view.mapFromScene(b.center())))
    t.reader.close_find()
    t.goto(0)
    for k in range(3):                        # link inside the PDF
        spin(20)
    QTest.mouseClick(t.view.viewport(), Qt.LeftButton, Qt.NoModifier, t.view.mapFromScene(t.reader._links()[0][0].center()))
    spin(50)
    ck(f"rotation {rot}: link jumps to page 5", t.cur == 4, t.cur)

t = w._cur()
ck("page box shows 5 of 6", w.page_top.box.text() == "5" and w.page_top.total.text() == "/ 6")
w.page_top.box.setFocus()
w.page_top.box.selectAll()
QTest.keyClicks(w.page_top.box, "2")
QTest.keyClick(w.page_top.box, Qt.Key_Return)
ck("typing a page number goes there", t.cur == 1)

t.goto(0)
asked = []
real = QMessageBox.exec
QMessageBox.exec = lambda self: (asked.append(self.text()), QMessageBox.No)[1]
QTest.mouseClick(t.view.viewport(), Qt.LeftButton, Qt.NoModifier, t.view.mapFromScene(t.reader._links()[1][0].center()))
ck("web link asks first", len(asked) == 1 and "https://digonto.dev" in asked[0], asked)
t.reader.follow({"kind": pymupdf.LINK_LAUNCH, "file": "evil.exe"})
t.reader.follow({"kind": pymupdf.LINK_URI, "uri": "file:///etc/passwd"})
ck("program and file links are never opened", len(asked) == 1)
QMessageBox.exec = real

t.reader.open_find()
t.reader.bar.box.setText("report")
spin(500)
ck("find: one hit per page", len(t.reader.hits) == 6 and t.reader.now == 0)
QTest.keyClick(t.reader.bar.box, Qt.Key_Return)
ck("Enter: next hit", t.cur == 1, t.cur)
QTest.keyClick(t.reader.bar.box, Qt.Key_Return, Qt.ShiftModifier)
QTest.keyClick(t.reader.bar.box, Qt.Key_Return, Qt.ShiftModifier)
ck("Shift+Enter: back, round to the last page", t.cur == 5, t.cur)
t.goto(0)
t.push_undo()
t.doc.delete_page(0)
t.rebuild()
spin(300)
ck("after deleting a page the hits are right again", len(t.reader.hits) == 5, len(t.reader.hits))
t.reader.bar.box.setText("nothing like this")
spin(400)
ck("not found is said", t.reader.bar.info.text() == "Not found" and not t.reader.bar.next.isEnabled())
QTest.keyClick(t.reader.bar.box, Qt.Key_Escape)
ck("Esc closes the bar", not t.reader.bar.isVisible() and not t.reader.hit_items)

w.tools.open_tool("sign")
spin(50)
ck("sign: the page is not in reading mode", t.view.mode is None)
ck("sign: no empty list when nothing is saved", not t.sig_combo.isVisible())
w.tools.open_tool("text")
spin(50)
ck("edit text still gets the clicks", t.view.mode == "click")
w.tools.back()
spin(50)
ck("closing a tool: reading again", t.view.mode == "read" and t.tool is None)
t.reader.select_all()
ck("select all", t.reader.text().count("line") == 2)

for tool in ops.TOOLS:                        # nothing in the tools panel may be cut off
    w.tools.open_tool(tool.key)
    spin(30)
    area = w.tools.tool_page.findChild(m.panel.QScrollArea)
    need, have = area.widget().minimumSizeHint().width(), area.viewport().width()
    ck(f"panel fits: {tool.key}", need <= have, (need, have))

meta = json.load(open(os.path.join(ROOT, "digonto-app.json"), encoding="utf-8"))
ck("same version in the About window and the release", meta["version"] == m.APP_VERSION, (meta["version"], m.APP_VERSION))
ck("every own file is in the release list", all(f in meta["files"] for f in os.listdir(ROOT) if f.endswith(".py")))
print("failed:", bad)
os._exit(1 if bad else 0)
