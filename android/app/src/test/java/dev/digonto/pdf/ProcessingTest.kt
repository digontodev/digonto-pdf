package dev.digonto.pdf

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayOutputStream
import kotlin.math.abs

class ProcessingTest {

    private fun rgb(r: Int, g: Int, b: Int) = (0xFF shl 24) or (r shl 16) or (g shl 8) or b

    @Test
    fun findsATiltedPageOnADarkTable() {
        val w = 320; val h = 240
        val px = IntArray(w * h) { rgb(40, 35, 30) }
        // a page with corners (60,30) (270,50) (250,215) (45,200)
        val poly = arrayOf(floatArrayOf(60f, 30f), floatArrayOf(270f, 50f), floatArrayOf(250f, 215f), floatArrayOf(45f, 200f))
        for (y in 0 until h) for (x in 0 until w) if (inside(poly, x + 0.5f, y + 0.5f)) px[y * w + x] = rgb(235, 230, 220)
        val c = Processing.findCorners(px, w, h)
        assertNotNull(c)
        val want = floatArrayOf(60f / 319, 30f / 239, 270f / 319, 50f / 239, 250f / 319, 215f / 239, 45f / 319, 200f / 239)
        for (i in 0 until 8) assertTrue("corner $i: ${c!![i]} vs ${want[i]}", abs(c[i] - want[i]) < 0.03f)
    }

    @Test
    fun noPageInAPlainPicture() {
        val px = IntArray(100 * 100) { rgb(128, 128, 128) }
        assertNull(Processing.findCorners(px, 100, 100))
    }

    @Test
    fun cleanMakesPaperWhiteTextDarkAndKeepsColours() {
        val w = 240; val h = 240
        val px = IntArray(w * h)
        for (y in 0 until h) for (x in 0 until w) {
            val shade = 200 - y / 6                              // yellowish paper, darker at the bottom (shadow)
            px[y * w + x] = rgb(shade + 15, shade + 8, shade - 20)
        }
        for (y in 20 until 30) for (x in 20 until 200) px[y * w + x] = rgb(60, 58, 55)        // a line of text
        for (y in 100 until 160) for (x in 40 until 100) px[y * w + x] = rgb(200, 30, 40)    // a red logo
        for (y in 100 until 200) for (x in 130 until 220) {                                  // a grey photo
            val v = 80 + ((x * 7 + y * 3) % 110)
            px[y * w + x] = rgb(v, v, v)
        }
        val before = px.copyOf()
        Processing.clean(px, w, h, Processing.MODE_CLEAN)
        assertEquals("paper white", -1, px[60 * w + 220])
        assertEquals("shadowed paper white", -1, px[230 * w + 20])
        assertTrue("text dark", Processing.lum(px[25 * w + 100]) < 70)
        assertEquals("logo colour kept", before[130 * w + 70], px[130 * w + 70])
        var changed = 0
        for (y in 110 until 190) for (x in 140 until 210) if (px[y * w + x] != before[y * w + x]) changed++
        assertTrue("photo kept ($changed changed)", changed < 80 * 70 / 20)
    }

    @Test
    fun pdfHasEveryPageAndAValidTable() {
        val jpeg = byteArrayOf(0xFF.toByte(), 0xD8.toByte(), 1, 2, 3, 0xFF.toByte(), 0xD9.toByte())
        val out = ByteArrayOutputStream()
        val pages = List(3) { PdfWriter.Page(jpeg, 100, 140, PdfWriter.A4_W, PdfWriter.A4_H) }
        PdfWriter(out).writeAll(pages, "Test (1)")
        val bytes = out.toByteArray()
        val s = String(bytes, Charsets.ISO_8859_1)
        assertTrue(s.startsWith("%PDF-1.4"))
        assertTrue(s.contains("/Count 3"))
        assertTrue(s.trimEnd().endsWith("%%EOF"))
        // every xref offset points at "N 0 obj"
        val xref = s.substringAfterLast("startxref\n").trim().lines()[0].toInt()
        val table = s.substring(xref).lines()
        val n = table[1].split(" ")[1].toInt()
        for (i in 1 until n) {
            val off = table[2 + i].substring(0, 10).toInt()
            assertTrue("object $i", s.startsWith("$i 0 obj", off))
        }
    }

    @Test
    fun pageTurnsWithThePicture() {
        assertEquals(PdfWriter.A4_H to PdfWriter.A4_W, PdfWriter.pageSize(200, 100, false))
        assertEquals(PdfWriter.LETTER_W to PdfWriter.LETTER_H, PdfWriter.pageSize(100, 200, true))
    }

    @Test
    fun liveCameraCornersAreTurnedUpright() {
        // the camera gives the picture turned: a point at the top-left of the sensor is top-right when upright (90)
        val sensor = floatArrayOf(0.1f, 0.2f, 0.9f, 0.2f, 0.9f, 0.8f, 0.1f, 0.8f)
        val up = Processing.turnCorners(sensor, 90)
        val want = floatArrayOf(0.2f, 0.1f, 0.8f, 0.1f, 0.8f, 0.9f, 0.2f, 0.9f)
        for (i in 0 until 8) assertEquals(want[i], up[i], 0.001f)
        assertEquals(sensor.toList(), Processing.turnCorners(sensor, 0).toList())
    }

    private fun inside(p: Array<FloatArray>, x: Float, y: Float): Boolean {
        var c = false
        var j = p.size - 1
        for (i in p.indices) {
            if ((p[i][1] > y) != (p[j][1] > y) && x < (p[j][0] - p[i][0]) * (y - p[i][1]) / (p[j][1] - p[i][1]) + p[i][0]) c = !c
            j = i
        }
        return c
    }
}
