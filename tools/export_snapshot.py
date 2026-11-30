#!/usr/bin/env python3
"""Export a sanitised snapshot of the live system into this repository.

The export is driven by a private JSON config that never enters the repo.
It lists, per component, where the live source is, which files to take
(include globs) and which to leave out (exclude globs), plus an ordered list
of text replacements that turn private names into public ones. The same
replacements are applied to file and directory names.

    python3 tools/export_snapshot.py --config PRIVATE.json --dest components
    python3 tools/export_snapshot.py --config PRIVATE.json --dest components --only router

Config shape:

    {
      "components": {
        "router": {
          "src": "/abs/path/to/live/router",
          "include": ["cmd/**", "internal/**", "go.mod", "go.sum"],
          "exclude": ["internal/devicedeploy/**", "**/*_private.go"]
        }
      },
      "replacements": [
        {"from": "private_pkg", "to": "public_pkg"},
        {"from": "\\\\bAlice\\\\b", "to": "Owner", "regex": true}
      ]
    }

Each component's destination directory is wiped and rebuilt, so the export
is reproducible. After exporting, run the component tests and
tools/check_public.py before publishing.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

TEXT_SUFFIXES = {
    ".py", ".go", ".mod", ".sum", ".md", ".txt", ".json", ".toml", ".yaml", ".yml",
    ".js", ".mjs", ".css", ".html", ".svg", ".sh", ".command", ".cfg", ".ini", ".plist", "",
}


@dataclass(frozen=True)
class Replacement:
    pattern: re.Pattern[str]
    to: str

    def apply(self, text: str) -> tuple[str, int]:
        return self.pattern.subn(self.to, text)


def load_config(path: Path):
    cfg = json.loads(path.read_text(encoding="utf-8"))
    reps = []
    for item in cfg.get("replacements", []):
        pat = item["from"] if item.get("regex") else re.escape(item["from"])
        reps.append(Replacement(re.compile(pat), item["to"]))
    return cfg["components"], reps


def matches(rel: str, globs: list[str]) -> bool:
    p = PurePosixPath(rel)
    for g in globs:
        if p.match(g) or fnmatch.fnmatch(rel, g):
            return True
        # "dir/**" should match everything below dir
        if g.endswith("/**") and (rel == g[:-3] or rel.startswith(g[:-2])):
            return True
    return False


def rewrite(text: str, reps: list[Replacement], counter: dict[str, int]) -> str:
    for r in reps:
        text, n = r.apply(text)
        if n:
            counter[r.pattern.pattern] = counter.get(r.pattern.pattern, 0) + n
    return text


def export_component(name: str, spec: dict, dest_root: Path, reps: list[Replacement]) -> dict:
    src = Path(spec["src"]).expanduser()
    if not src.is_dir():
        raise SystemExit(f"{name}: source not found: {src}")
    dest = dest_root / spec.get("dest", name)
    if dest.exists():
        shutil.rmtree(dest)
    include = spec.get("include", ["**"])
    exclude = spec.get("exclude", []) + ["**/__pycache__/**", "**/.DS_Store", "**/*.pyc", "**/.cache/**", ".cache/**"]
    counter: dict[str, int] = {}
    copied = 0
    for path in sorted(src.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(src).as_posix()
        if not matches(rel, include) or matches(rel, exclude):
            continue
        out_rel = rewrite(rel, reps, {})
        out = dest / out_rel
        out.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix.lower() in TEXT_SUFFIXES:
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                shutil.copy2(path, out)
            else:
                out.write_text(rewrite(text, reps, counter), encoding="utf-8")
                shutil.copymode(path, out)
        else:
            shutil.copy2(path, out)
        copied += 1

    # Per-file structural edits for the public version (e.g. dropping a page).
    # Each edit is [regex, replacement, expected_min_count].
    for rel, edits in spec.get("edits", {}).items():
        target = dest / rel
        text = target.read_text(encoding="utf-8")
        for pattern, repl, *expect in edits:
            text, n = re.subn(pattern, repl, text, flags=re.S)
            if expect and n < expect[0]:
                raise SystemExit(f"{name}: edit on {rel} matched {n} < {expect[0]}: {pattern}")
        target.write_text(text, encoding="utf-8")

    # Public assets copied in from the repository (already sanitised).
    repo = Path(__file__).resolve().parents[1]
    for rel, source in spec.get("copy_in", {}).items():
        out = dest / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(repo / source, out)

    # Component's own build step, run inside the exported copy.
    for cmd in spec.get("post", []):
        subprocess.run(cmd, cwd=dest, check=True)
    return {"files": copied, "replacements": sum(counter.values())}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", type=Path, required=True, help="private export config (never commit)")
    ap.add_argument("--dest", type=Path, required=True, help="destination root, e.g. components")
    ap.add_argument("--only", action="append", help="export only these components")
    args = ap.parse_args()

    components, reps = load_config(args.config)
    for name, spec in components.items():
        if args.only and name not in args.only:
            continue
        stats = export_component(name, spec, args.dest, reps)
        print(f"{name:20} {stats['files']:5} files  {stats['replacements']:6} replacements")
    return 0


if __name__ == "__main__":
    sys.exit(main())
