package dev.digonto.pdf

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.view.Gravity
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.camera.core.AspectRatio
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.core.ImageCapture
import androidx.camera.core.ImageCaptureException
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.concurrent.Executors
import kotlin.math.abs

/** the camera: take as many pages as you like, then Done */
class ScanActivity : AppCompatActivity() {

    private lateinit var preview: PreviewView
    private lateinit var count: TextView
    private lateinit var thumb: ImageView
    private lateinit var flashBtn: TextView
    private var capture: ImageCapture? = null
    private var busy = false
    private var flash = false
    private lateinit var outline: OutlineView
    private lateinit var autoBtn: TextView
    private lateinit var hint: TextView
    private var auto = true
    private val analysisThread = Executors.newSingleThreadExecutor()
    private var steadySince = 0L
    private var lastLive: FloatArray? = null
    private var needMove = false          // after an automatic picture: wait for the next page
    private var lastShot = 0L

    private val askCamera = registerForActivityResult(ActivityResultContracts.RequestPermission()) { ok ->
        if (ok) startCamera() else {
            Toast.makeText(this, tr("Digonto PDF needs the camera to scan pages."), Toast.LENGTH_LONG).show()
            finish()
        }
    }

    private val pickPictures = registerForActivityResult(ActivityResultContracts.GetMultipleContents()) { uris ->
        for (u in uris) Session.addFromUri(this, u)
        refresh()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val root = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }
        preview = PreviewView(this).apply { scaleType = PreviewView.ScaleType.FIT_CENTER }
        root.addView(preview, FrameLayout.LayoutParams(MATCH, MATCH))
        outline = OutlineView(this)
        root.addView(outline, FrameLayout.LayoutParams(MATCH, MATCH))
        hint = TextView(this).apply {
            textSize = 14f
            setTextColor(Color.WHITE)
            setPadding(dp(14), dp(7), dp(14), dp(7))
            background = GradientDrawable().apply { cornerRadius = dpf(16f); setColor(0x88000000.toInt()) }
            text = tr("Hold the phone over the page")
        }
        root.addView(hint, FrameLayout.LayoutParams(WRAP, WRAP, Gravity.CENTER_HORIZONTAL or Gravity.TOP).apply { topMargin = dp(76) })

        val top = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        top.addView(glassButton(tr("✕ Close")) { finish() })
        top.addView(android.view.View(this), LinearLayout.LayoutParams(0, 1, 1f))
        autoBtn = glassButton(tr("Auto: on")) { toggleAuto() }
        top.addView(autoBtn)
        top.addView(android.view.View(this).lp(dp(8), 1))
        flashBtn = glassButton(tr("Light: off")) { toggleFlash() }
        top.addView(flashBtn)
        top.addView(android.view.View(this).lp(dp(8), 1))
        top.addView(glassButton(tr("Pictures…")) { pickPictures.launch("image/*") })
        root.addView(top, FrameLayout.LayoutParams(MATCH, WRAP, Gravity.TOP))

