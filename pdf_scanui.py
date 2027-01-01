"""The "Scan from …" window of Digonto PDF: scanner (network / USB) or camera -> pages -> one PDF (+ OCR)."""
try:
    from digonto_i18n import tr as _t
except ImportError:  # pragma: no cover
    def _t(s):
        return s

import threading
import time

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap, QPolygonF, QTransform
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QHBoxLayout, QInputDialog, QLabel,
                               QListWidget, QListWidgetItem, QMessageBox, QProgressBar, QPushButton, QStackedWidget,
                               QVBoxLayout, QWidget)

import digonto_ui as ui
import pdf_acquire as acq

try:
    from PySide6.QtMultimedia import QCamera, QMediaCaptureSession, QMediaDevices, QVideoSink
    HAVE_CAMERA = True
except Exception:  # noqa: BLE001
    HAVE_CAMERA = False


def jpeg_bytes(img, quality=88):
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "JPEG", quality)
    return bytes(ba)


class _Bridge(QObject):
    found = Signal(list)
    pages = Signal(list, int, str)          # [bytes], dpi, error
    done = Signal(bytes, str)


class CornerView(QWidget):
    """a photo with the 4 page corners you can drag"""

    def __init__(self):
        super().__init__()
        self.img = None
        self.pts = []                       # fractions 0..1
        self.drag = -1
        self.setMinimumSize(360, 360)
        self.setMouseTracking(True)

    def set_image(self, img, corners):
        self.img = img
        self.pts = [QPointF(x, y) for x, y in corners]
        self.update()

    def _area(self):
        if self.img is None:
            return QRectF()
        k = min((self.width() - 20) / self.img.width(), (self.height() - 20) / self.img.height())
        w, h = self.img.width() * k, self.img.height() * k
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def _screen(self, p):
        a = self._area()
        return QPointF(a.x() + p.x() * a.width(), a.y() + p.y() * a.height())

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(0, 0, 0, 90))
        if self.img is None:
            p.end()
            return
        p.drawImage(self._area(), self.img)
        poly = QPolygonF([self._screen(x) for x in self.pts])
        p.setPen(QPen(QColor("#FF6F8E"), 2.5))
        p.setBrush(QColor(255, 111, 142, 40))
        p.drawPolygon(poly)
        p.setBrush(QColor("#FFFFFF"))
        for q in poly:
            p.drawEllipse(q, 9, 9)
        p.end()

    def mousePressEvent(self, e):
        pos = e.position()
        best = min(range(len(self.pts)), key=lambda i: (self._screen(self.pts[i]) - pos).manhattanLength(),
                   default=-1)
        if best >= 0 and (self._screen(self.pts[best]) - pos).manhattanLength() < 40:
            self.drag = best

    def mouseMoveEvent(self, e):
        if self.drag < 0:
            return
        a = self._area()
        x = min(1.0, max(0.0, (e.position().x() - a.x()) / a.width()))
        y = min(1.0, max(0.0, (e.position().y() - a.y()) / a.height()))
        self.pts[self.drag] = QPointF(x, y)
        self.update()

    def mouseReleaseEvent(self, _e):
        self.drag = -1

    def straight_page(self, paper="A4"):
        """the page inside the corners, made straight (perspective), at about 200 dpi on the paper size"""
        W, H = self.img.width(), self.img.height()
        src = QPolygonF([QPointF(p.x() * W, p.y() * H) for p in self.pts])

        def dist(a, b):
            return ((a.x() - b.x()) ** 2 + (a.y() - b.y()) ** 2) ** 0.5
        w = max(dist(src[0], src[1]), dist(src[3], src[2]))
        h = max(dist(src[0], src[3]), dist(src[1], src[2]))
        pw, ph = acq.PAPER.get(paper, acq.PAPER["A4"])
        if w > h:
            pw, ph = ph, pw
        if abs(w / max(h, 1) - pw / ph) < 0.25:                 # close to the paper: use its exact shape
            ow, oh = int(pw * 200), int(ph * 200)
        else:
            k = 1700 / max(w, h)
            ow, oh = int(w * k), int(h * k)
        dst = QPolygonF([QPointF(0, 0), QPointF(ow, 0), QPointF(ow, oh), QPointF(0, oh)])
        t = QTransform()
        if not QTransform.quadToQuad(src, dst, t):
            return self.img
        out = QImage(ow, oh, QImage.Format_RGB32)
        out.fill(Qt.white)
        p = QPainter(out)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setTransform(t)
        p.drawImage(0, 0, self.img)
        p.end()
        return out


class ScanDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_t("Scan"))
        self.resize(980, 700)
        self.result = None                   # PDF bytes
        self.pages = []                      # [(bytes, dpi or None)]
        self.devices = []
        self.busy = False
        self.br = _Bridge()
        self.br.found.connect(self._found)
        self.br.pages.connect(self._got_pages)
        self.br.done.connect(self._made)
        v = QVBoxLayout(self)
        self.warn = QLabel(_t("You don't have a scanner installed. Install a scanner first, then press “Look again”."))
        self.warn.setObjectName("dgNoScanner")
        self.warn.setWordWrap(True)
        self.warn.setAlignment(Qt.AlignCenter)
        self.warn.setStyleSheet("/*dg-keep*/QLabel#dgNoScanner{color:#FF6B6B; font-size:15px; font-weight:700; padding:9px;"
                                " border:1px solid #FF6B6B; border-radius:10px; background:rgba(255,90,90,0.10);}")
        self.warn.hide()
        v.addWidget(self.warn)
        # source + options
        top = QHBoxLayout()
        top.addWidget(QLabel(_t("Scan from")))
        self.src = QComboBox()
        self.src.setMinimumWidth(300)
        self.src.currentIndexChanged.connect(self._src_changed)
        self.src.activated.connect(self._src_activated)
        top.addWidget(self.src, 1)
        again = QPushButton(_t("Look again"))
        again.clicked.connect(self.find)
        top.addWidget(again)
        v.addLayout(top)
        opts = QHBoxLayout()
        self.mode = QComboBox()
        self.mode.addItems(list(acq.MODES))
        self.mode.setCurrentText("Colour")
        self.dpi = QComboBox()
        self.dpi.addItems(["150", "200", "300", "600"])
        self.dpi.setCurrentText("300")
        self.paper = QComboBox()
        self.paper.addItems(list(acq.PAPER))
        self.feeder = QCheckBox(_t("Document feeder (many pages)"))
        for lab, w in (("Colour", self.mode), ("dpi", self.dpi), ("Paper", self.paper)):
            opts.addWidget(QLabel(lab))
            opts.addWidget(w)
        opts.addWidget(self.feeder)
        opts.addStretch(1)
        v.addLayout(opts)
        # middle: scanner button / camera
        self.mid = QStackedWidget()
        sc = QWidget()
        sl = QVBoxLayout(sc)
        sl.addStretch(1)
        self.scan_btn = QPushButton(_t("Scan a page"))
        ui.primary(self.scan_btn)
        self.scan_btn.setMinimumHeight(44)
        self.scan_btn.clicked.connect(self.scan_now)
        sl.addWidget(self.scan_btn, 0, Qt.AlignCenter)
        self.hint = QLabel(_t("Looking for scanners …"))
        self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setWordWrap(True)
        sl.addWidget(self.hint)
        sl.addStretch(1)
        self.mid.addWidget(sc)
        cam = QWidget()
        cl = QVBoxLayout(cam)
        self.cam_stack = QStackedWidget()
        self.live = QLabel(_t("Starting the camera …"))
        self.live.setAlignment(Qt.AlignCenter)
        self.live.setMinimumHeight(320)
        self.cam_stack.addWidget(self.live)
        self.corners = CornerView()
        self.cam_stack.addWidget(self.corners)
        cl.addWidget(self.cam_stack, 1)
        crow = QHBoxLayout()
        self.shot = QPushButton(_t("Take picture"))
        ui.primary(self.shot)
        self.shot.clicked.connect(self.take_picture)
        self.retake = QPushButton(_t("Again"))
        self.retake.clicked.connect(lambda: self.cam_stack.setCurrentIndex(0))
        self.use = QPushButton(_t("Use this page"))
        ui.primary(self.use)
        self.use.clicked.connect(self.use_picture)
        for b in (self.shot, self.retake, self.use):
            crow.addWidget(b)
        crow.addStretch(1)
        crow.addWidget(QLabel(_t("Drag the white dots onto the page corners.")))
        cl.addLayout(crow)
        self.mid.addWidget(cam)
        v.addWidget(self.mid, 1)
        # pages
        v.addWidget(QLabel(_t("Pages (drag to change the order, Delete removes one):")))
        self.strip = QListWidget()
        self.strip.setViewMode(QListWidget.IconMode)
        self.strip.setIconSize(QSize(96, 130))
        self.strip.setFixedHeight(170)
        self.strip.setFlow(QListWidget.LeftToRight)
        self.strip.setWrapping(False)
        self.strip.setDragDropMode(QAbstractItemView.InternalMove)
        self.strip.setMovement(QListWidget.Snap)
        v.addWidget(self.strip)
        # finish
        bottom = QHBoxLayout()
        self.clean = QCheckBox(_t("Clean up (straight, white paper)"))
        self.clean.setToolTip(_t("Off: every colour stays exactly as scanned. On: the paper becomes white and the text darker."))
        self.clean.setChecked(False)
        self.ocr = QCheckBox(_t("Make the text searchable (OCR)"))
        self.ocr.setChecked(True)
        self.lang = QComboBox()
        try:
            import pdf_scan
            for name, code in pdf_scan.LANGUAGES:
                self.lang.addItem(name, code)
            if not pdf_scan.tessdata_ok():
                self.ocr.setChecked(False)
                self.ocr.setEnabled(False)
        except Exception:  # noqa: BLE001
            self.ocr.setEnabled(False)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.progress.setMaximumWidth(160)
        bottom.addWidget(self.clean)
        bottom.addWidget(self.ocr)
        bottom.addWidget(self.lang)
        bottom.addStretch(1)
        bottom.addWidget(self.progress)
        cancel = QPushButton(_t("Cancel"))
        cancel.clicked.connect(self.reject)
        self.make = QPushButton(_t("Make PDF"))
        ui.primary(self.make)
        self.make.clicked.connect(self.make_pdf)
        bottom.addWidget(cancel)
        bottom.addWidget(self.make)
        v.addLayout(bottom)
        # camera
        self.camera = None
        self.session = None
        self.frame = None
        if HAVE_CAMERA:
            self.session = QMediaCaptureSession(self)
            self.sink = QVideoSink(self)
            self.session.setVideoSink(self.sink)
            self.sink.videoFrameChanged.connect(self._frame)
        self._fill_sources([])
        self.find()

    # ---- sources
    def _fill_sources(self, devs):
        keep = self.src.currentData()
        self.src.blockSignals(True)
        self.src.clear()
        for d in devs:
            self.src.addItem(d.label, ("dev", d))
        if HAVE_CAMERA:
            for c in QMediaDevices.videoInputs():
                self.src.addItem(f"Camera: {c.description()}", ("cam", c))
        if not self.src.count():
            self.src.addItem("No scanner or camera found yet", ("none", None))
        self.src.addItem("Network scanner by its address …", ("addr", None))
        idx = 0
        for i in range(self.src.count()):
            if keep is not None and self.src.itemData(i) and self.src.itemData(i)[0] == keep[0] and \
                    getattr(self.src.itemData(i)[1], "address", 1) == getattr(keep[1], "address", 2):
                idx = i
        self.src.setCurrentIndex(idx)
        self.src.blockSignals(False)
        self._src_changed()

    def find(self):
        self.warn.hide()
        self.hint.setText(_t("Looking for scanners on this computer and the home network …"))

        def work():
            try:
                devs = acq.find_all()
            except Exception:  # noqa: BLE001
                devs = []
            self.br.found.emit(devs)
        threading.Thread(target=work, daemon=True).start()

    def _found(self, devs):
        self.devices = devs
        self._fill_sources(devs)
        self.warn.setVisible(not devs)
        if not devs:
            self.hint.setText("Is it already installed? Switch it on and connect it (USB, or the same Wi-Fi as this computer). "
                              "You can also type its network address above, or use a camera.")

    def _src_changed(self, *_):
        data = self.src.currentData()
        if data is None:
            return
        kind, obj = data
        if kind == "cam":
            self.mid.setCurrentIndex(1)
            self.cam_stack.setCurrentIndex(0)
            self._start_camera(obj)
            self.feeder.setEnabled(False)
            return
        self._stop_camera()
        self.mid.setCurrentIndex(0)
        self.feeder.setEnabled(kind == "dev")
        self.scan_btn.setEnabled(kind == "dev")
        if kind != "dev":
            return
        self.hint.setText(f"Put the page on {obj.name} and press “Scan a page”."
                          + ("" if obj.kind != "escl" else " For many pages: put them into the feeder and tick "
                                                           "“Document feeder”."))

    def _src_activated(self, _i):
        data = self.src.currentData()
        if not data or data[0] != "addr":
            return
        addr, ok = QInputDialog.getText(self, _t("Network scanner"), "Its address (e.g. 192.168.1.20):")
        if not (ok and addr.strip()):
            return
        try:
            d = acq.escl_device(addr)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, _t("Scanner"), str(e))
            return
        self.devices.append(d)
        self.warn.hide()
        self._fill_sources(self.devices)
        for i in range(self.src.count()):
            dd = self.src.itemData(i)
            if dd and dd[0] == "dev" and dd[1].address == d.address:
                self.src.setCurrentIndex(i)

    # ---- scanner
    def scan_now(self):
        data = self.src.currentData()
        if not data or data[0] != "dev" or self.busy:
            return
        dev = data[1]
        dpi = int(self.dpi.currentText())
        kw = dict(dpi=dpi, mode=self.mode.currentText(), paper=self.paper.currentText(),
                  feeder=self.feeder.isChecked() and self.feeder.isEnabled())
        self._busy(True, "Scanning …")

        def work():
            try:
                pages = acq.scan(dev, **kw)
                self.br.pages.emit(pages, dpi, "")
            except Exception as e:  # noqa: BLE001
                self.br.pages.emit([], dpi, str(e))
        threading.Thread(target=work, daemon=True).start()

    def _got_pages(self, pages, dpi, err):
        self._busy(False)
        if err:
            QMessageBox.warning(self, _t("Scan"), f"The scanner did not scan:\n{err}")
            return
        for p in pages:
            self._add_page(p, dpi)
        self.hint.setText(f"{len(self.pages)} page(s). Put the next page in and scan again, or press “Make PDF”.")

    # ---- camera
    def _start_camera(self, dev):
        self._stop_camera()
        self.camera = QCamera(dev, self)
        self.session.setCamera(self.camera)
        best = None
        for f in dev.videoFormats():
            r = f.resolution()
            score = -r.width() * r.height() if f.maxFrameRate() >= 10 else 0
            if best is None or score < best[0]:
                best = (score, f)
        if best:
            self.camera.setCameraFormat(best[1])
        self.camera.start()

    def _stop_camera(self):
        if self.camera is not None:
            self.camera.stop()
            self.camera.deleteLater()
            self.camera = None

    def _frame(self, f):
        self.frame = f
        if self.cam_stack.currentIndex() == 0 and self.isVisible():
            img = f.toImage()
            if not img.isNull():
                self.live.setPixmap(QPixmap.fromImage(img).scaled(self.live.size(), Qt.KeepAspectRatio,
                                                                   Qt.SmoothTransformation))

    def take_picture(self, img=None):
        if img is None:
            if self.frame is None:
                return
            img = self.frame.toImage()
        if img.isNull():
            return
        img = img.convertToFormat(QImage.Format_RGB32)
        import numpy as np
        g = img.convertToFormat(QImage.Format_Grayscale8)
        a = np.frombuffer(g.constBits(), np.uint8, count=g.bytesPerLine() * g.height()).reshape(
            g.height(), g.bytesPerLine())[:, :g.width()]
        self.corners.set_image(img, acq.find_page_corners(a))
        self.cam_stack.setCurrentIndex(1)

    def use_picture(self):
        if self.corners.img is None:
            return
        page = self.corners.straight_page(self.paper.currentText())
        self._add_page(jpeg_bytes(page), None)
        self.cam_stack.setCurrentIndex(0)

    # ---- pages
    def _add_page(self, data, dpi):
        self.pages.append((data, dpi))
        img = QImage.fromData(data)
        it = QListWidgetItem(QIcon(QPixmap.fromImage(img.scaled(192, 260, Qt.KeepAspectRatio,
                                                                 Qt.SmoothTransformation))), str(len(self.pages)))
        it.setData(Qt.UserRole, len(self.pages) - 1)
        self.strip.addItem(it)
        self.make.setText(f"Make PDF ({self.strip.count()} page{'s' if self.strip.count() != 1 else ''})")

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self.strip.hasFocus():
            for it in self.strip.selectedItems():
                self.strip.takeItem(self.strip.row(it))
            self.make.setText(f"Make PDF ({self.strip.count()} pages)")
            return
        super().keyPressEvent(e)

    def _busy(self, on, text=""):
        self.busy = on
        self.progress.setVisible(on)
        self.progress.setRange(0, 0)
        for w in (self.scan_btn, self.make, self.src):
            w.setEnabled(not on)
        if text:
            self.hint.setText(text)

    def make_pdf(self):
        order = [self.strip.item(i).data(Qt.UserRole) for i in range(self.strip.count())]
        if not order:
            QMessageBox.information(self, _t("Scan"), "Scan or take a picture of a page first.")
            return
        pages = [self.pages[i] for i in order]
        clean = self.clean.isChecked()
        ocr = self.ocr.isChecked() and self.ocr.isEnabled()
        lang = self.lang.currentData() or "eng"
        paper = self.paper.currentText()
        self._busy(True, "Making the PDF …")

        def work():
            try:
                self.br.done.emit(build_pdf(pages, paper, clean, ocr, (lang,) if lang == "eng" else (lang, "eng")),
                                  "")
            except Exception as e:  # noqa: BLE001
                self.br.done.emit(b"", str(e))
        threading.Thread(target=work, daemon=True).start()

    def _made(self, pdf, err):
        self._busy(False)
        if err:
            QMessageBox.warning(self, _t("Scan"), f"Could not make the PDF:\n{err}")
            return
        self.result = pdf
        self.accept()

    def done(self, r):
        self._stop_camera()
        super().done(r)


