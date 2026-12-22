package dev.digonto.pdf

import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Bundle
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.widget.ArrayAdapter
import android.widget.CheckBox
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.SeekBar
import android.widget.Spinner
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

/** every PDF tool for the open PDF (the same tools as the desktop app, grouped the same way) */
class ToolsActivity : AppCompatActivity() {

    private lateinit var tools: PdfTools
    private lateinit var name: String

    private val pickMore = registerForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
        if (uris.isNotEmpty()) mergeWith(uris)
    }

    private class T(val key: String, val title: String, val group: String, val about: String)

    private val list = listOf(
        T("split", "Split", "Organise", "Every page on its own, every N pages, or by ranges - with your own file name"),
        T("merge", "Merge", "Organise", "Put other PDFs after this one"),
        T("organise", "Organise pages", "Organise", "Move, turn and delete pages"),
        T("rotate", "Rotate", "Organise", "Turn pages"),
        T("remove", "Remove pages", "Organise", "Delete the pages you don't need"),
        T("extract", "Extract pages", "Organise", "Save some pages as a new PDF"),
        T("numbers", "Page numbers", "Organise", "Number every page"),
        T("clean", "Clean up scans", "Scans", "Paper white, text dark - colours kept"),
        T("blank", "Remove blank pages", "Scans", "Also empty backs of scans"),
        T("compress", "Compress", "Scans", "Make the file smaller"),
        T("images", "PDF to images", "Convert", "Every page as a picture"),
        T("text", "PDF to text", "Convert", "All text as a .txt file"),
        T("sign", "Sign", "Edit & sign", "Draw your signature and put it on a page"),
        T("watermark", "Watermark", "Edit & sign", "Text across the pages"),
        T("lock", "Add password", "Security", "Nobody can open it without the password"),
        T("unlock", "Remove password", "Security", "Save it without the password"),
        T("pictures", "Extract images", "More", "Save every picture inside the PDF"),
        T("info", "Document info", "More", "Pages, size, title, author")
    )

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val uri = intent.data ?: run { finish(); return }
        name = Files.nameOf(this, uri).removeSuffix(".pdf").removeSuffix(".PDF")
        val src = try { PdfTools.copyIn(this, uri, "source.pdf") } catch (e: Exception) {
            Toast.makeText(this, "The PDF could not be read.", Toast.LENGTH_LONG).show(); finish(); return
        }
        tools = PdfTools(this, src, name)

        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setBackgroundColor(Dg.PAPER) }
        root.addView(header("PDF tools", name) { finish() })
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(14), dp(6), dp(14), dp(24)) }
        var group = ""
        for (t in list) {
            if (t.group != group) {
                group = t.group
                col.addView(TextView(this).apply {
                    text = group
                    textSize = 13f
                    setTypeface(typeface, Typeface.BOLD)
                    setTextColor(Dg.WINE)
                    setPadding(dp(4), dp(18), 0, dp(6))
                })
            }
            col.addView(card(t), LinearLayout.LayoutParams(MATCH, WRAP).apply { bottomMargin = dp(8) })
        }
        root.addView(ScrollView(this).apply { addView(col) }, LinearLayout.LayoutParams(MATCH, 0, 1f))
        setContentView(root)
    }

    private fun card(t: T): View = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(14), dp(12), dp(14), dp(12))
        background = GradientDrawable().apply { cornerRadius = dpf(12f); setColor(Color.WHITE); setStroke(dp(1), 0xFFE5DDEF.toInt()) }
        addView(TextView(this@ToolsActivity).apply { text = t.title; textSize = 16f; setTextColor(Dg.INK); setTypeface(typeface, Typeface.BOLD) })
        addView(TextView(this@ToolsActivity).apply { text = t.about; textSize = 13f; setTextColor(Dg.SOFT) })
        setOnClickListener { start(t.key) }
    }

    // ---------------------------------------------------------------- the options of each tool
    private inner class Form {
        val box = LinearLayout(this@ToolsActivity).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(22), dp(6), dp(22), 0) }
        fun label(s: String) = box.addView(TextView(this@ToolsActivity).apply { text = s; textSize = 13f; setTextColor(Dg.SOFT); setPadding(0, dp(10), 0, 0) })
        fun text(l: String, v: String, hint: String = "", number: Boolean = false, secret: Boolean = false): EditText {
            label(l)
            val e = EditText(this@ToolsActivity).apply {
                setText(v); this.hint = hint; isSingleLine = true
                inputType = when {
                    secret -> InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
                    number -> InputType.TYPE_CLASS_NUMBER
                    else -> InputType.TYPE_CLASS_TEXT
                }
            }
            box.addView(e); return e
        }
        fun choice(l: String, items: List<String>, sel: Int = 0): Spinner {
            label(l)
            val s = Spinner(this@ToolsActivity)
            s.adapter = ArrayAdapter(this@ToolsActivity, android.R.layout.simple_spinner_dropdown_item, items)
            s.setSelection(sel)
            box.addView(s); return s
        }
        fun check(l: String, v: Boolean) = CheckBox(this@ToolsActivity).apply { text = l; isChecked = v; box.addView(this) }
        fun slider(l: String, v: Int): SeekBar {
            label(l)
            val s = SeekBar(this@ToolsActivity).apply { max = 100; progress = v }
            box.addView(s); return s
        }
        fun show(title: String, ok: String, run: () -> Unit) {
            AlertDialog.Builder(this@ToolsActivity).setTitle(title).setView(ScrollView(this@ToolsActivity).apply { addView(box) })
                .setPositiveButton(ok) { _, _ -> run() }.setNegativeButton("Cancel", null).show()
        }
    }

    private val pagesHint = "e.g. 1-3, 5, 8-   (empty = all pages)"

    private fun start(key: String) {
        val f = Form()
        when (key) {
            "split" -> {
                val how = f.choice("How", listOf("Every page on its own", "Every N pages", "By ranges"))
                val every = f.text("N (pages per file)", "2", number = true)
                val ranges = f.text("Parts (when 'by ranges')", "", "1-3; 4-9; 10-")
                val nm = f.text("File name", name, "the files are called  <name> 01 - page 1.pdf …")
                f.show("Split", "Split") {
                    runTool { p -> tools.split(how.selectedItemPosition, every.text.toString().toIntOrNull() ?: 1, ranges.text.toString(), nm.text.toString(), p) }
                }
            }
            "merge" -> {
                Toast.makeText(this, "Choose the PDFs to put after this one", Toast.LENGTH_SHORT).show()
                pickMore.launch(arrayOf("application/pdf"))
            }
            "organise" -> startActivity(Intent(this, OrganiseActivity::class.java).setData(intent.data).putExtra("password", tools.password))
            "sign" -> startActivity(Intent(this, SignActivity::class.java).setData(intent.data).putExtra("password", tools.password))
            "rotate" -> {
                val a = f.choice("Turn", listOf("Right (90°)", "Left (90°)", "Upside down (180°)"))
                val w = f.text("Pages", "", pagesHint)
                f.show("Rotate", "Rotate") { runTool { tools.rotate(intArrayOf(90, 270, 180)[a.selectedItemPosition], w.text.toString()) } }
            }
            "remove" -> { val w = f.text("Pages to remove", "", "e.g. 2, 5-7"); f.show("Remove pages", "Remove") { runTool { tools.remove(w.text.toString()) } } }
            "extract" -> { val w = f.text("Pages to keep in the new PDF", "", "e.g. 1-3, 6"); f.show("Extract pages", "Extract") { runTool { tools.extract(w.text.toString()) } } }
            "numbers" -> {
                val where = f.choice("Where", listOf("Bottom centre", "Bottom right", "Bottom left", "Top centre", "Top right"))
                val look = f.choice("Look", listOf("1", "Page 1", "1 / N", "Page 1 of N"), 2)
                val first = f.text("First number", "1", number = true)
                val size = f.text("Size", "10", number = true)
                f.show("Page numbers", "Add numbers") {
                    runTool { tools.pageNumbers(where.selectedItemPosition, look.selectedItemPosition, first.text.toString().toIntOrNull() ?: 1, (size.text.toString().toFloatOrNull() ?: 10f).coerceIn(6f, 30f)) }
                }
            }
            "clean" -> {
                val m = f.choice("Clean-up", listOf("Clean · colours kept", "Black & white"))
                f.label("For scanned pages: each page becomes a picture.")
                f.show("Clean up scans", "Clean up") { runTool { p -> tools.cleanScans(if (m.selectedItemPosition == 0) Processing.MODE_CLEAN else Processing.MODE_GRAY, p) } }
            }
            "blank" -> {
                val s = f.choice("Which pages count as blank", listOf("Only empty pages", "Normal", "Also nearly empty pages"), 1)
                f.show("Remove blank pages", "Remove blank pages") { runTool { p -> tools.removeBlank(s.selectedItemPosition, p) } }
            }
            "compress" -> {
                val s = f.choice("Size", listOf("Smallest - screen, WhatsApp, email", "Small - good quality (recommended)", "Larger - for printing"), 1)
                f.show("Compress", "Compress") { runTool { p -> tools.compress(s.selectedItemPosition, p) } }
            }
            "images" -> {
                val fmt = f.choice("Format", listOf("PNG", "JPG"))
                val dpi = f.text("Quality (dpi)", "150", number = true)
                val w = f.text("Pages", "", pagesHint)
                f.show("PDF to images", "Save pictures") {
                    runTool { p -> tools.toImages(fmt.selectedItemPosition == 0, (dpi.text.toString().toIntOrNull() ?: 150).coerceIn(50, 600), w.text.toString(), p) }
                }
            }
            "text" -> runTool { tools.toText() }
            "watermark" -> {
                val t = f.text("Text", "DRAFT")
                val o = f.slider("See-through", 30)
                val d = f.check("Diagonal", true)
                val w = f.text("Pages", "", pagesHint)
                f.show("Watermark", "Add watermark") { runTool { tools.watermark(t.text.toString(), (o.progress.coerceIn(5, 90)) / 100f, d.isChecked, w.text.toString()) } }
            }
            "lock" -> {
                val a = f.text("Password", "", secret = true)
                val b = f.text("Again", "", secret = true)
                f.show("Add password", "Set password") {
                    if (a.text.toString() != b.text.toString()) toast("The two passwords are not the same.")
                    else runTool { tools.lock(a.text.toString()) }
                }
            }
            "unlock" -> runTool { tools.unlock() }
            "pictures" -> {
                val m = f.text("Skip pictures smaller than (pixels)", "64", number = true)
                f.show("Extract images", "Save pictures") { runTool { p -> tools.extractImages(m.text.toString().toIntOrNull() ?: 64, p) } }
            }
            "info" -> lifecycleScope.launch {
                try {
                    val s = withContext(Dispatchers.IO) { tools.info() }
                    AlertDialog.Builder(this@ToolsActivity).setTitle(name).setMessage(s).setPositiveButton("OK", null).show()
                } catch (e: NeedPassword) { askPassword { start("info") } } catch (e: Exception) { toast(e.message ?: "Could not read it.") }
            }
        }
    }

    private fun mergeWith(uris: List<Uri>) {
        runTool { p ->
            val files = uris.mapIndexed { i, u -> PdfTools.copyIn(this, u, "merge-$i.pdf") }
            p(1, 2)
            tools.merge(files, "$name (merged)").also { files.forEach(File::delete) }
        }
    }

    // ---------------------------------------------------------------- running a tool
    private fun runTool(job: (progress: (Int, Int) -> Unit) -> ToolResult) {
        val bar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply { isIndeterminate = true }
        val wait = AlertDialog.Builder(this).setTitle("Working …")
            .setView(FrameLayout(this).apply { setPadding(dp(22), dp(10), dp(22), 0); addView(bar) })
            .setCancelable(false).show()
        lifecycleScope.launch {
            try {
                val r = withContext(Dispatchers.IO) {
                    job { done, all -> runOnUiThread { bar.isIndeterminate = false; bar.max = all; bar.progress = done } }
                }
                wait.dismiss()
                done(r)
            } catch (e: NeedPassword) {
                wait.dismiss()
                askPassword { runTool(job) }
            } catch (e: ToolProblem) {
                wait.dismiss(); toast(e.message ?: "It did not work.")
            } catch (e: Exception) {
                wait.dismiss(); toast("It did not work: ${e.message}")
            } catch (e: OutOfMemoryError) {
                wait.dismiss(); toast("This PDF is too big for the phone's memory.")
            }
        }
    }

    private fun done(r: ToolResult) {
        if (r.uris.size == 1 && r.folder == null) {
            val u = r.uris[0]
            if (Files.nameOf(this, u).lowercase().endsWith(".pdf")) {
                toast(r.message)
                startActivity(Intent(this, ViewerActivity::class.java).setData(u))
                return
            }
        }
        val b = AlertDialog.Builder(this).setTitle("Done").setMessage(r.message + (r.folder?.let { "\n\nSaved in $it." } ?: ""))
            .setPositiveButton("OK", null)
        if (r.uris.isNotEmpty()) b.setNeutralButton("Share") { _, _ -> share(r.uris) }
        b.show()
    }

    private fun share(uris: List<Uri>) {
        val send = if (uris.size == 1) Intent(Intent.ACTION_SEND).putExtra(Intent.EXTRA_STREAM, uris[0])
                   else Intent(Intent.ACTION_SEND_MULTIPLE).putParcelableArrayListExtra(Intent.EXTRA_STREAM, ArrayList(uris))
        send.type = "*/*"
        send.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        startActivity(Intent.createChooser(send, "Share"))
    }

    private fun askPassword(again: () -> Unit) {
        val e = EditText(this).apply { inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD; hint = "Password" }
        val box = FrameLayout(this).apply { setPadding(dp(22), dp(6), dp(22), 0); addView(e) }
        AlertDialog.Builder(this)
            .setTitle(if (tools.password == null) "This PDF has a password" else "Wrong password - try again")
            .setView(box)
            .setPositiveButton("Open") { _, _ -> tools.password = e.text.toString(); again() }
            .setNegativeButton("Cancel", null).show()
    }

    private fun toast(s: String) = Toast.makeText(this, s, Toast.LENGTH_LONG).show()

    @Suppress("unused")
    private fun spacer() = View(this).apply { layoutParams = LinearLayout.LayoutParams(1, dp(8)); foregroundGravity = Gravity.CENTER }
}
