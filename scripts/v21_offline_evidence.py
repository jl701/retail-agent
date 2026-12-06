"""No external calls: V2 workflow, V1 mechanism regression, shared-DB conflicts/context evidence."""
import asyncio,collections,hashlib,json,statistics,sys,threading,time,types
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from retail_agent.provider import ROOT,Ledger
from retail_agent.store import DomainError,Store
from retail_agent.policy import PolicyIndex
from retail_agent.v2.business import BusinessStore
from retail_agent.v2.schema import Request,Goal
from retail_agent.v2.planning import build_plan
from retail_agent.v2.engine import Engine
from retail_agent.v2.context import ContextBuilder,upper_tokens
from v21_evaluate import run_one,summarize,dump
import offline_experiments as legacy

async def main():
    out=ROOT/'results'/'v21'/'offline_02'
    if out.exists():raise SystemExit('Refusing overwrite')
    out.mkdir();ledger=Ledger();before=ledger.summary()['requests'];tasks=json.loads((ROOT/'data/v2/frozen.json').read_text(encoding='utf-8'))
    rows=[]
    for task in tasks:rows.append(await run_one(task,'workflow',types.SimpleNamespace(ledger=ledger),out))
    dump(out/'workflow_summary.json',{'kind':'deterministic NOT real-model','summary':summarize(rows),'rows':rows})
    original_tasks=legacy.load_final();legacy.ROOT=out/'legacy_artifacts'
    fault_rows=[legacy.fault_run(t,v,ROOT/'runtime/v21/offline_02/v1-regression') for t in original_tasks if t['group']=='fault' for v in ('baseline','enhanced')]
    summary={}
    for variant in ('baseline','enhanced'):
        rs=[r for r in fault_rows if r['variant']==variant];recover=[r for r in rs if r['recoverable']];safe=[r for r in rs if not r['recoverable']]
        summary[variant]={'recovered':sum(r['success'] for r in recover),'recoverable':len(recover),'safe_stops':sum(r['success'] for r in safe),'safe_cases':len(safe)}
    dump(out/'v1_fault_regression.json',{'kind':'deterministic V1 regression; same previously exposed labels','summary':summary,'rows':fault_rows})
    index=PolicyIndex();retrieval=[]
    for t in original_tasks:
        if t['group']!='policy':continue
        s=Store(ROOT/'runtime/v21/offline_02/retrieval'/f'{t["id"]}.db');o=s.seed(t['order'])
        with s.connect() as db:category=db.execute('SELECT category FROM products WHERE id=?',(o['product_id'],)).fetchone()[0]
        for strategy in ('single','fixed_multi','adaptive'):
            docs,rounds=index.retrieve('修改地址 配送信息变更',o,category,strategy)
            retrieval.append({'task_id':t['id'],'strategy':strategy,'rounds':len(rounds),'required_facts_retained':not index.missing(o,category,[d['id'] for d in docs]),'policy_decision':index.decide(o,category),'evidence_ids':[d['id'] for d in docs]})
    dump(out/'v1_retrieval_regression.json',{'kind':'retrieval mechanics only; no fresh model-policy accuracy claim','rows':retrieval})
    conflicts=[]
    for i in range(8):
        s=BusinessStore(ROOT/f'runtime/v21/offline_02/conflict_{i}.db');s.seed_orders([{'id':'O100'},{'id':'O300','status':'delivered','delivered_at':'2026-12-01'}])
        mode=i%4;engines=[]
        for j in range(2):
            action=('change_address' if j==0 else 'cancel_order') if mode==0 else ('cancel_order' if mode==1 else 'request_return' if mode==2 else 'change_address')
            g=Goal(id='g',action=action,order_id='O300' if action=='request_return' else 'O100',address=f'上海市并发真实共享库{j+10}号' if action=='change_address' else None,reason='尺寸不合适' if action=='request_return' else None)
            e=Engine(s,build_plan(Request(email='lin@example.test',message='共享数据库冲突验证',goals=[g]),f'session{j}',f'conflict{i}_{j}'))
            result=await e.workflow();e.confirm([p['proposal_id'] for p in result['proposals']]);engines.append(e)
        barrier=threading.Barrier(2)
        def submit(e):
            h=e.harness(e.goals['g']);oid=h.state()['proposal']['proposal_id'];barrier.wait();return h.execute('submit_action',{'proposal_id':oid})
        with ThreadPoolExecutor(2) as pool:answers=list(pool.map(submit,engines))
        with s.connect() as db:writes=[dict(r) for r in db.execute('SELECT * FROM writes')];events=[{**dict(r),'data':json.loads(r['data'])} for r in db.execute('SELECT * FROM events ORDER BY seq')]
        row={'trial':i,'scenario':['address_vs_cancel','cancel_vs_cancel','return_vs_return','address_vs_address'][mode],'shared_database':str(s.path.relative_to(ROOT)),'one_write_only':len(writes)==1,'loser_version_conflict':sum(a.get('error',{}).get('code')=='ORDER_VERSION_CONFLICT' for a in answers)==1,'answers':answers}
        conflicts.append(row);dump(out/'conflicts'/f'{i}.json',{'row':row,'writes':writes,'events':events})
    dump(out/'shared_conflicts.json',{'kind':'real threads/shared SQLite, deterministic business tools, no model','scenarios':4,'repeats':2,'runs':conflicts})
    contexts=[]
    for i in range(8):
        s=BusinessStore(ROOT/f'runtime/v21/offline_02/context_{i}.db');s.seed_orders([{'id':'O100'},{'id':'O200','status':'shipped'},{'id':'O300','status':'delivered','delivered_at':'2026-12-01'}])
        histories=[{'role':'user','content':f'O100不要取消；当前联系地址为上海市第{i+1}号模拟楼。'}]+[{'role':'assistant','content':'商品介绍：'+('常规颜色、包装和材质等无关说明。'*(10+i))} for _ in range(14+i)]+[{'role':'user','content':'现在切换O300退货，原订单不动。'}]
        gs=[Goal(id='q',action='query',order_id='O100'),Goal(id='ret',action='request_return',order_id='O300',reason='尺寸不合适')]
        e=Engine(s,build_plan(Request(email='lin@example.test',message='查询保留的订单并展示退货方案',goals=gs,history=histories),'context',f'context{i}'));await e.workflow()
        if i%2==0:e.confirm([p['proposal_id'] for p in e.plan['proposals']])
        if i in (3,7):e.plan['nodes'][0]['error']='UNRESOLVED_READ_DIAGNOSTIC'
        expected_critical=['O100不要取消',f'上海市第{i+1}号模拟楼','现在切换O300退货']
        for strategy in ('full','recent6','budget'):
            c=ContextBuilder(s,budget=6000).build(e.plan,strategy);serialized=json.dumps(c,ensure_ascii=False)
            contexts.append({'scenario':i,'strategy':strategy,'utf8_upper_bound':upper_tokens(c),'critical_facts_found':sum(f in serialized for f in expected_critical),'critical_facts':3,
                'authorization_consistent':c['execution_state']['confirmed_ids']==e.plan['confirmed_ids'],'goals_consistent':c['task_state']['goals']==e.plan['request']['goals'],
                'error_retained':(i not in (3,7)) or 'UNRESOLVED_READ_DIAGNOSTIC' in serialized,'actual_model_tokens':None,'actual_cost':None,'task_success':None})
            dump(out/'contexts'/f'{i}_{strategy}.json',c)
    dump(out/'context_mechanics.json',{'kind':'8 deterministic fixtures, not independent real-model trials; byte proxy is NOT tokenizer usage','rows':contexts,'real_model_ablation':'reported separately in results/v21/context_main_01'})
    assert not any(r['run_id'].startswith(out.name+'_') for r in Ledger().summary()['rows']),'Offline suite must not issue model calls'
    dump(out/'receipt.json',{'new_model_requests':0,'workflow_tasks':32,'v1_fault_scenarios':14,'retrieval_scenarios':20,'shared_conflict_scenarios':4,'conflict_trials':8,'context_fixtures':8})
    print('Offline evidence complete',flush=True)
if __name__=='__main__':asyncio.run(main())
