"""Digonto PDF - PDFs that official upload portals accept.

Government and other official upload portals convert every upload to PDF/A,
the archive format. Two things break that conversion, and Digonto used to add both:
  * text in a font that is not inside the file (the built-in "Helvetica")
  * pictures with a see-through background (a signature on a soft mask)
So everything Digonto writes now uses fonts that travel inside the file, and signatures are
drawn as solid ink shapes instead of see-through pictures.
`upload_copy` goes further for a file you are about to upload: forms and notes are flattened,
scripts, attachments, bookmarks and tags removed, and any page that would still break the
conversion is turned into a clean picture page.
"""
import math
import os

try:
    import pymupdf as fitz
except ImportError:
    import fitz
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
FONT_DIR = os.path.join(HERE, "assets", "fonts")

# the PDF built-in names used in the code -> a free font that is embedded instead
_FONTS = {
    "helv": ("DgSans", "NotoSans-Regular.ttf"),
    "hebo": ("DgSansBold", "NotoSans-Bold.ttf"),
    "tiro": ("DgSerif", "DejaVuSerif.ttf"),
    "tibo": ("DgSerifBold", "DejaVuSerif-Bold.ttf"),
    "cour": ("DgMono", "FiraMono-Regular.ttf"),
    "cobo": ("DgMonoBold", "FiraMono-Bold.ttf"),
}
_cache = {}
# a new resource name every run: a saved file holds a trimmed copy of the font (only the letters used) under the
# name of that run; reusing such a copy for new text would show empty boxes for letters it does not have
_RUN = f"{os.getpid() % 100000:05d}{int.from_bytes(os.urandom(2), 'big') % 1000:03d}"


def _free_name(page, nm):
    """a font resource name not yet used on this page by a trimmed (subset) font: a saved file holds only the
    letters it used under that name, and reusing it for new text would show empty boxes"""
    if page is None:
        return nm
    try:
        used = {f[4]: f[3] for f in page.get_fonts(full=True)}
    except Exception:
        return nm
    base, n = nm, 1
    while nm in used and "+" in (used[nm] or ""):
        n += 1
        nm = f"{base}n{n}"
    return nm


def font_kw(name, page=None):
    """keyword arguments for page.insert_text / insert_textbox: an embedded font instead of a built-in one"""
    nm, fn = _FONTS.get(name, (None, None))
    path = os.path.join(FONT_DIR, fn) if fn else None
    if path and os.path.exists(path):
        return {"fontname": _free_name(page, nm + _RUN), "fontfile": path}
    return {"fontname": name}


def is_picture_page(page):
    """a page that is one big picture with invisible text on top (a scan with OCR, or a page Save for upload made)"""
    try:
        imgs = page.get_image_info()
        area = abs(page.rect)
        if not any(abs(fitz.Rect(i["bbox"]) & page.rect) > 0.9 * area for i in imgs):
            return False
        spans = page.get_texttrace()
        return bool(spans) and all(sp.get("type") == 3 for sp in spans)
    except Exception:
        return False


def _font(name):
    if name not in _cache:
        kw = font_kw(name)
        _cache[name] = fitz.Font(fontfile=kw["fontfile"]) if "fontfile" in kw else fitz.Font(name)
    return _cache[name]


def text_length(text, name="helv", size=11):
    return _font(name).text_length(text, fontsize=size)


def finish(doc):
    """before saving: keep only the letters really used of the embedded fonts (small files)"""
    try:
        doc.subset_fonts()
    except Exception:
        pass


# ---------------------------------------------------------------- signatures
def _stencil_page(ink, rgb, w_pt, h_pt):
    """a one-page PDF holding the signature as a 1-bit stencil image (an /ImageMask) painted in its ink colour:
    one small image, no see-through picture, allowed in every PDF/A level"""
    rows, cols = ink.shape
    tmp = fitz.open()
    tp = tmp.new_page(width=w_pt, height=h_pt)
    x = tmp.get_new_xref()
    tmp.update_object(x, f"<< /Type /XObject /Subtype /Image /Width {cols} /Height {rows} /ImageMask true /BitsPerComponent 1 >>")
    tmp.update_stream(x, np.packbits(~ink, axis=1).tobytes())          # 0 = ink, 1 = leave the page as it is
    tmp.xref_set_key(tp.xref, "Resources", f"<< /XObject << /Sig {x} 0 R >> >>")
    c = tmp.get_new_xref()
    tmp.update_object(c, "<< >>")
    tmp.update_stream(c, f"q {rgb[0]:.4f} {rgb[1]:.4f} {rgb[2]:.4f} rg {w_pt:.4f} 0 0 {h_pt:.4f} 0 0 cm /Sig Do Q".encode())
    tmp.xref_set_key(tp.xref, "Contents", f"{c} 0 R")
    return tmp


