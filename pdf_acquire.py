"""Scan from … : get pages from a scanner or a camera straight into a PDF.

Scanners, no extra drivers where possible:
- Network scanners and printers with a scanner (almost every model since ~2015: HP, Canon, Epson, Brother, Kyocera …)
  speak eSCL ("AirScan" / "Mopria Scan"): found by themselves on the home network (mDNS), on every system.
- Linux: SANE (the `scanimage` command, package sane-utils) for USB scanners.
- Windows: WIA (built into Windows) for USB scanners, through PowerShell.
- Camera (webcam, document camera, phone as webcam): take a picture, the page corners are found, the page is
  straightened (perspective) and can be made "paper white".
Pages -> one PDF (A4 / Letter at the real size) -> optional OCR (searchable text) with pdf_scan.
"""
import os
import re
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

NOWIN = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
PAPER = {"A4": (8.27, 11.69), "Letter": (8.5, 11.0), "Legal": (8.5, 14.0), "A5": (5.83, 8.27)}
MODES = {"Colour": ("RGB24", "Color", 1), "Grey": ("Grayscale8", "Gray", 2), "Black and white": ("BlackAndWhite1",
                                                                                                  "Lineart", 4)}


class Device:
    def __init__(self, kind, name, address, extra=None):
        self.kind = kind            # "escl" | "sane" | "wia"
        self.name = name
        self.address = address      # eSCL: base URL; SANE: device name; WIA: device id
        self.extra = extra or {}

    @property
    def label(self):
        where = {"escl": "network", "sane": "USB / SANE", "wia": "Windows"}.get(self.kind, self.kind)
        return f"{self.name}  ({where})"


# ------------------------------------------------------------------------------------------- mDNS (eSCL) --
def _qname(name):
    out = b""
    for part in name.strip(".").split("."):
        b = part.encode()
        out += bytes([len(b)]) + b
    return out + b"\0"


def mdns_query(services=("_uscan._tcp.local", "_uscans._tcp.local")):
    q = struct.pack(">HHHHHH", 0, 0, len(services), 0, 0, 0)
    for s in services:
        q += _qname(s) + struct.pack(">HH", 12, 0x8001)          # PTR, "unicast reply please"
    return q


def _read_name(data, off, depth=0):
    labels = []
    jumped = None
    while True:
        if off >= len(data) or depth > 20:
            raise ValueError("bad name")
        n = data[off]
        if n == 0:
            off += 1
            break
        if n & 0xC0 == 0xC0:
            ptr = ((n & 0x3F) << 8) | data[off + 1]
            if jumped is None:
                jumped = off + 2
            off = ptr
            depth += 1
            continue
        labels.append(data[off + 1:off + 1 + n].decode("utf-8", "replace"))
        off += 1 + n
    return ".".join(labels), (jumped if jumped is not None else off)


def parse_mdns(data):
    """one mDNS answer packet -> list of records (name, type, value)"""
    _id, _fl, qd, an, ns, ar = struct.unpack(">HHHHHH", data[:12])
    off = 12
    for _ in range(qd):
        _n, off = _read_name(data, off)
        off += 4
    out = []
    for _ in range(an + ns + ar):
        name, off = _read_name(data, off)
        typ, _cls, _ttl, ln = struct.unpack(">HHIH", data[off:off + 10])
        off += 10
        rd = data[off:off + ln]
        if typ == 12:                                           # PTR
            val, _ = _read_name(data, off)
        elif typ == 33:                                         # SRV: priority, weight, port, target
            port = struct.unpack(">H", rd[4:6])[0]
            target, _ = _read_name(data, off + 6)
            val = (port, target)
        elif typ == 16:                                         # TXT
            txt, i = {}, 0
            while i < len(rd):
                k = rd[i]
                s = rd[i + 1:i + 1 + k].decode("utf-8", "replace")
                if "=" in s:
                    a, b = s.split("=", 1)
                    txt[a.lower()] = b
                i += 1 + k
            val = txt
        elif typ == 1 and ln == 4:                              # A
            val = socket.inet_ntoa(rd)
        else:
            val = None
        out.append((name, typ, val))
        off += ln
    return out


def find_network_scanners(timeout=2.5):
    """eSCL scanners on the home network -> [Device]"""
    recs = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        s.settimeout(0.3)
        s.bind(("", 0))
        q = mdns_query()
        end = time.time() + timeout
        s.sendto(q, ("224.0.0.251", 5353))
        resent = False
        while time.time() < end:
            if not resent and time.time() > end - timeout / 2:
                s.sendto(q, ("224.0.0.251", 5353))
                resent = True
            try:
                data, addr = s.recvfrom(9000)
            except socket.timeout:
                continue
            try:
                recs += [(r, addr[0]) for r in parse_mdns(data)]
            except Exception:  # noqa: BLE001
                continue
        s.close()
    except OSError:
        return []
    return devices_from_records(recs)


