"""MQElite administrative and bounded recall command line."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from mqelite import __version__
from mqelite.archive import commit_archive, verify_archive
from mqelite.archive.lifecycle import (
    apply_archive_plan,
    build_archive_plan,
    maintain_archives,
    read_archive_plan,
    write_archive_plan,
)
from mqelite.archive.bundle import ArchiveBundle
from mqelite.codex.history import MainHistoryClient, UnixMainHistoryTransport, datetime_to_unix_ns
from mqelite.codex.source import DurablePollingSource
from mqelite.codex.transport import RpcError, PollingRpc
from mqelite.config import Config, load_config, load_digest_key
from mqelite.domain.l2 import L2Document, L2SourceCoverage
from mqelite.domain.time_window import MemoryDayWindow, memory_date_for
from mqelite.errors import ConflictError, MainHistoryError, MQEliteError, StorageError, ValidationError
from mqelite.index import IndexedDocument, RecallIndex, load_all_documents
from mqelite.legacy import ExistingDay, ImportPlan, build_import_plan, inspect_source, stage_import
from mqelite.mcp import McpRecallServer, serve_stdio
from mqelite.mcp.server import RecallLimits
from mqelite.pipeline import build_bootstrap_partial_l2_from_segments, build_daily_l2_from_segments
from mqelite.recall import RecallService
from mqelite.storage.atomic import atomic_write_bytes
from mqelite.storage.layout import (
    DataLayout,
    PersonaLayout,
    is_canonical_hot_month_name,
    is_ignored_metadata_entry,
)
from mqelite.storage.reconcile import DailyReconciler

EXIT_VALIDATION = 2
EXIT_CONFLICT = 3
EXIT_DEPENDENCY = 4
EXIT_PERMISSION = 5


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config", type=Path, help="absolute persona-local config path")
    parser.add_argument("--json", action="store_true", help="stable JSON output")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mqelite")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name in ("doctor", "status"):
        child = subparsers.add_parser(name)
        _add_common(child)

    bootstrap = subparsers.add_parser("bootstrap")
    _add_common(bootstrap)
    bootstrap.add_argument("--date")
    bootstrap.add_argument("--dry-run", action="store_true")

    extract = subparsers.add_parser("extract")
    _add_common(extract)
    extract.add_argument("--date", required=True)
    extract.add_argument("--dry-run", action="store_true")

    reconcile = subparsers.add_parser("reconcile")
    _add_common(reconcile)
    reconcile.add_argument("--closed-days", type=int)
    reconcile.add_argument("--dry-run", action="store_true")

    index = subparsers.add_parser("index")
    index_sub = index.add_subparsers(dest="index_command", required=True)
    rebuild = index_sub.add_parser("rebuild")
    _add_common(rebuild)

    archive = subparsers.add_parser("archive")
    archive_sub = archive.add_subparsers(dest="archive_command", required=True)
    archive_plan = archive_sub.add_parser("plan")
    _add_common(archive_plan)
    archive_plan.add_argument("--as-of", required=True)
    archive_plan.add_argument("--plan-out", type=Path, required=True)
    archive_apply = archive_sub.add_parser("apply")
    _add_common(archive_apply)
    archive_apply.add_argument("--plan", type=Path, required=True)
    archive_maintain = archive_sub.add_parser("maintain")
    _add_common(archive_maintain)

    recall = subparsers.add_parser("recall")
    recall_sub = recall.add_subparsers(dest="recall_command", required=True)
    exact = recall_sub.add_parser("exact")
    _add_common(exact)
    exact.add_argument("--date", required=True)
    exact.add_argument("--start-time")
    exact.add_argument("--end-time")
    exact.add_argument("--max-chars", type=int)
    recent = recall_sub.add_parser("recent")
    _add_common(recent)
    recent.add_argument("--through", required=True)
    recent.add_argument("--days", type=int, default=3)
    recent.add_argument("--max-chars", type=int)
    search = recall_sub.add_parser("search")
    _add_common(search)
    search.add_argument("query")
    search.add_argument("--date-from")
    search.add_argument("--date-to")
    search.add_argument("--role", choices=("user", "assistant"))
    search.add_argument("--limit", type=int, default=10)
    search.add_argument("--max-chars", type=int)

    mcp = subparsers.add_parser("mcp")
    mcp_sub = mcp.add_subparsers(dest="mcp_command", required=True)
    serve = mcp_sub.add_parser("serve")
    _add_common(serve)

    legacy = subparsers.add_parser("legacy")
    legacy_sub = legacy.add_subparsers(dest="legacy_command", required=True)
    inspect = legacy_sub.add_parser("inspect")
    _add_common(inspect)
    inspect.add_argument("--source", type=Path, required=True)
    inspect.add_argument("--mapping", required=True)
    plan = legacy_sub.add_parser("plan")
    _add_common(plan)
    plan.add_argument("--source", type=Path, required=True)
    plan.add_argument("--mapping", required=True)
    plan.add_argument("--plan-out", type=Path, required=True)
    stage = legacy_sub.add_parser("import")
    _add_common(stage)
    stage.add_argument("--source", type=Path, required=True)
    stage.add_argument("--plan", type=Path, required=True)
    stage.add_argument("--staging-only", action="store_true", required=True)
    for name in ("verify", "commit"):
        child = legacy_sub.add_parser(name)
        _add_common(child)
        child.add_argument("--plan", type=Path, required=True)
    return parser


def _config(args: argparse.Namespace) -> Config:
    path = args.config
    if path is None:
        env_path = os.environ.get("MQELITE_CONFIG")
        if not env_path:
            raise ValidationError("an absolute config path is required")
        path = Path(env_path)
    return load_config(path)


def _layout(config: Config) -> PersonaLayout:
    return DataLayout(config.data_root).persona(config.persona_id)


def _emit(value: dict[str, object], *, machine: bool) -> None:
    if machine:
        print(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    else:
        for key, item in value.items():
            print(f"{key}={item}")


def _hit_dict(hit) -> dict[str, object]:
    return {
        "date": hit.memory_date.isoformat(),
        "ordinal": hit.ordinal,
        "role": hit.role,
        "timestamp": hit.timestamp,
        "time_precision": hit.time_precision,
        "content": hit.content,
        "score": hit.score,
    }


def _source_root_hash(documents: list[IndexedDocument]) -> str:
    digest = hashlib.sha256()
    for document in documents:
        digest.update(document.memory_date.isoformat().encode())
        digest.update(b"\0")
        digest.update(document.content_hash.encode())
    return digest.hexdigest()


def _open_source(config: Config, digest_key: bytes):
    if config.codex.transport != "unix":
        raise ValidationError("production extraction requires an existing local Unix app-server endpoint")
    rpc = PollingRpc(str(config.codex.endpoint))
    source = DurablePollingSource(
        rpc,
        persona_id=config.persona_id,
        digest_key=digest_key,
        timezone=config.timezone,
    )
    return rpc, source


def _read_hot_documents_without_initializing(layout: PersonaLayout) -> list[L2Document]:
    if not layout.hot_root.exists():
        return []
    layout.assert_safe(layout.hot_root)
    if layout.hot_root.is_symlink() or not layout.hot_root.is_dir():
        raise StorageError("hot source tree is unavailable or unsafe")
    documents: list[L2Document] = []
    for month in sorted(layout.hot_root.iterdir()):
        if is_ignored_metadata_entry(month):
            continue
        layout.assert_safe(month)
        if month.is_symlink() or not month.is_dir() or not is_canonical_hot_month_name(month):
            raise StorageError("hot source tree contains an unsafe entry")
        for candidate in sorted(month.iterdir()):
            if is_ignored_metadata_entry(candidate):
                continue
            layout.assert_safe(candidate)
            if candidate.is_symlink() or not candidate.is_file() or not candidate.name.endswith("_l2.json"):
                raise StorageError("hot source tree contains an unsafe entry")
            raw = candidate.read_bytes()
            if len(raw) > 64 * 1024 * 1024:
                raise ValidationError("hot L2 exceeds the size limit")
            document = L2Document.from_dict(json.loads(raw), expected_agent_id=layout.persona_id)
            if raw != document.canonical_bytes() or candidate != layout.hot_day(document.date):
                raise ValidationError("hot L2 is not canonical at its expected path")
            documents.append(document)
    return documents


def _bootstrap_partial_document(layout: PersonaLayout) -> L2Document | None:
    partial = [
        document
        for document in _read_hot_documents_without_initializing(layout)
        if document.source_coverage is not None
    ]
    if len(partial) > 1:
        raise ValidationError("more than one bootstrap partial L2 exists")
    return partial[0] if partial else None


def _bootstrap_one(
    config: Config,
    *,
    dry_run: bool,
    now: datetime | None = None,
    memory_date_override: date | None = None,
) -> dict[str, object]:
    now = now or datetime.now(ZoneInfo(config.timezone))
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValidationError("bootstrap time must include a UTC offset")
    now = now.astimezone(ZoneInfo(config.timezone))
    current_memory_date = memory_date_for(now, timezone=config.timezone, boundary=config.day_boundary)
    memory_date = memory_date_override or current_memory_date
    if memory_date > current_memory_date:
        raise ValidationError("bootstrap memory day cannot be in the future")
    window = MemoryDayWindow.for_date(
        memory_date,
        timezone=config.timezone,
        boundary=config.day_boundary,
    )
    day_start = datetime_to_unix_ns(window.start)
    snapshot_end = datetime_to_unix_ns(min(now, window.end))
    if snapshot_end - day_start < 1_000_000_000:
        raise ValidationError("bootstrap snapshot interval is too short")

    layout = _layout(config)
    documents = _read_hot_documents_without_initializing(layout)
    existing = [document for document in documents if document.source_coverage is not None]
    if len(existing) > 1 or (not existing and documents):
        raise ValidationError("bootstrap partial is allowed only before the first native L2")
    if existing and existing[0].date != memory_date:
        raise ValidationError("bootstrap partial already exists for an earlier memory day")

    key = load_digest_key(config)
    history = MainHistoryClient(
        UnixMainHistoryTransport(config.codex.main_history_endpoint),
        expected_persona=config.persona_id,
    )
    probe_start = max(day_start, snapshot_end - 1_000_000_000)
    probe = history.fetch_segments_with_coverage(probe_start, snapshot_end)
    coverage_start = probe.coverage.available_from_unix_ns
    if not day_start < coverage_start < snapshot_end:
        raise ValidationError("Router coverage does not require a partial bootstrap day")
    fetched = history.fetch_segments_with_coverage(coverage_start, snapshot_end)
    if (
        fetched.coverage.available_from_unix_ns != coverage_start
        or fetched.coverage.origin != probe.coverage.origin
    ):
        raise ValidationError("Router bootstrap coverage changed during extraction")
    if existing:
        prior = existing[0].source_coverage
        assert prior is not None
        if (
            int(prior.start_unix_ns) != coverage_start
            or prior.router_origin != fetched.coverage.origin
            or int(prior.end_unix_ns) > snapshot_end
        ):
            raise ValidationError("existing bootstrap partial provenance does not match Router")

    rpc, source = _open_source(config, key)
    try:
        build = build_bootstrap_partial_l2_from_segments(
            source,
            segments=fetched.segments,
            memory_date=memory_date,
            coverage_start_unix_ns=coverage_start,
            coverage_end_unix_ns=snapshot_end,
            router_origin=fetched.coverage.origin,
            timezone=config.timezone,
            boundary=config.day_boundary,
        )
    finally:
        rpc.close()
    result: dict[str, object] = {
        "memory_date": memory_date.isoformat(),
        "event_count": build.event_count,
        "source_hash": build.source_hash,
        "dry_run": dry_run,
        "coverage_kind": "router_bootstrap_partial",
        "router_origin": fetched.coverage.origin,
    }
    if not dry_run:
        reconciled = DailyReconciler(layout).reconcile(build.document, source_hash=build.source_hash)
        RecallIndex(layout).replace_document(IndexedDocument.from_native(build.document))
        result.update(changed=reconciled.changed, state_repaired=reconciled.state_repaired)
    return result


def _extract_one(config: Config, memory_date: date, *, dry_run: bool,
                 source: DurablePollingSource | None = None) -> dict[str, object]:
    history = MainHistoryClient(
        UnixMainHistoryTransport(config.codex.main_history_endpoint),
        expected_persona=config.persona_id,
    )
    layout = _layout(config)
    existing = next(
        (
            document
            for document in _read_hot_documents_without_initializing(layout)
            if document.date == memory_date
        ),
        None,
    )
    coverage: L2SourceCoverage | None = existing.source_coverage if existing is not None else None
    if coverage is None:
        segments = history.fetch_memory_day(
            memory_date,
            timezone_name=config.timezone,
            boundary=config.day_boundary,
        )
    else:
        window = MemoryDayWindow.for_date(
            memory_date,
            timezone=config.timezone,
            boundary=config.day_boundary,
        )
        if datetime.now(timezone.utc) < window.end.astimezone(timezone.utc):
            raise ValidationError("bootstrap partial day is not closed yet")
        coverage_start = int(coverage.start_unix_ns)
        coverage_end = datetime_to_unix_ns(window.end)
        fetched = history.fetch_segments_with_coverage(coverage_start, coverage_end)
        if (
            fetched.coverage.available_from_unix_ns != coverage_start
            or fetched.coverage.origin != coverage.router_origin
        ):
            raise ValidationError("bootstrap partial provenance no longer matches Router")
        segments = fetched.segments
    rpc = None
    if source is None:
        rpc, source = _open_source(config, load_digest_key(config))
    try:
        if coverage is None:
            build = build_daily_l2_from_segments(
                source,
                segments=segments,
                memory_date=memory_date,
                timezone=config.timezone,
                boundary=config.day_boundary,
            )
        else:
            build = build_bootstrap_partial_l2_from_segments(
                source,
                segments=segments,
                memory_date=memory_date,
                coverage_start_unix_ns=int(coverage.start_unix_ns),
                coverage_end_unix_ns=datetime_to_unix_ns(window.end),
                router_origin=coverage.router_origin,
                timezone=config.timezone,
                boundary=config.day_boundary,
            )
    finally:
        if rpc is not None:
            rpc.close()
    result: dict[str, object] = {
        "memory_date": memory_date.isoformat(),
        "event_count": build.event_count,
        "source_hash": build.source_hash,
        "dry_run": dry_run,
    }
    if not dry_run:
        reconciled = DailyReconciler(layout).reconcile(build.document, source_hash=build.source_hash)
        RecallIndex(layout).replace_document(IndexedDocument.from_native(build.document))
        result.update(changed=reconciled.changed, state_repaired=reconciled.state_repaired)
    return result


def _legacy_staging(layout: PersonaLayout, plan: ImportPlan) -> Path:
    digest = hashlib.sha256(plan.canonical_bytes()).hexdigest()[:16]
    return layout.quarantine_root / f"legacy-staging-{digest}"


def _read_plan(layout: PersonaLayout, path: Path) -> ImportPlan:
    layout.assert_safe(path)
    if path.is_symlink() or not path.is_file():
        raise StorageError("legacy plan must be a protected regular file")
    return ImportPlan.from_bytes(path.read_bytes())


def _active_generations(layout: PersonaLayout) -> tuple[dict[str, int], set[str]]:
    path = layout.state_root / "archive-active.json"
    if not path.exists():
        return {}, set()
    layout.assert_safe(path)
    value = json.loads(path.read_bytes())
    months = value.get("months") if isinstance(value, dict) else None
    if not isinstance(months, dict):
        raise ValidationError("active archive pointer is invalid")
    active = {month: entry["generation"] for month, entry in months.items() if isinstance(entry, dict)}
    return active, set(active)


def run(args: argparse.Namespace) -> int:
    config = _config(args)
    layout = _layout(config)
    command = args.command
    if command == "doctor":
        key_ok = len(load_digest_key(config)) >= 32
        with closing(sqlite3.connect(":memory:")) as connection:
            connection.execute("CREATE VIRTUAL TABLE probe USING fts5(value)")
        _emit(
            {
                "config": "valid",
                "persona_scope": "valid",
                "digest_key": key_ok,
                "main_history": "configured",
                "fts5": True,
                "endpoint_kind": config.codex.transport,
            },
            machine=args.json,
        )
        return 0
    if command == "status":
        layout.initialize()
        documents = load_all_documents(layout)
        _emit(
            {
                "persona_id": config.persona_id,
                "indexed_source_days": len(documents),
                "data_root": "configured",
                "main_history": "configured",
            },
            machine=args.json,
        )
        return 0
    if command == "bootstrap":
        _emit(
            _bootstrap_one(
                config,
                dry_run=args.dry_run,
                memory_date_override=date.fromisoformat(args.date) if args.date else None,
            ),
            machine=args.json,
        )
        return 0
    if command == "extract":
        _emit(_extract_one(config, date.fromisoformat(args.date), dry_run=args.dry_run), machine=args.json)
        return 0
    if command == "reconcile":
        closed_days = args.closed_days or config.reconcile_closed_days
        if not 1 <= closed_days <= 30:
            raise ValidationError("closed_days is outside the supported range")
        local_now = datetime.now(ZoneInfo(config.timezone))
        current_memory = local_now.date() if local_now.time() >= config.day_boundary else local_now.date() - timedelta(days=1)
        results = []
        bootstrap_document = _bootstrap_partial_document(layout)
        rpc, source = None, None
        try:
            for offset in range(1, closed_days + 1):
                candidate = current_memory - timedelta(days=offset)
                if bootstrap_document is not None and candidate < bootstrap_document.date:
                    results.append({"memory_date": candidate.isoformat(), "skipped": "pre_router_bootstrap"})
                    continue
                if source is None:
                    rpc, source = _open_source(config, load_digest_key(config))
                results.append(_extract_one(config, candidate, dry_run=args.dry_run, source=source))
        finally:
            if rpc is not None:
                rpc.close()
        _emit({"days": results, "count": len(results)}, machine=args.json)
        return 0
    if command == "index":
        documents = load_all_documents(layout)
        RecallIndex(layout).rebuild(documents, source_root_hash=_source_root_hash(documents))
        _emit({"rebuilt": True, "document_count": len(documents)}, machine=args.json)
        return 0
    if command == "archive":
        if args.archive_command == "maintain":
            current_memory_date = memory_date_for(
                datetime.now(ZoneInfo(config.timezone)),
                timezone=config.timezone,
                boundary=config.day_boundary,
            )
            _emit(
                maintain_archives(
                    layout,
                    as_of=current_memory_date,
                    hot_window_days=config.hot_window_days,
                    tool_version=__version__,
                ),
                machine=args.json,
            )
            return 0
        if args.archive_command == "plan":
            archive_as_of = date.fromisoformat(args.as_of)
            current_memory_date = memory_date_for(
                datetime.now(ZoneInfo(config.timezone)),
                timezone=config.timezone,
                boundary=config.day_boundary,
            )
            if archive_as_of > current_memory_date:
                raise ValidationError("archive as-of date cannot be in the future")
            plan = build_archive_plan(
                layout,
                as_of=archive_as_of,
                hot_window_days=config.hot_window_days,
                tool_version=__version__,
            )
            write_archive_plan(layout, args.plan_out, plan)
            _emit(
                {
                    "plan_sha256": hashlib.sha256(plan.canonical_bytes()).hexdigest(),
                    "planned_months": len(plan.months),
                    "planned_days": sum(len(month.members) for month in plan.months),
                    "skipped_months": [
                        {"calendar_month": month, "reason": reason}
                        for month, reason in plan.skipped_months
                    ],
                },
                machine=args.json,
            )
            return 0
        plan = read_archive_plan(layout, args.plan)
        current_memory_date = memory_date_for(
            datetime.now(ZoneInfo(config.timezone)),
            timezone=config.timezone,
            boundary=config.day_boundary,
        )
        if plan.as_of > current_memory_date:
            raise ValidationError("archive plan as-of date cannot be in the future")
        _emit(
            apply_archive_plan(
                layout,
                plan,
                hot_window_days=config.hot_window_days,
                tool_version=__version__,
            ),
            machine=args.json,
        )
        return 0
    if command == "recall":
        recall = RecallService(RecallIndex(layout))
        max_chars = args.max_chars or config.recall.default_max_chars
        if max_chars > config.recall.hard_max_chars:
            raise ValidationError("max_chars exceeds the configured hard bound")
        if args.recall_command == "exact":
            from datetime import time as Time

            start = Time.fromisoformat(args.start_time) if args.start_time else None
            end = Time.fromisoformat(args.end_time) if args.end_time else None
            hits = recall.exact(date.fromisoformat(args.date), window_start=start, window_end=end, max_chars=max_chars)
        elif args.recall_command == "recent":
            if args.days > config.recall.max_recent_days:
                raise ValidationError("recent days exceeds the configured bound")
            hits = recall.recent(through=date.fromisoformat(args.through), days=args.days, max_chars=max_chars)
        else:
            hits = recall.search(
                args.query,
                date_from=date.fromisoformat(args.date_from) if args.date_from else None,
                date_to=date.fromisoformat(args.date_to) if args.date_to else None,
                role=args.role,
                limit=min(args.limit, config.recall.max_search_hits),
                max_chars=max_chars,
            )
        print(json.dumps({"items": [_hit_dict(hit) for hit in hits]}, ensure_ascii=False, separators=(",", ":")))
        return 0
    if command == "mcp":
        key = load_digest_key(config)
        limits = RecallLimits(
            config.recall.default_max_chars,
            config.recall.hard_max_chars,
            config.recall.max_recent_days,
            config.recall.max_search_hits,
        )
        serve_stdio(McpRecallServer(RecallIndex(layout), cursor_secret=key, limits=limits))
        return 0
    if command == "legacy":
        if args.legacy_command in {"inspect", "plan"}:
            if args.mapping != config.persona_id:
                raise ValidationError("explicit legacy mapping must match the configured persona")
            inspected = inspect_source(args.source, mapped_agent_id=args.mapping)
            if args.legacy_command == "inspect":
                _emit(
                    {
                        "source_sha256": inspected.source_sha256,
                        "source_size": inspected.source_size,
                        "member_count": len(inspected.members),
                        "dates": [member.memory_date.isoformat() for member in inspected.members],
                    },
                    machine=args.json,
                )
                return 0
            existing_documents = load_all_documents(layout)
            existing = {
                item.memory_date: ExistingDay(item.source_kind, item.content_hash)
                for item in existing_documents
            }
            _active, immutable = _active_generations(layout)
            plan = build_import_plan(
                inspected,
                imported_at=datetime.now(timezone.utc),
                existing=existing,
                immutable_months=immutable,
            )
            layout.initialize()
            layout.assert_safe(args.plan_out)
            atomic_write_bytes(layout, args.plan_out, plan.canonical_bytes())
            _emit(
                {
                    "plan_sha256": hashlib.sha256(plan.canonical_bytes()).hexdigest(),
                    "entry_count": len(plan.entries),
                    "conflict_count": sum(entry.action.startswith("conflict_") for entry in plan.entries),
                },
                machine=args.json,
            )
            return 0
        plan = _read_plan(layout, args.plan)
        staging = _legacy_staging(layout, plan)
        if args.legacy_command == "import":
            layout.initialize()
            active, _immutable = _active_generations(layout)
            months = {entry.memory_date.strftime("%Y-%m") for entry in plan.entries if entry.action.startswith("stage")}
            generations = {month: active.get(month, 0) + 1 for month in months}
            bundles = stage_import(args.source, plan, generation_by_month=generations, tool_version=__version__)
            for month, bundle in bundles.items():
                year, numeric_month = month.split("-")
                generation = generations[month]
                target_root = staging / month
                atomic_write_bytes(layout, target_root / f"{month}.g{generation:04d}.tar.gz", bundle.tar_bytes)
                atomic_write_bytes(layout, target_root / f"{month}.g{generation:04d}.manifest.json", bundle.external_manifest)
            atomic_write_bytes(layout, staging / "plan.json", plan.canonical_bytes())
            _emit({"staged_months": sorted(bundles), "staging": "protected"}, machine=args.json)
            return 0
        plan_copy = staging / "plan.json"
        if not plan_copy.exists() or plan_copy.read_bytes() != plan.canonical_bytes():
            raise ConflictError("staged import does not match the supplied plan")
        manifests = sorted(staging.glob("*/*.manifest.json"))
        if not manifests and any(entry.action.startswith("stage") for entry in plan.entries):
            raise ValidationError("staged import products are missing")
        verified: list[tuple[ArchiveBundle, dict[str, object]]] = []
        for manifest_path in manifests:
            tar_path = manifest_path.with_name(manifest_path.name.replace(".manifest.json", ".tar.gz"))
            bundle = ArchiveBundle(tar_path.read_bytes(), b"", manifest_path.read_bytes())
            metadata = verify_archive(bundle.tar_bytes, bundle.external_manifest, expected_persona_id=config.persona_id)
            verified.append((bundle, metadata))
        if args.legacy_command == "verify":
            _emit({"verified": True, "month_count": len(verified)}, machine=args.json)
            return 0
        for bundle, _metadata in verified:
            commit_archive(layout, bundle)
        _emit({"committed": True, "month_count": len(verified)}, machine=args.json)
        return 0
    raise ValidationError("unsupported command")


def main(argv: list[str] | None = None) -> int:
    if argv == []:
        build_parser().print_help()
        return 0
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except ConflictError:
        print("mqelite: conflict; no automatic merge or commit was performed", file=sys.stderr)
        return EXIT_CONFLICT
    except PermissionError:
        print("mqelite: permission denied", file=sys.stderr)
        return EXIT_PERMISSION
    except StorageError:
        print("mqelite: protected storage is unavailable or unsafe", file=sys.stderr)
        return EXIT_PERMISSION
    except MainHistoryError as exc:
        classification = "retryable" if exc.retryable else "permanent"
        print(f"mqelite: canonical main history {classification} failure ({exc.code})", file=sys.stderr)
        return EXIT_DEPENDENCY if exc.retryable else EXIT_VALIDATION
    except RpcError:
        print("mqelite: Codex app-server request failed", file=sys.stderr)
        return EXIT_DEPENDENCY
    except (ValidationError, ValueError):
        print("mqelite: validation failed", file=sys.stderr)
        return EXIT_VALIDATION
    except (sqlite3.OperationalError, OSError):
        print("mqelite: required local capability is unavailable", file=sys.stderr)
        return EXIT_DEPENDENCY


if __name__ == "__main__":
    raise SystemExit(main())
