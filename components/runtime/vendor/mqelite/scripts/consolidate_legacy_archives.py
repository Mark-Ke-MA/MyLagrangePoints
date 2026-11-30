#!/usr/bin/env python3
"""Build one deterministic, byte-preserving legacy L2 import source."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import stat
import tarfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path, PurePosixPath


MAX_SOURCE_BYTES = 512 * 1024 * 1024
MAX_MEMBER_BYTES = 64 * 1024 * 1024
MAX_MEMBERS = 366


def digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def canonical_json(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()


def tar_info(name: str, size: int) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.size = size
    info.mtime = 0
    info.uid = 0
    info.gid = 0
    info.uname = ""
    info.gname = ""
    info.mode = 0o600
    return info


@dataclass(frozen=True)
class Member:
    memory_date: date
    payload: bytes
    source_name: str
    source_sha256: str
    member_name: str


def regular_bytes(path: Path) -> bytes:
    metadata = path.lstat()
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
        raise ValueError("each legacy source must be a regular non-symlink file")
    if metadata.st_size > MAX_SOURCE_BYTES:
        raise ValueError("legacy source exceeds the size limit")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    try:
        payload = b""
        while len(payload) <= MAX_SOURCE_BYTES:
            chunk = os.read(descriptor, min(1024 * 1024, MAX_SOURCE_BYTES + 1 - len(payload)))
            if not chunk:
                break
            payload += chunk
    finally:
        os.close(descriptor)
    if len(payload) != metadata.st_size:
        raise ValueError("legacy source changed while being read")
    return payload


def parse_member_date(payload: bytes, member_name: str, persona: str) -> date:
    try:
        value = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("legacy L2 is not valid UTF-8 JSON") from exc
    if not isinstance(value, dict) or not isinstance(value.get("conversation_excerpts"), list):
        raise ValueError("legacy L2 lacks required conversation evidence")
    embedded_persona = value.get("agent_id")
    if embedded_persona != persona:
        raise ValueError("legacy L2 persona does not match the explicit mapping")
    raw_date = value.get("date")
    if not isinstance(raw_date, str):
        raise ValueError("legacy L2 date is missing")
    try:
        parsed = date.fromisoformat(raw_date)
    except ValueError as exc:
        raise ValueError("legacy L2 date is invalid") from exc
    if PurePosixPath(member_name).name[:10] != parsed.isoformat():
        raise ValueError("legacy member name and date disagree")
    return parsed


def _has_symlink_ancestor(root: Path, candidate: Path) -> bool:
    current = root
    for part in candidate.relative_to(root).parts:
        current = current / part
        if current.is_symlink():
            return True
    return False


def collect(
    source_dir: Path,
    persona: str,
    loose_l2_root: Path | None = None,
) -> tuple[list[Member], list[dict[str, object]], list[dict[str, object]], int]:
    if source_dir.is_symlink() or not source_dir.is_dir():
        raise ValueError("source directory must be a regular directory")
    members: list[Member] = []
    sources: list[dict[str, object]] = []
    by_date: dict[date, Member] = {}
    loose_sources: list[dict[str, object]] = []
    identical_duplicates = 0

    def add(member: Member) -> None:
        nonlocal identical_duplicates
        prior = by_date.get(member.memory_date)
        if prior is not None:
            if prior.payload != member.payload:
                raise ValueError("multiple legacy sources contain different L2 bytes for one memory date")
            identical_duplicates += 1
            return
        by_date[member.memory_date] = member
        members.append(member)

    source_paths = sorted(source_dir.glob("*.tar.gz"))
    if not source_paths:
        raise ValueError("source directory has no tar.gz archives")
    for source in source_paths:
        raw = regular_bytes(source)
        source_hash = digest(raw)
        selected = 0
        try:
            with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
                for entry in archive.getmembers():
                    path = PurePosixPath(entry.name)
                    if path.is_absolute() or ".." in path.parts:
                        raise ValueError("legacy archive contains an unsafe path")
                    if entry.isdir():
                        continue
                    if not entry.isfile():
                        raise ValueError("legacy archive contains an unsafe member type")
                    if not path.name.endswith("_l2.json"):
                        continue
                    if entry.size < 0 or entry.size > MAX_MEMBER_BYTES:
                        raise ValueError("legacy L2 exceeds the size limit")
                    handle = archive.extractfile(entry)
                    if handle is None:
                        raise ValueError("legacy L2 cannot be read")
                    payload = handle.read(entry.size + 1)
                    if len(payload) != entry.size:
                        raise ValueError("legacy L2 size mismatch")
                    memory_date = parse_member_date(payload, entry.name, persona)
                    add(Member(memory_date, payload, source.name, source_hash, entry.name))
                    selected += 1
        except (tarfile.TarError, OSError, EOFError) as exc:
            raise ValueError("legacy source archive is invalid") from exc
        sources.append(
            {"name": source.name, "sha256": source_hash, "size": len(raw), "selected_l2_count": selected}
        )

    if loose_l2_root is not None:
        if loose_l2_root.is_symlink() or not loose_l2_root.is_dir():
            raise ValueError("loose L2 root must be a regular directory")
        for path in sorted(loose_l2_root.rglob("*_l2.json")):
            if _has_symlink_ancestor(loose_l2_root, path):
                raise ValueError("loose L2 path contains a symlink")
            payload = regular_bytes(path)
            relative = path.relative_to(loose_l2_root).as_posix()
            memory_date = parse_member_date(payload, relative, persona)
            payload_hash = digest(payload)
            add(Member(memory_date, payload, f"loose:{relative}", payload_hash, relative))
            loose_sources.append({"name": relative, "sha256": payload_hash, "size": len(payload)})
    members.sort(key=lambda item: item.memory_date)
    if not members or len(members) > MAX_MEMBERS:
        raise ValueError("combined legacy L2 count is outside the supported range")
    return members, sources, loose_sources, identical_duplicates


def build(
    source_dir: Path,
    output: Path,
    persona: str,
    loose_l2_root: Path | None = None,
) -> dict[str, object]:
    if not output.is_absolute() or output.exists() or output.is_symlink():
        raise ValueError("output must be a new absolute path")
    members, sources, loose_sources, identical_duplicates = collect(source_dir, persona, loose_l2_root)
    provenance = {
        "schema_version": "mqelite.legacy-consolidation.v1",
        "persona_id": persona,
        "source_archives": sources,
        "loose_l2_sources": loose_sources,
        "identical_duplicate_count": identical_duplicates,
        "members": [
            {
                "date": item.memory_date.isoformat(),
                "name": f"legacy/{item.memory_date.isoformat()}_l2.json",
                "sha256": digest(item.payload),
                "size": len(item.payload),
                "source_archive": item.source_name,
                "source_archive_sha256": item.source_sha256,
                "source_member": item.member_name,
            }
            for item in members
        ],
    }
    provenance_bytes = canonical_json(provenance)
    raw_tar = io.BytesIO()
    with tarfile.open(fileobj=raw_tar, mode="w", format=tarfile.PAX_FORMAT) as archive:
        archive.addfile(tar_info("provenance.json", len(provenance_bytes)), io.BytesIO(provenance_bytes))
        for item in members:
            name = f"legacy/{item.memory_date.isoformat()}_l2.json"
            archive.addfile(tar_info(name, len(item.payload)), io.BytesIO(item.payload))
    compressed = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=compressed, mtime=0, compresslevel=9) as handle:
        handle.write(raw_tar.getvalue())
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp-{os.getpid()}")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    descriptor = os.open(temporary, flags, 0o600)
    try:
        os.write(descriptor, compressed.getvalue())
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    os.replace(temporary, output)
    os.chmod(output, 0o600)
    return {
        "archive_count": len(sources),
        "loose_l2_count": len(loose_sources),
        "identical_duplicate_count": identical_duplicates,
        "member_count": len(members),
        "first_date": members[0].memory_date.isoformat(),
        "last_date": members[-1].memory_date.isoformat(),
        "output_sha256": digest(compressed.getvalue()),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--persona", required=True)
    parser.add_argument("--loose-l2-root", type=Path)
    args = parser.parse_args()
    result = build(args.source_dir, args.output, args.persona, args.loose_l2_root)
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
