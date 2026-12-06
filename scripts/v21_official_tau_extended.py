"""Rerun both cap-blocked official tasks with an explicit larger reservation, not truncation."""
import asyncio,hashlib,json,subprocess,sys,types
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from retail_agent.provider import ROOT,MODEL,Ledger
from retail_agent.v2.transport import AsyncDeepSeek,SyncBridge
from v2_official_tau import COMMIT,UPSTREAM,run_task,dump

async def main():
    out=ROOT/'results/v21/official_tau_02'
    if out.exists():raise SystemExit('Refusing overwrite')
    out.mkdir()
    assert subprocess.check_output(['git','-C',str(UPSTREAM),'rev-parse','HEAD'],text=True).strip()==COMMIT
    assert not subprocess.check_output(['git','-C',str(UPSTREAM),'status','--porcelain'],text=True).strip()
    start=Ledger().summary();cap=min(50,start['conservative_spend_cny']+3)
    files={str(p.relative_to(UPSTREAM)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (UPSTREAM/'tau_bench').rglob('*') if p.is_file() and '__pycache__' not in str(p)}
    dump(out/'registration.json',{'code_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'upstream_commit':COMMIT,'indices':[0,1],'split':'test','repetitions':1,'seed':10,'model':MODEL,
         'previous_batch':'official_tau_01: both tasks stopped at local input cap, all records retained','exposure':'same two official tasks have partial prior traces; this is a complete integration rerun, not two new independent tasks',
         'user':'original llm simulator, DeepSeek','agent':'native Qwen-Agent; original tools/policy','scoring':'original env done/reward, unchanged','transport':'same completion adapter','files':files,
         'max_combined_calls':60,'utf8_request_upper_bound':96000,'per_attempt_reservation_input_tokens':96000,'cumulative_batch_ceiling_cny':cap,'global_authorization_cny':50,
         'limitation':'2-task integration sample, not a leaderboard or V2 DAG score; no official task/tool/user/scorer modifications'})
    sys.path.insert(0,str(UPSTREAM));shim=types.ModuleType('litellm');shim.completion=lambda **kw:None;sys.modules['litellm']=shim
    provider=AsyncDeepSeek(ledger=Ledger(limit=cap),concurrency=1,max_input=96000);rows=[]
    try:
        for index in (0,1):
            rid=f'v21_official_tau_02_{index}';bridge=SyncBridge(provider,asyncio.get_running_loop(),rid,lambda k,v:None)
            row=await asyncio.to_thread(run_task,index,bridge,out)
            ledger=[r for r in provider.ledger.summary()['rows'] if r['run_id']==rid];usage=[json.loads(r['usage_json']) for r in ledger if r['usage_json']]
            row['attempted_loop_calls']=row.pop('model_calls');row['model_calls']=len(ledger)
            row.update(input_tokens=sum(u['prompt_tokens'] for u in usage),output_tokens=sum(u['completion_tokens'] for u in usage),cost_upper_cny=sum(r['charge'] if r['charge'] is not None else r['reserved'] for r in ledger),unknown_requests=sum(r['status']!='settled' for r in ledger));rows.append(row)
    finally:await provider.close()
    dump(out/'summary.json',{'rows':rows,'successes':sum(r['success'] for r in rows),'completed_and_scored':sum(r['done'] for r in rows),'attempted_tasks':2,'cost_upper_cny':sum(r['cost_upper_cny'] for r in rows)})
if __name__=='__main__':asyncio.run(main())
