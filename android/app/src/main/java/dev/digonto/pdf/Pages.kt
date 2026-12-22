package dev.digonto.pdf

import android.content.ContentValues
import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Matrix
import android.graphics.Paint
import android.net.Uri
import android.os.Environment
import android.provider.MediaStore
import android.provider.OpenableColumns
import androidx.exifinterface.media.ExifInterface
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.File
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

/** one scanned page: the photo file, where the page is in it, turn, and how to clean it */
class ScanPage(val file: File) {
    var corners: FloatArray = Processing.defaultCorners()
    var turns = 0                       // quarter turns clockwise, after straightening
    var mode = Processing.MODE_CLEAN
}

/** the pages of the scan in progress (shared by the camera and the review screen) */
object Session {
    val pages = ArrayList<ScanPage>()

    fun dir(ctx: Context): File = File(ctx.cacheDir, "scan").apply { mkdirs() }

    fun newFile(ctx: Context): File = File(dir(ctx), "page-${System.currentTimeMillis()}-${pages.size}.jpg")

    fun clear(ctx: Context) {
        pages.clear()
        dir(ctx).listFiles()?.forEach { it.delete() }
    }

    /** a picture from the gallery or another app becomes a page */
    fun addFromUri(ctx: Context, uri: Uri): ScanPage? {
        val f = newFile(ctx)
        return try {
            ctx.contentResolver.openInputStream(uri)?.use { inp -> f.outputStream().use { inp.copyTo(it) } } ?: return null
            add(f, findPage = false)
        } catch (e: Exception) {
            f.delete(); null
        }
    }

    fun add(f: File, findPage: Boolean = true): ScanPage {
        val p = ScanPage(f)
        if (findPage) {
            Images.load(f, 320)?.let { small ->
                val px = IntArray(small.width * small.height)
                small.getPixels(px, 0, small.width, 0, 0, small.width, small.height)
                Processing.findCorners(px, small.width, small.height)?.let { p.corners = it }
                small.recycle()
            }
        } else {
            p.corners = floatArrayOf(0f, 0f, 1f, 0f, 1f, 1f, 0f, 1f)
        }
        pages.add(p)
        return p
    }
}

object Images {
    /** decode a photo, turned upright (EXIF), the long side at most maxSide */
    fun load(f: File, maxSide: Int): Bitmap? {
        val o = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(f.path, o)
        if (o.outWidth <= 0) return null
        var s = 1
        while (max(o.outWidth, o.outHeight) / (s * 2) >= maxSide) s *= 2
        val bmp = BitmapFactory.decodeFile(f.path, BitmapFactory.Options().apply { inSampleSize = s }) ?: return null
        val deg = try {
            when (ExifInterface(f.path).getAttributeInt(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL)) {
                ExifInterface.ORIENTATION_ROTATE_90 -> 90
                ExifInterface.ORIENTATION_ROTATE_180 -> 180
                ExifInterface.ORIENTATION_ROTATE_270 -> 270
                else -> 0
            }
        } catch (e: Exception) { 0 }
        var out = if (deg != 0) rotate(bmp, deg) else bmp
        val long = max(out.width, out.height)
        if (long > maxSide) {
            val k = maxSide.toFloat() / long
            val sc = Bitmap.createScaledBitmap(out, (out.width * k).roundToInt(), (out.height * k).roundToInt(), true)
            if (sc != out) out.recycle()
            out = sc
        }
        return out
    }

    fun rotate(b: Bitmap, deg: Int): Bitmap {
        if (deg % 360 == 0) return b
        val m = Matrix().apply { postRotate(deg.toFloat()) }
        val r = Bitmap.createBitmap(b, 0, 0, b.width, b.height, m, true)
        if (r != b) b.recycle()
        return r
    }

    /** cut the page out of the photo and make it a straight rectangle */
    fun straighten(src: Bitmap, c: FloatArray): Bitmap {
        val w = src.width - 1f
        val h = src.height - 1f
        val p = FloatArray(8) { if (it % 2 == 0) c[it] * w else c[it] * h }
        val outW = max(hypot(p[2] - p[0], p[3] - p[1]), hypot(p[4] - p[6], p[5] - p[7])).roundToInt().coerceIn(16, 4000)
        val outH = max(hypot(p[6] - p[0], p[7] - p[1]), hypot(p[4] - p[2], p[5] - p[3])).roundToInt().coerceIn(16, 4000)
        val dst = floatArrayOf(0f, 0f, outW.toFloat(), 0f, outW.toFloat(), outH.toFloat(), 0f, outH.toFloat())
        val m = Matrix()
        if (!m.setPolyToPoly(p, 0, dst, 0, 4)) return src.copy(Bitmap.Config.ARGB_8888, true)
        val out = Bitmap.createBitmap(outW, outH, Bitmap.Config.ARGB_8888)
        out.eraseColor(-1)
        Canvas(out).drawBitmap(src, m, Paint(Paint.FILTER_BITMAP_FLAG or Paint.ANTI_ALIAS_FLAG))
        return out
    }

