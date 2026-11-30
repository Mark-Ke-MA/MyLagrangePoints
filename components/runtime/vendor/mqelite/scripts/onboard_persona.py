#!/usr/bin/env python3
"""Stage every static MQElite integration required by one existing Codex persona.

The command is intentionally idempotent.  It creates persona-local writer
state, adds a disabled fleet entry, installs the persona-agnostic recall Skill,
and registers an enabled MCP table in the persona's Codex config.  It does not
read conversation content, bootstrap a memory day, enable scheduled writes, or
restart any process.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import stat
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path


def _reexec_current_runtime_if_needed() -> None:
    """Keep the operator command stable on Macs whose system Python is 3.9."""
    if sys.version_info >= (3, 11):
        return
    root = Path.home() / ".codex-mqelite"
    if "--root" in sys.argv:
        position = sys.argv.index("--root")
        if position + 1 >= len(sys.argv):
            raise SystemExit("onboard_persona=failed")
        root = Path(sys.argv[position + 1])
    try:
        if not root.is_absolute():
            raise ValueError
        root_metadata = root.lstat()
        marker_path = root / "INSTALL.json"
        marker_metadata = marker_path.lstat()
        if (
            stat.S_ISLNK(root_metadata.st_mode)
            or not stat.S_ISDIR(root_metadata.st_mode)
            or stat.S_IMODE(root_metadata.st_mode) & 0o077
            or stat.S_ISLNK(marker_metadata.st_mode)
            or not stat.S_ISREG(marker_metadata.st_mode)
            or stat.S_IMODE(marker_metadata.st_mode) & 0o077
        ):
            raise ValueError
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
        release = marker["release"]
        if (
            not isinstance(release, str)
            or not release.startswith("v")
            or any(character not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-" for character in release)
        ):
            raise ValueError
        runtime = root / "runtime" / release / "bin" / "python"
        runtime_target = runtime.resolve(strict=True)
        if (
            not runtime.is_absolute()
            or not runtime_target.is_file()
            or not os.access(runtime, os.X_OK)
        ):
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        print("onboard_persona=failed", file=sys.stderr)
        raise SystemExit(4)
    os.execv(runtime, [str(runtime), *sys.argv])


_reexec_current_runtime_if_needed()

import tomllib

try:
    from scripts.bootstrap_production_root import render_mcp, render_persona_config
except ModuleNotFoundError:
    from bootstrap_production_root import render_mcp, render_persona_config


PERSONA_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-")
MAX_PERSONAS = 32


class OnboardingError(ValueError):
    """A content-safe onboarding precondition or state mismatch."""


@dataclass(frozen=True, slots=True)
class Paths:
    root: Path
    persona: str
    project: Path
    codex_home: Path
    codex_config: Path
    app_endpoint: Path
    history_endpoint: Path
    persona_config: Path
    digest_key: Path
    fleet: Path
    mcp_snippet: Path
    skill_source: Path
    skill_target: Path


@dataclass(frozen=True, slots=True)
class State:
    persona_config: bool
    digest_key: bool
    fleet_entry: bool
    writer_enabled: bool
    mcp_snippet: bool
    mcp_registered: bool
    skill_installed: bool

    @property
    def complete(self) -> bool:
        return all(
            (
                self.persona_config,
                self.digest_key,
                self.fleet_entry,
                self.mcp_snippet,
                self.mcp_registered,
                self.skill_installed,
            )
        )


def _persona(value: str) -> str:
    if not value or len(value) > 64 or value[0] == "-" or value[-1] == "-":
        raise OnboardingError("persona identifier is invalid")
    if any(character not in PERSONA_CHARS for character in value):
        raise OnboardingError("persona identifier is invalid")
    return value


def _absolute(path: Path, label: str) -> Path:
    if not path.is_absolute():
        raise OnboardingError(f"{label} must be absolute")
    return path


def _safe_directory(path: Path, label: str) -> None:
    try:
        metadata = path.lstat()
    except FileNotFoundError as exc:
        raise OnboardingError(f"{label} is unavailable") from exc
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
        raise OnboardingError(f"{label} is unsafe")


def _private_file(path: Path, label: str) -> bytes:
    try:
        metadata = path.lstat()
    except FileNotFoundError as exc:
        raise OnboardingError(f"{label} is unavailable") from exc
    if (
        stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISREG(metadata.st_mode)
        or stat.S_IMODE(metadata.st_mode) & 0o077
    ):
        raise OnboardingError(f"{label} is not a private regular file")
    return path.read_bytes()


def _socket(path: Path, label: str) -> None:
    try:
        metadata = path.lstat()
    except FileNotFoundError as exc:
        raise OnboardingError(f"{label} is unavailable") from exc
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISSOCK(metadata.st_mode):
        raise OnboardingError(f"{label} is not a local socket")


def _load_toml(payload: bytes, label: str) -> dict[str, object]:
    try:
        value = tomllib.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise OnboardingError(f"{label} is not valid private TOML") from exc
    if not isinstance(value, dict):
        raise OnboardingError(f"{label} is not valid private TOML")
    return value


def _atomic_replace(path: Path, payload: bytes, mode: int) -> None:
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        os.fchmod(descriptor, mode)
        with os.fdopen(descriptor, "wb", closefd=True) as destination:
            destination.write(payload)
            destination.flush()
            os.fsync(destination.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if temporary.exists():
            temporary.unlink()


def _create_private(path: Path, payload: bytes) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        os.write(descriptor, payload)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _install_json(root: Path) -> tuple[str, str]:
    raw = _private_file(root / "INSTALL.json", "install marker")
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise OnboardingError("install marker is invalid") from exc
    if not isinstance(value, dict):
        raise OnboardingError("install marker is invalid")
    release = value.get("release")
    version = value.get("version")
    if not isinstance(release, str) or not isinstance(version, str):
        raise OnboardingError("install marker is invalid")
    return release, version


def resolve_paths(*, root: Path, project: Path, persona: str, codex_home: Path) -> Paths:
    root = _absolute(root, "MQElite root")
    project = _absolute(project, "project root")
    codex_home = _absolute(codex_home, "Codex home")
    return Paths(
        root=root,
        persona=persona,
        project=project,
        codex_home=codex_home,
        codex_config=codex_home / "config.toml",
        app_endpoint=codex_home / "app-server-control" / "app-server-control.sock",
        history_endpoint=root.parent / ".codex-router" / "interfaces" / "main-history" / persona / "history.sock",
        persona_config=root / "configs" / f"{persona}.toml",
        digest_key=root / "secrets" / f"{persona}.digest-key.bin",
        fleet=root / "fleet" / "fleet.toml",
        mcp_snippet=root / "integrations" / "mcp" / f"{persona}.config.toml.disabled",
        skill_source=project / "skills" / "recall-mqelite-memory",
        skill_target=codex_home / "skills" / "recall-mqelite-memory",
    )


def _preflight(paths: Paths) -> tuple[str, str]:
    _safe_directory(paths.root, "MQElite root")
    _safe_directory(paths.project, "project root")
    _safe_directory(paths.codex_home, "Codex home")
    _safe_directory(paths.skill_source, "recall Skill source")
    _socket(paths.app_endpoint, "app-server endpoint")
    _socket(paths.history_endpoint, "Router history endpoint")
    _private_file(paths.codex_config, "Codex config")
    _private_file(paths.fleet, "fleet manifest")
    release, version = _install_json(paths.root)
    runtime = paths.root / "runtime" / release / "bin" / "python"
    try:
        runtime_target = runtime.resolve(strict=True)
    except FileNotFoundError as exc:
        raise OnboardingError("installed runtime is unavailable") from exc
    if not runtime_target.is_file() or not os.access(runtime, os.X_OK):
        raise OnboardingError("installed runtime is unsafe")
    return release, version


def _expected_config(paths: Paths) -> bytes:
    return render_persona_config(
        root=paths.root,
        persona=paths.persona,
        app_endpoint=paths.app_endpoint,
        history_endpoint=paths.history_endpoint,
    ).encode("utf-8")


def _mcp_table(paths: Paths, release: str, *, enabled: bool) -> bytes:
    rendered = render_mcp(root=paths.root, release=release, persona=paths.persona)
    if enabled:
        rendered = rendered.replace("enabled = false", "enabled = true", 1)
    return rendered.encode("utf-8")


def _fleet_entries(paths: Paths) -> list[dict[str, object]]:
    value = _load_toml(_private_file(paths.fleet, "fleet manifest"), "fleet manifest")
    if set(value) != {"schema_version", "lock_path", "personas"}:
        raise OnboardingError("fleet manifest fields are invalid")
    if value["schema_version"] != "mqelite.fleet.v1":
        raise OnboardingError("fleet manifest schema is invalid")
    lock_path = Path(value["lock_path"]) if isinstance(value["lock_path"], str) else Path()
    if not lock_path.is_absolute() or lock_path.parent != paths.fleet.parent:
        raise OnboardingError("fleet manifest lock is invalid")
    entries = value.get("personas")
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_PERSONAS:
        raise OnboardingError("fleet manifest has invalid persona entries")
    seen_personas: set[str] = set()
    seen_configs: set[str] = set()
    enabled = False
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"persona_id", "config", "enabled"}:
            raise OnboardingError("fleet manifest has invalid persona entries")
        persona = entry["persona_id"]
        config = entry["config"]
        is_enabled = entry["enabled"]
        if (
            not isinstance(persona, str)
            or not isinstance(config, str)
            or not Path(config).is_absolute()
            or not isinstance(is_enabled, bool)
            or persona in seen_personas
            or config in seen_configs
        ):
            raise OnboardingError("fleet manifest has invalid persona entries")
        seen_personas.add(persona)
        seen_configs.add(config)
        enabled = enabled or is_enabled
    if not enabled:
        raise OnboardingError("fleet manifest must retain an enabled persona")
    return entries


def _matching_fleet_entry(paths: Paths) -> tuple[bool, bool]:
    matches = [entry for entry in _fleet_entries(paths) if entry.get("persona_id") == paths.persona]
    if not matches:
        return False, False
    if len(matches) != 1 or matches[0].get("config") != str(paths.persona_config):
        raise OnboardingError("existing fleet persona entry conflicts with onboarding")
    if not isinstance(matches[0].get("enabled"), bool):
        raise OnboardingError("existing fleet persona entry conflicts with onboarding")
    return True, bool(matches[0]["enabled"])


def _mcp_matches(paths: Paths, release: str) -> bool:
    value = _load_toml(_private_file(paths.codex_config, "Codex config"), "Codex config")
    servers = value.get("mcp_servers")
    if servers is None or not isinstance(servers, dict) or "mqelite" not in servers:
        return False
    expected = _load_toml(_mcp_table(paths, release, enabled=True), "expected MCP table")["mcp_servers"]
    if servers.get("mqelite") != expected["mqelite"]:
        raise OnboardingError("existing MQElite MCP registration conflicts with onboarding")
    return True


def _tree_manifest(root: Path) -> dict[str, tuple[str, bytes | None]]:
    manifest: dict[str, tuple[str, bytes | None]] = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        metadata = path.lstat()
        if stat.S_ISLNK(metadata.st_mode):
            raise OnboardingError("recall Skill tree contains a symlink")
        if stat.S_ISDIR(metadata.st_mode):
            manifest[relative] = ("directory", None)
        elif stat.S_ISREG(metadata.st_mode):
            manifest[relative] = ("file", path.read_bytes())
        else:
            raise OnboardingError("recall Skill tree contains an unsupported entry")
    return manifest


def inspect(paths: Paths, release: str) -> State:
    expected_config = _expected_config(paths)
    persona_config = False
    if paths.persona_config.exists() or paths.persona_config.is_symlink():
        persona_config = _private_file(paths.persona_config, "persona config") == expected_config
        if not persona_config:
            raise OnboardingError("existing persona config conflicts with onboarding")
    digest_key = False
    if paths.digest_key.exists() or paths.digest_key.is_symlink():
        digest_key = len(_private_file(paths.digest_key, "digest key")) in range(32, 65)
        if not digest_key:
            raise OnboardingError("existing digest key conflicts with onboarding")
    if persona_config != digest_key:
        raise OnboardingError("persona config and digest key form partial state")
    fleet_entry, writer_enabled = _matching_fleet_entry(paths)
    mcp_snippet = False
    if paths.mcp_snippet.exists() or paths.mcp_snippet.is_symlink():
        mcp_snippet = _private_file(paths.mcp_snippet, "MCP snippet") == _mcp_table(paths, release, enabled=False)
        if not mcp_snippet:
            raise OnboardingError("existing MCP snippet conflicts with onboarding")
    mcp_registered = _mcp_matches(paths, release)
    skill_installed = False
    if paths.skill_target.exists() or paths.skill_target.is_symlink():
        _safe_directory(paths.skill_target, "installed recall Skill")
        skill_installed = _tree_manifest(paths.skill_target) == _tree_manifest(paths.skill_source)
        if not skill_installed:
            raise OnboardingError("installed recall Skill conflicts with onboarding")
    return State(
        persona_config,
        digest_key,
        fleet_entry,
        writer_enabled,
        mcp_snippet,
        mcp_registered,
        skill_installed,
    )


def _append_fleet(paths: Paths, original: bytes) -> bytes:
    suffix = (
        f'\n[[personas]]\npersona_id = "{paths.persona}"\n'
        f'config = "{paths.persona_config}"\nenabled = false\n'
    ).encode("utf-8")
    candidate = original.rstrip() + b"\n" + suffix
    value = _load_toml(candidate, "updated fleet manifest")
    entries = value.get("personas")
    if not isinstance(entries, list) or len(entries) > MAX_PERSONAS:
        raise OnboardingError("updated fleet manifest exceeds persona limit")
    return candidate


def _append_mcp(paths: Paths, release: str, original: bytes) -> bytes:
    candidate = original.rstrip() + b"\n\n" + _mcp_table(paths, release, enabled=True)
    _load_toml(candidate, "updated Codex config")
    return candidate


def _copy_skill(paths: Paths) -> None:
    parent = paths.skill_target.parent
    if parent.exists() or parent.is_symlink():
        _safe_directory(parent, "Codex skills directory")
    else:
        parent.mkdir(mode=0o700)
    temporary = Path(tempfile.mkdtemp(prefix=".recall-mqelite-memory.", dir=parent))
    try:
        shutil.rmtree(temporary)
        shutil.copytree(paths.skill_source, temporary, symlinks=False)
        for path in temporary.rglob("*"):
            os.chmod(path, 0o700 if path.is_dir() else 0o600)
        os.replace(temporary, paths.skill_target)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)


def apply(paths: Paths, release: str, state: State) -> State:
    original_fleet = _private_file(paths.fleet, "fleet manifest")
    original_codex = _private_file(paths.codex_config, "Codex config")
    created: list[Path] = []
    fleet_changed = False
    codex_changed = False
    try:
        if not state.digest_key:
            _create_private(paths.digest_key, secrets.token_bytes(32))
            created.append(paths.digest_key)
            _create_private(paths.persona_config, _expected_config(paths))
            created.append(paths.persona_config)
        if not state.fleet_entry:
            _atomic_replace(paths.fleet, _append_fleet(paths, original_fleet), 0o600)
            fleet_changed = True
        if not state.mcp_snippet:
            _create_private(paths.mcp_snippet, _mcp_table(paths, release, enabled=False))
            created.append(paths.mcp_snippet)
        if not state.mcp_registered:
            _atomic_replace(paths.codex_config, _append_mcp(paths, release, original_codex), 0o600)
            codex_changed = True
        if not state.skill_installed:
            _copy_skill(paths)
            created.append(paths.skill_target)
        completed = inspect(paths, release)
        if not completed.complete:
            raise OnboardingError("onboarding did not reach complete static state")
        return completed
    except BaseException:
        if codex_changed:
            _atomic_replace(paths.codex_config, original_codex, 0o600)
        if fleet_changed:
            _atomic_replace(paths.fleet, original_fleet, 0o600)
        for path in reversed(created):
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            elif path.exists() or path.is_symlink():
                path.unlink()
        raise


def _report(state: State, *, applied: bool, version: str) -> None:
    values = {
        "onboard_persona": "complete" if state.complete else "incomplete",
        "applied": applied,
        "version": version,
        "persona_config": state.persona_config,
        "digest_key": state.digest_key,
        "fleet_entry": state.fleet_entry,
        "writer_enabled": state.writer_enabled,
        "mcp_snippet": state.mcp_snippet,
        "mcp_registered": state.mcp_registered,
        "skill_installed": state.skill_installed,
        "processes_reloaded": False,
        "first_write_performed": False,
    }
    print(json.dumps(values, sort_keys=True, separators=(",", ":")))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--persona", required=True)
    parser.add_argument("--root", type=Path, default=Path.home() / ".codex-mqelite")
    parser.add_argument("--project", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--codex-home", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    try:
        persona = _persona(args.persona)
        codex_home = args.codex_home or Path.home() / (".codex" + "-homes") / persona
        paths = resolve_paths(root=args.root, project=args.project, persona=persona, codex_home=codex_home)
        release, version = _preflight(paths)
        state = inspect(paths, release)
        if args.apply and not state.complete:
            state = apply(paths, release, state)
        _report(state, applied=args.apply, version=version)
        return 0 if state.complete or not args.apply else 4
    except (OnboardingError, OSError, KeyError, TypeError, ValueError):
        print("onboard_persona=failed", file=sys.stderr)
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
