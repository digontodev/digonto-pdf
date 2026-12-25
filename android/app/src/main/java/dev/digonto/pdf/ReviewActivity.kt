package dev.digonto.pdf

import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.os.Bundle
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.widget.CheckBox
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.HorizontalScrollView
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlin.math.hypot

/** check every page: move the corners, turn it, pick the clean-up, then save the PDF */
class ReviewActivity : AppCompatActivity() {

    private var index = 0
    private lateinit var corners: CornerView
    private lateinit var result: ImageView
    private lateinit var title: TextView
    private lateinit var modeBtn: TextView
    private lateinit var viewBtn: TextView
    private var showResult = false
    private var job: Job? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (Session.pages.isEmpty()) { finish(); return }
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setBackgroundColor(0xFF120C2C.toInt()) }
        val bar = header(tr("Check the pages"), null) { finish() }
        title = (bar.getChildAt(1) as LinearLayout).getChildAt(0) as TextView
        headerAction(bar, tr("Save PDF")) { askSave() }
        root.addView(bar)

        val stage = FrameLayout(this)
        corners = CornerView(this)
        result = ImageView(this).apply { scaleType = ImageView.ScaleType.FIT_CENTER; visibility = View.GONE }
        stage.addView(corners, FrameLayout.LayoutParams(MATCH, MATCH))
        stage.addView(result, FrameLayout.LayoutParams(MATCH, MATCH))
        root.addView(stage, LinearLayout.LayoutParams(MATCH, 0, 1f))

        val tools = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(8), dp(10), dp(8), dp(10))
        }
        tools.addView(glassButton("‹") { go(-1) }); tools.addView(space())
        modeBtn = glassButton("") { nextMode() }; tools.addView(modeBtn); tools.addView(space())
        tools.addView(glassButton(tr("Turn ↻")) { turn() }); tools.addView(space())
        viewBtn = glassButton(tr("See result")) { toggleResult() }; tools.addView(viewBtn); tools.addView(space())
        tools.addView(glassButton(tr("Whole picture")) { wholePicture() }); tools.addView(space())
        tools.addView(glassButton(tr("Delete")) { deletePage() }); tools.addView(space())
        tools.addView(glassButton("›") { go(1) })
        val scroller = HorizontalScrollView(this).apply { isHorizontalScrollBarEnabled = false; addView(tools) }
        root.addView(scroller, LinearLayout.LayoutParams(MATCH, WRAP))

        val bottom = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(dp(14), 0, dp(14), dp(18))
        }
        bottom.addView(plainButton(tr("+ More pages")) {
            startActivity(Intent(this, ScanActivity::class.java))
        }.lp(0, WRAP, 1f))
        bottom.addView(View(this).lp(dp(10), 1))
        bottom.addView(mainButton(tr("Save PDF")) { askSave() }.lp(0, WRAP, 1f))
        root.addView(bottom)
        setContentView(root)
    }

    override fun onResume() {
        super.onResume()
        if (Session.pages.isEmpty()) { finish(); return }
        index = index.coerceIn(0, Session.pages.size - 1)
        show()
    }

    private fun space() = View(this).lp(dp(6), 1)

    private fun page() = Session.pages[index]

    private fun show() {
        val n = Session.pages.size
        title.text = "Page ${index + 1} of $n"
        val p = page()
        modeBtn.text = when (p.mode) {
            Processing.MODE_CLEAN -> "Clean · colours kept"
            Processing.MODE_GRAY -> "Black & white"
            else -> "Original"
        }
        job?.cancel()
        job = lifecycleScope.launch {
            val b = withContext(Dispatchers.IO) { Images.load(p.file, 1600) }
            if (b != null) corners.setPage(b, p)
            if (showResult) renderResult()
        }
    }

    private fun renderResult() {
        val p = page()
        result.setImageDrawable(null)
        lifecycleScope.launch {
            val b = withContext(Dispatchers.Default) { Images.finish(p, 1400) }
            if (b != null && p === page()) result.setImageBitmap(b)
        }
    }

    private fun go(d: Int) {
        val n = Session.pages.size
        if (n == 0) return
        index = (index + d + n) % n
        show()
    }

    private fun nextMode() {
        val p = page()
        p.mode = (p.mode + 1) % 3
        show()
    }

    private fun turn() {
        page().turns = (page().turns + 1) % 4
        if (!showResult) toggleResult() else renderResult()
        Toast.makeText(this, tr("Turned - the result shows how the page will look"), Toast.LENGTH_SHORT).show()
    }

    private fun toggleResult() {
        showResult = !showResult
        result.visibility = if (showResult) View.VISIBLE else View.GONE
        corners.visibility = if (showResult) View.GONE else View.VISIBLE
        viewBtn.text = if (showResult) "Move corners" else "See result"
        if (showResult) renderResult()
    }

    private fun wholePicture() {
        page().corners = floatArrayOf(0f, 0f, 1f, 0f, 1f, 1f, 0f, 1f)
        corners.invalidate()
        if (showResult) renderResult()
    }

    private fun deletePage() {
        AlertDialog.Builder(this)
            .setMessage("Delete page ${index + 1}?")
            .setPositiveButton(tr("Delete")) { _, _ ->
                val p = Session.pages.removeAt(index)
                p.file.delete()
                if (Session.pages.isEmpty()) finish() else { index = index.coerceAtMost(Session.pages.size - 1); show() }
            }
            .setNegativeButton(tr("Cancel"), null)
            .show()
    }

    private fun askSave() {
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(22), dp(8), dp(22), 0) }
        val name = EditText(this).apply { setText(Files.stampName()); setSelectAllOnFocus(true); isSingleLine = true }
        val letter = CheckBox(this).apply { text = tr("US Letter pages (instead of A4)"); isChecked = Files.letter(this@ReviewActivity) }
        box.addView(name); box.addView(letter)
        AlertDialog.Builder(this)
            .setTitle(tr("Save as PDF"))
            .setMessage(tr("It goes to Documents › Digonto PDF."))
            .setView(box)
            .setPositiveButton(tr("Save")) { _, _ ->
                Files.setLetter(this, letter.isChecked)
                save(Files.safeName(name.text.toString()), letter.isChecked)
            }
            .setNegativeButton(tr("Cancel"), null)
            .show()
    }

    private fun save(name: String, letter: Boolean) {
        val bar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply { max = Session.pages.size }
        val wait = AlertDialog.Builder(this)
            .setTitle(tr("Making the PDF…"))
            .setView(FrameLayout(this).apply { setPadding(dp(22), dp(10), dp(22), 0); addView(bar) })
            .setCancelable(false)
            .show()
        lifecycleScope.launch {
            val uri = withContext(Dispatchers.Default) {
                val out = ArrayList<PdfWriter.Page>()
                for ((i, p) in Session.pages.withIndex()) {
                    val b = Images.finish(p, 2400) ?: continue
                    val (w, h) = PdfWriter.pageSize(b.width, b.height, letter)
                    out.add(PdfWriter.Page(Images.jpeg(b, 82), b.width, b.height, w, h))
                    b.recycle()
                    withContext(Dispatchers.Main) { bar.progress = i + 1 }
                }
                if (out.isEmpty()) return@withContext null
                val u = Files.newPdf(this@ReviewActivity, name) ?: return@withContext null
                try {
                    contentResolver.openOutputStream(u)?.use { PdfWriter(it.buffered()).writeAll(out, name.removeSuffix(".pdf")) }
                    u
                } catch (e: Exception) {
                    contentResolver.delete(u, null, null); null
                }
            }
            wait.dismiss()
            if (uri == null) {
                Toast.makeText(this@ReviewActivity, tr("The PDF could not be saved."), Toast.LENGTH_LONG).show()
                return@launch
            }
            Files.remember(this@ReviewActivity, uri, name)
            Session.clear(this@ReviewActivity)
            startActivity(Intent(this@ReviewActivity, ViewerActivity::class.java).setData(uri))
            finish()
        }
    }
}

