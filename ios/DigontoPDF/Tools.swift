import SwiftUI
import PDFKit

// PDF tools like the Android app: merge, split, organise pages (order, turn, delete), sign and compress.
// Every tool writes a new PDF next to the others (the original stays).

struct ToolsView: View {
    @EnvironmentObject var library: Library
    @State private var tool: Tool?
    enum Tool: String, Identifiable { case merge, split, organise, sign, compress; var id: String { rawValue } }

    var body: some View {
        List {
            row("Merge", "Put several PDFs together into one", "square.stack.3d.down.right", .merge)
            row("Split", "Take some pages out, or every page on its own", "scissors", .split)
            row("Organise pages", "Change the order, turn or delete pages", "square.grid.3x3", .organise)
            row("Sign", "Draw your signature and put it on a page", "signature", .sign)
            row("Compress", "Make a big PDF smaller (for e-mail)", "arrow.down.right.and.arrow.up.left", .compress)
        }
        .navigationTitle("PDF tools")
        .sheet(item: $tool) { t in
            NavigationStack {
                switch t {
                case .merge: MergeView()
                case .split: PickOne(title: "Split") { SplitView(url: $0) }
                case .organise: PickOne(title: "Organise pages") { OrganiseView(url: $0) }
                case .sign: PickOne(title: "Sign") { SignView(url: $0) }
                case .compress: PickOne(title: "Compress") { CompressView(url: $0) }
                }
            }.environmentObject(library)
        }
    }

    private func row(_ t: String, _ s: String, _ icon: String, _ k: Tool) -> some View {
        Button { tool = k } label: {
            HStack(spacing: 14) {
                Image(systemName: icon).font(.title3).foregroundStyle(Dg.wine).frame(width: 30)
                VStack(alignment: .leading, spacing: 2) { Text(t).font(.headline).foregroundStyle(Dg.ink); Text(s).font(.caption).foregroundStyle(Dg.soft) }
            }.padding(.vertical, 4)
        }
    }
}

enum PDFOps {
    static func save(_ doc: PDFDocument, name: String) -> URL? {
        let u = Library.unique(name)
        return doc.write(to: u) ? u : nil
    }
    static func name(_ u: URL) -> String { u.deletingPathExtension().lastPathComponent }

    /// "1-3, 5, 8-" → page indexes (0 based)
    static func ranges(_ text: String, count: Int) -> [Int] {
        var out: [Int] = []
        for part in text.split(separator: ",") {
            let p = part.trimmingCharacters(in: .whitespaces)
            if p.contains("-") {
                let ab = p.split(separator: "-", omittingEmptySubsequences: false).map { String($0).trimmingCharacters(in: .whitespaces) }
                let a = Int(ab[0]) ?? 1, b = ab.count > 1 ? (Int(ab[1]) ?? count) : count
                if a <= b { for i in max(1, a)...min(count, b) { out.append(i - 1) } }
            } else if let n = Int(p), n >= 1, n <= count { out.append(n - 1) }
        }
        return out
    }
}

/// pick one PDF of the library, then show the tool for it
struct PickOne<Content: View>: View {
    @EnvironmentObject var library: Library
    @Environment(\.dismiss) private var dismiss
    let title: String
    @ViewBuilder let content: (URL) -> Content
    var body: some View {
        List(library.files, id: \.self) { u in
            NavigationLink(PDFOps.name(u)) { content(u) }
        }
        .overlay { if library.files.isEmpty { Text("No PDFs yet. Scan or open one first.").foregroundStyle(Dg.soft) } }
        .navigationTitle(title)
        .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Close") { dismiss() } } }
    }
}

struct MergeView: View {
    @EnvironmentObject var library: Library
    @Environment(\.dismiss) private var dismiss
    @State private var picked: [URL] = []
    @State private var message: String?

    var body: some View {
        List {
            Section("Tap PDFs in the order you want them") {
                ForEach(library.files, id: \.self) { u in
                    Button {
                        if let i = picked.firstIndex(of: u) { picked.remove(at: i) } else { picked.append(u) }
                    } label: {
                        HStack {
                            Text(PDFOps.name(u)).foregroundStyle(Dg.ink)
                            Spacer()
                            if let i = picked.firstIndex(of: u) { Text("\(i + 1)").bold().foregroundStyle(.white).frame(width: 26, height: 26).background(Circle().fill(Dg.wine)) }
                        }
                    }
                }
            }
        }
        .navigationTitle("Merge")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Close") { dismiss() } }
            ToolbarItem(placement: .confirmationAction) {
                Button("Merge \(picked.count)") {
                    let out = PDFDocument()
                    for u in picked { if let d = PDFDocument(url: u) { for i in 0..<d.pageCount { if let p = d.page(at: i) { out.insert(p, at: out.pageCount) } } } }
                    if let u = PDFOps.save(out, name: "Merged " + Library.stampName().replacingOccurrences(of: "Scan ", with: "")) { library.reload(); message = "Saved as \(PDFOps.name(u))" }
                }.disabled(picked.count < 2)
            }
        }
        .alert(message ?? "", isPresented: Binding(get: { message != nil }, set: { if !$0 { message = nil; dismiss() } })) { Button("OK") {} }
    }
}

