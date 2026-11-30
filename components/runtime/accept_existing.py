#!/usr/bin/env python3
"""Owner-run, existing Laptop synthetic deployment upgrade and batch acceptance.

No credential files are read. GUI must be closed. One synthetic main rotation
is intentional; its durable intent prevents repeating it after an ambiguous exit.
"""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import tomllib

sys.dont_write_bytecode = True
PACKAGE = Path(__file__).resolve().parent
for part in ('src', 'vendor/mqelite/src', 'vendor/cleanup'):
    sys.path.insert(0, str(PACKAGE / part))
from lagrange_runtime import install, runtime, memory, mcp_config, cli, cleanup_probe
from lagrange_runtime.common import atomic_json, load_config, lock, read_json


def wait(check, seconds=90):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check(): return
        time.sleep(.3)
    raise TimeoutError('readiness deadline exceeded; see last recorded stage')


def stopped(root):
    with open(root / 'state/runtime.lock', 'a') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False


def require(result):
    if result.get('status') != 'passed':
        raise RuntimeError(json.dumps(result, ensure_ascii=False))
    return result


def installed(root, *args):
    result = subprocess.run([str(root / "bin/system"), *args], capture_output=True, text=True, timeout=90)
    return json.loads(result.stdout)


def mcp_search(cfg):
    table = tomllib.loads((Path(cfg['codex_home']) / 'config.toml').read_text())['mcp_servers']['mqelite']
    requests = [dict(jsonrpc='2.0', id=1, method='initialize'),
        dict(jsonrpc='2.0', id=2, method='tools/call', params=dict(name='mqelite_recall_search', arguments=dict(query='蓝鲸七号', limit=3)))]
    result = subprocess.run([table['command'], *table['args']],
        input=''.join(json.dumps(r, ensure_ascii=False)+'\n' for r in requests),
        env={**os.environ, **table.get('env', {}), 'PYTHONDONTWRITEBYTECODE':'1'},
        text=True, capture_output=True, timeout=30)
    if result.returncode: raise RuntimeError('installed MCP subprocess failed')
    reply = next((json.loads(line) for line in result.stdout.splitlines() if json.loads(line).get('id') == 2), {})
    if 'error' in reply or 'result' not in reply: raise RuntimeError('installed MCP tools/call failed')
    structured = reply['result'].get('structuredContent')
    if structured is None:
        structured = json.loads(reply['result']['content'][0]['text'])
    return {'status':'passed','query':'蓝鲸七号','hits':len(structured['items']),
            'source_tier':structured['source_tier'], 'truncated':structured['truncated']}


