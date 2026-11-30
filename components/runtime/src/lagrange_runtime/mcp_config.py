"""Merge the generated Recall table while preserving all other GUI settings."""
import copy
import os
from pathlib import Path
import re
import tempfile
import tomllib


def merge(original, snippet):
    old, desired = tomllib.loads(original), tomllib.loads(snippet)
    if set(desired) != {'mcp_servers'} or set(desired['mcp_servers']) != {'mqelite'}:
        raise ValueError('expected one generated Recall table')
    expected = copy.deepcopy(old)
    expected.setdefault('mcp_servers', {})['mqelite'] = desired['mcp_servers']['mqelite']
    if old == expected:
        return original
    # Only our canonical table syntax is edited. Semantic verification below
    # rejects unfamiliar inline/quoted representations instead of altering them.
    output, dropping = [], False
    for line in original.splitlines(keepends=True):
        if re.match(r'^\s*\[', line):
            dropping = bool(re.match(r'^\s*\[mcp_servers\.mqelite(?:\.[A-Za-z0-9_-]+)*\]\s*(?:#.*)?$', line.strip()))
        if not dropping:
            output.append(line)
    text = ''.join(output).rstrip() + '\n\n' + snippet
    if tomllib.loads(text) != expected:
        raise ValueError('Recall merge would alter unrelated settings')
    return text


def install(config):
    root = Path(config['root'])
    target = Path(config['codex_home']) / 'config.toml'
    if config['mode'] != 'synthetic' or not target.resolve().is_relative_to(root.resolve()) or target.is_symlink():
        raise ValueError('only synthetic GUI config may be changed')
    snippet = (root / 'config/mqelite-mcp.toml').read_text()
    original = target.read_text() if target.exists() else ''
    text = merge(original, snippet)
    if text != original:
        fd, name = tempfile.mkstemp(prefix='.recall-', dir=target.parent)
        try:
            with os.fdopen(fd, 'w') as stream:
                stream.write(text); stream.flush(); os.fsync(stream.fileno())
            os.replace(name, target)
        finally:
            if os.path.exists(name): os.unlink(name)
    return {'status': 'passed', 'changed': text != original}
