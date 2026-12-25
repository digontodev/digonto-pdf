import SwiftUI
import UIKit
import PhotosUI
import UniformTypeIdentifiers
import VisionKit
import PDFKit

// Digonto PDF for iPhone and iPad: scan pages with the camera (Apple's on-device scanner finds and straightens them),
// clean them up keeping colours, save as PDF in "On My iPhone > Digonto PDF", open and share PDFs. No internet.

enum Dg {
    /// cards and bars: white in light mode, dark plum in dark mode
    static let card = dyn(0xFFFFFF, 0x221A36)
    static let wineFixed = Color(red: 0x8A / 255, green: 0x21 / 255, blue: 0x50 / 255)
    /// a colour that follows the device: light-mode value, dark-mode value
    static func dyn(_ light: UInt32, _ dark: UInt32) -> Color {
        func c(_ v: UInt32) -> UIColor { UIColor(red: CGFloat((v >> 16) & 255) / 255, green: CGFloat((v >> 8) & 255) / 255, blue: CGFloat(v & 255) / 255, alpha: 1) }
        return Color(UIColor { $0.userInterfaceStyle == .dark ? c(dark) : c(light) })
    }
    static let night = Color(red: 0x1D / 255, green: 0x15 / 255, blue: 0x48 / 255)
    static let plum = Color(red: 0x4A / 255, green: 0x1F / 255, blue: 0x6E / 255)
    static let wine = dyn(0x8A2150, 0xFF8FA8)      // text/icons: wine in light, soft rose in dark
    static let ink = dyn(0x1B1040, 0xF3EEFA)
    static let soft = dyn(0x8A7FA6, 0xA99FC4)
    static let paper = dyn(0xF6F2FA, 0x2B2240)
    static let rose = Color(red: 1, green: 0x6F / 255, blue: 0x8E / 255)
    static let amber = Color(red: 1, green: 0xB0 / 255, blue: 0x5A / 255)
    static let deep = dyn(0x2A1241, 0xFFFFFF)
    static let dusk = LinearGradient(colors: [night, plum, wineFixed], startPoint: .topLeading, endPoint: .bottomTrailing)
    static let main = LinearGradient(colors: [rose, amber], startPoint: .leading, endPoint: .trailing)
}

@main
struct DigontoPDFApp: App {
    @StateObject private var library = Library()
    var body: some Scene {
        WindowGroup {
            OpeningHost(title: "Digonto PDF") {
                HomeView()
                    .environmentObject(library)
                    .tint(Dg.wine)
        
            }
        }
    }
}

struct ScanPage: Identifiable {
    let id = UUID()
    var image: UIImage
    var turns = 0
    var mode = Processing.clean
}

final class Library: ObservableObject {
    @Published var files: [URL] = []

    static var folder: URL {
        FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
    }

    init() { reload() }

    func reload() {
        let keys: [URLResourceKey] = [.contentModificationDateKey]
        let all = (try? FileManager.default.contentsOfDirectory(at: Library.folder, includingPropertiesForKeys: keys)) ?? []
        files = all.filter { $0.pathExtension.lowercased() == "pdf" }.sorted { date($0) > date($1) }
    }

    private func date(_ u: URL) -> Date {
        (try? u.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate) ?? .distantPast
    }

    static func unique(_ name: String) -> URL {
        var base = name.trimmingCharacters(in: .whitespaces)
        for c in ["/", ":", "\\"] { base = base.replacingOccurrences(of: c, with: " ") }
        if base.lowercased().hasSuffix(".pdf") { base = String(base.dropLast(4)) }
        if base.isEmpty { base = stampName() }
        var u = folder.appendingPathComponent(base + ".pdf")
        var n = 2
        while FileManager.default.fileExists(atPath: u.path) {
            u = folder.appendingPathComponent("\(base) (\(n)).pdf"); n += 1
        }
        return u
    }

    static func stampName() -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd HH.mm"
        return "Scan " + f.string(from: Date())
    }

    /// a PDF from the Files app: a copy goes into our folder
    func importCopy(_ src: URL) -> URL? {
        let ok = src.startAccessingSecurityScopedResource()
        defer { if ok { src.stopAccessingSecurityScopedResource() } }
        let dst = Library.unique(src.deletingPathExtension().lastPathComponent)
        do { try FileManager.default.copyItem(at: src, to: dst) } catch { return nil }
        reload()
        return dst
    }

    func delete(_ u: URL) {
        try? FileManager.default.removeItem(at: u)
        reload()
    }
}

