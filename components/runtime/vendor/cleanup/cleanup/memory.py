"""Read canonical MQElite L2 days and their declared source coverage."""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo
import hashlib
import io
import json
from pathlib import Path
import tarfile


def memory_date(instant, zone, boundary):
    local = datetime.fromtimestamp(instant, zone)
    return local.date() - timedelta(days=local.time() < boundary)


def required_days(segments, tid, zone, boundary):
    days = set()
    for s in segments:
        if s.thread_id != tid:
            continue
        first = memory_date(s.start_unix_ns // 1_000_000_000, zone, boundary)
        # Epoch intervals are half-open; do not add the following day at 03:00.
        end_seconds = (s.end_unix_ns - 1) // 1_000_000_000
        last = memory_date(end_seconds, zone, boundary)
        while first <= last:
            days.add(first)
            first += timedelta(days=1)
    return days


def release_reasons(days, evidence, now, timezone='Europe/London', boundary='03:00', closed_days=3, coverage_floor=None):
    zone = ZoneInfo(timezone)
    wall = time.fromisoformat(boundary)
    oldest = memory_date(now, zone, wall) - timedelta(days=closed_days)
    if not days:
        return ['mqelite_epoch_days_missing']
    if max(days) >= oldest:
        return ['mqelite_read_window']
    for day in sorted(days):
        proof = evidence.get(day)
        if proof is None:
            return ['mqelite_day_missing']
        end = datetime.combine(day + timedelta(days=1), wall, zone).timestamp()
        if proof.get('coverage_end') is not None and proof['coverage_end'] < end:
            return ['mqelite_partial_day']
        if proof.get('coverage_start') is not None and (coverage_floor is None or proof['coverage_start'] > coverage_floor):
            return ['mqelite_partial_coverage']
    return []


def load_evidence(config, persona, days):
    from mqelite.domain.l2 import L2Document
    from mqelite.storage.layout import DataLayout
    from mqelite.archive.bundle import verify_archive
    layout = DataLayout(Path(config['data_root'])).persona(persona)
    docs = {}
    def accept(raw):
        value = json.loads(raw)
        if value.get('schema_version') != 'mqelite.l2.v1':
            return
        doc = L2Document.from_dict(value, expected_agent_id=persona)
        if doc.date not in days:
            return
        canonical = doc.canonical_bytes()
        if doc.date in docs and docs[doc.date][0] != canonical:
            raise ValueError('conflicting MQElite day evidence')
        coverage = doc.source_coverage
        docs[doc.date] = (canonical, int(coverage.end_unix_ns) / 1e9 if coverage else None,
                         int(coverage.start_unix_ns) / 1e9 if coverage else None)
    for day in days:
        path = layout.hot_day(day)
        layout.assert_safe(path)
        if path.exists():
            accept(path.read_bytes())
    pointer_path = layout.state_root / 'archive-active.json'
    layout.assert_safe(pointer_path)
    if pointer_path.exists():
        pointer = json.loads(pointer_path.read_text())
        if pointer.get('schema_version') != 'mqelite.archive-active.v1' or pointer.get('persona_id') != persona:
            raise ValueError('invalid MQElite archive pointer')
        months = {d.strftime('%Y-%m') for d in days}
        for month, entry in pointer['months'].items():
            if month not in months:
                continue
            year, number = map(int, month.split('-'))
            path = layout.archive_tar(year, number, entry['generation'])
            manifest_path = layout.archive_manifest(year, number, entry['generation'])
            layout.assert_safe(path); layout.assert_safe(manifest_path)
            raw, manifest_raw = path.read_bytes(), manifest_path.read_bytes()
            if hashlib.sha256(manifest_raw).hexdigest() != entry['manifest_sha256']:
                raise ValueError('MQElite archive pointer mismatch')
            manifest = verify_archive(raw, manifest_raw, expected_persona_id=persona)
            with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
                for member in manifest['members']:
                    if Path(member['name']).name[:10] in {d.isoformat() for d in days}:
                        accept(archive.extractfile(member['name']).read())
    return {day: dict(coverage_end=end, coverage_start=start)
            for day, (_, end, start) in docs.items()}
