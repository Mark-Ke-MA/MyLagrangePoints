#!/usr/bin/env python3
"""Read-only persona sources -> an allowlisted dashboard snapshot.

All writes are confined to the explicit output/cache directory. No service calls,
control sockets, chat API requests, keys, or production writes are used.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, time as walltime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
import time
import tomllib
from zoneinfo import ZoneInfo
import turn_lengths

PERSONAS = {
    "system": ("系统员", "System", "系统 · 系统协调", "#22c55e"),
    "pathway": ("求职顾问", "Pathway", "求职 · 职业发展", "#f472b6"),
    "coding": ("代码助手", "Coding", "代码 · 代码工程", "#ef4444"),
    "research": ("科研助手", "Research", "科研 · 学术写作", "#eab308"),
    "life": ("生活官", "Life", "生活 · 生活助理", "#3b82f6"),
    "tester": ("TESTER", "TESTER", "测试组 · 集成测试", "#626a70"),
}
# Doctor-confirmed birthdays, ordered chronologically above (System first on
# the shared March 17 birthday). TESTER has no confirmed birthday and stays last.
HISTORY_STARTS = {"system": "2026-03-17", "pathway": "2026-03-17",
                  "coding": "2026-03-21", "research": "2026-04-29",
                  "life": "2026-09-08"}
UTC = timezone.utc
AVATAR_ROOT = Path(__file__).parent / "web/avatars"
AVATAR_EXTENSIONS = (".png", ".webp", ".jpg", ".jpeg")
BACKUPVOLUME = Path("/Volumes/SSD_2TB_BackupVolume")


def volume_summary(path: Path) -> dict:
    """A leftover mountpoint directory is not a mounted external volume."""
    try:
        if path.stat().st_dev == path.parent.stat().st_dev:
            return {"backupvolume": "unmounted", "backupvolume_reason": "挂载点未挂载外接卷"}
        disk = shutil.disk_usage(path)
        return {"backupvolume": "mounted", "backupvolume_free_bytes": disk.free,
                "backupvolume_total_bytes": disk.total}
    except FileNotFoundError:
        return {"backupvolume": "unmounted", "backupvolume_reason": "挂载点不存在"}
    except OSError as exc:
        return {"backupvolume": "unknown", "backupvolume_reason": f"读取失败：{type(exc).__name__}"}


def avatar_url(identity: str) -> str | None:
    for extension in AVATAR_EXTENSIONS:
        if (AVATAR_ROOT / (identity + extension)).is_file():
            return f"/avatars/{identity}{extension}"
    return None


def iso(value: float | None) -> str | None:
    return datetime.fromtimestamp(value, UTC).isoformat() if value is not None else None


def memory_window(now: datetime, tz: str, boundary: str) -> tuple[str, datetime]:
    local = now.astimezone(ZoneInfo(tz))
    boundary_time = walltime.fromisoformat(boundary)
    day = local.date() - timedelta(days=local.time().replace(tzinfo=None) < boundary_time)
    return day.isoformat(), datetime.combine(day, boundary_time, ZoneInfo(tz))


def atomic_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def read_json(path: Path) -> dict:
    return json.loads(path.read_text())


def readonly(path: Path):
    connection = sqlite3.connect(path.resolve(strict=True).as_uri() + "?mode=ro", uri=True, timeout=2)
    connection.execute("PRAGMA query_only=ON")
    return closing(connection)


def unknown_persona(identity: str, reason: str = "尚未接入摘要") -> dict:
    name, english, duty, color = PERSONAS[identity]
    return {"id": identity, "name": name, "english": english, "duty": duty,
            "color": color, "avatar": avatar_url(identity), "connected": False, "reason": reason, "sampled_at": None,
            "generation": None, "components": {}, "history": [], "issues": [], "details": {}}


def apply_history_start(persona: dict) -> dict:
    start = HISTORY_STARTS.get(persona["id"])
    if start:
        persona["history_start"] = start
        persona["history"] = [
            {**point, "count": None, "kind": "not_born", "reason": "尚未诞生"}
            if point["date"] < start else point for point in persona["history"]]
    return persona


def grouped_history(rows: list, coverage: dict) -> list[dict]:
    return [{"date": day, "count": count,
             "kind": "complete" if coverage.get(day, {}).get("status") == "complete" else "indexed"}
            for day, count in rows]


def _event_count(raw: bytes, start: float, end: float) -> tuple[int, float | None, bool]:
    count = 0
    oldest = None
    voice = False
    for line in raw.splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        timestamp = row.get("timestamp")
        if not timestamp:
            continue
        stamp = datetime.fromisoformat(timestamp).timestamp()
        oldest = stamp if oldest is None else min(oldest, stamp)
        if start <= stamp < end:
            payload = row.get("payload", {})
            if row.get("type") == "event_msg" and payload.get("type") == "user_message":
                count += 1
            if row.get("type") == "realtime_item":
                item = payload.get("item", payload)
                if item.get("type") == "transcript_segment" and item.get("role") == "user":
                    voice = True
    return count, oldest, voice


def scan_rollout(path: Path, thread: str, start: float, end: float,
                 cache: dict, budget: int) -> tuple[int, bool, int, bool]:
    """Tail-first bootstrap, then append-only reads. Never reread the whole main.

    Raw event counts are provisional text activity, not MQElite coverage. Cache
    stores offsets/counts only. Incomplete JSONL writes wait for their newline.
    """
    stat = path.stat()
    entry = cache.get(thread)
    identity = [stat.st_dev, stat.st_ino, start, None if end == float("inf") else end]
    if not entry or entry["identity"] != identity or stat.st_size < entry["forward"]:
        with path.open("rb") as stream:
            first = stream.readline(1024 * 1024)
            meta = json.loads(first)
            if meta.get("type") != "session_meta" or meta.get("payload", {}).get("id") != thread:
                raise ValueError("rollout identity mismatch")
            stream.seek(max(0, stat.st_size - 1))
            if stream.read(1) == b"\n":
                complete_end = stat.st_size
            else:
                stream.seek(max(0, stat.st_size - min(budget, 65536)))
                tail = stream.read(min(budget, 65536))
                newline = tail.rfind(b"\n")
                if newline < 0:
                    raise ValueError("incomplete rollout record exceeds the bootstrap limit")
                complete_end = stat.st_size - len(tail) + newline + 1
        entry = {"identity": identity, "forward": complete_end, "backfill": complete_end,
                 "count": 0, "complete": False, "voice": False}
        cache[thread] = entry
    used = 0
    with path.open("rb") as stream:
        # New appended records take priority over historical catch-up.
        stream.seek(entry["forward"])
        while used < budget // 2:
            offset = stream.tell()
            line = stream.readline(budget // 2 - used + 1)
            if not line or not line.endswith(b"\n") or used + len(line) > budget // 2:
                stream.seek(offset)
                break
            count, _, voice = _event_count(line, start, end)
            entry["count"] += count
            entry["voice"] |= voice
            entry["forward"] = stream.tell()
            used += len(line)
        if not entry["complete"]:
            stop = entry["backfill"]
            begin = max(0, stop - (budget - used))
            stream.seek(begin)
            raw = stream.read(stop - begin)
            used += len(raw)
            if begin:
                first_newline = raw.find(b"\n")
                if first_newline < 0:
                    raise ValueError("rollout record exceeds the live read budget")
                begin += first_newline + 1
                raw = raw[first_newline + 1:]
            count, oldest, voice = _event_count(raw, start, end)
            entry["count"] += count
            entry["voice"] |= voice
            entry["backfill"] = begin
            entry["complete"] = begin == 0 or (oldest is not None and oldest < start)
    caught_up = entry["forward"] >= stat.st_size
    return entry["count"], entry["complete"] and caught_up, used, entry["voice"]


def live_count(root: Path, now: datetime, start: datetime, cache: dict, budget: int) -> dict:
    with readonly(root / "state/router/router.db") as db:
        epochs = db.execute("SELECT generation,thread_id,effective_from_ns FROM main_epochs ORDER BY generation").fetchall()
        baseline = db.execute("SELECT generation,thread_id,observed_from_ns FROM main_history_baseline").fetchall()
    all_epochs = sorted(baseline + epochs, key=lambda row: row[2])
    segments = []
    for index, (_, thread, ns) in enumerate(all_epochs):
        lower = max(start.timestamp(), ns / 1e9)
        upper = all_epochs[index + 1][2] / 1e9 if index + 1 < len(all_epochs) else float("inf")
        if lower < min(upper, now.timestamp()):
            segments.append((thread, lower, upper))
    if not segments:
        raise ValueError("no canonical main epoch for the open day")
    total, complete, used, voice = 0, True, 0, False
    with readonly(root / "home/state_5.sqlite") as db:
        for thread, lower, upper in segments:
            row = db.execute("SELECT rollout_path FROM threads WHERE id=?", (thread,)).fetchone()
            if not row:
                raise ValueError("canonical main rollout unavailable")
            path = Path(row[0]).resolve(strict=True)
            allowed = [root / "home/sessions", root / "home/archived_sessions"]
            if not any(path.is_relative_to(folder.resolve()) for folder in allowed):
                raise ValueError("rollout outside persona session roots")
            count, caught_up, consumed, has_voice = scan_rollout(
                path, thread, lower, upper, cache, max(4096, budget // len(segments)))
            total += count
            complete &= caught_up
            used += consumed
            voice |= has_voice
    return {"count": total if complete and not voice else None,
            "kind": "provisional" if complete and not voice else "pending",
            "reason": "暂定文本事件；闭日后以 MQElite 为准" if complete and not voice else
                      "包含语音，等待正式记忆计数" if voice else "有界扫描正在追平",
            "read_bytes": used}


def collect_persona(identity: str, root: Path, cache_dir: Path, now: datetime,
                    live_budget: int) -> dict:
    result = unknown_persona(identity)
    errors = result["issues"]
    cache_path = cache_dir / f"{identity}.json"
    cache = read_json(cache_path) if cache_path.exists() else {}
    config = read_json(root / "config/deployment.json")
    if config["persona"] != identity or Path(config["root"]).resolve() != root.resolve():
        raise ValueError("deployment persona/root mismatch")
    mq = tomllib.loads((root / "config/mqelite.toml").read_text()) if identity != "tester" else {}
    tz = mq.get("timezone", config.get("timezone", "Europe/London"))
    boundary = mq.get("day_boundary", "03:00:00")
    day, start = memory_window(now, tz, boundary)
    result.update(connected=True, collected_at=now.isoformat(), day=day,
                  timezone=tz, boundary=boundary, reason=None)

    def state(name: str) -> dict:
        try:
            return read_json(root / "state" / name)
        except (OSError, ValueError) as exc:
            errors.append({"source": name, "message": f"{type(exc).__name__}: 无法读取或解析"})
            return {}

    health, gui = state("runtime-health.json"), state("gui-host.json")
    maintenance = state("maintenance.json")
    components = maintenance.get("components", {})
    memory = components.get("memory", {})
    backup = components.get("backup", {})
    cleanup = components.get("cleanup", {})
    coverage = state("memory-coverage.json") if identity != "tester" else {}
    weekly = state("backup-weekly.json") if config.get("backup", {}).get("enabled") else {}
    days = coverage.get("days", {})
    complete_days = sorted(key for key, item in days.items() if item.get("status") == "complete")
    pending = sorted(key for key, item in days.items() if item.get("status") == "pending")
    result.update(sampled_at=iso(health.get("sampled_at")), gui_sampled_at=iso(gui.get("sampled_at")),
                  generation=health.get("main", {}).get("generation"))
    result["components"] = {
        "runtime": {"status": health.get("status", "unknown"), "code": health.get("code"),
                    "gui_phase": gui.get("phase", "unknown"),
                    "binding_matches": health.get("main") == gui.get("main") if health and gui else None},
        "memory": {"status": memory.get("status", "unknown"), "enabled": config.get("memory", {}).get("enabled", identity != "tester"),
                   "through": complete_days[-1] if complete_days else None,
                   "pending_days": pending, "last_success_at": iso(memory.get("last_success_at"))},
        "backup": {"status": backup.get("status", "unknown"), "enabled": config.get("backup", {}).get("enabled", False),
                   "reason": backup.get("reason"), "last_success_at": iso(weekly.get("last_success")),
                   "pending": weekly.get("pending") is not None,
                   "coverage": weekly.get("coverage", {}).get("status"),
                   "through": weekly.get("coverage", {}).get("through")},
        "cleanup": {"status": cleanup.get("status", "unknown"), "enabled": config.get("cleanup", {}).get("enabled", False),
                    "unresolved_deletes": cleanup.get("summary", {}).get("unresolved_deletes"),
                    "last_success_at": iso(cleanup.get("last_success_at"))},
    }
    result["details"] = {"backend_version": health.get("version"), "thread_id": health.get("main", {}).get("thread_id"),
                         "maintenance_status": maintenance.get("status"), "active_component": maintenance.get("active_component"),
                         "retry_count": maintenance.get("retry_count"), "next_retry_at": iso(maintenance.get("next_retry_at")),
                         "last_maintenance_at": iso(maintenance.get("finished_at")),
                         "platforms": [], "release": (root / "current").resolve().name}
    try:
        with readonly(root / "state/router/router.db") as db:
            result["details"]["platforms"] = [{"platform": p, "state": s, "count": n} for p, s, n in
                db.execute("SELECT platform,state,COUNT(*) FROM turn_jobs GROUP BY platform,state")]
    except (OSError, sqlite3.Error) as exc:
        errors.append({"source": "platform_metadata", "message": type(exc).__name__})
    if identity != "tester":
        index = Path(config["memory_root"]) / "personas" / identity / "index/recall.sqlite3"
        try:
            measured = turn_lengths.measure(identity, index, cache_dir / "turn_lengths", day)
            result["history"] = grouped_history(measured.pop("daily_user_counts"), days)
            result["turn_lengths"] = measured
            cache.pop("history", None)
            cache.pop("history_signature", None)
        except (OSError, ValueError, KeyError, sqlite3.Error, RuntimeError) as exc:
            errors.append({"source": "recall_index", "message": type(exc).__name__})
            result["turn_lengths"] = {"connected": False, "points": [],
                                      "reason": f"统计读取失败：{type(exc).__name__}"}
        try:
            if cache.get("live_day") != day:
                cache["rollouts"] = {}
                cache["live_day"] = day
            live = live_count(root, now, start, cache.setdefault("rollouts", {}), live_budget)
        except (OSError, ValueError, sqlite3.Error) as exc:
            live = {"count": None, "kind": "pending", "reason": f"暂定计数不可用：{type(exc).__name__}"}
            errors.append({"source": "live_count", "message": str(exc) if isinstance(exc, ValueError) else type(exc).__name__})
        result["history"].append({"date": day, **live})
    atomic_json(cache_path, cache)
    return apply_history_start(result)


def collect(roots: dict[str, Path], output: Path, cache_dir: Path, live_budget: int) -> dict:
    started = time.perf_counter()
    now = datetime.now(UTC)
    personas = []
    for identity in PERSONAS:
        if identity not in roots:
            personas.append(unknown_persona(identity))
            continue
        try:
            personas.append(collect_persona(identity, roots[identity], cache_dir, now, live_budget))
        except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
            personas.append(unknown_persona(identity, f"摘要读取失败：{type(exc).__name__}"))
    disk = shutil.disk_usage(output.parent)
    result = {"schema": 1, "mode": "snapshot", "generated_at": now.isoformat(),
              "source_label": "真实只读摘要", "host": {"name": "HomeHost", "disk_free_bytes": disk.free,
              "disk_total_bytes": disk.total, **volume_summary(BACKUPVOLUME)}, "personas": personas,
              "collection_ms": round((time.perf_counter() - started) * 1000, 2)}
    result["turn_lengths"] = {"schema": 1, "generated_at": now.isoformat(),
        "before_memory_day": memory_window(now, "Europe/London", "03:00:00")[0],
        "method": "reconstructed_visible_exchange",
        "counting": "unicode_non_whitespace_characters_in_saved_content",
        "personas": [{"id": p["id"], "name": p["name"], "color": p["color"],
            **p.pop("turn_lengths", {"connected": False, "points": [], "reason": p["reason"] or "未取得统计"})}
            for p in personas if p["id"] != "tester"]}
    atomic_json(output, result)
    return result


def main() -> None:
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--persona", action="append", choices=PERSONAS, help="explicitly selected personas only")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--home", type=Path, default=Path("/Users/owner"), help="owner home; fixture root in tests")
    parser.add_argument("--live-budget-mib", type=int, default=4, choices=range(1, 33), metavar="1..32")
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    roots = {identity: args.home / f".codex-{identity}" for identity in (args.persona or ["system"])}
    result = collect(roots, args.output, args.cache, args.live_budget_mib * 1024 * 1024)
    print(json.dumps({"output": str(args.output), "collection_ms": result["collection_ms"],
                      "personas": [{"id": p["id"], "connected": p["connected"],
                                    "history_days": len(p["history"]), "issues": p["issues"]} for p in result["personas"]]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