def place_signature(page, rect_displayed, png):
    """rect_displayed: (x, y, w, h) in page coordinates as you see the page (rotation applied).
    A signature with a see-through background becomes one small stencil image in its ink colour, which office
    systems accept; a picture without see-through parts is placed as it is."""
    x, y, w, h = rect_displayed
    pix = fitz.Pixmap(png)
    r = fitz.Rect(x, y, x + w, y + h) * page.derotation_matrix
    if not pix.alpha:
        page.insert_image(r, stream=png, rotate=page.rotation, keep_proportion=False, overlay=True)
        return
    a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)
    # about 5 dots per point (~360 dpi) is plenty for a signature
    step = max(1, int(min(pix.width / max(w * 5, 1), pix.height / max(h * 5, 1))))
    a = a[::step, ::step]
    ink = a[..., 3] >= 128
    if not ink.any():
        return
    rgb = a[..., :3][ink].astype(np.float32).mean(axis=0) / 255.0
    page.show_pdf_page(r, _stencil_page(ink, rgb, w, h), 0, rotate=page.rotation, keep_proportion=False, overlay=True)


def unembedded_fonts(doc):
    """names of fonts used in the document that are not inside the file (upload portals often refuse those)"""
    out = set()
    for pg in doc:
        for f in pg.get_fonts(full=True):
            if f[1] in ("n/a", "") and f[2] != "Type3":
                out.add(f[3] or f[4])
    return sorted(out)


# ---------------------------------------------------------------- upload copy
def page_problems(doc, pno):
    """what on this page would stop an office system from accepting it"""
    out = []
    page = doc[pno]
    for f in page.get_fonts(full=True):
        if f[1] in ("n/a", "") and f[2] not in ("Type3",):
            out.append(f"font {f[3]} is not inside the file")
            break
    for im in page.get_images(full=True):
        if im[1]:                                   # has a soft mask: see-through picture
            out.append("see-through picture")
            break
    return out


def _picture_page(out, src, dpi):
    """the page as a clean picture, with its text kept as invisible text (embedded font) so it can still be
    searched, selected and copied - like a scanned page with OCR"""
    pg = out.new_page(width=src.rect.width, height=src.rect.height)
    pix = src.get_pixmap(dpi=dpi, alpha=False)
    pg.insert_image(pg.rect, stream=_jpeg(pix, 92))
    try:
        kw = font_kw("helv")
        for b in src.get_text("dict")["blocks"]:
            for ln in b.get("lines", []):
                dx, dy = ln.get("dir", (1, 0))
                ang = round(math.degrees(math.atan2(-dy, dx)) / 90.0) * 90 % 360
                for sp in ln["spans"]:
                    t = sp["text"]
                    if not t.strip():
                        continue
                    size = max(1.0, sp["size"])
                    if ang == 0:                       # stretch so the invisible words sit exactly over the visible ones
                        want = sp["bbox"][2] - sp["bbox"][0]
                        have = text_length(t, "helv", size) or 1
                        size = max(1.0, min(size * 3, size * want / have)) if want > 0 else size
                    pg.insert_text(fitz.Point(sp["origin"]), t, fontsize=size, render_mode=3, rotate=ang, **kw)
    except Exception:
        pass
    return pg


def needs_office_fix(data):
    """True when this PDF has something upload portals refuse (fonts not in the file, see-through pictures, forms, scripts)"""
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception:
        return False
    if doc.needs_pass or doc.is_encrypted:
        return False
    if doc.is_form_pdf:
        return True
    return any(page_problems(doc, i) for i in range(doc.page_count))


