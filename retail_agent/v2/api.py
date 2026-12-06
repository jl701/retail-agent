"""V2 asynchronous local demo API. Simulation identity is not production authentication."""
from __future__ import annotations
import json
import asyncio
import secrets
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI,Header,HTTPException
from fastapi.responses import HTMLResponse
from pydantic import Field
from .schema import Strict,Request
from .business import BusinessStore
from .planning import build_plan
from .engine import Engine
from .agent import prepare_request,run_engine
from .scheduler import Scheduler
from .transport import AsyncDeepSeek
from .profiling import sql_profile,aggregate
from ..provider import Ledger,ROOT
from ..store import DomainError

class Turn(Strict):
    request:Request|None=None
    confirm_ids:list[str]=Field(default_factory=list,max_length=12)
    resume:bool=False
class SessionArgs(Strict):
    email:str=Field(default='lin@example.test',max_length=100)

def create_app(db_path=None,variant='hybrid',transport=None,workers=4,timeout=120,capacity=32):
    store=BusinessStore(db_path or ROOT/'runtime'/'v2-service.db')
    with store.connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY,token TEXT,email TEXT,plan_id TEXT)')
        empty=db.execute('SELECT COUNT(*) FROM orders').fetchone()[0]==0
    if empty:store.seed_orders([{'id':'O100'},{'id':'O200','status':'shipped'},{'id':'O300','status':'delivered','delivered_at':'2026-12-01'},{'id':'O400','product_id':'P200'}])
    owned_transport=transport is None;provider=transport or AsyncDeepSeek()
    def session(sid,token):
        with store.connect() as db:row=db.execute('SELECT * FROM sessions WHERE id=?',(sid,)).fetchone()
        if not row or not token or not secrets.compare_digest(row['token'],token):raise HTTPException(403,'SESSION_FORBIDDEN')
        return dict(row)
    async def execute_job(job):
        with store.connect() as db:s=dict(db.execute('SELECT * FROM sessions WHERE id=?',(job.session_id,)).fetchone())
        turn=Turn.model_validate(job.payload)
        if turn.request:
            if turn.confirm_ids or turn.resume:raise DomainError('AMBIGUOUS_TURN')
            if turn.request.email and turn.request.email!=s['email']:raise DomainError('SESSION_IDENTITY_MISMATCH')
            if s['plan_id']:Engine(store,store.plan(s['plan_id'])).invalidate()
            rid=uuid.uuid4().hex
            request=turn.request.model_copy(update={'email':s['email'],'confirmed_ids':[]})
            request=await prepare_request(request,provider,lambda k,v:store.event(rid,k,v),rid)
            plan=build_plan(request,job.session_id,rid)
            engine=Engine(store,plan,job.cancel)
            with store.connect() as db:db.execute('UPDATE sessions SET plan_id=? WHERE id=?',(plan['id'],job.session_id))
        else:
            if not s['plan_id']:raise DomainError('PLAN_REQUIRED')
            engine=Engine(store,store.plan(s['plan_id']),job.cancel)
            if turn.confirm_ids:engine.confirm(turn.confirm_ids)
            elif not turn.resume:raise DomainError('TURN_REQUIRED')
            for n in engine.plan['nodes']:
                if n['status']=='running':
                    # Interrupted read can repeat; interrupted write is reconciled through its original intent.
                    h=engine.harness(engine.goals[n['goal_id']]);state=h.state()
                    if n['kind']=='action' and state.get('authorization'):
                        recovered=h.recover();engine.event('restart_recovery',{'node_id':n['id'],'result':recovered})
                        n['status']='completed' if h.state()['phase']=='completed' else 'failed'
                        if n['status']=='completed':n['result']=h.state()['checkpoint']
                    else:n['status']='pending'
        result=await run_engine(engine,variant,provider)
        result['cancellation_requested']=job.cancel.is_set()
        # Completed actions remain explicitly visible even when cancellation arrives after a commit.
        return result
    async def runner(job):
        samples=[];token=sql_profile.set(samples)
        try:
            result=await execute_job(job)
            result['database_profile']=aggregate(samples)
            result['database_profile']['statement_count']=len(samples)
            return result
        finally:sql_profile.reset(token)
    scheduler=Scheduler(runner,workers,capacity,timeout=timeout)
    @asynccontextmanager
    async def lifespan(app):
        await scheduler.start()
        yield
        await scheduler.close()
        if owned_transport:await provider.close()
    app=FastAPI(title='RetailAgent V2',lifespan=lifespan)
    app.state.scheduler=scheduler;app.state.store=store;app.state.provider=provider
    @app.get('/health')
    def health():return {'status':'ok','version':'v2.1','mode':variant,'simulation':True}
    @app.get('/',response_class=HTMLResponse)
    def demo():return Path(__file__).with_name('demo.html').read_text(encoding='utf-8')
    @app.post('/sessions')
    def new_session(args:SessionArgs):
        sid=uuid.uuid4().hex;token=secrets.token_urlsafe(32)
        with store.connect() as db:db.execute('INSERT INTO sessions VALUES (?,?,?,NULL)',(sid,token,args.email))
        return {'session_id':sid,'token':token,'simulation':True}
    @app.post('/sessions/{sid}/jobs',status_code=202)
    async def submit(sid:str,turn:Turn,x_session_token:str|None=Header(default=None)):
        await asyncio.to_thread(session,sid,x_session_token)
        try:return scheduler.submit(sid,turn.model_dump()).public()
        except DomainError as e:raise HTTPException(429 if e.code=='QUEUE_FULL' else 409,e.code)
    @app.get('/sessions/{sid}/jobs/{jid}')
    async def job_status(sid:str,jid:str,x_session_token:str|None=Header(default=None)):
        await asyncio.to_thread(session,sid,x_session_token);j=scheduler.jobs.get(jid)
        if not j or j.session_id!=sid:raise HTTPException(404,'JOB_NOT_FOUND')
        return j.public()
    @app.post('/sessions/{sid}/jobs/{jid}/cancel')
    async def cancel(sid:str,jid:str,x_session_token:str|None=Header(default=None)):
        await asyncio.to_thread(session,sid,x_session_token);j=scheduler.jobs.get(jid)
        if not j or j.session_id!=sid:raise HTTPException(404,'JOB_NOT_FOUND')
        return scheduler.cancel_job(jid)
    @app.get('/sessions/{sid}/state')
    def state(sid:str,x_session_token:str|None=Header(default=None)):
        s=session(sid,x_session_token)
        return store.plan(s['plan_id']) if s['plan_id'] else {'status':'empty'}
    @app.get('/sessions/{sid}/trace')
    def trace(sid:str,x_session_token:str|None=Header(default=None)):
        s=session(sid,x_session_token)
        if not s['plan_id']:return []
        plan=store.plan(s['plan_id']);events=store.events(plan['id'])
        for g in plan['request']['goals']:events.extend(store.events(plan['id']+':'+g['id']))
        return sorted(events,key=lambda e:e['seq'])
    return app
