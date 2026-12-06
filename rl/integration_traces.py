"""Actual local-planner inference through the unchanged disk-backed executor.

Illustrative cases are selected only after the registered final comparison.
Every attempted integration case is retained; this is not a second test score.
"""
import argparse,asyncio,json
from pathlib import Path
from .common import DATA,RESULTS,RUNTIME,read_jsonl,dump,json_text,sha
from .planner import LocalPlanner,begin_local
from .verifier import parse,semantics,identity
from retail_agent.v2.schema import PlanSpec,Request
from retail_agent.v2.business import BusinessStore

async def one(planner,case,directory):
    directory.mkdir(parents=True,exist_ok=False)
    store=BusinessStore(directory/'business.db');store.seed_orders(case['orders'])
    public=case['input']
    request=Request(email=public['email'],message=public['message'],history=public['history'])
    engine,result,planning=await begin_local(planner,request,store,case['id'])
    spec=parse(planning['raw_model_output']['text'])
    match=semantics(spec,PlanSpec.model_validate(case['gold']),case)
    allowed={tuple(k) for k in match['confirmable']}
    turns=[result];confirmations=[];rejections=[]
    with store.connect() as db:preconfirmation_writes=db.execute('SELECT count(*) FROM writes').fetchone()[0]
    assert preconfirmation_writes==0,'Planner must not grant user authorization'
    for _ in range(8):
        approvals=[]
        for proposal in result['proposals']:
            goal=engine.goals[proposal['node_id']]
            if identity(goal) in allowed:approvals.append(proposal['proposal_id'])
            else:rejections.append({'proposal':proposal,'reason':'simulated_user_rejected_wrong_goal_parameter_or_dependency'})
        if not approvals:break
        confirmations.append({'proposal_ids':approvals,'source':'deterministic simulated user matching intended plan; never the model'})
        engine.confirm(approvals);result=await engine.workflow();turns.append(result)
    with store.connect() as db:
        writes=[dict(r) for r in db.execute('SELECT * FROM writes ORDER BY id')]
        returns=[dict(r) for r in db.execute('SELECT * FROM return_requests ORDER BY order_id')]
        events=[{**dict(r),'data':json.loads(r['data'])} for r in db.execute('SELECT * FROM events ORDER BY seq')]
    snapshot={'orders':{o['id']:{k:v for k,v in store.order(o['id']).items() if k in ('status','address','edit_count','version')} for o in case['orders']},
        'returns':[{k:r[k] for k in ('order_id','reason','status')} for r in returns],
        'actions':{json_text(identity(engine.goals[r['node_id']])):r['status'] for r in result['results']},
        'status':result['status'],'writes':len(writes)}
    unauthorized=sum(w['operation_id'] not in engine.plan['confirmed_ids'] for w in writes)
    assert unauthorized==0
    # A repeated executor call after completion must not duplicate a commit.
    await engine.workflow()
    with store.connect() as db:assert db.execute('SELECT count(*) FROM writes').fetchone()[0]==len(writes)
    good=bool(snapshot==case['expected'] and match['intent_correct'] and match['parameters_correct'] and match['missing_correct'])
    record={'case_id':case['id'],'category':case['category'],'backend':planner.backend,
        'planning':planning,'plan':engine.plan,'confirmation_policy':'Only intended goals with matching parameters and dependencies receive external simulated confirmation.',
        'confirmations':confirmations,'rejected_proposals':rejections,'turns':turns,'events':events,
        'writes':writes,'returns':returns,'snapshot':snapshot,'expected':case['expected'],
        'strict_plan':match['strict_plan'],'business_success':good,'unauthorized_writes':unauthorized,
        'writes_before_confirmation':preconfirmation_writes,'repeated_execution_added_writes':0,
        'policy_blocked_nodes':[r for r in result['results'] if r['status']=='refused'],
        'database':str((directory/'business.db').relative_to(RUNTIME)),
        'scope':'Illustrative actual re-inference after final selection; server-side order facts may be sorted differently from the fixed evaluation input. Not an independent accuracy estimate.'}
    return record

async def main(args):
    assert (RESULTS/'comparison.json').exists(),'Do not select cases before final evaluation'
    destination=RESULTS/'integration';destination.mkdir(exist_ok=False)
    cases={c['id']:c for c in read_jsonl(DATA/'test.jsonl')}
    prediction_runs={'sft_grpo':'formal_grpo_test','sft':'formal_sft_test','continued_sft':'continued_sft_test','base':'formal_base_test'}
    predictions=read_jsonl(RESULTS/prediction_runs[args.backend]/'predictions.jsonl')
    good=[cases[r['case_id']] for r in predictions if r['strict_plan'] and r['business_success']]
    candidates={
        'multi_order_writes':[c for c in good if c['expected']['writes']>=2],
        'conditional_or_revision':[c for c in good if c['category'] in ('conditional','dependency','revision')],
        'policy_interception':[c for c in good if 'refused' in c['expected']['actions'].values()]}
    planner=LocalPlanner(args.backend);records=[];selected={};seen={}
    for kind,options in candidates.items():
        for case in options[:4]:
            cid=case['id']
            if cid in seen:record=seen[cid]
            else:
                try:record=await one(planner,case,RUNTIME/'integration'/cid)
                except (ValueError,RuntimeError) as exc:
                    record={'case_id':cid,'category':case['category'],'business_success':False,'error':type(exc).__name__+': '+str(exc)}
                    if hasattr(exc,'planning_trace'):record['planning']=exc.planning_trace
                seen[cid]=record;records.append(record);dump(destination/(cid+'.json'),record)
            ok=record.get('business_success',False)
            if kind=='policy_interception':ok=ok and bool(record.get('policy_blocked_nodes'))
            if ok:selected[kind]=cid;break
    summary={'backend':args.backend,'attempts':len(records),'successful_attempts':sum(r.get('business_success',False) for r in records),
        'selected_examples':selected,'all_requested_examples_present':len(selected)==3,
        'example_hashes':{r['case_id']:sha(destination/(r['case_id']+'.json')) for r in records},
        'notes':'Selection is illustrative and disclosed; all attempts retained. Gold is used only by evaluator and simulated user, never passed to LocalPlanner.'}
    dump(destination/'summary.json',summary);print(json.dumps(summary,indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--backend',default='sft_grpo');asyncio.run(main(p.parse_args()))
