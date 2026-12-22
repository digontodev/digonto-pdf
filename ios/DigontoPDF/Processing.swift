import Foundation

/// Clean-up of a straightened page, the same rules as Android (Processing.kt) and the desktop app:
/// paper white, text dark, coloured parts (logos, stamps) and photo areas stay exactly as they are.
/// Works on RGBA bytes (4 per pixel).
enum Processing {
    static let clean = 0
    static let gray = 1
    static let original = 2

    @inline(__always) static func lum(_ r: Int, _ g: Int, _ b: Int) -> Int { (r * 299 + g * 587 + b * 114) / 1000 }

    @inline(__always) static func clamp(_ v: Int) -> Int { v < 0 ? 0 : (v > 255 ? 255 : v) }

    static func curve(_ l: Int) -> Int {
        if l >= 205 { return 255 }
        if l <= 70 { return Int(Float(l) * 0.75) }
        return clamp(Int(52 + Float(l - 70) * Float(255 - 52) / Float(205 - 70)))
    }

    static func run(_ px: inout [UInt8], width w: Int, height h: Int, mode: Int) {
        if mode == original || w < 8 || h < 8 { return }
        let cells = 24
        let cw = max(1, (w + cells - 1) / cells), ch = max(1, (h + cells - 1) / cells)
        let gx = (w + cw - 1) / cw, gy = (h + ch - 1) / ch
        var pr = [Float](repeating: 255, count: gx * gy)
        var pg = pr, pb = pr
        var picture = [Bool](repeating: false, count: gx * gy)
        let step = max(1, min(cw, ch) / 12)
        var hist = [Int](repeating: 0, count: 256)
        for cy in 0..<gy {
            for cx in 0..<gx {
                for i in 0..<256 { hist[i] = 0 }
                var cnt = 0
                let x0 = cx * cw, x1 = min(w, x0 + cw), y0 = cy * ch, y1 = min(h, y0 + ch)
                var y = y0
                while y < y1 {
                    var x = x0
                    while x < x1 {
                        let o = (y * w + x) * 4
                        hist[lum(Int(px[o]), Int(px[o + 1]), Int(px[o + 2]))] += 1
                        cnt += 1
                        x += step
                    }
                    y += step
                }
                var acc = 0, lim = 255
                for v in stride(from: 255, through: 0, by: -1) { acc += hist[v]; if acc >= cnt / 10 + 1 { lim = v; break } }
                var sr = 0, sg = 0, sb = 0, k = 0, mid = 0
                y = y0
                while y < y1 {
                    var x = x0
                    while x < x1 {
                        let o = (y * w + x) * 4
                        let r = Int(px[o]), g = Int(px[o + 1]), b = Int(px[o + 2])
                        let l = lum(r, g, b)
                        if l >= lim { sr += r; sg += g; sb += b; k += 1 }
                        if l >= lim * 3 / 10 && l <= lim * 85 / 100 { mid += 1 }
                        x += step
                    }
                    y += step
                }
                let i = cy * gx + cx
                if k > 0 { pr[i] = Float(sr) / Float(k); pg[i] = Float(sg) / Float(k); pb[i] = Float(sb) / Float(k) }
                picture[i] = cnt > 0 && Float(mid) > Float(cnt) * 0.45
            }
        }
        let lums = (0..<(gx * gy)).map { pr[$0] * 0.299 + pg[$0] * 0.587 + pb[$0] * 0.114 }
        let pageL = lums.sorted()[lums.count / 2]
        var mr: Float = 0, mg: Float = 0, mb: Float = 0, mk: Float = 0
        for i in lums.indices where lums[i] >= pageL * 0.9 { mr += pr[i]; mg += pg[i]; mb += pb[i]; mk += 1 }
        if mk > 0 { mr /= mk; mg /= mk; mb /= mk } else { mr = 255; mg = 255; mb = 255 }
        for i in lums.indices where lums[i] < pageL * 0.75 || picture[i] { pr[i] = mr; pg[i] = mg; pb[i] = mb }
        smooth(&pr, gx, gy); smooth(&pg, gx, gy); smooth(&pb, gx, gy)

        for y in 0..<h {
            let fy = min(max((Float(y) + 0.5) / Float(ch) - 0.5, 0), Float(gy - 1))
            let ya = Int(fy), yb = min(gy - 1, ya + 1), ty = fy - Float(ya)
            for x in 0..<w {
                let fx = min(max((Float(x) + 0.5) / Float(cw) - 0.5, 0), Float(gx - 1))
                let xa = Int(fx), xb = min(gx - 1, xa + 1), tx = fx - Float(xa)
                let a = ya * gx + xa, b = ya * gx + xb, c = yb * gx + xa, d = yb * gx + xb
                let paperR = lerp(pr[a], pr[b], pr[c], pr[d], tx, ty)
                let paperG = lerp(pg[a], pg[b], pg[c], pg[d], tx, ty)
                let paperB = lerp(pb[a], pb[b], pb[c], pb[d], tx, ty)
                let o = (y * w + x) * 4
                let r = Int(px[o]), g = Int(px[o + 1]), bl = Int(px[o + 2])
                let inPicture = picture[min(gy - 1, y / ch) * gx + min(gx - 1, x / cw)]
                if mode == gray {
                    let l = norm(lum(r, g, bl), paperR * 0.299 + paperG * 0.587 + paperB * 0.114)
                    let v = UInt8(inPicture ? l : curve(l))
                    px[o] = v; px[o + 1] = v; px[o + 2] = v
                    continue
                }
                let sat = max(r, max(g, bl)) - min(r, min(g, bl))
                if sat >= 46 || inPicture { continue }
                let nr = norm(r, paperR), ng = norm(g, paperG), nb = norm(bl, paperB)
                let l = lum(nr, ng, nb)
                let v = curve(l)
                if v >= 255 { px[o] = 255; px[o + 1] = 255; px[o + 2] = 255; continue }
                let f: Float = l > 0 ? Float(v) / Float(l) : 0
                px[o] = UInt8(clamp(Int(Float(nr) * f)))
                px[o + 1] = UInt8(clamp(Int(Float(ng) * f)))
                px[o + 2] = UInt8(clamp(Int(Float(nb) * f)))
            }
        }
    }

