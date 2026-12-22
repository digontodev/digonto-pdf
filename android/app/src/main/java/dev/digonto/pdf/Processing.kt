package dev.digonto.pdf

import kotlin.math.max
import kotlin.math.min

/**
 * The picture work of a scan, on plain ARGB int arrays (no Android classes, so it runs in unit tests too):
 * find the page in a photo, and clean a page up while keeping colours (logos, stamps, photos stay as they are).
 * Same rules as the desktop app (pdf_scan.clean_rgb).
 */
object Processing {

    const val MODE_CLEAN = 0      // paper white, text dark, colours kept
    const val MODE_GRAY = 1       // black and white document
    const val MODE_ORIGINAL = 2   // only straightened

    fun lum(c: Int): Int {
        val r = (c shr 16) and 255
        val g = (c shr 8) and 255
        val b = c and 255
        return (r * 299 + g * 587 + b * 114) / 1000
    }

    /** Otsu threshold of a 0..255 histogram */
    fun otsu(hist: IntArray): Int {
        var total = 0L
        var sum = 0L
        for (i in 0..255) { total += hist[i]; sum += i.toLong() * hist[i] }
        if (total == 0L) return 128
        var sumB = 0L
        var wB = 0L
        var best = 0.0
        var t = 128
        for (i in 0..255) {
            wB += hist[i]
            if (wB == 0L) continue
            val wF = total - wB
            if (wF == 0L) break
            sumB += i.toLong() * hist[i]
            val mB = sumB.toDouble() / wB
            val mF = (sum - sumB).toDouble() / wF
            val between = wB.toDouble() * wF.toDouble() * (mB - mF) * (mB - mF)
            if (between > best) { best = between; t = i }
        }
        return t
    }

    /**
     * Find the page (the biggest bright area) in a small picture (about 320 px).
     * Returns 8 numbers 0..1: top-left x,y, top-right, bottom-right, bottom-left - or null when no clear page.
     */
    fun findCorners(px: IntArray, w: Int, h: Int): FloatArray? {
        if (w * h < 100) return null
        return findCornersGray(IntArray(w * h) { lum(px[it]) }, w, h)
    }

    /** the same on brightness values 0..255 (the camera's live picture gives these directly) */
    fun findCornersGray(gray: IntArray, w: Int, h: Int): FloatArray? {
        val n = w * h
        if (n < 100) return null
        var g = gray
        g = boxBlur(boxBlur(g, w, h), w, h)
        val hist = IntArray(256)
        for (v in g) hist[v]++
        val t = otsu(hist)
        val mask = BooleanArray(n) { g[it] > t }
        val seen = BooleanArray(n)
        val queue = IntArray(n)
        var bestArea = 0
        var bestPixels = IntArray(0)
        for (start in 0 until n) {
            if (!mask[start] || seen[start]) continue
            var head = 0
            var tail = 0
            queue[tail++] = start
            seen[start] = true
            while (head < tail) {
                val p = queue[head++]
                val x = p % w
                val y = p / w
                if (x > 0) { val q = p - 1; if (mask[q] && !seen[q]) { seen[q] = true; queue[tail++] = q } }
                if (x < w - 1) { val q = p + 1; if (mask[q] && !seen[q]) { seen[q] = true; queue[tail++] = q } }
                if (y > 0) { val q = p - w; if (mask[q] && !seen[q]) { seen[q] = true; queue[tail++] = q } }
                if (y < h - 1) { val q = p + w; if (mask[q] && !seen[q]) { seen[q] = true; queue[tail++] = q } }
            }
            if (tail > bestArea) { bestArea = tail; bestPixels = queue.copyOf(tail) }
        }
        if (bestArea < n * 0.12 || bestArea > n * 0.985) return null
        var tl = 0; var tlv = Int.MAX_VALUE
        var br = 0; var brv = Int.MIN_VALUE
        var tr = 0; var trv = Int.MIN_VALUE
        var bl = 0; var blv = Int.MAX_VALUE
        for (p in bestPixels) {
            val x = p % w
            val y = p / w
            if (x + y < tlv) { tlv = x + y; tl = p }
            if (x + y > brv) { brv = x + y; br = p }
            if (x - y > trv) { trv = x - y; tr = p }
            if (x - y < blv) { blv = x - y; bl = p }
        }
        val fw = (w - 1).toFloat()
        val fh = (h - 1).toFloat()
        return floatArrayOf(
            (tl % w) / fw, (tl / w) / fh, (tr % w) / fw, (tr / w) / fh,
            (br % w) / fw, (br / w) / fh, (bl % w) / fw, (bl / w) / fh
        )
    }