/** the photo with the page outline; drag the four round handles onto the page corners */
class CornerView(ctx: Context) : View(ctx) {
    private var bmp: Bitmap? = null
    private var page: ScanPage? = null
    private val box = RectF()
    private var drag = -1
    private val line = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Dg.ROSE; strokeWidth = ctx.dpf(2.5f); style = Paint.Style.STROKE }
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0x33FF6F8E }
    private val dot = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.WHITE }
    private val ring = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Dg.AMBER; strokeWidth = ctx.dpf(3f); style = Paint.Style.STROKE }
    private val img = Paint(Paint.FILTER_BITMAP_FLAG)
    private val r = ctx.dpf(13f)

    fun setPage(b: Bitmap, p: ScanPage) {
        bmp?.recycle()
        bmp = b
        page = p
        invalidate()
    }

    override fun onDraw(c: Canvas) {
        val b = bmp ?: return
        val p = page ?: return
        val pad = r * 1.6f
        val k = minOf((width - 2 * pad) / b.width, (height - 2 * pad) / b.height)
        val w = b.width * k
        val h = b.height * k
        box.set((width - w) / 2, (height - h) / 2, (width + w) / 2, (height + h) / 2)
        c.drawBitmap(b, null, box, img)
        val path = Path()
        for (i in 0 until 4) {
            val x = box.left + p.corners[2 * i] * w
            val y = box.top + p.corners[2 * i + 1] * h
            if (i == 0) path.moveTo(x, y) else path.lineTo(x, y)
        }
        path.close()
        c.drawPath(path, fill)
        c.drawPath(path, line)
        for (i in 0 until 4) {
            val x = box.left + p.corners[2 * i] * w
            val y = box.top + p.corners[2 * i + 1] * h
            c.drawCircle(x, y, r, dot)
            c.drawCircle(x, y, r, ring)
        }
    }

    @SuppressLint("ClickableViewAccessibility")
    override fun onTouchEvent(e: MotionEvent): Boolean {
        val p = page ?: return false
        if (box.width() <= 0) return false
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                var best = -1
                var bestD = r * 3.5f
                for (i in 0 until 4) {
                    val x = box.left + p.corners[2 * i] * box.width()
                    val y = box.top + p.corners[2 * i + 1] * box.height()
                    val d = hypot(e.x - x, e.y - y)
                    if (d < bestD) { bestD = d; best = i }
                }
                drag = best
                if (drag >= 0) parent?.requestDisallowInterceptTouchEvent(true)
                return drag >= 0
            }
            MotionEvent.ACTION_MOVE -> if (drag >= 0) {
                p.corners[2 * drag] = ((e.x - box.left) / box.width()).coerceIn(0f, 1f)
                p.corners[2 * drag + 1] = ((e.y - box.top) / box.height()).coerceIn(0f, 1f)
                invalidate()
                return true
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> { drag = -1; return true }
        }
        return false
    }
}