def main():
    root = Path.home() / '.system-codex-test'
    cfg = load_config(root / 'config/deployment.json')
    runtime.synthetic(cfg)
    if Path(cfg['root']) != root.resolve(): raise ValueError('unexpected synthetic root')
    release = install.verify_package(PACKAGE)
    processes = subprocess.check_output(['/bin/ps', '-axo', 'comm='], text=True)
    if any(line.strip().endswith('/ChatGPT.app/Contents/MacOS/ChatGPT') for line in processes.splitlines()):
        raise ValueError('Quit ChatGPT GUI with Command-Q before running this batch')
    before = runtime.binding(cfg)
    if before is None: raise ValueError('existing synthetic main required; do not initialize again')
    diagnostics = root / 'diagnostics'; diagnostics.mkdir(exist_ok=True, mode=0o700)
    report_path = diagnostics / 'acceptance-latest.json'
    ledger_path = root / 'state/batch-rotation.json'
    previous = read_json(ledger_path, {})
    if previous:
        raise ValueError('batch rotation ledger already exists; inspect prior report before another lifecycle operation')
    report = {'status':'running', 'release':release, 'main_before':before,
              'production_changed':False, 'daily_memory_enabled':cfg['memory'].get('enabled',False), 'stages':{}}
    def record(stage, value):
        report['stage'] = stage; report['stages'][stage] = value
        atomic_json(report_path, report)
        print(stage + ': ' + value.get('status', 'recorded'), flush=True)
    try:
        record('preflight', {'status':'passed'})
        log = diagnostics / 'acceptance-offline.log'
        with log.open('w') as stream:
            tested = subprocess.run([sys.executable, '-B', str(PACKAGE/'entry.py'), 'verify'], stdout=stream, stderr=subprocess.STDOUT)
        require({'status':'passed' if tested.returncode == 0 else 'failed', 'log':str(log)})
        record('offline', {'status':'passed','log':str(log)})
        require(install.service(cfg, 'unload'))
        wait(lambda: stopped(root))
        with lock(root / 'state/maintenance.lock'):
            record('upgrade', require(install.install(root, PACKAGE)))
            record('runtime_prepare', require(installed(root, 'runtime', 'prepare')))
        record('recall_prepare', require(installed(root, 'memory-prepare')))
        record('mcp_config', require(mcp_config.install(cfg)))
        if runtime.binding(cfg) != before: raise RuntimeError('upgrade changed main binding')
        require(installed(root, 'services', 'load'))
        wait(lambda: runtime.status(cfg).get('status') == 'passed')
        record('runtime', require(runtime.status(cfg)))
        record('guard', require(runtime.verify_live(cfg)))
        # Run once under the same maintenance lock, without enabling daily jobs.
        with lock(root / 'state/maintenance.lock'):
            written = memory.run(cfg)
        record('memory', written)
        report['memory_coverage'] = {kind: sum(d.get('coverage_kind') == kind for d in written.get('days', []) if d.get('status') == 'passed') for kind in ('full_day', 'router_bootstrap_partial')}
        require(written)
        if not any(d.get('status') == 'passed' and d.get('events', 0) > 0 for d in written.get('days', [])):
            raise RuntimeError('no closed day with real test messages was written; open days are not forced closed')
        recalled = mcp_search(cfg); record('recall_content', recalled)
        if recalled['hits'] == 0:
            raise RuntimeError('expected known synthetic voice phrase not recalled; inspect written-day coverage')
        record('cleanup_protocol', require(cleanup_probe.run(cfg)))
        # Test one rotation only. Intent is durable before starting the operation.
        require(install.service(cfg, 'unload')); wait(lambda: stopped(root))
        atomic_json(ledger_path, {'status':'intent','before':before,'release':release})
        launched = installed(root, 'runtime', 'rotate')
        if launched.get('code') != 'runtime_starting': raise RuntimeError(json.dumps(launched))
        record('rotation_started', launched)
        wait(lambda: runtime.status(cfg).get('status') == 'passed' and runtime.binding(cfg) != before, seconds=480)
        after = runtime.binding(cfg)
        if after['generation'] != before['generation'] + 1: raise RuntimeError('unexpected generation change')
        visible = runtime.status(cfg).get('visibility') or {}
        require(visible)
        atomic_json(ledger_path, {'status':'completed','before':before,'after':after,'release':release})
        record('rotation', {'status':'passed','main_after':after,'visibility':visible})
        from mqelite.codex.history import MainHistoryClient, UnixMainHistoryTransport
        history = MainHistoryClient(UnixMainHistoryTransport(Path(cfg['history_socket'])), expected_persona=cfg['persona'])
        now = time.time_ns()
        head = history.fetch_segments_with_coverage(now-1_000_000_000, now)
        entire = history.fetch_segments_with_coverage(head.coverage.available_from_unix_ns, now)
        ids = {s.thread_id for s in entire.segments}
        if not {before['thread_id'], after['thread_id']}.issubset(ids): raise RuntimeError('history missing a generation')
        record('history', {'status':'passed','generations_present':2})
        require(runtime.command(cfg, 'stop')); wait(lambda: stopped(root))
        require(installed(root, 'services', 'load')); wait(lambda: runtime.status(cfg).get('status') == 'passed')
        record('final_guard', require(runtime.verify_live(cfg)))
        final_recall = mcp_search(cfg)
        record('final_recall', final_recall)
        if final_recall['hits'] == 0: raise RuntimeError('Recall content disappeared after rotation')
        report['status'] = 'passed'
        report['pending'] = ['GUI: new generation visible and Recall returns content',
            'remote BackupVolume receiver deployment and transport',
            'ordinary Dock integration and production cutover']
        if report['memory_coverage']['full_day'] == 0:
            report['pending'].append('full closed-day coverage; this run verified bootstrap partial only')
        report['next'] = '~/.system-codex-test/bin/system runtime gui'
    except Exception as exc:
        report['status'] = 'blocked'
        report['error'] = {'type':type(exc).__name__, 'detail':str(exc)}
        report['next'] = 'Return this report. Do not rerun initialization or rotation.'
    atomic_json(report_path, report)
    print(json.dumps({'status':report['status'],'report':str(report_path),'stage':report.get('stage'),
                      'next':report['next']}, ensure_ascii=False, indent=2))
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    try: raise SystemExit(main())
    except Exception as exc:
        print(json.dumps({'status':'blocked','type':type(exc).__name__,'detail':str(exc)},ensure_ascii=False))
        raise SystemExit(1)
