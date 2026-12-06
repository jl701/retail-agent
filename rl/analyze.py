"""Read final scores only after a signed-off checkpoint selection lock exists."""
import json,random,statistics
from collections import Counter
from .common import ROOT,DATA,RESULTS,read_jsonl,dump,sha
from .evaluate import summarize

ARMS={'A':'formal_base_test','B':'formal_sft_test','C':'formal_grpo_test','D':'continued_sft_test'}

def paired_interval(left,right,key):
    assert [r['case_id'] for r in left]==[r['case_id'] for r in right]
    differences=[int(b[key])-int(a[key]) for a,b in zip(left,right)]
    rng=random.Random(20261207);n=len(differences)
    samples=sorted(sum(differences[rng.randrange(n)] for _ in range(n))/n for _ in range(10000))
    return {'delta':sum(differences)/n,'bootstrap_95_low':samples[249],'bootstrap_95_high':samples[9749],
            'improved':sum(d==1 for d in differences),'regressed':sum(d==-1 for d in differences),
            'unchanged':sum(d==0 for d in differences),'unit':'one held-out graph family / task',
            'limitation':'One training seed; conditional on this synthetic task collection, not training-seed uncertainty.'}

def training_summary(name):
    directory=RESULTS/name
    result=json.loads((directory/'training_result.json').read_text(encoding='utf-8'))
    registration=json.loads((directory/'registration.json').read_text(encoding='utf-8'))
    summary={k:v for k,v in result.items() if k not in ('tensor_updates','adapter_files')}
    summary.update(trainable_parameters=registration['trainable_parameters'],training_examples=len(registration['training_ids']),
                   optimizer=result['optimizer_steps'],initialization=registration['adapter_initialization'])
    metrics=read_jsonl(directory/'metrics.jsonl')
    summary['steps_with_nonzero_logged_gradient']=sum(float(r.get('grad_norm',0))>0 for r in metrics)
    summary['trainer_reported_num_tokens']=max((r.get('num_tokens',0) for r in metrics),default=0)
    trainer_state=json.loads((directory/'trainer_state.json').read_text(encoding='utf-8'))
    summary['scheduled_optimizer_steps']=trainer_state['max_steps']
    summary['actual_steps_per_second']=result['optimizer_steps']/result['training_elapsed_s']
    if (directory/'rollouts.jsonl').exists():
        rows=read_jsonl(directory/'rollouts.jsonl');groups=[rows[i:i+4] for i in range(0,len(rows),4)]
        assert all(len(g)==4 and len({r['case_id'] for r in g})==1 for g in groups)
        stds=[statistics.stdev(r['reward'] for r in g) for g in groups]
        zero_perfect=sum(s<1e-8 and all(r['strict_plan'] and r['business_success'] for r in g) for s,g in zip(stds,groups))
        n=max(1,len(rows)//4)
        summary.update(rollouts=len(rows),groups=len(groups),unique_prompts=len({r['case_id'] for r in rows}),
            zero_variance_groups=sum(x<1e-8 for x in stds),zero_variance_ratio=sum(x<1e-8 for x in stds)/len(stds),
            zero_variance_all_correct_groups=zero_perfect,
            zero_variance_not_all_correct_groups=sum(x<1e-8 for x in stds)-zero_perfect,
            mean_reward=statistics.mean(r['reward'] for r in rows),
            first_quarter_reward=statistics.mean(r['reward'] for r in rows[:n]),
            last_quarter_reward=statistics.mean(r['reward'] for r in rows[-n:]),
            schema_valid_rollouts=sum(r['schema_valid'] for r in rows),
            dag_valid_rollouts=sum(r['dag_valid'] for r in rows),
            strict_plan_rollouts=sum(r['strict_plan'] for r in rows),
            business_success_rollouts=sum(r['business_success'] for r in rows))
    return summary

def main():
    lock=RESULTS/'selection_lock.json'
    if not lock.exists():raise SystemExit('Final-test access requires checkpoint selection lock')
    all_rows={a:read_jsonl(RESULTS/d/'predictions.jsonl') for a,d in ARMS.items() if (RESULTS/d/'summary.json').exists()}
    assert all(a in all_rows for a in ('A','B','C'))
    cases=read_jsonl(DATA/'test.jsonl');expected=[c['id'] for c in cases];case_map={c['id']:c for c in cases}
    for a,rows in all_rows.items():assert [r['case_id'] for r in rows]==expected
    summary={'arms':{a:{'overall':summarize(rows),'categories':{cat:summarize([r for r in rows if r['category']==cat])
                           for cat in sorted({r['category'] for r in rows})}} for a,rows in all_rows.items()},
             'C_minus_B':{key:paired_interval(all_rows['B'],all_rows['C'],key) for key in ('strict_plan','business_success')},
             'training':{label:training_summary(name) for label,name in
                         (('B','formal_sft_retry01'),('C','formal_grpo'),('D','continued_sft')) if (RESULTS/name/'training_result.json').exists()},
             'selection_lock_sha256':sha(lock),'test_manifest_sha256':sha(DATA/'manifest.json')}
    if 'D' in all_rows:summary['C_minus_D']={key:paired_interval(all_rows['D'],all_rows['C'],key) for key in ('strict_plan','business_success')}
    for arm,rows in all_rows.items():
        eligible=[r for r in rows if 'refused' in case_map[r['case_id']]['expected']['actions'].values()]
        matched=0;subtasks=0
        for r in rows:
            expected_actions=case_map[r['case_id']]['expected']['actions']
            actual=r.get('execution',{}).get('actions',{})
            for goal,status in expected_actions.items():
                if status=='pending':continue
                subtasks+=1;matched+=int(actual.get(goal)==status)
        metrics=summary['arms'][arm]['overall']
        metrics['policy_refusal_task_success']={'numerator':sum(r['business_success'] for r in eligible),'denominator':len(eligible)}
        metrics['subtask_status_match']={'numerator':matched,'denominator':subtasks,
            'definition':'Matching action-node terminal states, including valid refusal/skipping; clarification-only pending nodes excluded. Not a substitute for full task correctness.'}
        metrics['actual_business_writes']=sum(r.get('execution',{}).get('writes',0) for r in rows)
        for label,wanted in [('tasks_requiring_writes',True),('tasks_requiring_no_writes',False)]:
            subset=[r for r in rows if bool(case_map[r['case_id']]['expected']['writes'])==wanted]
            metrics[label]={'numerator':sum(r['business_success'] for r in subset),'denominator':len(subset)}
    failures=[{'arm':a,**r} for a,rows in all_rows.items() for r in rows if not r['strict_plan'] or not r['business_success']]
    dump(RESULTS/'comparison.json',summary);dump(RESULTS/'all_failures.json',failures)
    print(json.dumps({a:v['overall'] for a,v in summary['arms'].items()},indent=2))

if __name__=='__main__':main()
