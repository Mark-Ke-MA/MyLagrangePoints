"""Small local primitives; deliberately no service or credential discovery."""
from contextlib import contextmanager
import fcntl
import hashlib
import stat
import json
import os
from pathlib import Path
import tempfile


def production_layout(owner):
    """The owner's agreed HomeHost GUI layout; shared by runtime and policy."""
    owner = Path(owner)
    return {'root': owner / '.codex-system', 'codex_home': owner / '.codex-system/home',
            'workspace': owner / 'Desktop/CodexSpace/Private_System'}


def atomic_json(path, value, *, durable=True):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(prefix='.' + path.name, dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
            stream.flush()
            if durable:
                os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def read_json(path, default=None):
    path = Path(path)
    return json.loads(path.read_text()) if path.exists() else default


@contextmanager
def lock(path, blocking=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        yield
    finally:
        os.close(fd)


def backend_endpoint(path, allow_missing=True):
    """Validate the advertised Codex endpoint, allowing only its upstream protected link.

    Mirrors Router codexapp/socket_endpoint.go: physical target is canonical /tmp,
    codex-daemon-<effective UID>, SHA256 of the clean advertised absolute path.
    Never follows a second link at the physical endpoint, and never removes it.
    """
    path = Path(path)
    if not path.is_absolute() or '..' in path.parts or path.parent.resolve() != path.parent:
        raise ValueError('backend advertised path must have canonical non-symlink ancestors')
    uid = os.geteuid()
    def private_directory(directory, missing=False):
        if directory.resolve() != directory:
            raise ValueError('backend directory has symlink ancestors')
        try: info = directory.lstat()
        except FileNotFoundError:
            if missing: return
            raise FileNotFoundError('backend protected directory missing') from None
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError('backend directory must be owner-owned mode 0700')
    private_directory(path.parent, missing=allow_missing)
    try: info = path.lstat()
    except FileNotFoundError:
        if allow_missing: return path
        raise FileNotFoundError('backend endpoint missing') from None
    endpoint = path
    linked = stat.S_ISLNK(info.st_mode)
    if linked:
        directory = Path('/tmp').resolve() / ('codex-daemon-' + str(uid))
        expected = directory / hashlib.sha256(os.fsencode(path)).hexdigest()
        if os.readlink(path) != str(expected):
            raise ValueError('backend protected link target rejected')
        private_directory(directory, missing=allow_missing)
        endpoint = expected
        try: info = endpoint.lstat()
        except FileNotFoundError:
            if allow_missing: return endpoint
            raise FileNotFoundError('backend protected socket missing') from None
    if not stat.S_ISSOCK(info.st_mode):
        raise ValueError('backend endpoint is not a Unix socket')
    if linked and (info.st_uid != uid or stat.S_IMODE(info.st_mode) != 0o600):
        raise ValueError('backend protected socket must be owner-owned mode 0600')
    if len(os.fsencode(endpoint)) >= 104:
        raise ValueError('physical backend endpoint exceeds macOS Unix socket limit')
    return endpoint


def validate_config(config, *, check_backend=True):
    if config.get('schema') != 1 or config.get('mode') not in ('synthetic', 'production'):
        raise ValueError('unsupported deployment schema/mode')
    paths = {}
    for key in ('root', 'codex_home', 'workspace', 'memory_root', 'backend_socket', 'history_socket'):
        raw = config.get(key)
        if not isinstance(raw, str) or not Path(raw).is_absolute():
            raise ValueError('absolute path required: ' + key)
        path = Path(raw)
        if '..' in path.parts or (key != 'backend_socket' and path.resolve() != path):
            raise ValueError('canonical non-symlink path required: ' + key)
        paths[key] = path
    root = paths['root']
    if root in (Path('/'), Path.home()) or len(root.parts) < 3:
        raise ValueError('dedicated facilities root required')
    for key in ('memory_root', 'history_socket'):
        if not paths[key].is_relative_to(root):
            raise ValueError(key + ' must belong to facilities root')
    expected = paths['codex_home'] / 'app-server-control/app-server-control.sock'
    if paths['backend_socket'] != expected:
        raise ValueError('backend socket must belong to selected runtime home')
    if config['mode'] == 'synthetic':
        for key in ('codex_home', 'workspace'):
            if not paths[key].is_relative_to(root):
                raise ValueError('synthetic paths must be isolated below root')
        if config.get('persona') != 'gui-test':
            raise ValueError('synthetic deployment uses gui-test identity')
    # Validate ownership and layout before looking at any physical endpoint.
    if check_backend:backend_endpoint(paths['backend_socket'],allow_missing=True)
    return config


def load_config(path, *, check_backend=True):
    return validate_config(read_json(path),check_backend=check_backend)
