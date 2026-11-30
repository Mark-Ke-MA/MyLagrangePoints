#!/usr/bin/env python3
"""Independent owner save/restore entry. Install outside all rollback roots."""
import argparse
from contextlib import ExitStack, closing
from dataclasses import replace
from datetime import datetime
import json
import hashlib
import os
from pathlib import Path
import plistlib
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import traceback

sys.dont_write_bytecode = True
PACKAGE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PACKAGE/'src'), str(PACKAGE/'vendor/mqelite/src')]
from lagrange_runtime import backup, backup_cycle, checkpoint, runtime, service_control, memory, gui_host
from lagrange_runtime.common import atomic_json, lock, read_json
from lagrange_runtime.install import verify_package

OWNER = Path('/Users/owner')
ROOT = OWNER/'.codex-system'
RESCUE = OWNER/'.codex-rescue/system'
WORK = OWNER/'Desktop/CodexSpace/Private_System'
VOLUME = Path('/Volumes/SSD_2TB_BackupVolume')
POINTS = VOLUME/'CodexBackup/system-checkpoints'
MAINT = 'local.system.maintenance.'+hashlib.sha256(str(ROOT).encode()).hexdigest()[:10]
RUNTIME = 'local.system.facilities.runtime.'+hashlib.sha256(str(ROOT).encode()).hexdigest()[:12]
AGENTS = OWNER/'Library/LaunchAgents'
ROOTS = {'.codex-system': ROOT, 'Private_System': WORK}


def target_map():
    return dict(ROOTS, **{'launchagents/'+label+'.plist':AGENTS/(label+'.plist') for label in (MAINT,RUNTIME)})


def service_links():
    return {"launchagents/"+label+".plist": ROOT/"config"/(label+".plist")
            for label in (MAINT,RUNTIME)}


def prepare_service_links(assembled):
    """Recreate the two deployment links from verified archived plist contents.

    Never read through a staged absolute link: it points at production until
    the facility tree is installed. Verify against the staged config instead.
    """
    assembled = Path(assembled)
    for name, destination in service_links().items():
        source = assembled/name
        saved = assembled/'.codex-system/config'/destination.name
        if saved.is_symlink() or not saved.is_file():
            raise ValueError('saved_service_configuration_missing')
        data = saved.read_bytes()
        if plistlib.loads(data).get('Label') != destination.stem:
            raise ValueError('saved_service_label_mismatch')
        if source.is_symlink():
            if os.readlink(source) != str(destination):
                raise ValueError('saved_service_link_changed')
            continue
        if not source.is_file() or source.read_bytes() != data:
            raise ValueError('archived_service_copies_differ')
        temporary = source.with_name('.'+source.name+'.link')
        if os.path.lexists(temporary):
            if not temporary.is_symlink() or os.readlink(temporary) != str(destination):
                raise ValueError('staged_service_link_conflict')
        else:
            temporary.symlink_to(destination)
        os.replace(temporary,source)


