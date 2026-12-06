"""Switchable local planner, connected to unchanged V2.1 business contracts.

The original DeepSeek path remains available through the V2.1 environment.
Local planning grants no confirmations and performs no business writes.
"""
from __future__ import annotations
import asyncio
import threading
import json
from .common import RUNTIME,RESULTS,ROOT
from retail_agent.v2.schema import Request
from retail_agent.v2.planning import build_plan
from retail_agent.v2.engine import Engine
from retail_agent.store import DomainError

class InvalidLocalPlan(ValueError):
    def __init__(self,cause,trace):
        super().__init__(type(cause).__name__+': '+str(cause))
        self.planning_trace=trace

def visible_orders(store,email):
    # Server-side ownership filter: user text cannot grant access to another account.
    with store.connect() as db:
        rows=db.execute('''SELECT o.id,o.status,o.address,f.delivered_at FROM orders o
            JOIN customers c ON c.id=o.customer_id LEFT JOIN fulfillment f ON f.order_id=o.id
            WHERE c.email=? ORDER BY o.id''',(email,)).fetchall()
    if len(rows)>12:raise ValueError('Local planner demo supports at most 12 visible orders; select a scope explicitly')
    return [{k:v for k,v in dict(r).items() if v is not None} for r in rows]

class LocalPlanner:
    def __init__(self,backend='sft_grpo',adapter=None):
        if backend not in ('base','sft','sft_grpo','continued_sft'):raise ValueError('Unknown local backend')
        from .model import load
        names={'sft':'formal_sft','sft_grpo':'formal_grpo','continued_sft':'continued_sft'}
        lock=RESULTS/'selection_lock.json'
        selected=json.loads(lock.read_text(encoding='utf-8'))['adapters'] if lock.exists() else {}
        path=adapter or (None if backend=='base' else ROOT/selected[backend]['path'] if backend in selected else RUNTIME/'adapters'/names[backend])
        self.model,self.tokenizer=load(path)
        self.backend=backend;self._lock=threading.Lock()

    def plan(self,request,store):
        if request.goals or request.confirmed_ids:
            raise ValueError('Local planning input must contain raw user language, not supplied goals or confirmations')
        from .model import generate
        from .verifier import parse
        public={'email':request.email,'message':request.message,'history':request.history,
                'visible_orders':visible_orders(store,request.email)}
        with self._lock:prediction=generate(self.model,self.tokenizer,[{'input':public}])[0]
        trace={'backend':self.backend,'raw_model_output':prediction,'public_input':public}
        try:
            spec=parse(prediction['text'])
            planned=Request(email=request.email,message=request.message,history=request.history,**spec.model_dump())
            build_plan(planned,'planner_validation')
        except (ValueError,DomainError) as exc:
            raise InvalidLocalPlan(exc,trace) from exc
        return planned,trace

    async def plan_async(self,request,store):
        return await asyncio.to_thread(self.plan,request,store)

async def original_plan(request,provider,trace,run_id):
    # Lazy import preserves the existing Qwen-Agent dependencies/environment.
    from retail_agent.v2.agent import prepare_request
    return await prepare_request(request,provider,trace,run_id,'budget')

async def begin_local(planner,request,store,session_id):
    planned,trace=await planner.plan_async(request,store)
    engine=Engine(store,build_plan(planned,session_id))
    engine.event('local_planner',trace)
    result=await engine.workflow()
    # Caller must display proposals and explicitly confirm their exact IDs.
    return engine,result,trace
