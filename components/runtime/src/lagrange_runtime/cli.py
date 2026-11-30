import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from . import coordinator, install
from .common import load_config


def emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))
    return 0 if value.get('status') in ('passed', 'skipped') else 1


def verify():
    release = install.verify_package()
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=os.pathsep.join(str(install.PACKAGE / p) for p in ('src', 'vendor/mqelite/src', 'vendor/cleanup')))
    suites = [('adapters', 'tests'), ('cleanup-upstream', 'vendor/cleanup/tests')]
    results = []
    for name, directory in suites:
        process = subprocess.run([sys.executable, '-B', '-m', 'unittest', 'discover', '-s', directory, '-v'],
                                 cwd=install.PACKAGE, env=env, timeout=900)
        results.append({'suite': name, 'exit_code': process.returncode})
    process = subprocess.run([sys.executable, '-B', '-m', 'unittest', 'discover',
                              '-s', 'vendor/mqelite/tests', '-p', 'test_codex_source.py', '-v'],
                             cwd=install.PACKAGE, env=env, timeout=900)
    results.append({'suite': 'mqelite-source-upstream', 'exit_code': process.returncode})
    return {'status': 'passed' if all(r['exit_code'] == 0 for r in results) else 'failed',
            'release': release, 'suites': results,
            'scope': 'isolated offline tests; not GUI/SSH/launchd acceptance'}



