"""Strict multi-persona orchestration for one installed MQElite release."""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import secrets
from dataclasses import dataclass
from pathlib import Path
import stat
import subprocess
import sys
import tomllib
from typing import Iterable

from mqelite.config import load_config
from mqelite.errors import StorageError, ValidationError
from mqelite.storage.layout import FILE_MODE, PERSONA_ID
from mqelite.storage.atomic import fsync_directory


FLEET_SCHEMA_VERSION = "mqelite.fleet.v1"
RESULT_SCHEMA_VERSION = "mqelite.fleet-result.v1"
MAX_MANIFEST_BYTES = 256 * 1024
MAX_PERSONAS = 32


@dataclass(frozen=True, slots=True)
class FleetPersona:
    persona_id: str
    config: Path
    enabled: bool


@dataclass(frozen=True, slots=True)
class FleetConfig:
    lock_path: Path
    personas: tuple[FleetPersona, ...]

    @property
    def enabled(self) -> tuple[FleetPersona, ...]:
        return tuple(item for item in self.personas if item.enabled)


def _absolute_path(value: object, field: str) -> Path:
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be a string path")
    path = Path(value)
    if not path.is_absolute():
        raise ValidationError(f"{field} must be an absolute path")
    return path


def _read_regular_private(path: Path) -> bytes:
    try:
        metadata = path.lstat()
    except FileNotFoundError as exc:
        raise StorageError("fleet manifest is unavailable") from exc
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
        raise StorageError("fleet manifest must be a regular non-symlink file")
    if stat.S_IMODE(metadata.st_mode) & 0o077:
        raise StorageError("fleet manifest permissions are too broad")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        raw = os.read(descriptor, MAX_MANIFEST_BYTES + 1)
    finally:
        os.close(descriptor)
    if len(raw) > MAX_MANIFEST_BYTES:
        raise ValidationError("fleet manifest exceeds the size limit")
    return raw


def load_fleet(path: Path) -> FleetConfig:
    if not path.is_absolute():
        raise ValidationError("fleet manifest path must be absolute")
    try:
        value = tomllib.loads(_read_regular_private(path).decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ValidationError("fleet manifest is not valid UTF-8 TOML") from exc
    if not isinstance(value, dict) or set(value) != {"schema_version", "lock_path", "personas"}:
        raise ValidationError("fleet manifest fields do not match the supported schema")
    if value["schema_version"] != FLEET_SCHEMA_VERSION:
        raise ValidationError("fleet manifest schema_version mismatch")
    lock_path = _absolute_path(value["lock_path"], "fleet lock_path")
    if lock_path.parent != path.parent:
        raise ValidationError("fleet lock must be beside the fleet manifest")
    entries = value["personas"]
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_PERSONAS:
        raise ValidationError("fleet personas must be a bounded non-empty array")
    personas: list[FleetPersona] = []
    seen_ids: set[str] = set()
    seen_configs: set[Path] = set()
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"persona_id", "config", "enabled"}:
            raise ValidationError("fleet persona fields do not match the supported schema")
        persona_id = entry["persona_id"]
        if not isinstance(persona_id, str) or PERSONA_ID.fullmatch(persona_id) is None:
            raise ValidationError("fleet persona_id is invalid")
        config_path = _absolute_path(entry["config"], "fleet persona config")
        enabled = entry["enabled"]
        if not isinstance(enabled, bool):
            raise ValidationError("fleet persona enabled must be boolean")
        if persona_id in seen_ids or config_path in seen_configs:
            raise ValidationError("fleet persona or config is duplicated")
        try:
            config_metadata = config_path.lstat()
        except FileNotFoundError as exc:
            raise StorageError("fleet persona config is unavailable") from exc
        if (
            stat.S_ISLNK(config_metadata.st_mode)
            or not stat.S_ISREG(config_metadata.st_mode)
            or stat.S_IMODE(config_metadata.st_mode) & 0o077
        ):
            raise StorageError("fleet persona config is not a private regular file")
        config = load_config(config_path)
        if config.persona_id != persona_id:
            raise ValidationError("fleet persona does not match its config")
        seen_ids.add(persona_id)
        seen_configs.add(config_path)
        personas.append(FleetPersona(persona_id, config_path, enabled))
    if not any(item.enabled for item in personas):
        raise ValidationError("fleet must enable at least one persona")
    return FleetConfig(lock_path, tuple(personas))


class FleetBusy(RuntimeError):
    """Another fleet run owns the global scheduler lock."""


class FleetLock:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.descriptor: int | None = None

    def __enter__(self) -> "FleetLock":
        parent = self.path.parent
        if parent.is_symlink() or not parent.is_dir():
            raise StorageError("fleet lock parent is unavailable or unsafe")
        if stat.S_IMODE(parent.stat().st_mode) & 0o077:
            raise StorageError("fleet lock parent permissions are too broad")
        if self.path.exists() or self.path.is_symlink():
            metadata = self.path.lstat()
            if (
                stat.S_ISLNK(metadata.st_mode)
                or not stat.S_ISREG(metadata.st_mode)
                or metadata.st_nlink != 1
                or stat.S_IMODE(metadata.st_mode) & 0o077
            ):
                raise StorageError("fleet lock path is unsafe")
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(self.path, flags, FILE_MODE)
        os.chmod(self.path, FILE_MODE)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            os.close(descriptor)
            raise FleetBusy("fleet scheduler is already running") from exc
        self.descriptor = descriptor
        return self

    def __exit__(self, *_exc: object) -> None:
        if self.descriptor is not None:
            fcntl.flock(self.descriptor, fcntl.LOCK_UN)
            os.close(self.descriptor)
            self.descriptor = None


