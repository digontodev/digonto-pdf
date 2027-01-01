"""Colours stay exactly the same (OCR, saving, scanning); signing by touch, pen and keys; the no-scanner message."""
import os
import struct
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
H = tempfile.mkdtemp()
os.environ.update(HOME=H, XDG_CONFIG_HOME=H + "/c", DIGONTO_BASE=H + "/b")
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
import numpy as np  # noqa: E402
import pymupdf  # noqa: E402
from PySide6.QtCore import QEvent, QEventLoop, QPoint, QPointF, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QInputDevice, QMouseEvent, QPointingDevice, QTabletEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import pdf_acquire  # noqa: E402
import pdf_ops as ops  # noqa: E402
import pdf_safe  # noqa: E402
import pdf_scan  # noqa: E402
import pdf_scanui  # noqa: E402
import pdf_signpad  # noqa: E402

app = QApplication.instance() or QApplication([])
bad = 0
COLS = [(200, 30, 40), (30, 140, 70), (40, 90, 200), (240, 180, 20), (120, 50, 140), (90, 90, 90), (247, 241, 226)]


def ck(name, ok, x=""):
    global bad
    bad += not ok
    print(("PASS " if ok else "FAIL ") + name, "" if ok else x, flush=True)


def spin(ms=60):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def picture(dpi, cs=pymupdf.csRGB):
    """a "scanned" page: yellowish paper, text, six colour fields"""
    d = pymupdf.open()
    p = d.new_page(width=595, height=842)
    p.draw_rect(p.rect, fill=[c / 255 for c in COLS[6]], color=None)
    for i in range(10):
        p.insert_text((60, 80 + 28 * i), f"Invoice line {i} total amount 12{i},50", fontsize=14, color=(.1, .15, .35))
    for i, c in enumerate(COLS[:6]):
        p.draw_rect(pymupdf.Rect(50 + 85 * i, 500, 120 + 85 * i, 620), fill=[v / 255 for v in c], color=None)
    return p.get_pixmap(dpi=dpi, colorspace=cs)


def page_of(stream):
    d = pymupdf.open()
    p = d.new_page(width=595, height=842)
    p.insert_image(p.rect, stream=stream)
    return d


def look(data):
    p = pymupdf.open(stream=data, filetype="pdf")[0].get_pixmap(dpi=100)
    return np.frombuffer(p.samples, np.uint8).reshape(p.h, p.w, p.n)[..., :3].astype(int)


def fields(a):
    k = a.shape[1] / 595
    return np.array([a[int(560 * k), int((85 + 85 * i) * k)] for i in range(6)] + [a[int(30 * k), int(300 * k)]])


def odd_profile(data):
    """the same PDF, but its colour profile has red and blue swapped: like a scanner's own profile, it must be obeyed"""
    d = pymupdf.open(stream=data, filetype="pdf")
    for x in range(1, d.xref_length()):
        if d.xref_get_key(x, "N")[1] == "3" and d.xref_is_stream(x):
            s = bytearray(d.xref_stream(x))
            n = struct.unpack(">I", s[128:132])[0]
            at = {bytes(s[132 + 12 * i:136 + 12 * i]): 136 + 12 * i for i in range(n)}
            r, b = bytes(s[at[b"rXYZ"]:at[b"rXYZ"] + 8]), bytes(s[at[b"bXYZ"]:at[b"bXYZ"] + 8])
            s[at[b"rXYZ"]:at[b"rXYZ"] + 8], s[at[b"bXYZ"]:at[b"bXYZ"] + 8] = b, r
            for w in ("sRGB", "Artifex"):
                for enc in ("latin-1", "utf-16-be"):
                    s = bytearray(bytes(s).replace(w.encode(enc), ("X" * len(w)).encode(enc)))
            d.update_stream(x, bytes(s))
            return d.tobytes()
    raise SystemExit("no profile in the test picture")


