#!/usr/bin/env python3
"""Owner-terminal policy deployment. No main initialization or rotation.

check is read-only. apply stages a verified source release, then uses a stopped
runtime window to install policy and preserve user preferences. Failures leave
an explicit recovery record; recover restores files only after runtime exit.
"""
from pathlib import Path
import argparse,hashlib,json,os,plistlib,shutil,sqlite3,subprocess,sys,time
sys.dont_write_bytecode=True
PACKAGE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(PACKAGE/'src'))
from lagrange_runtime import runtime,permission_policy as policy,service_control,gui_host,gui_keepalive
from lagrange_runtime.install import verify_package
from lagrange_runtime.common import atomic_json,lock
OWNER=Path.home().resolve();ROOT=OWNER/'.codex-system';CONTROL=policy.layout(OWNER)['control']


def digest(data):return hashlib.sha256(data).hexdigest()


def atomic_bytes(path,data,mode=0o600):
    import tempfile
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    fd,name=tempfile.mkstemp(dir=path.parent,prefix='.'+path.name+'.')
    try:
        os.fchmod(fd,mode)
        with os.fdopen(fd,'wb') as stream:stream.write(data);stream.flush();os.fsync(stream.fileno())
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)


def call(argv):
    p=subprocess.run(argv,capture_output=True,text=True,timeout=30)
    if p.returncode:raise RuntimeError('command failed: '+argv[0]+' '+argv[1])
    return p.stdout


def safe_path(p):
    policy.canonical(str(p))
    return p


def quiescent(cfg):
    runtime.require_idle(cfg)


def check(grants):
    version=verify_package(PACKAGE)
    cfg=json.loads((ROOT/'config/deployment.json').read_text())
    if cfg.get('mode')!='production' or cfg.get('persona')!='system':raise ValueError('wrong deployment')
    if cfg['workspace'] != str(policy.layout(OWNER)['workspace']):raise ValueError('this candidate targets the HomeHost workspace')
    status=runtime.status(cfg)
    if status.get('status')!='passed':raise ValueError('runtime is not ready')
    for p in [CONTROL,ROOT/'config',ROOT/'state',ROOT/'releases',policy.layout(OWNER)['codex']/'config.toml']:
        safe_path(p)
    raw=grants.read_bytes();spec=policy.tomllib.loads(raw.decode())
    compiled=policy.validate(spec,OWNER)
    preferences=(policy.layout(OWNER)['codex']/'config.toml').read_bytes()
    migrated=policy.preference_migration(preferences.decode()).encode()
    project=policy.layout(OWNER)['workspace']/'.codex/config.toml'
    if project.exists():policy.require_clean_preferences(project.read_text())
    return dict(version=version,cfg=cfg,main=status['main'],old_pid=status['supervisor_pid'],
                grants=raw,preferences=preferences,migrated=migrated,compiled=compiled)


def stop(plist):
    service_control.stop(ROOT, plist)


def start(plist,cfg,main):
    return service_control.start(cfg, plist, main)


def set_current(value):
    target=ROOT/'.permissions-current.next'
    if target.exists() or target.is_symlink():raise ValueError('unresolved current-link staging')
    target.symlink_to(value);os.replace(target,ROOT/'current')


