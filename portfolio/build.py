#!/usr/bin/env python3
"""Build the portfolio PDF from deck_src.py with headless Chrome.

Output: MyLagrangePoints.pdf. Each <section class="slide"> is screenshotted at
1.5x, converted to JPEG (macOS `sips`) and assembled into one PDF: about 4 MB,
small enough for upload forms with a ~5 MB limit, visually close to vector.
A vector print is made first only to check page count and the 16:9 ratio.

    python3 portfolio/build.py
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
DECK = HERE / "deck.html"
OUT = HERE / "MyLagrangePoints.pdf"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
BASE = [CHROME, "--headless", "--no-first-run", "--no-default-browser-check",
        "--disable-background-networking", "--disable-sync", "--disable-extensions"]
SCALE, JPEG_QUALITY = 1.5, 72


def chrome(scratch: Path, name: str, *args: str) -> None:
    subprocess.run(BASE + [f"--user-data-dir={scratch}/{name}", "--virtual-time-budget=5000", *args],
                   check=True, capture_output=True, timeout=180)


def check(scratch: Path, slides: int) -> None:
    candidate = scratch / "deck.pdf"
    chrome(scratch, "full", "--no-pdf-header-footer", f"--print-to-pdf={candidate}", DECK.as_uri())
    raw = candidate.read_bytes()
    pages = len(re.findall(rb"/Type\s*/Page[^s]", raw))
    box = re.search(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]", raw)
    w, h = float(box[1]), float(box[2])
    if pages != slides or abs(w / h - 16 / 9) > 0.002:
        raise SystemExit(f"expected {slides} pages at 16:9, got {pages} at {w}x{h}")



def render(scratch: Path, slides: int) -> None:
    html = DECK.read_text(encoding="utf-8")
    imgs = []
    for n in range(1, slides + 1):
        one = HERE / f"_page{n}.html"
        one.write_text(html.replace("</style>", f"section.slide{{display:none}}section.slide:nth-of-type({n}){{display:block}}</style>", 1), encoding="utf-8")
        png, jpg = scratch / f"p{n}.png", scratch / f"p{n}.jpg"
        try:
            chrome(scratch, f"shot{n}", "--hide-scrollbars", "--window-size=1600,900",
                   f"--force-device-scale-factor={SCALE}", f"--screenshot={png}", one.as_uri())
        finally:
            one.unlink()
        subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", str(JPEG_QUALITY), str(png), "--out", str(jpg)],
                       check=True, capture_output=True)
        imgs.append(f'<img src="{jpg.name}">')
    pages = scratch / "pages.html"
    pages.write_text('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>MyLagrangePoints · Ke (Mark) Ma</title><style>@page{size:1600px 900px;margin:0}html,body{margin:0}'
                     'img{display:block;width:1600px;height:900px;break-after:page}img:last-child{break-after:auto}</style></head>'
                     f'<body>{"".join(imgs)}</body></html>', encoding="utf-8")
    chrome(scratch, "assemble", "--no-pdf-header-footer", f"--print-to-pdf={OUT}", pages.as_uri())
    print(f"{OUT.name}: {slides} pages, {OUT.stat().st_size // 1024} KB")


def main() -> None:
    subprocess.run([sys.executable, str(HERE / "deck_src.py")], check=True)
    slides = DECK.read_text(encoding="utf-8").count('<section class="slide')
    with tempfile.TemporaryDirectory(prefix="mlp-pdf-") as tmp:
        scratch = Path(tmp)
        check(scratch, slides)
        render(scratch, slides)


if __name__ == "__main__":
    main()
