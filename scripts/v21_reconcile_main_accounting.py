"""Repair run-id collision attribution using immutable request IDs. No model rerun/regrading."""
import json,hashlib,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from retail_agent.provider import ROOT,Ledger
from v21_evaluate import summarize,dump

def main():
    source=ROOT/'results/v21/main_01';out=ROOT/'results/v21/main_01_accounting_corrected'
    if out.exists():raise SystemExit('Refusing overwrite correction evidence')
    raw=json.loads((source/'summary.json').read_text(encoding='utf-8'));reg=json.loads((source/'registration.json').read_text(encoding='utf-8'))
    ledger=Ledger().summary()['rows'];lo=reg['ledger_before']['requests'];hi=raw['ledger_after']['requests']
    allowed={r['request_id']:r for r in ledger[lo:hi]};all_ids=[];excluded=[];rows=[]
    for original in raw['rows']:
        path=source/'traces'/f'{original["variant"]}_{original["task_id"]}.json';trace=json.loads(path.read_text(encoding='utf-8'))
        ids=list(dict.fromkeys(e['data']['request_id'] for e in trace['events'] if e['kind'] in ('model_usage','model_error') and e['data'].get('request_id')))
        assert all(rid in allowed for rid in ids)
        extra=[rid for rid in original['request_ids'] if rid not in ids];assert all(rid not in allowed for rid in extra)
        selected=[allowed[rid] for rid in ids];usage=[json.loads(r['usage_json']) for r in selected if r['usage_json']]
        row={**original,'model_calls':len(selected),'input_tokens':sum(u['prompt_tokens'] for u in usage),'output_tokens':sum(u['completion_tokens'] for u in usage),
             'cost_upper_cny':sum(r['charge'] if r['charge'] is not None else r['reserved'] for r in selected),'unknown_requests':sum(r['status']!='settled' for r in selected),
             'request_ids':ids,'excluded_pre_batch_ids':extra,'raw_trace':str(path.relative_to(ROOT)),'raw_trace_sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
        rows.append(row);all_ids.extend(ids);excluded.extend(extra);dump(out/'rows'/f'{row["variant"]}_{row["task_id"]}.json',row)
    assert len(all_ids)==len(set(all_ids))==len(allowed) and set(all_ids)==set(allowed)
    result={'kind':'Accounting correction only: outcome/status/latency/inputs unchanged; no model rerun or selective regrading',
            'cause':'V2 and V2.1 both used main_01_<variant>_<case> run IDs; original summary selected all historical ledger rows with that run ID.',
            'method':'Select UUIDs emitted by each new trace and cross-check exact registration ledger interval; exclude historical UUIDs.',
            'source_code_commit':reg['code_commit'],'correction_script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'ledger_range':[lo,hi],'requests':len(allowed),'excluded_pre_batch_request_ids':excluded,'summary':summarize(rows),'rows':rows,
            'budget_note':'Global ledger and cumulative authorization never double counted; only per-arm attribution was contaminated.'}
    dump(out/'summary.json',result);print(json.dumps({'requests':len(allowed),'excluded_old_requests':len(excluded),'summary':result['summary']},ensure_ascii=False))
if __name__=='__main__':main()