    @inline(__always) private static func norm(_ v: Int, _ paper: Float) -> Int { clamp(Int(Float(v) * 255 / max(paper, 40))) }

    @inline(__always) private static func lerp(_ a: Float, _ b: Float, _ c: Float, _ d: Float, _ tx: Float, _ ty: Float) -> Float {
        let top = a + (b - a) * tx, bot = c + (d - c) * tx
        return top + (bot - top) * ty
    }

    private static func smooth(_ v: inout [Float], _ gx: Int, _ gy: Int) {
        let o = v
        for y in 0..<gy {
            for x in 0..<gx {
                var s: Float = 0, k: Float = 0
                for dy in -1...1 {
                    for dx in -1...1 {
                        let xx = x + dx, yy = y + dy
                        if xx >= 0 && xx < gx && yy >= 0 && yy < gy { s += o[yy * gx + xx]; k += 1 }
                    }
                }
                v[y * gx + x] = s / k
            }
        }
    }
}

/// A small PDF writer: one JPEG per page, kept as JPEG (small files). Sizes in points.
enum PdfWriter {
    struct Page { let jpeg: Data; let pxW: Int; let pxH: Int; let pageW: Double; let pageH: Double }

    static let a4 = (595.28, 841.89)
    static let letter = (612.0, 792.0)

    static func pageSize(_ w: Int, _ h: Int, letter useLetter: Bool) -> (Double, Double) {
        let s = useLetter ? letter : a4
        return w > h ? (s.1, s.0) : s
    }

    static func write(_ pages: [Page], title: String) -> Data {
        var out = Data()
        var offsets = [Int]()
        func put(_ s: String) { out.append(s.data(using: .isoLatin1) ?? Data(s.utf8)) }
        func obj(_ n: Int) {
            while offsets.count < n { offsets.append(0) }
            offsets[n - 1] = out.count
            put("\(n) 0 obj\n")
        }
        func f(_ v: Double) -> String { String(format: "%.2f", locale: Locale(identifier: "en_US_POSIX"), v) }
        put("%PDF-1.4\n")
        out.append(contentsOf: [0x25, 0xE2, 0xE3, 0xCF, 0xD3, 0x0A])
        let n = pages.count
        let info = 3 + 3 * n
        obj(1); put("<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
        obj(2); put("<< /Type /Pages /Count \(n) /Kids [" + (0..<n).map { "\(3 + 3 * $0) 0 R" }.joined(separator: " ") + "] >>\nendobj\n")
        for (i, p) in pages.enumerated() {
            let po = 3 + 3 * i, co = po + 1, io = po + 2
            let k = min(p.pageW / Double(p.pxW), p.pageH / Double(p.pxH))
            let dw = Double(p.pxW) * k, dh = Double(p.pxH) * k
            obj(po)
            put("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 \(f(p.pageW)) \(f(p.pageH))] /Resources << /XObject << /Im0 \(io) 0 R >> >> /Contents \(co) 0 R >>\nendobj\n")
            let cs = "q \(f(dw)) 0 0 \(f(dh)) \(f((p.pageW - dw) / 2)) \(f((p.pageH - dh) / 2)) cm /Im0 Do Q\n"
            obj(co); put("<< /Length \(cs.utf8.count) >>\nstream\n\(cs)\nendstream\nendobj\n")
            obj(io)
            put("<< /Type /XObject /Subtype /Image /Width \(p.pxW) /Height \(p.pxH) /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length \(p.jpeg.count) >>\nstream\n")
            out.append(p.jpeg)
            put("\nendstream\nendobj\n")
        }
        let safe = String(title.unicodeScalars.filter { $0.value >= 32 && $0.value < 127 })
            .replacingOccurrences(of: "\\", with: "\\\\").replacingOccurrences(of: "(", with: "\\(").replacingOccurrences(of: ")", with: "\\)")
        obj(info); put("<< /Title (\(safe)) /Producer (Digonto PDF for iOS) >>\nendobj\n")
        let xref = out.count
        put("xref\n0 \(offsets.count + 1)\n0000000000 65535 f \n")
        for o in offsets { put(String(format: "%010d 00000 n \n", o)) }
        put("trailer\n<< /Size \(offsets.count + 1) /Root 1 0 R /Info \(info) 0 R >>\nstartxref\n\(xref)\n%%EOF\n")
        return out
    }
}