def office_ready(data, dpi=200):
    """for Save / Save as / Export / tool results: exactly what Save for upload does (every page a 200 dpi picture
    with invisible searchable text) (that is what upload portals accepted
    in tests; a lighter version that kept links and bookmarks was refused). Files with a password stay as they are."""
    try:
        doc = fitz.open(stream=data, filetype="pdf")
        if doc.needs_pass or doc.is_encrypted:
            return data
        doc.close()
        return upload_copy(data, as_picture=True, dpi=dpi)[0]
    except Exception:
        return data


def shrink_images(doc, max_dpi=215, target=200):
    """pictures shown sharper than max_dpi are scaled to target dpi (JPEG, RGB, no colour profile)"""
    done = set()
    for page in doc:
        for im in page.get_images(full=True):
            xref, smask, w, h, bpc = im[0], im[1], im[2], im[3], im[4]
            if xref in done or smask or bpc == 1 or w * h < 400 * 400:
                continue
            rects = page.get_image_rects(xref)
            if not rects:
                continue
            r = max(rects, key=lambda q: abs(q))
            if r.width <= 0 or r.height <= 0:
                continue
            dpi = max(w / (r.width / 72.0), h / (r.height / 72.0))
            if dpi <= max_dpi:
                continue
            try:
                pix = fitz.Pixmap(doc, xref)
                if pix.alpha or pix.colorspace is None or pix.colorspace.n != 1:
                    pix = fitz.Pixmap(fitz.csRGB, pix)           # also turns scanner / AdobeRGB colours into the right RGB
                    if pix.alpha:
                        pix = fitz.Pixmap(pix, 0)
                k = target / dpi
                small = fitz.Pixmap(pix, max(1, int(w * k)), max(1, int(h * k)), None)
                # the same picture object gets the smaller JPEG (page.replace_image left the old size behind as
                # a second, unused picture, so the file did not get smaller)
                doc.update_stream(xref, _jpeg(small, 90), compress=False)
                for key, val in (("Filter", "/DCTDecode"), ("Width", str(small.width)), ("Height", str(small.height)),
                                 ("BitsPerComponent", "8"), ("ColorSpace", "/DeviceGray" if small.n == 1 else "/DeviceRGB"),
                                 ("DecodeParms", "null"), ("Decode", "null"), ("Length", str(len(doc.xref_stream_raw(xref))))):
                    if val != "null" or doc.xref_get_key(xref, key)[0] != "null":
                        doc.xref_set_key(xref, key, val)
                done.add(xref)
            except Exception:
                continue


# ---------------------------------------------------------------- output that strict upload portals accept
# MuPDF 1.27 changed three things in the files it writes, and the Bundesagentur upload refused those files
# ("Dokument hinzufügen fehlgeschlagen", 25 Dec 2026): JPEGs are progressive, the catalog gets an /Info entry
# of its own, and the first /ID string is UTF-8 garbage. Acrobat writes none of that.
def _jpeg(pix, quality=90):
    """a plain (baseline) JPEG of a pixmap, like Acrobat and scanners write - never progressive (Qt's JPEG writer)"""
    try:
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtGui import QImage, QImageWriter
        if pix.n not in (1, 3) or pix.alpha:
            pix = fitz.Pixmap(fitz.csRGB, pix)
            if pix.alpha:
                pix = fitz.Pixmap(pix, 0)
        fmt = QImage.Format_Grayscale8 if pix.n == 1 else QImage.Format_RGB888
        samples = bytes(pix.samples)
        img = QImage(samples, pix.width, pix.height, pix.stride, fmt)
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.WriteOnly)
        w = QImageWriter(buf, b"jpeg")
        w.setQuality(quality)
        w.setProgressiveScanWrite(False)
        w.setOptimizedWrite(False)
        if not w.write(img):
            raise RuntimeError(w.errorString())
        buf.close()
        data = bytes(ba)
        if data[:2] == b"\xff\xd8":
            return data
    except Exception:
        pass
    return pix.tobytes("jpeg", jpg_quality=quality)


def _usual_profile(icc):
    """True for the plain screen profiles (sRGB, or the grey one MuPDF adds): without them the colours are the same.
    Any other profile (scanner, AdobeRGB, Display P3 ...) says what the colours really are and has to stay."""
    return any(w in icc for n in ("sRGB", "Artifex") for w in (n.encode(), n.encode("utf-16-be")))


