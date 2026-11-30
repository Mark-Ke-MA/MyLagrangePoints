"""Legacy importer that never extracts or rewrites historical members."""

from __future__ import annotations

import hashlib
import io
import json
import os
import stat
import tarfile
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Iterable, Mapping

from mqelite.archive.bundle import (
    MAX_COMPRESSION_RATIO,
    MAX_MEMBER_BYTES,
    MAX_MEMBERS,
    MAX_TOTAL_BYTES,
    ArchiveBundle,
    ArchiveDay,
    build_archive,
    verify_archive,
)
from mqelite.domain.l2 import parse_legacy_l2
from mqelite.errors import ConflictError, StorageError, ValidationError

LEGACY_READER_VERSION = "mqelite.legacy-reader.v1"


def _digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True, slots=True)
class LegacyMember:
    name: str
    memory_date: date
    size: int
    sha256: str
    payload: bytes
    empty_day: bool


@dataclass(frozen=True, slots=True)
class InspectedSource:
    source_sha256: str
    source_size: int
    persona_id: str
    members: tuple[LegacyMember, ...]


@dataclass(frozen=True, slots=True)
class ExistingDay:
    source_kind: str
    sha256: str

    def __post_init__(self) -> None:
        if self.source_kind not in {"native", "legacy_mqe"}:
            raise ValidationError("existing day source kind is unsupported")


@dataclass(frozen=True, slots=True)
class PlanEntry:
    member_name: str
    memory_date: date
    size: int
    sha256: str
    action: str

    def __post_init__(self) -> None:
        if (
            not isinstance(self.member_name, str)
            or not isinstance(self.size, int)
            or isinstance(self.size, bool)
            or self.size < 0
            or not isinstance(self.sha256, str)
            or len(self.sha256) != 64
            or self.action
            not in {"stage", "stage_superseding", "skip_identical", "conflict_native", "conflict_legacy"}
        ):
            raise ValidationError("legacy import plan entry is invalid")