enum Imaging {
    /// the finished page: smaller if needed, turned, cleaned
    static func finish(_ p: ScanPage, maxSide: CGFloat) -> UIImage? {
        guard let cg = upright(p.image).cgImage else { return nil }
        let w0 = CGFloat(cg.width), h0 = CGFloat(cg.height)
        let k = min(1, maxSide / max(w0, h0))
        let turned = p.turns % 2 == 1
        let w = Int((turned ? h0 : w0) * k), h = Int((turned ? w0 : h0) * k)
        guard w > 0, h > 0 else { return nil }
        var px = [UInt8](repeating: 255, count: w * h * 4)
        let cs = CGColorSpaceCreateDeviceRGB()
        let made: CGImage? = px.withUnsafeMutableBytes { buf in
            guard let ctx = CGContext(data: buf.baseAddress, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w * 4,
                                      space: cs, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return nil }
            ctx.interpolationQuality = .high
            ctx.translateBy(x: CGFloat(w) / 2, y: CGFloat(h) / 2)
            ctx.rotate(by: -CGFloat(p.turns) * .pi / 2)                 // clockwise turns
            let dw = w0 * k, dh = h0 * k
            ctx.draw(cg, in: CGRect(x: -dw / 2, y: -dh / 2, width: dw, height: dh))
            return ctx.makeImage()
        }
        guard made != nil else { return nil }
        Processing.run(&px, width: w, height: h, mode: p.mode)
        let data = Data(px)
        guard let provider = CGDataProvider(data: data as CFData),
              let out = CGImage(width: w, height: h, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: w * 4, space: cs,
                                bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.noneSkipLast.rawValue), provider: provider,
                                decode: nil, shouldInterpolate: true, intent: .defaultIntent) else { return nil }
        return UIImage(cgImage: out)
    }

    /// photos from the camera roll can be stored sideways with an "up" flag: draw them upright first
    static func upright(_ img: UIImage) -> UIImage {
        if img.imageOrientation == .up { return img }
        let r = UIGraphicsImageRenderer(size: img.size, format: { let f = UIGraphicsImageRendererFormat(); f.scale = 1; return f }())
        return r.image { _ in img.draw(in: CGRect(origin: .zero, size: img.size)) }
    }

    static func makePdf(_ pages: [ScanPage], name: String, letter: Bool) -> URL? {
        var out = [PdfWriter.Page]()
        for p in pages {
            autoreleasepool {
                if let img = finish(p, maxSide: 2400), let cg = img.cgImage, let jpg = img.jpegData(compressionQuality: 0.82) {
                    let (pw, ph) = PdfWriter.pageSize(cg.width, cg.height, letter: letter)
                    out.append(PdfWriter.Page(jpeg: jpg, pxW: cg.width, pxH: cg.height, pageW: pw, pageH: ph))
                }
            }
        }
        if out.isEmpty { return nil }
        let url = Library.unique(name)
        do { try PdfWriter.write(out, title: url.deletingPathExtension().lastPathComponent).write(to: url) } catch { return nil }
        return url
    }
}

// MARK: - Home

