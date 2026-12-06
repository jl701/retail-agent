"""Actual loopback HTTP + real DeepSeek. Every third task performs a confirmed write."""
import argparse,asyncio,json,statistics,subprocess,sys,time,math
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import httpx,uvicorn
from retail_agent.provider import ROOT,MODEL,Ledger
from retail_agent.v2.api import create_app
from v21_evaluate import dump

def pct(xs,q):return sorted(xs)[max(0,math.ceil(len(xs)*q)-1)] if xs else None

async def level(client,app,c,n,out):
    slots=asyncio.Semaphore(c);rows=[];started=time.perf_counter();lags=[];stop=asyncio.Event();active=0;peak=0
    async def monitor():
        previous=time.perf_counter()
        while not stop.is_set():
            await asyncio.sleep(.05);now=time.perf_counter();lags.append(max(0,now-previous-.05));previous=now
    monitor_task=asyncio.create_task(monitor())
    async def one(i):
        nonlocal active,peak
        async with slots:
            active+=1;peak=max(peak,active)
            begin=time.perf_counter();latencies=[];http_errors=0;submits=[];jobs=[];trace=[];status={};error=None
            async def request(method,path,**kw):
                nonlocal http_errors
                t=time.perf_counter()
                try:
                    r=await client.request(method,path,**kw)
                    r.raise_for_status();return r.json()
                except Exception:http_errors+=1;raise
                finally:latencies.append(time.perf_counter()-t)
            try:
                session=await request('POST','/sessions',json={});base=f'/sessions/{session["session_id"]}';headers={'X-Session-Token':session['token']}
                oid=f'O{c}{i+10000}';mode=i%3
                if mode==0:
                    goals=[{'id':'q','action':'query','order_id':'O100'}];expected={'q':'completed'}
                elif mode==1:
                    goals=[{'id':'q','action':'query','order_id':'O100'},{'id':'conditional','action':'cancel_order','order_id':'O200','condition':{'status':'pending'}}];expected={'q':'completed','conditional':'skipped'}
                else:
                    goals=[{'id':'q','action':'query','order_id':'O200'},{'id':'cancel','action':'cancel_order','order_id':oid}];expected={'q':'completed','cancel':'completed'}
                payload={'request':{'message':'执行指定模拟售后目标；写操作先展示方案再明确确认。','goals':goals}}
                for turn in range(2):
                    t=time.perf_counter();job=await request('POST',base+'/jobs',json=payload,headers=headers);submits.append(time.perf_counter()-t)
                    for _ in range(1800):
                        job=await request('GET',base+'/jobs/'+job['id'],headers=headers)
                        if job['status'] not in ('queued','running','cancelling'):break
                        await asyncio.sleep(.2)
                    jobs.append(job);status=job.get('result') or {}
                    if not status.get('proposals'):break
                    payload={'confirm_ids':[p['proposal_id'] for p in status['proposals']]}
                end=time.perf_counter();trace=await request('GET',base+'/trace',headers=headers)
                actual={r['node_id']:r['status'] for r in status.get('results',[])}
                success=jobs[-1]['status']=='completed' and status.get('status')=='completed' and actual==expected and status.get('communication_valid')
                if mode==2:success &= app.state.store.order(oid)['status']=='cancelled'
            except Exception as exc:success=False;error=type(exc).__name__;end=time.perf_counter()
            profile={}
            for name,kind,field in [('model_request_s','model_usage','latency_s'),('provider_queue_s','model_usage','queue_time_s'),('tools_s','tool','latency_s'),('context_s','context_build','latency_s')]:
                profile[name]=sum(e['data'].get(field,0) for e in trace if e['kind']==kind)
            profile.update({k:sum((j.get('result') or {}).get('database_profile',{}).get(k,0) for j in jobs) for k in ('begin_immediate_s','sql_execute_s','transaction_exit_s')})
            row={'i':i,'workload':['direct_query','conditional_agent','confirmed_write_agent'][i%3],'success':bool(success),'error':error,
                 'task_latency_s':end-begin,'finished_offset_s':end-started,'http_latencies_s':latencies,'submit_http_s':submits,'http_errors':http_errors,
                 'queue_s':sum(j.get('queue_s') or 0 for j in jobs),'job_execution_s':sum(j.get('execution_s') or 0 for j in jobs),
                 'plan_id':status.get('plan_id'),'profile':profile,'model_errors':sum(e['kind']=='model_error' for e in trace)}
            rows.append(row);dump(out/'traces'/f'c{c}_{i}.json',{'row':row,'jobs':jobs,'events':trace})
            active-=1
            print('HTTP',c,i,'PASS' if success else 'FAIL',f'{end-begin:.1f}s',flush=True)
    await asyncio.gather(*(one(i) for i in range(n)));stop.set();await monitor_task
    wall=max(r['finished_offset_s'] for r in rows);lat=[r['task_latency_s'] for r in rows];http=[v for r in rows for v in r['http_latencies_s']];submits=[v for r in rows for v in r['submit_http_s']]
    ids={r['plan_id'] for r in rows};ledger=[r for r in Ledger().summary()['rows'] if r['run_id'] in ids];usage=[json.loads(r['usage_json']) for r in ledger if r['usage_json']]
    result={'concurrency':c,'observed_peak_clients':peak,'tasks':n,'successes':sum(r['success'] for r in rows),'task_p50_s':pct(lat,.5),'task_p95_s':pct(lat,.95),
            'http_p50_s':pct(http,.5),'http_p95_s':pct(http,.95),'submit_p95_s':pct(submits,.95),'throughput_tasks_s':n/wall,'wall_s':wall,
            'mean_queue_s':statistics.mean(r['queue_s'] for r in rows),'http_requests':len(http),'http_errors':sum(r['http_errors'] for r in rows),
            'model_errors':sum(r['model_errors'] for r in rows),'model_calls':len(ledger),'input_tokens':sum(u['prompt_tokens'] for u in usage),
            'output_tokens':sum(u['completion_tokens'] for u in usage),'cost_upper_cny':sum(r['charge'] if r['charge'] is not None else r['reserved'] for r in ledger),
            'unknown_requests':sum(r['status']!='settled' for r in ledger),'event_loop_lag_p95_s':pct(lags,.95),'profiles_mean_s':{k:statistics.mean(r['profile'][k] for r in rows) for k in rows[0]['profile']},'rows':rows}
    dump(out/f'c{c}.json',result);return result

