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
import androidx.camera.core.CameraSelector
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

/** the camera: take as many pages as you like, then Done */
class ScanActivity : AppCompatActivity() {

    private lateinit var preview: PreviewView
    private lateinit var count: TextView
    private lateinit var thumb: ImageView
    private lateinit var flashBtn: TextView
    private var capture: ImageCapture? = null
    private var busy = false
    private var flash = false

    private val askCamera = registerForActivityResult(ActivityResultContracts.RequestPermission()) { ok ->
        if (ok) startCamera() else {
            Toast.makeText(this, "Digonto PDF needs the camera to scan pages.", Toast.LENGTH_LONG).show()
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

        val top = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        top.addView(glassButton("✕ Close") { finish() })
        top.addView(android.view.View(this), LinearLayout.LayoutParams(0, 1, 1f))
        flashBtn = glassButton("Light: off") { toggleFlash() }
        top.addView(flashBtn)
        top.addView(android.view.View(this).lp(dp(8), 1))
        top.addView(glassButton("Pictures…") { pickPictures.launch("image/*") })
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
            contentDescription = "Take a picture of the page"
            setOnClickListener { takePage() }
        }
        bottom.addView(shutter, LinearLayout.LayoutParams(dp(76), dp(76)))

        val doneBox = FrameLayout(this)
        doneBox.addView(glassButton("Done ›") { done() }, FrameLayout.LayoutParams(WRAP, WRAP, Gravity.CENTER_VERTICAL or Gravity.END))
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
            val pv = Preview.Builder().build().also { it.setSurfaceProvider(preview.surfaceProvider) }
            val ic = ImageCapture.Builder()
                .setCaptureMode(ImageCapture.CAPTURE_MODE_MAXIMIZE_QUALITY)
                .setFlashMode(ImageCapture.FLASH_MODE_OFF)
                .build()
            capture = ic
            try {
                provider.unbindAll()
                provider.bindToLifecycle(this, CameraSelector.DEFAULT_BACK_CAMERA, pv, ic)
            } catch (e: Exception) {
                Toast.makeText(this, "The camera could not start: ${e.message}", Toast.LENGTH_LONG).show()
            }
        }, ContextCompat.getMainExecutor(this))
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
                        withContext(Dispatchers.Default) { Session.add(f) }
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
            Toast.makeText(this, "Take a picture of a page first.", Toast.LENGTH_SHORT).show()
            return
        }
        startActivity(Intent(this, ReviewActivity::class.java))
        finish()
    }
}
