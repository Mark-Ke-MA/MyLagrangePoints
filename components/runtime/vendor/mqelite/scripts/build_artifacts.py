#!/usr/bin/env python3
"""Build reproducible pure-Python wheel/sdist without downloading tooling."""

from __future__ import annotations

import argparse
import base64
import csv
import gzip
import hashlib
import io
import json
import os
import subprocess
import tarfile
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
DIST = "mqelite"


def digest(payload: bytes) -> tuple[str, int]:
    value = base64.urlsafe_b64encode(hashlib.sha256(payload).digest()).decode().rstrip("=")
    return f"sha256={value}", len(payload)


def wheel_files() -> dict[str, bytes]:
    files = {
        path.relative_to(ROOT / "src").as_posix(): path.read_bytes()
        for path in sorted((ROOT / "src" / "mqelite").rglob("*.py"))
    }
    dist_info = f"{DIST}-{VERSION}.dist-info"
    files[f"{dist_info}/METADATA"] = (
        "Metadata-Version: 2.3\n"
        "Name: mqelite\n"
        f"Version: {VERSION}\n"
        "Summary: Deterministic local conversation archive and bounded recall\n"
        "License-Expression: MIT\n"
        "Requires-Python: >=3.11\n\n"
    ).encode()
    files[f"{dist_info}/WHEEL"] = b"Wheel-Version: 1.0\nGenerator: mqelite-stdlib-builder\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    files[f"{dist_info}/entry_points.txt"] = (
        b"[console_scripts]\n"
        b"mqelite = mqelite.cli:main\n"
        b"mqelite-run-all = mqelite.fleet:main\n"
    )
    return files


def build_wheel(output: Path) -> None:
    files = wheel_files()
    dist_info = f"{DIST}-{VERSION}.dist-info"
    rows: list[tuple[str, str, str]] = []
    for name, payload in files.items():
        hash_value, size = digest(payload)
        rows.append((name, hash_value, str(size)))
    record_name = f"{dist_info}/RECORD"
    record = io.StringIO()
    writer = csv.writer(record, lineterminator="\n")
    writer.writerows(rows)
    writer.writerow((record_name, "", ""))
    files[record_name] = record.getvalue().encode()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, files[name])


def tracked_files() -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, check=True, text=True, stdout=subprocess.PIPE
    )
    return [ROOT / line for line in result.stdout.splitlines() if line]


def build_sdist(output: Path) -> None:
    raw = io.BytesIO()
    prefix = f"{DIST}-{VERSION}"
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as archive:
        for path in tracked_files():
            payload = path.read_bytes()
            info = tarfile.TarInfo(f"{prefix}/{path.relative_to(ROOT).as_posix()}")
            info.size = len(payload)
            info.mtime = 0
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.mode = 0o644
            archive.addfile(info, io.BytesIO(payload))
    with output.open("wb") as destination:
        with gzip.GzipFile(filename="", mode="wb", fileobj=destination, mtime=0, compresslevel=9) as compressed:
            compressed.write(raw.getvalue())


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.output.is_absolute() or args.output.is_symlink():
        raise SystemExit("output must be an explicit absolute non-symlink directory")
    args.output.mkdir(mode=0o700, parents=True, exist_ok=True)
    wheel = args.output / f"{DIST}-{VERSION}-py3-none-any.whl"
    sdist = args.output / f"{DIST}-{VERSION}.tar.gz"
    build_wheel(wheel)
    build_sdist(sdist)
    manifest = {
        "schema_version": "mqelite.artifacts.v1",
        "git_commit": subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, check=True, text=True, stdout=subprocess.PIPE
        ).stdout.strip(),
        "artifacts": [
            {"name": path.name, "size": path.stat().st_size, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            for path in (wheel, sdist)
        ],
    }
    manifest_path = args.output / "SHA256SUMS.json"
    manifest_path.write_text(json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n")
    for path in (wheel, sdist, manifest_path):
        os.chmod(path, 0o600)
    print("artifact_build=complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
