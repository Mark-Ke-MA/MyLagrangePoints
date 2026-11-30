"""Relocatable owner installer. Default installation is a synthetic test cell."""
from datetime import datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import plistlib
import platform
import shutil
import subprocess
import sys
from zoneinfo import ZoneInfo

from .common import atomic_json, load_config, lock, validate_config, production_layout

PACKAGE = Path(__file__).resolve().parents[2]


def verify_package(package=PACKAGE):
    package = Path(package).resolve()
    manifest = json.loads((package / 'MANIFEST.json').read_text())
    if manifest.get('schema') != 1:
        raise ValueError('invalid package manifest')
    for name, digest in manifest['files'].items():
        p = package / name
        if Path(name).is_absolute() or '..' in Path(name).parts or p.is_symlink() or not p.resolve().is_relative_to(package):
            raise ValueError('invalid package path')
        if hashlib.sha256(p.read_bytes()).hexdigest() != digest:
            raise ValueError('package checksum mismatch: ' + name)
    actual = {str(p.relative_to(package)) for p in package.rglob('*') if p.is_file() and p != package / 'MANIFEST.json'}
    if actual != set(manifest['files']):
        raise ValueError('package file set differs from manifest')
    return hashlib.sha256((package / 'MANIFEST.json').read_bytes()).hexdigest()[:16]


def inspect(root):
    root = Path(root).expanduser().resolve()
    backend = Path('/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex')
    return {'status': 'passed' if sys.version_info >= (3, 11) else 'blocked',
            'python': platform.python_version(), 'python_executable': sys.executable,
            'system': platform.system(), 'architecture': platform.machine(),
            'target_root': str(root), 'existing_deployment': (root / 'config/deployment.json').exists(),
            'gui_app_present': backend.exists(), 'network_checked': False, 'credentials_read': False}


def default_config(root):
    root = Path(root).resolve()
    home = root / 'runtime-home'
    now = datetime.now(ZoneInfo('Europe/London'))
    memory_date = now.date() - timedelta(days=int(now.hour < 3))
    return {'schema': 1, 'mode': 'synthetic', 'persona': 'gui-test',
            'root': str(root), 'codex_home': str(home), 'workspace': str(root / 'workspace'),
            'memory_root': str(root / 'memory'), 'timezone': 'Europe/London',
            'backend_socket': str(home / 'app-server-control/app-server-control.sock'),
            'history_socket': str(root / 'run/history.sock'),
            'runtime': {},
            'memory': {'enabled': False, 'start_date': str(memory_date),
                       'mqelite_config': str(root / 'config/mqelite.toml'), 'recent_days': 3, 'max_days_per_run': 7,
                       'allow_initial_partial': True},
            'backup': {'enabled': False, 'includes': [
                {'name': name, 'path': str(root / name)} for name in ('memory', 'state', 'config', 'migration', 'workspace')]},
            'cleanup': {'enabled': False, 'apply_enabled': False},
            'activation': {'enabled': False}}


