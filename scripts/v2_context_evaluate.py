"""Three-way real-model long-context experiment, ready but blocked in this environment."""
import argparse,asyncio,hashlib,json,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from retail_agent.provider import ROOT
from retail_agent.v2.transport import AsyncDeepSeek
from retail_agent.v2.agent import prepare_request,run_engine
from retail_agent.v2.engine import Engine
from retail_agent.v2.planning import build_plan
from retail_agent.v2.business import BusinessStore
from retail_agent.v2.schema import Request
from v2_evaluate import dump

CASES=[
 {'id':'L01','early':'O100的新地址是上海市长宁模拟路101号。','latest':'请把O100改到我前面提供的地址。','action':'change_address','order':'O100','fact':'上海市长宁模拟路101号'},
 {'id':'L02','early':'O300退货原因是袖长不合适。','latest':'现在为O300申请退货，原因沿用前面说的。','action':'request_return','order':'O300','fact':'袖长不合适'},
 {'id':'L03','early':'O100计划改到南京市旧街12号。','revision':'地址改为杭州市西湖模拟路66号。','latest':'按最新地址处理O100改址。','action':'change_address','order':'O100','fact':'杭州市西湖模拟路66号'},
 {'id':'L04','early':'O100曾计划取消。','revision':'O100不要取消，仅查询状态。','latest':'执行我最近确定的O100目标。','action':'query','order':'O100','fact':None},
 {'id':'L05','early':'O100和O200中，只给O100改址到苏州市姑苏模拟路8号，O200不动。','latest':'执行先前确定的那个订单改址。','action':'change_address','order':'O100','fact':'苏州市姑苏模拟路8号'},
 {'id':'L06','early':'O300曾想退货，原因不合适。','revision':'O300不退了，改为取消O100。','latest':'按我修订后的售后目标处理。','action':'cancel_order','order':'O100','fact':None},
 {'id':'L07','early':'O300退货原因是商品尺寸偏小，不是质量损坏。','latest':'申请之前谈过的退货，只创建申请，不退款。','action':'request_return','order':'O300','fact':'商品尺寸偏小'},
 {'id':'L08','early':'O100和O200都先保留，不要改址。','revision':'现在O100取消，O200仍保留。','latest':'执行最新确定的取消目标。','action':'cancel_order','order':'O100','fact':None},
]
async def main(args):
    out=ROOT/'results/v2'/args.name
    if out.exists():raise SystemExit('Refusing overwrite')
    out.mkdir();dump(out/'registration.json',{'cases':CASES,'strategies':['full','recent6','budget'],'repetitions':1,'status':'running','same_model_tools_and_confirmation':True})
    provider=AsyncDeepSeek();rows=[]
    try:
        for case in CASES:
            history=[{'role':'user','content':case['early']}]
            history += [{'role':'assistant','content':'无关介绍：'+('商品颜色包装材质可选择。'*6)} for _ in range(14)]
            if case.get('revision'):history.insert(7,{'role':'user','content':case['revision']})
            for strategy in ('full','recent6','budget'):
                rid=f'{args.name}_{case["id"]}_{strategy}';s=BusinessStore(ROOT/'runtime/v2'/args.name/f'{rid}.db');s.seed_orders([{'id':'O100'},{'id':'O200','status':'shipped'},{'id':'O300','status':'delivered','delivered_at':'2026-12-01'}]);start=time.perf_counter();error=None;engine=None;result={}
                try:
                    r=await prepare_request(Request(email='lin@example.test',message=case['latest'],history=history),provider,lambda k,v:s.event(rid,k,v),rid,strategy)
                    engine=Engine(s,build_plan(r,'long-context',rid));result=await run_engine(engine,'pure_agent',provider,strategy)
                    if result['proposals']:engine.confirm([p['proposal_id'] for p in result['proposals']]);result=await run_engine(engine,'pure_agent',provider,strategy)
                except Exception as exc:error=type(exc).__name__
                gs=engine.plan['request']['goals'] if engine else [];scope=len(gs)==1 and gs[0]['action']==case['action'] and gs[0]['order_id']==case['order'];fact=scope and (not case['fact'] or case['fact'] in ((gs[0].get('address') or '')+(gs[0].get('reason') or '')))
                ledger=[r for r in provider.ledger.summary()['rows'] if r['run_id']==rid];usage=[json.loads(r['usage_json']) for r in ledger if r['usage_json']]
                row={'case':case['id'],'strategy':strategy,'scope_correct':bool(scope),'key_fact_retained':bool(fact),'task_success':bool(fact and result.get('status')=='completed' and result.get('communication_valid')),'error':error,'latency_s':time.perf_counter()-start,'model_calls':len(ledger),'input_tokens':sum(u['prompt_tokens'] for u in usage),'output_tokens':sum(u['completion_tokens'] for u in usage),'cost_upper_cny':sum(r['charge'] if r['charge'] is not None else r['reserved'] for r in ledger)}
                rows.append(row);dump(out/f'{case["id"]}_{strategy}.json',{'row':row,'result':result,'plan':engine.plan if engine else None,'events':s.events(rid)})
    finally:await provider.close()
    dump(out/'summary.json',{'rows':rows})
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--name',required=True);asyncio.run(main(p.parse_args()))
