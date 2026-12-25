package dev.digonto.pdf

import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.pdf.PdfRenderer
import android.os.Bundle
import android.os.ParcelFileDescriptor
import android.view.MotionEvent
import android.view.View
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.SeekBar
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

/** draw a signature once (it is kept on this phone only), then tap where it goes on the page */
class SignActivity : AppCompatActivity() {

    private lateinit var tools: PdfTools
    private lateinit var plain: File
    private lateinit var stage: PlaceView
    private lateinit var title: TextView
    private var page = 0
    private var count = 1
    private val sigFile by lazy { File(filesDir, "signature.png") }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val uri = intent.data ?: run { finish(); return }
        val name = Files.nameOf(this, uri).removeSuffix(".pdf")
        val src = try { PdfTools.copyIn(this, uri, "sign.pdf") } catch (e: Exception) { finish(); return }
        tools = PdfTools(this, src, name, intent.getStringExtra("password"))
        plain = src

        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setBackgroundColor(0xFF120C2C.toInt()) }
        val bar = header(tr("Sign"), name) { finish() }
        title = (bar.getChildAt(1) as LinearLayout).getChildAt(0) as TextView
        headerAction(bar, tr("Save")) { save() }
        root.addView(bar)
        stage = PlaceView(this)
        root.addView(stage, LinearLayout.LayoutParams(MATCH, 0, 1f))
        val size = SeekBar(this).apply {
            max = 100; progress = 30
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(s: SeekBar, p: Int, user: Boolean) { stage.size = 0.1f + p / 100f * 0.6f }
                override fun onStartTrackingTouch(s: SeekBar) {}
                override fun onStopTrackingTouch(s: SeekBar) {}
            })
        }
        root.addView(TextView(this).apply { text = tr("Tap where the signature goes · size:"); textSize = 13f; setTextColor(0xFFE9D5EE.toInt()); setPadding(dp(16), dp(8), 0, 0) })
        root.addView(size, LinearLayout.LayoutParams(MATCH, WRAP).apply { setMargins(dp(10), 0, dp(10), 0) })
        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; setPadding(dp(8), dp(8), dp(8), dp(16)) }
        row.addView(glassButton(tr("‹ Page")) { go(-1) }.lp(0, WRAP, 1f, dp(4)))
        row.addView(glassButton(tr("New signature")) { draw() }.lp(0, WRAP, 1.4f, dp(4)))
        row.addView(glassButton(tr("Page ›")) { go(1) }.lp(0, WRAP, 1f, dp(4)))
        root.addView(row)
        setContentView(root)

        lifecycleScope.launch {
            val ok = withContext(Dispatchers.IO) {
                try {
                    if (!tools.password.isNullOrEmpty()) {
                        plain = File(cacheDir, "sign-plain.pdf")
                        tools.open().use { d -> d.isAllSecurityToBeRemoved = true; d.save(plain) }
                    }
                    count = tools.pageCount(); true
                } catch (e: Exception) { false }
            }
            if (!ok) { Toast.makeText(this@SignActivity, tr("This PDF can't be opened (password?)."), Toast.LENGTH_LONG).show(); finish(); return@launch }
            if (sigFile.exists()) stage.sig = BitmapFactory.decodeFile(sigFile.path)
            show()
            if (stage.sig == null) draw()
        }
    }

    private fun go(d: Int) { page = (page + d + count) % count; show() }

    private fun show() {
        title.text = "Sign · page ${page + 1} of $count"
        lifecycleScope.launch {
            val b = withContext(Dispatchers.IO) {
                try {
                    ParcelFileDescriptor.open(plain, ParcelFileDescriptor.MODE_READ_ONLY).use { fd ->
                        PdfRenderer(fd).use { r ->
                            r.openPage(page).use { pg ->
                                val w = 1200
                                val bmp = Bitmap.createBitmap(w, (w.toLong() * pg.height / pg.width).toInt().coerceAtLeast(1), Bitmap.Config.ARGB_8888)
                                bmp.eraseColor(Color.WHITE)
                                pg.render(bmp, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                                bmp
                            }
                        }
                    }
                } catch (e: Exception) { null }
            }
            stage.page = b
        }
    }

    private fun draw() {
        val pad = PadView(this)
        val box = FrameLayout(this).apply { setPadding(dp(16), dp(8), dp(16), 0); addView(pad, FrameLayout.LayoutParams(MATCH, dp(200))) }
        AlertDialog.Builder(this).setTitle(tr("Draw your signature")).setView(box)
            .setPositiveButton(tr("Use it")) { _, _ ->
                val b = pad.result() ?: return@setPositiveButton
                sigFile.outputStream().use { b.compress(Bitmap.CompressFormat.PNG, 100, it) }
                stage.sig = b
            }
            .setNeutralButton(tr("Clear"), null)
            .setNegativeButton(tr("Cancel"), null)
            .create().apply {
                setOnShowListener { getButton(AlertDialog.BUTTON_NEUTRAL).setOnClickListener { pad.clear() } }
            }.show()
    }

    private fun save() {
        val s = stage.sig ?: run { draw(); return }
        val spot = stage.spot ?: run { Toast.makeText(this, tr("Tap on the page where the signature goes."), Toast.LENGTH_SHORT).show(); return }
        lifecycleScope.launch {
            try {
                val r = withContext(Dispatchers.IO) { tools.sign(page, s, spot.x, spot.y, stage.size) }
                Toast.makeText(this@SignActivity, r.message, Toast.LENGTH_SHORT).show()
                startActivity(Intent(this@SignActivity, ViewerActivity::class.java).setData(r.uris[0]))
                finish()
            } catch (e: Exception) {
                Toast.makeText(this@SignActivity, "Could not save: ${e.message}", Toast.LENGTH_LONG).show()
            }
        }
    }
}