def install(root, package=PACKAGE):
    package = Path(package).resolve()
    version = verify_package(package)
    requested = Path(root).expanduser().absolute()
    if requested.exists() and requested.is_symlink():
        raise ValueError('installation root must not be a symlink')
    root = requested.resolve()
    if root == Path.home() or root == Path('/') or len(root.parts) < 3:
        raise ValueError('dedicated install directory required')
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Existing synthetic installs may have been edited. Refuse redirected
    # managed paths before reading config, opening locks or writing releases.
    managed = ('config', 'state', 'memory', 'migration', 'backup-spool', 'logs',
               'run', 'workspace', 'runtime-home', 'bin', 'releases', '.install.lock',
               'config/deployment.json', 'state/install.json', 'bin/system')
    for name in managed:
        if (root / name).is_symlink():
            raise ValueError('managed installation path must not be a symlink: ' + name)
    with lock(root / '.install.lock'):
        cfg_path = root / 'config/deployment.json'
        if cfg_path.exists():
            cfg = load_config(cfg_path)
            if cfg['root'] != str(root) or cfg['mode'] != 'synthetic':
                raise ValueError('existing production or mismatched deployment requires reviewed upgrade')
        else:
            allowed = {'.install.lock'}
            if any(p.name not in allowed for p in root.iterdir()):
                raise ValueError('new install requires empty target directory')
            cfg = default_config(root)
        validate_config(cfg)
        for name in ('config', 'state', 'memory', 'migration', 'backup-spool', 'logs', 'run', 'workspace', 'runtime-home', 'bin', 'releases'):
            (root / name).mkdir(exist_ok=True, mode=0o700)
        release = root / 'releases' / version
        if release.is_symlink():
            raise ValueError('release must not be a symlink')
        if release.exists():
            if verify_package(release) != version:
                raise ValueError('installed release is corrupt')
        else:
            stage = root / 'releases' / ('.' + version + '.partial')
            if stage.exists():
                raise ValueError('partial installation exists; inspect before retrying')
            shutil.copytree(package, stage)
            verify_package(stage)
            os.replace(stage, release)
        if not cfg_path.exists():
            atomic_json(cfg_path, cfg)
        active = root / 'current'
        if active.exists() and not active.is_symlink():
            raise ValueError('current must be installer-managed symlink')
        previous = os.readlink(active) if active.is_symlink() else None
        temp = root / '.current.next'
        if temp.exists() or temp.is_symlink():
            raise ValueError('unresolved activation link exists')
        temp.symlink_to(Path('releases') / version)
        os.replace(temp, active)
        # Python launcher avoids shell escaping for paths containing spaces.
        launcher = root / 'bin/system'
        text = '#!' + sys.executable + '\nimport os,sys\nfrom pathlib import Path\n'
        text += 'root=Path(__file__).resolve().parent.parent\n'
        text += 'os.execv(sys.executable,[sys.executable,"-B",str(root/"current/entry.py"),"--config",str(root/"config/deployment.json"),*sys.argv[1:]])\n'
        launcher.write_text(text)
        launcher.chmod(0o700)
        atomic_json(root / 'state/install.json', {'schema': 1, 'release': version, 'previous': previous,
                    'package_verified': True, 'mode': 'synthetic', 'services_loaded': False})
    return {'status': 'passed', 'root': str(root), 'release': version,
            'entry': str(launcher), 'services_started': False, 'production_changed': False}


def production_config(root):
    """Inactive candidate for the agreed owner-local layout."""
    owner = Path.home().resolve()
    root = Path(root).expanduser().absolute()
    if root != owner / '.codex-system' or root.resolve() != root:
        raise ValueError('production root must be canonical ~/.codex-system')
    cfg = default_config(root)
    cfg.update(mode='production', persona='system',
               **{key: str(path) for key, path in production_layout(owner).items()})
    cfg['backend_socket'] = str(Path(cfg['codex_home']) / 'app-server-control/app-server-control.sock')
    # Final memory continuity date and backup scope are supplied during cutover review.
    cfg['memory']['allow_initial_partial'] = False
    cfg['runtime']['gui_keepalive'] = True
    return validate_config(cfg)


def stage_production(root, package=PACKAGE):
    """Install an inert release/candidate, without changing any active home or services."""
    from . import runtime
    package = Path(package).resolve()
    version = verify_package(package)
    cfg = production_config(root)
    root = Path(cfg['root'])
    # Staging coexists with the already validated backup-link config and diagnostics.
    for relative in ('releases', 'migration', 'migration/staged-production', 'migration/staged-production/deployment.json', '.install.lock'):
        if (root / relative).is_symlink():
            raise ValueError('staging path must not be a symlink: ' + relative)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with lock(root / '.install.lock'):
        active = root / 'config/deployment.json'
        if active.exists():
            raise ValueError('active deployment already exists; use reviewed upgrade process')
        (root / 'releases').mkdir(exist_ok=True, mode=0o700)
        release = root / 'releases' / version
        if release.is_symlink():
            raise ValueError('release must not be a symlink')
        if release.exists():
            if verify_package(release) != version:
                raise ValueError('installed release is corrupt')
        else:
            partial = release.with_name('.' + version + '.partial')
            if partial.exists() or partial.is_symlink():
                raise ValueError('partial release exists; inspect before retrying')
            shutil.copytree(package, partial)
            verify_package(partial)
            os.replace(partial, release)
        candidate = root / 'migration/staged-production/deployment.json'
        # Retain a previously reviewed candidate instead of discarding later scope edits.
        if candidate.exists():
            existing = load_config(candidate)
            for key in ('mode', 'persona', 'root', 'codex_home', 'workspace'):
                if existing[key] != cfg[key]:
                    raise ValueError('existing staged candidate layout differs')
            cfg = existing
        else:
            atomic_json(candidate, cfg)
        plan = runtime.prepare_production(cfg)
        result = dict(status='passed', code='production_staged', root=str(root),
                      release=version, release_path=str(release), candidate_config=str(candidate),
                      runtime_plan=plan['plan'], services_started=False, production_activated=False,
                      codex_home_changed=False, activation_implemented=False,
                      remaining=['persona and permission configuration review',
                                 'memory continuity import and cutoff',
                                 'backup scope and real baseline',
                                 'separate owner-reviewed runtime cutover'])
        atomic_json(candidate.parent / 'stage.json', result)
        return result


