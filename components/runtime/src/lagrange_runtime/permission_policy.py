"""Compile and inspect the owner-local GUI file policy without reading target contents.

This module prepares policy artifacts only. Deployment belongs to an owner
transaction; it never changes a live Codex home or starts/stops services.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import tomllib
from .common import production_layout

SCHEMA = 1


def canonical(raw: str, *, must_exist=False) -> Path:
    if not isinstance(raw, str) or not raw or any(c in raw for c in '\n\r\0'):
        raise ValueError('path must be a single absolute path')
    p = Path(raw)
    if not p.is_absolute() or '..' in p.parts or str(p) != raw:
        raise ValueError('path must be absolute and normalized')
    # Reject links rather than resolving and silently authorizing a new target.
    if p.resolve() != p:
        raise ValueError('path contains a symlink')
    if must_exist and not p.exists():
        raise ValueError('grant target does not exist')
    return p


def overlaps(a: Path, b: Path) -> bool:
    return a.is_relative_to(b) or b.is_relative_to(a)


def layout(owner: Path) -> dict:
    selected = production_layout(owner)
    return dict(owner=owner, workspace=selected['workspace'],
                runtime=selected['root'], codex=selected['codex_home'],
                control=owner/'.codex-system/owner-policy',
                scratch=owner/'.cache/system-task-scratch')


def base_rules(owner: Path) -> list[dict]:
    p = layout(owner)
    def rule(path, access, reason):
        return dict(path=str(path), access=access, reason=reason)
    rules = [
        rule(p['workspace'], 'write', 'work material and editable maintenance source'),
        rule(p['scratch'], 'write', 'dedicated disposable task output'),
        rule(p['runtime'], 'read', 'understand own runtime; changes require owner maintenance'),
        rule(p['codex'], 'read', 'understand own instructions, tools and conversation state'),
        rule(p['codex']/'visualizations', 'write', 'generated conversation artifacts, not runtime configuration'),
        rule('/System/Library/OpenSSL', 'read', 'system OpenSSL configuration used by bundled Node'),
    ]
    for path in ['/opt/homebrew', '/usr/local', '/Library/Developer/CommandLineTools',
                 '/Library/Frameworks', '/Library/Java/JavaVirtualMachines']:
        rules.append(rule(path, 'read', 'installed developer tools'))
    # These payloads are not needed to understand the runtime. Inspection uses
    # content-free status/config summaries instead. Exclusions include copies.
    for path in [owner/'.ssh', owner/'.aws', owner/'.gnupg',
                 owner/'Library/Keychains', p['codex']/'auth.json',
                 p['codex']/'config.toml', p['codex']/'config.json',
                 p['codex']/'log', p['codex']/'logs', p['codex']/'shell_snapshots',
                 p['codex']/'logs_2.sqlite', p['codex']/'logs_2.sqlite-shm',
                 p['codex']/'logs_2.sqlite-wal',
                 p['runtime']/'gui', p['runtime']/'secrets', p['runtime']/'backup-spool',
                 p['runtime']/'recovery', p['runtime']/'migration',
                 p['runtime']/'config/memory-digest.key',
                 p['control']/'recovery', owner/'.codex-global-cleanup/install-recovery']:
        rules.append(rule(path, 'deny', 'private payload or unfiltered copy; inspect approved summary'))
    return rules


def tester_read_scope(owner: Path) -> tuple[Path, list[Path], list[Path]]:
    """Reviewed maintenance material; private payloads retain hard exclusions."""
    root = owner / '.codex-tester'
    denied = [root / relative for relative in (
        'gui', 'secrets', 'logs', 'backup-spool', 'recovery', 'migration',
        'owner-policy/recovery', 'config/memory-digest.key',
        'state/router', 'home',
    )]
    readable_home = [root / relative for relative in (
        'home/AGENTS.md', 'home/skills', 'home/plugins/cache',
    )]
    return root, denied, readable_home


def validate(spec: dict, owner: Path, *, check_exists=True) -> dict:
    canonical(str(owner), must_exist=check_exists)
    if set(spec) != {'schema', 'read', 'write'} or spec['schema'] != SCHEMA:
        raise ValueError('expected schema, read and write fields')
    p=layout(owner)
    seen=set(); grants=[]
    protected = [Path(x['path']) for x in base_rules(owner) if x['access']=='read'] + [owner/'Library/LaunchAgents',
                 Path('/Library/LaunchAgents'),Path('/Library/LaunchDaemons'),Path('/etc')]
    tester, tester_denied, tester_home_reads = tester_read_scope(owner)
    protected.append(tester)
    private = [Path(x['path']) for x in base_rules(owner) if x['access']=='deny'] + tester_denied
    for access in ('read','write'):
        values=spec[access]
        if not isinstance(values,list) or len(values)>64:
            raise ValueError('each access list must contain at most 64 paths')
        for value in values:
            path=canonical(value,must_exist=check_exists)
            if value in seen or any(value==r['path'] for r in base_rules(owner)):
                raise ValueError('duplicate, baseline or conflicting grant')
            seen.add(value)
            # This reviewed maintenance root contains an excluded recovery subtree.
            # Keep broad home grants and all write/private overlap rejected.
            allowed_parent = access == 'read' and path == owner/'.codex-global-cleanup'
            if any(overlaps(path,x)
                   and not (allowed_parent and x == path/'install-recovery')
                   and not (access == 'read' and path == tester and x in tester_denied)
                   for x in private):
                raise ValueError('grant overlaps a private boundary')
            if access=='write' and (not path.is_relative_to(owner) or any(overlaps(path,x) for x in protected)):
                raise ValueError('write overlaps runtime/control or is outside owner home')
            if any(overlaps(path,Path(g['path'])) for g in grants):
                raise ValueError('overlapping grants must be simplified before applying')
            grants.append(dict(path=value,access=access,reason='owner-approved additional material'))
    rules = base_rules(owner) + grants
    if any(g['path'] == str(tester) and g['access'] == 'read' for g in grants):
        rules += [dict(path=str(path), access='deny', reason='TESTER private payload excluded from maintenance read')
                  for path in tester_denied]
        rules += [dict(path=str(path), access='read', reason='TESTER instructions and installed tool code')
                  for path in tester_home_reads]
    return {'schema':SCHEMA,'owner':str(owner),'rules':rules}


def inspect(policy: dict, raw: str) -> dict:
    """Decision from metadata/rules only; never open the queried file."""
    try:path=canonical(raw)
    except (ValueError,OSError,RuntimeError) as exc:
        return dict(path=raw,access='unknown',action='review path before access',reason=str(exc))
    matches=[r for r in policy['rules'] if path.is_relative_to(Path(r['path']))]
    if not matches:
        return dict(path=raw,access='deny',action='request classification before access',reason='unclassified material')
    chosen=max(matches,key=lambda r:len(Path(r['path']).parts))
    return dict(path=raw,access=chosen['access'],action={'read':'read only; writes need approved maintenance',
                 'write':'ordinary task edits allowed; task authorization still applies',
                 'deny':'do not read payload'}[chosen['access']],reason=chosen['reason'])


def render(policy: dict) -> str:
    """Entire permissions table for a backend startup override, not user prefs."""
    quote=json.dumps
    p=layout(Path(policy['owner']))
    # Fixed paths avoid access from arbitrary runtime roots. Do not deny :tmpdir:
    # production points TMPDIR at our scratch, and a same-path deny beats write.
    # Shared temporary paths remain outside the default allowlist, but are not
    # credential-like permanent denials: a scoped owner approval can grant them.
    out=['[persona-standard.filesystem]', '":root" = "deny"', '":minimal" = "read"']
    for rule in policy['rules']:
        out.append(f'{quote(rule["path"])} = {quote(rule["access"])}')
    out += ['[persona-standard.network]', 'enabled = false',
            'allow_local_binding = false',
            '[persona-networked]', 'extends = "persona-standard"',
            '[persona-networked.network]', 'enabled = true', 'allow_local_binding = false',
            '[persona-networked.network.domains]', '"*" = "allow"']
    return '\n'.join(out)+'\n'


def toml_inline(value):
    if isinstance(value,dict):return '{'+','.join(json.dumps(k)+'='+toml_inline(v) for k,v in value.items())+'}'
    if isinstance(value,list):return '['+','.join(toml_inline(x) for x in value)+']'
    if isinstance(value,bool):return 'true' if value else 'false'
    if isinstance(value,str):return json.dumps(value)
    raise ValueError('unsupported policy value')


def overrides(policy: dict, default_permissions='persona-standard') -> list[str]:
    if default_permissions not in ('persona-standard', 'persona-networked'):
        raise ValueError('unknown default permission profile')
    table=tomllib.loads(render(policy))
    scratch=str(layout(Path(policy['owner']))['scratch'])
    return ['-c','permissions='+toml_inline(table),'-c','default_permissions='+json.dumps(default_permissions),
            '-c','features.network_proxy=true','-c','approval_policy="on-request"',
            '-c','approvals_reviewer="user"',
            '-c','shell_environment_policy.set.TMPDIR='+json.dumps(scratch),
            '-c','shell_environment_policy.set.TMPPREFIX='+json.dumps(scratch+'/zsh')]


def load(path: Path, owner: Path) -> dict:
    return validate(tomllib.loads(path.read_text()),owner)


def main():
    parser=argparse.ArgumentParser(description='Inspect or prepare a policy; no production changes')
    parser.add_argument('--owner',type=Path,default=Path.home())
    parser.add_argument('--grants',type=Path,required=True)
    sub=parser.add_subparsers(dest='action',required=True)
    sub.add_parser('check')
    p=sub.add_parser('inspect');p.add_argument('path')
    p=sub.add_parser('prepare');p.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    policy=load(args.grants,args.owner)
    if args.action=='inspect': result=inspect(policy,args.path)
    elif args.action=='check': result=dict(status='passed',rules=policy['rules'])
    else:
        output=canonical(str(args.output))
        if output.exists():raise ValueError('candidate output must be new')
        output.mkdir(mode=0o700,parents=True)
        text=render(policy)
        (output/'permissions.toml').write_text(text)
        (output/'policy.json').write_text(json.dumps(policy,indent=2)+'\n')
        (output/'backend-overrides.json').write_text(json.dumps(overrides(policy),indent=2)+'\n')
        result=dict(status='prepared',digest=hashlib.sha256(text.encode()).hexdigest(),output=str(output),activated=False)
    print(json.dumps(result,ensure_ascii=False,indent=2))



MANAGED_KEYS = {'permissions', 'default_permissions', 'sandbox_mode', 'sandbox_workspace_write'}


def require_clean_preferences(text: str) -> None:
    """Do not rely on -c tables replacing lower configuration layers: they merge."""
    data=tomllib.loads(text)
    if MANAGED_KEYS.intersection(data):
        raise ValueError('user/project permission fields must be removed by reviewed migration')
    for value in data.get('profiles',{}).values():
        if isinstance(value,dict) and MANAGED_KEYS.intersection(value):
            raise ValueError('legacy profile contains permission fields')


def preference_migration(text: str) -> str:
    """Preserve user settings and comments; reject unfamiliar TOML spellings.

    Only removes complete top-level managed sections/simple assignments. Parsing
    both sides proves all unrelated settings retain exactly the same values.
    This is an inert transformation: caller reviews and atomically deploys.
    """
    result=drop_fields(text,MANAGED_KEYS)
    require_clean_preferences(result)
    return result


def drop_fields(text: str, fields: set[str]) -> str:
    """Remove complete root fields/tables, preserving all other parsed values."""
    import re
    before=tomllib.loads(text)
    out=[];skip=False;at_root=True
    for line in text.splitlines(keepends=True):
        stripped=line.strip()
        if stripped.startswith('['):
            try: header=tomllib.loads(line)
            except tomllib.TOMLDecodeError as exc:
                raise ValueError('ambiguous TOML table; explicit migration needed') from exc
            if len(header)!=1:raise ValueError('ambiguous TOML table')
            name=next(iter(header))
            at_root=False;skip=name in fields
        if skip:continue
        if at_root and re.match(r'''\s*["']?(?:'''+ '|'.join(sorted(fields))+r''')["']?\s*=''',line):continue
        out.append(line)
    result=''.join(out)
    expected={k:v for k,v in before.items() if k not in fields}
    if tomllib.loads(result)!=expected:raise ValueError('migration would change unrelated settings')
    return result

def installed_overrides(owner: Path, default_permissions='persona-standard') -> list[str]:
    """Load the reviewed instance policy; never read or write system requirements."""
    import stat
    p=layout(owner)
    target=p['control']/'grants.toml'
    canonical(str(target),must_exist=True)
    info=target.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)!=0o600:
        raise ValueError('installed grants must be owner-owned regular file mode 0600')
    require_clean_preferences((p['codex']/'config.toml').read_text())
    # The fixed runtime starts in its workspace. Reject conflicting project
    # definitions there as well; recursive project configurations need separate
    # entry acceptance if the runtime cwd is changed in a future release.
    project=p['workspace']/'.codex/config.toml'
    if project.exists():require_clean_preferences(project.read_text())
    spec=tomllib.loads(target.read_text())
    compiled=validate(spec,owner,check_exists=False)
    # The reviewed policy belongs to this backend, never the machine-wide file.
    return overrides(compiled, default_permissions)



if __name__=='__main__':main()
