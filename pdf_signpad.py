"""Draw a signature: with a pen (tablet, with pressure), a finger on a touch screen, the mouse - or the trackpad by
touch alone, without clicking.

Trackpad on a Mac: the whole trackpad is the paper, like in Apple's Preview. Finger down = pen down. The mouse pointer
stands still meanwhile; any key ends it. Windows and Linux do not tell programs where a finger is on the trackpad, so
there the pen follows the pointer while the Space key is held (still no clicking)."""
try:
    from digonto_i18n import tr as _t
except ImportError:  # pragma: no cover
    def _t(s):
        return s

import sys

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QInputDevice, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPushButton, QSlider,
                               QVBoxLayout, QWidget)

MAC = sys.platform == "darwin"


class _MacTouch:
    """where the fingers are on the Mac's trackpad (0..1, top left = 0,0), read from the event macOS is delivering.
    Qt gives only places on the screen for trackpad touches."""
    GESTURE, DIRECT = 29, 37                 # NSEventType with touches in it: asking any other one is an error
    TOUCHING = 1 | 2 | 4                     # NSTouchPhase began | moved | stationary

    def __init__(self):
        import ctypes
        import ctypes.util
        self.c = ctypes

        class Point(ctypes.Structure):
            _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]
        o = ctypes.CDLL(ctypes.util.find_library("objc") or "/usr/lib/libobjc.A.dylib")
        o.objc_getClass.restype = o.sel_registerName.restype = ctypes.c_void_p
        o.objc_getClass.argtypes = o.sel_registerName.argtypes = [ctypes.c_char_p]
        addr = ctypes.cast(o.objc_msgSend, ctypes.c_void_p).value
        ptr, num = ctypes.c_void_p, ctypes.c_ulong

        def fn(name, res, *args):
            call, sel = ctypes.CFUNCTYPE(res, ptr, ptr, *args)(addr), o.sel_registerName(name)
            return lambda obj, *a: call(obj, sel, *a)
        self.app = fn(b"sharedApplication", ptr)(o.objc_getClass(b"NSApplication"))
        self.current = fn(b"currentEvent", ptr)
        self.type = fn(b"type", num)
        self.touches = fn(b"touchesMatchingPhase:inView:", ptr, num, ptr)
        self.all = fn(b"allObjects", ptr)
        self.count = fn(b"count", num)
        self.item = fn(b"objectAtIndex:", ptr, num)
        self.where = fn(b"normalizedPosition", Point)
        self.cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        self.cg.CGAssociateMouseAndMouseCursorPosition.argtypes = [ctypes.c_uint32]

    def points(self):
        """[(x, y)] or None when the current event has no touches to read"""
        ev = self.current(self.app)
        if not ev or self.type(ev) not in (self.GESTURE, self.DIRECT):
            return None
        arr = self.all(self.touches(ev, self.TOUCHING, None))
        out = []
        for i in range(self.count(arr)):
            p = self.where(self.item(arr, i))
            out.append((p.x, 1.0 - p.y))
        return out

    def hold_pointer(self, on):
        self.cg.CGAssociateMouseAndMouseCursorPosition(0 if on else 1)


def mac_touch():
    if not MAC:
        return None
    try:
        return _MacTouch()
    except Exception:  # noqa: BLE001 - then the Space key way is used
        return None


