#!/usr/bin/env python3
"""Refresh an installed runtime from an owner terminal; default is read-only.

Save the old plist before stop. On failure restore it and start the same main.
The journal and recovery entry survive loss of the conversation backend.
"""
import argparse
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import time

sys.dont_write_bytecode = True
PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE / 'src'))
from lagrange_runtime import runtime, service_control, gui_host, gui_keepalive
from lagrange_runtime.common import atomic_json, lock
from lagrange_runtime.install import verify_package


def write_plist(path, data):
    plistlib.loads(data)
    tmp = path.with_suffix('.refresh.tmp')
    tmp.write_bytes(data); tmp.chmod(0o600); tmp.replace(path)


def restore(root, cfg, record):
    plist = Path(record['plist'])
    service_control.stop(root, plist)
    previous = Path(record['previous_plist']).read_bytes()
    write_plist(plist, previous)
    result = service_control.start(cfg, plist, record['main'], old_pid=record['old_pid'])
    record.update(phase='recovered', supervisor_pid=result['supervisor_pid'])
    atomic_json(root/'owner-policy/runtime-refresh.json', record)
    return result


def replace_runtime(root, cfg, plist, main, old_pid, plan, verify_running=None):
    journal = root/'owner-policy/runtime-refresh.json'
    recovery = root/'owner-policy/recovery'/('runtime-refresh-'+str(time.time_ns()))
    recovery.mkdir(parents=True, mode=0o700)
    previous = recovery/'runtime.plist'
    write_plist(previous, plist.read_bytes())
    record = dict(phase='prepared', plist=str(plist), previous_plist=str(previous),
                  main=main, old_pid=old_pid)
    atomic_json(journal, record)
    try:
        record['phase']='stopping'; atomic_json(journal, record)
        if gui_host.enabled(cfg):gui_keepalive.pause(cfg, True)
        service_control.stop(root, plist)
        if gui_host.enabled(cfg) and runtime.require_queue_idle(cfg) != main:
            raise ValueError('Main changed while stopping runtime')
        write_plist(plist, plistlib.dumps(plan))
        record['phase']='starting'; atomic_json(journal, record)
        result=service_control.start(cfg, plist, main, old_pid=old_pid)
        if verify_running is not None:verify_running(result)
        record.update(phase='complete', supervisor_pid=result['supervisor_pid'])
        atomic_json(journal, record)
        return record
    except Exception as exc:
        record.update(phase='rollback_started', deployment_error=str(exc))
        try:atomic_json(journal, record)
        except OSError:pass
        try:restore(root, cfg, record)
        except Exception as recovery_error:
            record.update(phase='rollback_failed', recovery_error=str(recovery_error))
            try:atomic_json(journal, record)
            except OSError:pass
            raise RuntimeError('Refresh and recovery failed; preserve journal and use --recover') from recovery_error
        raise RuntimeError('Refresh failed; previous backend restored') from exc


def verify_running(root, cfg, state, cli):
    """Verify the configured executable using the active ownership model."""
    if gui_host.enabled(cfg):
        child = json.loads((root/'state/gui-child.json').read_text())
        host = gui_host.projection(root)
        if (child.get('phase') != 'running' or child.get('main') != state['main']
                or child.get('supervisor_pid') != state['supervisor_pid']
                or child.get('gui_pid') != host.get('gui_pid')
                or not gui_host.ready(root, state)):
            raise RuntimeError('GUI backend ownership differs from the active runtime')
        backend = child['backend_pid']
        parent = int(subprocess.check_output(
            ['/bin/ps', '-o', 'ppid=', '-p', str(backend)], text=True, timeout=10).strip())
        supervisor_parent = int(subprocess.check_output(
            ['/bin/ps', '-o', 'ppid=', '-p', str(state['supervisor_pid'])],
            text=True, timeout=10).strip())
        executable = subprocess.check_output(
            ['/bin/ps', '-o', 'comm=', '-p', str(backend)], text=True, timeout=10).strip()
        if parent != child['gui_pid'] or supervisor_parent != backend or executable != str(cli):
            raise RuntimeError('Expected GUI -> pinned backend -> sidecar chain was not found')
    else:
        processes = subprocess.check_output(
            ['/bin/ps', '-axo', 'ppid=,comm='], text=True, timeout=10)
        if not any(fields == [str(state['supervisor_pid']), str(cli)]
                   for line in processes.splitlines() if (fields := line.strip().split(None, 1))):
            raise RuntimeError('Expected pinned backend child was not found')


