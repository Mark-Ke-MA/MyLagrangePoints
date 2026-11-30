#!/usr/bin/env python3
"""Pre-publication scanner for MyLagrangePoints.

Walks a directory tree and reports text that must not appear in a public
snapshot: absolute home paths, private network names, UUIDs, long hashes,
key-like strings, e-mail addresses, phone numbers, and any extra terms
listed in a private terms file that is never committed.

Exit status is 1 when anything is found, so it can gate a release.

    python3 tools/check_public.py .                      # built-in patterns
    python3 tools/check_public.py . --terms PRIVATE.txt  # plus private terms
    python3 tools/check_public.py . --summary            # counts per rule

The private terms file holds one term per line (case-insensitive, '#' starts
a comment). Keep it in the maintainer's private workspace, not in this repo.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

RULES: dict[str, re.Pattern[str]] = {
    "home-path": re.compile(r"/Users/[A-Za-z0-9._-]+|/home/[A-Za-z0-9._-]+"),
    "tailnet": re.compile(r"\b[\w-]+\.[\w-]+\.ts\.net\b|\b100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}\b"),
    "uuid": re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"),
    # 16+ hex chars containing at least one letter (pure decimal runs are timestamps)
    "long-hex": re.compile(r"\b(?=[0-9a-f]*[a-f])[0-9a-f]{16,}\b"),
    "key-like": re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|xox[abp]-[A-Za-z0-9-]{10,}|\d{8,10}:[A-Za-z0-9_-]{30,})\b"),
    "email": re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
    "cn-phone": re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
    "feishu-id": re.compile(r"\b(?:ou|oc|on|cli|om)_[0-9a-f]{16,}\b"),
}

SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv"}
BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".pdf", ".ico", ".otf", ".ttf", ".woff", ".woff2", ".zip", ".gz"}
MAX_BYTES = 20_000_000


def load_terms(path: Path | None) -> list[str]:
    if path is None:
        return []
    terms = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            terms.append(line)
    return terms


def iter_files(root: Path):
    for path in sorted(root.rglob("*")):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.is_file() and path.suffix.lower() not in BINARY_SUFFIXES and path.stat().st_size <= MAX_BYTES:
            yield path


def load_allowlist(path: Path | None):
    values = set()
    contexts = {}
    email_lines = {}
    if path is None:
        return values, contexts, email_lines
    for line in path.read_text(encoding="utf-8").splitlines():
        entry = line.strip()
        if not entry or entry.startswith("#"):
            continue
        filename, separator, rule = entry.partition("\t")
        if rule.startswith("email-line\t"):
            expected_line = json.loads(rule.split("\t", 1)[1])
            email, = RULES["email"].findall(expected_line)
            email_lines.setdefault(filename, {})[expected_line] = email
        elif separator:
            before, term, after = json.loads(rule)
            if not term or (filename == "*" and not (before or after)):
                raise ValueError(f"missing term or context for {filename}")
            contexts.setdefault(filename, []).append((before, term, after))
        else:
            values.add(entry.split("#", 1)[0].strip())
    return values, contexts, email_lines


def scan(root: Path, terms: list[str], contexts=None, email_lines=None):
    # ASCII terms match whole words (a short term never hits inside a longer word);
    # CJK terms match anywhere.
    parts = [rf"\b{re.escape(t)}\b" if t.isascii() else re.escape(t) for t in terms]
    term_rx = re.compile("|".join(parts), re.IGNORECASE) if parts else None
    contexts = contexts or {}
    for path in iter_files(root):
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        filename = path.relative_to(root).as_posix()
        allowed = (*contexts.get("*", ()), *contexts.get(filename, ()))
        remaining_email_lines = (email_lines or {}).get(filename, {}).copy()
        for lineno, line in enumerate(text.splitlines(), 1):
            for rule, rx in RULES.items():
                for m in rx.finditer(line):
                    if rule == "email" and remaining_email_lines.pop(line, None) == m.group():
                        continue
                    yield path, lineno, rule, m.group(0)
            if term_rx:
                for m in term_rx.finditer(line):
                    if any(m.group() == term and line.startswith(after, m.end())
                           and line.endswith(before, 0, m.start())
                           for before, term, after in allowed):
                        continue
                    yield path, lineno, "private-term", m.group(0)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("root", type=Path)
    ap.add_argument("--terms", type=Path, help="private terms file (never commit it)")
    ap.add_argument("--summary", action="store_true", help="print counts instead of every hit")
    ap.add_argument("--allow", type=Path, help="allowlist of synthetic values, approved phrases, and file-specific exceptions")
    args = ap.parse_args()

    allowed, contexts, email_lines = load_allowlist(args.allow)
    hits = [h for h in scan(args.root, load_terms(args.terms), contexts, email_lines) if h[3] not in allowed]

    if args.summary:
        by_rule = Counter(h[2] for h in hits)
        by_file = Counter(str(h[0].relative_to(args.root)) for h in hits)
        for rule, n in by_rule.most_common():
            print(f"{rule:14} {n}")
        print(f"\n{len(by_file)} files with hits; top 15:")
        for f, n in by_file.most_common(15):
            print(f"  {n:5}  {f}")
    else:
        for path, lineno, rule, match in hits:
            print(f"{path.relative_to(args.root)}:{lineno}: [{rule}] {match}")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