def validate_restored_dependencies(assembled, main):
    """Check saved identity and concrete startup files without starting services."""
    assembled = Path(assembled)
    facility = assembled/'.codex-system'
    cfg = json.loads((facility/'config/deployment.json').read_text())
    if (cfg['root'],cfg['codex_home'],cfg['workspace']) != (str(ROOT),str(ROOT/'home'),str(WORK)):
        raise ValueError('saved_production_paths_differ')
    def mapped(value):
        path = Path(value)
        for label, live in ROOTS.items():
            if path == live or path.is_relative_to(live):
                return assembled/label/path.relative_to(live)
        return path
    checked = 0
    for label in (MAINT,RUNTIME):
        data = plistlib.loads((facility/'config'/(label+'.plist')).read_bytes())
        arguments = list(data.get('ProgramArguments',[]))
        values = list(arguments)
        if data.get('Program'):values.append(data['Program'])
        if data.get('WorkingDirectory'):values.append(data['WorkingDirectory'])
        env = data.get('EnvironmentVariables',{})
        values += env.get('PYTHONPATH','').split(os.pathsep)
        executable=data.get('Program') or (arguments[0] if arguments else None)
        if not executable or not mapped(executable).is_file() or not os.access(mapped(executable),os.X_OK):
            raise ValueError('saved_service_executable_unavailable')
        if '-m' in arguments:
            module=Path(*arguments[arguments.index('-m')+1].split('.'))
            imports=[mapped(x) for x in env.get('PYTHONPATH','').split(os.pathsep) if x]
            if not any((base/module).with_suffix('.py').is_file() or (base/module/'__init__.py').is_file() for base in imports):
                raise ValueError('saved_service_module_missing')
        for value in values:
            if isinstance(value,str) and value.startswith('/'):
                path=mapped(value)
                if not path.exists():raise ValueError('saved_startup_dependency_missing')
                if path.is_relative_to(assembled) and not path.resolve().is_relative_to(assembled.resolve()):
                    raise ValueError('saved_startup_dependency_escapes_snapshot')
                checked += 1
    if cfg.get('mode')=='production':
        required=[facility/'config'/n for n in ('runtime-cutover.json','runtime-authorization.json','router.json')]
        required += [assembled/'.codex-system/home'/n for n in ('AGENTS.md','config.toml')]
        app=Path(cfg.get('runtime',{}).get('app','/Applications/ChatGPT.app'))
        required.append(mapped(app/runtime.CLI_REL))
        if any(not path.is_file() for path in required):raise ValueError('saved_runtime_startup_material_missing')
        if not runtime.gui_app(cfg).exists():raise ValueError('external_GUI_app_missing')
    for db_path,query in (
            (facility/'state/router/router.db',"SELECT thread_id,generation,protected,status FROM thread_aliases WHERE alias='main'"),
            (assembled/'.codex-system/home/state_5.sqlite','SELECT id FROM threads WHERE id=?')):
        with closing(sqlite3.connect(db_path.as_uri()+'?mode=ro',uri=True)) as db:
            if db.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise ValueError('saved_database_check_failed')
            if db_path.name=='router.db':
                row=db.execute(query).fetchone()
                if row!=(main['thread_id'],main['generation'],1,'active'):raise ValueError('saved_main_binding_differs')
            elif not db.execute(query,(main['thread_id'],)).fetchone():raise ValueError('saved_main_history_missing')
    if not (assembled/'.codex-system/home/auth.json').is_file():raise ValueError('saved_login_material_missing')
    return dict(status='passed',startup_paths_checked=checked,main_present=True,login_material_present=True)


def config():
    cfg = json.loads((ROOT/'config/deployment.json').read_text())
    if (cfg['root'],cfg['codex_home'],cfg['workspace']) != (str(ROOT),str(ROOT/'home'),str(WORK)):
        raise ValueError('unexpected_production_roots')
    return cfg


def check_location():
    if Path.home() != OWNER or not PACKAGE.is_relative_to(RESCUE/'releases'):
        raise ValueError('use_independently_installed_rescue_entry')
    verify_package(PACKAGE)
    for path in (RESCUE,POINTS):checkpoint.outside(path, ROOTS.values())


def require_volume():
    if not VOLUME.is_mount():raise ValueError('BackupVolume_not_mounted')


def maintenance(start):
    target = f'gui/{os.getuid()}/{MAINT}'
    if start:
        if service_control.present(target):return
        argv = ['/bin/launchctl','bootstrap',f'gui/{os.getuid()}',str(AGENTS/(MAINT+'.plist'))]
    else:
        if not service_control.present(target):return
        argv = ['/bin/launchctl','bootout',target]
    result = subprocess.run(argv,capture_output=True,timeout=30)
    if result.returncode or service_control.present(target) != start:
        raise RuntimeError('maintenance_service_transition_failed')


def stop(cfg):
    if not gui_host.enabled(cfg) and runtime.gui_is_running(cfg):raise ValueError('close_GUI_before_save_or_restore')
    runtime.command(cfg,'gui-pause')
    maintenance(False)
    service_control.stop(ROOT, AGENTS/(RUNTIME+'.plist'))


def start(cfg, main):
    plist = AGENTS/(RUNTIME+'.plist')
    if service_control.present(service_control.target(plist)):
        state = runtime.status(cfg)
        if state.get('status') != 'passed' or state.get('main') != main:
            service_control.stop(ROOT,plist)
            state = service_control.start(cfg,plist,main)
    else:
        state = service_control.start(cfg,plist,main)
    maintenance(True)
    if runtime.command(cfg,'gui-resume').get('status') != 'passed':
        raise RuntimeError('GUI_resume_failed')
    return dict(status='passed',main_verified=True,supervisor_pid=state['supervisor_pid'],
                maintenance_loaded=True,gui_resume_requested=True,
                frontend_delivery='owner must verify Remote or local GUI')


