"""Scanned pages: clean up (straighten, specks, contrast, white background, dark edges), find blank pages, and OCR
(make the text searchable).  Everything runs on this computer: OCR uses the Tesseract engine built into PyMuPDF
with the language files in assets/tessdata.
"""
import os

import numpy as np
import pymupdf as fitz

HERE = os.path.dirname(os.path.abspath(__file__))
TESSDATA = os.path.join(HERE, "assets", "tessdata")
BENGALI_FONT = os.path.join(HERE, "assets", "NotoSansBengali-Regular.ttf")
LANGUAGES = [("English", "eng"), ("Deutsch", "deu"), ("Italiano", "ita"), ("বাংলা (Bengali)", "ben")]


# ------------------------------------------------------------------------------------------------ pictures --
def page_gray(page, dpi=200):
    """the page as a grey picture (numpy, 0 = black .. 255 = white)"""
    pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY, alpha=False)
    a = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[:, :pix.width]
    return a.copy()


def box_blur(a, r):
    """fast blur with a (2r+1) square, using running sums"""
    if r < 1:
        return a.astype(np.float32)
    f = np.pad(a.astype(np.float32), r + 1, mode="edge")
    c = f.cumsum(0).cumsum(1)
    k = 2 * r + 1
    s = c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]
    return s[:a.shape[0], :a.shape[1]] / (k * k)


def rotate_gray(a, angle):
    """turn a grey picture by a small angle (degrees), white fills the corners"""
    if abs(angle) < 0.05:
        return a
    h, w = a.shape
    t = np.deg2rad(angle)
    cy, cx = (h - 1) / 2, (w - 1) / 2
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    xs = np.cos(t) * (xx - cx) + np.sin(t) * (yy - cy) + cx
    ys = -np.sin(t) * (xx - cx) + np.cos(t) * (yy - cy) + cy
    xi, yi = np.rint(xs).astype(np.int32), np.rint(ys).astype(np.int32)
    ok = (xi >= 0) & (xi < w) & (yi >= 0) & (yi < h)
    out = np.full_like(a, 255)
    out[ok] = a[yi[ok], xi[ok]]
    return out


def skew_angle(a, limit=5.0, step=0.25):
    """the angle that makes the text lines most horizontal (projection profile)"""
    small = a[::4, ::4]
    ink = small < 140
    if ink.mean() < 0.002:
        return 0.0
    best, best_score = 0.0, -1.0
    h, w = ink.shape
    ys, xs = np.nonzero(ink)
    cy, cx = h / 2, w / 2
    for ang in np.arange(-limit, limit + 1e-9, step):
        t = np.deg2rad(ang)
        r = np.rint(-np.sin(t) * (xs - cx) + np.cos(t) * (ys - cy) + cy).astype(np.int32)
        r = r[(r >= 0) & (r < h)]
        prof = np.bincount(r, minlength=h).astype(np.float64)
        score = float(np.sum(np.diff(prof) ** 2))
        if score > best_score:
            best, best_score = ang, score
    return float(best)


def despeckle(a, size=2):
    """remove small dark dots that have (almost) no dark neighbours"""
    ink = a < 128
    n = box_blur(ink.astype(np.float32), size) * ((2 * size + 1) ** 2)
    lonely = ink & (n <= 2.5 * size)
    out = a.copy()
    out[lonely] = 255
    return out


