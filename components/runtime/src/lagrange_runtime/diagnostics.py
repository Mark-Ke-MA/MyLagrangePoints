"""Supervisor-owned observations, read by ordinary status commands without RPC.

No request socket or caller-supplied operation is exposed. The worker polls only
fixed health/configuration queries and publishes a small, expiring projection.
"""
from pathlib import Path
import argparse
import json
import math
import signal
import threading
import time

from .common import atomic_json, load_config, read_json

INTERVAL=30
MAX_AGE=90


def report_path(root):
    root=Path(root)
    if not root.is_absolute() or root.resolve()!=root:
        raise ValueError('diagnostic root must be canonical')
    return root/'state/runtime-health.json'


def observe(config):
    from . import runtime
    started=time.time()
    result=dict(schema=1,sampled_at=started,status='blocked',code='health_probe_failed')
    try:
        report=runtime.status(config)
        # Keep the projection explicit: no full config, errors, logs or turn data.
        for key in ('status','code','main','version','supervisor_pid'):
            if key in report:result[key]=report[key]
        if report.get('status')=='passed':
            client=runtime.rpc(config)
            try:
                req=client.request('configRequirements/read',{},timeout=5).get('requirements') or {}
            finally:client.__exit__(None,None,None)
            result['requirements']={key:req.get(key) for key in (
                'allowedApprovalPolicies','allowedApprovalsReviewers',
                'allowedPermissionProfiles','defaultPermissions')}
            features=req.get('featureRequirements') or {}
            result['requirements']['featureRequirements']={
                key:features[key] for key in ('network_proxy','in_app_updates') if key in features}
        # The GUI instance now lives on HomeHost; no self-SSH channel is needed.
        result['permission_scope']='backend_startup'
        if config.get('runtime', {}).get('gui_owned') is True:
            from . import gui_host
            result['gui_host'] = gui_host.projection(config['root'])
            if result['status'] == 'passed' and not gui_host.ready(config['root'], report):
                result.update(status='blocked', code='gui_host_not_ready')
    except Exception as exc:
        result.update(status='blocked',code='health_probe_failed',error_type=type(exc).__name__)
    result['completed_at']=time.time()
    return result


def read_status(root, *, now=None):
    try:
        data=json.loads(report_path(root).read_text())
        if not isinstance(data,dict) or data.get('schema')!=1:raise ValueError('unknown schema')
        age=(time.time() if now is None else now)-float(data['sampled_at'])
        if not math.isfinite(age) or age<0 or age>MAX_AGE:
            return dict(status='blocked',code='diagnostics_stale',age_seconds=round(age,1))
        if data.get('status')=='passed':
            published=read_json(Path(root)/'state/runtime.json',{})
            if published.get('status')!='passed' or data.get('supervisor_pid')!=published.get('supervisor_pid'):
                return dict(status='blocked',code='diagnostics_runtime_changed')
            if 'gui_host' in data:
                from . import gui_host
                current = gui_host.projection(root)
                if (current != data['gui_host'] or current['phase'] not in ('running', 'paused')):
                    return dict(status='blocked', code='gui_host_changed')
        return {**data,'age_seconds':round(age,1)}
    except (OSError,ValueError,KeyError,TypeError):
        return dict(status='blocked',code='diagnostics_unavailable')


def serve(config):
    stop=threading.Event()
    signal.signal(signal.SIGTERM,lambda *_:stop.set())
    signal.signal(signal.SIGINT,lambda *_:stop.set())
    from . import log_retention
    next_logs=0.0
    log_result={}
    path=report_path(config['root'])
    try:
        while not stop.is_set():
            data=observe(config)
            if stop.is_set():break
            if time.monotonic() >= next_logs:
                log_result=log_retention.maintain(config['root'])
                next_logs=time.monotonic()+log_retention.INTERVAL
            if log_result:
                data['log_retention']=log_result
            atomic_json(path,data,durable=False)
            stop.wait(INTERVAL)
    finally:
        atomic_json(path,dict(schema=1,status='blocked',code='diagnostics_stopped',sampled_at=time.time()),durable=False)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--config',type=Path,required=True)
    args=parser.parse_args();serve(load_config(args.config))


if __name__=='__main__':main()
