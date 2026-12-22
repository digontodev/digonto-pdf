"""Scan from …: network-scanner protocol (eSCL with a pretend scanner), mDNS answer, page corners, PDF size;
clean-up keeps colours (logos, photos, stamps) while the paper becomes white."""
import http.server
import os
import socket
import struct
import sys
import threading

import numpy as np
import pymupdf as fitz

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pdf_acquire as A  # noqa: E402
import pdf_scan as S  # noqa: E402


def rr(n, t, data):
    return A._qname(n) + struct.pack(">HHIH", t, 1, 120, len(data)) + data


# mDNS answer of a printer
inst = "Brother MFC._uscan._tcp.local"
txt = b"".join(bytes([len(x)]) + x for x in (b"rs=eSCL", b"ty=Brother MFC"))
pkt = struct.pack(">HHHHHH", 0, 0x8400, 0, 1, 0, 3) + rr("_uscan._tcp.local", 12, A._qname(inst)) + \
    rr(inst, 33, struct.pack(">HHH", 0, 0, 8080) + A._qname("brother.local")) + rr(inst, 16, txt) + \
    rr("brother.local", 1, socket.inet_aton("192.168.1.44"))
devs = A.devices_from_records([(r, "192.168.1.44") for r in A.parse_mdns(pkt)])
assert [(d.name, d.address) for d in devs] == [("Brother MFC", "http://192.168.1.44:8080/eSCL")], devs

# a pretend eSCL scanner with a feeder of 2 pages
page = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 2480, 3508), 0)
page.clear_with(230)
JPG = page.tobytes("jpeg")
state = {"n": 0}


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.endswith("ScannerCapabilities"):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'<s xmlns:pwg="http://www.pwg.org/schemas/2010/12/sm"><pwg:MakeAndModel>Test X1'
                             b'</pwg:MakeAndModel></s>')
            return
        state["n"] += 1
        if state["n"] <= 2:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(JPG)
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        assert b"<scan:XResolution>300" in body and b"Feeder" in body
        self.send_response(201)
        self.send_header("Location", "/eSCL/ScanJobs/7")
        self.end_headers()


srv = http.server.HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
d = A.escl_device(f"127.0.0.1:{srv.server_port}")
assert d.name == "Test X1"
pages = A.escl_scan(d, dpi=300, feeder=True)
assert len(pages) == 2
doc = fitz.open(stream=A.pages_to_pdf([(p, 300) for p in pages]), filetype="pdf")
assert doc.page_count == 2 and abs(doc[0].rect.width - 595) < 2 and abs(doc[0].rect.height - 842) < 2

# corners of a page in a photo
g = np.full((600, 800), 70, np.uint8)
yy, xx = np.mgrid[0:600, 0:800]
inside = (xx > 200 + (yy - 80) * (-50 / 440)) & (xx < 620 - (yy - 120) * (40 / 440)) & (yy > 80 + xx * 0.04) & \
    (yy < 560 - (800 - xx) * 0.0)
g[inside] = 235
c = A.find_page_corners(g)
assert abs(c[0][0] * 800 - 200) < 25 and abs(c[2][1] * 600 - 560) < 25, c

# clean-up keeps colours: yellow paper with a shadow, a red logo, a colour photo and grey text
H_, W_ = 1200, 900
rgb = np.empty((H_, W_, 3), np.float32)
rgb[:] = (236, 226, 196)
rgb[100:250, 100:300] = (205, 38, 57)                                   # logo
yy, xx = np.mgrid[0:250, 0:300]
rgb[800:1050, 500:800, 0] = 80 + xx * 0.4                               # photo
rgb[800:1050, 500:800, 1] = 140 + yy * 0.3
rgb[800:1050, 500:800, 2] = 200 - xx * 0.3
for i in range(8):
    rgb[350 + i * 50:362 + i * 50, 100:700] = (70, 66, 60)              # text lines
rgb *= np.linspace(1.0, 0.75, W_)[None, :, None]                        # shadow
rgb = rgb.astype(np.uint8)
out = S.clean_rgb(rgb, straighten=False)
assert out[175, 200].tolist() == rgb[175, 200].tolist(), (out[175, 200], rgb[175, 200])          # logo unchanged
ph_in, ph_out = rgb[850:1000, 550:750].astype(int), out[850:1000, 550:750].astype(int)
assert np.abs(ph_in - ph_out).max() <= 2, np.abs(ph_in - ph_out).max()                          # photo unchanged
assert out[60, 450].min() >= 250 and out[600, 860].min() >= 250, (out[60, 450], out[600, 860])  # paper white
assert out[355, 400].max() < 90                                                                  # text dark
assert S.is_colour(rgb) and not S.is_colour(np.full((400, 300, 3), 200, np.uint8))
print("scan + colour clean-up ok")