def clean_gray(a, straighten=True, specks=True, darker=True, white=True, edges=True, strength=0.6):
    """clean a scanned page picture; strength 0..1"""
    out = a.astype(np.float32)
    if white:
        # even out the paper: divide by the (blurred) paper colour, so shadows and yellow paper become white
        bg = box_blur(np.maximum(out, box_blur(out, 2)), max(8, a.shape[1] // 60))
        out = np.clip(out / np.maximum(bg, 1) * 255.0, 0, 255)
    if darker:
        lo = 60 + 50 * strength                 # everything darker than this becomes black ...
        hi = 235 - 25 * strength                # ... and lighter than this white
        out = np.clip((out - lo) / max(hi - lo, 1) * 255.0, 0, 255)
    out = out.astype(np.uint8)
    if specks:
        out = despeckle(out, 1 if strength < 0.5 else 2)
    if edges:
        # dark bands along the border of a scan (the scanner lid) become white
        h, w = out.shape
        m = max(4, int(min(h, w) * 0.06))
        for sl in ((slice(0, m), slice(None)), (slice(h - m, h), slice(None)),
                   (slice(None), slice(0, m)), (slice(None), slice(w - m, w))):
            band = out[sl]
            rows = band.mean(axis=1 if sl[0] != slice(None) else 0)
            dark = rows < 110
            if sl[0] != slice(None):
                band[dark, :] = 255
            else:
                band[:, dark] = 255
    if straighten:
        out = rotate_gray(out, -skew_angle(out))
    return out


# ---------------------------------------------------------------------------------- colour clean-up --
def page_rgb(page, dpi=200):
    """the page as a colour picture (numpy h x w x 3, uint8)"""
    pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csRGB, alpha=False)
    a = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[:, :pix.width * 3]
    return a.reshape(pix.height, pix.width, 3).copy()


def is_colour(rgb, limit=0.02):
    """True when a page has real colour in it (a logo, a photo, a stamp), not only grey text on paper"""
    small = rgb[::4, ::4].astype(np.int16)
    sat = (small.max(axis=2) - small.min(axis=2))
    return float((sat > 40).mean()) > limit


def clean_rgb(rgb, straighten=True, specks=True, darker=True, white=True, edges=True, strength=0.6):
    """clean a scanned page and KEEP its colours: only the paper and the grey/black text on it are cleaned.
    Logos, photos, stamps and coloured text (and a small border around them) are not changed at all."""
    f = rgb.astype(np.float32)

    def lum_of(x):
        return x[..., 0] * 0.299 + x[..., 1] * 0.587 + x[..., 2] * 0.114

    def sat_of(x):
        mx = x.max(axis=2)
        return (mx - x.min(axis=2)) / np.maximum(mx, 1.0)
    lum = lum_of(f)
    # the paper's own tint (yellowish paper, warm light): measured on bright, nearly grey pixels
    cand = (lum > np.percentile(lum, 50)) & (sat_of(f) < 0.25)
    if cand.mean() > 0.05:
        pc = np.array([np.median(f[..., c][cand]) for c in range(3)], np.float32)
    else:
        pc = np.percentile(f.reshape(-1, 3), 95, axis=0).astype(np.float32)
    gain = np.clip(255.0 / np.maximum(pc, 1.0), 1.0, 2.5) if white else np.ones(3, np.float32)
    bal = np.clip(f * gain, 0, 255)                              # what the page looks like on white paper
    # what to protect, judged on a slightly blurred copy (so JPEG colour noise round letters does not count):
    fb = np.stack([box_blur(bal[..., c], 2) for c in range(3)], axis=2)
    sat_b, lum_b = sat_of(fb), lum_of(fb)
    core = box_blur((sat_b > 0.2).astype(np.float32), 6) > 0.35           # real colour areas (not single dots)
    colour = core | (box_blur((sat_b > 0.2).astype(np.float32), 25) > 0.3)  # ... with their holes filled
    light = np.maximum(box_blur(lum_b, max(20, rgb.shape[1] // 6)), 1.0)  # the page's light (shadows: slow)
    rel = lum_b / light * 255.0
    picture = box_blur(((rel > 70) & (rel < 235)).astype(np.float32), 12) > 0.65   # photos, grey pictures
    pic = (colour | picture).astype(np.float32)
    whole = box_blur(pic, max(10, rgb.shape[1] // 40)) > 0.5               # grey patches inside a picture too
    keep = (box_blur(pic, max(3, rgb.shape[1] // 150)) > 0.01) | whole
    grey = 1.0 - np.clip(box_blur(keep.astype(np.float32), 2) * 2.0, 0.0, 1.0)  # 1 = paper/text, 0 = unchanged
    deep = box_blur(whole.astype(np.float32), max(6, rgb.shape[1] // 80)) > 0.97       # not its outer band
    inside = (box_blur((core | picture).astype(np.float32), 10) > 0.5) | deep    # inside a logo / photo
    paperish = (rel > 0.82 * 255) & (sat_b < 0.08) & ~picture & ~inside & \
        ~(box_blur((sat_b > 0.2).astype(np.float32), 1) > 0.05)            # clean paper, even right next to a logo
    g3 = grey[..., None]
    out = f * (1 - g3) + bal * g3                                 # paper tint away - on grey parts only
    lum = lum_of(out)
    if white:
        # shadows and uneven light: evened out on the grey parts only
        bg = box_blur(np.maximum(lum, box_blur(lum, 2)), max(8, rgb.shape[1] // 60))
        k = np.clip(255.0 / np.maximum(bg, 1.0), 1.0, 3.0)
        out = np.clip(out * (1.0 + (k - 1.0) * grey)[..., None], 0, 255)
        lum = lum_of(out)
    if darker:
        lo = 60 + 50 * strength
        hi = 235 - 25 * strength
        new = np.clip((lum - lo) / max(hi - lo, 1) * 255.0, 0, 255)
        ratio = np.where(lum > 1, new / np.maximum(lum, 1.0), 1.0)
        if not white:
            ratio = np.minimum(ratio, 1.0)                       # the paper keeps its own colour
        out = np.clip(out * (1.0 + (ratio - 1.0) * grey)[..., None], 0, 255)
        lum = lum_of(out)
    res = np.where(g3 > 0, out, f).astype(np.uint8)              # colour pixels: exactly the original
    sure = grey > 0.95
    if white:
        res[((lum > 225) & sure) | paperish] = 255                # paper: pure white
    if specks:
        gl = lum.astype(np.uint8)
        clean = despeckle(gl, 1 if strength < 0.5 else 2)
        res[(clean == 255) & (gl < 128) & sure] = 255               # lonely grey dots only
    if edges:
        h, w = lum.shape
        m = max(4, int(min(h, w) * 0.06))
        dark = (lum < 110) & sure
        for ys, xs in ((slice(0, m), slice(None)), (slice(h - m, h), slice(None)),
                       (slice(None), slice(0, m)), (slice(None), slice(w - m, w))):
            band = dark[ys, xs]
            lines = band.mean(axis=1 if ys != slice(None) else 0) > 0.6
            sub = res[ys, xs]
            if ys != slice(None):
                sub[lines, :] = 255
            else:
                sub[:, lines] = 255
    if straighten:
        ang = skew_angle(lum.astype(np.uint8))
        if abs(ang) >= 0.05:
            res = np.stack([rotate_gray(res[..., c], -ang) for c in range(3)], axis=2)
    return res


def rgb_to_jpeg(a, quality=85):
    pix = fitz.Pixmap(fitz.csRGB, a.shape[1], a.shape[0], np.ascontiguousarray(a).tobytes(), False)
    return pix.tobytes("jpeg", jpg_quality=quality)


def gray_to_png(a):
    pix = fitz.Pixmap(fitz.csGRAY, a.shape[1], a.shape[0], np.ascontiguousarray(a).tobytes(), False)
    return pix.tobytes("png")


def gray_to_jpeg(a, quality=82):
    pix = fitz.Pixmap(fitz.csGRAY, a.shape[1], a.shape[0], np.ascontiguousarray(a).tobytes(), False)
    return pix.tobytes("jpeg", jpg_quality=quality)


def clean_page(doc, pno, dpi=200, **opts):
    """replace page pno with its cleaned picture (same size); the text layer of a scan is kept out"""
    page = doc[pno]
    rect = page.rect
    rot = page.rotation
    small = opts.pop("small", True)
    keep = opts.pop("keep_colour", True)
    rgb = page_rgb(page, dpi) if keep else None
    if rgb is not None and is_colour(rgb):        # logos, photos, stamps: cleaned, but their colours stay
        data = rgb_to_jpeg(clean_rgb(rgb, **opts))
    else:
        a = clean_gray(page_gray(page, dpi), **opts)
        data = gray_to_jpeg(a) if small else gray_to_png(a)
    doc.delete_page(pno)
    new = doc.new_page(pno, width=rect.width, height=rect.height)
    new.insert_image(new.rect, stream=data)
    if rot:
        new.set_rotation(0)


# ------------------------------------------------------------------------------------------------ blank pages --
def is_blank(page, ink_limit=0.003):
    """True when the page has (almost) nothing on it - also for scans with a little dust"""
    a = page_gray(page, dpi=50)
    h, w = a.shape
    inner = a[int(h * .05):int(h * .95), int(w * .05):int(w * .95)]
    return float((inner < 200).mean()) < ink_limit and not page.get_text().strip()


# ----------------------------------------------------------------------------------------------------- OCR --
def has_text(page):
    return len(page.get_text().strip()) > 20


def _font_for(word, has_bn):
    if has_bn and any("ঀ" <= ch <= "৿" for ch in word):
        return "bn"
    return "helv"


def ocr_page(page, languages=("eng",), dpi=300):
    """read the page with OCR and put the words on it as invisible text: the page looks the same, but the text
    can now be searched, selected and copied"""
    lang = "+".join(languages) or "eng"
    tp = page.get_textpage_ocr(language=lang, dpi=dpi, full=True, tessdata=TESSDATA)
    words = page.get_text("words", textpage=tp)
    has_bn = "ben" in languages and os.path.isfile(BENGALI_FONT)
    if has_bn:
        page.insert_font(fontname="bn", fontfile=BENGALI_FONT)
    for w in words:
        x0, y0, x1, y1, text = w[:5]
        if not text.strip():
            continue
        font = _font_for(text, has_bn)
        h = max(y1 - y0, 1)
        size = h * 0.8
        try:
            fobj = fitz.Font(fontfile=BENGALI_FONT) if font == "bn" else fitz.Font("helv")
            tw = fobj.text_length(text, fontsize=size)
            if tw > 0 and (x1 - x0) > 0:
                size *= min(4.0, max(0.25, (x1 - x0) / tw))
            page.insert_text((x0, y1 - h * 0.18), text, fontsize=size, fontname=font, render_mode=3)
        except Exception:                                      # noqa: BLE001 - one odd word must not stop the page
            continue
    return len(words)


def tessdata_ok():
    return os.path.isdir(TESSDATA) and any(f.endswith(".traineddata") for f in os.listdir(TESSDATA))