struct SplitView: View {
    let url: URL
    @EnvironmentObject var library: Library
    @State private var pages = ""
    @State private var message: String?
    private var count: Int { PDFDocument(url: url)?.pageCount ?? 0 }

    var body: some View {
        Form {
            Section("Pages to take out (of \(count))") {
                TextField("for example 1-3, 5", text: $pages).keyboardType(.numbersAndPunctuation)
                Button("Save these pages as a new PDF") {
                    guard let d = PDFDocument(url: url) else { return }
                    let idx = PDFOps.ranges(pages, count: d.pageCount)
                    guard !idx.isEmpty else { message = "Type the pages, for example 1-3, 5"; return }
                    let out = PDFDocument()
                    for i in idx { if let p = d.page(at: i)?.copy() as? PDFPage { out.insert(p, at: out.pageCount) } }
                    if PDFOps.save(out, name: PDFOps.name(url) + " (pages \(pages))") != nil { library.reload(); message = "Saved." }
                }
            }
            Section {
                Button("Every page as its own PDF") {
                    guard let d = PDFDocument(url: url) else { return }
                    for i in 0..<d.pageCount {
                        let out = PDFDocument(); if let p = d.page(at: i)?.copy() as? PDFPage { out.insert(p, at: 0) }
                        _ = PDFOps.save(out, name: PDFOps.name(url) + " - page \(i + 1)")
                    }
                    library.reload(); message = "Saved \(d.pageCount) PDFs."
                }
            }
        }
        .navigationTitle(PDFOps.name(url))
        .alert(message ?? "", isPresented: Binding(get: { message != nil }, set: { if !$0 { message = nil } })) { Button("OK") {} }
    }
}

struct PageThumb: Identifiable { let id = UUID(); let page: PDFPage }

struct OrganiseView: View {
    let url: URL
    @EnvironmentObject var library: Library
    @State private var items: [PageThumb] = []
    @State private var message: String?

    var body: some View {
        List {
            ForEach(items) { t in
                HStack(spacing: 14) {
                    Image(uiImage: t.page.thumbnail(of: CGSize(width: 120, height: 160), for: .mediaBox)).resizable().scaledToFit().frame(width: 60, height: 80)
                        .overlay(RoundedRectangle(cornerRadius: 2).stroke(Dg.soft.opacity(0.4)))
                    Text("Page \((items.firstIndex { $0.id == t.id } ?? 0) + 1)").foregroundStyle(Dg.ink)
                    Spacer()
                    Button { t.page.rotation = (t.page.rotation + 90) % 360; items = items } label: { Image(systemName: "rotate.right") }.buttonStyle(.borderless)
                }
            }
            .onMove { items.move(fromOffsets: $0, toOffset: $1) }
            .onDelete { items.remove(atOffsets: $0) }
        }
        .environment(\.editMode, .constant(.active))
        .navigationTitle("Drag to reorder")
        .toolbar {
            ToolbarItem(placement: .confirmationAction) {
                Button("Save") {
                    let out = PDFDocument()
                    for t in items { out.insert(t.page, at: out.pageCount) }
                    if PDFOps.save(out, name: PDFOps.name(url) + " (organised)") != nil { library.reload(); message = "Saved as a new PDF." }
                }.disabled(items.isEmpty)
            }
        }
        .onAppear {
            guard items.isEmpty, let d = PDFDocument(url: url) else { return }
            items = (0..<d.pageCount).compactMap { d.page(at: $0)?.copy() as? PDFPage }.map { PageThumb(page: $0) }
        }
        .alert(message ?? "", isPresented: Binding(get: { message != nil }, set: { if !$0 { message = nil } })) { Button("OK") {} }
    }
}

struct SignView: View {
    let url: URL
    @EnvironmentObject var library: Library
    @State private var lines: [[CGPoint]] = []
    @State private var pageNo = 1
    @State private var place = 2           // 0 top left … 3 bottom right
    @State private var message: String?
    private var count: Int { PDFDocument(url: url)?.pageCount ?? 1 }

