"""Preregister and summarize one timing/stability recheck, not a new test set."""
import argparse,json
from datetime import datetime,timezone
from .common import RESULTS,DATA,dump,sha,read_jsonl,commit
from .evaluate import summarize

def register():
    path=RESULTS/'baseline_recheck_registration.json'
    if path.exists():raise SystemExit('Refusing to rewrite recheck registration')
    assert (RESULTS/'selection_lock.json').exists()
    dump(path,{'registered_utc':datetime.now(timezone.utc).isoformat(),'code_commit':commit(),
        'final_test_scores_inspected':False,'selection_lock_sha256':sha(RESULTS/'selection_lock.json'),
        'task_file_sha256':sha(DATA/'test.jsonl'),'recheck_name':'formal_base_test_recheck',
        'reason':'Original pretraining A was collected around another GPU project. Recheck exactly the same untuned weights and 96 inputs after the other registered jobs exit, to qualify timing and prediction stability.',
        'scope':'One additional greedy inference repeat, no training or checkpoint changes. Preserve primary pretraining A scores regardless of recheck outcome; do not count 96 additional independent tasks.',
        'code_difference':'Only the explicit STOP_GPU guard was added to model.load since A; rendering, generation, prompt and verifier sources are unchanged.',
        'generation':{'do_sample':False,'max_new_tokens':512,'batch_size':1,'enable_thinking':False}})
    print('Registered one baseline stability/timing recheck; primary scores remain unchanged')

def report():
    registration=json.loads((RESULTS/'baseline_recheck_registration.json').read_text(encoding='utf-8'))
    first=read_jsonl(RESULTS/'formal_base_test/predictions.jsonl')
    again=read_jsonl(RESULTS/'formal_base_test_recheck/predictions.jsonl')
    assert [r['case_id'] for r in first]==[r['case_id'] for r in again]
    assert len(first)==96
    assert [r['input_tokens'] for r in first]==[r['input_tokens'] for r in again]
    first_reg=json.loads((RESULTS/'formal_base_test/registration.json').read_text(encoding='utf-8'))
    second_reg=json.loads((RESULTS/'formal_base_test_recheck/registration.json').read_text(encoding='utf-8'))
    assert first_reg['data_sha256']==second_reg['data_sha256']==registration['task_file_sha256']
    assert first_reg['generation']==second_reg['generation']==registration['generation']
    assert first_reg['parser_reward_source_sha256']==second_reg['parser_reward_source_sha256']
    dump(RESULTS/'baseline_recheck_summary.json',{'primary_pretraining_A':summarize(first),'supplementary_recheck':summarize(again),
        'identical_text_predictions':sum(a['text']==b['text'] for a,b in zip(first,again)),
        'strict_plan_outcomes_identical':sum(a['strict_plan']==b['strict_plan'] for a,b in zip(first,again)),
        'business_outcomes_identical':sum(a['business_success']==b['business_success'] for a,b in zip(first,again)),
        'tasks':len(first),'primary_scores_changed':False,
        'scope':'Inference repeat on the same 96 tasks, not independent training or additional independent evaluation tasks.',
        'registration_sha256':sha(RESULTS/'baseline_recheck_registration.json')})
    print('Baseline recheck summarized; original primary results preserved')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--register',action='store_true');args=p.parse_args()
    register() if args.register else report()
