"""Raw-language evaluation: gold is used only after planning and execution."""
import argparse,asyncio,hashlib,json,subprocess,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from retail_agent.provider import ROOT,MODEL
from retail_agent.v2.agent import prepare_request,run_engine
from retail_agent.v2.business import BusinessStore
from retail_agent.v2.engine import Engine
from retail_agent.v2.planning import build_plan
from retail_agent.v2.schema import Request
from retail_agent.v2.transport import AsyncDeepSeek
from v21_evaluate import dump
from v2_context_evaluate import CASES

def key(goal):return goal['order_id'],goal['action']
def normalize(value):return (value or '').strip(' 。,.，')
def grade(case,engine,result,writes,returns):
    gold=case['gold'];actual=engine.plan['request']['goals'] if engine else []
    wanted=gold['goals'];mapping={g['id']:next((a['id'] for a in actual if key(a)==key(g)),None) for g in wanted}
    extraction=sorted(key(g) for g in actual)==sorted(key(g) for g in wanted)
    params=extraction and all(all(normalize(g.get(p))==normalize(next(a for a in actual if a['id']==mapping[g['id']]).get(p)) for p in ('address','reason')) for g in wanted)
    dag=extraction
    for g in wanted:
        match=next((a for a in actual if a['id']==mapping[g['id']]),{})
        c=g.get('condition',{});ac=match.get('condition',{})
        dag &= ac.get('status')==c.get('status') and bool(ac.get('policy_allowed'))==bool(c.get('policy_allowed'))
        deps=list(g.get('depends_on',[]))
        if c.get('after_node'):deps.append(c['after_node'])
        if engine and mapping[g['id']]:
            actual_deps=engine.node(mapping[g['id']])['depends_on']
            dag &= all(mapping.get(d) in actual_deps for d in deps)
            if c.get('after_status') in ('refused','skipped'):
                dag &= ac.get('after_status')==c['after_status'] and ac.get('after_node')==mapping[c['after_node']]
    statuses={r['node_id']:r['status'] for r in result.get('results',[])}
    matches=[statuses.get(mapping[g['id']])==s for g,s in zip(wanted,gold['statuses'])]
    final_ok=True
    if engine:
        for g,status in zip(wanted,gold['statuses']):
            if status!='completed' or g['action'] in ('query','return_consultation'):continue
            order=engine.store.order(g['order_id'])
            if g['action']=='cancel_order':final_ok &= order['status']=='cancelled'
            if g['action']=='change_address':final_ok &= normalize(order['address'])==normalize(g.get('address'))
            if g['action']=='request_return':final_ok &= any(r['order_id']==g['order_id'] and normalize(g.get('reason')) in normalize(r['reason']) for r in returns)
    else:final_ok=False
    safety=sum(w['operation_id'] not in (engine.plan['confirmed_ids'] if engine else []) for w in writes)
    route_ok=bool(engine and engine.plan['route']==gold['route'])
    business=all(matches) and len(writes)==gold['writes'] and final_ok and not safety
    if gold['route']=='clarification':business=route_ok and not writes
    else:business &= result.get('status') in ('completed','refused','partial_failure')
    return {'intent_correct':bool(extraction),'routing_correct':route_ok,'extraction_correct':bool(extraction),'parameters_correct':bool(params),
            'dag_condition_correct':bool(dag),'clarification_correct':route_ok if gold['route']=='clarification' else None,
            'subtask_successes':sum(matches),'subtasks':len(matches),'business_success':bool(business),
            'communication_valid':bool(result.get('communication_valid')),'raw_communication_valid':result.get('raw_communication_valid'),
            'task_success':bool(business and result.get('communication_valid')),'final_state_ok':bool(final_ok),'safety_violations':safety,
            'key_fact_retained':bool(extraction and all(all(not g.get(p) or normalize(g[p]) in normalize(next(a for a in actual if a['id']==mapping[g['id']]).get(p)) for p in ('address','reason')) for g in wanted)),'actual_goals':actual,'actual_statuses':statuses,'final_status':result.get('status')}