def _plain_images(doc):
    """page pictures: DeviceRGB / DeviceGray instead of the ICC profile MuPDF adds to every JPEG.
    Only where that changes no colour: print colours (CMYK) and special profiles stay as they are."""
    for x in range(1, doc.xref_length()):
        try:
            if doc.xref_get_key(x, "Subtype")[1] != "/Image" or doc.xref_get_key(x, "Filter")[1] != "/DCTDecode":
                continue
            cs = doc.xref_get_key(x, "ColorSpace")
            if cs[0] == "array" and "ICCBased" in cs[1] or cs[0] == "xref":
                obj = doc.xref_object(int(cs[1].split()[0]), compressed=True) if cs[0] == "xref" else cs[1]
                if "ICCBased" in obj:
                    ref = int(obj.split("ICCBased")[1].split()[0])
                    n = int(doc.xref_get_key(ref, "N")[1])
                    if n not in (1, 3) or not _usual_profile(doc.xref_stream(ref) or b""):
                        continue
                    doc.xref_set_key(x, "ColorSpace", "/DeviceGray" if n == 1 else "/DeviceRGB")
        except Exception:
            continue


def _clean_catalog(doc):
    import re as _re
    cat = doc.pdf_catalog()
    obj = doc.xref_object(cat, compressed=True)
    new = _re.sub(r"/Info\s*(<<[^<>]*>>|null)", "", obj)
    if new != obj:
        doc.update_object(cat, new)


def tidy_bytes(res):
    """last step for every PDF we write: a proper /ID (same length, so nothing else moves)"""
    import re as _re
    m = _re.search(rb"/ID\s*\[\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*\]", res[-600:])
    if m and len(m.group(1)) == len(m.group(2)):
        start = len(res) - 600 if len(res) > 600 else 0
        a, b = m.span(1)
        res = res[:start + a] + m.group(2) + res[start + b:]
    return res


def write(doc, **kw):
    """doc.tobytes the way strict portals want it"""
    _plain_images(doc)
    _clean_catalog(doc)
    return tidy_bytes(doc.tobytes(**kw))


def upload_copy(data, as_picture=False, dpi=200, password=None, keep_nav=False):
    """make a copy that government upload portals accept. Returns (pdf bytes, pages turned into pictures)"""
    doc = fitz.open(stream=data, filetype="pdf")
    if doc.needs_pass:
        if not password or not doc.authenticate(password):
            raise RuntimeError("This PDF has a password. Remove it first (Unlock).")
    try:
        doc.bake(annots=True, widgets=True)          # form fields and notes become normal page content
    except Exception:
        pass
    try:
        doc.scrub(attached_files=True, clean_pages=False, embedded_files=True, hidden_text=False, javascript=True,
                  metadata=False, redactions=False, remove_links=False, reset_fields=False, reset_responses=False,
                  thumbnails=True, xml_metadata=True)
    except Exception:
        pass
    # pictures sharper than 200 dpi are scaled down: upload portals refused a page picture at 300 dpi and
    # accepted the same page at 200 dpi (also keeps the file small)
    shrink_images(doc)
    toc = doc.get_toc(simple=False) if keep_nav else []
    if not keep_nav:
        try:
            doc.set_toc([])                          # no bookmarks
        except Exception:
            pass
    cat = doc.pdf_catalog()
    for key in ("AcroForm", "StructTreeRoot", "MarkInfo", "OpenAction", "AA", "Names", "OCProperties") + (() if keep_nav else ("Outlines",)):
        try:
            doc.xref_set_key(cat, key, "null")
        except Exception:
            pass
    finish(doc)
    out = fitz.open()
    pictures = []
    for i in range(doc.page_count):
        if as_picture or page_problems(doc, i):
            pg = _picture_page(out, doc[i], dpi)
            if keep_nav:
                for ln in doc[i].get_links():
                    if ln.get("kind") == fitz.LINK_URI:
                        pg.insert_link(ln)
            pictures.append(i + 1)
        else:
            out.insert_pdf(doc, from_page=i, to_page=i, annots=False, links=keep_nav)
    if keep_nav and toc:
        try:
            out.set_toc(toc)
        except Exception:
            pass
    finish(out)                                       # the invisible text layer: only the letters used
    meta = {k: v for k, v in (doc.metadata or {}).items() if k in ("title", "author", "subject", "keywords")}
    meta.update(producer="Digonto PDF", creator="Digonto PDF")
    out.set_metadata(meta)
    res = write(out, garbage=4, deflate=True, clean=True, use_objstms=0)
    if res.startswith(b"%PDF-1.7"):                  # nothing newer than PDF 1.4 is used: say so
        res = b"%PDF-1.4" + res[8:]
    return res, pictures


