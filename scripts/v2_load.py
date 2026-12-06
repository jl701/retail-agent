"""Reproducible c=1/4/8 pilot. ASGI is in-process deterministic, HTTP uses a running local service.

Do not run --mode http until the documented telemetry approval blocker is resolved.
HTTP job submission latency and complete business-task latency are reported separately.
"""
import argparse,asyncio,json,math,statistics,sys,time
from pathlib import Path
from urllib.parse import urlparse
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import httpx
from retail_agent.provider import ROOT,Ledger
from retail_agent.v2.api import create_app
from v2_evaluate import dump

def pct(values,q):return sorted(values)[max(0,math.ceil(len(values)*q)-1)] if values else None
async def measure(client,concurrency,n):
    slots=asyncio.Semaphore(concurrency);rows=[];started=time.perf_counter()
    async def one(i):
        async with slots:
            t=time.perf_counter();http_times=[]
            async def request(method,path,**kw):
                st=time.perf_counter();response=await client.request(method,path,**kw);http_times.append(time.perf_counter()-st);response.raise_for_status();return response.json()
            try:
                s=await request('POST','/sessions',json={});sid=s['session_id'];headers={'X-Session-Token':s['token']}
                payload={'request':{'message':'查询O100；仅O200尚未发货时才取消。','goals':[{'id':'q','action':'query','order_id':'O100'},{'id':'conditional','action':'cancel_order','order_id':'O200','condition':{'status':'pending'}}]}}
                st=time.perf_counter();job=await request('POST',f'/sessions/{sid}/jobs',json=payload,headers=headers);submit=time.perf_counter()-st
                for _ in range(4000):
                    job=await request('GET',f'/sessions/{sid}/jobs/{job["id"]}',headers=headers)
                    if job['status'] not in ('queued','running','cancelling'):break
                    await asyncio.sleep(.05)
                result=job.get('result') or {};statuses={r['node_id']:r['status'] for r in result.get('results',[])}
                success=job['status']=='completed' and result.get('status')=='completed' and statuses=={'q':'completed','conditional':'skipped'} and result.get('communication_valid')
                row={'i':i,'success':bool(success),'job_status':job['status'],'task_latency_s':time.perf_counter()-t,'submit_http_s':submit,'http_request_latencies_s':http_times,'queue_s':job.get('queue_s'),'job_execution_s':job.get('execution_s'),'plan_id':result.get('plan_id'),'http_error':False}
            except Exception as exc:row={'i':i,'success':False,'error':type(exc).__name__,'task_latency_s':time.perf_counter()-t,'http_error':True,'http_request_latencies_s':http_times}
            rows.append(row)
    await asyncio.gather(*(one(i) for i in range(n)));wall=time.perf_counter()-started;latencies=[r['task_latency_s'] for r in rows];requests=[x for r in rows for x in r['http_request_latencies_s']]
    return {'concurrency':concurrency,'tasks':n,'successes':sum(r['success'] for r in rows),'complete_task_p50_s':pct(latencies,.5),'complete_task_p95_s':pct(latencies,.95),'http_request_p50_s':pct(requests,.5),'http_request_p95_s':pct(requests,.95),'throughput_tasks_s':n/wall,'mean_queue_s':statistics.mean(r.get('queue_s') or 0 for r in rows),'http_error_tasks':sum(r['http_error'] for r in rows),'wall_s':wall,'rows':rows}

async def main(args):
    out=ROOT/'results'/'v2'/args.name
    if out.exists():raise SystemExit('Refusing overwrite')
    out.mkdir();ledger=Ledger();before=ledger.summary()['requests'];runs=[]
    if args.mode=='asgi':
        app=create_app(ROOT/'runtime/v2'/f'{args.name}.db',variant='workflow')
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app),base_url='http://inprocess',timeout=200) as client:
                for c in (1,4,8):runs.append(await measure(client,c,args.requests))
        assert ledger.summary()['requests']==before
    else:
        parsed=urlparse(args.base_url)
        if parsed.scheme!='http' or parsed.hostname not in ('127.0.0.1','localhost','::1'):raise SystemExit('Only explicit local HTTP test target allowed')
        async with httpx.AsyncClient(base_url=args.base_url,timeout=200) as client:
            health=(await client.get('/health')).json()
            if health.get('mode')!='hybrid':raise SystemExit('Real model load requires the hybrid service')
            for c in (1,4,8):runs.append(await measure(client,c,args.requests))
    run_ids={r['plan_id'] for run in runs for r in run['rows'] if r.get('plan_id')}
    usage=[r for r in ledger.summary()['rows'] if r['run_id'] in run_ids]
    for run in runs:print(args.mode,run['concurrency'],run['successes'],run['tasks'],flush=True)
    dump(out/'summary.json',{'mode':args.mode,'label':'IN_PROCESS_ASGI_DETERMINISTIC_NOT_NETWORK_OR_MODEL' if args.mode=='asgi' else 'LOCAL_HTTP_REAL_MODEL','requests_per_level':args.requests,'runs':runs,'model_requests':len(usage),'cost_upper_cny':sum(r['charge'] if r['charge'] is not None else r['reserved'] for r in usage),'prompt_tokens':sum(json.loads(r['usage_json'])['prompt_tokens'] for r in usage if r['usage_json']),'unknown_requests':sum(r['status']!='settled' for r in usage)})
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--mode',choices=['asgi','http'],default='asgi');p.add_argument('--base-url',default='http://127.0.0.1:8766');p.add_argument('--requests',type=int,default=8);p.add_argument('--name',required=True);args=p.parse_args()
    if not 1<=args.requests<=24:raise SystemExit('Run a small pilot first; maximum 24 tasks per level')
    asyncio.run(main(args))
