package dev.digonto.pdf

import android.content.ClipData
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.pdf.PdfRenderer
import android.net.Uri
import android.os.Bundle
import android.os.ParcelFileDescriptor
import android.util.LruCache
import android.view.GestureDetector
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.FileProvider
import androidx.lifecycle.lifecycleScope
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.io.File

/** read a PDF: pages one under the other; tap a page to zoom; share or save a copy */
class ViewerActivity : AppCompatActivity() {

    private var fd: ParcelFileDescriptor? = null
    private var renderer: PdfRenderer? = null
    private val lock = Mutex()
    private val cache = object : LruCache<Int, Bitmap>(24 * 1024 * 1024) {
        override fun sizeOf(key: Int, value: Bitmap) = value.byteCount
    }
    private lateinit var uri: Uri
    private var name = "PDF"

    private val saveCopy = registerForActivityResult(ActivityResultContracts.CreateDocument("application/pdf")) { dest ->
        if (dest != null) lifecycleScope.launch {
            val ok = withContext(Dispatchers.IO) {
                try {
                    contentResolver.openInputStream(uri)?.use { i -> contentResolver.openOutputStream(dest)?.use { o -> i.copyTo(o) } }
                    true
                } catch (e: Exception) { false }
            }
            Toast.makeText(this@ViewerActivity, if (ok) "Saved." else "Could not save the copy.", Toast.LENGTH_SHORT).show()
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        uri = intent.data ?: run { finish(); return }
        name = Files.nameOf(this, uri)
        try {
            fd = contentResolver.openFileDescriptor(uri, "r")
            renderer = PdfRenderer(fd!!)
        } catch (e: Exception) {
            Toast.makeText(this, tr("This PDF can't be opened (it may be locked with a password or damaged)."), Toast.LENGTH_LONG).show()
            finish(); return
        }
        Files.remember(this, uri, name)
        val count = renderer!!.pageCount
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setBackgroundColor(0xFFE9E3F1.toInt()) }
        val bar = header(name, if (count == 1) "1 page" else "$count pages") { finish() }
        headerAction(bar, tr("Tools")) {
            startActivity(Intent(this, ToolsActivity::class.java).setData(uri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
        }
        headerAction(bar, tr("Share")) { share() }
        headerAction(bar, tr("Save copy")) { saveCopy.launch(name) }
        root.addView(bar)
        val list = RecyclerView(this).apply {
            layoutManager = LinearLayoutManager(this@ViewerActivity)
            adapter = PageAdapter(count)
            setPadding(dp(10), dp(6), dp(10), dp(16))
            clipToPadding = false
        }
        root.addView(list, LinearLayout.LayoutParams(MATCH, 0, 1f))
        setContentView(root)
    }

    override fun onDestroy() {
        super.onDestroy()
        try { renderer?.close() } catch (e: Exception) { }
        try { fd?.close() } catch (e: Exception) { }
    }

    private suspend fun render(i: Int, width: Int): Bitmap? = lock.withLock {
        val r = renderer ?: return null
        withContext(Dispatchers.IO) {
            try {
                r.openPage(i).use { pg ->
                    val w = width.coerceAtLeast(200)
                    val h = (w.toFloat() * pg.height / pg.width).toInt().coerceAtLeast(1)
                    val b = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
                    b.eraseColor(Color.WHITE)
                    pg.render(b, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                    b
                }
            } catch (e: Exception) { null }
        }
    }

    private fun share() {
        lifecycleScope.launch {
            val shareUri = withContext(Dispatchers.IO) {
                try {
                    val dir = File(cacheDir, "share").apply { mkdirs(); listFiles()?.forEach { it.delete() } }
                    val f = File(dir, Files.safeName(name))
                    contentResolver.openInputStream(uri)?.use { i -> f.outputStream().use { i.copyTo(it) } }
                    FileProvider.getUriForFile(this@ViewerActivity, "dev.digonto.pdf.files", f)
                } catch (e: Exception) { null }
            } ?: run { Toast.makeText(this@ViewerActivity, tr("Could not share it."), Toast.LENGTH_SHORT).show(); return@launch }
            val send = Intent(Intent.ACTION_SEND).apply {
                type = "application/pdf"
                putExtra(Intent.EXTRA_STREAM, shareUri)
                clipData = ClipData.newRawUri(name, shareUri)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            startActivity(Intent.createChooser(send, "Share $name"))
        }
    }

    private fun zoom(i: Int) {
        val view = ZoomView(this)
        val box = FrameLayout(this).apply { setBackgroundColor(0xEE120C2C.toInt()) }
        box.addView(view, FrameLayout.LayoutParams(MATCH, MATCH))
        val close = glassButton(tr("✕ Close")) { }
        box.addView(close, FrameLayout.LayoutParams(WRAP, WRAP).apply { setMargins(dp(14), dp(14), 0, 0) })
        val dlg = android.app.Dialog(this, android.R.style.Theme_Black_NoTitleBar_Fullscreen)
        dlg.setContentView(box)
        close.setOnClickListener { dlg.dismiss() }
        dlg.show()
        lifecycleScope.launch {
            val b = render(i, (resources.displayMetrics.widthPixels * 2.5f).toInt().coerceAtMost(3000))
            if (b != null) view.setImageBitmap(b)
        }
    }

    private inner class PageAdapter(val count: Int) : RecyclerView.Adapter<PageAdapter.Holder>() {
        inner class Holder(val img: ImageView, val label: TextView, val box: LinearLayout) : RecyclerView.ViewHolder(box)

        override fun getItemCount() = count

        override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): Holder {
            val box = LinearLayout(parent.context).apply { orientation = LinearLayout.VERTICAL; setPadding(0, dp(6), 0, dp(6)) }
            val img = ImageView(parent.context).apply {
                adjustViewBounds = true
                scaleType = ImageView.ScaleType.FIT_CENTER
                setBackgroundColor(Dg.CARD)
                elevation = dpf(3f)
            }
            val label = TextView(parent.context).apply {
                textSize = 11f
                setTextColor(Dg.SOFT)
                gravity = android.view.Gravity.CENTER
                setPadding(0, dp(4), 0, 0)
            }
            box.addView(img, LinearLayout.LayoutParams(MATCH, WRAP))
            box.addView(label, LinearLayout.LayoutParams(MATCH, WRAP))
            box.layoutParams = RecyclerView.LayoutParams(MATCH, WRAP)
            return Holder(img, label, box)
        }

        override fun onBindViewHolder(h: Holder, pos: Int) {
            h.label.text = "${pos + 1} / $count"
            h.img.setImageBitmap(null)
            h.img.minimumHeight = dp(300)
            h.img.tag = pos
            h.img.setOnClickListener { zoom(pos) }
            val hit = cache.get(pos)
            if (hit != null) { h.img.setImageBitmap(hit); return }
            lifecycleScope.launch {
                val w = resources.displayMetrics.widthPixels - dp(20)
                val b = render(pos, w) ?: return@launch
                cache.put(pos, b)
                if (h.img.tag == pos) h.img.setImageBitmap(b)
            }
        }
    }
}

/** a picture you can pinch to zoom, drag, and double-tap */
class ZoomView(ctx: android.content.Context) : androidx.appcompat.widget.AppCompatImageView(ctx) {
    private val m = Matrix()
    private var scale = 1f
    private var base = 1f
    private var lastX = 0f
    private var lastY = 0f

    private val pinch = ScaleGestureDetector(ctx, object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
        override fun onScale(d: ScaleGestureDetector): Boolean {
            val f = d.scaleFactor
            val ns = (scale * f).coerceIn(1f, 6f)
            val k = ns / scale
            scale = ns
            m.postScale(k, k, d.focusX, d.focusY)
            imageMatrix = m
            return true
        }
    })
    private val taps = GestureDetector(ctx, object : GestureDetector.SimpleOnGestureListener() {
        override fun onDoubleTap(e: MotionEvent): Boolean {
            if (scale > 1.05f) fit() else { scale = 2.5f; m.postScale(2.5f, 2.5f, e.x, e.y); imageMatrix = m }
            return true
        }
    })

    init { scaleType = ImageView.ScaleType.MATRIX }

    override fun setImageBitmap(bm: Bitmap?) {
        super.setImageBitmap(bm)
        post { fit() }
    }

    private fun fit() {
        val d = drawable ?: return
        base = minOf(width.toFloat() / d.intrinsicWidth, height.toFloat() / d.intrinsicHeight)
        m.reset()
        m.postScale(base, base)
        m.postTranslate((width - d.intrinsicWidth * base) / 2, (height - d.intrinsicHeight * base) / 2)
        scale = 1f
        imageMatrix = m
    }

    override fun onTouchEvent(e: MotionEvent): Boolean {
        pinch.onTouchEvent(e)
        taps.onTouchEvent(e)
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> { lastX = e.x; lastY = e.y }
            MotionEvent.ACTION_MOVE -> if (!pinch.isInProgress && e.pointerCount == 1) {
                m.postTranslate(e.x - lastX, e.y - lastY)
                imageMatrix = m
                lastX = e.x; lastY = e.y
            }
            MotionEvent.ACTION_POINTER_UP -> { lastX = e.x; lastY = e.y }
        }
        return true
    }
}
