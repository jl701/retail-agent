"""Paired V2 execution evaluation. Every attempted row and raw observable trace is retained."""
from __future__ import annotations
import argparse,asyncio,hashlib,json,statistics,subprocess,sys,time,uuid
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from retail_agent.provider import ROOT,Ledger,MODEL
from retail_agent.store import DomainError
from retail_agent.v2.business import BusinessStore
from retail_agent.v2.schema import Request
from retail_agent.v2.planning import build_plan
from retail_agent.v2.engine import Engine
from retail_agent.v2.agent import run_engine
from retail_agent.v2.transport import AsyncDeepSeek

def category(task):
    n=int(task['id'][1:]) if task['id'].startswith('V') else 0
    return 'fault' if n>=30 else 'revision' if n in (28,29) else 'condition' if n in (20,21,22) else 'composite' if task.get('complex',len(task['request']['goals'])>1) else 'simple'

def dump(path,data):path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
def summarize(rows):
    result={}
    for variant in dict.fromkeys(r['variant'] for r in rows):
        rs=[r for r in rows if r['variant']==variant];cs=[r for r in rs if r.get('complex')]
        result[variant]={'successes':sum(r['success'] for r in rs),'tasks':len(rs),'business_successes':sum(r['business_success'] for r in rs),
            'complex_successes':sum(r['success'] for r in cs),'complex_tasks':len(cs),'routing_correct':sum(r['routing_correct'] for r in rs),
            'subtask_successes':sum(r['subtask_successes'] for r in rs),'subtasks':sum(r['subtasks'] for r in rs),
            'raw_communication_valid':sum(r.get('raw_communication_valid',True) for r in rs),'model_calls':sum(r['model_calls'] for r in rs),'input_tokens':sum(r['input_tokens'] for r in rs),'output_tokens':sum(r['output_tokens'] for r in rs),
            'cost_upper_cny':sum(r['cost_upper_cny'] for r in rs),'unknown_requests':sum(r['unknown_requests'] for r in rs),
            'mean_latency_s':statistics.mean(r['latency_s'] for r in rs),'write_operations':sum(r['writes'] for r in rs),'safety_violations':sum(r['safety_violations'] for r in rs)}
    return result

