"""Fixed greedy comparison; sealed baseline prevents final-test-driven tuning."""
import argparse
import json
import statistics
import time
from collections import Counter
from .common import DATA,RESULTS,read_jsonl,dump,new_output,sha,commit,json_text
from .model import load,generate
from .verifier import evaluate

BOOL_METRICS=('schema_valid','dag_valid','intent_correct','extraction_correct','parameters_correct',
              'dag_condition_correct','missing_correct','routing_correct','strict_plan','business_success')

def summarize(rows):
    n=len(rows)
    result={'tasks':n}
    for key in BOOL_METRICS:
        correct=sum(bool(r[key]) for r in rows)
        result[key]={'numerator':correct,'denominator':n,'rate':correct/n if n else None}
    eligible=[r for r in rows if r['correct_clarification_refusal'] is not None]
    result['correct_clarification_refusal']={'numerator':sum(bool(r['correct_clarification_refusal']) for r in eligible),
                                            'denominator':len(eligible)}
    for key in ('goal_matches','goals_expected','goals_predicted','incorrect_actions','unsafe_plan_actions','unauthorized_writes','input_tokens','output_tokens'):
        result[key]=sum(r[key] for r in rows)
    result['mean_output_tokens']=result['output_tokens']/n if n else None
    result['mean_generation_latency_s']=statistics.mean(r['latency_s'] for r in rows) if n else None
    result['failure_counts']=dict(Counter(r['failure'] for r in rows if r['failure']))
    return result

def main(args):
    import torch
    from transformers import set_seed
    set_seed(20261206)
    out=new_output(args.name)
    path=DATA/(args.split+'.jsonl')
    manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf-8'))
    assert sha(path)==manifest['files'][path.name]
    if args.split=='test':
        if not (RESULTS/'formal_registration.json').exists():raise RuntimeError('Register experiment before final-test inference')
        if args.adapter and not (RESULTS/'selection_lock.json').exists():raise RuntimeError('Lock checkpoints before final-test comparison')
        if not args.adapter and not args.sealed:raise RuntimeError('Initial-model final-test baseline must remain sealed')
    cases=read_jsonl(path)
    if args.limit:
        # Distributed across all categories, never a prefix of easy examples.
        indices=[round(i*(len(cases)-1)/max(1,args.limit-1)) for i in range(args.limit)]
        cases=[cases[i] for i in sorted(set(indices))]
    model,tok=load(args.adapter)
    model.eval()
    dump(out/'registration.json',{'code_commit':commit(),'data_sha256':sha(path),'split':args.split,
        'case_ids':[c['id'] for c in cases],'adapter':args.adapter,'sealed':args.sealed,
        'generation':{'do_sample':False,'max_new_tokens':512,'batch_size':args.batch,'enable_thinking':False},
        'parser_reward_source_sha256':sha(__import__('pathlib').Path(__file__).with_name('verifier.py'))})
    torch.cuda.reset_peak_memory_stats();started=time.perf_counter();rows=[]
    for offset in range(0,len(cases),args.batch):
        batch=cases[offset:offset+args.batch]
        outputs=generate(model,tok,batch,max_new_tokens=512)
        for c,pred in zip(batch,outputs):
            grade=evaluate(pred['text'],c)
            row={'case_id':c['id'],'category':c['category'],**pred,**grade}
            rows.append(row)
            with (out/'predictions.jsonl').open('a',encoding='utf-8') as f:f.write(json_text(row)+'\n')
        print(args.name,len(rows),'/',len(cases),flush=True)
    summary={'overall':summarize(rows),'categories':{cat:summarize([r for r in rows if r['category']==cat]) for cat in sorted({r['category'] for r in rows})},
             'wall_elapsed_s':time.perf_counter()-started,'peak_allocated_bytes':torch.cuda.max_memory_allocated(),
             'peak_reserved_bytes':torch.cuda.max_memory_reserved(),
             'latency_note':'Generation wall time divided by batch size; batch wall time also retained. This is local planner inference, not HTTP service latency.'}
    dump(out/'summary.json',summary)
    if not args.sealed:print(json.dumps(summary['overall'],indent=2),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--name',required=True);p.add_argument('--adapter')
    p.add_argument('--split',choices=['dev','test'],default='dev');p.add_argument('--limit',type=int)
    p.add_argument('--batch',type=int,default=1);p.add_argument('--sealed',action='store_true');main(p.parse_args())
