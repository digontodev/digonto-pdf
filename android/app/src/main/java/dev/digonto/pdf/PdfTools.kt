package dev.digonto.pdf

import android.content.ContentValues
import android.content.Context
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.pdf.PdfRenderer
import android.net.Uri
import android.os.Environment
import android.os.ParcelFileDescriptor
import android.provider.MediaStore
import com.tom_roush.pdfbox.android.PDFBoxResourceLoader
import com.tom_roush.pdfbox.cos.COSName
import com.tom_roush.pdfbox.io.MemoryUsageSetting
import com.tom_roush.pdfbox.multipdf.PDFMergerUtility
import com.tom_roush.pdfbox.pdmodel.PDDocument
import com.tom_roush.pdfbox.pdmodel.PDPage
import com.tom_roush.pdfbox.pdmodel.PDPageContentStream
import com.tom_roush.pdfbox.pdmodel.encryption.AccessPermission
import com.tom_roush.pdfbox.pdmodel.encryption.InvalidPasswordException
import com.tom_roush.pdfbox.pdmodel.encryption.StandardProtectionPolicy
import com.tom_roush.pdfbox.pdmodel.font.PDType1Font
import com.tom_roush.pdfbox.pdmodel.graphics.image.JPEGFactory
import com.tom_roush.pdfbox.pdmodel.graphics.image.LosslessFactory
import com.tom_roush.pdfbox.pdmodel.graphics.image.PDImageXObject
import com.tom_roush.pdfbox.pdmodel.graphics.state.PDExtendedGraphicsState
import com.tom_roush.pdfbox.text.PDFTextStripper
import java.io.File
import java.io.OutputStream
import kotlin.math.max
import kotlin.math.min
import com.tom_roush.pdfbox.util.Matrix as PdfMatrix

/** wrong or missing password for a locked PDF */
class NeedPassword : Exception()

/** something the user should read (shown as the message) */
class ToolProblem(msg: String) : Exception(msg)

/** what a tool made: the saved files, and a line for the user */
class ToolResult(val uris: List<Uri>, val message: String, val folder: String? = null)

/**
 * The PDF tools of the desktop app, for phones. Works on a private copy of the PDF ([src]);
 * results are saved in Documents › Digonto PDF (pictures in Pictures › Digonto PDF).
 */
class PdfTools(private val ctx: Context, val src: File, val baseName: String, var password: String? = null) {

    init { PDFBoxResourceLoader.init(ctx.applicationContext) }

    fun open(): PDDocument = try {
        PDDocument.load(src, password ?: "", MemoryUsageSetting.setupMixed(64L * 1024 * 1024))
    } catch (e: InvalidPasswordException) {
        throw NeedPassword()
    }

    fun pageCount(): Int = open().use { it.numberOfPages }

