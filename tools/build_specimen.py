#!/usr/bin/env python3
"""Copy the workspace protocol documents into specimen/, sanitised.

The private map lists which live files to take and the ordered text
replacements (names, paths, private project identifiers). Markdown links
whose target is not part of the specimen are turned into plain text, so the
specimen never links into files that were left out.

    python3 tools/build_specimen.py --map PRIVATE_specimen_map.json

Map shape:

    {
      "source_root": "/abs/path/to/live/CodexSpace",
      "files": {"system/WORKFLOW.md": "Private_X_System/WORKFLOW.md"},
      "link_targets": {"../Public_Handoff/README.md": "../shared/Public_Handoff.md"},
      "replace": [["Alice", "owner"]],
      "space_cjk": true
    }

Hand-written files in specimen/ (README.md, WALKTHROUGH.md, */TREE.md, */map.svg)
are left untouched.
"""

from __future__ import annotations

import argparse
import json
import posixpath
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SPECIMEN = REPO / "specimen"
LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
CJK = r"[\u3400-\u9fff]"
CODE_SPAN = re.compile(r"(`[^`]*`)")


def space_cjk(text: str) -> str:
    """Put a space between CJK characters and Latin letters, outside code."""
    out, fenced = [], False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        if not fenced:
            parts = CODE_SPAN.split(line)
            for i in range(0, len(parts), 2):
                parts[i] = re.sub(rf"({CJK})([A-Za-z])", r"\1 \2", parts[i])
                parts[i] = re.sub(rf"([A-Za-z])({CJK})", r"\1 \2", parts[i])
            line = "".join(parts)
        out.append(line)
    return "\n".join(out)


def relink(text: str, here: str, targets: dict[str, str], published: set[str]) -> str:
    def fix(m: re.Match[str]) -> str:
        label, target = m.group(1), m.group(2)
        if target.startswith(("http://", "https://", "#")):
            return m.group(0)
        path, _, anchor = target.partition("#")
        path = targets.get(path, path)
        resolved = posixpath.normpath(posixpath.join(posixpath.dirname(here), path))
        if resolved in published:
            return f"[{label}]({path}{'#' + anchor if anchor else ''})"
        return f"`{label}`" if not label.startswith("`") else label
    return LINK.sub(fix, text)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--map", type=Path, required=True)
    args = ap.parse_args()
    cfg = json.loads(args.map.read_text(encoding="utf-8"))
    root = Path(cfg["source_root"]).expanduser()
    published = set(cfg["files"]) | {"README.md", "WALKTHROUGH.md"}
    for out_rel, src_rel in cfg["files"].items():
        text = (root / src_rel).read_text(encoding="utf-8")
        for old, new in cfg["replace"]:
            text = text.replace(old, new)
        text = relink(text, out_rel, cfg.get("link_targets", {}), published)
        if cfg.get("space_cjk"):
            text = space_cjk(text)
        out = SPECIMEN / out_rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"specimen/{out_rel}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