async def main(args):
    out=ROOT/'results/v21'/args.name
    if out.exists():raise SystemExit('Refusing overwrite')
    out.mkdir();db=ROOT/'runtime/v21'/args.name/'http.db';app=create_app(db,workers=4,timeout=180)
    app.state.store.seed_orders([{'id':f'O{c}{i+10000}'} for c in (1,4,8) for i in range(args.requests) if i%3==2])
    dump(out/'registration.json',{'code_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'model':MODEL,'concurrency':[1,4,8],'tasks_per_level':args.requests,
        'transport':'real loopback TCP HTTP via uvicorn, official DeepSeek','workload_mix':'equal direct query / conditional model / two-turn confirmed cancellation model','input':'structured goals, not a natural-language accuracy test',
        'provider_slots':2,'workers':4,'queue_capacity':32,'poll_s':.2,'sqlite':'one shared database across every session','database_timing':'BEGIN IMMEDIATE execution includes acquisition wait and statement overhead, not pure lock wait. Other SQL/transaction exit measured separately; tools/context include nested DB time. Do not sum overlapping stages.'})
    config=uvicorn.Config(app,host='127.0.0.1',port=args.port,log_level='warning',access_log=False);server=uvicorn.Server(config);task=asyncio.create_task(server.serve());runs=[]
    try:
        for _ in range(200):
            if server.started:break
            if task.done():raise RuntimeError('Server failed to start')
            await asyncio.sleep(.05)
        async with httpx.AsyncClient(base_url=f'http://127.0.0.1:{args.port}',timeout=200,trust_env=False) as client:
            assert (await client.get('/health')).json()['mode']=='hybrid'
            for c in (1,4,8):runs.append(await level(client,app,c,args.requests,out))
    finally:server.should_exit=True;await task
    dump(out/'summary.json',{'runs':runs})
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--name',required=True);p.add_argument('--requests',type=int,default=3);p.add_argument('--port',type=int,default=8767);args=p.parse_args()
    if args.requests not in (3,9,30):raise SystemExit('Use 3-task connectivity / 9-task concurrency pilot / 30-task levels')
    asyncio.run(main(args))