def devices_from_records(recs):
    srv, txt, a = {}, {}, {}
    inst = []
    for (name, typ, val), src in recs:
        if typ == 12 and val:
            inst.append((name, val))
        elif typ == 33 and val:
            srv[name] = (val, src)
        elif typ == 16 and val:
            txt[name] = val
        elif typ == 1 and val:
            a[name] = val
    out, seen = [], set()
    for svc, name in inst:
        if name not in srv:
            continue
        (port, target), src = srv[name]
        ip = a.get(target) or src
        t = txt.get(name, {})
        rs = t.get("rs", "eSCL").strip("/")
        scheme = "https" if "_uscans" in svc else "http"
        base = f"{scheme}://{ip}:{port}/{rs}".rstrip("/")
        if base in seen:
            continue
        seen.add(base)
        title = t.get("ty") or name.split("._uscan")[0]
        out.append(Device("escl", title, base, {"txt": t}))
    return out


# ------------------------------------------------------------------------------------------------- eSCL --
NS = {"scan": "http://schemas.hp.com/imaging/escl/2011/05/03", "pwg": "http://www.pwg.org/schemas/2010/12/sm"}


def _http(url, data=None, method=None, timeout=60):
    ctx = None
    if url.startswith("https"):
        host = urllib.parse.urlparse(url).hostname or ""
        if not _local(host):
            raise ValueError("Only scanners on your own network.")
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE                       # scanners on the home network have their own certificate
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "text/xml")
    return urllib.request.urlopen(req, timeout=timeout, context=ctx)


def _local(host):
    try:
        import ipaddress
        ip = ipaddress.ip_address(socket.gethostbyname(host))
        return ip.is_private or ip.is_link_local or ip.is_loopback
    except (OSError, ValueError):
        return False


def escl_device(address):
    """'192.168.1.20' or a full URL -> Device (asks the scanner for its name)"""
    a = address.strip()
    if "://" not in a:
        a = f"http://{a}/eSCL"
    a = a.rstrip("/")
    name = urllib.parse.urlparse(a).hostname or a
    try:
        with _http(a + "/ScannerCapabilities", timeout=6) as r:
            root = ET.fromstring(r.read())
        m = root.find(".//pwg:MakeAndModel", NS)
        if m is not None and m.text:
            name = m.text.strip()
    except Exception as e:  # noqa: BLE001
        raise ConnectionError(f"No eSCL scanner answers at {a}: {e}") from e
    return Device("escl", name, a)


def escl_settings(dpi, mode, paper, feeder):
    w, h = PAPER.get(paper, PAPER["A4"])
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<scan:ScanSettings xmlns:scan="{NS['scan']}" xmlns:pwg="{NS['pwg']}">
  <pwg:Version>2.0</pwg:Version>
  <pwg:ScanRegions><pwg:ScanRegion>
    <pwg:ContentRegionUnits>escl:ThreeHundredthsOfInches</pwg:ContentRegionUnits>
    <pwg:Width>{int(w * 300)}</pwg:Width><pwg:Height>{int(h * 300)}</pwg:Height>
    <pwg:XOffset>0</pwg:XOffset><pwg:YOffset>0</pwg:YOffset>
  </pwg:ScanRegion></pwg:ScanRegions>
  <pwg:InputSource>{'Feeder' if feeder else 'Platen'}</pwg:InputSource>
  <scan:ColorMode>{MODES.get(mode, MODES['Colour'])[0]}</scan:ColorMode>
  <scan:XResolution>{dpi}</scan:XResolution><scan:YResolution>{dpi}</scan:YResolution>
  <pwg:DocumentFormat>image/jpeg</pwg:DocumentFormat>
  <scan:DocumentFormatExt>image/jpeg</scan:DocumentFormatExt>