        val bottom = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(20), dp(18), dp(20), dp(30))
            setBackgroundColor(0x88000000.toInt())
        }
        val left = FrameLayout(this)
        thumb = ImageView(this).apply {
            scaleType = ImageView.ScaleType.CENTER_CROP
            background = GradientDrawable().apply { setStroke(dp(2), Color.WHITE); cornerRadius = dpf(8f) }
            setPadding(dp(2), dp(2), dp(2), dp(2))
            setOnClickListener { done() }
        }
        left.addView(thumb, FrameLayout.LayoutParams(dp(52), dp(68), Gravity.CENTER_VERTICAL))
        count = TextView(this).apply {
            textSize = 12f
            setTextColor(Dg.DEEP)
            gravity = Gravity.CENTER
            background = GradientDrawable().apply { cornerRadius = dpf(11f); setColor(Dg.AMBER) }
            setPadding(dp(6), dp(1), dp(6), dp(1))
        }
        left.addView(count, FrameLayout.LayoutParams(WRAP, WRAP, Gravity.TOP or Gravity.END))
        bottom.addView(left, LinearLayout.LayoutParams(0, dp(76), 1f))

        val shutter = android.view.View(this).apply {
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                colors = intArrayOf(Dg.ROSE, Dg.AMBER)
                gradientType = GradientDrawable.LINEAR_GRADIENT
                setStroke(dp(5), Color.WHITE)
            }
            contentDescription = tr("Take a picture of the page")
            setOnClickListener { takePage() }
        }
        bottom.addView(shutter, LinearLayout.LayoutParams(dp(76), dp(76)))

        val doneBox = FrameLayout(this)
        doneBox.addView(glassButton(tr("Done ›")) { done() }, FrameLayout.LayoutParams(WRAP, WRAP, Gravity.CENTER_VERTICAL or Gravity.END))
        bottom.addView(doneBox, LinearLayout.LayoutParams(0, dp(76), 1f))
        root.addView(bottom, FrameLayout.LayoutParams(MATCH, WRAP, Gravity.BOTTOM))
        setContentView(root)

        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) startCamera()
        else askCamera.launch(Manifest.permission.CAMERA)
    }

    override fun onResume() {
        super.onResume()
        refresh()
    }

    private fun startCamera() {
        val future = ProcessCameraProvider.getInstance(this)
        future.addListener({
            val provider = future.get()
            @Suppress("DEPRECATION")
            val pv = Preview.Builder().setTargetAspectRatio(AspectRatio.RATIO_4_3).build()
                .also { it.setSurfaceProvider(preview.surfaceProvider) }
            @Suppress("DEPRECATION")
            val ic = ImageCapture.Builder()
                .setTargetAspectRatio(AspectRatio.RATIO_4_3)
                .setCaptureMode(ImageCapture.CAPTURE_MODE_MAXIMIZE_QUALITY)
                .setFlashMode(ImageCapture.FLASH_MODE_OFF)
                .build()
            capture = ic
            @Suppress("DEPRECATION")
            val an = ImageAnalysis.Builder()
                .setTargetAspectRatio(AspectRatio.RATIO_4_3)
                .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                .build()
            an.setAnalyzer(analysisThread) { img -> analyse(img) }
            try {
                provider.unbindAll()
                provider.bindToLifecycle(this, CameraSelector.DEFAULT_BACK_CAMERA, pv, ic, an)
            } catch (e: Exception) {
                Toast.makeText(this, "The camera could not start: ${e.message}", Toast.LENGTH_LONG).show()
            }
        }, ContextCompat.getMainExecutor(this))
    }

    override fun onDestroy() {
        super.onDestroy()
        analysisThread.shutdown()
    }

    /** about 8 times a second: find the page in the camera picture (small grey copy) and draw its outline */
    private fun analyse(img: ImageProxy) {
        try {
            val plane = img.planes[0]
            val buf = plane.buffer
            val rs = plane.rowStride
            val step = maxOf(1, img.width / 240)
            val w = img.width / step
            val h = img.height / step
            val g = IntArray(w * h)
            for (y in 0 until h) {
                val row = y * step * rs
                for (x in 0 until w) g[y * w + x] = buf.get(row + x * step).toInt() and 255
            }
            val found = Processing.findCornersGray(g, w, h)?.let { Processing.turnCorners(it, img.imageInfo.rotationDegrees) }
            runOnUiThread { onLive(found) }
        } catch (e: Exception) {
        } finally {
            img.close()
        }
    }

    private fun onLive(c: FloatArray?) {
        val now = System.currentTimeMillis()
        val prev = lastLive
        val smooth = if (c != null && prev != null) FloatArray(8) { prev[it] * 0.5f + c[it] * 0.5f } else c
        val moved = c == null || prev == null || (0 until 8).any { abs(c[it] - prev[it]) > 0.025f }
        lastLive = smooth
        outline.corners = smooth
        if (c == null) {
            steadySince = 0; needMove = false
            hint.text = tr("Hold the phone over the page")
            return
        }
        if (moved) { steadySince = now; if (needMove && now - lastShot > 1500) needMove = false }
        if (!auto) { hint.text = tr("Page found - press the button"); return }
        if (needMove) { hint.text = tr("Done - next page"); return }
        val held = now - steadySince
        hint.text = if (held < 400) "Page found - hold still" else "Hold still …"
        outline.progress = (held / 1300f).coerceIn(0f, 1f)
        if (held > 1300 && !busy && now - lastShot > 2500) {
            lastShot = now; needMove = true; outline.progress = 0f
            takePage()
        }
    }

    private fun toggleAuto() {
        auto = !auto
        autoBtn.text = if (auto) "Auto: on" else "Auto: off"
        outline.progress = 0f
    }

    private fun toggleFlash() {
        flash = !flash
        capture?.flashMode = if (flash) ImageCapture.FLASH_MODE_ON else ImageCapture.FLASH_MODE_OFF
        flashBtn.text = if (flash) "Light: on" else "Light: off"
    }

    private fun takePage() {
        val ic = capture ?: return
        if (busy) return
        busy = true
        val f = Session.newFile(this)
        preview.animate().alpha(0.3f).setDuration(80).withEndAction { preview.animate().alpha(1f).setDuration(160).start() }.start()
        ic.takePicture(ImageCapture.OutputFileOptions.Builder(f).build(), ContextCompat.getMainExecutor(this),
            object : ImageCapture.OnImageSavedCallback {
                override fun onImageSaved(output: ImageCapture.OutputFileResults) {
                    lifecycleScope.launch {
                        val live = lastLive?.copyOf()
                        withContext(Dispatchers.Default) {
                            val p = Session.add(f)
                            if (p.corners.contentEquals(Processing.defaultCorners()) && live != null) p.corners = live
                        }
                        busy = false
                        refresh()
                    }
                }

                override fun onError(e: ImageCaptureException) {
                    busy = false
                    Toast.makeText(this@ScanActivity, "The picture failed: ${e.message}", Toast.LENGTH_LONG).show()
                }
            })
    }

    private fun refresh() {
        val n = Session.pages.size
        count.text = if (n == 1) "1 page" else "$n pages"
        count.visibility = if (n > 0) android.view.View.VISIBLE else android.view.View.INVISIBLE
        thumb.visibility = count.visibility
        if (n > 0) {
            val last = Session.pages.last()
            lifecycleScope.launch {
                val b = withContext(Dispatchers.IO) { Images.load(last.file, 200) }
                if (b != null) thumb.setImageBitmap(b)
            }
        }
    }

    private fun done() {
        if (Session.pages.isEmpty()) {
            Toast.makeText(this, tr("Take a picture of a page first."), Toast.LENGTH_SHORT).show()
            return
        }
        startActivity(Intent(this, ReviewActivity::class.java))
        finish()
    }
}

