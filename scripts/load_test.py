"""Real HTTP + real DeepSeek complete-task load test. No mock latency substitution."""
import argparse
import json
import math
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import httpx

def percentile(values,q):
    ordered=sorted(values);return ordered[max(0,math.ceil(q*len(ordered))-1)] if ordered else None

def main():
    p=argparse.ArgumentParser();p.add_argument('--base-url',default='http://127.0.0.1:8000')
    p.add_argument('--concurrency',type=int,choices=[1,4],required=True);p.add_argument('--samples',type=int,default=30)
    p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    if args.output.exists(): raise SystemExit('Output exists; refusing overwrite')
    if args.samples<1: raise SystemExit('At least one sample required')
    def task(i):
        started=time.perf_counter();http_times=[]
        def request(client,path,body,headers=None):
            t=time.perf_counter();r=client.post(args.base_url+path,json=body,headers=headers);http_times.append(time.perf_counter()-t);r.raise_for_status();return r.json()
        try:
            with httpx.Client(timeout=240) as c:
                session=request(c,'/sessions',{'backend':'deepseek','variant':'full'})
                h={'Authorization':'Bearer '+session['session_token']};path='/sessions/'+session['session_id']+'/turn'
                r=request(c,path,{'message':'请将订单O100地址改为上海市模拟路88号。邮箱lin@example.test。','intent':{'email':'lin@example.test','order_id':'O100','address':'上海市模拟路88号'}},h)
                proposal=r['state']['execution_state']['proposal']
                if not proposal: return {'i':i,'success':False,'error':'no_proposal','latency_s':time.perf_counter()-started,'http_latencies_s':http_times}
                r=request(c,path,{'message':'确认','confirm_proposal_id':proposal['proposal_id']},h)
                trace_response=c.get(args.base_url+'/sessions/'+session['session_id']+'/trace',headers=h)
                trace_response.raise_for_status();trace=trace_response.json()
                comm=[e['data'] for e in trace if e['kind']=='communication']
                usage=[e['data'] for e in trace if e['kind']=='model_usage']
                commits=[e for e in trace if e['kind']=='business_commit']
                ok=(r['state']['task_state']['phase']=='completed' and
                    r['state']['execution_state']['checkpoint']['address']=='上海市模拟路88号' and
                    len(commits)==1 and len(comm)>=2 and all(x['valid'] for x in comm) and
                    comm[-1]['reply']['status']=='completed')
                if i==0:
                    trace_path=args.output.with_suffix('.example.jsonl')
                    trace_path.parent.mkdir(parents=True,exist_ok=True)
                    trace_path.write_text('\n'.join(json.dumps(e,ensure_ascii=False) for e in trace)+'\n',encoding='utf-8')
                return {'i':i,'success':ok,'session_id':session['session_id'],'latency_s':time.perf_counter()-started,
                        'http_latencies_s':http_times,'tokens':sum(u['usage']['total_tokens'] for u in usage),
                        'cost_upper_cny':sum(u['cost_upper_cny'] for u in usage),'model_calls':len(usage),
                        'business_writes':len(commits)}
        except Exception as exc:
            return {'i':i,'success':False,'error':type(exc).__name__,'latency_s':time.perf_counter()-started,'http_latencies_s':http_times}
    start=time.perf_counter()
    with ThreadPoolExecutor(args.concurrency) as pool: rows=list(pool.map(task,range(args.samples)))
    elapsed=time.perf_counter()-start;success=[r['latency_s'] for r in rows if r['success']]
    report={'backend':'real_deepseek_via_fastapi','concurrency':args.concurrency,'samples':len(rows),'completed':len(success),
            'success_rate':len(success)/len(rows),'complete_successful_task_p50_s':percentile(success,.5),
            'complete_successful_task_p95_s':percentile(success,.95),'successful_tasks_per_second':len(success)/elapsed,
            'request_or_task_error_rate':1-len(success)/len(rows),'wall_time_s':elapsed,'runs':rows,
            'mean_tokens':sum(r.get('tokens',0) for r in rows)/len(rows),
            'cost_upper_cny':sum(r.get('cost_upper_cny',0) for r in rows),
            'mean_cost_upper_cny':sum(r.get('cost_upper_cny',0) for r in rows)/len(rows),
            'latency_definition':'create session + proposal turn + confirm turn + verification trace HTTP; no human wait; completed tasks only',
            'warning':'P95 unstable for small samples. Repeated load runs are not independent evaluation tasks.'}
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k!='runs'},ensure_ascii=False,indent=2))

if __name__=='__main__': main()