    // ---------------------------------------------------------------- saving
    private fun save(name: String, mime: String = "application/pdf", sub: String? = null, write: (OutputStream) -> Unit): Uri {
        val pictures = mime.startsWith("image/")
        val top = if (pictures) Environment.DIRECTORY_PICTURES else Environment.DIRECTORY_DOCUMENTS
        val v = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name)
            put(MediaStore.MediaColumns.MIME_TYPE, mime)
            put(MediaStore.MediaColumns.RELATIVE_PATH, "$top/Digonto PDF" + (if (sub != null) "/$sub" else ""))
        }
        val collection = if (pictures) MediaStore.Images.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
                         else MediaStore.Files.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
        val u = ctx.contentResolver.insert(collection, v) ?: throw ToolProblem("Could not create $name")
        try {
            ctx.contentResolver.openOutputStream(u)?.use { write(it.buffered()) } ?: throw ToolProblem("Could not write $name")
        } catch (e: Exception) {
            ctx.contentResolver.delete(u, null, null)
            throw e
        }
        if (mime == "application/pdf") Files.remember(ctx, u, name)
        return u
    }

    private fun savePdf(doc: PDDocument, name: String, sub: String? = null): Uri =
        save(Files.safeName(name), sub = sub) { out -> doc.save(out); out.flush() }

    // ---------------------------------------------------------------- pages
    /** "1-3, 5, 8-" -> 0-based page numbers; empty text = all pages */
    fun pages(text: String, count: Int): List<Int> {
        if (text.isBlank()) return (0 until count).toList()
        val out = LinkedHashSet<Int>()
        for (part in text.split(',', ';')) {
            val p = part.trim()
            if (p.isEmpty()) continue
            val m = Regex("^(\\d*)\\s*-\\s*(\\d*)$").find(p)
            if (m != null) {
                val a = m.groupValues[1].toIntOrNull() ?: 1
                val b = m.groupValues[2].toIntOrNull() ?: count
                for (i in a..b) if (i in 1..count) out.add(i - 1)
            } else {
                val n = p.toIntOrNull() ?: throw ToolProblem("\"$p\" is not a page number")
                if (n in 1..count) out.add(n - 1)
            }
        }
        if (out.isEmpty()) throw ToolProblem("No pages in \"$text\" (the PDF has $count pages)")
        return out.toList()
    }

    /** groups of pages for split: each part is a list of 0-based pages */
    fun parts(text: String, count: Int): List<List<Int>> =
        text.split(';').map { it.trim() }.filter { it.isNotEmpty() }.map { pages(it, count) }

    // ---------------------------------------------------------------- organise
    fun merge(others: List<File>, name: String): ToolResult {
        val u = PDFMergerUtility()
        u.addSource(src)
        for (f in others) u.addSource(f)
        val tmp = File(ctx.cacheDir, "merged.pdf")
        u.destinationFileName = tmp.path
        try { u.mergeDocuments(MemoryUsageSetting.setupMixed(64L * 1024 * 1024)) } catch (e: InvalidPasswordException) {
            throw ToolProblem("One of the PDFs is locked with a password. Remove the password first.")
        }
        val uri = save(Files.safeName(name)) { out -> tmp.inputStream().use { it.copyTo(out) }; out.flush() }
        tmp.delete()
        return ToolResult(listOf(uri), "${others.size + 1} PDFs put together.")
    }

    /** mode 0: every page on its own, 1: every N pages, 2: by ranges ("1-3; 4-9; 10-") */
    fun split(mode: Int, every: Int, ranges: String, name: String, progress: (Int, Int) -> Unit): ToolResult {
        open().use { doc ->
            val n = doc.numberOfPages
            val groups: List<List<Int>> = when (mode) {
                0 -> (0 until n).map { listOf(it) }
                1 -> (0 until n step max(1, every)).map { s -> (s until min(n, s + max(1, every))).toList() }
                else -> parts(ranges, n)
            }
            if (groups.isEmpty()) throw ToolProblem("Nothing to split.")
            val base = name.trim().ifEmpty { baseName }
            val folder = "$base (split)"
            val wide = groups.size.toString().length
            val out = ArrayList<Uri>()
            for ((k, g) in groups.withIndex()) {
                PDDocument().use { part ->
                    for (i in g) part.importPage(doc.getPage(i))
                    val label = if (g.size == 1) "page ${g[0] + 1}" else "pages ${g.first() + 1}-${g.last() + 1}"
                    val file = "$base ${(k + 1).toString().padStart(wide, '0')} - $label.pdf"
                    out.add(savePdf(part, file, folder))
                }
                progress(k + 1, groups.size)
            }
            return ToolResult(out, "${out.size} files made.", "Documents › Digonto PDF › $folder")
        }
    }

    fun rotate(deg: Int, which: String): ToolResult = open().use { doc ->
        for (i in pages(which, doc.numberOfPages)) {
            val p = doc.getPage(i)
            p.rotation = ((p.rotation + deg) % 360 + 360) % 360
        }
        doc.isAllSecurityToBeRemoved = true
        ToolResult(listOf(savePdf(doc, "$baseName (turned)")), "Pages turned.")
    }

    fun remove(which: String): ToolResult = open().use { doc ->
        val del = pages(which, doc.numberOfPages).sortedDescending()
        if (del.size >= doc.numberOfPages) throw ToolProblem("That would remove every page.")
        for (i in del) doc.removePage(i)
        doc.isAllSecurityToBeRemoved = true
        ToolResult(listOf(savePdf(doc, "$baseName (pages removed)")), "${del.size} page(s) removed.")
    }

    fun extract(which: String): ToolResult = open().use { doc ->
        val keep = pages(which, doc.numberOfPages)
        PDDocument().use { out ->
            for (i in keep) out.importPage(doc.getPage(i))
            ToolResult(listOf(savePdf(out, "$baseName (pages ${which.trim().replace(' ', '_').ifEmpty { "all" }})")), "${keep.size} page(s) saved as a new PDF.")
        }
    }

    /** order: original page numbers (0-based) in the new order; turns: extra quarter turns per entry */
    fun organise(order: List<Int>, turns: List<Int>): ToolResult = open().use { doc ->
        PDDocument().use { out ->
            for ((k, i) in order.withIndex()) {
                val p = out.importPage(doc.getPage(i))
                p.rotation = ((p.rotation + 90 * turns[k]) % 360 + 360) % 360
            }
            ToolResult(listOf(savePdf(out, "$baseName (organised)")), "${order.size} pages saved in the new order.")
        }
    }

    /** where: 0 bottom centre, 1 bottom right, 2 bottom left, 3 top centre, 4 top right; look: 0 "1", 1 "Page 1", 2 "1 / N", 3 "Page 1 of N" */
    fun pageNumbers(where: Int, look: Int, start: Int, size: Float): ToolResult = open().use { doc ->
        val n = doc.numberOfPages
        val font = PDType1Font.HELVETICA
        for (i in 0 until n) {
            val page = doc.getPage(i)
            val num = start + i
            val last = start + n - 1
            val text = when (look) { 0 -> "$num"; 1 -> "Page $num"; 2 -> "$num / $last"; else -> "Page $num of $last" }
            val box = page.cropBox
            val tw = font.getStringWidth(text) / 1000f * size
            val margin = 28f
            val x = when (where) { 1, 4 -> box.upperRightX - margin - tw; 2 -> box.lowerLeftX + margin; else -> box.lowerLeftX + (box.width - tw) / 2 }
            val y = if (where >= 3) box.upperRightY - margin else box.lowerLeftY + margin - size / 2
            PDPageContentStream(doc, page, PDPageContentStream.AppendMode.APPEND, true, true).use { cs ->
                cs.beginText()
                cs.setFont(font, size)
                cs.setNonStrokingColor(0.15f, 0.12f, 0.25f)
                cs.newLineAtOffset(x, y)
                cs.showText(text)
                cs.endText()
            }
        }
        doc.isAllSecurityToBeRemoved = true
        ToolResult(listOf(savePdf(doc, "$baseName (numbered)")), "$n pages numbered.")
    }

    // ---------------------------------------------------------------- edit & sign
    fun watermark(text: String, opacity: Float, diagonal: Boolean, which: String): ToolResult = open().use { doc ->
        if (text.isBlank()) throw ToolProblem("Write the watermark text first.")
        val clean = text.filter { it.code in 32..126 || it.code in 160..255 }
        val font = PDType1Font.HELVETICA_BOLD
        val gs = PDExtendedGraphicsState().apply { nonStrokingAlphaConstant = opacity; strokingAlphaConstant = opacity }
        for (i in pages(which, doc.numberOfPages)) {
            val page = doc.getPage(i)
            val box = page.cropBox
            val diag = Math.hypot(box.width.toDouble(), box.height.toDouble()).toFloat()
            var size = (if (diagonal) diag else box.width) * 0.7f / max(1f, font.getStringWidth(clean) / 1000f)
            size = size.coerceIn(10f, 160f)
            val tw = font.getStringWidth(clean) / 1000f * size
            val angle = if (diagonal) Math.atan2(box.height.toDouble(), box.width.toDouble()) else 0.0
            val cx = box.lowerLeftX + box.width / 2
            val cy = box.lowerLeftY + box.height / 2
            PDPageContentStream(doc, page, PDPageContentStream.AppendMode.APPEND, true, true).use { cs ->
                cs.setGraphicsStateParameters(gs)
                cs.setNonStrokingColor(0.54f, 0.13f, 0.31f)
                cs.beginText()
                cs.setFont(font, size)
                val m = PdfMatrix.getRotateInstance(angle, cx, cy)
                m.translate(-tw / 2, -size / 3)
                cs.setTextMatrix(m)
                cs.showText(clean)
                cs.endText()
            }
        }
        doc.isAllSecurityToBeRemoved = true
        ToolResult(listOf(savePdf(doc, "$baseName (watermark)")), "Watermark added.")
    }

    /** put a signature picture (with see-through background) on a page; x, y, w in 0..1 of the page (y from the top) */
    fun sign(page: Int, sig: Bitmap, x: Float, y: Float, w: Float): ToolResult = open().use { doc ->
        val p = doc.getPage(page)
        val box = p.cropBox
        val img = LosslessFactory.createFromImage(doc, sig)
        val dw = box.width * w
        val dh = dw * sig.height / sig.width
        val px = box.lowerLeftX + box.width * x - dw / 2
        val py = box.upperRightY - box.height * y - dh / 2
        PDPageContentStream(doc, p, PDPageContentStream.AppendMode.APPEND, true, true).use { cs -> cs.drawImage(img, px, py, dw, dh) }
        doc.isAllSecurityToBeRemoved = true
        ToolResult(listOf(savePdf(doc, "$baseName (signed)")), "Signed on page ${page + 1}.")
    }

    // ---------------------------------------------------------------- security
    fun lock(pw: String): ToolResult = open().use { doc ->
        if (pw.length < 4) throw ToolProblem("Use at least 4 characters.")
        val policy = StandardProtectionPolicy(pw, pw, AccessPermission())
        policy.encryptionKeyLength = 256
        doc.protect(policy)
        ToolResult(listOf(savePdf(doc, "$baseName (locked)")), "Saved with a password. Don't forget it - nobody can open the file without it.")
    }

    fun unlock(): ToolResult = open().use { doc ->
        if (!doc.isEncrypted) throw ToolProblem("This PDF has no password.")
        doc.isAllSecurityToBeRemoved = true
        ToolResult(listOf(savePdf(doc, "$baseName (no password)")), "Saved without the password.")
    }

    // ---------------------------------------------------------------- pictures of the pages (Android's own renderer)
    /** a copy without the password, for Android's page renderer */
    private fun plain(): File {
        if (password.isNullOrEmpty()) return src
        val f = File(ctx.cacheDir, "plain.pdf")
        open().use { d -> d.isAllSecurityToBeRemoved = true; d.save(f) }
        return f
    }

    private fun <T> eachPage(width: (Float) -> Int, progress: (Int, Int) -> Unit, use: (Int, Bitmap, Float, Float) -> T): List<T> {
        val f = plain()
        val out = ArrayList<T>()
        ParcelFileDescriptor.open(f, ParcelFileDescriptor.MODE_READ_ONLY).use { fd ->
            PdfRenderer(fd).use { r ->
                for (i in 0 until r.pageCount) {
                    r.openPage(i).use { pg ->
                        val w = width(pg.width.toFloat()).coerceIn(32, 4000)
                        val h = max(1, (w.toLong() * pg.height / pg.width).toInt())
                        val b = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
                        b.eraseColor(Color.WHITE)
                        pg.render(b, null, null, PdfRenderer.Page.RENDER_MODE_FOR_PRINT)
                        out.add(use(i, b, pg.width.toFloat(), pg.height.toFloat()))
                        b.recycle()
                    }
                    progress(i + 1, r.pageCount)
                }
            }
        }
        return out
    }

    /** make scanned pages clean (pages become pictures: meant for scans) */
    fun cleanScans(mode: Int, progress: (Int, Int) -> Unit): ToolResult {
        val pages = eachPage({ pts -> (pts * 200 / 72).toInt().coerceAtMost(2600) }, progress) { _, b, wPt, hPt ->
            val px = IntArray(b.width * b.height)
            b.getPixels(px, 0, b.width, 0, 0, b.width, b.height)
            Processing.clean(px, b.width, b.height, mode)
            val m = b.copy(Bitmap.Config.ARGB_8888, true)
            m.setPixels(px, 0, m.width, 0, 0, m.width, m.height)
            val page = PdfWriter.Page(Images.jpeg(m, 82), m.width, m.height, wPt, hPt)
            m.recycle()
            page
        }
        val uri = save(Files.safeName("$baseName (clean)")) { PdfWriter(it).writeAll(pages, baseName) }
        return ToolResult(listOf(uri), "${pages.size} pages cleaned.")
    }

    /** sense 0: only empty pages, 1: normal, 2: also nearly empty */
    fun removeBlank(sense: Int, progress: (Int, Int) -> Unit): ToolResult {
        val limit = when (sense) { 0 -> 0.0008; 1 -> 0.003; else -> 0.012 }
        val blank = eachPage({ 160 }, progress) { i, b, _, _ ->
            val px = IntArray(b.width * b.height)
            b.getPixels(px, 0, b.width, 0, 0, b.width, b.height)
            // the outer 4 % (scanner edges, punch holes) don't count
            val mx = b.width / 25; val my = b.height / 25
            var ink = 0; var all = 0
            for (y in my until b.height - my) for (x in mx until b.width - mx) { all++; if (Processing.lum(px[y * b.width + x]) < 190) ink++ }
            if (ink.toDouble() / max(1, all) < limit) i else -1
        }.filter { it >= 0 }
        if (blank.isEmpty()) return ToolResult(emptyList(), "No blank pages found.")
        return open().use { doc ->
            if (blank.size >= doc.numberOfPages) throw ToolProblem("Every page looks blank - nothing was changed.")
            for (i in blank.sortedDescending()) doc.removePage(i)
            doc.isAllSecurityToBeRemoved = true
            ToolResult(listOf(savePdf(doc, "$baseName (no blank pages)")), "${blank.size} blank page(s) removed: " + blank.joinToString(", ") { "${it + 1}" } + ".")
        }
    }

    fun toImages(png: Boolean, dpi: Int, which: String, progress: (Int, Int) -> Unit): ToolResult {
        val want = HashSet(pages(which, pageCount()))
        val folder = "$baseName (pages)"
        val uris = eachPage({ pts -> (pts * dpi / 72).toInt() }, progress) { i, b, _, _ ->
            if (i !in want) null else {
                val ext = if (png) "png" else "jpg"
                save("$baseName page ${i + 1}.$ext", if (png) "image/png" else "image/jpeg", folder) { out ->
                    b.compress(if (png) Bitmap.CompressFormat.PNG else Bitmap.CompressFormat.JPEG, 90, out); out.flush()
                }
            }
        }.filterNotNull()
        return ToolResult(uris, "${uris.size} pictures saved.", "Pictures › Digonto PDF › $folder")
    }

    fun toText(): ToolResult = open().use { doc ->
        val text = PDFTextStripper().getText(doc)
        if (text.isBlank()) throw ToolProblem("This PDF has no text (scanned pages are pictures - the desktop app can read them with OCR).")
        val uri = save("$baseName.txt", "text/plain") { it.write(text.toByteArray()); it.flush() }
        ToolResult(listOf(uri), "Text saved (${text.length} characters).")
    }

    fun extractImages(minSide: Int, progress: (Int, Int) -> Unit): ToolResult = open().use { doc ->
        val folder = "$baseName (pictures)"
        val out = ArrayList<Uri>()
        val seen = HashSet<Any>()
        var k = 0
        for (i in 0 until doc.numberOfPages) {
            val res = doc.getPage(i).resources ?: continue
            for (name in res.xObjectNames) {
                val x = try { res.getXObject(name) } catch (e: Exception) { null }
                if (x !is PDImageXObject || !seen.add(x.cosObject)) continue
                if (max(x.width, x.height) < minSide) continue
                val bmp = try { x.image } catch (e: Exception) { null } ?: continue
                k++
                val jpg = x.suffix == "jpg"
                out.add(save("$baseName picture $k.${if (jpg) "jpg" else "png"}", if (jpg) "image/jpeg" else "image/png", folder) { o ->
                    bmp.compress(if (jpg) Bitmap.CompressFormat.JPEG else Bitmap.CompressFormat.PNG, 92, o); o.flush()
                })
                bmp.recycle()
            }
            progress(i + 1, doc.numberOfPages)
        }
        if (out.isEmpty()) throw ToolProblem("No pictures of that size in this PDF.")
        ToolResult(out, "${out.size} pictures saved.", "Pictures › Digonto PDF › $folder")
    }

    /** preset 0: smallest (screen), 1: small (recommended), 2: larger (print) */
    fun compress(preset: Int, progress: (Int, Int) -> Unit): ToolResult = open().use { doc ->
        val (side, q) = when (preset) { 0 -> 1200 to 0.5f; 1 -> 2000 to 0.7f; else -> 3200 to 0.85f }
        var changed = 0
        val seen = HashSet<Any>()
        for (i in 0 until doc.numberOfPages) {
            val res = doc.getPage(i).resources ?: continue
            for (name in res.xObjectNames.toList()) {
                val x = try { res.getXObject(name) } catch (e: Exception) { null }
                if (x !is PDImageXObject || !seen.add(x.cosObject)) continue
                if (x.isStencil || x.bitsPerComponent == 1 || x.softMask != null) continue
                val before = x.cosObject.getLong(COSName.LENGTH)
                val bmp = try { x.image } catch (e: Exception) { null } ?: continue
                val k = min(1f, side.toFloat() / max(bmp.width, bmp.height))
                val small = if (k < 1f) Bitmap.createScaledBitmap(bmp, (bmp.width * k).toInt().coerceAtLeast(1), (bmp.height * k).toInt().coerceAtLeast(1), true) else bmp
                val jpg = JPEGFactory.createFromImage(doc, small, q)
                if (before <= 0 || jpg.cosObject.getLong(COSName.LENGTH) < before * 0.9) { res.put(name, jpg); changed++ }
                if (small !== bmp) small.recycle()
                bmp.recycle()
            }
            progress(i + 1, doc.numberOfPages)
        }
        doc.isAllSecurityToBeRemoved = true
        val tmp = File(ctx.cacheDir, "small.pdf")
        doc.save(tmp)
        val a = src.length(); val b = tmp.length()
        if (b >= a) { tmp.delete(); throw ToolProblem("This PDF is already small - it could not be made smaller.") }
        val uri = save(Files.safeName("$baseName (smaller)")) { out -> tmp.inputStream().use { it.copyTo(out) }; out.flush() }
        tmp.delete()
        ToolResult(listOf(uri), "From ${mb(a)} to ${mb(b)} ($changed pictures made lighter).")
    }

    fun info(): String = open().use { doc ->
        val i = doc.documentInformation
        val box = doc.getPage(0).mediaBox
        val fmt = java.text.SimpleDateFormat("yyyy-MM-dd HH:mm", java.util.Locale.ROOT)
        buildString {
            append("Pages: ${doc.numberOfPages}\n")
            append("Page size: ${(box.width / 72 * 25.4).toInt()} × ${(box.height / 72 * 25.4).toInt()} mm\n")
            append("File size: ${mb(src.length())}\n")
            append("Password: ${if (doc.isEncrypted) "yes" else "no"}\n")
            append("PDF version: ${doc.version}\n")
            i.title?.takeIf { it.isNotBlank() }?.let { append("Title: $it\n") }
            i.author?.takeIf { it.isNotBlank() }?.let { append("Author: $it\n") }
            i.creator?.takeIf { it.isNotBlank() }?.let { append("Made with: $it\n") }
            i.producer?.takeIf { it.isNotBlank() }?.let { append("Written by: $it\n") }
            i.creationDate?.let { append("Created: ${fmt.format(it.time)}\n") }
            i.modificationDate?.let { append("Changed: ${fmt.format(it.time)}\n") }
        }.trim()
    }

    companion object {
        fun mb(b: Long): String = if (b < 1024 * 1024) "${b / 1024} KB" else String.format(java.util.Locale.ROOT, "%.1f MB", b / 1048576.0)

        /** copy a PDF the user picked into our cache (the tools work on files) */
        fun copyIn(ctx: Context, uri: Uri, name: String): File {
            val f = File(ctx.cacheDir, "tools/$name").apply { parentFile?.mkdirs() }
            ctx.contentResolver.openInputStream(uri)?.use { i -> f.outputStream().use { i.copyTo(it) } }
                ?: throw ToolProblem("The PDF could not be read.")
            return f
        }
    }
}

@Suppress("unused")
private fun PDPage.sizeLabel() = "${mediaBox.width} x ${mediaBox.height}"
