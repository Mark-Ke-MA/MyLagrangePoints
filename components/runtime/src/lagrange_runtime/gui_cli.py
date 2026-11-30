"""Official GUI CLI override, preserving helper calls and the original main guard."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys

from . import gui_host, runtime
from .common import read_json, production_layout
from .gui_transport import command as bridge_command


def startup_policy_arguments(args):
    return '--print-startup-config' in args


def serve_arguments(args):
    if startup_policy_arguments(args) or any(a in ('--help', '-h', '--version', '-V') for a in args):
        return False
    index = 0
    while index < len(args) and args[index] in ('-c', '--config', '--enable', '--disable'):
        index += 2
    return (index < len(args) and args[index] == 'app-server'
            and (index+1 == len(args) or args[index+1].startswith('-')))


def passthrough_cli(args, config):
    app = runtime.gui_app(config) if startup_policy_arguments(args) else Path(config['runtime']['app'])
    return str(app/runtime.CLI_REL)


def child_of(pid, ancestor):
    while pid > 1:
        if pid == ancestor:
            return True
        text = subprocess.check_output(['/bin/ps', '-o', 'ppid=', '-p', str(pid)], text=True).strip()
        if not text:
            return False
        pid = int(text)
    return False


def serve(config):
    root = Path(config['root'])
    state = read_json(root/'state/gui-host.json', {})
    main = runtime.binding(config)
    if os.environ.get('CODEX_HOME') != config['codex_home'] or state.get('main') != main:
        raise RuntimeError('GUI-owned home or main identity differs')
    report = runtime.status(config)
    if report.get('status') == 'passed':
        owned = read_json(root/'state/gui-child.json', {})
        if (owned.get('supervisor_pid') != report.get('supervisor_pid')
                or owned.get('main') != main or owned.get('gui_pid') != state.get('gui_pid')):
            raise RuntimeError('Helper connection does not belong to the active GUI runtime')
        args = bridge_command(runtime.PACKAGE, root/'run/gui.sock')
        os.execv(args[0], args)
        raise AssertionError('execv returned')
    host = state.get('host_pid')
    if (state.get('phase') != 'launching' or not gui_host.alive(host)
            or os.environ.get('SYSTEM_GUI_HOST_PID') != str(host) or not child_of(os.getpid(), host)):
        raise RuntimeError('Only the launching GUI host may create a runtime')
    # Replace the GUI-launched adapter with the official backend. Custom services
    # run as its sidecar; no Python process remains above the browser connector.
    parent = os.getppid()
    with (root/'state/gui-cli.lock').open('a+') as adapter_lock, \
         (root/'state/runtime.lock').open('a+') as runtime_lock:
        for handle in (adapter_lock, runtime_lock):
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        runtime.prepare(config)
        runtime.check_backend_available(runtime.paths(config)['backend'])
        args, env, _ = runtime.backend_launch(config)
        sidecar_env = dict(env, PYTHONPATH=str(runtime.PACKAGE/'src'),
                          PYTHONDONTWRITEBYTECODE='1')
        sidecar_args = [sys.executable, '-B', '-m', 'lagrange_runtime.gui_sidecar',
                       '--config', str(root/'config/deployment.json'),
                       '--backend-pid', str(os.getpid()), '--gui-pid', str(parent),
                       '--runtime-lock-fd', str(runtime_lock.fileno()),
                       '--adapter-lock-fd', str(adapter_lock.fileno())]
        with (root/'logs/gui-supervisor.log').open('ab') as log:
            sidecar = subprocess.Popen(sidecar_args, env=sidecar_env,
                cwd=config['workspace'], stderr=log, start_new_session=True,
                pass_fds=(runtime_lock.fileno(), adapter_lock.fileno()))
        try:
            # Sidecar retains the GUI transport. Backend itself serves the existing
            # Unix endpoint; the GUI still goes through our main protection proxy.
            with open(os.devnull, 'rb') as incoming, (root/'logs/backend.log').open('ab') as log:
                os.dup2(incoming.fileno(), 0)
                os.dup2(log.fileno(), 1)
                os.dup2(log.fileno(), 2)
            os.execve(args[0], args, env)
        except BaseException:
            gui_host.wait_process(sidecar, 60)
            raise


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    # Official Node helper calls do not retain our private launch variables.
    path = production_layout(Path.home())['root']/'config/deployment.json'
    config = json.loads(path.read_text())
    if config.get('persona') != 'system' or not gui_host.enabled(config):
        raise ValueError('This CLI override belongs to the SYSTEM GUI-owned runtime')
    if not serve_arguments(args):
        cli = passthrough_cli(args, config)
        os.execv(cli, [cli, *args])
    return serve(config)