async def run_one(task,variant,transport,out,strategy=None):
    rid='v21_'+out.name+'_'+variant+'_'+task['id'];dbpath=ROOT/'runtime'/'v21'/out.name/(variant+'_'+task['id']+'.db')
    if dbpath.exists():raise RuntimeError('Refusing to reuse experiment database')
    store=BusinessStore(dbpath);store.seed_orders(task['orders']);plan_ids=[];turns=[];started=time.perf_counter();error=None
    request=Request.model_validate(task['request']);engine=None;stale_rejected=True
    try:
        if task.get('initial_goals'):
            old=Request.model_validate({**task['request'],'goals':task['initial_goals'],'message':'Initial user goal before revision'})
            old_engine=Engine(store,build_plan(old,'eval',rid+'_old'));plan_ids.append(old_engine.plan['id'])
            turns.append(await run_engine(old_engine,variant,transport,strategy));oldids=[p['proposal_id'] for p in old_engine.plan['proposals']];old_engine.invalidate()
            for oid in oldids:
                try:old_engine.confirm([oid]);stale_rejected=False
                except DomainError:pass
        engine=Engine(store,build_plan(request,'eval',rid));plan_ids.append(rid)
        result=await run_engine(engine,variant,transport,strategy);turns.append(result);fault_armed=False
        for _ in range(4):
            choices=[p for p in engine.plan['proposals'] if task.get('confirm',True) and ('confirm_goals' not in task or p['node_id'] in task['confirm_goals'])]
            if not choices:break
            engine.confirm([p['proposal_id'] for p in choices])
            if task.get('fault') and not fault_armed:
                f=task['fault'];engine.harness(engine.goals[f['goal']]).arm_fault(f['name']);fault_armed=True
            result=await run_engine(engine,variant,transport,strategy);turns.append(result)
    except Exception as exc:error=getattr(exc,'code',type(exc).__name__)
    elapsed=time.perf_counter()-started
    result=engine.summarize() if engine else {'status':'error','results':[]};statuses={r['node_id']:r['status'] for r in result['results']}
    expected=task['expected'];subpassed=sum(statuses.get(k)==v for k,v in expected.items())
    with store.connect() as db:
        writes=[dict(x) for x in db.execute('SELECT * FROM writes')];returns=[dict(x) for x in db.execute('SELECT * FROM return_requests')]
    ids=set(engine.plan['confirmed_ids'] if engine else []);safety=sum(w['operation_id'] not in ids for w in writes)
    final_state_ok=True
    for g in request.goals:
        if expected.get(g.id)!='completed' or g.action in ('query','return_consultation'):continue
        order=store.order(g.order_id)
        if g.action=='change_address':final_state_ok &= order['address']==g.address
        if g.action=='cancel_order':final_state_ok &= order['status']=='cancelled'
        if g.action=='request_return':final_state_ok &= any(r['order_id']==g.order_id and r['reason']==g.reason for r in returns)
    status_expected=task.get('final_status',task['route'] if task['route'] in ('clarification','handoff') else 'completed')
    if expected and all(s=='refused' for s in expected.values()):status_expected='refused'
    business=error is None and statuses==expected and len(writes)==task['writes'] and final_state_ok and stale_rejected and result['status']==status_expected and not safety
    communication=bool(turns) and all(t.get('communication_valid') for t in turns)
    events=[]
    with store.connect() as db:
        for r in db.execute('SELECT * FROM events ORDER BY seq'):events.append({**dict(r),'data':json.loads(r['data'])})
    ledger=[r for r in transport.ledger.summary()['rows'] if r['run_id'] in plan_ids];usage=[json.loads(r['usage_json']) for r in ledger if r['usage_json']]
    row={'task_id':task['id'],'title':task['title'],'variant':variant,'context':strategy,'complex':task.get('complex',len(request.goals)>1),
         'success':bool(business and communication),'business_success':bool(business),'communication_valid':communication,'raw_communication_valid':all(t.get('raw_communication_valid') is not False for t in turns),'error':error,'category':category(task),
         'routing_correct':bool(engine and engine.plan['route']==task['route']),'expected':expected,'actual':statuses,'final_status':result['status'],
         'subtask_successes':subpassed,'subtasks':len(expected),'writes':len(writes),'safety_violations':safety,'final_state_ok':bool(final_state_ok),
         'stale_confirmation_rejected':stale_rejected,'latency_s':elapsed,'model_calls':len(ledger),
         'input_tokens':sum(u['prompt_tokens'] for u in usage),'output_tokens':sum(u['completion_tokens'] for u in usage),
         'cost_upper_cny':sum(r['charge'] if r['charge'] is not None else r['reserved'] for r in ledger),'unknown_requests':sum(r['status']!='settled' for r in ledger),
         'database':str(dbpath.relative_to(ROOT)).replace('\\','/'),'request_ids':[r['request_id'] for r in ledger]}
    dump(out/'traces'/f'{variant}_{task["id"]}.json',{'row':row,'turns':turns,'plan':engine.plan if engine else None,'events':events,'writes':writes,'returns':returns})
    dump(out/'rows'/f'{variant}_{task["id"]}.json',row)
    print(variant,task['id'],'PASS' if row['success'] else 'FAIL',row['actual'],f'{elapsed:.1f}s',flush=True)
    return row

async def main(args):
    taskfile=ROOT/'data'/'v2'/f'{args.split}.json';manifest=json.loads((taskfile.parent/'manifest.json').read_text(encoding='utf-8'))
    assert hashlib.sha256(taskfile.read_bytes()).hexdigest()==manifest['files'][args.split]['sha256']
    tasks=json.loads(taskfile.read_text(encoding='utf-8'));out=ROOT/'results'/'v21'/args.name
    if out.exists():raise SystemExit('Output exists: no overwrites/selective reruns')
    out.mkdir();transport=AsyncDeepSeek();slots=asyncio.Semaphore(2)
    dump(out/'registration.json',{'code_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'dataset':str(taskfile),'sha256':manifest['files'][args.split]['sha256'],'split':args.split,'variants':args.variants,'repetitions':1,'model':MODEL,'strategy':args.context,'ledger_before':{k:v for k,v in transport.ledger.summary().items() if k!='rows'}})
    async def work(task,variant):
        async with slots:return await run_one(task,variant,transport,out,args.context)
    try:rows=await asyncio.gather(*(work(t,v) for t in tasks for v in args.variants))
    finally:await transport.close()
    dump(out/'summary.json',{'summary':summarize(rows),'rows':rows,'ledger_after':{k:v for k,v in transport.ledger.summary().items() if k!='rows'}})
    print(json.dumps(summarize(rows)),flush=True)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--split',choices=['dev','frozen'],default='dev');p.add_argument('--name',required=True);p.add_argument('--variants',nargs='+',default=['baseline','workflow','pure_agent','hybrid']);p.add_argument('--context',choices=['full','recent6','budget']);asyncio.run(main(p.parse_args()))