    /** put 4 points (x,y pairs, any order) in the order top-left, top-right, bottom-right, bottom-left */
    fun order(c: FloatArray): FloatArray {
        var tl = 0; var tr = 0; var br = 0; var bl = 0
        for (i in 0 until 4) {
            val s = c[2 * i] + c[2 * i + 1]; val d = c[2 * i] - c[2 * i + 1]
            if (s < c[2 * tl] + c[2 * tl + 1]) tl = i
            if (s > c[2 * br] + c[2 * br + 1]) br = i
            if (d > c[2 * tr] - c[2 * tr + 1]) tr = i
            if (d < c[2 * bl] - c[2 * bl + 1]) bl = i
        }
        return floatArrayOf(c[2 * tl], c[2 * tl + 1], c[2 * tr], c[2 * tr + 1], c[2 * br], c[2 * br + 1], c[2 * bl], c[2 * bl + 1])
    }

    /** corners found in a camera frame that the camera delivers turned by [deg] (0/90/180/270) -> upright */
    fun turnCorners(c: FloatArray, deg: Int): FloatArray {
        val o = FloatArray(8)
        for (i in 0 until 4) {
            val x = c[2 * i]; val y = c[2 * i + 1]
            when (((deg % 360) + 360) % 360) {
                90 -> { o[2 * i] = 1 - y; o[2 * i + 1] = x }
                180 -> { o[2 * i] = 1 - x; o[2 * i + 1] = 1 - y }
                270 -> { o[2 * i] = y; o[2 * i + 1] = 1 - x }
                else -> { o[2 * i] = x; o[2 * i + 1] = y }
            }
        }
        return order(o)
    }

    /** the whole picture with a small margin (when no page was found) */
    fun defaultCorners(): FloatArray = floatArrayOf(0.04f, 0.04f, 0.96f, 0.04f, 0.96f, 0.96f, 0.04f, 0.96f)

    private fun boxBlur(src: IntArray, w: Int, h: Int): IntArray {
        val tmp = IntArray(src.size)
        val out = IntArray(src.size)
        for (y in 0 until h) {
            val row = y * w
            for (x in 0 until w) {
                val a = src[row + max(0, x - 1)]
                val b = src[row + x]
                val c = src[row + min(w - 1, x + 1)]
                tmp[row + x] = (a + b + c) / 3
            }
        }
        for (y in 0 until h) {
            val up = max(0, y - 1) * w
            val dn = min(h - 1, y + 1) * w
            val row = y * w
            for (x in 0 until w) out[row + x] = (tmp[up + x] + tmp[row + x] + tmp[dn + x]) / 3
        }
        return out
    }

