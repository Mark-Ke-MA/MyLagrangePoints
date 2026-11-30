#!/usr/bin/env python3
"""Owner entry for commands that must not overlap Cleanup, Backup or MQElite."""
import argparse
import os
import subprocess

from cleanup.storage import load_config, lock


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True)
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ['--'] else args.command
    if not command:
        parser.error('supply the owner command after --')
    os.umask(0o077)
    config = load_config(args.config)
    try:
        with lock(config['shared_backup_lock']):
            return subprocess.call(command)
    except BlockingIOError:
        print('maintenance skipped: shared lock busy; command was not started')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