/** the page with the signature where it was tapped */
class PlaceView(ctx: Context) : View(ctx) {
    var page: Bitmap? = null
        set(v) { field = v; invalidate() }
    var sig: Bitmap? = null
        set(v) { field = v; invalidate() }
    var size = 0.28f                         // width of the signature, part of the page width
        set(v) { field = v; invalidate() }
    var spot: android.graphics.PointF? = null
    private val box = RectF()
    private val img = Paint(Paint.FILTER_BITMAP_FLAG)
    private val frame = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; color = Dg.ROSE; strokeWidth = ctx.dpf(1.5f) }

    override fun onDraw(c: Canvas) {
        val p = page ?: return
        val pad = context.dpf(12f)
        val k = minOf((width - 2 * pad) / p.width, (height - 2 * pad) / p.height)
        val w = p.width * k; val h = p.height * k
        box.set((width - w) / 2, (height - h) / 2, (width + w) / 2, (height + h) / 2)
        c.drawBitmap(p, null, box, img)
        val s = sig ?: return
        val at = spot ?: return
        val sw = w * size
        val sh = sw * s.height / s.width
        val cx = box.left + at.x * w; val cy = box.top + at.y * h
        val r = RectF(cx - sw / 2, cy - sh / 2, cx + sw / 2, cy + sh / 2)
        c.drawBitmap(s, null, r, img)
        c.drawRect(r, frame)
    }

    @SuppressLint("ClickableViewAccessibility")
    override fun onTouchEvent(e: MotionEvent): Boolean {
        if (box.width() <= 0) return false
        if (e.actionMasked == MotionEvent.ACTION_DOWN || e.actionMasked == MotionEvent.ACTION_MOVE) {
            spot = android.graphics.PointF(((e.x - box.left) / box.width()).coerceIn(0f, 1f), ((e.y - box.top) / box.height()).coerceIn(0f, 1f))
            invalidate()
        }
        return true
    }
}

/** a white pad to draw on with a finger; the result has a see-through background, cut to the ink */
class PadView(ctx: Context) : View(ctx) {
    private val path = Path()
    private val ink = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE; color = 0xFF14143C.toInt(); strokeWidth = ctx.dpf(3.2f)
        strokeCap = Paint.Cap.ROUND; strokeJoin = Paint.Join.ROUND
    }
    private val line = Paint().apply { color = 0xFFD0C4E1.toInt(); strokeWidth = ctx.dpf(1f) }
    private var empty = true

    init { setBackgroundColor(Dg.CARD) }

    fun clear() { path.reset(); empty = true; invalidate() }

    override fun onDraw(c: Canvas) {
        c.drawLine(width * 0.08f, height * 0.75f, width * 0.92f, height * 0.75f, line)
        c.drawPath(path, ink)
    }

    @SuppressLint("ClickableViewAccessibility")
    override fun onTouchEvent(e: MotionEvent): Boolean {
        parent?.requestDisallowInterceptTouchEvent(true)
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> { path.moveTo(e.x, e.y); empty = false }
            MotionEvent.ACTION_MOVE -> {
                for (i in 0 until e.historySize) path.lineTo(e.getHistoricalX(i), e.getHistoricalY(i))
                path.lineTo(e.x, e.y)
            }
        }
        invalidate()
        return true
    }

    fun result(): Bitmap? {
        if (empty || width == 0) return null
        val b = RectF()
        path.computeBounds(b, true)
        val m = ink.strokeWidth
        b.inset(-m, -m)
        val full = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888)
        Canvas(full).drawPath(path, ink)
        val l = b.left.toInt().coerceIn(0, width - 1); val t = b.top.toInt().coerceIn(0, height - 1)
        val r = b.right.toInt().coerceIn(l + 1, width); val bt = b.bottom.toInt().coerceIn(t + 1, height)
        val out = Bitmap.createBitmap(full, l, t, r - l, bt - t)
        // twice the size: sharper on the page
        return Bitmap.createScaledBitmap(out, out.width * 2, out.height * 2, true)
    }
}
