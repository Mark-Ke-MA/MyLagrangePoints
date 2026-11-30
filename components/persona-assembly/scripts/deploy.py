#!/usr/bin/env python3
"""Assemble PERSONA.md + COMMON.md and publish selected AGENTS.md files."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
import difflib
import fcntl
import json
import os
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / 'sources'
TARGETS = {
    'SYSTEM': Path('/Users/owner/.codex-system/home/AGENTS.md'),
    'PATHWAY': Path('/Users/owner/.codex-pathway/home/AGENTS.md'),
    'RESEARCH': Path('/Users/owner/.codex-research/home/AGENTS.md'),
    'CODING': Path('/Users/owner/.codex-coding/home/AGENTS.md'),
    'LIFE': Path('/Users/owner/.codex-life/home/AGENTS.md'),
    'TESTER': Path('/Users/owner/.codex-tester/home/AGENTS.md'),
}

def read_text(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'Expected regular file: {path}')
    text = path.read_text(encoding='utf-8')
    if not text.strip() or '\0' in text:
        raise ValueError(f'Empty or invalid document: {path}')
    return text


def assemble(persona: str, sources: Path = SOURCES) -> bytes:
    return (read_text(sources / f'{persona}.md').rstrip() + '\n\n'
            + read_text(sources / 'COMMON.md').rstrip() + '\n').encode('utf-8')


def current(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'Expected existing regular deployment: {path}')
    return path.read_bytes()


def atomic_write(path: Path, data: bytes) -> None:
    if path.is_symlink():
        raise ValueError(f'Refusing symlink: {path}')
    fd, temporary = tempfile.mkstemp(prefix=f'.{path.name}.', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


@contextmanager
def locked():
    # All invocations use the same inode; do not unlink the lock file.
    with (ROOT / '.deploy.lock').open('a') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def apply(plan: dict[str, tuple[Path, bytes, bytes]]) -> list[dict]:
    results = []
    # Preflight all targets before changing any. Per-file replacement is atomic;
    # an entire multi-persona publish is deliberately reported per target.
    for persona, (path, old, new) in plan.items():
        if current(path) != old:
            raise ValueError(f'Target changed since preview: {persona}')
        previous = path.with_name('AGENTS.md.previous')
        if previous.is_symlink():
            raise ValueError(f'Refusing symlink: {previous}')
    for persona, (path, old, new) in plan.items():
        if old == new:
            results.append({'persona': persona, 'status': 'unchanged'})
            continue
        if current(path) != old:
            raise ValueError(f'Target changed before write: {persona}')
        atomic_write(path.with_name('AGENTS.md.previous'), old)
        atomic_write(path, new)
        if current(path) != new:
            raise ValueError(f'Post-write mismatch: {persona}')
        row = {'persona': persona, 'status': 'deployed', 'target': str(path)}
        results.append(row)
        print(json.dumps(row), flush=True)
    return results


def restore(personas: list[str]) -> None:
    plan = {}
    for persona in personas:
        target = TARGETS[persona]
        previous = current(target.with_name('AGENTS.md.previous'))
        if not previous.strip():
            raise ValueError(f'Empty previous deployment: {persona}')
        previous.decode('utf-8')
        plan[persona] = target, current(target), previous
    apply(plan)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['preview', 'check', 'deploy', 'restore'])
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument('--persona', choices=list(TARGETS))
    selection.add_argument('--all', action='store_true')
    parser.add_argument('--output', type=Path, help='Preview only: save assembled files in this directory')
    args = parser.parse_args()
    personas = list(TARGETS) if args.all else [args.persona]
    if args.output and args.action != 'preview':
        parser.error('--output is only valid with preview')
    if args.action == 'restore':
        with locked():
            restore(personas)
        return 0
    # Capture the common source once for a consistent multi-persona assembly.
    common = read_text(SOURCES / 'COMMON.md').rstrip()
    rendered = {p: (read_text(SOURCES / f'{p}.md').rstrip() + '\n\n' + common + '\n').encode()
                for p in personas}
    if args.action == 'preview' and args.output:
        args.output.mkdir(parents=True, exist_ok=True)
        for p, data in rendered.items():
            destination = args.output / f'{p}.AGENTS.md'
            if destination.exists() or destination.is_symlink():
                raise ValueError(f'Preview output already exists: {destination}')
            destination.write_bytes(data)
        print(f'Assembled {len(rendered)} documents into {args.output}')
        return 0
    if args.action == 'deploy':
        with locked():
            plan = {p: (TARGETS[p], current(TARGETS[p]), data) for p, data in rendered.items()}
            results = apply(plan)
        print(json.dumps({'status': 'complete', 'results': results}))
        return 0
    mismatch = False
    for p, new in rendered.items():
        target = TARGETS[p]
        old = current(target)
        if args.action == 'preview':
            print(''.join(difflib.unified_diff(old.decode().splitlines(True), new.decode().splitlines(True),
                                             fromfile=str(target), tofile=f'{p}.md + COMMON.md')), end='')
        else:
            same = old == new
            mismatch |= not same
            print(json.dumps({'persona': p, 'matches': same, 'target': str(target)}))
    return int(mismatch)


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, UnicodeError) as exc:
        raise SystemExit(f'Stopped: {exc}. Preserve output; inspect completed persona lines before retrying.')
