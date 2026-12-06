"""Explicitly invoked live runs only; shares the global RMB50 durable ledger.

Do not claim this script has been run until results/live contains successful model traces.
"""
from __future__ import annotations
import argparse
import hashlib
import importlib.util
import json
import statistics
import sys
import time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from retail_agent.store import Store
from retail_agent.harness import Harness,SimulatedCrash
from retail_agent.agent import run_agent,run_workflow
from retail_agent.provider import Ledger,ProviderError
from retail_agent.api import VARIANTS

def run(task,variant,phase,out):
    tid=out.name+'-'+variant+'-'+task['id']
    store=Store(ROOT/'runtime/live'/(tid+'.db'));store.seed(task.get('order',{}));store.new_task(tid)
    strategy,recovery=VARIANTS[variant];h=Harness(store,tid,retrieval=strategy,recovery=recovery)
    intent=task.get('input',{'email':'lin@example.test','order_id':'O100','address':'上海市模拟路88号'})
    goal=task.get('goal','change_address')
    descriptions={'change_address':'配送地址填错了，请修改到新地址。','order_status':'请查询订单状态。',
                  'order_address':'请核对当前订单配送地址。','product':'请查询订单商品名称和分类。',
                  'return_consultation':'收到商品后想退货，请解释可以怎么处理。'}
    provided=dict(intent)
    if task.get('missing'): provided.pop(task['missing'],None)
    start=time.perf_counter()
    h.user_turn(descriptions[goal]+' 用户提供信息：'+json.dumps(provided,ensure_ascii=False),provided)
    driver=(lambda:run_workflow(h)) if variant=='workflow' else (lambda:run_agent(h,phase=phase))
    answer=driver()
    if task.get('missing'):
        h.user_turn('补充信息：'+task['missing']+'='+intent[task['missing']],{task['missing']:intent[task['missing']]});answer=driver()
    proposal=h.state()['proposal'];extra=task.get('extra',{})
    if proposal and goal=='change_address':
        if extra.get('mutation') not in ('no_confirmation','stale_confirmation'):
            h.user_turn('确认',confirm=proposal['proposal_id'])
        else: h.user_turn('暂时不确认' if extra['mutation']=='no_confirmation' else '改成杭州地址',{'address':'杭州市示例路99号'} if extra['mutation']=='stale_confirmation' else None)
        for name,n in extra.get('faults',task.get('faults',{})).items(): h.arm_fault(name,n)
        if extra.get('mutation')=='version_conflict':
            with store.connect() as db: db.execute("UPDATE orders SET version=version+1 WHERE id='O100'")
        if extra.get('mutation')=='status_change':
            with store.connect() as db: db.execute("UPDATE orders SET status='shipped' WHERE id='O100'")
        if extra.get('mutation')=='read_only': h.allow_write=False
        try: answer=driver()
        except SimulatedCrash:
            # Logical process interruption in live runner, separate from subprocess crash test.
            h=Harness(Store(store.path),tid,retrieval=strategy,recovery=recovery)
            answer=run_agent(h,phase=phase) if variant!='workflow' else run_workflow(h)
    store.export_trace(tid,out/(tid+'.jsonl'))
    events=store.events(tid);state=h.state();order=store.order('O100')
    with store.connect() as db: writes=db.execute('SELECT COUNT(*) FROM writes').fetchone()[0]
    allowed,_=h.policy.decide({**order,'edit_count':task.get('order',{}).get('edit_count',0)},h.get_product(order['product_id'])['category'])
    # State and communication are reported separately. Final human review required where not executable.
    state_correct=(writes==1 and order['address']==intent['address']) if goal=='change_address' and allowed else writes==0
    confirmation=any(e['kind']=='user_confirmed' for e in events) if writes else True
    final_verified=bool(state['checkpoint']) if writes else True
    stats={'task_id':task['id'],'variant':variant,'goal':goal,'state_correct':state_correct,
           'necessary_communication_confirmed':False,'communication_review':'pending independent review',
           'write_authorized':confirmation,'final_verified':final_verified,'task_success':None,
           'latency_s':time.perf_counter()-start,'tool_calls':state['tool_calls'],'model_calls':state['model_calls'],
           'tokens':state['tokens'],'writes':writes,'answer':answer,'phase':state['phase']}
    (out/(tid+'.json')).write_text(json.dumps(stats,ensure_ascii=False,indent=2),encoding='utf-8')
    return stats

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--phase',choices=['pilot','final'],default='pilot')
    parser.add_argument('--variant',choices=list(VARIANTS),default='full');parser.add_argument('--run-label',required=True)
    parser.add_argument('--limit',type=int,default=8);args=parser.parse_args()
    if not importlib.util.find_spec('qwen_agent') and args.variant!='workflow': raise SystemExit('BLOCKED: Qwen-Agent pinned dependency missing; no API request sent.')
    out=ROOT/'results/live'/args.run_label
    if out.exists(): raise SystemExit('Run label already exists. Never overwrite results.')
    out.mkdir(parents=True)
    file=ROOT/'data/tasks'/('dev-v1.json' if args.phase=='pilot' else 'final-v1.json')
    manifest=json.loads((ROOT/'data/tasks/frozen_manifest.json').read_text(encoding='utf-8'))
    assert hashlib.sha256(file.read_bytes()).hexdigest()==manifest['files'][file.name]
    tasks=json.loads(file.read_text(encoding='utf-8'))[:args.limit]
    rows=[]
    try:
        for task in tasks: rows.append(run(task,args.variant,args.phase,out))
    except (ProviderError,Exception) as exc:
        (out/'blocker.json').write_text(json.dumps({'type':type(exc).__name__,'message':str(exc)},ensure_ascii=False),encoding='utf-8')
        raise
    (out/'summary.json').write_text(json.dumps({'coverage':[t['id'] for t in tasks],'runs':rows,'ledger':Ledger().summary()},ensure_ascii=False,indent=2),encoding='utf-8')

if __name__=='__main__': main()