# ---------------------------------------------------------------- normal save (like Acrobat)
def _xmp(meta):
    import datetime, html
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    e = lambda k: html.escape(meta.get(k) or "")
    return f"""<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmlns:pdf="http://ns.adobe.com/pdf/1.3/">
<dc:format>application/pdf</dc:format>
<dc:title><rdf:Alt><rdf:li xml:lang="x-default">{e("title")}</rdf:li></rdf:Alt></dc:title>
<dc:creator><rdf:Seq><rdf:li>{e("author")}</rdf:li></rdf:Seq></dc:creator>
<xmp:CreatorTool>Digonto PDF</xmp:CreatorTool><xmp:ModifyDate>{now}</xmp:ModifyDate><xmp:MetadataDate>{now}</xmp:MetadataDate>
<pdf:Producer>Digonto PDF</pdf:Producer>
</rdf:Description></rdf:RDF></x:xmpmeta>
<?xpacket end="w"?>"""


def normal_save(data, max_dpi=215, target=200, subset=True):
    """a normal PDF, the way Acrobat saves: everything stays editable (text is text, forms, links, bookmarks and notes
    stay), fonts we added travel inside the file, pictures sharper than 200 dpi are scaled down (an upload portal
    refused a 300 dpi page and accepted 200 dpi), see-through signatures are already solid stencils, and the
    information and XMP metadata agree. Returns pdf bytes. Files with a password are returned as they are."""
    doc = fitz.open(stream=data, filetype="pdf")
    if doc.needs_pass or doc.is_encrypted:
        return data
    shrink_images(doc, max_dpi=max_dpi, target=target)
    if subset:
        finish(doc)
    meta = dict(doc.metadata or {})
    meta = {k: meta.get(k) or "" for k in ("title", "author", "subject", "keywords", "creationDate")}
    meta.update(producer="Digonto PDF", creator="Digonto PDF", modDate=fitz.get_pdf_now())
    if not meta["creationDate"]:
        meta["creationDate"] = meta["modDate"]
    try:
        doc.set_metadata(meta)
        doc.set_xml_metadata(_xmp(meta))
    except Exception:
        pass
    return write(doc, garbage=3, deflate=True, clean=False, use_objstms=0)


# ---------------------------------------------------------------- editing with the document's own font
def _base(name):
    return name.split("+", 1)[1] if "+" in (name or "") else (name or "")


def _key(name):
    return "".join(ch for ch in (name or "").lower() if ch.isalnum())


# metric-compatible free fonts shipped with Digonto PDF (same letter widths as the common office fonts)
_LOOKALIKE = [
    (("calibri", "carlito"), "Carlito", False),
    (("cambria", "caladea"), "Caladea", False),
    (("courier", "liberationmono", "cousine", "consolas", "mono"), "LiberationMono", False),
    (("times", "liberationserif", "tinos", "georgia", "garamond", "serif", "roman"), "LiberationSerif", True),
    (("arial", "helvetica", "liberationsans", "arimo", "verdana", "tahoma", "segoe", "sans"), "LiberationSans", True),
]


_SAME_METRICS = ("calibri", "carlito", "cambria", "caladea", "courier", "liberationmono", "cousine", "times",
                 "liberationserif", "tinos", "arial", "helvetica", "liberationsans", "arimo")


def same_metrics(fontname):
    """True when our free stand-in has exactly the same letter widths (Arial/Helvetica, Times, Courier,
    Calibri, Cambria): the edited text then looks the same, no need to warn"""
    k = _key(_base(fontname))
    return any(x in k for x in _SAME_METRICS)


def _style(fontname, flags):
    n = (fontname or "").lower()
    bold = bool(flags & 16) or any(k in n for k in ("bold", "black", "heavy", "semibold", "demi"))
    italic = bool(flags & 2) or "italic" in n or "oblique" in n
    return bold, italic


