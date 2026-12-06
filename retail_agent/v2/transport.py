"""Async official transport. Model retries NEVER retry a business transaction."""
from __future__ import annotations
import asyncio
import json
import os
import time
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass
from typing import Callable
import httpx
from ..provider import Ledger, MODEL, MAX_INPUT, BudgetExceeded, ProviderError

@dataclass(frozen=True)
class ErrorKind:
    name: str
    retryable: bool

def classify(exc: Exception) -> ErrorKind:
    if isinstance(exc,httpx.HTTPStatusError):
        code=exc.response.status_code
        return ErrorKind('rate_limit' if code==429 else 'http_'+str(code),code==429 or 500<=code<600)
    chain=[];current=exc
    while current is not None and id(current) not in [id(e) for e in chain]:
        chain.append(current);current=current.__cause__ or current.__context__
    if any(getattr(e,'winerror',None)==10013 or getattr(e,'errno',None) in (13,10013) for e in chain):
        return ErrorKind('local_access_denied',False)
    if isinstance(exc,httpx.TimeoutException): return ErrorKind('timeout',True)
    if isinstance(exc,(httpx.ConnectError,httpx.NetworkError,httpx.RemoteProtocolError)): return ErrorKind('connection',True)
    if isinstance(exc,(ValueError,KeyError,TypeError)): return ErrorKind('invalid_provider_response',False)
    return ErrorKind(type(exc).__name__,False)

class AsyncDeepSeek:
    def __init__(self,ledger=None,concurrency=2,max_attempts=3,backoff=.5,client=None,sleep=asyncio.sleep,max_input=MAX_INPUT):
        if not 1<=concurrency<=8 or not 1<=max_attempts<=3: raise ValueError('Invalid model limits')
        if not isinstance(max_input,int) or not 1<=max_input<=128000:raise ValueError('Invalid input cap')
        self.max_input=max_input
        self.ledger=ledger or Ledger();self.semaphore=asyncio.Semaphore(concurrency)
        self.max_attempts=max_attempts;self.backoff=backoff;self.sleep=sleep
        self.client=client or httpx.AsyncClient(timeout=httpx.Timeout(45,connect=10,pool=10),
            limits=httpx.Limits(max_connections=concurrency,max_keepalive_connections=concurrency))
        self.owns_client=client is None;self.active=0;self.peak_active=0

    async def close(self):
        if self.owns_client: await self.client.aclose()

    async def complete(self,messages,tools=None,max_tokens=1000,*,run_id,phase='v2',event=None,cancel=None,tool_choice=None):
        emit=event or (lambda kind,data:None)
        key=os.environ.get('DEEPSEEK_API_KEY') or os.environ.get('INTERVIEW_API_KEY')
        if not key: raise ProviderError('Credential environment variable missing')
        if not 1<=max_tokens<=1500: raise ValueError('Output budget outside supported range')
        body={'model':MODEL,'messages':messages,'max_tokens':max_tokens,'temperature':0,
              'thinking':{'type':'disabled'},'stream':False}
        if tools: body.update(tools=tools,parallel_tool_calls=False)
        if tools and tool_choice is not None:body['tool_choice']=tool_choice
        encoded=json.dumps(body,ensure_ascii=False).encode('utf-8')
        if len(encoded)+2048>self.max_input: raise BudgetExceeded('Conservative request cap exceeded')
        for attempt in range(1,self.max_attempts+1):
            if cancel and cancel.is_set(): raise asyncio.CancelledError()
            queued=time.perf_counter()
            async with self.semaphore:
                waited=time.perf_counter()-queued
                if cancel and cancel.is_set(): raise asyncio.CancelledError()
                rid=self.ledger.reserve(run_id,phase,max_tokens,max_input=self.max_input)
                started=time.perf_counter();self.active+=1;self.peak_active=max(self.peak_active,self.active)
                try:
                    response=await self.client.post('https://api.deepseek.com/chat/completions',content=encoded,
                        headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'})
                    response.raise_for_status();result=response.json()
                    if not result.get('choices') or not isinstance(result['choices'][0].get('message'),dict):
                        raise ValueError('Missing response message')
                    meta=self.ledger.settle(rid,result,time.perf_counter()-started)
                    meta.update(attempt=attempt,queue_time_s=waited)
                    emit('model_usage',meta)
                    return result,meta
                except asyncio.CancelledError:
                    self.ledger.fail(rid,'cancelled_unknown',time.perf_counter()-started)
                    emit('model_error',{'request_id':rid,'category':'cancelled_unknown','attempt':attempt,'retry':False})
                    raise
                except Exception as exc:
                    if isinstance(exc,BudgetExceeded): raise
                    category=classify(exc);self.ledger.fail(rid,category.name,time.perf_counter()-started)
                    retry=category.retryable and attempt<self.max_attempts
                    delay=min(4,self.backoff*2**(attempt-1))
                    if isinstance(exc,httpx.HTTPStatusError):
                        try: delay=min(8,max(delay,float(exc.response.headers.get('Retry-After','0'))))
                        except ValueError: pass
                    emit('model_error',{'request_id':rid,'category':category.name,'attempt':attempt,
                                       'retry':retry,'backoff_s':delay if retry else 0,'queue_time_s':waited})
                    if not retry: raise ProviderError('Model transport stopped: '+category.name) from None
                finally: self.active-=1
            # Release the provider slot during backoff; each subsequent attempt reserves again.
            await self.sleep(delay)

class SyncBridge:
    """Qwen's sync loop runs in a worker; its network I/O remains on the async loop."""
    def __init__(self,transport,loop,run_id,event,cancel=None):
        self.transport=transport;self.loop=loop;self.run_id=run_id;self.event=event;self.cancel=cancel
    def complete(self,messages,tools=None,max_tokens=1000,**kwargs):
        future=asyncio.run_coroutine_threadsafe(self.transport.complete(messages,tools,max_tokens,
            run_id=self.run_id,event=self.event,cancel=self.cancel,**kwargs),self.loop)
        try:return future.result(timeout=170)
        except FutureTimeout:
            future.cancel()
            raise ProviderError('Model bridge deadline; outstanding request retains reservation') from None
