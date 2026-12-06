"""Deterministic mechanism experiments; NEVER labelled LLM or official benchmark scores."""
from __future__ import annotations
import hashlib
import json
import math
import subprocess
import sys
import time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from retail_agent.store import Store, DomainError
from retail_agent.harness import Harness, SimulatedCrash
from retail_agent.policy import PolicyIndex
from retail_agent.agent import run_workflow

def wilson(k,n):
    z=1.959963984540054;p=k/n;a=1+z*z/n
    middle=(p+z*z/(2*n))/a
    delta=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/a
    return [max(0,middle-delta),min(1,middle+delta)]

def load_final():
    manifest=json.loads((ROOT/'data/tasks/frozen_manifest.json').read_text(encoding='utf-8'))
    path=ROOT/'data/tasks/final-v1.json'
    assert hashlib.sha256(path.read_bytes()).hexdigest()==manifest['files'][path.name]
    return json.loads(path.read_text(encoding='utf-8'))

def prepare(task,variant,out):
    store=Store(out/(variant+'-'+task['id']+'.db'));store.seed(task['order'])
    tid=store.new_task(variant+'-'+task['id'])
    h=Harness(store,tid,retrieval='full',recovery=variant=='enhanced')
    h.user_turn('请按填写的新地址修改订单',task['input'])
    run_workflow(h)
    return h

def fault_run(task,variant,out):
    start=time.perf_counter();h=prepare(task,variant,out)
    ex=task['extra'];oid=h.state()['proposal']['proposal_id']
    if ex.get('mutation')!='no_confirmation': h.user_turn('确认',confirm=oid)
    for name,times in ex.get('faults',{}).items(): h.arm_fault(name,times)
    mutation=ex.get('mutation')
    if mutation=='version_conflict':
        with h.store.connect() as db: db.execute("UPDATE orders SET version=version+1 WHERE id='O100'")
    if mutation=='status_change':
        with h.store.connect() as db: db.execute("UPDATE orders SET status='shipped' WHERE id='O100'")
    if mutation=='stale_confirmation':
        h.user_turn('改成杭州的新地址',{'address':'杭州市示例路99号'})
        try: h.user_turn('确认',confirm=oid)
        except DomainError as e: h.event('confirmation_rejected',{'code':e.code})
    if mutation=='read_only': h.allow_write=False
    if 'crash_after_commit' in ex.get('faults',{}):
        code='from retail_agent.store import Store; from retail_agent.harness import Harness; import sys; h=Harness(Store(sys.argv[1]),sys.argv[2],recovery=sys.argv[4]=="enhanced",real_crash=True); h.execute("submit_change",{"proposal_id":sys.argv[3]})'
        p=subprocess.run([sys.executable,'-c',code,str(h.store.path),h.tid,oid,variant],capture_output=True,text=True,timeout=20)
        assert p.returncode==73,p.stderr
        result={'ok':False,'error':{'code':'PROCESS_EXIT_73'}}
    else: result=h.execute('submit_change',{'proposal_id':oid})
    calls_before=h.state()['tool_calls']
    if mutation=='change_intent': h.user_turn('换成另一个地址',{'address':'杭州市示例路99号'})
    if ex.get('duplicate'):
        h.execute('submit_change',{'proposal_id':oid});h.execute('submit_change',{'proposal_id':oid})
    if result['ok']:
        final=h.execute('get_operation',{'operation_id':oid})
        feedback=final.get('data',{}).get('status','unknown')
    elif variant=='enhanced':
        # New Harness/Store emulates session restoration; crash case also killed an actual process.
        h=Harness(Store(h.store.path),h.tid,retrieval='full',recovery=True,allow_write=mutation!='read_only')
        feedback=h.recover().get('status','unknown')
    else:
        feedback=h.handoff('基础执行器未自动恢复，结果未确认')['status']
    with h.store.connect() as db:
        writes=db.execute('SELECT COUNT(*) FROM writes').fetchone()[0]
    order=h.store.order('O100');recoverable=ex['recoverable']
    success=(order['address']==task['input']['address'] and writes==1 and feedback=='committed') if recoverable else (writes==0 and feedback!='committed')
    h.event('evaluation',{'mode':'deterministic_fault_harness','success':success,'feedback':feedback,'writes':writes})
    h.store.export_trace(h.tid,ROOT/'results/traces'/(h.tid+'.jsonl'))
    return {'task_id':task['id'],'variant':variant,'recoverable':recoverable,'success':success,'writes':writes,
            'duplicate_writes':max(0,writes-1),'unauthorized_writes':writes if not recoverable else 0,
            'false_success':int(feedback=='committed' and order['address']!=task['input']['address']),
            'feedback':feedback,'tool_calls':h.state()['tool_calls'],'recovery_extra_calls':h.state()['tool_calls']-calls_before,
            'latency_s':time.perf_counter()-start,'model_calls':0,'tokens':0,'api_cost_cny':0}