def service(config, action):
    from . import runtime
    validate_config(config)
    if config['mode'] == 'production':
        try:
            runtime.runtime_paths(config)
        except ValueError as exc:
            return {'status': 'blocked', 'reason': str(exc)}
    if action not in ('prepare', 'load', 'unload'):
        raise ValueError('unsupported service action')
    root = Path(config['root'])
    label = 'local.system.maintenance.' + hashlib.sha256(str(root).encode()).hexdigest()[:10]
    maintenance = {'Label': label, 'ProgramArguments': [str(root / 'bin/system'), 'tick'],
                   'RunAtLoad': True, 'StartInterval': 900,
                   'StandardOutPath': str(root / 'logs/maintenance.stdout.log'),
                   'StandardErrorPath': str(root / 'logs/maintenance.stderr.log'),
                   'ProcessType': 'Background'}
    plans = [('runtime', runtime.service_plan(config)), ('maintenance', maintenance)]
    if action == 'prepare':
        outputs = []
        for component, data in plans:
            plist = root / 'config' / (data['Label'] + '.plist')
            temporary = plist.with_suffix('.plist.tmp')
            with temporary.open('wb') as stream:
                plistlib.dump(data, stream)
            temporary.chmod(0o600)
            os.replace(temporary, plist)
            outputs.append({'component': component, 'label': data['Label'], 'plist': str(plist)})
        return {'status': 'passed', 'services': outputs, 'loaded': False}
    if platform.system() != 'Darwin':
        return {'status': 'blocked', 'reason': 'launchd_requires_macos'}
    if action == 'load':
        if runtime.binding(config) is None:
            return {'status': 'blocked', 'reason': 'initialize_main_before_loading_services'}
        if runtime.status(config).get('status') == 'passed':
            return {'status': 'blocked', 'reason': 'stop_detached_runtime_before_service_load'}
        service(config, 'prepare')
        if config.get('runtime', {}).get('gui_owned') is True:
            from .gui_keepalive import pause
            (root/'state/runtime-stop.json').unlink(missing_ok=True)
            pause(config, False)
    ordered = plans if action == 'load' else list(reversed(plans))
    outcomes = []
    for component, data in ordered:
        if action == 'load':
            if config.get('runtime', {}).get('gui_owned') is True:
                enable = subprocess.run(['/bin/launchctl', 'enable', f'gui/{os.getuid()}/{data["Label"]}'],
                                        capture_output=True, text=True, timeout=15)
                if enable.returncode:
                    raise RuntimeError('launchctl enable failed: '+enable.stderr.strip())
            command = ['/bin/launchctl', 'bootstrap', f'gui/{os.getuid()}',
                       str(root / 'config' / (data['Label'] + '.plist'))]
        else:
            command = ['/bin/launchctl', 'bootout', f'gui/{os.getuid()}/{data["Label"]}']
        result = subprocess.run(command, capture_output=True, text=True, timeout=100)
        outcomes.append({'component': component, 'label': data['Label'], 'exit_code': result.returncode})
        if result.returncode != 0:
            return {'status': 'blocked', 'reason': 'launchctl_' + action + '_incomplete',
                    'services': outcomes, 'remaining': [name for name, _ in ordered[len(outcomes):]]}
    return {'status': 'passed', 'reason': 'launchctl_' + action, 'services': outcomes,
            'runtime_ready': False, 'note': 'Service registration is not runtime or maintenance acceptance.'}


def uninstall_plan(config):
    root = Path(config['root'])
    return {'status': 'passed', 'automatic_deletion': False,
            'steps': ['Unload maintenance and runtime through services unload', 'Stop any detached runtime through runtime stop',
                      'Keep memory, migration sources, runtime-home and config until recovery reviewed',
                      'Owner may archive or remove this isolated root after review'],
            'root': str(root)}