def _command(persona: FleetPersona, operation: str, *, closed_days: int, dry_run: bool) -> list[str]:
    base = [sys.executable, "-m", "mqelite.cli"]
    if operation == "doctor":
        return [*base, "doctor", "--config", str(persona.config), "--json"]
    if operation == "status":
        return [*base, "status", "--config", str(persona.config), "--json"]
    if operation == "index":
        return [*base, "index", "rebuild", "--config", str(persona.config), "--json"]
    if operation == "reconcile":
        command = [
            *base,
            "reconcile",
            "--closed-days",
            str(closed_days),
            "--config",
            str(persona.config),
            "--json",
        ]
        if dry_run:
            command.append("--dry-run")
        return command
    if operation == "archive":
        return [*base, "archive", "maintain", "--config", str(persona.config), "--json"]
    raise ValidationError("fleet operation is unsupported")


def _safe_environment() -> dict[str, str]:
    allowed = ("HOME", "LANG", "LC_ALL", "PATH", "TMPDIR")
    return {name: os.environ[name] for name in allowed if name in os.environ}


def _run_step(persona: FleetPersona, operation: str, *, closed_days: int, dry_run: bool) -> dict[str, object]:
    try:
        completed = subprocess.run(
            _command(persona, operation, closed_days=closed_days, dry_run=dry_run),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_safe_environment(),
            timeout=30 * 60,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"step": operation, "exit_code": 4, "timed_out": True}
    return {
        "step": operation,
        "exit_code": completed.returncode,
        "stdout_bytes": len(completed.stdout),
        "stderr_bytes": len(completed.stderr),
    }


def run_fleet(
    fleet: FleetConfig,
    *,
    operation: str,
    closed_days: int = 3,
    dry_run: bool = False,
) -> tuple[dict[str, object], int]:
    if not 1 <= closed_days <= 30:
        raise ValidationError("fleet closed_days is outside the supported range")
    if dry_run and operation not in {"reconcile", "daily"}:
        raise ValidationError("fleet dry_run is supported only for reconcile or daily")
    results: list[dict[str, object]] = []
    with FleetLock(fleet.lock_path):
        for persona in fleet.enabled:
            steps: list[dict[str, object]] = []
            sequence: Iterable[str]
            if operation == "daily":
                sequence = ("reconcile",) if dry_run else ("reconcile", "index", "archive")
            else:
                sequence = (operation,)
            for step in sequence:
                result = _run_step(
                    persona,
                    step,
                    closed_days=closed_days,
                    dry_run=dry_run,
                )
                steps.append(result)
                if result["exit_code"] != 0:
                    break
            results.append({"persona_id": persona.persona_id, "steps": steps})
    failures = sum(
        1
        for item in results
        if any(step["exit_code"] != 0 for step in item["steps"])
    )
    response: dict[str, object] = {
        "schema_version": RESULT_SCHEMA_VERSION,
        "operation": operation,
        "dry_run": dry_run,
        "persona_count": len(results),
        "failure_count": failures,
        "result": "pass" if failures == 0 else "partial_failure",
        "personas": results,
    }
    return response, 0 if failures == 0 else 4


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mqelite-run-all")
    parser.add_argument("operation", choices=("doctor", "status", "reconcile", "index", "daily"))
    parser.add_argument("--fleet", type=Path, required=True)
    parser.add_argument("--closed-days", type=int, default=3)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--result-out", type=Path)
    return parser


def _write_result(path: Path, value: dict[str, object]) -> None:
    if not path.is_absolute():
        raise ValidationError("result path must be absolute")
    parent = path.parent
    if parent.is_symlink() or not parent.is_dir() or stat.S_IMODE(parent.stat().st_mode) & 0o077:
        raise StorageError("result directory is unavailable or unsafe")
    if path.exists() or path.is_symlink():
        metadata = path.lstat()
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise StorageError("result path is unsafe")
    payload = (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()
    temporary = parent / f".{path.name}.tmp-{secrets.token_hex(8)}"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(temporary, flags, FILE_MODE)
    try:
        os.write(descriptor, payload)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    os.replace(temporary, path)
    fsync_directory(parent)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        fleet = load_fleet(args.fleet)
        response, exit_code = run_fleet(
            fleet,
            operation=args.operation,
            closed_days=args.closed_days,
            dry_run=args.dry_run,
        )
        if args.result_out is not None:
            _write_result(args.result_out, response)
        print(json.dumps(response, sort_keys=True, separators=(",", ":")))
        return exit_code
    except FleetBusy:
        response = {"schema_version": RESULT_SCHEMA_VERSION, "result": "busy", "failure_count": 0}
        if args.result_out is not None:
            _write_result(args.result_out, response)
        print(json.dumps(response, sort_keys=True, separators=(",", ":")))
        return 0
    except (StorageError, ValidationError, OSError, subprocess.SubprocessError):
        response = {"schema_version": RESULT_SCHEMA_VERSION, "result": "failed", "failure_count": 1}
        try:
            if args.result_out is not None:
                _write_result(args.result_out, response)
        except (StorageError, ValidationError, OSError):
            pass
        print(json.dumps(response, sort_keys=True, separators=(",", ":")))
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