def apply(grants):
    if not sys.stdin.isatty():raise ValueError('apply requires an owner terminal')
    first=check(grants)
    print(json.dumps(dict(release=first['version'],rules=first['compiled']['rules']),indent=2))
    print('Policy applies only to the SYSTEM backend; system requirements are not modified.')
    owned=gui_host.enabled(first['cfg'])
    prompt=('Stop sending messages; leave GUI open for preflight. Type APPLY: ' if owned else
            'Close GUI, stop sending messages, then type APPLY: ')
    if input(prompt)!='APPLY':raise ValueError('cancelled')
    if not owned and runtime.gui_is_running(first['cfg']):raise ValueError('GUI is still open')
    if not owned and first['cfg'].get('runtime',{}).get('gui_keepalive') and not (ROOT/'state/gui-paused').exists():
        raise ValueError('Pause GUI keepalive before policy maintenance')
    CONTROL.mkdir(parents=True,exist_ok=True,mode=0o700)
    with lock(CONTROL/'apply.lock'),lock(ROOT/'state/maintenance.lock'):
        data=check(grants)
        if any(data[k]!=first[k] for k in ('version','main','grants','preferences','cfg')):
            raise ValueError('inputs changed; inspect again')
        journal=CONTROL/'transaction.json'
        if journal.exists() and json.loads(journal.read_text()).get('phase') not in ('complete','recovered'):
            raise ValueError('unfinished transaction; inspect/recover first')
        quiescent(data['cfg'])
        # quiescent() already checks queue state and live main activity without history.
        release=ROOT/'releases'/data['version']
        safe_path(release)
        if not release.exists():
            stage=release.with_name('.'+release.name+'.permission-stage')
            if stage.exists():raise ValueError('incomplete staged release')
            shutil.copytree(PACKAGE,stage)
            if verify_package(stage)!=data['version']:raise ValueError('staged release differs')
            os.replace(stage,release)
        elif verify_package(release)!=data['version']:raise ValueError('installed candidate differs')
        label='local.system.facilities.runtime.'+digest(str(ROOT).encode())[:12]
        plist=safe_path(ROOT/'config'/(label+'.plist'))
        previous=os.readlink(ROOT/'current')
        if (ROOT/previous).resolve().parent!=ROOT/'releases':raise ValueError('unexpected current release')
        recovery=CONTROL/'recovery'/str(time.time_ns());recovery.mkdir(parents=True,mode=0o700)
        snapshots={str(policy.layout(OWNER)['codex']/'config.toml'):data['preferences'],str(plist):plist.read_bytes()}
        grant_target=CONTROL/'grants.toml'
        if grant_target.exists():snapshots[str(grant_target)]=grant_target.read_bytes()
        snapshot_files={}
        for i,(target,content) in enumerate(snapshots.items()):
            name=f'{i}.original';atomic_bytes(recovery/name,content);snapshot_files[target]=name
        state=dict(schema=1,phase='prepared',release=data['version'],previous=previous,
                   recovery=str(recovery),snapshots=snapshot_files,grants_existed=grant_target.exists(),
                   main=data['main'],plist=str(plist))
        atomic_json(journal,state)
        # Install the recovery entry before any live mutation, including failures
        # that prevent the replacement backend or GUI from starting.
        entry='#!'+sys.executable+'\nimport os,sys\nos.execv(sys.executable,[sys.executable,"-B",'+repr(str(release/'tools/permission_apply.py'))+',*sys.argv[1:]])\n'
        atomic_bytes(CONTROL/'permissions',entry.encode(),0o500)
        try:
            if owned:gui_keepalive.pause(data['cfg'], True)
            stop(plist);state['phase']='stopped';atomic_json(journal,state)
            if runtime.require_queue_idle(data['cfg']) != data['main']:
                raise ValueError('main changed while stopping runtime')
            atomic_bytes(grant_target,data['grants'])
            atomic_bytes(policy.layout(OWNER)['codex']/'config.toml',data['migrated'])
            policy.layout(OWNER)['scratch'].mkdir(parents=True,exist_ok=True,mode=0o700)
            policy.installed_overrides(OWNER)
            set_current(Path('releases')/data['version'])
            runtime.PACKAGE=release
            atomic_bytes(plist,plistlib.dumps(runtime.service_plan(data['cfg'])))
            state['phase']='configured';atomic_json(journal,state)
            result=start(plist,data['cfg'],data['main'])
            state.update(phase='complete',supervisor_pid=result['supervisor_pid'],frontend_acceptance='pending')
            atomic_json(journal,state)
        except Exception as exc:
            state.update(phase='rollback_started', deployment_error=str(exc))
            try:atomic_json(journal,state)
            except OSError:pass
            try:
                restore(state,data['cfg'])
            except Exception as recovery:
                state.update(phase='rollback_failed', recovery_error=str(recovery))
                try:atomic_json(journal,state)
                except OSError:pass
                raise RuntimeError('Policy update and recovery failed; use recover from owner terminal') from recovery
            raise RuntimeError('Policy update failed; previous runtime restored') from exc
    call([str(ROOT/'bin/system'),'runtime','gui'])
    print('Policy applied; original main preserved. Return to GUI for acceptance.')


def restore(state,cfg):
    plist=safe_path(Path(state['plist']));stop(plist)
    if runtime.binding(cfg)!=state['main']:raise ValueError('main differs; manual review required')
    for target,name in state['snapshots'].items():
        atomic_bytes(safe_path(Path(target)),(Path(state['recovery'])/name).read_bytes())
    if not state['grants_existed']:(CONTROL/'grants.toml').unlink(missing_ok=True)
    set_current(state['previous'])
    start(plist,cfg,state['main'])
    state['phase']='recovered';atomic_json(CONTROL/'transaction.json',state)


def recover():
    if not sys.stdin.isatty():raise ValueError('recovery requires an owner terminal')
    if input('Restore pre-change policy and runtime? Type RECOVER: ')!='RECOVER':raise ValueError('cancelled')
    cfg=json.loads((ROOT/'config/deployment.json').read_text())
    if not gui_host.enabled(cfg) and runtime.gui_is_running(cfg):raise ValueError('close GUI first')
    with lock(CONTROL/'apply.lock'),lock(ROOT/'state/maintenance.lock'):
        state=json.loads((CONTROL/'transaction.json').read_text())
        if state['phase']=='recovered':raise ValueError('already recovered')
        restore(state,cfg)
    call([str(ROOT/'bin/system'),'runtime','gui'])
    print('Previous policy restored; original main preserved.')


def main():
    p=argparse.ArgumentParser();p.add_argument('action',choices=['check','prepare','apply','recover'])
    p.add_argument('--grants',type=Path,default=CONTROL/'grants.toml');args=p.parse_args()
    if args.action=='recover':recover()
    elif args.action=='apply':apply(args.grants)
    else:
        d=check(args.grants)
        if args.action=='prepare':
            # Only the reviewed candidate's directory is written, never /etc.
            atomic_bytes(args.grants.parent/'permissions.candidate.toml',policy.render(d['compiled']).encode())
        print(json.dumps(dict(status='checked',release=d['version'],main=d['main'],rules=d['compiled']['rules']),indent=2))

if __name__=='__main__':
    try:main()
    except Exception as exc:
        print('Stopped: '+str(exc),file=sys.stderr)
        print('No automatic retry. Inspect the transaction phase; use recover if automatic recovery did not finish.',file=sys.stderr)
        sys.exit(1)