class SignaturePad(QWidget):
    touchEnded = Signal()

    def __init__(self):
        self.touch = False         # trackpad mode (known before Qt sends the first event)
        self.mac = None
        super().__init__()
        self.setMinimumSize(640, 240)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.strokes = []          # [color, width, [QPointF], [pressure 0..1] or None]
        self.color = QColor("#000000")
        self.pen_width = 3
        self._down = False         # the finger / the Space key
        self._pen = False          # a tablet pen is on the paper
        self.setCursor(Qt.CrossCursor)

    def clear(self):
        self.strokes = []
        self._down = False
        self.update()

    def undo(self):
        if self.strokes:
            self.strokes.pop()
            self.update()

    def _start(self, pos, pressure=None):
        self.strokes.append([QColor(self.color), self.pen_width, [QPointF(pos)], None if pressure is None else [pressure]])
        self.update()

    def _add(self, pos, pressure=None):
        s = self.strokes[-1]
        if (pos - s[2][-1]).manhattanLength() < 0.5:
            return
        s[2].append(QPointF(pos))
        if s[3] is not None:
            s[3].append(s[3][-1] if pressure is None else pressure)
        self.update()

    # ---- mouse, and a finger on a touch screen (Qt sends it as the mouse)
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and not self.touch:
            self._start(e.position())

    def mouseMoveEvent(self, e):
        if self.touch:
            if self.mac is None and self._down and self.strokes:
                self._add(e.position())
        elif e.buttons() & Qt.LeftButton and self.strokes:
            self._add(e.position())

    # ---- pen of a graphics tablet or tablet PC: pressing harder makes the line thicker
    def tabletEvent(self, e):
        t = e.type()
        if t == QEvent.TabletPress and e.button() == Qt.LeftButton:
            self._pen = True
            self._start(e.position(), self._pressure(e))
        elif t == QEvent.TabletMove and self._pen and self.strokes:
            self._add(e.position(), self._pressure(e))
        elif t == QEvent.TabletRelease:
            self._pen = False
        e.accept()                                   # no second line from the mouse

    @staticmethod
    def _pressure(e):
        if e.device() is not None and not e.device().hasCapability(QInputDevice.Capability.Pressure):
            return 0.5
        return max(0.02, min(1.0, e.pressure()))

    # ---- trackpad by touch
    def start_touch(self):
        self.mac = mac_touch()
        self.touch = True
        self._down = False
        if self.mac is not None:
            self.setAttribute(Qt.WA_AcceptTouchEvents, True)
            self.setAttribute(Qt.WA_TouchPadAcceptSingleTouchEvents, True)
            self.setMinimumHeight(400)               # the shape of a trackpad
            self.cursor_to_middle()
            self.mac.hold_pointer(True)
        self.setFocus()
        self.update()

    def cursor_to_middle(self):
        """touches go to the widget under the pointer, so it has to stand on the paper"""
        if not self.rect().contains(self.mapFromGlobal(self.cursor().pos())):
            self.cursor().setPos(self.mapToGlobal(self.rect().center()))

    def stop_touch(self):
        if not self.touch:
            return
        self.touch = self._down = False
        if self.mac is not None:
            self.mac.hold_pointer(False)
            self.setAttribute(Qt.WA_AcceptTouchEvents, False)
            self.setAttribute(Qt.WA_TouchPadAcceptSingleTouchEvents, False)
            self.mac = None
        self.update()
        self.touchEnded.emit()

    def finger(self, points):
        """points: the fingers now on the trackpad (0..1); exactly one draws, none lifts the pen"""
        if len(points) != 1:
            self._down = False
            return
        x, y = points[0]
        pos = QPointF(x * self.width(), y * self.height())
        if self._down and self.strokes:
            self._add(pos)
        else:
            self._down = True
            self._start(pos)

    def event(self, e):
        if self.touch and self.mac is not None and e.type() in (QEvent.TouchBegin, QEvent.TouchUpdate, QEvent.TouchEnd,
                                                                QEvent.TouchCancel):
            if e.type() in (QEvent.TouchEnd, QEvent.TouchCancel):
                self._down = False
            else:
                pts = self.mac.points()
                if pts is not None:
                    self.finger(pts)
            e.accept()
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        if not self.touch:
            return super().keyPressEvent(e)
        if self.mac is None and e.key() == Qt.Key_Space:
            if not e.isAutoRepeat():
                self._down = True
                self._start(QPointF(self.mapFromGlobal(self.cursor().pos())))
            return
        if e.key() not in (Qt.Key_Shift, Qt.Key_Control, Qt.Key_Meta, Qt.Key_Alt):
            self.stop_touch()

    def keyReleaseEvent(self, e):
        if self.touch and e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self._down = False
            if self.strokes and len(self.strokes[-1][2]) < 2:          # Space without moving: no dot
                self.strokes.pop()
                self.update()
            return
        super().keyReleaseEvent(e)

    def focusOutEvent(self, e):                      # never leave the pointer standing still
        self.stop_touch()
        super().focusOutEvent(e)

    def hideEvent(self, e):
        self.stop_touch()
        super().hideEvent(e)

    # ---- drawing
    @staticmethod
    def path_for(pts):
        path = QPainterPath(pts[0])
        if len(pts) == 1:
            path.lineTo(pts[0] + QPointF(0.1, 0.1))
            return path
        for i in range(1, len(pts) - 1):
            mid = (pts[i] + pts[i + 1]) / 2
            path.quadTo(pts[i], mid)
        path.lineTo(pts[-1])
        return path

    def paint_strokes(self, p, scale=1.0, offset=QPointF(0, 0)):
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(Qt.NoBrush)
        for color, width, pts, press in self.strokes:
            pts = [(q - offset) * scale for q in pts]
            pen = QPen(color, width * scale, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            if press is None or len(pts) < 2:
                p.setPen(pen)
                p.drawPath(self.path_for(pts))
                continue
            for i in range(1, len(pts)):             # pen: every short piece has its own thickness
                pen.setWidthF(width * scale * (0.35 + 1.3 * (press[i - 1] + press[i]) / 2))
                p.setPen(pen)
                a = pts[i - 1] if i == 1 else (pts[i - 2] + pts[i - 1]) / 2
                path = QPainterPath(a)
                path.quadTo(pts[i - 1], (pts[i - 1] + pts[i]) / 2)
                if i == len(pts) - 1:
                    path.lineTo(pts[i])
                p.drawPath(path)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), Qt.white)
        p.setPen(QPen(QColor("#BBBBBB"), 1, Qt.DashLine))
        y = int(self.height() * 0.72)
        p.drawLine(30, y, self.width() - 30, y)
        p.setPen(QColor("#8A8399"))
        if self.touch and self.mac is not None:
            text = _t("Sign with one finger on the trackpad - no clicking.\nPress any key when you are finished.")
        elif self.touch:
            text = _t("Hold the Space key and move your finger on the touchpad - no clicking.\nLet go of Space to lift the pen. Press Enter when you are finished.")
        else:
            text = _t("Sign here with a pen, your finger on a touch screen, or the mouse")
        if not self.strokes:
            p.drawText(self.rect().adjusted(20, 0, -20, 0), Qt.AlignCenter | Qt.TextWordWrap, text)
        elif self.touch:
            p.drawText(self.rect().adjusted(20, 8, -20, 0), Qt.AlignTop | Qt.AlignHCenter | Qt.TextWordWrap, text)
        self.paint_strokes(p)
        if self.touch:
            p.setPen(QPen(QColor("#D8456A"), 3))
            p.setBrush(Qt.NoBrush)
            p.drawRect(self.rect().adjusted(1, 1, -2, -2))
        p.end()

    def to_image(self, scale=4):
        """Transparent PNG, cropped to the ink."""
        if not self.strokes:
            return None
        bounds = QRectF()
        for _, w, pts, _p in self.strokes:
            for q in pts:
                bounds = bounds.united(QRectF(q.x() - w, q.y() - w, 2 * w, 2 * w))
        bounds = bounds.adjusted(-4, -4, 4, 4)
        img = QImage(int(bounds.width() * scale) + 1, int(bounds.height() * scale) + 1, QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        self.paint_strokes(p, scale, bounds.topLeft())
        p.end()
        return img


class DrawSignatureDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_t("Draw your signature"))
        lay = QVBoxLayout(self)
        self.pad = SignaturePad()
        self.pad.touchEnded.connect(self._touch_ended)
        lay.addWidget(self.pad, 1)
        row = QHBoxLayout()
        self.touch_btn = QPushButton(_t("Sign on the trackpad"))
        self.touch_btn.setToolTip(_t("Just touch the trackpad with one finger, no clicking"))
        self.touch_btn.setAutoDefault(False)
        self.touch_btn.clicked.connect(self.pad.start_touch)
        row.addWidget(self.touch_btn)
        row.addSpacing(10)
        row.addWidget(QLabel(_t("Color:")))
        self.color = QComboBox()
        for name, c in (("Black", "#000000"), ("Blue", "#1A3FA8"), ("Dark blue", "#0B2161"), ("Red", "#B00020")):
            self.color.addItem(name, c)
        self.color.currentIndexChanged.connect(lambda: setattr(self.pad, "color", QColor(self.color.currentData())))
        row.addWidget(self.color)
        row.addWidget(QLabel(_t("  Pen size:")))
        self.size = QSlider(Qt.Horizontal)
        self.size.setRange(1, 10)
        self.size.setValue(3)
        self.size.setFixedWidth(120)
        self.size.valueChanged.connect(lambda v: setattr(self.pad, "pen_width", v))
        row.addWidget(self.size)
        row.addStretch()
        u = QPushButton(_t("Undo stroke"))
        u.setAutoDefault(False)
        u.clicked.connect(self.pad.undo)
        c = QPushButton(_t("Clear"))
        c.setAutoDefault(False)
        c.clicked.connect(self.pad.clear)
        row.addWidget(u)
        row.addWidget(c)
        lay.addLayout(row)
        self.keep = QCheckBox(_t("Keep this signature for next time"))
        self.keep.setChecked(True)
        lay.addWidget(self.keep)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)

    def _touch_ended(self):
        if self.isVisible():
            self.buttons.button(QDialogButtonBox.Ok).setFocus()

    def done(self, r):
        self.pad.stop_touch()
        super().done(r)