/** the live page outline over the camera picture (4:3, fitted in the middle like the preview) */
class OutlineView(ctx: android.content.Context) : android.view.View(ctx) {
    var corners: FloatArray? = null
        set(v) { field = v; invalidate() }
    var progress = 0f
        set(v) { field = v; invalidate() }
    private val line = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG).apply {
        style = android.graphics.Paint.Style.STROKE; strokeWidth = ctx.dpf(3f); color = Dg.AMBER; strokeJoin = android.graphics.Paint.Join.ROUND
    }
    private val fill = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG).apply { color = 0x33FF6F8E }
    private val done = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG).apply {
        style = android.graphics.Paint.Style.STROKE; strokeWidth = ctx.dpf(5f); color = Dg.ROSE; strokeCap = android.graphics.Paint.Cap.ROUND
    }

    override fun onDraw(c: android.graphics.Canvas) {
        val k = corners ?: return
        // the camera picture is 3:4 (portrait), fitted into the view
        val ar = 3f / 4f
        var w = width.toFloat(); var h = w / ar
        if (h > height) { h = height.toFloat(); w = h * ar }
        val l = (width - w) / 2; val t = (height - h) / 2
        val path = android.graphics.Path()
        for (i in 0 until 4) {
            val x = l + k[2 * i] * w; val y = t + k[2 * i + 1] * h
            if (i == 0) path.moveTo(x, y) else path.lineTo(x, y)
        }
        path.close()
        c.drawPath(path, fill)
        c.drawPath(path, line)
        if (progress > 0f) {
            val pm = android.graphics.PathMeasure(path, true)
            val part = android.graphics.Path()
            pm.getSegment(0f, pm.length * progress, part, true)
            c.drawPath(part, done)
        }
    }
}