struct HomeView: View {
    @EnvironmentObject var library: Library
    @State private var scanning = false
    @State private var pages: [ScanPage] = []
    @State private var reviewing = false
    @State private var picks: [PhotosPickerItem] = []
    @State private var importing = false
    @State private var open: URL?
    @State private var message: String?
    @State private var showTools = false

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    header
                    Button { startScan() } label: {
                        Text("Scan with the camera").font(.headline).foregroundColor(Dg.deep)
                            .frame(maxWidth: .infinity).padding(.vertical, 16)
                            .background(Dg.main).clipShape(RoundedRectangle(cornerRadius: 14))
                    }
                    Text("Pages are found and straightened by themselves. Clean-up makes the paper white and keeps logos, stamps and photos in their real colours.")
                        .font(.footnote).foregroundColor(Dg.soft)
                    HStack(spacing: 10) {
                        PhotosPicker(selection: $picks, matching: .images) { plain("Pictures to PDF") }
                        Button { importing = true } label: { plain("Open a PDF") }
                    }
                    Button { showTools = true } label: { plain("PDF tools - merge, split, sign, compress …") }
                    Text("Your PDFs").font(.headline).foregroundColor(Dg.ink).padding(.top, 14)
                    if library.files.isEmpty {
                        Text("Scans and opened PDFs show up here (also in the Files app: On My iPhone › Digonto PDF).")
                            .font(.subheadline).foregroundColor(Dg.soft)
                    }
                    ForEach(library.files, id: \.self) { u in
                        Button { open = u } label: {
                            HStack {
                                Image(systemName: "doc.richtext").foregroundColor(Dg.wine)
                                Text(u.deletingPathExtension().lastPathComponent).foregroundColor(Dg.ink).lineLimit(1)
                                Spacer()
                            }
                            .padding(14).background(Dg.card)
                            .clipShape(RoundedRectangle(cornerRadius: 12))
                            .overlay(RoundedRectangle(cornerRadius: 12).stroke(Color(white: 0.9)))
                        }
                        .contextMenu {
                            ShareLink(item: u) { Label("Share", systemImage: "square.and.arrow.up") }
                            Button(role: .destructive) { library.delete(u) } label: { Label("Delete", systemImage: "trash") }
                        }
                    }
                    Text("Digonto PDF works without internet · digonto.dev")
                        .font(.caption).foregroundColor(Dg.soft).frame(maxWidth: .infinity).padding(.top, 20)
                }
                .padding(18)
            }
            .background(Dg.paper.ignoresSafeArea())
            .navigationDestination(item: $open) { u in ViewerView(url: u) }
            .navigationDestination(isPresented: $showTools) { ToolsView() }
        }
        .fullScreenCover(isPresented: $scanning) {
            DocumentScanner { imgs in
                scanning = false
                pages.append(contentsOf: imgs.map { ScanPage(image: $0) })
                if !pages.isEmpty { reviewing = true }
            } onCancel: { scanning = false }
            .ignoresSafeArea()
        }
        .sheet(isPresented: $reviewing) {
            ReviewView(pages: $pages, addMore: { reviewing = false; DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { startScan(keep: true) } }) { url in
                reviewing = false
                pages = []
                library.reload()
                if let url { DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { open = url } }
            }
        }
        .fileImporter(isPresented: $importing, allowedContentTypes: [.pdf]) { res in
            if case .success(let u) = res, let copy = library.importCopy(u) { open = copy }
        }
        .onChange(of: picks) { items in
            guard !items.isEmpty else { return }
            Task {
                var got = [ScanPage]()
                for it in items {
                    if let d = try? await it.loadTransferable(type: Data.self), let img = UIImage(data: d) { got.append(ScanPage(image: img)) }
                }
                await MainActor.run {
                    picks = []
                    pages = got
                    if !got.isEmpty { reviewing = true }
                }
            }
        }
        .onOpenURL { u in
            if u.pathExtension.lowercased() == "pdf", let copy = library.importCopy(u) { open = copy }
        }
        .alert(message ?? "", isPresented: Binding(get: { message != nil }, set: { if !$0 { message = nil } })) {
            Button("OK", role: .cancel) {}
        }
    }

    private var header: some View {
        HStack(spacing: 12) {
            Image(systemName: "doc.viewfinder").font(.system(size: 30)).foregroundColor(.white)
            VStack(alignment: .leading) {
                Text("Digonto PDF").font(.title2.bold()).foregroundColor(.white)
                Text("Scan, open and share PDFs - offline").font(.subheadline).foregroundColor(.white.opacity(0.85))
            }
            Spacer()
        }
        .padding(16)
        .background(Dg.dusk)
        .clipShape(RoundedRectangle(cornerRadius: 18))
    }

    private func plain(_ t: String) -> some View {
        Text(t).foregroundColor(Dg.ink).frame(maxWidth: .infinity).padding(.vertical, 13)
            .background(Dg.card).clipShape(RoundedRectangle(cornerRadius: 14))
            .overlay(RoundedRectangle(cornerRadius: 14).stroke(Dg.dyn(0xD1C4E0, 0x4A3D63)))
    }

    private func startScan(keep: Bool = false) {
        if !keep { pages = [] }
        if VNDocumentCameraViewController.isSupported { scanning = true }
        else { message = "This device has no camera for scanning. Use \"Pictures to PDF\" instead." }
    }
}

// MARK: - Scanner (Apple's on-device document camera)

struct DocumentScanner: UIViewControllerRepresentable {
    var onDone: ([UIImage]) -> Void
    var onCancel: () -> Void

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeUIViewController(context: Context) -> VNDocumentCameraViewController {
        let vc = VNDocumentCameraViewController()
        vc.delegate = context.coordinator
        return vc
    }

    func updateUIViewController(_ vc: VNDocumentCameraViewController, context: Context) {}

    final class Coordinator: NSObject, VNDocumentCameraViewControllerDelegate {
        let parent: DocumentScanner
        init(_ p: DocumentScanner) { parent = p }

