"""Explain paired final outcomes after selection, without tuning or new inference."""
import json
from .common import DATA,RESULTS,read_jsonl,dump
from .verifier import parse,request
from retail_agent.v2.planning import build_plan

def main():
    assert (RESULTS/'selection_lock.json').exists() and (RESULTS/'comparison.json').exists()
    cases={c['id']:c for c in read_jsonl(DATA/'test.jsonl')}
    b={r['case_id']:r for r in read_jsonl(RESULTS/'formal_sft_test/predictions.jsonl')}
    c={r['case_id']:r for r in read_jsonl(RESULTS/'formal_grpo_test/predictions.jsonl')}
    selected={}
    for kind,predicate in [('C_improved',lambda x,y:not x['strict_plan'] and y['strict_plan']),
                           ('C_regressed',lambda x,y:x['strict_plan'] and not y['strict_plan'])]:
        match=next((cid for cid in c if predicate(b[cid],c[cid])),None)
        if match:selected[kind]=match
    for row in c.values():
        if row['failure']:selected.setdefault('C_failure_'+row['failure'],row['case_id'])
    records=[]
    for cid in dict.fromkeys(selected.values()):
        check={'accepted_by_schema_and_dag':False}
        try:
            spec=parse(c[cid]['text']);build_plan(request(spec,cases[cid]),'failure_replay')
            check['accepted_by_schema_and_dag']=True
        except Exception as exc:
            check.update(exception_type=type(exc).__name__,code=getattr(exc,'code',None),message=str(exc))
        records.append({'case_id':cid,'category':cases[cid]['category'],'selected_for':[k for k,v in selected.items() if v==cid],
            'public_input':cases[cid]['input'],'program_generated_target':cases[cid]['gold'],
            'expected_state':cases[cid]['expected'],'SFT':b[cid],'SFT_GRPO':c[cid],
            'validation_replay':check})
    dump(RESULTS/'failure_digest.json',{'scope':'Post-evaluation explanation of recorded model outputs; no new inference, tuning or independent score.',
        'selection':'First paired improvement, first paired regression, first example per C failure class; all failures remain in all_failures.json.',
        'examples':records})
    print('Saved',len(records),'paired/error examples; scores unchanged')

if __name__=='__main__':main()
