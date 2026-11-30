import fcntl
import json
import os
import re
from pathlib import Path
from contextlib import contextmanager


def write_json(path, data):
    path = Path(path)
    temp = path.with_suffix(path.suffix + '.tmp')
    with temp.open('w') as stream:
        json.dump(data, stream, indent=2, sort_keys=True)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    temp.replace(path)


@contextmanager
def lock(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open('a') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def load_config(path):
    config = json.loads(Path(path).read_text())
    if config.get('version') != 1 or config.get('retention_days') != 3:
        raise ValueError('unsupported config version or retention policy')
    if config.get('timezone') != 'Europe/London':
        raise ValueError('unsupported schedule timezone')
    for key in ('state_dir', 'shared_backup_lock', 'mqelite_source'):
        if not Path(config[key]).is_absolute():
            raise ValueError('config paths must be absolute')
    names, homes = set(), set()
    for p in config['personas']:
        if not re.fullmatch(r'[a-z][a-z0-9_-]*', p['name']):
            raise ValueError('invalid persona name')
        if p['name'] in names or p['home'] in homes:
            raise ValueError('duplicated persona/home')
        names.add(p['name']); homes.add(p['home'])
        for key in ('home', 'codex_socket', 'history_socket'):
            if not Path(p[key]).is_absolute():
                raise ValueError('persona paths must be absolute')
        expected = Path(p['home']) / 'app-server-control/app-server-control.sock'
        if Path(p['codex_socket']) != expected:
            raise ValueError('socket must belong to the configured home')
        state = Path(config['state_dir']).resolve()
        home = Path(p['home']).resolve()
        if state.is_relative_to(home) or home.is_relative_to(state):
            raise ValueError('cleanup state must be separate from persona runtime')
        memory = p.get('mqelite')
        if memory:
            from datetime import time
            from zoneinfo import ZoneInfo
            if not Path(memory['data_root']).is_absolute() or not 1 <= memory['closed_days'] <= 30:
                raise ValueError('invalid MQElite evidence configuration')
            ZoneInfo(memory['timezone'])
            time.fromisoformat(memory['day_boundary'])
    return config
