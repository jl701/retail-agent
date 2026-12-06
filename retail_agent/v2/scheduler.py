"""Bounded single-process scheduler: FIFO per session, concurrent across sessions."""
from __future__ import annotations
import asyncio
import threading
import time
import uuid
from collections import defaultdict,deque
from dataclasses import dataclass,field
from ..store import DomainError

@dataclass
class Job:
    id:str
    session_id:str
    payload:dict
    submitted:float=field(default_factory=time.perf_counter)
    started:float|None=None
    finished:float|None=None
    status:str='queued'
    result:dict|None=None
    error:str|None=None
    cancel:threading.Event=field(default_factory=threading.Event)
    def public(self):
        return {'id':self.id,'session_id':self.session_id,'status':self.status,'result':self.result,'error':self.error,
                'queue_s':None if self.started is None else self.started-self.submitted,
                'execution_s':None if self.finished is None or self.started is None else self.finished-self.started,
                'task_latency_s':None if self.finished is None else self.finished-self.submitted}

class Scheduler:
    def __init__(self,runner,workers=4,capacity=32,per_session=4,timeout=120):
        self.runner=runner;self.worker_count=workers;self.capacity=capacity;self.per_session=per_session;self.timeout=timeout
        self.jobs={};self.queues=defaultdict(deque);self.ready=asyncio.Queue();self.busy=set();self.workers=[];self.closed=False
        self.active=0;self.peak_active=0
    async def start(self):
        if not self.workers:self.workers=[asyncio.create_task(self.worker()) for _ in range(self.worker_count)]
    def submit(self,session_id,payload):
        if self.closed:raise DomainError('SERVICE_STOPPING')
        unfinished=[j for j in self.jobs.values() if j.finished is None]
        if len(unfinished)>=self.capacity or sum(j.session_id==session_id for j in unfinished)>=self.per_session:
            raise DomainError('QUEUE_FULL')
        # Retain a bounded status cache. Durable business plans and traces live in SQLite.
        if len(self.jobs)>=512:
            for jid in list(self.jobs):
                if self.jobs[jid].finished is not None:del self.jobs[jid]
                if len(self.jobs)<256:break
        job=Job(uuid.uuid4().hex,session_id,payload);self.jobs[job.id]=job;self.queues[session_id].append(job)
        if session_id not in self.busy:self.busy.add(session_id);self.ready.put_nowait(session_id)
        return job
    def cancel_job(self,jid):
        if jid not in self.jobs:raise DomainError('JOB_NOT_FOUND')
        job=self.jobs[jid]
        if job.finished is not None:return job.public()
        job.cancel.set()
        if job.status=='queued':job.status='cancelled';job.finished=time.perf_counter()
        else:job.status='cancelling'
        return job.public()
    async def worker(self):
        while True:
            sid=await self.ready.get()
            if sid is None:self.ready.task_done();return
            queue=self.queues[sid];job=queue.popleft()
            if job.finished is None:
                job.started=time.perf_counter();job.status='running';self.active+=1;self.peak_active=max(self.peak_active,self.active)
                operation=asyncio.create_task(self.runner(job));timed_out=False
                try:
                    try:job.result=await asyncio.wait_for(asyncio.shield(operation),self.timeout)
                    except asyncio.TimeoutError:
                        # Cooperative boundary: await in-flight model/transaction outcome, never orphan a write.
                        timed_out=True;job.cancel.set();job.result=await operation
                    job.status='timed_out' if timed_out else ('cancelled' if job.cancel.is_set() else 'completed')
                except BaseException as exc:
                    job.error=getattr(exc,'code',type(exc).__name__);job.status='cancelled' if job.cancel.is_set() else 'failed'
                finally:job.finished=time.perf_counter();self.active-=1
            if queue:self.ready.put_nowait(sid)
            else:self.busy.discard(sid);del self.queues[sid]
            self.ready.task_done()
    async def drain(self):await self.ready.join()
    async def close(self):
        self.closed=True
        for job in list(self.jobs.values()):
            if job.finished is None:self.cancel_job(job.id)
        await self.drain()
        for _ in self.workers:self.ready.put_nowait(None)
        await asyncio.gather(*self.workers);self.workers=[]
