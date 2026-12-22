package dev.digonto.pdf

import java.io.OutputStream

/**
 * A small PDF writer: one JPEG picture per page (kept as JPEG inside the PDF, so files stay small).
 * Page sizes in points (1/72 inch). Pure Kotlin, tested in unit tests.
 */
class PdfWriter(private val out: OutputStream) {

    class Page(val jpeg: ByteArray, val pxW: Int, val pxH: Int, val pageW: Float, val pageH: Float)

    private var pos = 0L
    private val offsets = ArrayList<Long>()

    private fun write(s: String) = write(s.toByteArray(Charsets.ISO_8859_1))
    private fun write(b: ByteArray) { out.write(b); pos += b.size }

    private fun startObj(n: Int) {
        while (offsets.size < n) offsets.add(0L)
        offsets[n - 1] = pos
        write("$n 0 obj\n")
    }

    fun writeAll(pages: List<Page>, title: String) {
        write("%PDF-1.4\n")
        write(byteArrayOf('%'.code.toByte(), 0xE2.toByte(), 0xE3.toByte(), 0xCF.toByte(), 0xD3.toByte(), '\n'.code.toByte()))
        val n = pages.size
        val info = 3 + 3 * n
        startObj(1); write("<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
        startObj(2)
        write("<< /Type /Pages /Count $n /Kids [" + (0 until n).joinToString(" ") { "${3 + 3 * it} 0 R" } + "] >>\nendobj\n")
        for ((i, p) in pages.withIndex()) {
            val pageObj = 3 + 3 * i
            val content = pageObj + 1
            val image = pageObj + 2
            // the picture fills the page, keeping its shape, centred
            val scale = minOf(p.pageW / p.pxW, p.pageH / p.pxH)
            val dw = p.pxW * scale
            val dh = p.pxH * scale
            val dx = (p.pageW - dw) / 2
            val dy = (p.pageH - dh) / 2
            startObj(pageObj)
            write("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${f(p.pageW)} ${f(p.pageH)}] " +
                  "/Resources << /XObject << /Im0 $image 0 R >> >> /Contents $content 0 R >>\nendobj\n")
            val cs = "q ${f(dw)} 0 0 ${f(dh)} ${f(dx)} ${f(dy)} cm /Im0 Do Q\n".toByteArray(Charsets.ISO_8859_1)
            startObj(content)
            write("<< /Length ${cs.size} >>\nstream\n"); write(cs); write("\nendstream\nendobj\n")
            startObj(image)
            write("<< /Type /XObject /Subtype /Image /Width ${p.pxW} /Height ${p.pxH} /ColorSpace /DeviceRGB " +
                  "/BitsPerComponent 8 /Filter /DCTDecode /Length ${p.jpeg.size} >>\nstream\n")
            write(p.jpeg); write("\nendstream\nendobj\n")
        }
        startObj(info)
        write("<< /Title (${esc(title)}) /Producer (Digonto PDF for Android) >>\nendobj\n")
        val xref = pos
        write("xref\n0 ${offsets.size + 1}\n0000000000 65535 f \n")
        for (o in offsets) write(String.format("%010d 00000 n \n", o))
        write("trailer\n<< /Size ${offsets.size + 1} /Root 1 0 R /Info $info 0 R >>\nstartxref\n$xref\n%%EOF\n")
        out.flush()
    }

    private fun f(v: Float) = String.format(java.util.Locale.ROOT, "%.2f", v)
    private fun esc(s: String) = s.filter { it.code in 32..126 }.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    companion object {
        const val A4_W = 595.28f
        const val A4_H = 841.89f
        const val LETTER_W = 612f
        const val LETTER_H = 792f

        /** A4 or Letter, turned to match the picture */
        fun pageSize(pxW: Int, pxH: Int, letter: Boolean): Pair<Float, Float> {
            val (w, h) = if (letter) LETTER_W to LETTER_H else A4_W to A4_H
            return if (pxW > pxH) h to w else w to h
        }
    }
}
