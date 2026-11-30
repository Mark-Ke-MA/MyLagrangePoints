#!/opt/homebrew/opt/python@3.14/bin/python3.14 -B
"""Executable CLI override pinned with this facilities release."""
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
from lagrange_runtime.gui_cli import main

if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as error:
        print('SYSTEM GUI CLI: '+type(error).__name__+': '+str(error), file=sys.stderr)
        raise SystemExit(1)
