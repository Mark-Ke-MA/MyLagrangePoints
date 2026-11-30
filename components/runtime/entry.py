#!/usr/bin/env python3
import sys
from pathlib import Path

if sys.version_info < (3, 11):
    raise SystemExit('Python 3.11+ required; use /opt/homebrew/bin/python3 entry.py')
sys.dont_write_bytecode = True
root = Path(__file__).resolve().parent
for part in ('src', 'vendor/mqelite/src', 'vendor/cleanup'):
    sys.path.insert(0, str(root / part))
from lagrange_runtime.cli import main
raise SystemExit(main())