def name(value):
    if not re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}',value):
        raise ValueError('invalid_checkpoint_name')
    return value


def point_id(requested):
    return name(requested or read_json(RESCUE/'active.json',{})['point'])


def phase(run, state, value):
    state['phase'] = value
    atomic_json(run/'operation.json',state)
    atomic_json(RESCUE/'last-operation.json',dict(action=state['action'],point=state['point'],phase=value))
    print(value,flush=True)


def save(ident):
    require_volume()
    ident = name(ident or datetime.now().strftime('%Y%m%dT%H%M%S'))
    point = POINTS/ident; run = RESCUE/'runs'/ident
    if point.exists() or run.exists():raise ValueError('checkpoint_name_already_used')
    cfg = config()
    checkpoint.target_layout(target_map(),allowed_links=service_links())
    if not gui_host.enabled(cfg) and runtime.gui_is_running(cfg):raise ValueError('close_GUI_before_save_or_restore')
    runtime.require_idle(cfg)
    if read_json(ROOT/'state/backup-weekly.json',{}).get('pending'):
        raise ValueError('finish_pending_backup_with_force_before_offline_save')
    run.mkdir(parents=True,mode=0o700); point.mkdir(parents=True,mode=0o700)
    services = run/'service-capture';services.mkdir(mode=0o700)
    for label in (MAINT,RUNTIME):
        source = AGENTS/(label+'.plist')
        if plistlib.loads(source.read_bytes())['Label'] != label:raise ValueError('service_label_mismatch')
        shutil.copy2(source,services/source.name)
    main = runtime.binding(cfg)
    state = dict(action='save',point=ident,status='running',main=main)
    phase(run,state,'stopping_writers')
    with lock(ROOT/'state/maintenance.lock'),lock(ROOT/'state/backup-upload.lock'):
        stop(cfg)
        if gui_host.enabled(cfg) and runtime.require_queue_idle(cfg) != main:
            raise ValueError('main_changed_or_new_work_arrived_during_save_stop')
    phase(run,state,'capturing_stopped_production')
    checkpoint.seed_materials(Path(cfg['backup']['local']['destination'])/'materials',point/'materials')
    checkpoint.capture(cfg,run/'control',point,services)
    archive = point/'current.tar.gz'
    metadata = dict(schema=1,point=ident,status='ready',main=main,
                    archive_sha256=backup.digest(archive),rescue_release=PACKAGE.name)
    atomic_json(point/'checkpoint.json',metadata)
    atomic_json(RESCUE/'active.json',dict(point=ident))
    phase(run,state,'saved_services_stopped')
    return dict(status='passed',point=ident,services_stopped=True,
                task_output_directory=str(run),restore_command='system-rescue restore --point '+ident+' --reboot')


def rebuild_index(assembled):
    from mqelite.config import load_config
    facility = assembled/'.codex-system'
    mq = replace(load_config(facility/'config/mqelite.toml'),data_root=facility/'memory')
    return memory.initialize_recall(dict(root=str(facility),persona=mq.persona_id,
                                        memory_root=str(mq.data_root)),mq)


