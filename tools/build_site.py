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

BG = (20, 23, 28)
FG = (255, 255, 255)
UP = (74, 222, 128)
LINE = [(0.18, 0.70), (0.40, 0.48), (0.55, 0.60), (0.82, 0.30)]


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
            d = min(seg_dist(x + .5, y + .5, pts[i], pts[i + 1]) for i in range(len(pts) - 1))
            a = max(0.0, min(1.0, w / 2 - d + 0.5))
            col = tuple(int(BG[k] * (1 - a) + UP[k] * a) for k in range(3))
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
            "Every morning GitHub runs the desk in the cloud. It checks the markets, settles results and places new paper trades and bets. Your PC doesn't need to be on.",
        "Get a free key at the-odds-api.com and add the line ODDS_API_KEY=your-key to the file .env in your trading folder.":
            "It turns on once an odds key from the-odds-api.com is added to the project's GitHub secrets.",
    }
    for a, b in swaps.items():
        page = page.replace(a, b)
    open(os.path.join(DOCS, "index.html"), "w", encoding="utf-8").write(head + page + "\n</body>\n</html>\n")
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="100" height="100" rx="22" fill="#14171c"/>'
           '<polyline points="18,70 40,48 55,60 82,30" fill="none" stroke="#4ade80" stroke-width="7.5" stroke-linecap="round" stroke-linejoin="round"/></svg>')
    open(os.path.join(DOCS, "icon.svg"), "w", encoding="utf-8").write(svg)
    for s in (180, 192, 512):
        png(s, os.path.join(DOCS, f"icon-{s}.png"))
    json.dump({"name": "Paper Money Desk", "short_name": "Money Desk", "start_url": ".", "scope": ".",
               "display": "standalone", "background_color": "#0f1115", "theme_color": "#14171c",
               "description": "Fake-money crypto trades and sports bets, updated every morning.",
               "icons": [{"src": "icon-192.png", "sizes": "192x192", "type": "image/png"},
                         {"src": "icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}]},
              open(os.path.join(DOCS, "manifest.json"), "w"), indent=1)
    open(os.path.join(DOCS, ".nojekyll"), "w").close()
    print("Built docs/:", sorted(os.listdir(DOCS)))


if __name__ == "__main__":
    main()
