"""Conservative local training wall-time ledger, including pilots and failures."""
import json
import time
from contextlib import contextmanager
from .common import RESULTS,dump

LIMIT=21600

@contextmanager
def training_budget(name):
    path=RESULTS/'training_resources.json'
    state=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'limit_seconds':LIMIT,'runs':[],'active':None}
    if state['active']:raise RuntimeError('An earlier training run is still active or needs explicit crash reconciliation')
    used=sum(r['conservative_seconds'] for r in state['runs'])
    remaining=LIMIT-used
    if remaining<180:raise RuntimeError('Six-hour cumulative training budget exhausted')
    start=time.time();state['active']={'name':name,'started':start};dump(path,state)
    record={'name':name,'started':start,'status':'failed'}
    try:
        yield {'deadline':time.monotonic()+remaining-120,'remaining_seconds':remaining,'record':record}
        if record['status']=='failed':record['status']='completed'
    finally:
        record.update(ended=time.time(),conservative_seconds=time.time()-start)
        state['runs'].append(record);state['active']=None
        state['used_seconds']=sum(r['conservative_seconds'] for r in state['runs'])
        state['remaining_seconds']=LIMIT-state['used_seconds'];dump(path,state)