def restore(ident, reboot):
    require_volume()
    ident = point_id(ident);point = POINTS/ident;run = RESCUE/'runs'/ident
    metadata = read_json(point/'checkpoint.json',{})
    if metadata.get('status') != 'ready' or metadata.get('point') != ident:
        raise ValueError('checkpoint_not_ready')
    if backup.digest(point/'current.tar.gz') != metadata['archive_sha256']:
        raise ValueError('checkpoint_archive_changed')
    assembled = run/'assembled'; journal = run/'restore-files.json'
    if read_json(journal,{}).get('phase') in ('returning_originals','originals_returned'):
        raise ValueError('restore_was_undone_use_new_checkpoint')
    state = read_json(run/'restore.json',dict(action='restore',point=ident,status='running'))
    if state.get('status') == 'passed' and (not reboot or state.get('rebooted')):
        return state
    if not journal.exists():
        phase(run,state,'verify_and_assemble')
        if not assembled.exists():backup_cycle.restore(point/'current.tar.gz',assembled)
        rebuild_index(assembled)
        prepare_service_links(assembled)
        validate_restored_dependencies(assembled,metadata['main'])
        checkpoint.plan_install(assembled,target_map(),allowed_links=service_links())
        # Preserve the independent record before touching any live tree.
        atomic_json(run/'restore.json',state)
    # Use the saved production configuration even when current config is broken.
    saved = assembled/'.codex-system/config/deployment.json'
    cfg = json.loads(saved.read_text()) if saved.exists() else config()
    if not gui_host.enabled(cfg) and runtime.gui_is_running(cfg):raise ValueError('close_GUI_before_save_or_restore')
    layout = None if journal.exists() else checkpoint.target_layout(target_map(),allowed_links=service_links())
    phase(run,state,'stopping_writers_for_restore')
    partial = journal.exists() and read_json(journal)['phase'] != 'files_restored'
    with ExitStack() as stack:
        if partial:
            # A root may currently be renamed aside. Never recreate it merely
            # to open a lock: that would defeat restartable directory swaps.
            if any(service_control.present(f'gui/{os.getuid()}/{label}') for label in (MAINT,RUNTIME)):
                raise ValueError('services_restarted_during_partial_restore')
        else:
            # Saved plist supplies identity even if the live plist is damaged.
            service_control.stop(ROOT,run/'service-capture'/(RUNTIME+'.plist'))
            maintenance(False)
            stack.enter_context(lock(ROOT/'state/maintenance.lock'))
            stack.enter_context(lock(ROOT/'state/backup-upload.lock'))
        phase(run,state,'restoring_files')
        files = checkpoint.install_trees(assembled,target_map(),journal,allowed_links=service_links(),expected_layout=layout)
    state.update(status='passed',phase='files_restored_services_stopped',rebooted=False,
                 displaced_paths=files['displaced_paths'])
    atomic_json(run/'restore.json',state)
    if reboot:
        phase(run,state,'starting_restored_services')
        state['startup'] = start(config(),metadata['main'])
        state.update(phase='restored_and_started',rebooted=True)
        atomic_json(run/'restore.json',state)
    return state


def undo_restore(ident, reboot):
    """Return pre-restore trees using only the independent local transaction."""
    ident = point_id(ident); run = RESCUE/'runs'/ident
    assembled = run/'assembled'; journal = run/'restore-files.json'
    record = checkpoint.return_plan(assembled,target_map(),journal,allowed_links=service_links())
    state = read_json(run/'undo.json',dict(action='undo-restore',point=ident,status='running'))
    if record['phase']=='originals_returned' and state.get('status')=='passed' and (
            not reboot or state.get('rebooted')):
        return state
    # Read the original configuration even if its canonical root is absent.
    op = next(op for op in record['operations'] if op['name']=='.codex-system')
    original = Path(op['displaced']) if Path(op['displaced']).exists() else Path(op['target'])
    cfg = json.loads((original/'config/deployment.json').read_text())
    if not gui_host.enabled(cfg) and runtime.gui_is_running(cfg):raise ValueError('close_GUI_before_save_or_restore')
    phase(run,state,'stopping_writers_for_undo')
    partial = record['phase'] in ('installing','returning_originals')
    with ExitStack() as stack:
        if partial:
            if any(service_control.present(f'gui/{os.getuid()}/{label}') for label in (MAINT,RUNTIME)):
                raise ValueError('services_restarted_during_partial_restore')
        else:
            maintenance(False)
            service_control.stop(ROOT,run/'service-capture'/(RUNTIME+'.plist'))
            stack.enter_context(lock(ROOT/'state/maintenance.lock'))
            stack.enter_context(lock(ROOT/'state/backup-upload.lock'))
        phase(run,state,'returning_original_files')
        files = checkpoint.return_originals(assembled,target_map(),journal,allowed_links=service_links())
    state.update(status='passed',phase='original_files_returned',rebooted=False,**{
        'restored_trees_retained':files['restored_trees_retained']})
    atomic_json(run/'undo.json',state)
    if reboot:
        phase(run,state,'starting_original_services')
        cfg = config()
        state['startup'] = start(cfg,runtime.binding(cfg))
        state.update(phase='originals_returned_and_started',rebooted=True)
        atomic_json(run/'undo.json',state)
    return state


