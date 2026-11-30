#!/usr/bin/env python3
"""Install the independently pinned rescue entry; never stop production."""
import os
from pathlib import Path
import shutil
import sys

sys.dont_write_bytecode=True
PACKAGE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(PACKAGE/'src'))
from lagrange_runtime.install import verify_package
from lagrange_runtime.common import lock


def main():
    if sys.argv[1:]!=['--install']:raise SystemExit('Explicit --install required; run only after candidate acceptance.')
    root=Path.home()/'.codex-rescue/system'
    if Path.home()!=Path('/Users/owner') or root.resolve()!=root:raise ValueError('unexpected_owner_or_root')
    version=verify_package(PACKAGE)
    root.mkdir(parents=True,mode=0o700,exist_ok=True)
    with lock(root/'operation.lock'):
        releases=root/'releases';releases.mkdir(mode=0o700,exist_ok=True)
        dest=releases/version
        if dest.exists():
            if verify_package(dest)!=version:raise ValueError('existing_rescue_release_changed')
        else:
            stage=releases/('.'+version+'.partial')
            shutil.copytree(PACKAGE,stage);verify_package(stage);os.replace(stage,dest)
        bindir=root/'bin';bindir.mkdir(mode=0o700,exist_ok=True)
        launcher=bindir/'system-rescue'
        raw='#!'+sys.executable+'\nimport os,sys\nos.execv('+repr(sys.executable)+',['+repr(sys.executable)+',"-B",'+repr(str(dest/'tools/rescue.py'))+',*sys.argv[1:]])\n'
        tmp=bindir/'.launcher.next';tmp.write_text(raw);tmp.chmod(0o700);os.replace(tmp,launcher)
    print('Independent rescue entry installed: '+str(launcher))
    print('No production config, service, or backup schedule changed.')


if __name__=='__main__':main()