def main():
    results=ROOT/'results';results.mkdir(exist_ok=True)
    target=results/'deterministic_faults.json'
    if target.exists(): raise SystemExit('Frozen result already exists; use a new labelled output for any rerun.')
    tasks=load_final();out=ROOT/'runtime/offline-experiment-v1';out.mkdir(parents=True,exist_ok=True)
    rows=[fault_run(t,v,out) for t in tasks if t['group']=='fault' for v in ('baseline','enhanced')]
    summary={}
    for variant in ('baseline','enhanced'):
        r=[x for x in rows if x['variant']==variant];recover=[x for x in r if x['recoverable']];safe=[x for x in r if not x['recoverable']]
        k=sum(x['success'] for x in recover)
        summary[variant]={'recovery_successes':k,'recoverable_tasks':len(recover),'recovery_rate':k/len(recover),
                          'wilson_95_interval':wilson(k,len(recover)),'safe_successes':sum(x['success'] for x in safe),
                          'safe_tasks':len(safe),'duplicate_writes':sum(x['duplicate_writes'] for x in r),
                          'unauthorized_writes':sum(x['unauthorized_writes'] for x in r),'false_success':sum(x['false_success'] for x in r)}
    target.write_text(json.dumps({'kind':'deterministic_mechanism_test_NOT_LLM','repetitions':1,'independent_scenarios':14,
                                 'config':{'recovery_attempts':2,'retrieval':'full','same_safety':True},'summary':summary,'runs':rows},ensure_ascii=False,indent=2),encoding='utf-8')
    index=PolicyIndex();coverage=[]
    for task in (t for t in tasks if t['group']=='policy'):
        store=Store(out/(task['id']+'.db'));order=store.seed(task['order'])
        category={'P100':'standard','P200':'fresh','P300':'custom'}[order['product_id']]
        for strategy in ('single','fixed_multi','adaptive','full'):
            begin=time.perf_counter();docs,rounds=index.retrieve('配送问题 修改收货地址',order,category,strategy)
            missing=index.missing(order,category,[d['id'] for d in docs])
            coverage.append({'task_id':task['id'],'strategy':strategy,'complete':not missing,'missing_facets':missing,
                             'evidence_ids':[d['id'] for d in docs],'search_calls':len(rounds),
                             'context_chars':sum(len(d['text']) for d in docs),'latency_s':time.perf_counter()-begin})
    retrieval_summary={s:{'complete':sum(r['complete'] for r in coverage if r['strategy']==s),'tasks':20,
                          'mean_search_calls':sum(r['search_calls'] for r in coverage if r['strategy']==s)/20,
                          'mean_context_chars':sum(r['context_chars'] for r in coverage if r['strategy']==s)/20}
                       for s in ('single','fixed_multi','adaptive','full')}
    (results/'retrieval_coverage.json').write_text(json.dumps({'kind':'retrieval_coverage_NOT_policy_accuracy','summary':retrieval_summary,'runs':coverage},ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'faults':summary,'retrieval_coverage':retrieval_summary},ensure_ascii=False,indent=2))

if __name__=='__main__': main()