    var body: some View {
        Form {
            Section("Draw your signature") {
                ZStack {
                    RoundedRectangle(cornerRadius: 10).fill(Dg.card).overlay(RoundedRectangle(cornerRadius: 10).stroke(Dg.soft.opacity(0.5)))
                    Path { p in for l in lines { if let f = l.first { p.move(to: f); for q in l.dropFirst() { p.addLine(to: q) } } } }
                        .stroke(Color(red: 0.08, green: 0.12, blue: 0.45), style: StrokeStyle(lineWidth: 3, lineCap: .round, lineJoin: .round))
                    if lines.isEmpty { Text("Sign here with your finger").foregroundStyle(Dg.soft) }
                }
                .frame(height: 160)
                .gesture(DragGesture(minimumDistance: 0).onChanged { v in
                    if v.translation == .zero || lines.isEmpty { lines.append([v.location]) } else { lines[lines.count - 1].append(v.location) }
                })
                Button("Clear", role: .destructive) { lines = [] }
            }
            Section("Where") {
                Stepper("Page \(pageNo) of \(count)", value: $pageNo, in: 1...max(1, count))
                Picker("Corner", selection: $place) { Text("Bottom left").tag(2); Text("Bottom right").tag(3); Text("Top left").tag(0); Text("Top right").tag(1) }
            }
            Section { Button("Save signed PDF") { sign() }.disabled(lines.isEmpty) }
        }
        .navigationTitle("Sign")
        .alert(message ?? "", isPresented: Binding(get: { message != nil }, set: { if !$0 { message = nil } })) { Button("OK") {} }
    }

    private func sign() {
        guard let d = PDFDocument(url: url), let page = d.page(at: pageNo - 1) else { return }
        let pts = lines.flatMap { $0 }
        guard let minX = pts.map(\.x).min(), let maxX = pts.map(\.x).max(), let minY = pts.map(\.y).min(), let maxY = pts.map(\.y).max() else { return }
        let box = page.bounds(for: .mediaBox)
        let w = min(box.width * 0.35, 200.0), s = w / max(1, maxX - minX), h = (maxY - minY) * s
        let x = place % 2 == 0 ? box.minX + 40 : box.maxX - 40 - w
        let y = place < 2 ? box.maxY - 40 - h : box.minY + 40
        let path = UIBezierPath()
        for l in lines {
            guard let f = l.first else { continue }
            func map(_ p: CGPoint) -> CGPoint { CGPoint(x: x + (p.x - minX) * s, y: y + h - (p.y - minY) * s) }   // PDF y goes up
            path.move(to: map(f)); for q in l.dropFirst() { path.addLine(to: map(q)) }
        }
        let a = PDFAnnotation(bounds: box, forType: .ink, withProperties: nil)
        path.apply(CGAffineTransform(translationX: -box.minX, y: -box.minY))
        a.add(path)
        a.color = UIColor(red: 0.08, green: 0.12, blue: 0.45, alpha: 1)
        let b = PDFBorder(); b.lineWidth = 2; a.border = b
        page.addAnnotation(a)
        if PDFOps.save(d, name: PDFOps.name(url) + " (signed)") != nil { library.reload(); message = "Saved as a new signed PDF." }
    }
}

struct CompressView: View {
    let url: URL
    @EnvironmentObject var library: Library
    @State private var quality = 1
    @State private var working = false
    @State private var message: String?
    private var size: String { ByteCountFormatter.string(fromByteCount: Int64((try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0), countStyle: .file) }

    var body: some View {
        Form {
            Section("Now: \(size)") {
                Picker("Quality", selection: $quality) { Text("Small (e-mail)").tag(0); Text("Medium").tag(1); Text("Good").tag(2) }.pickerStyle(.segmented)
                Text("Pages are saved again as pictures, so text can no longer be selected in the new PDF.").font(.caption).foregroundStyle(Dg.soft)
            }
            Section { Button(working ? "Working…" : "Make a smaller copy") { compress() }.disabled(working) }
        }
        .navigationTitle("Compress")
        .alert(message ?? "", isPresented: Binding(get: { message != nil }, set: { if !$0 { message = nil } })) { Button("OK") {} }
    }

    private func compress() {
        working = true
        let q = quality, src = url
        Task.detached {
            guard let d = PDFDocument(url: src) else { return }
            let dpi: CGFloat = [96, 130, 170][q], jq: CGFloat = [0.5, 0.65, 0.8][q]
            let out = PDFDocument()
            for i in 0..<d.pageCount {
                guard let p = d.page(at: i) else { continue }
                let b = p.bounds(for: .mediaBox)
                let size = CGSize(width: b.width * dpi / 72, height: b.height * dpi / 72)
                let img = p.thumbnail(of: size, for: .mediaBox)
                guard let jpg = img.jpegData(compressionQuality: jq), let small = UIImage(data: jpg), let np = PDFPage(image: small) else { continue }
                np.setBounds(CGRect(origin: .zero, size: small.size), for: .mediaBox)
                out.insert(np, at: out.pageCount)
            }
            let u = PDFOps.save(out, name: PDFOps.name(src) + " (small)")
            let newSize = u.flatMap { try? $0.resourceValues(forKeys: [.fileSizeKey]).fileSize } ?? 0
            await MainActor.run {
                working = false; library.reload()
                message = u == nil ? "Could not save." : "Saved: " + ByteCountFormatter.string(fromByteCount: Int64(newSize), countStyle: .file)
            }
        }
    }
}