def artifact_preflight(root, cfg, before):
    app = Path(cfg['runtime']['app'])
    if not app.is_absolute() or not app.resolve().is_relative_to((root/'runtimes').resolve()):
        raise ValueError('Refresh requires the persona pinned runtime.app')
    cli = app/runtime.CLI_REL
    version = subprocess.check_output([str(cli), '--version'], text=True, timeout=10).strip()
    if version != before['version']:
        raise ValueError('Configured and running CLI versions differ')
    verify_running(root, cfg, before, cli)
    return cli


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    actions=parser.add_mutually_exclusive_group()
    actions.add_argument('--check', action='store_true')
    actions.add_argument('--apply', action='store_true')
    actions.add_argument('--recover', action='store_true')
    args=parser.parse_args(argv)
    root=Path.home()/'.codex-system'
    release=(root/'current').resolve()
    if release != PACKAGE or verify_package(release) != release.name:
        raise ValueError('Run the verified installed tool through current/tools/runtime_refresh.py')
    cfg=json.loads((root/'config/deployment.json').read_text())
    journal=root/'owner-policy/runtime-refresh.json'
    if args.recover:
        with lock(root/'owner-policy/apply.lock'),lock(root/'state/maintenance.lock'):
            record=json.loads(journal.read_text())
            if record['phase']=='recovered':raise ValueError('already recovered')
            restore(root,cfg,record)
        print(json.dumps(record,ensure_ascii=False,indent=2));return
    before=runtime.status(cfg)
    if before.get('status')!='passed':raise ValueError('Runtime not ready; inspect before refresh')
    cli=artifact_preflight(root,cfg,before)
    plan=runtime.service_plan(cfg)
    plist=root/'config'/(plan['Label']+'.plist')
    if not service_control.present(service_control.target(plist)):
        raise ValueError('Expected service is not registered')
    if not args.apply:
        print(json.dumps(dict(status='check_passed',release=release.name,main=before['main'],
                              plist=str(plist),next=('leave GUI open and stop sending messages before --apply' if gui_host.enabled(cfg)
                                  else 'pause GUI keepalive and close GUI before --apply')),indent=2));return
    if not gui_host.enabled(cfg) and runtime.gui_is_running(cfg):raise ValueError('Pause GUI keepalive and close GUI first')
    if not gui_host.enabled(cfg) and cfg.get('runtime',{}).get('gui_keepalive') and not (root/'state/gui-paused').exists():
        raise ValueError('Pause GUI keepalive before refresh')
    with lock(root/'owner-policy/apply.lock'),lock(root/'state/maintenance.lock'):
        if journal.exists() and json.loads(journal.read_text())['phase'] not in ('complete','recovered'):
            raise ValueError('Unfinished refresh; inspect or use --recover')
        if json.loads((root/'config/deployment.json').read_text())!=cfg:
            raise ValueError('Configuration changed; recheck')
        runtime.require_idle(cfg)
        artifact_preflight(root, cfg, before)
        result=replace_runtime(root,cfg,plist,before['main'],before['supervisor_pid'],plan,
                               lambda state: verify_running(root, cfg, state, cli))
    print(json.dumps(result,ensure_ascii=False,indent=2))
    print('Backend ready. Run system runtime gui-resume, then verify the original main in GUI.')


if __name__=='__main__':
    try:main()
    except Exception as exc:
        print('Stopped: '+str(exc),file=sys.stderr)
        sys.exit(1)