    /** the finished page: straightened, turned, cleaned */
    fun finish(page: ScanPage, maxSide: Int): Bitmap? {
        val src = load(page.file, maxSide) ?: return null
        var b = straighten(src, page.corners)
        src.recycle()
        b = rotate(b, page.turns * 90)
        if (page.mode != Processing.MODE_ORIGINAL) {
            val px = IntArray(b.width * b.height)
            b.getPixels(px, 0, b.width, 0, 0, b.width, b.height)
            Processing.clean(px, b.width, b.height, page.mode)
            if (!b.isMutable) { val m = b.copy(Bitmap.Config.ARGB_8888, true); b.recycle(); b = m }
            b.setPixels(px, 0, b.width, 0, 0, b.width, b.height)
        }
        return b
    }

    fun jpeg(b: Bitmap, quality: Int): ByteArray =
        ByteArrayOutputStream().also { b.compress(Bitmap.CompressFormat.JPEG, quality, it) }.toByteArray()
}

/** saved and opened PDFs */
object Files {
    private const val PREFS = "digonto-pdf"

    /** a new PDF in Documents/Digonto PDF (no storage permission needed since Android 10) */
    fun newPdf(ctx: Context, name: String): Uri? {
        val v = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name)
            put(MediaStore.MediaColumns.MIME_TYPE, "application/pdf")
            put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOCUMENTS + "/Digonto PDF")
        }
        return ctx.contentResolver.insert(MediaStore.Files.getContentUri("external"), v)
    }

    fun nameOf(ctx: Context, uri: Uri): String {
        try {
            ctx.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
                if (c.moveToFirst() && !c.isNull(0)) return c.getString(0)
            }
        } catch (e: Exception) { }
        return uri.lastPathSegment?.substringAfterLast('/') ?: "PDF"
    }

    fun remember(ctx: Context, uri: Uri, name: String) {
        val list = recent(ctx).filter { it.first != uri.toString() }.toMutableList()
        list.add(0, uri.toString() to name)
        val arr = JSONArray()
        list.take(30).forEach { arr.put(JSONObject().put("uri", it.first).put("name", it.second)) }
        ctx.getSharedPreferences(PREFS, 0).edit().putString("recent", arr.toString()).apply()
    }

    fun forget(ctx: Context, uri: String) {
        val arr = JSONArray()
        recent(ctx).filter { it.first != uri }.forEach { arr.put(JSONObject().put("uri", it.first).put("name", it.second)) }
        ctx.getSharedPreferences(PREFS, 0).edit().putString("recent", arr.toString()).apply()
    }

    fun recent(ctx: Context): List<Pair<String, String>> {
        val s = ctx.getSharedPreferences(PREFS, 0).getString("recent", "[]") ?: "[]"
        return try {
            val a = JSONArray(s)
            (0 until a.length()).map { a.getJSONObject(it).let { o -> o.getString("uri") to o.getString("name") } }
        } catch (e: Exception) { emptyList() }
    }

    fun letter(ctx: Context) = ctx.getSharedPreferences(PREFS, 0).getBoolean("letter", false)
    fun setLetter(ctx: Context, v: Boolean) = ctx.getSharedPreferences(PREFS, 0).edit().putBoolean("letter", v).apply()

    fun stampName(): String =
        "Scan " + java.text.SimpleDateFormat("yyyy-MM-dd HH.mm", java.util.Locale.ROOT).format(java.util.Date())

    fun safeName(s: String): String {
        val t = s.trim().replace(Regex("[\\\\/:*?\"<>|]"), " ").trim().ifEmpty { stampName() }
        return if (t.lowercase().endsWith(".pdf")) t else "$t.pdf"
    }

    @Suppress("unused")
    fun clampSide(v: Int) = min(max(v, 600), 4000)
}