def build_pdf(pages, paper="A4", clean=True, ocr=True, languages=("eng",)):
    """[(picture bytes, dpi or None)] -> PDF bytes; clean = straighten + white paper (grey pages)"""
    import pymupdf as fitz
    import numpy as np
    out = []
    for data, dpi in pages:
        if clean:
            import pdf_scan
            pix = fitz.Pixmap(data)
            if pix.alpha:
                pix = fitz.Pixmap(pix, 0)
            if pix.n >= 3:
                if pix.n > 3:
                    pix = fitz.Pixmap(fitz.csRGB, pix)
                rgb = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width * 3]
                rgb = rgb.reshape(pix.height, pix.width, 3).copy()
                if pdf_scan.is_colour(rgb):                     # logos, photos, stamps keep their colours
                    data = pdf_scan.rgb_to_jpeg(pdf_scan.clean_rgb(rgb))
                    out.append((data, dpi))
                    continue
                pix = fitz.Pixmap(fitz.csGRAY, pix)
            a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width].copy()
            data = pdf_scan.gray_to_jpeg(pdf_scan.clean_gray(a))
        out.append((data, dpi))
    pdf = acq.pages_to_pdf(out, paper)
    if ocr:
        import pdf_scan
        doc = fitz.open(stream=pdf, filetype="pdf")
        for page in doc:
            try:
                pdf_scan.ocr_page(page, languages)
            except Exception:  # noqa: BLE001 - a page without text is fine
                pass
        pdf = doc.tobytes(garbage=3, deflate=True)
        doc.close()
    return pdf


def stamp_name():
    return time.strftime("Scan %Y-%m-%d %H-%M.pdf")
