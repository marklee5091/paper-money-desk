"""Build the GitHub Pages app in docs/ from site/page.html (the same page as the Claude app).

Writes docs/index.html, docs/manifest.json, docs/icon.svg and PNG icons. Pure standard library.
Run: python tools/build_site.py
"""
import json
import os
import struct
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(ROOT, "site")
DOCS = os.path.join(ROOT, "docs")

BG1 = (14, 138, 120)
BG2 = (31, 111, 209)
UP = (255, 255, 255)
LINE = [(0.22, 0.66), (0.41, 0.47), (0.53, 0.56), (0.75, 0.31)]
DOT = (0.75, 0.31, 0.085)


def png(size, path):
    """Rounded dark square with a rising green chart line."""
    r = size * 0.22
    w = size * 0.075
    pts = [(x * size, y * size) for x, y in LINE]

    def seg_dist(px, py, a, b):
        (ax, ay), (bx, by) = a, b
        dx, dy = bx - ax, by - ay
        t = max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
        return ((px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2) ** 0.5

    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            cx = min(max(x, r), size - 1 - r)
            cy = min(max(y, r), size - 1 - r)
            inside = (x - cx) ** 2 + (y - cy) ** 2 <= r * r
            if not inside:
                row += bytes((0, 0, 0, 0))
                continue
            t = (x + y) / (2 * size)
            bg = tuple(BG1[k] * (1 - t) + BG2[k] * t for k in range(3))
            d = min(seg_dist(x + .5, y + .5, pts[i], pts[i + 1]) for i in range(len(pts) - 1))
            dd = ((x + .5 - DOT[0] * size) ** 2 + (y + .5 - DOT[1] * size) ** 2) ** .5 - DOT[2] * size
            a = max(0.0, min(1.0, max(w / 2 - d + 0.5, -dd + 0.5)))
            col = tuple(int(bg[k] * (1 - a) + UP[k] * a) for k in range(3))
            row += bytes(col + (255,))
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    open(path, "wb").write(data)


def main():
    os.makedirs(DOCS, exist_ok=True)
    head = open(os.path.join(SITE, "head.html"), encoding="utf-8").read()
    page = open(os.path.join(SITE, "page.html"), encoding="utf-8").read()
    page = "\n".join(l for l in page.splitlines() if not l.startswith('<meta name="dash-'))
    swaps = {
        "Every morning at 9:00 your PC checks the markets, settles results and places new paper trades and bets.":
            "Every morning Edgewise runs in the cloud. It checks the markets, settles results and places new paper trades and bets. Your PC doesn't need to be on.",
        "Get a free key at the-odds-api.com and add the line ODDS_API_KEY=your-key to the file .env in your trading folder.":
            "It turns on once an odds key from the-odds-api.com is added to the project's GitHub secrets.",
    }
    for a, b in swaps.items():
        page = page.replace(a, b)
    open(os.path.join(DOCS, "index.html"), "w", encoding="utf-8").write(head + page + "\n</body>\n</html>\n")
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
           '<stop offset="0" stop-color="#0e8a78"/><stop offset="1" stop-color="#1f6fd1"/></linearGradient></defs>'
           '<rect width="100" height="100" rx="24" fill="url(#g)"/>'
           '<polyline points="22,66 41,47 53,56 75,31" fill="none" stroke="#fff" stroke-width="8" stroke-linecap="round" stroke-linejoin="round"/>'
           '<circle cx="75" cy="31" r="8.5" fill="#fff"/></svg>')
    open(os.path.join(DOCS, "icon.svg"), "w", encoding="utf-8").write(svg)
    for s in (180, 192, 512):
        png(s, os.path.join(DOCS, f"icon-{s}.png"))
    json.dump({"name": "Edgewise", "short_name": "Edgewise", "start_url": ".", "scope": ".",
               "display": "standalone", "background_color": "#0b1620", "theme_color": "#0e8a78",
               "description": "Practice crypto trades and sports bets that only happen when the odds or the trend are on your side.",
               "icons": [{"src": "icon-192.png", "sizes": "192x192", "type": "image/png"},
                         {"src": "icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}]},
              open(os.path.join(DOCS, "manifest.json"), "w"), indent=1)
    open(os.path.join(DOCS, ".nojekyll"), "w").close()
    print("Built docs/:", sorted(os.listdir(DOCS)))


if __name__ == "__main__":
    main()
