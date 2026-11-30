#!/usr/bin/env python3
"""Small dependency-free policy scan for the zero-network RC runtime."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_IMPORT_ROOTS = {"urllib", "http", "requests", "aiohttp", "httpx", "ftplib"}
LOCAL_SOCKET_MODULES = {
    "src/mqelite/codex/history.py",
    "src/mqelite/codex/transport.py",
}


def main() -> int:
    failures: list[str] = []
    for path in sorted((ROOT / "src").rglob("*.py")):
        relative = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=relative)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name.split(".", 1)[0] for alias in node.names]
                if FORBIDDEN_IMPORT_ROOTS.intersection(names):
                    failures.append(f"{relative}: forbidden network client import")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".", 1)[0] in FORBIDDEN_IMPORT_ROOTS:
                    failures.append(f"{relative}: forbidden network client import")
            elif isinstance(node, ast.Call):
                name = node.func.id if isinstance(node.func, ast.Name) else None
                if name in {"eval", "exec"}:
                    failures.append(f"{relative}: dynamic code execution")
                for keyword in node.keywords:
                    if keyword.arg == "shell" and isinstance(keyword.value, ast.Constant) and keyword.value.value is True:
                        failures.append(f"{relative}: subprocess shell=True")
        if "socket" in path.read_text(encoding="utf-8") and relative not in LOCAL_SOCKET_MODULES:
            failures.append(f"{relative}: socket use outside the local Codex transport")
    if failures:
        for failure in failures:
            print(failure)
        return 1
    print("security_policy_scan=clean")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
