"""Local FastAPI service. Capability tokens isolate sessions; run one worker for this MVP."""
from __future__ import annotations
import hashlib
import json
import importlib.util
import secrets
import threading
import uuid
from pathlib import Path
from typing import Literal
from fastapi import FastAPI, HTTPException, Header
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from .store import Store, DomainError
from .harness import Harness
from .agent import run_agent, run_workflow
from .provider import ProviderError,DeepSeek

ROOT=Path(__file__).resolve().parents[1]

class Create(BaseModel):
    model_config=ConfigDict(extra='forbid')
    backend: Literal['deepseek','offline_workflow']='deepseek'
    variant: Literal['baseline','workflow','adaptive_only','recovery_only','full']='full'

class Turn(BaseModel):
    model_config=ConfigDict(extra='forbid')
    message: str=Field(min_length=1,max_length=1500)
    intent: dict[str,str]|None=None
    confirm_proposal_id: str|None=None

VARIANTS={'baseline':('single',False),'workflow':('full',True),'adaptive_only':('adaptive',False),
          'recovery_only':('single',True),'full':('adaptive',True)}

def create_app(root=None):
    root=Path(root or ROOT/'runtime'/'sessions');root.mkdir(parents=True,exist_ok=True)
    catalog=Store(root/'catalog.db')
    with catalog.connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY,token_hash TEXT,backend TEXT,variant TEXT)')
    app=FastAPI(title='RetailAgent · 本地模拟售后',version='0.1.0')
    locks={};lock_guard=threading.Lock()

    def access(sid,authorization):
        with catalog.connect() as db: row=db.execute('SELECT * FROM sessions WHERE id=?',(sid,)).fetchone()
        supplied=hashlib.sha256((authorization or '').removeprefix('Bearer ').encode()).hexdigest()
        if not row or not secrets.compare_digest(supplied,row['token_hash']): raise HTTPException(404,'Session not found')
        with lock_guard: lock=locks.setdefault(sid,threading.Lock())
        store=Store(root/(sid+'.db'))
        retrieval,recovery=VARIANTS[row['variant']]
        if row['backend']=='offline_workflow': retrieval='full'
        return Harness(store,sid,retrieval=retrieval,recovery=recovery),dict(row),lock

    @app.get('/')
    def ui(): return FileResponse(ROOT/'web'/'index.html')

    @app.get('/health')
    def health():
        probe=ROOT/'results'/'api_probe.json'
        try:
            receipt=json.loads(probe.read_text(encoding='utf-8'))
        except (OSError,ValueError):
            receipt={}
        return {'status':'ok','business':'synthetic',
                'real_model_verified':receipt.get('reply')=='READY',
                'last_model_probe_at':receipt.get('verified_at'),
                'qwen_agent_available':importlib.util.find_spec('qwen_agent') is not None}

    @app.post('/sessions')
    def create(body:Create):
        sid=uuid.uuid4().hex;token=secrets.token_urlsafe(32)
        store=Store(root/(sid+'.db'));store.seed();store.new_task(sid)
        with catalog.connect() as db:
            db.execute('INSERT INTO sessions VALUES (?,?,?,?)',(sid,hashlib.sha256(token.encode()).hexdigest(),body.backend,body.variant))
        return {'session_id':sid,'session_token':token,'backend':body.backend,'variant':body.variant}

    @app.post('/sessions/{sid}/turn')
    def turn(sid:str,body:Turn,authorization:str|None=Header(default=None)):
        h,config,lock=access(sid,authorization)
        if not lock.acquire(blocking=False): raise HTTPException(409,'Session is already processing')
        try:
            h.user_turn(body.message,body.intent,body.confirm_proposal_id)
            if config['backend']=='offline_workflow': answer=run_workflow(h)
            elif config['variant']=='workflow': answer=run_workflow(h,DeepSeek(run_id=h.tid,phase='service'))
            else: answer=run_agent(h)
            return {'answer':answer,'state':h.context(),'backend':config['backend']}
        except DomainError as exc: raise HTTPException(409,detail={'code':exc.code}) from None
        except ProviderError as exc: raise HTTPException(503,str(exc)) from None
        finally: lock.release()

    @app.post('/sessions/{sid}/recover')
    def recover(sid:str,authorization:str|None=Header(default=None)):
        h,config,lock=access(sid,authorization)
        with lock: return h.recover()

    @app.get('/sessions/{sid}')
    def state(sid:str,authorization:str|None=Header(default=None)):
        h,config,lock=access(sid,authorization)
        return {'state':h.context(),'backend':config['backend'],'variant':config['variant']}

    @app.get('/sessions/{sid}/trace')
    def trace(sid:str,authorization:str|None=Header(default=None)):
        h,config,lock=access(sid,authorization)
        return h.store.events(sid)

    return app

app=create_app()
