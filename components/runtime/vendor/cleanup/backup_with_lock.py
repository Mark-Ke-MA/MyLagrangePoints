#!/usr/bin/env python3
"""Owner backup entry using the shared Cleanup/MQElite maintenance lock."""
import argparse
import os
from pathlib import Path
import subprocess
from cleanup.storage import load_config, lock

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--config', required=True)
args = parser.parse_args()
os.umask(0o077)
config = load_config(args.config)
backup = Path(__file__).resolve().parent.parent / 'CodexGlobalBackup/backup.sh'
try:
    with lock(config['shared_backup_lock']):
        raise SystemExit(subprocess.call(['/bin/zsh', str(backup)]))
except BlockingIOError:
    print('backup skipped: maintenance lock busy')
    raise SystemExit(1)
