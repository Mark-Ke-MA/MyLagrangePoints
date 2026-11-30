"""Strict persona-local configuration with relocatable explicit paths."""

from __future__ import annotations

import os
import stat
import tomllib
from dataclasses import dataclass
from datetime import time
from pathlib import Path
from typing import Any

from mqelite.errors import StorageError, ValidationError

CONFIG_SCHEMA_VERSION = "mqelite.config.v2"


def _exact_keys(value: dict[str, Any], required: set[str], context: str) -> None:
    if set(value) != required:
        raise ValidationError(f"{context} fields do not match the supported schema")


def _absolute_path(value: object, field: str) -> Path:
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be a string path")
    path = Path(value)
    if not path.is_absolute():
        raise ValidationError(f"{field} must be an absolute path")
    return path


def _positive_int(value: object, field: str, maximum: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1 or value > maximum:
        raise ValidationError(f"{field} is outside the supported range")
    return value


@dataclass(frozen=True, slots=True)
class CodexConfig:
    transport: str
    endpoint: Path
    main_history_endpoint: Path
    experimental_api: bool


@dataclass(frozen=True, slots=True)
class RecallConfig:
    default_max_chars: int
    hard_max_chars: int
    max_recent_days: int
    max_search_hits: int


@dataclass(frozen=True, slots=True)
class SecurityConfig:
    reject_symlinks: bool
    file_mode: str
    directory_mode: str
    digest_key_path: Path


@dataclass(frozen=True, slots=True)
class Config:
    persona_id: str
    timezone: str
    day_boundary: time
    hot_window_days: int
    reconcile_closed_days: int
    data_root: Path
    codex: CodexConfig
    recall: RecallConfig
    security: SecurityConfig
    schema_version: str = CONFIG_SCHEMA_VERSION


def parse_config(value: dict[str, Any]) -> Config:
    required = {
        "schema_version",
        "persona_id",
        "timezone",
        "day_boundary",
        "hot_window_days",
        "reconcile_closed_days",
        "data_root",
        "codex",
        "recall",
        "security",
    }
    _exact_keys(value, required, "config")
    if value["schema_version"] != CONFIG_SCHEMA_VERSION:
        raise ValidationError("config schema_version mismatch")
    persona_id = value["persona_id"]
    if not isinstance(persona_id, str) or not persona_id:
        raise ValidationError("config persona_id must be non-empty")
    timezone = value["timezone"]
    if not isinstance(timezone, str) or not timezone:
        raise ValidationError("config timezone must be non-empty")
    boundary_value = value["day_boundary"]
    if not isinstance(boundary_value, str):
        raise ValidationError("config day_boundary must be a string")
    try:
        boundary = time.fromisoformat(boundary_value)
    except ValueError as exc:
        raise ValidationError("config day_boundary is invalid") from exc
    if boundary.tzinfo is not None:
        raise ValidationError("config day_boundary must be local wall time")

    codex_value = value["codex"]
    recall_value = value["recall"]
    security_value = value["security"]
    if not all(isinstance(item, dict) for item in (codex_value, recall_value, security_value)):
        raise ValidationError("config sections must be tables")
    _exact_keys(
        codex_value,
        {"transport", "endpoint", "main_history_endpoint", "experimental_api"},
        "codex config",
    )
    _exact_keys(
        recall_value,
        {"default_max_chars", "hard_max_chars", "max_recent_days", "max_search_hits"},
        "recall config",
    )
    _exact_keys(
        security_value,
        {"reject_symlinks", "file_mode", "directory_mode", "digest_key_path"},
        "security config",
    )
    if codex_value["transport"] not in {"stdio", "unix"}:
        raise ValidationError("codex transport is unsupported")
    if not isinstance(codex_value["experimental_api"], bool) or not codex_value["experimental_api"]:
        raise ValidationError("Codex experimental API capability must be explicitly enabled")
    hard_max = _positive_int(recall_value["hard_max_chars"], "hard_max_chars", 100_000)
    default_max = _positive_int(recall_value["default_max_chars"], "default_max_chars", hard_max)
    if security_value["reject_symlinks"] is not True:
        raise ValidationError("reject_symlinks must remain enabled")
    if security_value["file_mode"] != "0600" or security_value["directory_mode"] != "0700":
        raise ValidationError("security modes must remain 0600/0700")
    return Config(
        schema_version=value["schema_version"],
        persona_id=persona_id,
        timezone=timezone,
        day_boundary=boundary,
        hot_window_days=_positive_int(value["hot_window_days"], "hot_window_days", 366),
        reconcile_closed_days=_positive_int(value["reconcile_closed_days"], "reconcile_closed_days", 30),
        data_root=_absolute_path(value["data_root"], "data_root"),
        codex=CodexConfig(
            codex_value["transport"],
            _absolute_path(codex_value["endpoint"], "codex endpoint"),
            _absolute_path(codex_value["main_history_endpoint"], "main history endpoint"),
            codex_value["experimental_api"],
        ),
        recall=RecallConfig(
            default_max,
            hard_max,
            _positive_int(recall_value["max_recent_days"], "max_recent_days", 366),
            _positive_int(recall_value["max_search_hits"], "max_search_hits", 100),
        ),
        security=SecurityConfig(
            True,
            "0600",
            "0700",
            _absolute_path(security_value["digest_key_path"], "digest_key_path"),
        ),
    )


def load_config(path: Path) -> Config:
    if not path.is_absolute():
        raise ValidationError("config path must be absolute")
    try:
        metadata = path.lstat()
    except FileNotFoundError as exc:
        raise StorageError("config file is unavailable") from exc
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
        raise StorageError("config must be a regular non-symlink file")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        raw = os.read(descriptor, 256 * 1024 + 1)
    finally:
        os.close(descriptor)
    if len(raw) > 256 * 1024:
        raise ValidationError("config exceeds the size limit")
    try:
        value = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ValidationError("config is not valid UTF-8 TOML") from exc
    return parse_config(value)


def load_digest_key(config: Config) -> bytes:
    path = config.security.digest_key_path
    try:
        metadata = path.lstat()
    except FileNotFoundError as exc:
        raise StorageError("digest key file is unavailable") from exc
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
        raise StorageError("digest key must be a regular non-symlink file")
    if stat.S_IMODE(metadata.st_mode) & 0o077:
        raise StorageError("digest key permissions are too broad")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        key = os.read(descriptor, 65)
    finally:
        os.close(descriptor)
    if len(key) < 32 or len(key) > 64:
        raise ValidationError("digest key must contain 32 to 64 raw bytes")
    return key
