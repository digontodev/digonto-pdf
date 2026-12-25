package dev.digonto.pdf

import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.graphics.pdf.PdfRenderer
import android.os.Bundle
import android.os.ParcelFileDescriptor
import android.view.Gravity
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import androidx.recyclerview.widget.GridLayoutManager
import androidx.recyclerview.widget.ItemTouchHelper
import androidx.recyclerview.widget.RecyclerView
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

/** all pages as small pictures: hold and drag to move, tap to pick, then turn or delete; Save makes a new PDF */
class OrganiseActivity : AppCompatActivity() {

    private class Item(val page: Int, var turns: Int = 0, var picked: Boolean = false)

    private val items = ArrayList<Item>()
    private val thumbs = HashMap<Int, Bitmap>()
    private lateinit var tools: PdfTools
    private lateinit var grid: RecyclerView
    private lateinit var info: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val uri = intent.data ?: run { finish(); return }
        val name = Files.nameOf(this, uri).removeSuffix(".pdf")
        val src = try { PdfTools.copyIn(this, uri, "organise.pdf") } catch (e: Exception) { finish(); return }
        tools = PdfTools(this, src, name, intent.getStringExtra("password"))

        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setBackgroundColor(0xFFE9E3F1.toInt()) }
        val bar = header(tr("Organise pages"), name) { finish() }
        headerAction(bar, tr("Save")) { save() }
        root.addView(bar)
        info = TextView(this).apply { textSize = 13f; setTextColor(Dg.SOFT); setPadding(dp(16), dp(10), dp(16), dp(4)) }
        root.addView(info)
        grid = RecyclerView(this).apply {
            layoutManager = GridLayoutManager(this@OrganiseActivity, 3)
            setPadding(dp(8), dp(4), dp(8), dp(8))
            clipToPadding = false
        }
        root.addView(grid, LinearLayout.LayoutParams(MATCH, 0, 1f))
        val tools2 = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; setPadding(dp(10), dp(8), dp(10), dp(16)); setBackgroundColor(Dg.PAPER) }
        tools2.addView(plainButton(tr("Turn ↻")) { turnPicked() }.lp(0, WRAP, 1f, dp(3)))
        tools2.addView(plainButton(tr("Delete")) { deletePicked() }.lp(0, WRAP, 1f, dp(3)))
        tools2.addView(plainButton(tr("Reverse")) { items.reverse(); refresh() }.lp(0, WRAP, 1f, dp(3)))
        root.addView(tools2)
        setContentView(root)

        lifecycleScope.launch {
            val ok = withContext(Dispatchers.IO) { render(src) }
            if (!ok) { Toast.makeText(this@OrganiseActivity, tr("This PDF can't be shown (password?)."), Toast.LENGTH_LONG).show(); finish(); return@launch }
            grid.adapter = Adapter()
            ItemTouchHelper(object : ItemTouchHelper.SimpleCallback(
                ItemTouchHelper.UP or ItemTouchHelper.DOWN or ItemTouchHelper.LEFT or ItemTouchHelper.RIGHT, 0) {
                override fun onMove(rv: RecyclerView, a: RecyclerView.ViewHolder, b: RecyclerView.ViewHolder): Boolean {
                    val from = a.bindingAdapterPosition; val to = b.bindingAdapterPosition
                    if (from < 0 || to < 0) return false
                    items.add(to, items.removeAt(from))
                    rv.adapter?.notifyItemMoved(from, to)
                    return true
                }
                override fun onSwiped(vh: RecyclerView.ViewHolder, dir: Int) {}
                override fun clearView(rv: RecyclerView, vh: RecyclerView.ViewHolder) { super.clearView(rv, vh); refresh() }
            }).attachToRecyclerView(grid)
            refresh()
        }
    }

    private fun render(src: File): Boolean = try {
        val f = if (tools.password.isNullOrEmpty()) src else File(cacheDir, "organise-plain.pdf").also { out ->
            tools.open().use { d -> d.isAllSecurityToBeRemoved = true; d.save(out) }
        }
        ParcelFileDescriptor.open(f, ParcelFileDescriptor.MODE_READ_ONLY).use { fd ->
            PdfRenderer(fd).use { r ->
                for (i in 0 until r.pageCount) {
                    r.openPage(i).use { pg ->
                        val w = 240
                        val b = Bitmap.createBitmap(w, (w.toLong() * pg.height / pg.width).toInt().coerceAtLeast(1), Bitmap.Config.ARGB_8888)
                        b.eraseColor(Color.WHITE)
                        pg.render(b, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                        thumbs[i] = b
                    }
                    items.add(Item(i))
                }
            }
        }
        true
    } catch (e: Exception) { false }

    private fun refresh() {
        val n = items.count { it.picked }
        info.text = if (n == 0) "${items.size} pages · hold and drag to move · tap to pick" else "$n picked · Turn or Delete"
        grid.adapter?.notifyDataSetChanged()
    }

    private fun turnPicked() {
        val sel = items.filter { it.picked }.ifEmpty { items }
        sel.forEach { it.turns = (it.turns + 1) % 4 }
        refresh()
    }

    private fun deletePicked() {
        val sel = items.filter { it.picked }
        if (sel.isEmpty()) { Toast.makeText(this, tr("Tap the pages to delete first."), Toast.LENGTH_SHORT).show(); return }
        if (sel.size == items.size) { Toast.makeText(this, tr("At least one page must stay."), Toast.LENGTH_SHORT).show(); return }
        items.removeAll(sel.toSet())
        refresh()
    }

    private fun save() {
        lifecycleScope.launch {
            try {
                val r = withContext(Dispatchers.IO) { tools.organise(items.map { it.page }, items.map { it.turns }) }
                Toast.makeText(this@OrganiseActivity, r.message, Toast.LENGTH_SHORT).show()
                startActivity(Intent(this@OrganiseActivity, ViewerActivity::class.java).setData(r.uris[0]))
                finish()
            } catch (e: Exception) {
                Toast.makeText(this@OrganiseActivity, "Could not save: ${e.message}", Toast.LENGTH_LONG).show()
            }
        }
    }

    private inner class Adapter : RecyclerView.Adapter<Adapter.H>() {
        inner class H(val box: FrameLayout, val img: ImageView, val num: TextView) : RecyclerView.ViewHolder(box)

        override fun getItemCount() = items.size

        override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): H {
            val box = FrameLayout(parent.context).apply {
                layoutParams = RecyclerView.LayoutParams(MATCH, dp(170)).apply { setMargins(dp(5), dp(5), dp(5), dp(5)) }
            }
            val img = ImageView(parent.context).apply { scaleType = ImageView.ScaleType.FIT_CENTER; setPadding(dp(6), dp(6), dp(6), dp(22)) }
            box.addView(img, FrameLayout.LayoutParams(MATCH, MATCH))
            val num = TextView(parent.context).apply { textSize = 12f; setTextColor(Dg.INK); gravity = Gravity.CENTER }
            box.addView(num, FrameLayout.LayoutParams(MATCH, WRAP, Gravity.BOTTOM).apply { bottomMargin = dp(3) })
            return H(box, img, num)
        }

        override fun onBindViewHolder(h: H, pos: Int) {
            val it = items[pos]
            h.img.setImageBitmap(thumbs[it.page])
            h.img.rotation = 90f * it.turns
            h.num.text = "${pos + 1}" + if (it.page != pos) "  (was ${it.page + 1})" else ""
            h.box.background = GradientDrawable().apply {
                cornerRadius = dpf(10f)
                setColor(if (it.picked) 0xFFFBDCE5.toInt() else Color.WHITE)
                setStroke(dp(if (it.picked) 3 else 1), if (it.picked) Dg.ROSE else 0xFFE5DDEF.toInt())
            }
            h.box.setOnClickListener { _ -> it.picked = !it.picked; refresh() }
        }
    }
}