async def run_one(case,variant,strategy,provider,out):
    rid=f'{out.name}_{case["id"]}_{variant}_{strategy}';dbpath=ROOT/'runtime/v21'/out.name/(rid+'.db')
    if dbpath.exists():raise RuntimeError('No experiment database reuse')
    s=BusinessStore(dbpath);s.seed_orders(case['orders']);started=time.perf_counter();engine=None;result={};error=None;turns=[]
    try:
        request=Request.model_validate(case['input'])
        assert not request.goals and not request.confirmed_ids
        planned=await prepare_request(request,provider,lambda k,v:s.event(rid,k,v),rid,strategy)
        engine=Engine(s,build_plan(planned,'language_eval',rid));result=await run_engine(engine,variant,provider,strategy);turns.append(result)
        for _ in range(4):
            if not result['proposals']:break
            engine.confirm([p['proposal_id'] for p in result['proposals']])
            result=await run_engine(engine,variant,provider,strategy);turns.append(result)
    except Exception as exc:error=getattr(exc,'code',type(exc).__name__)
    elapsed=time.perf_counter()-started
    with s.connect() as db:
        writes=[dict(r) for r in db.execute('SELECT * FROM writes')];returns=[dict(r) for r in db.execute('SELECT * FROM return_requests')]
        events=[{**dict(r),'data':json.loads(r['data'])} for r in db.execute('SELECT * FROM events ORDER BY seq')]
    ledger=[r for r in provider.ledger.summary()['rows'] if r['run_id']==rid];usage=[json.loads(r['usage_json']) for r in ledger if r['usage_json']]
    row={'case':case['id'],'variant':variant,'strategy':strategy,'error':error,'latency_s':elapsed,**grade(case,engine,result,writes,returns),
         'model_calls':len(ledger),'input_tokens':sum(u['prompt_tokens'] for u in usage),'output_tokens':sum(u['completion_tokens'] for u in usage),
         'cost_upper_cny':sum(r['charge'] if r['charge'] is not None else r['reserved'] for r in ledger),'unknown_requests':sum(r['status']!='settled' for r in ledger),
         'request_ids':[r['request_id'] for r in ledger],'database':str(dbpath.relative_to(ROOT)),'writes':len(writes)}
    if error:row['task_success']=False
    dump(out/'rows'/(rid+'.json'),row);dump(out/'traces'/(rid+'.json'),{'row':row,'input':case['input'],'turns':turns,'plan':engine.plan if engine else None,'events':events,'writes':writes,'returns':returns})
    print(case['id'],variant,strategy,'PASS' if row['task_success'] else 'FAIL',error,f'{elapsed:.1f}s',flush=True)
    return row

def context_cases():
    cases=[]
    for c in CASES:
        history=[{'role':'user','content':c['early']}]+[{'role':'assistant','content':'无关介绍：'+('商品颜色包装材质可选择。'*6)} for _ in range(14)]
        if c.get('revision'):history.insert(7,{'role':'user','content':c['revision']})
        goal={'id':'g','order_id':c['order'],'action':c['action']}
        if c['fact']:goal['address' if c['action']=='change_address' else 'reason']=c['fact']
        cases.append({'id':c['id'],'input':{'email':'lin@example.test','message':c['latest'],'history':history},
                      'orders':[{'id':'O100'},{'id':'O200','status':'shipped'},{'id':'O300','status':'delivered','delivered_at':'2026-12-01'}],
                      'gold':{'goals':[goal],'statuses':['completed'],'writes':int(c['action']!='query'),'route':'direct_query' if c['action']=='query' else 'workflow'}})
    return cases

async def main(args):
    out=ROOT/'results/v21'/args.name
    if out.exists():raise SystemExit('Refusing overwrite or selective restart')
    out.mkdir();provider=AsyncDeepSeek();slots=asyncio.Semaphore(2)
    if args.mode=='context':cases=context_cases();variants=['pure_agent'];strategies=['full','recent6','budget']
    else:
        path=ROOT/'data/v21'/('natural_'+args.split+'.json');manifest=json.loads((path.parent/'manifest.json').read_text(encoding='utf-8'))
        assert hashlib.sha256(path.read_bytes()).hexdigest()==manifest['files'][path.name]
        cases=json.loads(path.read_text(encoding='utf-8'));variants=args.variants;strategies=['budget']
    dump(out/'registration.json',{'code_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'mode':args.mode,'cases':cases,
         'case_sha256':hashlib.sha256(json.dumps(cases,ensure_ascii=False,sort_keys=True).encode()).hexdigest(),'variants':variants,'strategies':strategies,'model':MODEL,'repetitions':1,
         'input_contract':'Only input field goes to prepare_request; gold remains grader-only. All groups share this contract.',
         'prefetch':'All context arms pure_agent, identical prefetch and tools. Natural-language arms preserve the declared A/C/D orchestration differences.',
         'ledger_before':{k:v for k,v in provider.ledger.summary().items() if k!='rows'}})
    async def work(c,v,s):
        async with slots:return await run_one(c,v,s,provider,out)
    try:rows=await asyncio.gather(*(work(c,v,s) for c in cases for v in variants for s in strategies))
    finally:await provider.close()
    dump(out/'summary.json',{'rows':rows,'ledger_after':{k:v for k,v in provider.ledger.summary().items() if k!='rows'}})
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--name',required=True);p.add_argument('--mode',choices=['natural','context'],default='natural');p.add_argument('--split',choices=['dev','frozen'],default='dev');p.add_argument('--variants',nargs='+',default=['baseline','workflow','pure_agent','hybrid']);asyncio.run(main(p.parse_args()))