def main(argv=None):
    parser = argparse.ArgumentParser(description='System GUI facilities: isolated installation and owner acceptance')
    parser.add_argument('--config', type=Path)
    sub = parser.add_subparsers(dest='action', required=True)
    for name in ('inspect', 'install', 'setup'):
        p = sub.add_parser(name)
        p.add_argument('--root', type=Path, default=Path.home() / '.system-codex-test')
    sub.add_parser('verify')
    sub.add_parser('verify-go').add_argument('--go', default='go')
    sub.add_parser('memory-prepare')
    p = sub.add_parser('migration-export')
    p.add_argument('--destination', type=Path, required=True)
    p.add_argument('--cutoff', required=True)
    p = sub.add_parser('backup-restore')
    p.add_argument('--snapshot', type=Path, required=True)
    p.add_argument('--destination', type=Path, required=True)
    p = sub.add_parser('backup-receive')
    p.add_argument('--receiver-config', type=Path, required=True)
    for name in ('status', 'check', 'tick', 'uninstall-plan'):
        sub.add_parser(name)
    sub.add_parser('signal').add_argument('--reason', default='manual')
    p = sub.add_parser('run')
    p.add_argument('component', choices=coordinator.COMPONENTS)
    p.add_argument('--force', action='store_true', help='one-time backup capture, bypass weekly due check')
    p = sub.add_parser('runtime')
    p.add_argument('operation', choices=('prepare', 'status', 'initialize', 'rotate', 'start', 'stop', 'gui', 'gui-pause', 'gui-resume', 'verify-live', 'visibility'))
    p = sub.add_parser('services')
    p.add_argument('operation', choices=('prepare', 'load', 'unload'))
    p = sub.add_parser('main')
    p.add_argument('operation', choices=('check', 'rotate', 'recover', 'status'))
    args = parser.parse_args(argv)
    try:
        if args.action == 'inspect':
            return emit(install.inspect(args.root))
        if args.action == 'verify-go':
            env = dict(os.environ, GOPROXY='off', GOSUMDB='off', GOTOOLCHAIN='local', GOTELEMETRY='off')
            process = subprocess.run([args.go, 'test', '-mod=vendor', './internal/maincontrol', './internal/codexapp', './internal/laptopdeploy', './cmd/codex-main-control', './cmd/codex-persona-router', './cmd/gui-main-proxy'], cwd=install.PACKAGE / 'vendor/router', env=env, timeout=900)
            return emit({'status': 'passed' if process.returncode == 0 else 'failed', 'exit_code': process.returncode, 'scope': 'offline Go integration; requires local socket creation'})
        if args.action == 'verify':
            return emit(verify())
        if args.action in ('install', 'setup'):
            if args.action == 'setup':
                checked = verify()
                if checked['status'] != 'passed':
                    return emit(checked)
            result = install.install(args.root)
            if args.action == 'setup':
                process = subprocess.run([result['entry'], 'runtime', 'prepare'], capture_output=True, text=True, timeout=60)
                result['runtime_prepare'] = json.loads(process.stdout)
                mem = subprocess.run([result['entry'], 'memory-prepare'], capture_output=True, text=True, timeout=60)
                result['memory_prepare'] = json.loads(mem.stdout)
                if any(result[k].get('status') != 'passed' for k in ('runtime_prepare', 'memory_prepare')):
                    result['status'] = 'blocked'
                result['next'] = 'Review runtime_prepare; authenticate synthetic home on owner terminal, then runtime start/initialize/gui'
            return emit(result)
        if args.action == 'backup-receive':
            from . import backup
            return emit(backup.receive(sys.stdin.buffer, json.loads(args.receiver_config.read_text())))
        if args.action == 'backup-restore':
            from . import backup
            from .backup_cycle import restore
            return emit(restore(args.snapshot, args.destination))
        if args.config is None:
            parser.error('--config is required, or use the installed bin/system entry')
        reading_status=args.action=='status' or (args.action in ('runtime','main') and args.operation=='status')
        cfg = load_config(args.config,check_backend=not reading_status)
        if args.action == 'main':
            from . import main_lifecycle
            try:
                return emit(main_lifecycle.command(cfg, args.operation))
            except Exception as exc:
                return emit({'status': 'blocked', 'reason': str(exc),
                             'recovery_entry': str(Path(cfg['root']) / 'bin/system') + ' main recover'})
        if args.action == 'memory-prepare':
            from . import memory
            return emit(memory.prepare(cfg))
        if args.action == 'migration-export':
            from . import memory
            from .common import lock
            with lock(Path(cfg['root']) / 'state/maintenance.lock'):
                return emit(memory.export_migration(cfg, args.destination, args.cutoff))
        if args.action == 'status':
            value = coordinator.status(cfg)
            from . import runtime
            value['runtime'] = runtime.command(cfg, 'status')
            states = [value['runtime'].get('status', 'blocked'), value['maintenance'].get('status', 'not_run')]
            value['status'] = ('failed' if 'failed' in states else 'blocked' if 'blocked' in states else 'pending' if value['pending_signal'] or any(s in ('pending', 'running', 'not_run') for s in states) else 'passed')
            return emit(value)
        if args.action == 'signal':
            return emit({'status': 'passed', 'signal': coordinator.signal(cfg, args.reason)})
        if args.action in ('check', 'tick', 'run'):
            if args.action == 'run' and args.force:
                if args.component != 'backup':
                    raise ValueError('--force applies only to run backup')
                return emit(coordinator.force_backup(cfg))
            names = (args.component,) if args.action == 'run' else coordinator.COMPONENTS
            result = coordinator.run(cfg, names, force=args.action != 'tick')
            if args.action == 'tick' and result.get('reason') == 'not_due':
                result = {'status': 'skipped', 'reason': 'not_due'}
            return emit(result)
        if args.action == 'runtime':
            from . import runtime
            return emit(runtime.command(cfg, args.operation))
        if args.action == 'services':
            return emit(install.service(cfg, args.operation))
        if args.action == 'uninstall-plan':
            return emit(install.uninstall_plan(cfg))
    except KeyboardInterrupt:
        return emit({'status': 'blocked', 'reason': 'owner_interrupted'})
    except Exception as exc:
        # Errors may contain private arguments. Keep CLI summary content-minimal.
        return emit({'status': 'failed', 'reason': type(exc).__name__,
                     'hint': 'Inspect configuration and local test reports; no success assumed'})
    return 1
