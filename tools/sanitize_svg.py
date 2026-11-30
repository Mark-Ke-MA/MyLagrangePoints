#!/usr/bin/env python3
"""Sanitise the observatory's diagram SVGs for publication.

* Every embedded <image> (portraits, room backgrounds) is removed. Portrait
  slots are filled with a letter avatar in the agent's colour.
* Text nodes whose whole content matches an entry in "exact" are replaced
  first (single letters, short labels), then the ordered "replace" list is
  applied to the whole file, including <title> and <desc>.
* "regex" holds ordered [pattern, replacement] layout edits, applied last
  (e.g. dropping an emptied slot and re-centring what sat beside it).
* "credit" ({"text", "creator", "rights", "source"}) signs the drawing: the
  footer line (id="art-credits") carries the visible text, added if absent,
  and a Dublin Core <metadata> block records creator, rights and source.
* With "opaque": true, translucent fills that only made sense over the removed
  background photo (the frosted-glass look) become solid.

    python3 tools/sanitize_svg.py --map PRIVATE_svg_map.json SRC.svg OUT.svg --agent coding

The map file is private: it names what is being replaced.

    {
      "exact":   {"A": "S", "private label": "系统"},
      "replace": [["Alice", "System"], ["private label", "main"]],
      "regex":   [["translate\\(144 275\\)", "translate(113 275)"]],
      "opaque":  true,
      "agents":  {"coding": {"letter": "C", "color": "#b22d3a"}}
    }
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

IMAGE = re.compile(r"<image\b[^>]*?(?:/>|>.*?</image>)", re.S)
TEXT_NODE = re.compile(r"(<(text|tspan)\b[^>]*>)([^<]*)(</\2>)")

# Portrait slots used by the observatory workspace diagrams: (x, y, size, radius, font size)
SLOTS = [(65, 88, 160, 24, 88)]


def avatar(x: int, y: int, size: int, radius: int, font: int, letter: str, color: str) -> str:
    cx, cy = x + size / 2, y + size / 2
    return (
        f'<g class="letter-avatar"><rect x="{x}" y="{y}" width="{size}" height="{size}" rx="{radius}" '
        f'fill="{color}"/><text x="{cx}" y="{cy}" text-anchor="middle" dominant-baseline="central" '
        f'style="font-family:-apple-system,Helvetica,Arial,sans-serif;font-weight:700;font-size:{font}px;fill:#ffffff" '
        f'fill="#ffffff">{letter}</text></g>'
    )


def sanitise(svg: str, mapping: dict, agent: str | None) -> tuple[str, int]:
    removed = 0

    def drop(m: re.Match[str]) -> str:
        nonlocal removed
        removed += 1
        tag = m.group(0)
        if agent:
            spec = mapping["agents"][agent]
            for x, y, size, radius, font in SLOTS:
                if f'x="{x}"' in tag and f'y="{y}"' in tag and f'width="{size}"' in tag:
                    return avatar(x, y, size, radius, font, spec["letter"], spec["color"])
        return ""

    svg = IMAGE.sub(drop, svg)
    exact = mapping.get("exact", {})
    svg = TEXT_NODE.sub(lambda m: m.group(1) + exact.get(m.group(3).strip(), m.group(3)) + m.group(4), svg)
    for old, new in mapping.get("replace", []):
        svg = svg.replace(old, new)
    for pattern, repl in mapping.get("regex", []):
        svg = re.sub(pattern, repl, svg, flags=re.S)
    if mapping.get("opaque"):
        svg = re.sub(r'\s(?:fill-opacity|stop-opacity)="\.\d+"', "", svg)
    svg = re.sub(r'\sdata-avatar-source="[^"]*"', "", svg)
    if "credit" in mapping:
        svg = sign(svg, mapping["credit"])
    return svg, removed


def sign(svg: str, credit: dict) -> str:
    esc = lambda t: t.replace("&", "&amp;").replace("<", "&lt;")
    footer = re.compile(r'(<text id="art-credits"[^>]*>)[^<]*(</text>)')
    if footer.search(svg):
        svg = footer.sub(lambda m: m.group(1) + esc(credit["text"]) + m.group(2), svg)
    else:
        _, h = (float(v) for v in re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg).groups())
        svg = re.sub(r"</svg>\s*$", f'<text id="art-credits" x="40" y="{h - 8:g}" text-anchor="start" '
                     f'style="font-size:12px;fill:#52665b;opacity:.58">{esc(credit["text"])}</text>\n</svg>\n', svg)
    meta = ('<metadata><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/"><rdf:Description>'
            f'<dc:creator>{esc(credit["creator"])}</dc:creator><dc:rights>{esc(credit["rights"])}</dc:rights>'
            f'<dc:source>{esc(credit["source"])}</dc:source></rdf:Description></rdf:RDF></metadata>')
    svg = re.sub(r"<metadata>.*?</metadata>", "", svg, flags=re.S)
    return re.sub(r"(<svg\b[^>]*>)", lambda m: m.group(1) + meta, svg, count=1)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--map", type=Path, required=True)
    ap.add_argument("--agent", help="agent whose letter avatar fills the portrait slots")
    ap.add_argument("src", type=Path)
    ap.add_argument("out", type=Path)
    args = ap.parse_args()
    mapping = json.loads(args.map.read_text(encoding="utf-8"))
    out, removed = sanitise(args.src.read_text(encoding="utf-8"), mapping, args.agent)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(out, encoding="utf-8")
    print(f"{args.out}: removed {removed} images, {len(out) // 1024} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