    /**
     * Clean a straightened page in place.
     * MODE_CLEAN: the paper colour is measured in a grid (shadows, yellow light), grey pixels (paper, text) are
     * evened out and made white / dark; coloured pixels and photo areas are left exactly as they are.
     */
    fun clean(px: IntArray, w: Int, h: Int, mode: Int) {
        if (mode == MODE_ORIGINAL || w < 8 || h < 8) return
        val cells = 24
        val cw = max(1, (w + cells - 1) / cells)
        val ch = max(1, (h + cells - 1) / cells)
        val gx = (w + cw - 1) / cw
        val gy = (h + ch - 1) / ch
        val paperR = FloatArray(gx * gy)
        val paperG = FloatArray(gx * gy)
        val paperB = FloatArray(gx * gy)
        val picture = BooleanArray(gx * gy)
        val step = max(1, min(cw, ch) / 12)                 // sample, enough for a colour estimate
        val hist = IntArray(256)
        for (cy in 0 until gy) for (cx in 0 until gx) {
            java.util.Arrays.fill(hist, 0)
            var cnt = 0
            var mid = 0
            val x0 = cx * cw; val x1 = min(w, x0 + cw)
            val y0 = cy * ch; val y1 = min(h, y0 + ch)
            var y = y0
            while (y < y1) {
                var x = x0
                while (x < x1) {
                    val l = lum(px[y * w + x]); hist[l]++; cnt++
                    x += step
                }
                y += step
            }
            // the bright 10 % of the cell = its paper
            var acc = 0
            var lim = 255
            for (v in 255 downTo 0) { acc += hist[v]; if (acc >= cnt / 10 + 1) { lim = v; break } }
            var sr = 0L; var sg = 0L; var sb = 0L; var k = 0
            y = y0
            while (y < y1) {
                var x = x0
                while (x < x1) {
                    val c = px[y * w + x]
                    val l = lum(c)
                    if (l >= lim) { sr += (c shr 16) and 255; sg += (c shr 8) and 255; sb += c and 255; k++ }
                    if (l >= lim * 3 / 10 && l <= lim * 85 / 100) mid++    // mid tones, measured against this paper
                    x += step
                }
                y += step
            }
            val i = cy * gx + cx
            paperR[i] = if (k > 0) sr.toFloat() / k else 255f
            paperG[i] = if (k > 0) sg.toFloat() / k else 255f
            paperB[i] = if (k > 0) sb.toFloat() / k else 255f
            picture[i] = cnt > 0 && mid > cnt * 0.45             // mostly mid tones: a photo, not text on paper
        }
        // cells without real paper (photos, dark areas) take the page's typical paper colour
        val lums = FloatArray(gx * gy) { (paperR[it] * 0.299f + paperG[it] * 0.587f + paperB[it] * 0.114f) }
        val sorted = lums.sortedArray()
        val pageL = sorted[sorted.size / 2]
        var mr = 0f; var mg = 0f; var mb = 0f; var mk = 0
        for (i in lums.indices) if (lums[i] >= pageL * 0.9f) { mr += paperR[i]; mg += paperG[i]; mb += paperB[i]; mk++ }
        if (mk > 0) { mr /= mk; mg /= mk; mb /= mk } else { mr = 255f; mg = 255f; mb = 255f }
        for (i in lums.indices) if (lums[i] < pageL * 0.75f || picture[i]) { paperR[i] = mr; paperG[i] = mg; paperB[i] = mb }
        smooth(paperR, gx, gy); smooth(paperG, gx, gy); smooth(paperB, gx, gy)

        for (y in 0 until h) {
            val fy = ((y + 0.5f) / ch - 0.5f).coerceIn(0f, (gy - 1).toFloat())
            val y0 = fy.toInt(); val y1 = min(gy - 1, y0 + 1); val ty = fy - y0
            for (x in 0 until w) {
                val fx = ((x + 0.5f) / cw - 0.5f).coerceIn(0f, (gx - 1).toFloat())
                val x0 = fx.toInt(); val x1 = min(gx - 1, x0 + 1); val tx = fx - x0
                val a = y0 * gx + x0; val b = y0 * gx + x1; val c = y1 * gx + x0; val d = y1 * gx + x1
                val pr = lerp2(paperR[a], paperR[b], paperR[c], paperR[d], tx, ty)
                val pg = lerp2(paperG[a], paperG[b], paperG[c], paperG[d], tx, ty)
                val pb = lerp2(paperB[a], paperB[b], paperB[c], paperB[d], tx, ty)
                val i = y * w + x
                val col = px[i]
                val r = (col shr 16) and 255
                val g = (col shr 8) and 255
                val bl = col and 255
                val sat = max(r, max(g, bl)) - min(r, min(g, bl))
                val inPicture = picture[min(gy - 1, y / ch) * gx + min(gx - 1, x / cw)]
                if (mode == MODE_GRAY) {
                    val l = norm(lum(col), (pr * 0.299f + pg * 0.587f + pb * 0.114f))
                    val v = if (inPicture) l else curve(l)
                    px[i] = (0xFF shl 24) or (v shl 16) or (v shl 8) or v
                    continue
                }
                if (sat >= 46 || inPicture) continue                   // colour or photo: keep exactly
                val nr = norm(r, pr); val ng = norm(g, pg); val nb = norm(bl, pb)
                val l = (nr * 299 + ng * 587 + nb * 114) / 1000
                val v = curve(l)
                if (v >= 255) { px[i] = -1; continue }                  // paper: white
                // text and lines: darker, keeping their slight tint
                val f = if (l > 0) v.toFloat() / l else 0f
                px[i] = (0xFF shl 24) or (clamp((nr * f).toInt()) shl 16) or (clamp((ng * f).toInt()) shl 8) or clamp((nb * f).toInt())
            }
        }
    }

    private fun norm(v: Int, paper: Float): Int = clamp((v * 255f / max(paper, 40f)).toInt())

    /** paper (light) -> white, ink -> darker, a soft ramp between */
    fun curve(l: Int): Int = when {
        l >= 205 -> 255
        l <= 70 -> (l * 0.75f).toInt()
        else -> clamp((52 + (l - 70) * (255 - 52) / (205 - 70f)).toInt())
    }

    private fun clamp(v: Int) = if (v < 0) 0 else if (v > 255) 255 else v

    private fun lerp2(a: Float, b: Float, c: Float, d: Float, tx: Float, ty: Float): Float {
        val top = a + (b - a) * tx
        val bot = c + (d - c) * tx
        return top + (bot - top) * ty
    }

    private fun smooth(v: FloatArray, gx: Int, gy: Int) {
        val o = v.copyOf()
        for (y in 0 until gy) for (x in 0 until gx) {
            var s = 0f; var k = 0
            for (dy in -1..1) for (dx in -1..1) {
                val xx = x + dx; val yy = y + dy
                if (xx in 0 until gx && yy in 0 until gy) { s += o[yy * gx + xx]; k++ }
            }
            v[y * gx + x] = s / k
        }
    }
}
