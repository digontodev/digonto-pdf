"""Digonto PDF as a reader: find text, select and copy it, mark it (highlight, underline, strike out), follow links.

Everything here works on one DocTab. Places on the page are in "displayed" points (what you see, after page rotation);
PyMuPDF gives and wants text places before rotation, links after it."""
try:
    from digonto_i18n import tr as _t
except ImportError:  # pragma: no cover
    def _t(s):
        return s

import time

try:
    import pymupdf as fitz
except ImportError:
    import fitz

from PySide6.QtCore import QObject, QRectF, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QKeySequence, QPainterPath, QPen, QShortcut
from PySide6.QtWidgets import (QApplication, QFrame, QGraphicsPathItem, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox,
                               QToolButton)


SELECT = QColor(64, 120, 255, 80)
FOUND = QColor(255, 196, 0, 95)
FOUND_NOW = QColor(232, 87, 126, 130)
MARKS = {"highlight": "Highlight", "underline": "Underline", "strike": "Strike out"}
MAX_HITS = 5000


def _qrect(r):
    return QRectF(r.x0, r.y0, r.width, r.height)


def _path_item(rects, color, z):
    path = QPainterPath()
    path.setFillRule(Qt.WindingFill)
    for r in rects:
        path.addRect(r)
    it = QGraphicsPathItem(path)
    it.setPen(QPen(Qt.NoPen))
    it.setBrush(QBrush(color))
    it.setZValue(z)
    it.setAcceptedMouseButtons(Qt.NoButton)
    return it


class FindBar(QFrame):
    """the small search bar over the page"""

    def __init__(self, reader, parent):
        super().__init__(parent)
        self.reader = reader
        self.setObjectName("dgFind")
        self.setStyleSheet(
            "#dgFind{background:#1D1548; border:1px solid rgba(255,255,255,0.18); border-radius:12px;}"
            "#dgFind QLineEdit{background:#15102F; color:#F3EAF7; border:1px solid rgba(255,255,255,0.16); border-radius:8px;"
            " padding:5px 9px; font-size:13px;}"
            "#dgFind QLineEdit:focus{border:1px solid #D8456A;}"
            "#dgFind QLabel{color:#BBA6CF; font-size:12px; background:transparent;}"
            "#dgFind QToolButton{border:none; border-radius:8px; background:transparent; color:#F3EAF7; font-size:15px;}"
            "#dgFind QToolButton:hover{background:rgba(255,255,255,0.10);}"
            "#dgFind QToolButton:disabled{color:#6E5C9E;}")
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 7, 7, 7)
        row.setSpacing(4)
        self.box = QLineEdit()
        self.box.setPlaceholderText(_t("Find in this PDF"))
        self.box.setFixedWidth(210)
        row.addWidget(self.box)
        self.info = QLabel("")
        self.info.setMinimumWidth(78)
        self.info.setAlignment(Qt.AlignCenter)
        row.addWidget(self.info)

        def b(text, tip, fn):
            w = QToolButton()
            w.setText(text)
            w.setToolTip(tip)
            w.setFixedSize(QSize(28, 28))
            w.setCursor(Qt.PointingHandCursor)
            w.setFocusPolicy(Qt.NoFocus)
            w.clicked.connect(fn)
            row.addWidget(w)
            return w
        self.prev = b("‹", _t("Previous (Shift+Enter)"), lambda: reader.step(-1))
        self.next = b("›", _t("Next (Enter)"), lambda: reader.step(1))
        b("×", _t("Close (Esc)"), reader.close_find)
        self.wait = QTimer(self)
        self.wait.setSingleShot(True)
        self.wait.setInterval(250)
        self.wait.timeout.connect(lambda: reader.search(self.box.text()))
        self.box.textChanged.connect(lambda _x: self.wait.start())
        for key, fn in ((Qt.Key_Return, 1), (Qt.Key_Enter, 1)):
            QShortcut(QKeySequence(key), self.box, activated=lambda d=fn: self._enter(d), context=Qt.WidgetShortcut)
            QShortcut(QKeySequence(Qt.ShiftModifier | key), self.box, activated=lambda: self._enter(-1), context=Qt.WidgetShortcut)
        QShortcut(QKeySequence(Qt.Key_Escape), self.box, activated=reader.close_find, context=Qt.WidgetShortcut)
        self.hide()

    def _enter(self, d):
        if self.wait.isActive() or self.box.text().strip() != self.reader.query:
            self.wait.stop()
            self.reader.search(self.box.text())
        else:
            self.reader.step(d)

    def place(self):
        self.adjustSize()
        self.move(max(4, self.parentWidget().width() - self.width() - 26), 12)