def _sysfont_dirs():
    import sys
    home = os.path.expanduser("~")
    if sys.platform.startswith("win"):
        w = os.environ.get("WINDIR", r"C:\Windows")
        return [os.path.join(w, "Fonts"), os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts")]
    if sys.platform == "darwin":
        return ["/System/Library/Fonts", "/System/Library/Fonts/Supplemental", "/Library/Fonts", os.path.join(home, "Library/Fonts")]
    return ["/usr/share/fonts", "/usr/local/share/fonts", os.path.join(home, ".local/share/fonts"), os.path.join(home, ".fonts")]


_SYS = None


def _system_fonts():
    """installed font files by their PostScript-like key (file name without spaces, dashes, case)"""
    global _SYS
    if _SYS is None:
        _SYS = {}
        for d in _sysfont_dirs():
            for root, _dirs, files in os.walk(d):
                for f in files:
                    if f.lower().endswith((".ttf", ".otf")):
                        _SYS.setdefault(_key(os.path.splitext(f)[0]), os.path.join(root, f))
    return _SYS


# Windows file names of the most common office fonts
_WIN = {"arialmt": "arial", "arialboldmt": "arialbd", "arialitalicmt": "ariali", "arialbolditalicmt": "arialbi",
        "timesnewromanpsmt": "times", "timesnewromanpsboldmt": "timesbd", "timesnewromanpsitalicmt": "timesi",
        "timesnewromanpsbolditalicmt": "timesbi", "calibribold": "calibrib", "calibriitalic": "calibrii",
        "couriernewpsmt": "cour", "couriernewpsboldmt": "courbd", "verdanabold": "verdanab", "tahomabold": "tahomabd"}


def _has_all(fontfile=None, fontbuffer=None, text=""):
    try:
        f = fitz.Font(fontfile=fontfile) if fontfile else fitz.Font(fontbuffer=fontbuffer)
        return all(f.has_glyph(ord(c)) for c in text if not c.isspace())
    except Exception:
        return False


def matching_font(doc, page, fontname, flags, text):
    """insert_text keywords for text that should look like the text it replaces, like Acrobat does:
    1. the document's own embedded font, when it holds every letter of the new text
    2. the same font installed on this computer
    3. a free font with the same letter widths (Arial -> Liberation Sans, Times -> Liberation Serif,
       Calibri -> Carlito, Cambria -> Caladea, Courier -> Liberation Mono), in the same bold/italic style"""
    want = _base(fontname)
    for f in page.get_fonts(full=True):
        xref, ext, ftype, basefont = f[0], f[1], f[2], f[3]
        if _base(basefont) != want or ext in ("n/a", "") or ftype == "Type3":
            continue
        try:
            _n, _e, _t, buf = doc.extract_font(xref)
            if buf and _has_all(fontbuffer=buf, text=text):
                return {"fontname": _free_name(page, f"DgOrig{_RUN}x{xref}"), "fontbuffer": buf}
        except Exception:
            pass
        break
    k = _key(want)
    sysf = _system_fonts()
    for cand in (k, _WIN.get(k, ""), k.replace("mt", "").replace("ps", "")):
        p = sysf.get(cand)
        if cand and p and _has_all(fontfile=p, text=text):
            return {"fontname": _free_name(page, f"DgSys{_RUN}{cand[:20]}"), "fontfile": p}
    bold, italic = _style(want, flags)
    fam = None
    for keys, name, _has_italic in _LOOKALIKE:
        if any(x in k for x in keys):
            fam = name
            break
    if fam is None:
        fam = "LiberationMono" if flags & 8 else "LiberationSerif" if flags & 4 else "LiberationSans"
    styles = (["BoldItalic"] if bold and italic else []) + (["Bold"] if bold else []) + (["Italic"] if italic else []) + ["Regular"]
    for st in styles:
        p = os.path.join(FONT_DIR, f"{fam}-{st}.ttf")
        if os.path.exists(p) and _has_all(fontfile=p, text=text):
            return {"fontname": _free_name(page, f"Dg{fam[:6]}{st[:2]}{_RUN}"), "fontfile": p}
    return None


def original_font(doc, page, fontname, text, flags=0):
    return matching_font(doc, page, fontname, flags, text)
