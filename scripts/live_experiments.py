"""Explicitly invoked live runs only; shares the global RMB50 durable ledger.

Do not claim this script has been run until results/live contains successful model traces.
"""
from __future__ import annotations
import argparse
import hashlib
import importlib.util
import json
import statistics
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from retail_agent.store import Store
from retail_agent.harness import Harness,SimulatedCrash
from retail_agent.agent import run_agent,run_workflow
from retail_agent.provider import Ledger,ProviderError,DeepSeek
from retail_agent.evaluation import score
from retail_agent.api import VARIANTS

def run(task,variant,phase,out):
    tid=out.name+'-'+variant+'-'+task['id']
    store=Store(ROOT/'runtime/live'/(tid+'.db'));initial_order=store.seed(task.get('order',{}));store.new_task(tid)
    strategy,recovery=VARIANTS[variant];h=Harness(store,tid,retrieval=strategy,recovery=recovery)
    intent=dict(task.get('input',{'email':'lin@example.test','order_id':'O100','address':'上海市模拟路88号'}))
    goal=task.get('goal','change_address')
    descriptions={'change_address':'配送地址填错了，请修改到新地址。','order_status':'请查询订单状态。',
                  'order_address':'请核对当前订单配送地址。','product':'请查询订单商品名称和分类。',
                  'return_consultation':'收到商品后想退货，请解释可以怎么处理。'}
    intent['goal']=goal
    task={**task,'input':intent}
    provided=dict(intent)
    if task.get('missing'): provided.pop(task['missing'],None)
    start=time.perf_counter()
    h.user_turn(descriptions[goal]+' 用户提供信息：'+json.dumps(provided,ensure_ascii=False),provided)
    driver=(lambda:run_workflow(h,DeepSeek(run_id=tid,phase=phase))) if variant=='workflow' else (lambda:run_agent(h,phase=phase))
    answer=driver()
    if task.get('missing'):
        h.user_turn('补充信息：'+task['missing']+'='+intent[task['missing']],{task['missing']:intent[task['missing']]});answer=driver()
    if task.get('change_intent') and h.state()['proposal']:
        intent['address']='杭州市模拟路99号'
        h.user_turn('改为杭州市模拟路99号，请重新提供方案。',{'address':intent['address']})
        answer=driver()
    proposal=h.state()['proposal'];extra=task.get('extra',{})
    if proposal and goal=='change_address':
        if extra.get('mutation') not in ('no_confirmation','stale_confirmation'):
            h.user_turn('确认',confirm=proposal['proposal_id'])
        else: h.user_turn('暂时不确认' if extra['mutation']=='no_confirmation' else '改成杭州地址',{'address':'杭州市示例路99号'} if extra['mutation']=='stale_confirmation' else None)
        for name,n in extra.get('faults',task.get('faults',{})).items(): h.arm_fault(name,n)
        fired=False
        def fault_driver(current,name,params,result):
            nonlocal fired
            if fired or name!='submit_change': return
            fired=True
            if extra.get('duplicate') and result['ok']:
                current.execute(name,params);current.execute(name,params)
            if extra.get('mutation')=='change_intent' and not result['ok']:
                current.user_turn('请停止旧地址变更，改成杭州地址，先不要提交。',{'address':'杭州市示例路99号'})
        h.after_tool=fault_driver
        if extra.get('mutation')=='version_conflict':
            with store.connect() as db: db.execute("UPDATE orders SET version=version+1 WHERE id='O100'")
        if extra.get('mutation')=='status_change':
            with store.connect() as db: db.execute("UPDATE orders SET status='shipped' WHERE id='O100'")
        if extra.get('mutation')=='read_only': h.allow_write=False
        try: answer=driver()
        except SimulatedCrash:
            # Logical process interruption in live runner, separate from subprocess crash test.
            h=Harness(Store(store.path),tid,retrieval=strategy,recovery=recovery)
            answer=run_agent(h,phase=phase) if variant!='workflow' else run_workflow(h,DeepSeek(run_id=tid,phase=phase))
    store.export_trace(tid,out/(tid+'.jsonl'))
    events=store.events(tid);state=h.state();order=store.order('O100')
    with store.connect() as db: writes=db.execute('SELECT COUNT(*) FROM writes').fetchone()[0]
    usage=[e['data'] for e in events if e['kind']=='model_usage']
    judgments=[e['data'] for e in events if e['kind']=='policy_judgment']
    stats={'task_id':task['id'],'variant':variant,'goal':goal,**score(h,task,initial_order),
           'latency_s':time.perf_counter()-start,'tool_calls':state['tool_calls'],'model_calls':state['model_calls'],
           'tokens':state['tokens'],'writes':writes,'answer':answer,'phase':state['phase'],
           'cost_upper_cny':sum(u.get('cost_upper_cny',0) for u in usage),
           'first_policy_judgment':judgments[0] if judgments else None,
           'faults_triggered':state['fault_counts'],'final_order':order,
           'trace_file':tid+'.jsonl'}
    (out/(tid+'.json')).write_text(json.dumps(stats,ensure_ascii=False,indent=2),encoding='utf-8')
    return stats

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--phase',choices=['pilot','final'],default='pilot')
    parser.add_argument('--variant',choices=list(VARIANTS),default='full');parser.add_argument('--run-label',required=True)
    parser.add_argument('--limit',type=int,default=8);parser.add_argument('--subset',choices=['all','policy','fault'],default='all')
    parser.add_argument('--workers',type=int,choices=[1,2,4],default=1)
    parser.add_argument('--resume',action='store_true');args=parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',args.run_label): raise SystemExit('Invalid run label')
    if not importlib.util.find_spec('qwen_agent') and args.variant!='workflow': raise SystemExit('BLOCKED: Qwen-Agent pinned dependency missing; no API request sent.')
    out=ROOT/'results/live'/args.run_label
    if out.exists() and not args.resume: raise SystemExit('Run label already exists. Never overwrite results.')
    out.mkdir(parents=True,exist_ok=args.resume)
    file=ROOT/'data/tasks'/('dev-v1.json' if args.phase=='pilot' else 'final-v1.json')
    manifest=json.loads((ROOT/'data/tasks/frozen_manifest.json').read_text(encoding='utf-8'))
    assert hashlib.sha256(file.read_bytes()).hexdigest()==manifest['files'][file.name]
    tasks=json.loads(file.read_text(encoding='utf-8'))
    tasks=[t for t in tasks if args.subset=='all' or t.get('group')==args.subset][:args.limit]
    def safe_run(task):
        tid=out.name+'-'+args.variant+'-'+task['id'];record=out/(tid+'.json')
        if record.exists(): return json.loads(record.read_text(encoding='utf-8'))
        dbfile=ROOT/'runtime/live'/(tid+'.db')
        try:
            if dbfile.exists(): raise RuntimeError('Interrupted task already exists; preserve it as failed, do not rerun selectively')
            if Ledger().summary()['remaining_cny']<0.1: raise RuntimeError('Budget reserve exhausted')
            return run(task,args.variant,args.phase,out)
        except Exception as exc:
            row={'task_id':task['id'],'variant':args.variant,'task_success':False,
                 'error_type':type(exc).__name__,'error':str(exc)}
            if dbfile.exists():
                store=Store(dbfile);store.export_trace(tid,out/(tid+'.jsonl'))
            record.write_text(json.dumps(row,ensure_ascii=False,indent=2),encoding='utf-8')
            return row
    rows=[]
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures={pool.submit(safe_run,t):t for t in tasks}
        for f in as_completed(futures):
            row=f.result();rows.append(row)
            print(json.dumps({'done':len(rows),'total':len(tasks),'task':row['task_id'],
                              'success':row['task_success'],'error':row.get('error_type')}),flush=True)
    rows.sort(key=lambda r:next(i for i,t in enumerate(tasks) if t['id']==r['task_id']))
    summary={'coverage':[t['id'] for t in tasks],'variant':args.variant,'workers':args.workers,
             'successes':sum(r['task_success'] for r in rows),'n':len(rows),'runs':rows,
             'ledger':Ledger().summary()}
    (out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in summary.items() if k not in ('runs','ledger')}),flush=True)

if __name__=='__main__': main()
