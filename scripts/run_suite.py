"""Execute the preregistered final groups, retaining failures and the shared ledger."""
from __future__ import annotations
import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from retail_agent.provider import Ledger

def main():
    p=argparse.ArgumentParser();p.add_argument('--plan',type=Path,default=ROOT/'config/evaluation_plan.json')
    p.add_argument('--groups-in-parallel',type=int,choices=[1,2,3],default=3)
    args=p.parse_args();plan=json.loads(args.plan.read_text(encoding='utf-8'))
    logs=ROOT/'results/suite-logs';logs.mkdir(parents=True,exist_ok=True)
    def run(job):
        if Ledger().summary()['remaining_cny']<1:
            return {**job,'status':'budget_stop','returncode':None}
        target=ROOT/'results/live'/job['label']/'summary.json'
        if target.exists(): return {**job,'status':'already_recorded','returncode':0}
        command=[sys.executable,str(ROOT/'scripts/live_experiments.py'),'--phase','final',
                 '--variant',job['variant'],'--limit','40','--workers','4','--run-label',job['label'],'--resume']
        log=logs/(job['label']+'.log')
        if log.exists(): raise RuntimeError('Log already exists without completed result: '+job['label'])
        print(json.dumps({'starting':job['label']}),flush=True)
        with log.open('w',encoding='utf-8') as output:
            done=subprocess.run(command,cwd=ROOT,stdout=output,stderr=subprocess.STDOUT)
        return {**job,'status':'completed' if done.returncode==0 else 'failed','returncode':done.returncode}
    records=[]
    with ThreadPoolExecutor(args.groups_in_parallel) as pool:
        futures=[pool.submit(run,job) for job in plan['jobs']]
        for future in as_completed(futures):
            record=future.result();records.append(record)
            print(json.dumps(record),flush=True)
            (ROOT/'results/suite_status.json').write_text(json.dumps(records,indent=2),encoding='utf-8')

if __name__=='__main__': main()
