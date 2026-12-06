"""Small real-API development pilot; append-only run directory and global budget."""
import asyncio,json,sys,time,uuid
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from retail_agent.v2.business import BusinessStore
from retail_agent.v2.schema import Request,Goal
from retail_agent.v2.planning import build_plan
from retail_agent.v2.engine import Engine
from retail_agent.v2.agent import run_engine
from retail_agent.v2.transport import AsyncDeepSeek
from retail_agent.provider import ROOT

async def main():
    rid='pilot_'+uuid.uuid4().hex[:8];out=ROOT/'results'/'v2'/rid;out.mkdir()
    transport=AsyncDeepSeek();before=transport.ledger.summary();rows=[]
    try:
        for variant in ('baseline','pure_agent','hybrid'):
            s=BusinessStore(ROOT/'runtime'/'v2'/f'{rid}_{variant}.db');s.seed_orders([{'id':'O100'},{'id':'O300','status':'delivered','delivered_at':'2026-12-01'}])
            r=Request(email='lin@example.test',message='Query O100 and request a return of O300 because of size.',goals=[Goal(id='q',action='query',order_id='O100'),Goal(id='ret',action='request_return',order_id='O300',reason='size mismatch')])
            e=Engine(s,build_plan(r,'pilot',rid+'_'+variant));started=time.perf_counter();a=await run_engine(e,variant,transport)
            if a['proposals']:e.confirm([p['proposal_id'] for p in a['proposals']]);a=await run_engine(e,variant,transport)
            rows.append({'variant':variant,'latency_s':time.perf_counter()-started,'result':a})
            events=s.events(e.plan['id'])
            for g in r.goals:events.extend(s.events(e.plan['id']+':'+g.id))
            (out/f'{variant}.json').write_text(json.dumps({'result':a,'events':sorted(events,key=lambda x:x['seq'])},ensure_ascii=False,indent=2),encoding='utf-8')
            print(variant,a['status'],a['communication_valid'],flush=True)
        after=transport.ledger.summary();(out/'summary.json').write_text(json.dumps({'rows':rows,'cost_delta':after['conservative_spend_cny']-before['conservative_spend_cny'],'ledger_after':{k:v for k,v in after.items() if k!='rows'}},ensure_ascii=False,indent=2),encoding='utf-8')
    finally:await transport.close()
    print(str(out),flush=True)
if __name__=='__main__':asyncio.run(main())
