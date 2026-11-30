"""Owner-side adapters; use the existing canonical services, no new daemons."""
from dataclasses import replace
from pathlib import Path
import sys
import time
from .scan import scan
from .memory import required_days, release_reasons, load_evidence
from datetime import time as wall_time
from zoneinfo import ZoneInfo


class LiveSource:
    def __init__(self, persona, mqelite_source):
        sys.path.insert(0, str(Path(mqelite_source).resolve()))
        from mqelite.codex.transport import UnixWebSocketRpc
        from mqelite.codex.history import MainHistoryClient, UnixMainHistoryTransport
        self.config = persona
        self.history = MainHistoryClient(UnixMainHistoryTransport(Path(persona['history_socket'])),
                                       expected_persona=persona['name'])
        self.rpc = UnixWebSocketRpc(persona['codex_socket'])
        try:
            self.rpc.request('initialize', dict(clientInfo=dict(name='codex_global_cleanup', version='0.1.0'),
                                               capabilities=dict(experimentalApi=True)))
            self.rpc.send_notification('initialized', {})
        except Exception:
            self.rpc.close()
            raise

    def close(self):
        self.rpc.close()

    def collect(self):
        # Router's validated history contract provides current and former main
        # identities. Query all available epochs, not a count of recent titles.
        now_ns = time.time_ns()
        head = self.history.fetch_segments_with_coverage(now_ns - 1_000_000_000, now_ns)
        history = self.history.fetch_segments_with_coverage(head.coverage.available_from_unix_ns, now_ns)
        current = history.segments[-1].thread_id
        main_ids = {s.thread_id for s in history.segments}
        threads = scan(self.config['home'])
        if current not in threads:
            raise ValueError('current main absent from inventory')
        protected = {current: ['current_main']}
        old = (main_ids - {current}) & set(threads)
        memory_config = self.config.get('mqelite')
        if memory_config is False:
            pass  # Explicitly outside MQElite retention, e.g. synthetic TESTER.
        elif old and memory_config:
            try:
                zone = ZoneInfo(memory_config['timezone'])
                boundary = wall_time.fromisoformat(memory_config['day_boundary'])
                dates = {tid: required_days(history.segments, tid, zone, boundary) for tid in old}
                evidence = load_evidence(memory_config, self.config['name'], set().union(*dates.values()))
                for tid, days in dates.items():
                    reasons = release_reasons(days, evidence, now_ns/1e9,
                        memory_config['timezone'], memory_config['day_boundary'], memory_config['closed_days'],
                        history.coverage.available_from_unix_ns/1e9)
                    if reasons:
                        protected[tid] = reasons
            except Exception:
                for tid in old:
                    protected[tid] = ['mqelite_evidence_unavailable']
        else:
            for tid in old:
                protected[tid] = ['mqelite_config_missing']
        if not history.coverage.prior_history_complete:
            floor = history.coverage.available_from_unix_ns / 1_000_000_000
            for tid, t in threads.items():
                if tid not in main_ids and (t.created_at is None or t.created_at < floor):
                    protected.setdefault(tid, []).append('pre_router_history_unknown')
        for tid, t in list(threads.items()):
            try:
                data = self.rpc.request('thread/read', dict(threadId=tid, includeTurns=False))['thread']
                status = (data.get('status') or {}).get('type')
                idle = data.get('id') == tid and status in ('idle', 'notLoaded')
            except Exception:
                idle = False
            threads[tid] = replace(t, idle=idle)
        return threads, protected

    def delete(self, tid):
        self.rpc.request('thread/delete', dict(threadId=tid))

    def archive_internal(self, tid):
        self.rpc.request('thread/archive', dict(threadId=tid))

    def verify_absent(self, members, original_paths):
        threads = scan(self.config['home'])
        if set(members) & set(threads) or any(Path(p).exists() for p in original_paths):
            raise ValueError('deleted group remains on disk')
        from mqelite.codex.transport import RpcError
        for tid in members:
            try:
                self.rpc.request('thread/read', dict(threadId=tid, includeTurns=False))
            except RpcError as exc:
                if exc.code != -32600:
                    raise ValueError('unrecognized post-delete read rejection') from exc
            else:
                raise ValueError('deleted thread still readable')
