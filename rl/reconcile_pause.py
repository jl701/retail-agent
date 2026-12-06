"""One explicit reconciliation after the user requested stop then resume."""
import json
from datetime import datetime,timezone
from .common import RESULTS,dump,sha

def main():
    path=RESULTS/'training_resources.json'
    state=json.loads(path.read_text(encoding='utf-8'))
    if state['active'] is None:raise SystemExit('No interrupted run to reconcile')
    assert state['active']['name']=='formal_sft'
    progress=json.loads((RESULTS/'formal_sft/progress.json').read_text(encoding='utf-8'))
    assert progress['step']==106
    record={'name':'formal_sft','started':state['active']['started'],'status':'interrupted_by_user',
            'last_completed_step':106,'last_recorded_training_seconds':progress['elapsed_s'],
            'conservative_seconds':600.,'checkpoint_saved':False,
            'accounting_note':'Reserve ten minutes for the interrupted run, above the recorded 200.10 seconds. Idle pause is not training time. No completed formal adapter existed.'}
    dump(RESULTS/'pause_reconciliation.json',{'reconciled_utc':datetime.now(timezone.utc).isoformat(),
        'ledger_before':state,'progress':progress,'resolution':record,
        'evidence':'Managed execution chain exited on explicit stop; progress remained 106. On explicit resume GPU showed 0 MiB and 0% utilization.',
        'test_blinding':'Initial-model final-test output remains sealed; no final metrics used for restarting.'})
    state['runs'].append(record);state['active']=None
    state['used_seconds']=sum(r['conservative_seconds'] for r in state['runs'])
    state['remaining_seconds']=state['limit_seconds']-state['used_seconds'];dump(path,state)
    dump(RESULTS/'formal_registration_resume.json',{'reason':'User paused GPU work and subsequently requested resume.',
        'sft_run':'formal_sft_retry01','sft_initialization':'Fresh original base, original seed and hyperparameters; interrupted state was not saved.',
        'scientific_change':False,'engineering_change':'Save resumable checkpoints every 64 optimizer steps; STOP_GPU file stops at a safe boundary and blocks subsequent model loading.',
        'original_registration_sha256':sha(RESULTS/'formal_registration.json')})
    print('Reconciled interrupted training; conservative remaining seconds:',state['remaining_seconds'])

if __name__=='__main__':main()