class Reader(QObject):
    def __init__(self, tab):
        super().__init__(tab)
        self.tab = tab
        self.view = tab.view
        self.words = None             # of the page on screen: [(displayed rect, unrotated Rect, text, line id)]
        self.links = None
        self.anchor = self.end = None
        self.sel_item = None
        self.query = ""
        self.hits = []                # [(page, [unrotated rects])] in page order
        self.now = -1
        self.hit_items = []
        self._scan = None             # (pages still to look at)
        self._from = 0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._scan_some)
        self.bar = FindBar(self, self.view)
        v = self.view
        v.readPress.connect(self.press)
        v.readMove.connect(self.drag)
        v.readRelease.connect(self.release)
        v.readDouble.connect(self.pick_word)
        v.readMenu.connect(self.menu)
        v.hovered.connect(self.hover)
        self._pressed_link = None

    # ---- the page on screen changed
    def page_shown(self):
        self.words = self.links = None
        self.clear_selection()
        self._draw_hits()

    def doc_changed(self):
        """pages or text changed: the old places are wrong now"""
        if self.query and self.bar.isVisible():
            self.search(self.query, jump=False)
        else:
            self.reset_search()

    def _load(self):
        if self.words is None:
            page = self.tab.page()
            rm = page.rotation_matrix
            self.words = []
            for x0, y0, x1, y1, text, block, line, _n in page.get_text("words"):
                r = fitz.Rect(x0, y0, x1, y1)
                self.words.append((_qrect((r * rm).normalize()), r, text, (block, line)))
        return self.words

    def _links(self):
        if self.links is None:
            try:
                self.links = [(_qrect(fitz.Rect(ln["from"])), ln) for ln in self.tab.page().get_links()]
            except Exception:  # noqa: BLE001 - a broken link must not stop the reader
                self.links = []
        return self.links

    # ---- select and copy
    def _nearest(self, p, limit=None):
        best, dist = None, 1e9
        for i, (r, _u, _t2, _l) in enumerate(self._load()):
            dx = max(r.left() - p.x(), 0, p.x() - r.right())
            dy = max(r.top() - p.y(), 0, p.y() - r.bottom())
            d = dx + 4 * dy
            if d < dist:
                best, dist = i, d
                if d == 0:
                    break
        return best if limit is None or dist <= limit else None

    def link_at(self, p):
        return next((ln for r, ln in self._links() if r.contains(p)), None)

    def press(self, p, shift):
        self.view.setFocus()
        self._pressed_link = None if shift else self.link_at(p)
        if shift and self.anchor is not None:
            self.end = self._nearest(p)
            self._draw_selection()
            return
        self.clear_selection()
        self.anchor = self._nearest(p, 60)

    def drag(self, p):
        if self.anchor is None:
            return
        end = self._nearest(p)
        if end != self.end:
            self.end = end
            self._pressed_link = None
            self._draw_selection()

    def release(self, p, moved):
        ln, self._pressed_link = self._pressed_link, None
        if not moved:
            if ln is not None and self.link_at(p) is not None:
                self.follow(ln)

    def pick_word(self, p):
        i = self._nearest(p, 6)
        if i is not None:
            self.anchor = self.end = i
            self._draw_selection()

    def select_all(self):
        if self._load():
            self.anchor, self.end = 0, len(self.words) - 1
            self._draw_selection()
        else:
            self._no_text()

    def clear_selection(self):
        self.anchor = self.end = None
        if self.sel_item is not None:
            if self.sel_item.scene():
                self.sel_item.scene().removeItem(self.sel_item)
            self.sel_item = None

    def selected(self):
        if self.anchor is None or self.end is None or not self.words:
            return []
        a, b = sorted((self.anchor, self.end))
        return self.words[a:b + 1]

    def _lines(self, which):
        """the selection as one box per line; which: 0 displayed, 1 before rotation"""
        out, last = [], None
        for w in self.selected():
            if out and w[3] == last:
                out[-1] = out[-1].united(w[0]) if which == 0 else out[-1] | w[1]
            else:
                out.append(QRectF(w[0]) if which == 0 else fitz.Rect(w[1]))
            last = w[3]
        return out

    def _draw_selection(self):
        if self.sel_item is not None and self.sel_item.scene():
            self.sel_item.scene().removeItem(self.sel_item)
        self.sel_item = _path_item(self._lines(0), SELECT, 4)
        self.view.scene().addItem(self.sel_item)

    def text(self):
        out, last = [], None
        for _r, _u, t, line in self.selected():
            if last is not None:
                out.append(" " if line == last else ("\n" if line[0] == last[0] else "\n\n"))
            out.append(t)
            last = line
        return "".join(out)

    def copy(self):
        t = self.text()
        if t:
            QApplication.clipboard().setText(t)
            self.tab.status.setText(_t("Copied"))
        else:
            self.tab.status.setText(_t("Drag over the text first, then copy."))

    def _no_text(self):
        self.tab.status.setText(_t("This page is a picture without text. Use OCR (make searchable) first."))

    # ---- marks
    def mark(self, kind):
        rects = self._lines(1)
        if not rects:
            self.tab.status.setText(_t("Drag over the text you want to mark first."))
            return
        self.tab.push_undo()
        page = self.tab.page()
        fn = {"highlight": page.add_highlight_annot, "underline": page.add_underline_annot, "strike": page.add_strikeout_annot}[kind]
        a = fn(rects)
        if kind == "highlight":
            a.set_colors(stroke=(1, 0.86, 0.2))
        a.update()
        self.tab.page_repainted()

    def mark_at(self, p):
        """the highlight / underline / strike-out under the mouse"""
        page = self.tab.page()
        q = fitz.Point(p.x(), p.y()) * page.derotation_matrix
        for a in page.annots(types=(fitz.PDF_ANNOT_HIGHLIGHT, fitz.PDF_ANNOT_UNDERLINE, fitz.PDF_ANNOT_STRIKE_OUT)):
            v = a.vertices or []
            for i in range(0, len(v) - 3, 4):
                if fitz.Quad(v[i:i + 4]).rect.contains(q):
                    return a.xref
        return None

    def unmark(self, xref):
        self.tab.push_undo()
        page = self.tab.page()
        for a in page.annots():
            if a.xref == xref:
                page.delete_annot(a)
                break
        self.tab.page_repainted()

    # ---- links
    def hover(self, p):
        if self.view.mode != "read":
            return
        ln = self.link_at(p)
        if ln is not None:
            self.view.viewport().setCursor(Qt.PointingHandCursor)
            self.view.viewport().setToolTip(ln.get("uri") or "")
        else:
            self.view.viewport().setToolTip("")
            over = any(r.contains(p) for r, _u, _t2, _l in self._load())
            self.view.viewport().setCursor(Qt.IBeamCursor if over else Qt.ArrowCursor)

    def follow(self, ln):
        kind = ln.get("kind")
        if kind in (fitz.LINK_GOTO, fitz.LINK_NAMED) and isinstance(ln.get("page"), int) and ln["page"] >= 0:
            self.tab.goto(ln["page"])
            return
        uri = ln.get("uri") or ""
        if not uri.lower().startswith(("http://", "https://", "mailto:")):
            self.tab.status.setText(_t("This kind of link is not opened, to keep your computer safe."))
            return
        shown = uri if len(uri) < 300 else uri[:300] + " …"
        box = QMessageBox(QMessageBox.Question, "Digonto PDF", _t("Open this link in your browser?") + "\n\n" + shown,
                          QMessageBox.Yes | QMessageBox.No, self.tab.window())
        box.setTextFormat(Qt.PlainText)
        box.setDefaultButton(QMessageBox.No)
        if box.exec() == QMessageBox.Yes:
            QDesktopServices.openUrl(QUrl(uri))

    def menu(self, p, where):
        m = QMenu(self.view)
        has = bool(self.selected())
        m.addAction(_t("Copy"), self.copy).setEnabled(has)
        m.addAction(_t("Select all text on this page"), self.select_all)
        m.addSeparator()
        for k, name in MARKS.items():
            m.addAction(_t(name), lambda k=k: self.mark(k)).setEnabled(has)
        x = self.mark_at(p)
        if x is not None:
            m.addAction(_t("Remove this mark"), lambda: self.unmark(x))
        m.addSeparator()
        m.addAction(_t("Find …"), self.open_find)
        m.exec(where)

    # ---- find
    def open_find(self):
        self.tab.close_preview()
        sel = self.text()
        self.bar.show()
        self.bar.place()
        self.bar.raise_()
        if sel and "\n" not in sel and len(sel) < 80:
            self.bar.box.setText(sel)
        self.bar.box.setFocus()
        self.bar.box.selectAll()

    def close_find(self):
        self.bar.wait.stop()
        self.bar.hide()
        self.reset_search()
        self.view.setFocus()

    def reset_search(self):
        self.timer.stop()
        self._scan = None
        self.query, self.hits, self.now = "", [], -1
        self._draw_hits()
        self._info()

    def search(self, text, jump=True):
        """looks through the pages a little at a time, so that big files never freeze the window"""
        self.reset_search()
        self.query = text.strip()
        if not self.query:
            return
        self._from = self.tab.cur
        self._jump = jump
        self._any_text = False
        self._scan = list(range(self.tab.count()))
        self._info()
        self.timer.start(0)

    def _scan_some(self):
        t0 = time.time()
        while self._scan and time.time() - t0 < 0.03 and len(self.hits) < MAX_HITS:
            n = self._scan.pop(0)
            try:
                page = self.tab.doc[n]
                found = page.search_for(self.query)
                if not found and not self._any_text:
                    self._any_text = bool(page.get_text("words"))
            except Exception:  # noqa: BLE001 - one broken page must not stop the search
                continue
            self._any_text = self._any_text or bool(found)
            self.hits += [(n, r) for r in found]
            if found and n == self.tab.cur:
                self._draw_hits()
        done = not self._scan or len(self.hits) >= MAX_HITS
        if done:
            self.timer.stop()
            self._scan = None
        if self.now < 0 and self.hits and (done or self.hits[-1][0] >= self._from):
            self.now = next((i for i, h in enumerate(self.hits) if h[0] >= self._from), 0)
            if self._jump:
                self._show_hit()
            else:
                self._draw_hits()
        self._info()

    def step(self, d):
        if not self.hits:
            return
        self.now = (self.now + d) % len(self.hits)
        self._show_hit()
        self._info()

    def _info(self):
        b = self.bar
        for w in (b.prev, b.next):
            w.setEnabled(bool(self.hits))
        if not self.query:
            b.info.setText("")
        elif self.hits:
            b.info.setText(f"{self.now + 1} / {len(self.hits)}" + (" …" if self._scan else ("+" if len(self.hits) >= MAX_HITS else "")))
        else:
            b.info.setText(_t("Searching …") if self._scan else _t("Not found"))
            if self._scan is None and not self._any_text:
                self.tab.status.setText(_t("This PDF is a scan without text. Use OCR (make searchable) first."))
        b.place()

    def _show_hit(self):
        n, _r = self.hits[self.now]
        if n != self.tab.cur:
            self.tab.goto(n)              # draws the hits through page_shown
        else:
            self._draw_hits()
        r = self._disp(self.hits[self.now][1])
        self.view.ensureVisible(r, 60, 90)

    def _disp(self, r):
        return _qrect((fitz.Rect(r) * self.tab.page().rotation_matrix).normalize())

    def _draw_hits(self):
        for it in self.hit_items:
            if it.scene():
                it.scene().removeItem(it)
        self.hit_items = []
        here = [(i, r) for i, (n, r) in enumerate(self.hits) if n == self.tab.cur]
        if not here:
            return
        for rects, col in (([self._disp(r) for i, r in here if i != self.now], FOUND),
                           ([self._disp(r) for i, r in here if i == self.now], FOUND_NOW)):
            if rects:
                it = _path_item(rects, col, 3)
                self.view.scene().addItem(it)
                self.hit_items.append(it)
