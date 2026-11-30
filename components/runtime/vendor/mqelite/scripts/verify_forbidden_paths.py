#!/usr/bin/env python3
"""Fail if publishable repository text contains forbidden private path markers."""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess


DEFAULT_MARKERS = (
    "/" + "Users" + "/",
    "Codex" + "Space/",
    "Claw" + "Space/",
    ".codex" + "-homes/",
    ".open" + "claw/",
)


def tracked_files(repo: Path) -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=repo,
        check=True,
        stdout=subprocess.PIPE,
    )
    return [repo / raw.decode("utf-8") for raw in result.stdout.split(b"\0") if raw]


def violations(repo: Path, markers: tuple[str, ...]) -> list[str]:
    found: list[str] = []
    for path in tracked_files(repo):
        if not path.exists():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        relative = path.relative_to(repo).as_posix()
        for marker in markers:
            if marker in text:
                found.append(f"{relative}: forbidden marker {marker!r}")
    return found


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--marker", action="append", default=[])
    args = parser.parse_args()
    repo = args.repo.resolve(strict=True)
    markers = tuple(args.marker) or DEFAULT_MARKERS
    found = violations(repo, markers)
    if found:
        for line in found:
            print(line)
        return 1
    print("forbidden_path_scan=clean")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