        func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFinishWith scan: VNDocumentCameraScan) {
            parent.onDone((0..<scan.pageCount).map { scan.imageOfPage(at: $0) })
        }

        func documentCameraViewControllerDidCancel(_ controller: VNDocumentCameraViewController) { parent.onCancel() }

        func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFailWithError error: Error) { parent.onCancel() }
    }
}

// MARK: - Review

struct ReviewView: View {
    @Binding var pages: [ScanPage]
    var addMore: () -> Void
    var done: (URL?) -> Void
    @State private var name = Library.stampName()
    @AppStorage("letter") private var letter = false
    @State private var saving = false
    @State private var failed = false

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 14) {
                    TextField("Name", text: $name).textFieldStyle(.roundedBorder)
                    Toggle("US Letter pages (instead of A4)", isOn: $letter).foregroundColor(Dg.ink)
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 150), spacing: 12)], spacing: 14) {
                        ForEach(Array(pages.enumerated()), id: \.element.id) { i, p in
                            PageCard(page: p, number: i + 1,
                                     turn: { pages[i].turns = (pages[i].turns + 1) % 4 },
                                     setMode: { pages[i].mode = $0 },
                                     remove: { pages.remove(at: i); if pages.isEmpty { done(nil) } })
                        }
                    }
                    Button { addMore() } label: {
                        Label("More pages", systemImage: "plus").frame(maxWidth: .infinity).padding(.vertical, 12)
                    }
                    .buttonStyle(.bordered)
                }
                .padding(16)
            }
            .background(Dg.paper.ignoresSafeArea())
            .navigationTitle(pages.count == 1 ? "1 page" : "\(pages.count) pages")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { done(nil) } }
                ToolbarItem(placement: .confirmationAction) {
                    if saving { ProgressView() } else { Button("Save PDF") { save() }.bold() }
                }
            }
            .alert("The PDF could not be saved.", isPresented: $failed) { Button("OK", role: .cancel) {} }
        }
        .interactiveDismissDisabled(saving)
    }

    private func save() {
        saving = true
        let snapshot = pages, n = name, l = letter
        DispatchQueue.global(qos: .userInitiated).async {
            let url = Imaging.makePdf(snapshot, name: n, letter: l)
            DispatchQueue.main.async {
                saving = false
                if url == nil { failed = true } else { done(url) }
            }
        }
    }
}

struct PageCard: View {
    let page: ScanPage
    let number: Int
    let turn: () -> Void
    let setMode: (Int) -> Void
    let remove: () -> Void
    @State private var preview: UIImage?

    var body: some View {
        VStack(spacing: 8) {
            ZStack {
                Color.white
                if let preview { Image(uiImage: preview).resizable().scaledToFit() } else { ProgressView() }
            }
            .frame(height: 200)
            .clipShape(RoundedRectangle(cornerRadius: 10))
            .shadow(color: .black.opacity(0.12), radius: 4, y: 2)
            HStack {
                Text("\(number)").font(.caption.bold()).foregroundColor(Dg.soft)
                Spacer()
                Menu {
                    Button("Clean · colours kept") { setMode(Processing.clean) }
                    Button("Black & white") { setMode(Processing.gray) }
                    Button("Original") { setMode(Processing.original) }
                } label: { Image(systemName: "wand.and.stars") }
                Button(action: turn) { Image(systemName: "rotate.right") }
                Button(role: .destructive, action: remove) { Image(systemName: "trash") }
            }
            .font(.title3)
        }
        .task(id: "\(page.id)-\(page.turns)-\(page.mode)") {
            let p = page
            preview = await Task.detached(priority: .userInitiated) { Imaging.finish(p, maxSide: 700) }.value
        }
    }
}

// MARK: - Viewer

struct ViewerView: View {
    let url: URL
    var body: some View {
        PDFKitView(url: url)
            .ignoresSafeArea(edges: .bottom)
            .navigationTitle(url.deletingPathExtension().lastPathComponent)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ShareLink(item: url) }
    }
}

struct PDFKitView: UIViewRepresentable {
    let url: URL
    func makeUIView(context: Context) -> PDFView {
        let v = PDFView()
        v.autoScales = true
        v.displayMode = .singlePageContinuous
        v.backgroundColor = UIColor(red: 0.91, green: 0.89, blue: 0.95, alpha: 1)
        v.document = PDFDocument(url: url)
        return v
    }
    func updateUIView(_ v: PDFView, context: Context) {
        if v.document?.documentURL != url { v.document = PDFDocument(url: url) }
    }
}