@dataclass(frozen=True, slots=True)
class ImportPlan:
    source_sha256: str
    source_size: int
    persona_id: str
    imported_at: datetime
    reader_version: str
    entries: tuple[PlanEntry, ...]
    immutable_months: frozenset[str]

    def __post_init__(self) -> None:
        if self.imported_at.tzinfo is None or self.imported_at.utcoffset() is None:
            raise ValidationError("import timestamp must include a UTC offset")
        if (
            not isinstance(self.source_sha256, str)
            or len(self.source_sha256) != 64
            or not isinstance(self.source_size, int)
            or isinstance(self.source_size, bool)
            or self.source_size < 0
            or not isinstance(self.persona_id, str)
            or not self.persona_id
            or self.reader_version != LEGACY_READER_VERSION
        ):
            raise ValidationError("legacy import plan identity fields are invalid")

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": "mqelite.legacy-import-plan.v1",
            "source_sha256": self.source_sha256,
            "source_size": self.source_size,
            "persona_id": self.persona_id,
            "imported_at": self.imported_at.isoformat(),
            "reader_version": self.reader_version,
            "immutable_months": sorted(self.immutable_months),
            "entries": [
                {
                    "member_name": entry.member_name,
                    "memory_date": entry.memory_date.isoformat(),
                    "size": entry.size,
                    "sha256": entry.sha256,
                    "action": entry.action,
                }
                for entry in self.entries
            ],
        }

    def canonical_bytes(self) -> bytes:
        return (json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()

    @classmethod
    def from_bytes(cls, raw: bytes) -> "ImportPlan":
        try:
            value = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValidationError("legacy import plan is invalid JSON") from exc
        required = {
            "schema_version",
            "source_sha256",
            "source_size",
            "persona_id",
            "imported_at",
            "reader_version",
            "immutable_months",
            "entries",
        }
        if not isinstance(value, dict) or set(value) != required or value["schema_version"] != "mqelite.legacy-import-plan.v1":
            raise ValidationError("legacy import plan shape is invalid")
        try:
            imported_at = datetime.fromisoformat(value["imported_at"])
            entries = tuple(
                PlanEntry(
                    member_name=item["member_name"],
                    memory_date=date.fromisoformat(item["memory_date"]),
                    size=item["size"],
                    sha256=item["sha256"],
                    action=item["action"],
                )
                for item in value["entries"]
            )
        except (TypeError, ValueError, KeyError) as exc:
            raise ValidationError("legacy import plan fields are invalid") from exc
        plan = cls(
            source_sha256=value["source_sha256"],
            source_size=value["source_size"],
            persona_id=value["persona_id"],
            imported_at=imported_at,
            reader_version=value["reader_version"],
            entries=entries,
            immutable_months=frozenset(value["immutable_months"]),
        )
        if plan.canonical_bytes() != raw:
            raise ValidationError("legacy import plan is not canonical")
        return plan


def _read_regular_source(source: Path) -> bytes:
    try:
        metadata = source.lstat()
    except FileNotFoundError as exc:
        raise StorageError("legacy source does not exist") from exc
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
        raise StorageError("legacy source must be an explicit regular file")
    if metadata.st_size > MAX_TOTAL_BYTES:
        raise ValidationError("legacy source exceeds the size limit")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(source, flags)
    try:
        chunks: list[bytes] = []
        remaining = MAX_TOTAL_BYTES + 1
        while remaining:
            chunk = os.read(descriptor, min(1024 * 1024, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        payload = b"".join(chunks)
    finally:
        os.close(descriptor)
    if len(payload) != metadata.st_size:
        raise StorageError("legacy source changed while being read")
    return payload


def _member_from_payload(name: str, payload: bytes, persona_id: str) -> LegacyMember:
    legacy = parse_legacy_l2(payload, mapped_agent_id=persona_id, member_name=name)
    return LegacyMember(
        name=name,
        memory_date=legacy.date,
        size=len(payload),
        sha256=_digest(payload),
        payload=payload,
        empty_day=not legacy.conversation_excerpts,
    )


def _inspect_tar(payload: bytes, persona_id: str) -> tuple[LegacyMember, ...]:
    members: list[LegacyMember] = []
    seen_names: set[str] = set()
    seen_dates: set[date] = set()
    total = 0
    try:
        with tarfile.open(fileobj=io.BytesIO(payload), mode="r:*") as archive:
            entries = archive.getmembers()
            if len(entries) > MAX_MEMBERS * 10:
                raise ValidationError("legacy archive member count exceeds the safety limit")
            for entry in entries:
                path = PurePosixPath(entry.name)
                if entry.name in seen_names:
                    raise ValidationError("legacy archive contains duplicate member names")
                seen_names.add(entry.name)
                if path.is_absolute() or ".." in path.parts:
                    raise ValidationError("legacy archive contains an unsafe member")
                if entry.isdir():
                    continue
                if not entry.isfile():
                    raise ValidationError("legacy archive contains an unsafe member")
                if not path.name.endswith("_l2.json"):
                    continue
                if entry.size < 0 or entry.size > MAX_MEMBER_BYTES:
                    raise ValidationError("legacy member exceeds the size limit")
                total += entry.size
                if total > MAX_TOTAL_BYTES or total > max(1, len(payload)) * MAX_COMPRESSION_RATIO:
                    raise ValidationError("legacy archive expansion exceeds the safety limit")
                handle = archive.extractfile(entry)
                if handle is None:
                    raise ValidationError("legacy member cannot be read")
                member_payload = handle.read(entry.size + 1)
                if len(member_payload) != entry.size:
                    raise ValidationError("legacy member size mismatch")
                member = _member_from_payload(entry.name, member_payload, persona_id)
                if member.memory_date in seen_dates:
                    raise ConflictError("legacy source contains multiple L2 members for one date")
                seen_dates.add(member.memory_date)
                members.append(member)
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise ValidationError("legacy archive container is invalid") from exc
    if not members:
        raise ValidationError("legacy source has no explicit L2 members")
    return tuple(sorted(members, key=lambda item: (item.memory_date, item.name)))


def inspect_source(source: Path, *, mapped_agent_id: str) -> InspectedSource:
    if not isinstance(mapped_agent_id, str) or not mapped_agent_id:
        raise ValidationError("legacy persona mapping must be explicit")
    payload = _read_regular_source(source)
    if source.name.endswith("_l2.json"):
        members = (_member_from_payload(source.name, payload, mapped_agent_id),)
    else:
        members = _inspect_tar(payload, mapped_agent_id)
    return InspectedSource(
        source_sha256=_digest(payload),
        source_size=len(payload),
        persona_id=mapped_agent_id,
        members=members,
    )


def build_import_plan(
    inspected: InspectedSource,
    *,
    imported_at: datetime,
    existing: Mapping[date, ExistingDay] | None = None,
    immutable_months: Iterable[str] = (),
) -> ImportPlan:
    existing = existing or MappingProxyType({})
    immutable_months = frozenset(immutable_months)
    entries: list[PlanEntry] = []
    for member in inspected.members:
        prior = existing.get(member.memory_date)
        if prior is None:
            action = "stage_superseding" if member.memory_date.strftime("%Y-%m") in immutable_months else "stage"
        elif prior.sha256 == member.sha256:
            action = "skip_identical"
        elif prior.source_kind == "native":
            action = "conflict_native"
        else:
            action = "conflict_legacy"
        entries.append(PlanEntry(member.name, member.memory_date, member.size, member.sha256, action))
    return ImportPlan(
        source_sha256=inspected.source_sha256,
        source_size=inspected.source_size,
        persona_id=inspected.persona_id,
        imported_at=imported_at,
        reader_version=LEGACY_READER_VERSION,
        entries=tuple(entries),
        immutable_months=immutable_months,
    )


def stage_import(
    source: Path,
    plan: ImportPlan,
    *,
    generation_by_month: Mapping[str, int],
    tool_version: str,
) -> dict[str, ArchiveBundle]:
    inspected = inspect_source(source, mapped_agent_id=plan.persona_id)
    if inspected.source_sha256 != plan.source_sha256 or inspected.source_size != plan.source_size:
        raise ConflictError("legacy source changed after the import plan was frozen")
    expected = {(entry.member_name, entry.sha256, entry.action) for entry in plan.entries}
    actual_names_hashes = {(member.name, member.sha256) for member in inspected.members}
    if {(name, digest) for name, digest, _ in expected} != actual_names_hashes:
        raise ConflictError("legacy source members changed after planning")
    conflicts = [entry for entry in plan.entries if entry.action.startswith("conflict_")]
    if conflicts:
        raise ConflictError("legacy import plan contains unresolved conflicts")
    by_name = {member.name: member for member in inspected.members}
    grouped: dict[str, list[ArchiveDay]] = {}
    for entry in plan.entries:
        if entry.action == "skip_identical":
            continue
        member = by_name[entry.member_name]
        month = member.memory_date.strftime("%Y-%m")
        grouped.setdefault(month, []).append(
            ArchiveDay(member.memory_date, member.payload, "legacy_mqe", member.empty_day)
        )
    bundles: dict[str, ArchiveBundle] = {}
    for month, days in grouped.items():
        generation = generation_by_month.get(month)
        if generation is None:
            raise ValidationError("archive generation is missing for a staged month")
        year, numeric_month = (int(part) for part in month.split("-"))
        supersedes = generation - 1 if month in plan.immutable_months else None
        bundle = build_archive(
            persona_id=plan.persona_id,
            year=year,
            month=numeric_month,
            generation=generation,
            created_at=plan.imported_at,
            days=days,
            tool_version=tool_version,
            supersedes_generation=supersedes,
        )
        verify_archive(bundle.tar_bytes, bundle.external_manifest, expected_persona_id=plan.persona_id)
        bundles[month] = bundle
    return bundles
