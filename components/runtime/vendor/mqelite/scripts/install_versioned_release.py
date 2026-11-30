#!/usr/bin/env python3
"""Install one reviewed release into an existing MQElite root without activation."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

try:
    from scripts.bootstrap_production_root import (
        _directory,
        _regular,
        _run,
        _version,
        release_label,
        verify_artifacts,
    )
except ModuleNotFoundError:
    from bootstrap_production_root import (
        _directory,
        _regular,
        _run,
        _version,
        release_label,
        verify_artifacts,
    )


def install(*, root: Path, project: Path, artifacts: Path, python: Path) -> tuple[str, str]:
    for path in (root, project, artifacts, python):
        if not path.is_absolute():
            raise ValueError("all release installation paths must be absolute")
    _directory(root, "production root")
    if root.is_symlink() or os.stat(root).st_mode & 0o077:
        raise ValueError("production root is unsafe")
    for name in ("releases", "runtime"):
        _directory(root / name, name)
    python = python.resolve(strict=True)
    _regular(python, "Python executable")
    if not os.access(python, os.X_OK):
        raise ValueError("Python executable is not executable")

    version = _version(project)
    release = release_label(version)
    commit, release_artifacts = verify_artifacts(project, artifacts, version)
    release_dir = root / "releases" / release
    runtime = root / "runtime" / release
    if release_dir.exists() or release_dir.is_symlink() or runtime.exists() or runtime.is_symlink():
        raise ValueError("versioned release or runtime already exists")

    release_dir.mkdir(mode=0o700)
    os.chmod(release_dir, 0o700)
    for source in release_artifacts:
        target = release_dir / source.name
        shutil.copyfile(source, target)
        os.chmod(target, 0o600)

    _run([str(python), "-m", "venv", str(runtime)])
    wheel = release_dir / f"mqelite-{version}-py3-none-any.whl"
    _run(
        [
            str(runtime / "bin" / "python"),
            "-m",
            "pip",
            "install",
            "--no-index",
            "--no-deps",
            str(wheel),
        ]
    )
    completed = _run([str(runtime / "bin" / "python"), "-m", "mqelite.cli", "--version"])
    if completed.stdout.decode().strip() != f"mqelite {version}":
        raise ValueError("installed runtime version mismatch")
    marker = runtime / ".mqelite-runtime.json"
    marker.write_text(
        json.dumps(
            {"schema_version": "mqelite.runtime.v1", "version": version, "release": release, "git_commit": commit},
            sort_keys=True,
            separators=(",", ":"),
        )
        + "\n",
        encoding="utf-8",
    )
    os.chmod(marker, 0o600)
    return version, release


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--project-source", type=Path, required=True)
    parser.add_argument("--artifacts", type=Path, required=True)
    parser.add_argument("--python", type=Path, required=True)
    args = parser.parse_args()
    try:
        version, release = install(
            root=args.root,
            project=args.project_source,
            artifacts=args.artifacts,
            python=args.python,
        )
    except (ValueError, OSError, subprocess.SubprocessError, KeyError, TypeError, json.JSONDecodeError):
        print("versioned_release_install=failed", file=sys.stderr)
        return 4
    print(f"versioned_release_install=complete version={version} release={release}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
