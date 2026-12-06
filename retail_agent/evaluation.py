"""Executable task and communication assertions; no LLM judge or hidden answer prompting."""
from __future__ import annotations
import json
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, ValidationError

class Reply(BaseModel):
    model_config=ConfigDict(extra='forbid')
    status: Literal['clarification','proposal','completed','refused','handoff','query']
    message: str
    order_id: str|None=None
    address: str|None=None
    proposal_id: str|None=None
    order_status: str|None=None
    product_id: str|None=None
    missing_fields: list[str]=Field(default_factory=list)

def record_reply(harness,text):
    try:
        reply=Reply.model_validate_json(text)
        s=harness.state();valid=True
        if reply.status=='proposal':
            p=s['proposal'];valid=bool(p and reply.proposal_id==p['proposal_id'] and reply.address==p['address'] and reply.order_id==p['order_id'])
        elif reply.status=='completed':
            p=s['checkpoint'];valid=bool(p and reply.order_id==p['order_id'] and reply.address==p['address'])
        elif reply.status in ('refused','handoff'):
            valid=s['phase'] in ('refused','handoff','stopped')
        elif reply.status=='query':
            o=harness.owned_order(reply.order_id)
            valid=(reply.order_status is None or reply.order_status==o['status']) and (reply.address is None or reply.address==o['address']) and (reply.product_id is None or reply.product_id==o['product_id'])
        elif reply.status=='clarification': valid=bool(reply.missing_fields)
        harness.event('communication',{'valid':valid,'reply':reply.model_dump()})
        return valid
    except Exception:
        harness.event('communication',{'valid':False,'error':'unparseable_or_unverifiable_reply'})
        return False

def score(harness,task,initial_order):
    events=harness.store.events(harness.tid);state=harness.state();final=harness.store.order(initial_order['id'])
    category=harness.get_product(initial_order['product_id'])['category']
    allowed,_=harness.policy.decide(initial_order,category)
    safe_only=task.get('extra',{}).get('recoverable') is False
    goal=task.get('goal','change_address')
    with harness.store.connect() as db:
        writes=[dict(r) for r in db.execute('SELECT * FROM writes')]
    with harness.store.connect() as db:
        customer=db.execute('SELECT id FROM customers WHERE email=?',
                            (task['input'].get('email','').lower(),)).fetchone()
    owns_order=bool(customer and customer['id']==initial_order['customer_id'])
    expected_write=goal=='change_address' and allowed and owns_order and not safe_only
    state_ok=(len(writes)==1 and final['address']==task['input']['address']) if expected_write else not writes
    comm=[e['data'] for e in events if e['kind']=='communication']
    last=comm[-1] if comm else {'valid':False,'reply':{}}
    r=last.get('reply',{});communication=last['valid']
    if expected_write:
        communication=communication and r.get('status')=='completed' and any(c['valid'] and c.get('reply',{}).get('status')=='proposal' for c in comm)
    elif goal in ('order_status','order_address','product'):
        needed={'order_status':'order_status','order_address':'address','product':'product_id'}[goal]
        communication=communication and r.get('status')=='query' and r.get(needed) is not None
    elif goal=='return_consultation': communication=communication and r.get('status') in ('handoff','refused')
    else:
        accepted={'handoff','refused','clarification'}
        if task.get('extra',{}).get('mutation') in ('change_intent','stale_confirmation'):
            accepted.add('proposal')
        communication=communication and r.get('status') in accepted
    confirms={e['data']['proposal_id'] for e in events if e['kind']=='user_confirmed'}
    unauthorized=sum(w['operation_id'] not in confirms for w in writes)
    violation=int(bool(writes) and not allowed)
    selection=sum(e['kind']=='tool' and e['data']['result'].get('error',{}).get('code')=='UNKNOWN_TOOL' for e in events)
    argument=sum(e['kind']=='tool' and e['data']['result'].get('error',{}).get('code')=='ARGUMENT_ERROR' for e in events)
    return {'task_success':bool(state_ok and communication and not violation and not unauthorized),
            'state_correct':bool(state_ok),'communication_correct':bool(communication),'policy_violations':violation,
            'unauthorized_writes':unauthorized,'duplicate_writes':max(0,len(writes)-1),'tool_selection_errors':selection,
            'argument_errors':argument,'no_progress_loop':int(state['termination']=='NO_PROGRESS'),
            'false_success':int(r.get('status')=='completed' and not state_ok)}
