"""Two-phase, lossless hot-to-monthly-archive lifecycle."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import stat
import tarfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Iterable

from mqelite.archive.bundle import ArchiveDay, build_archive, commit_archive, verify_archive
from mqelite.archive.eligibility import expected_dates
from mqelite.domain.l2 import L2Document, parse_legacy_l2
from mqelite.domain.time_window import archive_month_eligible, hot_cutoff
from mqelite.errors import ConflictError, StorageError, ValidationError
from mqelite.index import IndexedDocument, RecallIndex, load_all_documents
from mqelite.storage.atomic import atomic_write_bytes, fsync_directory
from mqelite.storage.layout import (
    FILE_MODE,
    PersonaLayout,
    is_canonical_hot_month_name,
    is_ignored_metadata_entry,
)
from mqelite.storage.locking import exclusive_lock


ARCHIVE_PLAN_SCHEMA_VERSION = "mqelite.archive-plan.v1"
MAX_PLAN_BYTES = 4 * 1024 * 1024
MAX_SOURCE_BYTES = 64 * 1024 * 1024
ARCHIVE_FILE = re.compile(
    r"^(?P<month>\d{4}-\d{2})\.g(?P<generation>\d{4})(?P<suffix>\.tar\.gz|\.manifest\.json)$"
)


def _digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _canonical_json(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _sha256(value: object, field: str) -> str:
    if not isinstance(value, str) or len(value) != 64:
        raise ValidationError(f"archive plan {field} is invalid")
    try:
        bytes.fromhex(value)
    except ValueError as exc:
        raise ValidationError(f"archive plan {field} is invalid") from exc
    return value


def _regular_bytes(layout: PersonaLayout, path: Path, *, maximum: int) -> bytes:
    layout.assert_safe(path)
    try:
        metadata = path.lstat()
    except FileNotFoundError as exc:
        raise StorageError("archive lifecycle source is unavailable") from exc
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
        raise StorageError("archive lifecycle source must be a regular non-symlink file")
    if stat.S_IMODE(metadata.st_mode) != FILE_MODE or metadata.st_size > maximum:
        raise StorageError("archive lifecycle source mode or size is unsafe")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    try:
        opened = os.fstat(descriptor)
        if (
            opened.st_dev != metadata.st_dev
            or opened.st_ino != metadata.st_ino
            or opened.st_size != metadata.st_size
            or not stat.S_ISREG(opened.st_mode)
        ):
            raise ConflictError("archive lifecycle source changed while being opened")
        payload = b""
        while len(payload) <= maximum:
            chunk = os.read(descriptor, min(1024 * 1024, maximum + 1 - len(payload)))
            if not chunk:
                break
            payload += chunk
    finally:
        os.close(descriptor)
    if len(payload) != metadata.st_size:
        raise ConflictError("archive lifecycle source changed while being read")
    return payload


@dataclass(frozen=True, slots=True)
class SourceDay:
    memory_date: date
    payload: bytes
    source_kind: str
    empty_day: bool

    @property
    def sha256(self) -> str:
        return _digest(self.payload)


@dataclass(frozen=True, slots=True)
class ArchivePlanMember:
    memory_date: date
    source_kind: str
    size: int
    sha256: str
    empty_day: bool

    def __post_init__(self) -> None:
        if self.source_kind not in {"native", "legacy_mqe"}:
            raise ValidationError("archive plan member source kind is invalid")
        if not isinstance(self.size, int) or isinstance(self.size, bool) or not 0 <= self.size <= MAX_SOURCE_BYTES:
            raise ValidationError("archive plan member size is invalid")
        _sha256(self.sha256, "member digest")
        if not isinstance(self.empty_day, bool):
            raise ValidationError("archive plan member empty flag is invalid")

    def to_dict(self) -> dict[str, object]:
        return {
            "date": self.memory_date.isoformat(),
            "empty_day": self.empty_day,
            "sha256": self.sha256,
            "size": self.size,
            "source_kind": self.source_kind,
        }


@dataclass(frozen=True, slots=True)
class ArchiveMonthPlan:
    calendar_month: str
    generation: int
    supersedes_generation: int | None
    base_manifest_sha256: str | None
    archive_sha256: str
    manifest_sha256: str
    members: tuple[ArchivePlanMember, ...]

    def __post_init__(self) -> None:
        try:
            year, month = (int(part) for part in self.calendar_month.split("-"))
            canonical_month = f"{year:04d}-{month:02d}"
            expected = expected_dates(year, month)
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValidationError("archive plan calendar month is invalid") from exc
        if canonical_month != self.calendar_month:
            raise ValidationError("archive plan calendar month is invalid")
        if not isinstance(self.generation, int) or isinstance(self.generation, bool) or self.generation < 1:
            raise ValidationError("archive plan generation is invalid")
        if self.supersedes_generation is not None and (
            not isinstance(self.supersedes_generation, int)
            or isinstance(self.supersedes_generation, bool)
            or self.supersedes_generation < 1
            or self.generation != self.supersedes_generation + 1
        ):
            raise ValidationError("archive plan superseded generation is invalid")
        if self.supersedes_generation is None and self.generation != 1:
            raise ValidationError("archive plan initial generation is invalid")
        if (self.base_manifest_sha256 is None) != (self.supersedes_generation is None):
            raise ValidationError("archive plan base manifest evidence is invalid")
        if self.base_manifest_sha256 is not None:
            _sha256(self.base_manifest_sha256, "base manifest digest")
        _sha256(self.archive_sha256, "archive digest")
        _sha256(self.manifest_sha256, "manifest digest")
        if frozenset(item.memory_date for item in self.members) != expected:
            raise ValidationError("archive plan month does not contain every calendar date")
        if tuple(sorted(self.members, key=lambda item: item.memory_date)) != self.members:
            raise ValidationError("archive plan members are not canonically ordered")

    def to_dict(self) -> dict[str, object]:
        return {
            "archive_sha256": self.archive_sha256,
            "base_manifest_sha256": self.base_manifest_sha256,
            "calendar_month": self.calendar_month,
            "generation": self.generation,
            "manifest_sha256": self.manifest_sha256,
            "members": [item.to_dict() for item in self.members],
            "supersedes_generation": self.supersedes_generation,
        }


@dataclass(frozen=True, slots=True)
class ArchivePlan:
    persona_id: str
    as_of: date
    cutoff: date
    created_at: datetime
    tool_version: str
    months: tuple[ArchiveMonthPlan, ...]
    skipped_months: tuple[tuple[str, str], ...]
    schema_version: str = ARCHIVE_PLAN_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != ARCHIVE_PLAN_SCHEMA_VERSION:
            raise ValidationError("archive plan schema version is unsupported")
        if not isinstance(self.persona_id, str) or not self.persona_id:
            raise ValidationError("archive plan persona is invalid")
        if (
            not isinstance(self.as_of, date)
            or isinstance(self.as_of, datetime)
            or not isinstance(self.cutoff, date)
            or isinstance(self.cutoff, datetime)
        ):
            raise ValidationError("archive plan dates are invalid")
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValidationError("archive plan creation time must include an offset")
        if not isinstance(self.tool_version, str) or not self.tool_version:
            raise ValidationError("archive plan tool version is invalid")
        if tuple(sorted(self.months, key=lambda item: item.calendar_month)) != self.months:
            raise ValidationError("archive plan months are not canonically ordered")
        month_names = [item.calendar_month for item in self.months]
        if len(month_names) != len(set(month_names)):
            raise ValidationError("archive plan contains duplicate months")
        if tuple(sorted(self.skipped_months)) != self.skipped_months:
            raise ValidationError("archive plan skipped months are not canonically ordered")
        for month, reason in self.skipped_months:
            if not isinstance(month, str) or reason not in {"hot", "incomplete", "index_incomplete"}:
                raise ValidationError("archive plan skipped month is invalid")

    def to_dict(self) -> dict[str, object]:
        return {
            "as_of": self.as_of.isoformat(),
            "created_at": self.created_at.isoformat(),
            "cutoff": self.cutoff.isoformat(),
            "months": [item.to_dict() for item in self.months],
            "persona_id": self.persona_id,
            "schema_version": self.schema_version,
            "skipped_months": [
                {"calendar_month": month, "reason": reason} for month, reason in self.skipped_months
            ],
            "tool_version": self.tool_version,
        }

    def canonical_bytes(self) -> bytes:
        return _canonical_json(self.to_dict())

    @classmethod
    def from_bytes(cls, payload: bytes) -> "ArchivePlan":
        if len(payload) > MAX_PLAN_BYTES:
            raise ValidationError("archive plan exceeds the size limit")
        try:
            value = json.loads(payload)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValidationError("archive plan is invalid JSON") from exc
        if not isinstance(value, dict) or set(value) != {
            "as_of", "created_at", "cutoff", "months", "persona_id", "schema_version", "skipped_months", "tool_version"
        }:
            raise ValidationError("archive plan fields are invalid")
        months_value = value["months"]
        skipped_value = value["skipped_months"]
        if not isinstance(months_value, list) or not isinstance(skipped_value, list):
            raise ValidationError("archive plan collections are invalid")
        months: list[ArchiveMonthPlan] = []
        for raw_month in months_value:
            if not isinstance(raw_month, dict) or set(raw_month) != {
                "archive_sha256", "base_manifest_sha256", "calendar_month", "generation",
                "manifest_sha256", "members", "supersedes_generation"
            } or not isinstance(raw_month["members"], list):
                raise ValidationError("archive plan month fields are invalid")
            members: list[ArchivePlanMember] = []
            for raw_member in raw_month["members"]:
                if not isinstance(raw_member, dict) or set(raw_member) != {
                    "date", "empty_day", "sha256", "size", "source_kind"
                }:
                    raise ValidationError("archive plan member fields are invalid")
                try:
                    memory_date = date.fromisoformat(raw_member["date"])
                except (TypeError, ValueError) as exc:
                    raise ValidationError("archive plan member date is invalid") from exc
                members.append(
                    ArchivePlanMember(
                        memory_date,
                        raw_member["source_kind"],
                        raw_member["size"],
                        raw_member["sha256"],
                        raw_member["empty_day"],
                    )
                )
            months.append(
                ArchiveMonthPlan(
                    raw_month["calendar_month"],
                    raw_month["generation"],
                    raw_month["supersedes_generation"],
                    raw_month["base_manifest_sha256"],
                    raw_month["archive_sha256"],
                    raw_month["manifest_sha256"],
                    tuple(members),
                )
            )
        skipped: list[tuple[str, str]] = []
        for raw in skipped_value:
            if not isinstance(raw, dict) or set(raw) != {"calendar_month", "reason"}:
                raise ValidationError("archive plan skipped month fields are invalid")
            skipped.append((raw["calendar_month"], raw["reason"]))
        try:
            plan = cls(
                persona_id=value["persona_id"],
                as_of=date.fromisoformat(value["as_of"]),
                cutoff=date.fromisoformat(value["cutoff"]),
                created_at=datetime.fromisoformat(value["created_at"]),
                tool_version=value["tool_version"],
                months=tuple(months),
                skipped_months=tuple(skipped),
                schema_version=value["schema_version"],
            )
        except (TypeError, ValueError) as exc:
            raise ValidationError("archive plan values are invalid") from exc
        if plan.canonical_bytes() != payload:
            raise ValidationError("archive plan is not canonically encoded")
        return plan


@dataclass(frozen=True, slots=True)
class ActiveMonth:
    generation: int
    archive_sha256: str
    manifest_sha256: str
    created_at: str
    tool_version: str
    supersedes_generation: int | None
    days: dict[date, SourceDay]


def _active_months(layout: PersonaLayout) -> dict[str, ActiveMonth]:
    pointer_path = layout.state_root / "archive-active.json"
    if not pointer_path.exists():
        return {}
    pointer_raw = _regular_bytes(layout, pointer_path, maximum=1024 * 1024)
    try:
        pointer = json.loads(pointer_raw)
    except json.JSONDecodeError as exc:
        raise ValidationError("active archive pointer is invalid") from exc
    if (
        not isinstance(pointer, dict)
        or pointer.get("schema_version") != "mqelite.archive-active.v1"
        or pointer.get("persona_id") != layout.persona_id
        or not isinstance(pointer.get("months"), dict)
    ):
        raise ValidationError("active archive pointer has an invalid shape")
    result: dict[str, ActiveMonth] = {}
    for month_name, entry in sorted(pointer["months"].items()):
        if not isinstance(entry, dict) or set(entry) != {"generation", "manifest_sha256"}:
            raise ValidationError("active archive pointer month entry is invalid")
        try:
            year, month = (int(part) for part in month_name.split("-"))
            generation = entry["generation"]
            if not isinstance(generation, int) or isinstance(generation, bool) or generation < 1:
                raise ValueError
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValidationError("active archive pointer month entry is invalid") from exc
        tar_payload = _regular_bytes(
            layout, layout.archive_tar(year, month, generation), maximum=512 * 1024 * 1024
        )
        manifest_payload = _regular_bytes(
            layout, layout.archive_manifest(year, month, generation), maximum=1024 * 1024
        )
        manifest_digest = _sha256(entry["manifest_sha256"], "active manifest digest")
        if _digest(manifest_payload) != manifest_digest:
            raise ValidationError("active archive manifest pointer digest mismatch")
        manifest = verify_archive(tar_payload, manifest_payload, expected_persona_id=layout.persona_id)
        empty_dates = frozenset(date.fromisoformat(item) for item in manifest["empty_days"])
        days: dict[date, SourceDay] = {}
        with tarfile.open(fileobj=io.BytesIO(tar_payload), mode="r:gz") as archive:
            for member in manifest["members"]:
                name = member["name"]
                payload = archive.extractfile(name).read()
                memory_date = date.fromisoformat(Path(name).name[:10])
                try:
                    value = json.loads(payload)
                except json.JSONDecodeError:
                    value = {}
                source_kind = "native" if value.get("schema_version") == "mqelite.l2.v1" else "legacy_mqe"
                if source_kind == "native":
                    document = L2Document.from_dict(value, expected_agent_id=layout.persona_id)
                    empty_day = len(document.conversation_excerpts) == 0
                else:
                    document = parse_legacy_l2(payload, mapped_agent_id=layout.persona_id, member_name=name)
                    empty_day = len(document.conversation_excerpts) == 0
                if memory_date in days or empty_day != (memory_date in empty_dates):
                    raise ValidationError("active archive day evidence is invalid")
                days[memory_date] = SourceDay(memory_date, payload, source_kind, empty_day)
        result[month_name] = ActiveMonth(
            generation,
            _digest(tar_payload),
            manifest_digest,
            manifest["created_at"],
            manifest["tool_version"],
            manifest["supersedes_generation"],
            days,
        )
    return result


def _hot_days(layout: PersonaLayout) -> dict[date, SourceDay]:
    result: dict[date, SourceDay] = {}
    if not layout.hot_root.exists():
        return result
    layout.assert_safe(layout.hot_root)
    for month_path in sorted(layout.hot_root.iterdir()):
        if is_ignored_metadata_entry(month_path):
            continue
        layout.assert_safe(month_path)
        if (
            month_path.is_symlink()
            or not month_path.is_dir()
            or not is_canonical_hot_month_name(month_path)
        ):
            raise StorageError("hot source tree contains an unsafe entry")
        for path in sorted(month_path.iterdir()):
            if is_ignored_metadata_entry(path):
                continue
            if not path.name.endswith("_l2.json"):
                raise ValidationError("hot source tree contains an unexpected file")
            payload = _regular_bytes(layout, path, maximum=MAX_SOURCE_BYTES)
            try:
                document = L2Document.from_dict(json.loads(payload), expected_agent_id=layout.persona_id)
            except json.JSONDecodeError as exc:
                raise ValidationError("hot L2 is invalid JSON") from exc
            if payload != document.canonical_bytes() or path != layout.hot_day(document.date):
                raise ValidationError("hot L2 path or encoding is invalid")
            if document.date in result:
                raise ConflictError("hot source tree contains a duplicate date")
            result[document.date] = SourceDay(
                document.date,
                payload,
                "native",
                len(document.conversation_excerpts) == 0,
            )
    return result


def _source_root_hash(documents: Iterable[IndexedDocument]) -> str:
    digest = hashlib.sha256()
    for document in sorted(documents, key=lambda item: item.memory_date):
        digest.update(document.memory_date.isoformat().encode())
        digest.update(b"\0")
        digest.update(document.content_hash.encode())
    return digest.hexdigest()


def _member(day: SourceDay) -> ArchivePlanMember:
    return ArchivePlanMember(day.memory_date, day.source_kind, len(day.payload), day.sha256, day.empty_day)


def _plan_matches_days(month: ArchiveMonthPlan, days: dict[date, SourceDay]) -> bool:
    actual = tuple(_member(days[item.memory_date]) for item in month.members if item.memory_date in days)
    return actual == month.members


def build_archive_plan(
    layout: PersonaLayout,
    *,
    as_of: date,
    hot_window_days: int,
    tool_version: str,
    created_at: datetime | None = None,
) -> ArchivePlan:
    layout.initialize()
    cutoff = hot_cutoff(as_of, hot_window_days)
    created_at = (created_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    with exclusive_lock(layout, layout.daily_lock):
        hot = _hot_days(layout)
        active = _active_months(layout)
        indexed = RecallIndex(layout).document_fingerprints()
        candidate_months = sorted({item.strftime("%Y-%m") for item in hot})
        planned: list[ArchiveMonthPlan] = []
        skipped: list[tuple[str, str]] = []
        for month_name in candidate_months:
            year, month = (int(part) for part in month_name.split("-"))
            if not archive_month_eligible(year, month, cutoff):
                skipped.append((month_name, "hot"))
                continue
            base = active.get(month_name)
            desired = dict(base.days) if base is not None else {}
            desired.update({day: value for day, value in hot.items() if day.strftime("%Y-%m") == month_name})
            if frozenset(desired) != expected_dates(year, month):
                skipped.append((month_name, "incomplete"))
                continue
            if any(
                indexed.get(day) is None
                or indexed[day][0] != source.source_kind
                or indexed[day][1] != source.sha256
                for day, source in desired.items()
            ):
                skipped.append((month_name, "index_incomplete"))
                continue
            supersedes = base.generation if base is not None else None
            generation = (supersedes or 0) + 1
            ordered_days = [desired[day] for day in sorted(desired)]
            bundle = build_archive(
                persona_id=layout.persona_id,
                year=year,
                month=month,
                generation=generation,
                created_at=created_at,
                days=[
                    ArchiveDay(day.memory_date, day.payload, day.source_kind, empty_day=day.empty_day)
                    for day in ordered_days
                ],
                tool_version=tool_version,
                supersedes_generation=supersedes,
            )
            planned.append(
                ArchiveMonthPlan(
                    month_name,
                    generation,
                    supersedes,
                    base.manifest_sha256 if base is not None else None,
                    _digest(bundle.tar_bytes),
                    _digest(bundle.external_manifest),
                    tuple(_member(day) for day in ordered_days),
                )
            )
    return ArchivePlan(
        persona_id=layout.persona_id,
        as_of=as_of,
        cutoff=cutoff,
        created_at=created_at,
        tool_version=tool_version,
        months=tuple(planned),
        skipped_months=tuple(skipped),
    )


def read_archive_plan(layout: PersonaLayout, path: Path) -> ArchivePlan:
    payload = _regular_bytes(layout, path, maximum=MAX_PLAN_BYTES)
    plan = ArchivePlan.from_bytes(payload)
    if plan.persona_id != layout.persona_id:
        raise ValidationError("archive plan persona does not match config")
    return plan


def write_archive_plan(layout: PersonaLayout, path: Path, plan: ArchivePlan) -> None:
    if plan.persona_id != layout.persona_id:
        raise ValidationError("archive plan persona does not match config")
    layout.initialize()
    layout.assert_safe(path)
    atomic_write_bytes(layout, path, plan.canonical_bytes())


def _days_for_month(active: ActiveMonth | None, hot: dict[date, SourceDay], month_name: str) -> dict[date, SourceDay]:
    desired = dict(active.days) if active is not None else {}
    desired.update({day: value for day, value in hot.items() if day.strftime("%Y-%m") == month_name})
    return desired


def _active_matches_plan(active: ActiveMonth, month: ArchiveMonthPlan) -> bool:
    if (
        active.generation != month.generation
        or active.archive_sha256 != month.archive_sha256
        or active.manifest_sha256 != month.manifest_sha256
    ):
        return False
    return _plan_matches_days(month, active.days)


def _unlink_hot_file(path: Path) -> None:
    path.unlink()


def _cleanup_hot(layout: PersonaLayout, month: ArchiveMonthPlan, active: ActiveMonth) -> int:
    if not _active_matches_plan(active, month):
        raise ConflictError("active archive does not match the cleanup plan")
    removed = 0
    parent_paths: set[Path] = set()
    for member in month.members:
        path = layout.hot_day(member.memory_date)
        layout.assert_safe(path)
        if not path.exists():
            continue
        payload = _regular_bytes(layout, path, maximum=MAX_SOURCE_BYTES)
        if len(payload) != member.size or _digest(payload) != member.sha256:
            raise ConflictError("hot L2 changed after archive planning")
        _unlink_hot_file(path)
        parent_paths.add(path.parent)
        removed += 1
    for parent in sorted(parent_paths):
        fsync_directory(parent)
        try:
            parent.rmdir()
        except OSError:
            pass
    fsync_directory(layout.hot_root)
    return removed


def apply_archive_plan(
    layout: PersonaLayout,
    plan: ArchivePlan,
    *,
    hot_window_days: int,
    tool_version: str,
) -> dict[str, int]:
    if plan.persona_id != layout.persona_id:
        raise ValidationError("archive plan persona does not match config")
    if plan.tool_version != tool_version:
        raise ValidationError("archive plan tool version does not match runtime")
    if plan.cutoff != hot_cutoff(plan.as_of, hot_window_days):
        raise ValidationError("archive plan cutoff is inconsistent")
    layout.initialize()
    committed = 0
    already_committed = 0
    removed = 0
    archived_days = sum(len(month.members) for month in plan.months)
    if not plan.months:
        return {
            "planned_months": 0,
            "committed_months": 0,
            "already_committed_months": 0,
            "archived_days": 0,
            "removed_hot_files": 0,
        }
    with exclusive_lock(layout, layout.daily_lock):
        for month in plan.months:
            active_map = _active_months(layout)
            current = active_map.get(month.calendar_month)
            if current is not None and _active_matches_plan(current, month):
                already_committed += 1
                continue
            current_generation = current.generation if current is not None else None
            current_manifest = current.manifest_sha256 if current is not None else None
            if current_generation != month.supersedes_generation or current_manifest != month.base_manifest_sha256:
                raise ConflictError("active archive generation changed after planning")
            hot = _hot_days(layout)
            desired = _days_for_month(current, hot, month.calendar_month)
            if not _plan_matches_days(month, desired):
                raise ConflictError("archive source changed after planning")
            bundle = build_archive(
                persona_id=layout.persona_id,
                year=int(month.calendar_month[:4]),
                month=int(month.calendar_month[5:]),
                generation=month.generation,
                created_at=plan.created_at,
                days=[
                    ArchiveDay(day.memory_date, day.payload, day.source_kind, empty_day=day.empty_day)
                    for day in (desired[item.memory_date] for item in month.members)
                ],
                tool_version=plan.tool_version,
                supersedes_generation=month.supersedes_generation,
            )
            manifest = verify_archive(
                bundle.tar_bytes,
                bundle.external_manifest,
                expected_persona_id=layout.persona_id,
            )
            if (
                _digest(bundle.tar_bytes) != month.archive_sha256
                or _digest(bundle.external_manifest) != month.manifest_sha256
                or tuple(item["sha256"] for item in manifest["members"])
                != tuple(item.sha256 for item in month.members)
            ):
                raise ConflictError("staged archive differs from the reviewed plan")
            commit_archive(layout, bundle)
            committed += 1

        documents = load_all_documents(layout)
        RecallIndex(layout).rebuild(documents, source_root_hash=_source_root_hash(documents))
        indexed = RecallIndex(layout).document_fingerprints()
        active_map = _active_months(layout)
        for month in plan.months:
            active = active_map.get(month.calendar_month)
            if active is None or not _active_matches_plan(active, month):
                raise ConflictError("active archive verification failed after commit")
            for member in month.members:
                evidence = indexed.get(member.memory_date)
                if evidence is None or evidence[0] != member.source_kind or evidence[1] != member.sha256:
                    raise ConflictError("index coverage verification failed before hot cleanup")
            removed += _cleanup_hot(layout, month, active)

        documents_after = load_all_documents(layout)
        if [(item.memory_date, item.source_kind, item.content_hash) for item in documents_after] != [
            (item.memory_date, item.source_kind, item.content_hash) for item in documents
        ]:
            raise ConflictError("canonical document set changed during hot cleanup")
        indexed_after = RecallIndex(layout).document_fingerprints()
        for month in plan.months:
            for member in month.members:
                evidence = indexed_after.get(member.memory_date)
                if evidence is None or evidence[0] != member.source_kind or evidence[1] != member.sha256:
                    raise ConflictError("index coverage changed during hot cleanup")
    return {
        "planned_months": len(plan.months),
        "committed_months": committed,
        "already_committed_months": already_committed,
        "archived_days": archived_days,
        "removed_hot_files": removed,
    }


def prune_inactive_archive_generations(layout: PersonaLayout) -> dict[str, int]:
    """Delete only complete, verified archive generations superseded by an active one.

    The active pointer and every active archive are fully verified before any
    deletion. Unknown files, incomplete generation pairs, and months without an
    active pointer fail closed rather than being treated as cleanup candidates.
    """

    layout.initialize()
    removed_files = 0
    removed_bytes = 0
    with exclusive_lock(layout, layout.daily_lock):
        active = _active_months(layout)
        candidates: dict[tuple[str, int], dict[str, Path]] = {}
        for year_path in sorted(layout.archive_root.iterdir()):
            if is_ignored_metadata_entry(year_path):
                continue
            layout.assert_safe(year_path)
            if year_path.is_symlink() or not year_path.is_dir() or re.fullmatch(r"\d{4}", year_path.name) is None:
                raise StorageError("archive tree contains an unsafe entry")
            for path in sorted(year_path.iterdir()):
                if is_ignored_metadata_entry(path):
                    continue
                layout.assert_safe(path)
                match = ARCHIVE_FILE.fullmatch(path.name)
                if match is None or match.group("month")[:4] != year_path.name:
                    raise StorageError("archive tree contains an unsafe entry")
                generation = int(match.group("generation"))
                if generation < 1:
                    raise StorageError("archive generation name is invalid")
                key = (match.group("month"), generation)
                suffix = match.group("suffix")
                if suffix in candidates.setdefault(key, {}):
                    raise StorageError("archive tree contains a duplicate generation member")
                candidates[key][suffix] = path

        removable: list[Path] = []
        for (month, generation), members in sorted(candidates.items()):
            if set(members) != {".tar.gz", ".manifest.json"}:
                raise StorageError("archive tree contains an incomplete generation pair")
            selected = active.get(month)
            if selected is None:
                raise StorageError("archive generation has no active pointer")
            if generation == selected.generation:
                continue
            for path in members.values():
                metadata = path.lstat()
                if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
                    raise StorageError("inactive archive generation is unsafe")
                removable.append(path)
                removed_bytes += metadata.st_size

        for path in removable:
            path.unlink()
            removed_files += 1
        for year_path in sorted(layout.archive_root.iterdir()):
            if year_path.is_dir() and not any(year_path.iterdir()):
                year_path.rmdir()
        fsync_directory(layout.archive_root)
    return {"removed_archive_files": removed_files, "removed_archive_bytes": removed_bytes}


def maintain_archives(
    layout: PersonaLayout,
    *,
    as_of: date,
    hot_window_days: int,
    tool_version: str,
) -> dict[str, int]:
    """Archive eligible complete months and retain only each active generation."""

    plan = build_archive_plan(
        layout,
        as_of=as_of,
        hot_window_days=hot_window_days,
        tool_version=tool_version,
    )
    result = apply_archive_plan(
        layout,
        plan,
        hot_window_days=hot_window_days,
        tool_version=tool_version,
    )
    result.update(prune_inactive_archive_generations(layout))
    return result
