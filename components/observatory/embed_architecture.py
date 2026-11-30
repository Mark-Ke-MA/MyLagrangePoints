#!/usr/bin/env python3
"""Refresh the static diagrams and downloads from their editable SVG sources."""
import base64
from pathlib import Path
import re


def embed(root: Path) -> None:
    page = root / "web/index.html"
    html = page.read_text()
    for identity, filename in [("architecture", "system-map.svg"), ("system", "system-workspace.svg"), ("pathway", "pathway-workspace.svg"), ("coding", "coding-workspace.svg"), ("research", "research-workspace.svg")]:
        drawing = "data:image/svg+xml;base64," + base64.b64encode((root / "web" / filename).read_bytes()).decode()
        html = re.sub(r'(id="' + identity + r'-(?:map|download)" (?:src|href)=")[^"]*',
                      lambda match: match[1] + drawing, html)
    page.write_text(html)
    # Standalone pages have one root SVG, which may contain nested SVG viewports.
    for identity, filename in [("pathway", "pathway-workspace"), ("coding", "coding-workspace"), ("research", "research-workspace")]:
        standalone = root / f"web/{filename}.html"
        drawing = (root / f"web/{filename}.svg").read_text()
        standalone.write_text(re.sub(r"<svg\b[\s\S]*</svg>",
                                     lambda _: drawing, standalone.read_text()))


if __name__ == "__main__":
    embed(Path(__file__).resolve().parent)
