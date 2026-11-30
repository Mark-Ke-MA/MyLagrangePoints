"""Identify and launch one GUI instance using its explicit Electron data path."""
import os
from pathlib import Path
import shlex


def matches(command, apps, data_directory=None):
    try:
        args = shlex.split(command)
    except ValueError:
        return False
    if not args or args[0] not in {str(Path(app)/'Contents/MacOS/ChatGPT') for app in apps}:
        return False
    if any(arg.startswith('--type=') for arg in args):
        return False
    directories = []
    for i, arg in enumerate(args):
        if arg.startswith('--user-data-dir='):
            directories.append(arg.partition('=')[2])
        elif arg == '--user-data-dir':
            directories.append(args[i+1] if i+1 < len(args) else '')
    # Existing System uses an untagged main process; tagged instances belong
    # only to their explicit directory. Helpers never count as a running GUI.
    return directories == [str(data_directory)] if data_directory else not directories


def launch_spec(config, app, endpoint):
    root = Path(config['root'])
    data = Path(config['runtime']['gui_data_dir'])
    shell = root/'config/gui-shell'
    if data != root/'gui' or data.resolve() != data or shell.resolve() != shell:
        raise ValueError('GUI data and shell must use their dedicated instance paths')
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    shell.mkdir(mode=0o700, parents=True, exist_ok=True)
    values = {'CODEX_HOME': config['codex_home'], 'CODEX_ELECTRON_USER_DATA_PATH': str(data),
              'CODEX_APP_SERVER_WS_URL': endpoint, 'ZDOTDIR': str(shell)}
    removed = ('CODEX_APP_SERVER_FORCE_CLI', 'CODEX_CLI_PATH', 'CODEX_APP_SERVER_USE_LOCAL_DAEMON')
    if config.get('runtime', {}).get('gui_owned') is True:
        package = Path(__file__).resolve().parents[2]
        values.pop('CODEX_APP_SERVER_WS_URL')
        values.update(CODEX_CLI_PATH=str(package/'tools/gui_cli.py'),
                      CODEX_APP_SERVER_USE_LOCAL_DAEMON='1')
        removed = ('CODEX_APP_SERVER_FORCE_CLI', 'CODEX_APP_SERVER_WS_URL')
    text = '# Generated for this GUI instance; independent of owner login-shell settings.\n'
    text += ''.join('export '+key+'='+shlex.quote(value)+'\n' for key,value in values.items())
    text += 'unset '+' '.join(removed)+'\n'
    destination = shell/'.zshenv'
    if destination.is_symlink():
        raise ValueError('GUI shell configuration must be a regular instance file')
    if not destination.exists() or destination.read_text() != text:
        temporary = shell/'.zshenv.next'
        fd = os.open(temporary, os.O_WRONLY|os.O_CREAT|os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as stream:
            stream.write(text)
        os.replace(temporary, destination)
    env = os.environ.copy()
    for key in removed:
        env.pop(key, None)
    env.update(values)
    return [str(Path(app)/'Contents/MacOS/ChatGPT'), '--user-data-dir='+str(data)], env