for dpi in (200, 300):
    for kind, cs in (("RGB", pymupdf.csRGB), ("print colours (CMYK)", pymupdf.csCMYK), ("grey", pymupdf.csGRAY), ("own profile", pymupdf.csRGB)):
        data = page_of(picture(dpi, cs).tobytes("jpeg", jpg_quality=92)).tobytes()
        if kind == "own profile":
            plain = look(data)
            data = odd_profile(data)
            ck(f"{dpi} dpi own profile: test picture really has other colours", abs(fields(look(data)) - fields(plain)).max() > 60)
        a = look(data)
        opts = {"languages": ["eng"], "which": "all"}
        msg, o = ops.run_doc_tool(ops.TOOL["ocr"], data, opts)
        ck(f"{dpi} dpi {kind}: OCR found text", "(0 words" not in msg, msg)
        ck(f"{dpi} dpi {kind}: OCR changes no pixel", (look(o) == a).all())
        s = look(pdf_safe.normal_save(o))
        if dpi == 200:
            ck(f"{dpi} dpi {kind}: saving changes no pixel", (s == a).all(), abs(s - a).max())
        else:
            ck(f"{dpi} dpi {kind}: every colour the same after saving", abs(fields(s) - fields(a)).max() <= 2, (fields(s) - fields(a)).tolist())

raw = picture(200).tobytes("jpeg", jpg_quality=92)
rgb = np.frombuffer(pymupdf.Pixmap(raw).samples, np.uint8)
pix = pymupdf.Pixmap(raw)
rgb = rgb.reshape(pix.h, pix.w, 3)
pdf = pymupdf.open(stream=pdf_scanui.build_pdf([(raw, 200)], "A4", False, True), filetype="pdf")
ck("scan + OCR: the scanner's picture is kept byte for byte", pdf.extract_image(pdf[0].get_images()[0][0])["image"] == raw)
ck("scan + OCR: text can be searched", bool(pdf[0].search_for("Invoice")))
c = pdf_scan.clean_rgb(rgb.copy())
ck("clean up: colour fields untouched", abs(fields(c)[:6].astype(int) - fields(rgb)[:6].astype(int)).max() == 0)
c = pdf_scan.clean_rgb(rgb.copy(), white=False)
ck("clean up without 'White paper': paper keeps its colour", abs(fields(c)[6].astype(int) - fields(rgb)[6].astype(int)).max() == 0)

# ---- scan window
pdf_acquire.find_all = lambda *a, **k: []
dlg = pdf_scanui.ScanDialog()
dlg.show()
spin(400)
ck("no scanner: red message on top", dlg.warn.isVisible() and "have a scanner installed" in dlg.warn.text() and "#FF6B6B" in dlg.warn.styleSheet())
ck("no scanner: nothing to press", not (dlg.scan_btn.isEnabled() and dlg.scan_btn.isVisible()))
ck("scans in colour, clean up off", dlg.mode.currentText() == "Colour" and not dlg.clean.isChecked())
pdf_acquire.find_all = lambda *a, **k: [pdf_acquire.Device("escl", "Test scanner", "http://192.168.1.2/eSCL")]
dlg.find()
spin(400)
ck("scanner found: message gone, Scan works", not dlg.warn.isVisible() and dlg.scan_btn.isEnabled())
dlg.close()

# ---- signing
d = pdf_signpad.DrawSignatureDialog()
d.show()
spin()
pad = d.pad
QTest.mousePress(pad, Qt.LeftButton, Qt.NoModifier, QPoint(50, 50))
QTest.mouseMove(pad, QPoint(90, 90))
QTest.mouseRelease(pad, Qt.LeftButton, Qt.NoModifier, QPoint(90, 90))
ck("mouse draws", len(pad.strokes) == 1 and len(pad.strokes[0][2]) >= 2)
pad.clear()

pen = QPointingDevice("pen", 1, QInputDevice.DeviceType.Stylus, QPointingDevice.PointerType.Pen,
                      QInputDevice.Capability.Position | QInputDevice.Capability.Pressure, 1, 1)


def tablet(t, x, y, pr, button=Qt.LeftButton):
    p = QPointF(x, y)
    QApplication.sendEvent(pad, QTabletEvent(t, pen, p, QPointF(pad.mapToGlobal(p)), pr, 0, 0, 0, 0, 0, Qt.NoModifier, button,
                                             Qt.LeftButton if t != QEvent.TabletRelease else Qt.NoButton))


tablet(QEvent.TabletMove, 20, 20, 0, Qt.NoButton)
ck("pen in the air draws nothing", not pad.strokes)
tablet(QEvent.TabletPress, 100, 100, 0.1)
for i in range(1, 30):
    tablet(QEvent.TabletMove, 100 + 10 * i, 100, 0.1 + 0.03 * i, Qt.NoButton)
