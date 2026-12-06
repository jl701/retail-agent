"""Read-only evidence audit, except marking interrupted reservations unknown without refund."""
import collections,hashlib,json,subprocess,sys,types
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from retail_agent.provider import ROOT,Ledger
from v2_evaluate import summarize,dump

def main():
    out=ROOT/'results/v2';start=json.loads((out/'start_checkpoint.json').read_text(encoding='utf-8'));ledger=Ledger()
    interrupted=[]
    for r in ledger.summary()['rows']:
        if r['status']=='reserved' and r['run_id'].startswith('main_01_'):
            ledger.fail(r['request_id'],'execution_interrupted_auto_approval',0);interrupted.append(r['request_id'])
    current=ledger.summary();settled=sum(r['charge'] or 0 for r in current['rows']);unknown=sum(r['reserved'] for r in current['rows'] if r['charge'] is None)
    dump(out/'cost_ledger.json',{'total_cap_cny':50,'v1_start':start['starting_budget'],'settled_peak_estimate_cny':settled,'unknown_reserved_cny':unknown,
        'v2_incremental_conservative_cny':current['conservative_spend_cny']-start['starting_budget']['conservative_spend_cny'],
        'new_unknown_request_ids':interrupted,'account_invoice_balance':'Not available. This is the conservative authorized-budget ledger, not an official recharge balance.',**current})
    mismatches=[p for p,h in start['preserved_results_sha256'].items() if not (ROOT/p).is_file() or hashlib.sha256((ROOT/p).read_bytes()).hexdigest()!=h]
    dump(out/'v1_preservation_audit.json',{'base_commit':start['v1_commit'],'files_checked':len(start['preserved_results_sha256']),'mismatches':mismatches,'preserved':not mismatches})
    partial=out/'main_01';rows=[json.loads(p.read_text(encoding='utf-8')) for p in (partial/'rows').glob('*.json')]
    unfinished=[]
    for p in (ROOT/'runtime/v2/main_01').glob('*.db'):
        if not (partial/'rows'/f'{p.stem}.json').exists():
            from retail_agent.v2.business import BusinessStore
            s=BusinessStore(p)
            with s.connect() as db:
                events=[{**dict(r),'data':json.loads(r['data'])} for r in db.execute('SELECT * FROM events ORDER BY seq')]
                plans=[json.loads(r[0]) for r in db.execute('SELECT state FROM plans')]
            dump(partial/'interrupted'/f'{p.stem}.json',{'status':'interrupted_auto_approval','database':str(p.relative_to(ROOT)),'plans':plans,'events':events})
            unfinished.append(p.stem)
    dump(partial/'partial_summary.json',{'status':'blocked_not_complete','planned_runs':128,'completed_runs':len(rows),'completed_successes':sum(r['success'] for r in rows),'interrupted_started_runs':unfinished,
        'not_started_runs':128-len(rows)-len(unfinished),'completed_unique_tasks':len({r['task_id'] for r in rows}),'conditional_summary_of_completed_only':summarize(rows),
        'interpretation':'Do not call completed-only percentages the whole benchmark accuracy. No result exclusions or replacements; originals retained.'})
    # Original official environment preflight: load schemas/data only, no reset, user LLM or scoring.
    upstream=ROOT/'runtime/tau-bench-official';sys.path.insert(0,str(upstream));shim=types.ModuleType('litellm')
    def forbidden(**kw):raise AssertionError('No external calls in preflight')
    shim.completion=forbidden;sys.modules['litellm']=shim
    from tau_bench.envs.retail import MockRetailDomainEnv
    env=MockRetailDomainEnv(user_strategy='human',task_split='test',task_index=0)
    dirty=subprocess.check_output(['git','-C',str(upstream),'status','--porcelain'],text=True).strip()
    dump(out/'official_preflight.json',{'repository':'sierra-research/tau-bench','commit':subprocess.check_output(['git','-C',str(upstream),'rev-parse','HEAD'],text=True).strip(),'original_tools':len(env.tools_info),'test_tasks_available':len(env.tasks),'source_unmodified':not dirty,'data_load_succeeded':bool(env.data),'official_scored_tasks':0,'official_score':None,'status':'original environment loaded; model pilot blocked by unresolved telemetry approval','planned_task_indices':[0,1],'seed':10,'changed_tools_or_scoring':False})
    print({'v1_results_preserved':not mismatches,'budget':{k:v for k,v in current.items() if k!='rows'},'partial_completed':len(rows),'interrupted':unfinished,'official_scored_tasks':0})
if __name__=='__main__':main()
