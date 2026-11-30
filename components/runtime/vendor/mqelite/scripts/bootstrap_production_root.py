#!/usr/bin/env python3
"""Create a new, inert, versioned MQElite production root.

This is deliberately a first-install bootstrap. It never loads launchd, edits a
Codex config, starts MCP, or replaces an existing production root.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import plistlib
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tomllib
from pathlib import Path


PERSONA = re.compile(r"[a-z0-9](?:[a-z0-9_-]{0,62}[a-z0-9])?")


def _absolute(path: Path, label: str) -> Path:
    if not path.is_absolute():
        raise ValueError(f"{label} must be absolute")
    return path


def _regular(path: Path, label: str) -> None:
    metadata = path.lstat()
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
        raise ValueError(f"{label} must be a regular non-symlink file")


def _directory(path: Path, label: str) -> None:
    metadata = path.lstat()
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
        raise ValueError(f"{label} must be a non-symlink directory")


def _run(command: list[str], *, cwd: Path | None = None) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        command,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=15 * 60,
        check=True,
    )


def _version(project: Path) -> str:
    value = tomllib.loads((project / "pyproject.toml").read_text(encoding="utf-8"))
    version = value["project"]["version"]
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:rc[0-9]+)?", version):
        raise ValueError("project version is not supported")
    return version


def release_label(version: str) -> str:
    return "v" + re.sub(r"rc([0-9]+)$", r"-rc.\1", version)


def _git(project: Path, *arguments: str) -> str:
    return _run(["git", *arguments], cwd=project).stdout.decode("utf-8").strip()


def verify_artifacts(project: Path, artifacts: Path, version: str) -> tuple[str, tuple[Path, ...]]:
    _directory(project, "project source")
    _directory(artifacts, "artifact directory")
    if _git(project, "status", "--porcelain"):
        raise ValueError("project source must be clean")
    commit = _git(project, "rev-parse", "HEAD")
    manifest_path = artifacts / "SHA256SUMS.json"
    _regular(manifest_path, "artifact manifest")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("schema_version") != "mqelite.artifacts.v1" or manifest.get("git_commit") != commit:
        raise ValueError("artifact manifest does not match the source commit")
    expected = {f"mqelite-{version}-py3-none-any.whl", f"mqelite-{version}.tar.gz"}
    entries = manifest.get("artifacts")
    if not isinstance(entries, list) or {item.get("name") for item in entries if isinstance(item, dict)} != expected:
        raise ValueError("artifact manifest names do not match the release")
    paths: list[Path] = []
    for item in entries:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            raise ValueError("artifact manifest entry is invalid")
        path = artifacts / item["name"]
        _regular(path, "release artifact")
        payload = path.read_bytes()
        if len(payload) != item.get("size") or hashlib.sha256(payload).hexdigest() != item.get("sha256"):
            raise ValueError("release artifact digest mismatch")
        paths.append(path)
    return commit, (*paths, manifest_path)


def render_persona_config(
    *, root: Path, persona: str, app_endpoint: Path, history_endpoint: Path
) -> str:
    return f'''schema_version = "mqelite.config.v2"
persona_id = "{persona}"
timezone = "Europe/London"
day_boundary = "03:00"
hot_window_days = 30
reconcile_closed_days = 3
data_root = "{root / 'data'}"

[codex]
transport = "unix"
endpoint = "{app_endpoint}"
main_history_endpoint = "{history_endpoint}"
experimental_api = true

[recall]
default_max_chars = 10000
hard_max_chars = 24000
max_recent_days = 30
max_search_hits = 50

[security]
reject_symlinks = true
file_mode = "0600"
directory_mode = "0700"
digest_key_path = "{root / 'secrets' / (persona + '.digest-key.bin')}"
'''


def render_fleet(*, root: Path, persona: str) -> str:
    return f'''schema_version = "mqelite.fleet.v1"
lock_path = "{root / 'fleet' / 'scheduler.lock'}"

[[personas]]
persona_id = "{persona}"
config = "{root / 'configs' / (persona + '.toml')}"
enabled = true
'''


def render_launchd(*, root: Path, release: str) -> bytes:
    value = {
        "Label": "com.owner.mqelite.daily",
        "ProgramArguments": [
            str(root / "runtime" / release / "bin" / "python"),
            "-m",
            "mqelite.fleet",
            "daily",
            "--fleet",
            str(root / "fleet" / "fleet.toml"),
            "--closed-days",
            "3",
            "--result-out",
            str(root / "logs" / "last-daily-result.json"),
        ],
        "StartCalendarInterval": {"Hour": 3, "Minute": 10},
        "RunAtLoad": False,
        "ProcessType": "Background",
        "StandardOutPath": "/dev/null",
        "StandardErrorPath": "/dev/null",
    }
    return plistlib.dumps(value, fmt=plistlib.FMT_XML, sort_keys=True)


def render_mcp(*, root: Path, release: str, persona: str) -> str:
    return f'''# Review and merge into this persona's Codex config only when activation is approved.
[mcp_servers.mqelite]
enabled = false
required = false
command = "{root / 'runtime' / release / 'bin' / 'python'}"
args = ["-m", "mqelite.cli", "mcp", "serve", "--config", "{root / 'configs' / (persona + '.toml')}"]
startup_timeout_sec = 10
tool_timeout_sec = 60
default_tools_approval_mode = "auto"
'''


def _write_private(path: Path, payload: bytes) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        os.write(descriptor, payload)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def bootstrap(
    *,
    root: Path,
    project: Path,
    artifacts: Path,
    python: Path,
    persona: str,
    app_endpoint: Path,
    history_endpoint: Path,
) -> tuple[str, str]:
    for path, label in (
        (root, "root"),
        (project, "project source"),
        (artifacts, "artifact directory"),
        (python, "Python executable"),
        (app_endpoint, "app endpoint"),
        (history_endpoint, "history endpoint"),
    ):
        _absolute(path, label)
    if PERSONA.fullmatch(persona) is None:
        raise ValueError("persona identifier is invalid")
    python = python.resolve(strict=True)
    _regular(python, "Python executable")
    if not os.access(python, os.X_OK):
        raise ValueError("Python executable is not executable")
    _directory(root.parent, "root parent")
    if root.exists() or root.is_symlink():
        raise ValueError("production root already exists")
    version = _version(project)
    release = release_label(version)
    commit, release_artifacts = verify_artifacts(project, artifacts, version)
    staging = root.with_name(root.name + f".staging-{release}")
    if staging.exists() or staging.is_symlink():
        raise ValueError("production staging root already exists")

    staging.mkdir(mode=0o700)
    os.chmod(staging, 0o700)
    for name in (
        "releases", "runtime", "configs", "secrets", "data", "fleet",
        "integrations", "logs", "backups", "candidates",
    ):
        (staging / name).mkdir(mode=0o700)
    (staging / "integrations" / "launchd").mkdir(mode=0o700)
    (staging / "integrations" / "mcp").mkdir(mode=0o700)

    _run(["git", "clone", "--no-hardlinks", "--quiet", str(project), str(staging / "project")])
    if _git(staging / "project", "rev-parse", "HEAD") != commit:
        raise ValueError("cloned project commit mismatch")

    release_dir = staging / "releases" / release
    release_dir.mkdir(mode=0o700)
    copied: list[Path] = []
    for source in release_artifacts:
        target = release_dir / source.name
        shutil.copyfile(source, target)
        os.chmod(target, 0o600)
        copied.append(target)

    _write_private(staging / "secrets" / f"{persona}.digest-key.bin", secrets.token_bytes(32))
    _write_private(
        staging / "configs" / f"{persona}.toml",
        render_persona_config(
            root=root,
            persona=persona,
            app_endpoint=app_endpoint,
            history_endpoint=history_endpoint,
        ).encode(),
    )
    _write_private(staging / "fleet" / "fleet.toml", render_fleet(root=root, persona=persona).encode())
    _write_private(
        staging / "integrations" / "launchd" / "com.owner.mqelite.daily.plist.disabled",
        render_launchd(root=root, release=release),
    )
    _write_private(
        staging / "integrations" / "mcp" / f"{persona}.config.toml.disabled",
        render_mcp(root=root, release=release, persona=persona).encode(),
    )
    os.replace(staging, root)

    # Python virtual environments are not generally relocatable. Create the
    # runtime only after the metadata tree has reached its final absolute path.
    # INSTALL.json is the completion marker and is deliberately written last.
    runtime = root / "runtime" / release
    _run([str(python), "-m", "venv", str(runtime)])
    wheel = next(root / "releases" / release / path.name for path in copied if path.suffix == ".whl")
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
    _write_private(
        root / "INSTALL.json",
        json.dumps(
            {
                "schema_version": "mqelite.install.v1",
                "version": version,
                "release": release,
                "git_commit": commit,
                "persona": persona,
                "scheduler_installed": False,
                "mcp_enabled": False,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        + b"\n",
    )
    return version, release


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--project-source", type=Path, required=True)
    parser.add_argument("--artifacts", type=Path, required=True)
    parser.add_argument("--python", type=Path, required=True)
    parser.add_argument("--persona", required=True)
    parser.add_argument("--app-endpoint", type=Path, required=True)
    parser.add_argument("--history-endpoint", type=Path, required=True)
    args = parser.parse_args()
    try:
        version, release = bootstrap(
            root=args.root,
            project=args.project_source,
            artifacts=args.artifacts,
            python=args.python,
            persona=args.persona,
            app_endpoint=args.app_endpoint,
            history_endpoint=args.history_endpoint,
        )
    except (ValueError, OSError, subprocess.SubprocessError, KeyError, TypeError, json.JSONDecodeError):
        print("production_root_stage=failed", file=sys.stderr)
        return 4
    print(f"production_root_stage=complete version={version} release={release}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
