"""Independent declarative state oracle, disjointness, input and label audit.

This oracle does not call Engine or BusinessHarness. The fixed simulated policy
is transcribed here to catch label/generator/executor disagreements before any
model training or final-test predictions are inspected.
"""
import copy
import json
from datetime import date
from .common import DATA,RESULTS,read_jsonl,dump,sha,json_text
from .verifier import structure_fingerprint

def oracle(case):
    orders={o['id']:{'status':'pending','address':'','edit_count':0,'version':1,**o} for o in case['orders']}
    states={oid:{k:o[k] for k in ('status','address','edit_count','version')} for oid,o in orders.items()}
    goals=case['gold']['goals'];statuses={};actions={};returns=[];writes=0
    missing=bool(case['gold'].get('missing_fields'))
    for g in goals:
        c=g.get('condition',{});deps=set(g.get('depends_on',[]))
        if c.get('after_node'):deps.add(c['after_node'])
        branch=bool(c.get('after_node'))
        branch_ok=branch and statuses[c['after_node']]==c['after_status']
        o=orders[g['order_id']];s=states[g['order_id']];a=g['action']
        if missing:status='pending'
        elif any(statuses[d] != 'completed' for d in deps) and not branch_ok:status='skipped'
        elif c.get('status') and s['status']!=c['status']:status='skipped'
        elif branch and not branch_ok:status='skipped'
        elif a in ('query','return_consultation'):status='completed'
        else:
            category=o.get('product_id','P100');value=o.get('value',299)
            if a=='change_address':allowed=s['status']=='pending' and s['edit_count']<1 and o.get('region','CN')=='CN' and category=='P100' and value<5000
            elif a=='cancel_order':allowed=s['status']=='pending' and category!='P300' and value<10000
            else:allowed=(s['status']=='delivered' and category=='P100' and o.get('delivered_at') is not None
                          and 0<=(date(2026,12,6)-date.fromisoformat(o['delivered_at'])).days<=14)
            if not allowed:status='skipped' if c.get('policy_allowed') else 'refused'
            else:
                status='completed';writes+=1;s['version']+=1
                if a=='change_address':s['address']=g['address'];s['edit_count']+=1
                elif a=='cancel_order':s['status']='cancelled'
                else:returns.append({'order_id':g['order_id'],'reason':g['reason'],'status':'requested'})
        statuses[g['id']]=status;actions[json_text([g['order_id'],g['action']])]=status
    overall='clarification' if missing else 'refused' if all(s=='refused' for s in statuses.values()) else 'completed'
    return {'orders':states,'returns':sorted(returns,key=lambda r:r['order_id']),'actions':actions,'status':overall,'writes':writes}

def main():
    manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf-8'))
    counts={};issues=[];all_fingerprints={};template_groups={}
    for split in ('sft','grpo','dev','test'):
        path=DATA/(split+'.jsonl');assert sha(path)==manifest['files'][path.name]
        rows=read_jsonl(path);counts[split]=len(rows)
        all_fingerprints[split]={structure_fingerprint(c['gold']) for c in rows}
        template_groups[split]={c['template_family'] for c in rows}
        for c in rows:
            if oracle(c)!=c['expected']:issues.append({'id':c['id'],'expected':c['expected'],'independent':oracle(c)})
    for a,b in (('sft','dev'),('sft','test'),('grpo','dev'),('grpo','test'),('dev','test')):
        assert not all_fingerprints[a]&all_fingerprints[b]
        assert not template_groups[a]&template_groups[b]
    dump(RESULTS/'data_audit.json',{'counts':counts,'independent_oracle_disagreements':issues,
                                  'graph_and_surface_split_overlap':0,'manifest_sha256':sha(DATA/'manifest.json')})
    print('Independent oracle audit:',sum(counts.values()),'cases;',len(issues),'disagreements')
    if issues:raise SystemExit('Label audit failed; inspect development/generator logic before any training')

if __name__=='__main__':main()
