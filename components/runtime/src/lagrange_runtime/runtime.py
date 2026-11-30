"""GUI runtime adapter; production requires an explicit cutover receipt."""
from __future__ import annotations
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import secrets
import signal
import sqlite3
import subprocess
import sys
import time
import tomllib

from .common import backend_endpoint, atomic_json, read_json, production_layout, lock as maintenance_lock

PACKAGE = Path(__file__).resolve().parents[2]
NAMES = ('codex-persona-router', 'codex-main-control', 'gui-main-proxy')
CLI_REL = 'Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex'
VALIDATED_CLI_VERSIONS = {'codex-cli 0.163.0-alpha.11', 'codex-cli 0.169.0-alpha.11.1'}


def atomic(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(path.name + '.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f: json.dump(value, f, ensure_ascii=False, indent=2); f.write('\n')
    os.replace(tmp, path)


def paths(config):
    result = {}
    for key in ('root', 'codex_home', 'workspace'):
        p = Path(config[key])
        if not p.is_absolute() or '..' in p.parts or p != p.resolve():
            raise ValueError(f'{key} must be absolute, canonical and without symlink ancestors')
        result[key] = p
    root, home = result['root'], result['codex_home']
    result.update(state=root/'state/router', router=root/'config/router.json',
                  authorization=root/'config/runtime-authorization.json',
                  backend=home/'app-server-control/app-server-control.sock',
                  history=Path(config.get('history_socket', str(root/'run/history.sock'))),
                  proxy=root/'run/gui.sock', health=root/'run/health.sock',
                  report=root/'state/runtime.json', stop=root/'state/runtime-stop.json')
    if config.get('backend_socket', str(result['backend'])) != str(result['backend']):
        raise ValueError('backend_socket must be canonical selected-home control socket')
    backend_endpoint(result['backend'], allow_missing=True)
    for key in ('history','proxy','health'):
        p = result[key]
        if not p.is_absolute() or '..' in p.parts or p != p.resolve() or len(os.fsencode(p)) >= 104:
            raise ValueError(f'{key} must be canonical and shorter than macOS Unix socket limit')
    if not result['history'].is_relative_to(root): raise ValueError('history socket must be inside deployment root')
    return result


def synthetic(config):
    p = paths(config)
    if config.get('mode') != 'synthetic' or config.get('persona', 'gui-test') != 'gui-test':
        raise ValueError('production activation is a separate owner-reviewed cutover; adapter currently synthetic only')
    if not p['codex_home'].is_relative_to(p['root']) or not p['workspace'].is_relative_to(p['root']):
        raise ValueError('synthetic home and workspace must be inside isolated root')
    return p


def runtime_paths(config):
    if config.get('mode') == 'synthetic':
        return synthetic(config)
    p = paths(config)
    owner = Path.home().resolve()
    expected = production_layout(owner)
    if config.get('mode') != 'production' or config.get('persona') != 'system' or any(p[k] != v for k,v in expected.items()):
        raise ValueError('production runtime requires agreed System layout')
    if config.get('activation', {}).get('enabled') is not True:
        raise ValueError('production runtime has not been activated')
    receipt = p['root']/'config/runtime-cutover.json'
    if receipt.is_symlink() or not receipt.is_file():
        raise ValueError('owner cutover receipt required')
    data = read_json(receipt, {})
    if data.get('schema') != 1 or data.get('status') != 'ready' or any(data.get(k) != str(v) for k,v in expected.items()):
        raise ValueError('cutover receipt does not match deployment')
    for file in (p['codex_home']/'AGENTS.md', p['codex_home']/'config.toml'):
        if file.is_symlink() or not file.is_file():
            raise ValueError('production persona/config must be installed before runtime')
    from .permission_policy import installed_overrides
    installed_overrides(owner)
    return p


def bootstrap_text(config, generation):
    if config.get('mode') == 'production':
        return ('这是用户授权的系统员 main 启动消息。请按人格指引读取工作区入口，'
                '简短报告已就绪，等待用户交代任务或转交 Handoff。')
    return '这是用户授权的 Laptop 合成测试消息，用于让新的测试 main 出现在 GUI 侧栏。请只回复 GUI-VISIBLE-'+str(generation)+'。'


def visibility_deferred(config):
    return config.get('mode') == 'production' and config.get('runtime',{}).get('defer_bootstrap') is True


def prepare_production(config):
    """Write only an inert plan under facilities; do not inspect auth or alter CODEX_HOME."""
    from .common import validate_config
    validate_config(config)
    if config.get('mode') != 'production' or config.get('persona') != 'system':
        raise ValueError('production candidate requires system identity')
    owner = Path.home().resolve()
    expected = production_layout(owner)
    if any(config[k] != str(v) for k, v in expected.items()):
        raise ValueError('production candidate layout differs from agreed owner paths')
    if config.get('activation', {}).get('enabled') or any(
            config.get(k, {}).get('enabled') for k in ('memory', 'backup', 'cleanup')):
        raise ValueError('staging requires disabled activation and maintenance')
    p = paths(config)
    target = p['root'] / 'migration/staged-production/runtime-plan.json'
    for directory in (target.parent.parent, target.parent):
        if directory.is_symlink():
            raise ValueError('production plan directory must not be a symlink')
    plan = dict(schema=1, mode='production', persona='system',
                codex_home=str(p['codex_home']), workspace=str(p['workspace']),
                backend_socket=str(p['backend']), history_socket=str(p['history']),
                gui_proxy_socket=str(p['proxy']), protected_main_title='主会话 - 系统员',
                production_activated=False, services_loaded=False,
                activation_implemented=False)
    atomic_json(target, plan)
    return dict(status='passed', code='production_runtime_plan_prepared', plan=str(target),
                production_activated=False, codex_home_changed=False)


def platform_settings(config, root):
    platform = config.get('runtime', {}).get('platform', {'mode': 'gui-only'})
    if not isinstance(platform, dict) or platform.get('mode') not in ('gui-only', 'bridged'):
        raise ValueError('explicit supported runtime.platform.mode required')
    mode = platform['mode']
    allowed = ({'mode', 'ingress_digest_key_file'} if 'ingress_digest_key_file' in platform else {'mode'}) if mode == 'gui-only' else {'mode', 'telegram_config_file', 'feishu_config_file', 'ingress_digest_key_file'}
    if set(platform) != allowed:
        raise ValueError('runtime.platform fields do not match selected mode')
    result = {'platform_mode': mode}
    for name in allowed - {'mode'}:
        path = Path(platform[name])
        if not path.is_absolute() or path != path.resolve() or not path.is_relative_to(root/'secrets'):
            raise ValueError('platform files must be canonical paths inside root/secrets')
        if not path.is_file() or path.stat().st_mode & 0o777 != 0o600:
            raise ValueError('platform files must be private regular files mode 0600')
        result[name] = str(path)
    return result


def prepare(config):
    p = runtime_paths(config)
    for key in ('root','codex_home','workspace','state'):
        p[key].mkdir(parents=True, exist_ok=True, mode=0o700)
    if p['codex_home'].stat().st_mode & 0o777 != 0o700: raise ValueError('codex home must be mode 0700')
    for key in ('backend','history','proxy','health'):
        p[key].parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    key = p['root']/'secrets/router-digest.key'; key.parent.mkdir(mode=0o700, exist_ok=True)
    if not key.exists():
        fd=os.open(key,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'wb') as f: f.write(secrets.token_bytes(32))
    production = config.get('mode') == 'production'
    cfg = dict(runtime_layout='laptop-v1',persona=config.get('persona','gui-test'), protected_main_title='主会话 - 系统员' if production else 'Laptop 合成验证 main',
               state_dir=str(p['state']), database=str(p['state']/'router.db'), digest_key_file=str(key),
               codex_home=str(p['codex_home']), workspace=str(p['workspace']),
               permission_profile='persona-standard', main_approval_policy='on-request', platform_approval_policy='never',
               runtime_roots=[str(p['workspace'])], default_main_model=config.get('runtime',{}).get('model','gpt-6.1-sol'),
               default_main_effort='medium', default_main_service_tier='priority',
               health_socket=str(p['health']), main_history_socket=str(p['history']),
               media_dir=str(p['state']/'media'), platform_mode='gui-only')
    cfg.update(platform_settings(config, p['root']))
    atomic(p['router'],cfg)
    bins={}
    for name in NAMES:
        binary=PACKAGE/'bin'/name
        if not binary.is_file(): raise ValueError(f'missing built artifact: {name}')
        bins[str(binary.resolve())]=hashlib.sha256(binary.read_bytes()).hexdigest()
    atomic(p['authorization'],dict(schema=1,root=str(p['root']),config=str(p['router']),
                                  config_sha256=hashlib.sha256(p['router'].read_bytes()).hexdigest(),binaries=bins))
    bindings=p['root']/'config/bindings.json'
    if not bindings.exists(): atomic(bindings,dict(owners=[],endpoints=[]))
    return dict(status='passed', code='runtime_prepared', production_activated=production,
                backend_socket=str(p['backend']), history_socket=str(p['history']),
                acceptance_required=['owner login in isolated home','GUI ordinary launch','sleep/wake','real approval and desktop tools'])


def binding(config):
    p=paths(config); database=p['state']/'router.db'
    if not database.exists(): return None
    with sqlite3.connect(database.as_uri()+'?mode=ro',uri=True) as db:
        row=db.execute("SELECT thread_id,generation,protected,status FROM thread_aliases WHERE alias='main'").fetchone()
    if row is None:return None
    if row[2:]!=(1,'active'): raise ValueError('no active protected main binding')
    return dict(thread_id=row[0],generation=row[1])


def require_queue_idle(config):
    """Read local queue/binding state; valid with the backend stopped."""
    database=paths(config)['state']/'router.db'
    with sqlite3.connect(database.as_uri()+'?mode=ro',uri=True) as db:
        queries=["SELECT count(*) FROM turn_jobs WHERE state NOT IN ('delivered','dead_letter')",
                 "SELECT count(*) FROM outbox WHERE state!='delivered'",
                 'SELECT count(*) FROM activity_indicators']
        if any(db.execute(q).fetchone()[0] for q in queries):
            raise ValueError('Router has pending work; finish it before maintenance')
    main=binding(config)
    if main is None:raise ValueError('No protected main to preserve')
    return main


def require_idle(config):
    """Live preflight: local queue state plus backend main activity."""
    main=require_queue_idle(config)
    client=rpc(config)
    try:
        thread=client.request('thread/read',dict(threadId=main['thread_id'],includeTurns=False))['thread']
        if thread.get('status',{}).get('type')=='active':raise ValueError('Main is active')
    finally:client.__exit__(None,None,None)


def rpc(config, endpoint=None):
    sys.path.insert(0,str(PACKAGE/'vendor/mqelite/src'))
    from mqelite.codex.transport import UnixWebSocketRpc
    client=UnixWebSocketRpc(str(endpoint if endpoint is not None else backend_endpoint(paths(config)['backend'],allow_missing=False)))
    client.__enter__()
    try:
        data=client.request('initialize',dict(clientInfo=dict(name='laptop_facilities',version='1'),capabilities=dict(experimentalApi=True)))
        client.send_notification('initialized',{})
        if data.get('codexHome') != config['codex_home']: raise ValueError('backend home mismatch')
        return client
    except BaseException:
        client.__exit__(None,None,None); raise


def health_ready(config):
    import socket
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(2);sock.connect(str(paths(config)['health']));sock.sendall(b'readyz\n')
        with sock.makefile('rb') as f: data=json.loads(f.readline(65536))
    return data.get('ready') is True


def verify_live(config):
    p=runtime_paths(config); current=binding(config)
    if not current or not health_ready(config):return dict(status='blocked',code='runtime_not_ready')
    client=rpc(config,p['proxy'])
    try:
        before=client.request('thread/read',dict(threadId=current['thread_id'],includeTurns=True))
        for method in ('thread/archive','thread/delete'):
            try:client.request(method,dict(threadId=current['thread_id']))
            except Exception as exc:
                if getattr(exc, 'code', None) != -32001:raise
            else:raise RuntimeError('protected operation was accepted')
        after=client.request('thread/read',dict(threadId=current['thread_id'],includeTurns=True))
        if before!=after or binding(config)!=current:raise RuntimeError('main changed during rejection probe')
    finally:client.__exit__(None,None,None)
    return dict(status='passed',code='runtime_protocol_verified',main=current,
                still_requires=['GUI visibility','desktop tools','approval roundtrip','voice','ordinary Dock reopening','sleep/wake'])


def visibility(config, timeout=180, maintenance_held=False):
    """One durable ordinary synthetic turn per generation; unknown sends never replay.

    Completion confirms API persistence only. GUI sidebar visibility still needs
    owner observation. Rechecking a failed/pending record reads the same turn.
    """
    from contextlib import nullcontext
    p=runtime_paths(config)
    if visibility_deferred(config):
        return dict(status='blocked', code='waiting_for_final_memory_import')
    context=nullcontext() if maintenance_held else maintenance_lock(p['root']/'state/maintenance.lock')
    with context:
        main=binding(config)
        if not main:return dict(status='blocked',code='visibility_no_main')
        record=p['root']/'state'/('visibility-'+str(main['generation'])+'.json')
        saved=read_json(record,{})
        if saved and saved.get('main')!=main:
            raise ValueError('visibility record does not match current main')
        if saved.get('status')=='passed':return saved
        if saved and not saved.get('turn_id'):
            return dict(saved,status='blocked',code='visibility_send_outcome_unknown',record=str(record))
        client=rpc(config)
        try:
            if not saved:
                thread=client.request('thread/read',dict(threadId=main['thread_id'],includeTurns=True))['thread']
                if any(t.get('status')=='inProgress' for t in thread.get('turns',[])):
                    return dict(status='blocked',code='visibility_main_busy',main=main)
                client.request('thread/resume',dict(threadId=main['thread_id']))
                saved=dict(status='pending',code='visibility_send_started',main=main)
                atomic_json(record,saved) # commit intent BEFORE the non-idempotent request
                reply=client.request('turn/start',dict(threadId=main['thread_id'],input=[
                    dict(type='text',text=bootstrap_text(config,main['generation']))]))
                saved['turn_id']=reply['turn']['id']
                atomic_json(record,saved)
            deadline=time.monotonic()+timeout
            while True:
                thread=client.request('thread/read',dict(threadId=main['thread_id'],includeTurns=True))['thread']
                turn=next((t for t in thread.get('turns',[]) if t.get('id')==saved['turn_id']),None)
                if binding(config)!=main:raise ValueError('main binding changed during visibility check')
                if turn and turn.get('status')=='completed':
                    saved.update(status='passed',code='visibility_turn_completed',gui_visibility='awaiting_owner_observation')
                    atomic_json(record,saved);return saved
                if turn and turn.get('status') in ('failed','interrupted'):
                    saved.update(status='blocked',code='visibility_turn_not_completed',observed_turn_status=turn['status'])
                    atomic_json(record,saved);return saved
                if time.monotonic()>=deadline:
                    saved.update(status='blocked',code='visibility_turn_pending')
                    atomic_json(record,saved);return saved
                time.sleep(.5)
        except Exception as exc:
            if saved:
                saved.update(status='blocked',code='visibility_check_incomplete' if saved.get('turn_id') else 'visibility_send_outcome_unknown',error_type=type(exc).__name__)
                atomic_json(record,saved)
                return saved
            raise
        finally:client.__exit__(None,None,None)


def status(config):
    p=paths(config)
    # Initialization creates the database before committing the protected main.
    # Only the supervisor's published report is a readiness signal; querying the
    # alias during that window would turn normal startup into a fatal exception.
    if not p['report'].exists(): return dict(status='blocked',code='runtime_not_started',main=None)
    report=json.loads(p['report'].read_text())
    if report.get('status')=='passed':
        try:
            client=rpc(config);client.__exit__(None,None,None)
            if report.get('main')!=binding(config): raise ValueError('main binding changed')
            if not health_ready(config):raise ValueError('router not ready')
            client=rpc(config,p['proxy']);client.__exit__(None,None,None)
        except Exception as exc: return dict(status='blocked',code='runtime_not_ready',detail=str(exc))
    return report


def signal_ready(config):
    """Persist a wakeup; the next maintenance tick consumes it without vendor imports."""
    from .coordinator import signal
    return signal(config, reason='runtime_ready')


def check_backend_available(advertised):
    """Probe validated endpoint. Never delete a protected daemon or its advertised link."""
    import socket
    advertised=Path(advertised)
    endpoint=backend_endpoint(advertised,allow_missing=True)
    if not endpoint.exists():return
    original=advertised.lstat()
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(2)
        try:sock.connect(str(endpoint))
        except ConnectionRefusedError:
            # Upstream owns protected daemon links; leave their cleanup to Codex.
            if advertised.is_symlink():return
            current=advertised.lstat()
            if (current.st_dev,current.st_ino)!=(original.st_dev,original.st_ino):
                raise ValueError('backend endpoint changed during stale check')
            advertised.unlink()
        else:raise ValueError('backend endpoint already occupied')


def backend_launch(config):
    """The same pinned CLI, installed permissions and environment for both owners."""
    p=runtime_paths(config)
    env=os.environ.copy();env['CODEX_HOME']=config['codex_home']
    for k in ('CODEX_APP_SERVER_WS_URL','CODEX_APP_SERVER_FORCE_CLI','CODEX_CLI_PATH','CODEX_APP_SERVER_USE_LOCAL_DAEMON'):env.pop(k,None)
    app=Path(config.get('runtime',{}).get('app','/Applications/ChatGPT.app'))
    cli=app/CLI_REL
    version=subprocess.check_output([str(cli),'--version'],text=True).strip()
    if version not in VALIDATED_CLI_VERSIONS: raise ValueError('bundled backend version not validated: '+version)
    q=json.dumps
    policy='permissions.persona-standard={extends=":workspace",workspace_roots={'+q(config['workspace'])+'=true},network={enabled=false}}'
    from .permission_policy import installed_overrides, layout as policy_layout
    if config.get('mode')=='production':
        scratch=policy_layout(Path.home().resolve())['scratch']
        if not scratch.is_dir() or scratch.is_symlink():raise ValueError('owner-installed task scratch missing')
        env['TMPDIR']=str(scratch)
        env['TMPPREFIX']=str(scratch/'zsh')
    overrides=installed_overrides(Path.home().resolve(), config.get('runtime', {}).get('default_permissions', 'persona-standard')) if config.get('mode')=='production' else ['-c','default_permissions="persona-standard"','-c',policy,'-c','projects.'+q(config['workspace'])+'={trust_level="trusted"}']
    return [str(cli),*overrides,'app-server','--listen','unix://'+str(p['backend'])],env,version


def serve(config, action='start', operation_id=None, *, gui_owner=None):
    if action not in ('start', 'initialize', 'rotate', 'abort-created'):
        raise ValueError('unknown runtime serve action')
    if action == 'abort-created':
        import re
        if not isinstance(operation_id, str) or not re.fullmatch(r'operation-[0-9a-f]{16}', operation_id):
            raise ValueError('abort requires an existing operation id')
    elif operation_id is not None:
        raise ValueError('operation id is only accepted for abort-created')
    p=runtime_paths(config)
    p['root'].joinpath('state').mkdir(parents=True,exist_ok=True,mode=0o700)
    p['root'].joinpath('logs').mkdir(exist_ok=True,mode=0o700)
    processes=[]; stopping=False
    def halt(*_):
        nonlocal stopping
        stopping=True
    signal.signal(signal.SIGTERM,halt);signal.signal(signal.SIGINT,halt)
    if gui_owner is None:
        lock=open(p['root']/'state/runtime.lock','a+')
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    else:
        if action != 'start':raise ValueError('GUI sidecar only starts an existing main')
        lock=os.fdopen(os.dup(gui_owner.runtime_lock_fd),'a+')
    maintenance=None
    try:
        if action in ('initialize','rotate','abort-created'):
            maintenance=open(p['root']/'state/maintenance.lock','a+')
            fcntl.flock(maintenance,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if gui_owner is None:prepare(config)
    except Exception as exc:
        atomic(p['report'],dict(status='blocked',code='runtime_preparation_blocked',detail=str(exc)))
        if maintenance is not None:maintenance.close()
        lock.close()
        raise
    p['stop'].unlink(missing_ok=True)
    def spawn(name,args,env):
        with open(p['root']/'logs'/f'{name}.log','ab') as log:
            proc=subprocess.Popen(args,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
        processes.append(proc);return proc
    def wait(check):
        deadline=time.monotonic()+30
        while not stopping and time.monotonic()<deadline:
            if gui_owner is not None:gui_owner.check()
            if any(proc.poll() is not None for proc in processes): raise RuntimeError('owned runtime process exited')
            try:
                if check():return
            except (OSError,RuntimeError):pass
            time.sleep(.15)
        raise RuntimeError('runtime readiness timeout')
    try:
        args,env,version=backend_launch(config)
        if gui_owner is None:
            check_backend_available(p['backend'])
            spawn('backend',args,env)
        def ready():
            client=rpc(config);client.__exit__(None,None,None);return True
        wait(ready)
        if action in ('initialize','rotate','abort-created'):
            before=binding(config)
            if action=='initialize' and before:raise ValueError('main already initialized')
            if action=='rotate' and not before:raise ValueError('main not initialized')
            if action == 'abort-created':
                req=p['root']/'state'/(operation_id+'.json')
                if read_json(req).get('operation_id') != operation_id:
                    raise ValueError('abort request differs from selected operation')
            else:
                req=p['root']/'state'/('operation-'+secrets.token_hex(8)+'.json')
                atomic(req,dict(operation_id=req.stem))
            args=[str(PACKAGE/'bin/codex-main-control'),'--action',action,'--request-file',str(req),'--config',str(p['router']),'--laptop-deployment',str(p['authorization'])]
            if action=='initialize':args+=['--bindings-file',str(p['root']/'config/bindings.json')]
            subprocess.run(args,env=env,check=True,timeout=240)
            if action == 'abort-created' and binding(config) != before:
                raise ValueError('main binding changed during candidate cleanup')
        main=binding(config)
        if not main:raise ValueError('initialize main first')
        visibility_result=visibility(config,maintenance_held=True) if action in ('initialize','rotate') else read_json(p['root']/'state'/('visibility-'+str(main['generation'])+'.json'),None)
        spawn('router',[str(PACKAGE/'bin/codex-persona-router'),'--action','serve','--config',str(p['router']),'--laptop-deployment',str(p['authorization'])],env)
        wait(lambda:health_ready(config))
        if p['proxy'].exists():
            import socket
            with socket.socket(socket.AF_UNIX) as sock:
                try:sock.connect(str(p['proxy']))
                except ConnectionRefusedError:p['proxy'].unlink()
                else:raise ValueError('proxy endpoint already occupied')
        spawn('proxy',[str(PACKAGE/'bin/gui-main-proxy'),'--listen',str(p['proxy']),'--backend',str(p['backend']),'--main',main['thread_id'],'--workspace',str(p['workspace']),'--permissions','persona-standard','--report',str(p['root']/'state/proxy.json')],env)
        wait(lambda:p['proxy'].exists())
        atomic(p['report'],dict(status='passed',code='runtime_running',main=main,version=version,supervisor_pid=os.getpid(),gui_url='ws+unix://localhost'+str(p['proxy'])+':/rpc',production_activated=config.get('mode')=='production',visibility=visibility_result))
        if gui_owner is not None:gui_owner.ready(main)
        if maintenance is not None:maintenance.close();maintenance=None
        signal_ready(config)
        from .gui_keepalive import Monitor
        gui_monitor = Monitor(config)
        if config.get('mode')=='production':
            spawn('diagnostics',[sys.executable,'-B','-m','lagrange_runtime.diagnostics',
                                 '--config',str(p['root']/'config/deployment.json')],env)
        while not stopping and not p['stop'].exists():
            if gui_owner is not None:gui_owner.check()
            if any(proc.poll() is not None for proc in processes):raise RuntimeError('owned runtime process exited')
            try:gui_monitor.tick()
            except Exception as exc:
                atomic_json(p['root']/'state/gui-keepalive.json',dict(status='failed',error_type=type(exc).__name__),durable=False)
            time.sleep(.5)
    except Exception as exc:
        atomic(p['report'],dict(status='failed',code='runtime_failed',detail=str(exc)));raise
    finally:
        try:
            if gui_owner is not None:gui_owner.stop_bridge()
        finally:
            for proc in reversed(processes):
                if proc.poll() is None:
                    os.killpg(proc.pid,signal.SIGTERM)
                    try:proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:os.killpg(proc.pid,signal.SIGKILL);proc.wait()
            if stopping or p['stop'].exists():atomic(p['report'],dict(status='blocked',code='runtime_stopped'))
            if maintenance is not None:maintenance.close()
            lock.close()


def gui_app(config):
    runtime = config.get('runtime', {})
    return Path(runtime.get('gui_app', runtime.get('app', '/Applications/ChatGPT.app')))


def gui_is_running(config):
    from .gui_instance import matches
    runtime = config.get('runtime', {})
    apps = {gui_app(config), Path(runtime.get('app', '/Applications/ChatGPT.app')),
            Path('/Applications/ChatGPT.app')}
    listing = subprocess.check_output(['/bin/ps', '-axo', 'command='], text=True)
    data = runtime.get('gui_data_dir')
    return any(matches(line.strip(), apps, data) for line in listing.splitlines())


def command(config,action):
    try:
        if action=='prepare':return prepare(config)
        if action=='status':
            if config.get('mode')=='production':
                from .diagnostics import read_status
                return read_status(Path(config['root']))
            return status(config)
        if action=='verify-live':return verify_live(config)
        if action=='visibility':return visibility(config)
        if action in ('gui-pause','gui-resume'):
            from .gui_keepalive import pause
            return pause(config, action=='gui-pause')
        p=runtime_paths(config)
        if action=='stop':
            atomic(p['stop'],dict(requested_at=time.time()))
            return dict(status='passed',code='stop_requested')
        if action in ('gui', 'start') and config.get('runtime', {}).get('gui_owned') is True:
            from . import service_control
            plan = service_plan(config)
            plist = p['root']/'config'/(plan['Label']+'.plist')
            report = service_control.start(config, plist, binding(config))
            return dict(report, code='gui_owned_ready')
        if action in ('start','initialize','rotate'):
            app=gui_app(config)
            if action=='rotate':
                if gui_is_running(config):raise ValueError('close GUI before rotation')
            if status(config).get('status')=='passed':raise ValueError('stop runtime and close test GUI before lifecycle operation')
            deployment=p['root']/'config/deployment.json'
            if not deployment.exists():raise ValueError('install deployment config first')
            prepare(config)
            (p['root']/'logs').mkdir(exist_ok=True,mode=0o700)
            env=os.environ.copy();env['PYTHONPATH']=str(PACKAGE/'src');env['PYTHONDONTWRITEBYTECODE']='1'
            with open(p['root']/'logs/runtime-supervisor.log','ab') as log:
                proc=subprocess.Popen([sys.executable,'-B','-m','lagrange_runtime.runtime','serve','--config',str(deployment),'--action',action],env=env,stdout=log,stderr=log,stdin=subprocess.DEVNULL,start_new_session=True)
            return dict(status='blocked',code='runtime_starting',pid=proc.pid,next='runtime status; initialization requires configured owner authentication')
        if action=='gui':
            report=status(config)
            if report.get('status')!='passed':return report
            app=gui_app(config)
            if gui_is_running(config):raise ValueError('this GUI instance is already running')
            from .gui_instance import launch_spec
            args,env=launch_spec(config,app,report['gui_url'])
            log_path=p['root']/'logs/gui.log'
            log_path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
            fd=os.open(log_path,os.O_WRONLY|os.O_CREAT|os.O_APPEND,0o600)
            with os.fdopen(fd,'ab') as log:
                proc=subprocess.Popen(args,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,close_fds=True,start_new_session=True)
            return dict(status='passed',code='gui_launched',pid=proc.pid,log=str(log_path),acceptance='verify synthetic home and main in GUI; ordinary Dock startup not yet qualified')
        raise ValueError('unknown runtime action')
    except Exception as exc:return dict(status='failed',code='runtime_action_rejected',detail=str(exc))


def service_plan(config):
    """Return an owner-installed login service; never install or bootstrap it here."""
    p=runtime_paths(config)
    return {
      'Label':'local.system.facilities.runtime.'+hashlib.sha256(str(p['root']).encode()).hexdigest()[:12],
      'ProgramArguments':[sys.executable,'-B','-m','lagrange_runtime.runtime','host' if config.get('runtime',{}).get('gui_owned') is True else 'serve','--config',str(p['root']/'config/deployment.json'),'--action','start'],
      'EnvironmentVariables':{'PYTHONPATH':str(PACKAGE/'src'),'PYTHONDONTWRITEBYTECODE':'1'},
      'RunAtLoad':True, 'KeepAlive':{'SuccessfulExit':False}, 'ThrottleInterval':30,
      'ExitTimeOut':90,
      'SoftResourceLimits':{'NumberOfFiles':4096},
      'StandardOutPath':str(p['root']/'logs/runtime-service.log'),
      'StandardErrorPath':str(p['root']/'logs/runtime-service.log'),
      'WorkingDirectory':str(p['root']),
    }


def main(argv=None):
    parser=argparse.ArgumentParser();parser.add_argument('command');parser.add_argument('--config',required=True);parser.add_argument('--action',default='start');parser.add_argument('--operation-id');args=parser.parse_args(argv)
    config=json.loads(Path(args.config).read_text())
    if args.command=='serve':serve(config,args.action,args.operation_id)
    elif args.command=='host':
        from .gui_host import serve as host
        host(config)
    else:print(json.dumps(command(config,args.command),ensure_ascii=False,indent=2))

if __name__=='__main__':main()
