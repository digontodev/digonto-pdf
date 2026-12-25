package dev.digonto.pdf

import android.content.Intent
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.view.Gravity
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity

class MainActivity : AppCompatActivity() {

    private lateinit var recentBox: LinearLayout

    private val openPdf = registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) {
            try {
                contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
            } catch (e: SecurityException) { }
            openViewer(uri)
        }
    }

    private val pickForTools = registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) startActivity(Intent(this, ToolsActivity::class.java).setData(uri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
    }

    private val pickPictures = registerForActivityResult(ActivityResultContracts.GetMultipleContents()) { uris ->
        if (uris.isNotEmpty()) picturesToReview(uris)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setBackgroundColor(Dg.PAPER) }
        root.addView(header(tr("Digonto PDF"), "Scan, open and share PDFs - offline", null))
        val scroll = ScrollView(this)
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(18), dp(18), dp(18), dp(24))
        }
        col.addView(mainButton(tr("Scan with the camera")) { startScan() }.lp(MATCH, WRAP))
        col.addView(TextView(this).apply {
            text = tr("Pages are found and straightened by themselves. Clean-up makes the paper white and keeps ") +
                   "logos, stamps and photos in their real colours."
            textSize = 13f
            setTextColor(Dg.SOFT)
            setPadding(dp(4), dp(8), dp(4), dp(16))
        })
        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        row.addView(plainButton(tr("Pictures to PDF")) { pickPictures.launch("image/*") }.lp(0, WRAP, 1f))
        row.addView(android.view.View(this).lp(dp(10), 1))
        row.addView(plainButton(tr("Open a PDF")) { openPdf.launch(arrayOf("application/pdf")) }.lp(0, WRAP, 1f))
        col.addView(row)
        col.addView(plainButton(tr("PDF tools - split, merge, sign, compress …")) { pickForTools.launch(arrayOf("application/pdf")) }
            .lp(MATCH, WRAP).apply { (layoutParams as LinearLayout.LayoutParams).topMargin = dp(10) })
        col.addView(TextView(this).apply {
            text = tr("Recent")
            textSize = 15f
            setTextColor(Dg.INK)
            setTypeface(typeface, android.graphics.Typeface.BOLD)
            setPadding(dp(4), dp(26), 0, dp(8))
        })
        recentBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        col.addView(recentBox)
        col.addView(TextView(this).apply {
            text = tr("Saved scans are in Documents › Digonto PDF.\nDigonto PDF works without internet. ") +
                   "Version ${packageManager.getPackageInfo(packageName, 0).versionName} · digonto.dev"
            textSize = 12f
            gravity = Gravity.CENTER
            setTextColor(Dg.SOFT)
            setPadding(0, dp(28), 0, 0)
        })
        scroll.addView(col)
        root.addView(scroll, LinearLayout.LayoutParams(MATCH, 0, 1f))
        setContentView(root)
        if (savedInstanceState == null) Splash.show(this, tr("Digonto PDF"))
        handleIntent(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleIntent(intent)
    }

    override fun onResume() {
        super.onResume()
        fillRecent()
    }

    private fun handleIntent(i: Intent?) {
        if (i == null) return
        when (i.action) {
            Intent.ACTION_VIEW -> i.data?.let { openViewer(it) }
            Intent.ACTION_SEND -> {
                val u = streamOf(i) ?: return
                if ((i.type ?: "").startsWith("image/")) picturesToReview(listOf(u)) else openViewer(u)
            }
            Intent.ACTION_SEND_MULTIPLE -> {
                val list = streamsOf(i)
                if (list.isNotEmpty()) picturesToReview(list)
            }
        }
        i.action = null
    }

    @Suppress("DEPRECATION")
    private fun streamOf(i: Intent): Uri? =
        if (Build.VERSION.SDK_INT >= 33) i.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
        else i.getParcelableExtra(Intent.EXTRA_STREAM)

    @Suppress("DEPRECATION")
    private fun streamsOf(i: Intent): List<Uri> =
        (if (Build.VERSION.SDK_INT >= 33) i.getParcelableArrayListExtra(Intent.EXTRA_STREAM, Uri::class.java)
         else i.getParcelableArrayListExtra<Uri>(Intent.EXTRA_STREAM)) ?: emptyList()

    private fun startScan() {
        Session.clear(this)
        startActivity(Intent(this, ScanActivity::class.java))
    }

    private fun picturesToReview(uris: List<Uri>) {
        Session.clear(this)
        var bad = 0
        for (u in uris) if (Session.addFromUri(this, u) == null) bad++
        if (bad > 0) Toast.makeText(this, "$bad picture(s) could not be read", Toast.LENGTH_LONG).show()
        if (Session.pages.isNotEmpty()) startActivity(Intent(this, ReviewActivity::class.java))
    }

    private fun openViewer(uri: Uri) {
        startActivity(Intent(this, ViewerActivity::class.java).setData(uri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
    }

    private fun fillRecent() {
        recentBox.removeAllViews()
        val list = Files.recent(this)
        if (list.isEmpty()) {
            recentBox.addView(TextView(this).apply {
                text = tr("Your scans and opened PDFs show up here.")
                textSize = 14f
                setTextColor(Dg.SOFT)
                setPadding(dp(4), dp(4), 0, 0)
            })
            return
        }
        for ((u, name) in list) {
            val item = TextView(this).apply {
                text = "📄  $name"
                textSize = 15f
                setTextColor(Dg.INK)
                maxLines = 1
                ellipsize = android.text.TextUtils.TruncateAt.MIDDLE
                setPadding(dp(14), dp(13), dp(14), dp(13))
                background = GradientDrawable().apply {
                    cornerRadius = dpf(12f)
                    setColor(Dg.CARD)
                    setStroke(dp(1), 0xFFE5DDEF.toInt())
                }
                setOnClickListener { openViewer(Uri.parse(u)) }
                setOnLongClickListener {
                    AlertDialog.Builder(this@MainActivity)
                        .setTitle(name)
                        .setMessage(tr("Remove it from this list? The file itself stays."))
                        .setPositiveButton(tr("Remove")) { _, _ -> Files.forget(this@MainActivity, u); fillRecent() }
                        .setNegativeButton(tr("Cancel"), null)
                        .show()
                    true
                }
            }
            recentBox.addView(item, LinearLayout.LayoutParams(MATCH, WRAP).apply { bottomMargin = dp(8) })
        }
    }
}