</scan:ScanSettings>""".encode()


def escl_scan(dev, dpi=300, mode="Colour", paper="A4", feeder=False, cancel=None):
    """-> list of picture bytes (one per page; the feeder can give many)"""
    with _http(dev.address + "/ScanJobs", escl_settings(dpi, mode, paper, feeder), "POST") as r:
        loc = r.headers.get("Location")
    if not loc:
        raise RuntimeError("The scanner did not start a job.")
    if loc.startswith("/"):
        u = urllib.parse.urlparse(dev.address)
        loc = f"{u.scheme}://{u.netloc}{loc}"
    pages = []
    while True:
        if cancel and cancel():
            break
        try:
            with _http(loc.rstrip("/") + "/NextDocument", timeout=180) as r:
                pages.append(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 404:                                   # no more pages
                break
            if e.code == 503:                                   # still scanning
                time.sleep(1)
                continue
            raise
        if not feeder:
            break
    return pages


# ------------------------------------------------------------------------------------------------- SANE --
def find_sane():
    try:
        r = subprocess.run(["scanimage", "-L"], capture_output=True, text=True, timeout=25)
    except (OSError, subprocess.SubprocessError):
        return []
    out = []
    for m in re.finditer(r"device [`'](.+?)' is a (.+)", r.stdout):
        dev, desc = m.group(1), m.group(2).strip()
        if dev.startswith(("escl:", "airscan:")):               # found as a network scanner already
            continue
        out.append(Device("sane", desc, dev))
    return out


def sane_scan(dev, dpi=300, mode="Colour", paper="A4", feeder=False, cancel=None):
    w, h = PAPER.get(paper, PAPER["A4"])
    args = ["scanimage", "-d", dev.address, "--format=png", "--resolution", str(dpi), "--mode",
            MODES.get(mode, MODES["Colour"])[1], "-x", f"{w * 25.4:.0f}", "-y", f"{h * 25.4:.0f}"]
    if feeder:
        d = tempfile.mkdtemp(prefix="digonto-scan-")
        subprocess.run(args + ["--source", "ADF", f"--batch={d}/p%03d.png"], capture_output=True, timeout=900)
        return [open(os.path.join(d, f), "rb").read() for f in sorted(os.listdir(d)) if f.endswith(".png")]
    r = subprocess.run(args, capture_output=True, timeout=600)
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError(r.stderr.decode(errors="replace").strip() or "The scanner did not answer.")
    return [r.stdout]


# -------------------------------------------------------------------------------------------------- WIA --
def _ps(script, timeout=120):
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                        script], capture_output=True, text=True, timeout=timeout, **NOWIN)
    return r


def find_wia():
    if sys.platform != "win32":
        return []
    try:
        r = _ps("$m=New-Object -ComObject WIA.DeviceManager; foreach($d in $m.DeviceInfos){ if($d.Type -eq 1){ "
                "Write-Output ($d.DeviceID + \"`t\" + $d.Properties.Item('Name').Value) } }", timeout=30)
    except (OSError, subprocess.SubprocessError):
        return []
    out = []
    for line in r.stdout.splitlines():
        if "\t" in line:
            did, name = line.split("\t", 1)
            out.append(Device("wia", name.strip() or "Scanner", did.strip()))
    return out


def wia_scan(dev, dpi=300, mode="Colour", paper="A4", feeder=False, cancel=None):
    out = os.path.join(tempfile.mkdtemp(prefix="digonto-scan-"), "page.png")
    intent = MODES.get(mode, MODES["Colour"])[2]
    did = dev.address.replace("'", "''")
    script = (
        "$ErrorActionPreference='Stop'; $m=New-Object -ComObject WIA.DeviceManager; "
        f"$di=$m.DeviceInfos | Where-Object {{ $_.DeviceID -eq '{did}' }} | Select-Object -First 1; "
        "$d=$di.Connect(); $it=$d.Items.Item(1); "
        f"foreach($p in $it.Properties){{ if($p.PropertyID -eq 6146){{$p.Value={intent}}}; "
        f"if($p.PropertyID -eq 6147){{$p.Value={dpi}}}; if($p.PropertyID -eq 6148){{$p.Value={dpi}}} }}; "
        "$img=$it.Transfer('{B96B3CAF-0728-11D3-9D7B-0000F81EF32E}'); "
        f"$img.SaveFile('{out}')")
    r = _ps(script, timeout=600)
    if not os.path.exists(out):
        raise RuntimeError((r.stderr or r.stdout).strip()[-400:] or "The scanner did not answer.")
    with open(out, "rb") as f:
        return [f.read()]


def find_all(network=True):
    devs = []
    if network:
        devs += find_network_scanners()
    devs += find_sane() if sys.platform.startswith("linux") else []
    devs += find_wia()
    return devs


def scan(dev, **kw):
    return {"escl": escl_scan, "sane": sane_scan, "wia": wia_scan}[dev.kind](dev, **kw)


# ------------------------------------------------------------------------------------------- the page --
def find_page_corners(gray):
    """a photo of a page (numpy grey) -> 4 corners (tl, tr, br, bl) as fractions 0..1 of the picture.
    The paper is the large bright area; its corners are its extreme points."""
    import numpy as np
    h, w = gray.shape
    k = max(1, max(h, w) // 400)
    g = gray[::k, ::k].astype(np.float32)
    hh, ww = g.shape
    thr = max(np.percentile(g, 55), g.mean())
    paper = g > thr
    ys, xs = np.nonzero(paper)
    if len(xs) < hh * ww * 0.08:                               # no clear page: the whole picture
        return [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
    s, d = xs + ys, xs - ys
    pts = [(xs[s.argmin()], ys[s.argmin()]), (xs[d.argmax()], ys[d.argmax()]),
           (xs[s.argmax()], ys[s.argmax()]), (xs[d.argmin()], ys[d.argmin()])]
    return [(float(x) / max(1, ww - 1), float(y) / max(1, hh - 1)) for x, y in pts]


def pages_to_pdf(images, paper="A4", fit_paper=True):
    """images: list of (picture bytes, dpi or None) -> PDF bytes. Scanner pages keep their real size; camera
    pages are put on the paper size."""
    import pymupdf as fitz
    doc = fitz.open()
    pw, ph = (v * 72 for v in PAPER.get(paper, PAPER["A4"]))
    for data, dpi in images:
        pix = fitz.Pixmap(data)
        if dpi:
            w, h = pix.width / dpi * 72, pix.height / dpi * 72
        else:
            w, h = (pw, ph) if pix.height >= pix.width else (ph, pw)
        page = doc.new_page(width=w, height=h)
        page.insert_image(page.rect, stream=data, keep_proportion=not fit_paper or bool(dpi))
    out = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return out