tablet(QEvent.TabletRelease, 400, 100, 0)
tablet(QEvent.TabletMove, 450, 200, 0, Qt.NoButton)
ck("pen draws one line", len(pad.strokes) == 1 and len(pad.strokes[0][2]) == 30, [len(s[2]) for s in pad.strokes])
img = pad.to_image()


def thick(x):
    return sum(img.pixelColor(x, y).alpha() > 100 for y in range(img.height()))


ck("pressing harder: thicker line", thick(int(img.width() * .9)) > 1.8 * thick(int(img.width() * .12)), (thick(int(img.width() * .12)), thick(int(img.width() * .9))))
pad.clear()

if sys.platform == "darwin":
    m = pdf_signpad.mac_touch()
    ck("Mac: trackpad reader starts", m is not None)
    ck("Mac: asks nothing of an event without touches", m.points() is None)
    m.hold_pointer(True)
    m.hold_pointer(False)


class FakeMac:
    held, now = False, []

    def points(self):
        return self.now

    def hold_pointer(self, on):
        self.held = on


fake = FakeMac()
real = pdf_signpad.mac_touch
pdf_signpad.mac_touch = lambda: fake
QTest.mouseClick(d.touch_btn, Qt.LeftButton)
ck("trackpad: pointer is held while signing", pad.touch and fake.held)
dev = QTest.createTouchDevice(QInputDevice.DeviceType.TouchPad)


def finger(kind, pts):
    from PySide6.QtGui import QEventPoint, QTouchEvent
    fake.now = pts
    st = {QEvent.TouchBegin: QEventPoint.State.Pressed, QEvent.TouchUpdate: QEventPoint.State.Updated, QEvent.TouchEnd: QEventPoint.State.Released}[kind]
    QApplication.sendEvent(pad, QTouchEvent(kind, dev, Qt.NoModifier, [QEventPoint(1, st, QPointF(9, 9), QPointF(9, 9))]))


for part in (0.1, 0.6):                                        # two letters, finger lifted in between
    finger(QEvent.TouchBegin, [(part, 0.3)])
    for i in range(1, 10):
        finger(QEvent.TouchUpdate, [(part + 0.02 * i, 0.3 + 0.03 * i)])
    finger(QEvent.TouchEnd, [])
ck("trackpad: two strokes without any click", len(pad.strokes) == 2 and abs(pad.strokes[1][2][0].x() - 0.6 * pad.width()) < 1, len(pad.strokes))
QTest.keyClick(pad, Qt.Key_A)
ck("trackpad: any key ends it, pointer free again", not pad.touch and not fake.held)
QTest.mouseClick(d.touch_btn, Qt.LeftButton)
d.reject()
ck("closing the window always frees the pointer", not fake.held)

pdf_signpad.mac_touch = lambda: None
d.show()
d.activateWindow()
QTest.qWaitForWindowActive(d, 3000)
spin(300)
pad.clear()
QTest.mouseClick(d.touch_btn, Qt.LeftButton)
pad.setFocus()
spin(100)
ck("touchpad mode is on", pad.touch, (d.isActiveWindow(), pad.hasFocus()))
pad.cursor().setPos(pad.mapToGlobal(QPoint(60, 60)))
QTest.mouseMove(pad, QPoint(80, 80))
ck("touchpad without Space: nothing is drawn", not pad.strokes)
QTest.keyPress(pad, Qt.Key_Space)
ck("Space puts the pen down", pad._down and len(pad.strokes) == 1, (pad.touch, pad._down, len(pad.strokes)))
for i in range(8):
    q = QPointF(90 + 10 * i, 90)                                  # sent directly: some test computers have no mouse
    QApplication.sendEvent(pad, QMouseEvent(QEvent.MouseMove, q, QPointF(pad.mapToGlobal(q)), Qt.NoButton, Qt.NoButton, Qt.NoModifier))
QTest.keyRelease(pad, Qt.Key_Space)
QTest.mouseMove(pad, QPoint(300, 200))
ck("Space + moving draws without clicking", len(pad.strokes) == 1 and len(pad.strokes[0][2]) >= 8, [len(s[2]) for s in pad.strokes])
QTest.keyClick(pad, Qt.Key_Return)
ck("Enter ends it, the window stays open", not pad.touch and d.isVisible())
print("failed:", bad)
os._exit(1 if bad else 0)
