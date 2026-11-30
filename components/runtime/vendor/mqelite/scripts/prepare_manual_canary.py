#!/usr/bin/env python3
"""Prepare an isolated manual-only MQElite canary without runtime integration."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import secrets
import stat
import sys

try:
    from scripts.bootstrap_production_root import render_persona_config
except ModuleNotFoundError:
    from bootstrap_production_root import render_persona_config


PERSONA_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-")
MARKER_SCHEMA = "mqelite.manual-canary.v1"


class ManualCanaryError(ValueError):
    """A content-safe manual-canary precondition or state mismatch."""


def _persona(value: str) -> str:
    if not value or len(value) > 64 or value[0] == "-" or value[-1] == "-":
        raise ManualCanaryError("persona identifier is invalid")
    if any(character not in PERSONA_CHARS for character in value):
        raise ManualCanaryError("persona identifier is invalid")
    return value


def _absolute(path: Path, label: str) -> Path:
    if not path.is_absolute():
        raise ManualCanaryError(f"{label} must be absolute")
    return path


def _safe_private_directory(path: Path, label: str) -> None:
    try:
        metadata = path.lstat()
    except FileNotFoundError as exc:
        raise ManualCanaryError(f"{label} is unavailable") from exc
    if (
        stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISDIR(metadata.st_mode)
        or stat.S_IMODE(metadata.st_mode) & 0o077
    ):
        raise ManualCanaryError(f"{label} is not a private directory")


def _safe_directory(path: Path, label: str) -> None:
    try:
        metadata = path.lstat()
    except FileNotFoundError as exc:
        raise ManualCanaryError(f"{label} is unavailable") from exc
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
        raise ManualCanaryError(f"{label} is not a real directory")


def _private_file(path: Path, label: str) -> bytes:
    try:
        metadata = path.lstat()
    except FileNotFoundError as exc:
        raise ManualCanaryError(f"{label} is unavailable") from exc
    if (
        stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISREG(metadata.st_mode)
        or stat.S_IMODE(metadata.st_mode) & 0o077
    ):
        raise ManualCanaryError(f"{label} is not a private regular file")
    return path.read_bytes()


def _create_private(path: Path, payload: bytes) -> None:
    descriptor = os.open(
        path,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
        0o600,
    )
    try:
        os.write(descriptor, payload)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _marker(persona: str) -> bytes:
    return (
        json.dumps(
            {
                "schema_version": MARKER_SCHEMA,
                "persona_id": persona,
                "mode": "manual-only",
                "created_layers": ["config", "data-root", "digest-key"],
                "integration_layers_created": [],
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        + "\n"
    ).encode("utf-8")


def _config(
    *, root: Path, persona: str, app_endpoint: Path, history_endpoint: Path
) -> bytes:
    return render_persona_config(
        root=root,
        persona=persona,
        app_endpoint=app_endpoint,
        history_endpoint=history_endpoint,
    ).encode("utf-8")


def inspect(
    *, root: Path, persona: str, app_endpoint: Path, history_endpoint: Path
) -> bool:
    """Return whether an existing root exactly matches the manual canary."""
    if not root.exists() and not root.is_symlink():
        _safe_directory(root.parent, "manual canary parent")
        return False
    _safe_private_directory(root, "manual canary root")
    _safe_private_directory(root / "data", "manual canary data root")
    _safe_private_directory(root / "secrets", "manual canary secrets root")
    if _private_file(root / "CANARY.json", "manual canary marker") != _marker(persona):
        raise ManualCanaryError("manual canary marker conflicts with requested state")
    if _private_file(root / "config.toml", "manual canary config") != _config(
        root=root,
        persona=persona,
        app_endpoint=app_endpoint,
        history_endpoint=history_endpoint,
    ):
        raise ManualCanaryError("manual canary config conflicts with requested state")
    key = _private_file(
        root / "secrets" / f"{persona}.digest-key.bin",
        "manual canary digest key",
    )
    if len(key) < 32 or len(key) > 64:
        raise ManualCanaryError("manual canary digest key has an invalid size")
    for forbidden in ("fleet", "integrations", "skills"):
        candidate = root / forbidden
        if candidate.exists() or candidate.is_symlink():
            raise ManualCanaryError("manual canary contains a forbidden integration layer")
    return True


def apply(
    *, root: Path, persona: str, app_endpoint: Path, history_endpoint: Path
) -> None:
    """Atomically create a new canary, or verify an exact existing one."""
    if inspect(
        root=root,
        persona=persona,
        app_endpoint=app_endpoint,
        history_endpoint=history_endpoint,
    ):
        return
    _safe_directory(root.parent, "manual canary parent")
    try:
        root.mkdir(mode=0o700)
    except FileExistsError as exc:
        raise ManualCanaryError("manual canary root appeared during creation") from exc
    # Deliberately leave a failed partial root for inspection. A later run will
    # reject it rather than guessing which files are safe to replace or remove.
    (root / "data").mkdir(mode=0o700)
    (root / "secrets").mkdir(mode=0o700)
    _create_private(root / "CANARY.json", _marker(persona))
    _create_private(
        root / "secrets" / f"{persona}.digest-key.bin",
        secrets.token_bytes(32),
    )
    _create_private(
        root / "config.toml",
        _config(
            root=root,
            persona=persona,
            app_endpoint=app_endpoint,
            history_endpoint=history_endpoint,
        ),
    )
    if not inspect(
        root=root,
        persona=persona,
        app_endpoint=app_endpoint,
        history_endpoint=history_endpoint,
    ):
        raise ManualCanaryError("manual canary did not reach complete state")


def _report(*, complete: bool, applied: bool, changed: bool, persona: str) -> None:
    print(
        json.dumps(
            {
                "manual_canary": "complete" if complete else "ready-to-create",
                "applied": applied,
                "changed": changed,
                "persona_id": persona,
                "fleet_modified": False,
                "codex_config_modified": False,
                "skill_tree_modified": False,
                "scheduler_modified": False,
                "first_write_performed": False,
                "processes_reloaded": False,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--persona", required=True)
    parser.add_argument("--app-endpoint", required=True, type=Path)
    parser.add_argument("--history-endpoint", required=True, type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    try:
        persona = _persona(args.persona)
        root = _absolute(args.root, "manual canary root")
        app_endpoint = _absolute(args.app_endpoint, "app-server endpoint")
        history_endpoint = _absolute(args.history_endpoint, "Router history endpoint")
        complete = inspect(
            root=root,
            persona=persona,
            app_endpoint=app_endpoint,
            history_endpoint=history_endpoint,
        )
        changed = False
        if args.apply and not complete:
            apply(
                root=root,
                persona=persona,
                app_endpoint=app_endpoint,
                history_endpoint=history_endpoint,
            )
            complete = True
            changed = True
        _report(
            complete=complete,
            applied=args.apply,
            changed=changed,
            persona=persona,
        )
        return 0
    except (ManualCanaryError, OSError, ValueError):
        print("prepare_manual_canary=failed", file=sys.stderr)
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