def run_task(command):
    if command and command[0]=='--':command=command[1:]
    if not command:raise ValueError('task_command_required')
    ident=point_id(None);run=RESCUE/'runs'/ident
    record=dict(action='task',point=ident,status='running',command=command)
    atomic_json(run/'task.json',record)
    with (run/'task.log').open('ab') as output:
        result=subprocess.run(command,stdout=output,stderr=subprocess.STDOUT)
    record.update(status='passed' if result.returncode==0 else 'failed',exit_code=result.returncode)
    atomic_json(run/'task.json',record)
    return dict(status=record['status'],point=ident,exit_code=result.returncode,output=str(run/'task.log'))


def failure_record(exc):
    """Keep full exception details owner-private, outside the rollback roots."""
    directory = RESCUE/'errors'
    try:
        directory.mkdir(parents=True,mode=0o700,exist_ok=True)
        fd, filename = tempfile.mkstemp(prefix='error-',suffix='.txt',dir=directory)
        with os.fdopen(fd,'w',encoding='utf-8') as stream:
            traceback.print_exception(type(exc),exc,exc.__traceback__,file=stream)
            stream.flush()
            os.fsync(stream.fileno())
        return dict(error_record=str(filename))
    except OSError as record_error:
        # Report a storage failure without replacing or disclosing the original error.
        return dict(error_record=None,error_record_write_error=type(record_error).__name__)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action',required=True)
    sub.add_parser('check')
    sub.add_parser('save').add_argument('--name')
    p = sub.add_parser('restore');p.add_argument('--point');p.add_argument('--reboot',action='store_true')
    p = sub.add_parser('undo-restore');p.add_argument('--point',required=True);p.add_argument('--reboot',action='store_true')
    sub.add_parser('resume')
    sub.add_parser('run-task').add_argument('command',nargs=argparse.REMAINDER)
    args = parser.parse_args();os.umask(0o077)
    try:
        check_location()
        with lock(RESCUE/'operation.lock'):
            if args.action == 'check':
                cfg=config()
                layout=checkpoint.target_layout(target_map(),allowed_links=service_links())
                result=dict(status='passed',action='check',release=PACKAGE.name,
                            gui_running=runtime.gui_is_running(cfg),runtime=runtime.status(cfg).get('status'),
                            backupvolume_mounted=VOLUME.is_mount(),
                            pending_backup=bool(read_json(ROOT/'state/backup-weekly.json',{}).get('pending')),
                            restore_roots=[str(p) for p in ROOTS.values()],production_changed=False,
                            restore_layout_checked=True,restore_target_count=len(layout))
            elif args.action == 'save':result=save(args.name)
            elif args.action == 'restore':result=restore(args.point,args.reboot)
            elif args.action == 'undo-restore':result=undo_restore(args.point,args.reboot)
            elif args.action == 'run-task':result=run_task(args.command)
            else:
                previous=read_json(RESCUE/'last-operation.json',{})
                if previous.get('point'):
                    journal=RESCUE/'runs'/name(previous['point'])/'restore-files.json'
                    if read_json(journal,{}).get('phase') in ('installing','returning_originals'):
                        raise ValueError('finish_file_transaction_before_resume')
                cfg=config();result=start(cfg,runtime.binding(cfg))
    except Exception as exc:
        # Private exception values stay local; known operator conditions remain usable.
        safe={'close_GUI_before_save_or_restore','finish_pending_backup_with_force_before_offline_save',
              'checkpoint_name_already_used','checkpoint_not_ready','checkpoint_archive_changed',
              'BackupVolume_not_mounted','use_independently_installed_rescue_entry'}
        result=dict(status='stopped',error_type=type(exc).__name__,
                    reason=str(exc) if str(exc) in safe else 'inspect_external_operation_record',
                    action=args.action,operation=read_json(RESCUE/'last-operation.json',{}),
                    error_location=[dict(file=Path(f.filename).name,line=f.lineno,function=f.name)
                                    for f in traceback.extract_tb(exc.__traceback__)[-4:]])
        result.update(failure_record(exc))
    try:
        atomic_json(RESCUE/'last-result.json',result)
    except OSError as record_error:
        result['summary_record_write_error'] = type(record_error).__name__
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result['status']=='passed' else 1


if __name__=='__main__':raise SystemExit(main())
