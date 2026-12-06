import asyncio,json
import httpx,pytest
from retail_agent.provider import Ledger,ProviderError
from retail_agent.v2.transport import AsyncDeepSeek,classify

def response():
    return {'choices':[{'message':{'role':'assistant','content':'ready'}}],
            'model':'deepseek-flash','usage':{'prompt_tokens':12,'completion_tokens':2,'total_tokens':14}}

def test_retry_has_individual_reservations_and_releases_slot(tmp_path,monkeypatch):
    monkeypatch.setenv('DEEPSEEK_API_KEY','test-key-never-sent')
    async def check():
        calls=[];sleeps=[]
        async def handler(request):
            calls.append(request)
            return httpx.Response(429,headers={'Retry-After':'0'}) if len(calls)==1 else httpx.Response(200,json=response())
        async def sleep(delay): sleeps.append(delay)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            t=AsyncDeepSeek(Ledger(tmp_path/'usage.db'),client=client,sleep=sleep)
            _,meta=await t.complete([{'role':'user','content':'test'}],run_id='retry')
            rows=t.ledger.summary()['rows']
            assert len(rows)==2 and rows[0]['status']=='unknown' and rows[1]['status']=='settled'
            assert sleeps==[.5] and meta['attempt']==2 and t.active==0
    asyncio.run(check())

def test_auth_error_does_not_retry(tmp_path,monkeypatch):
    monkeypatch.setenv('DEEPSEEK_API_KEY','test-key-never-sent')
    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r:httpx.Response(401))) as client:
            t=AsyncDeepSeek(Ledger(tmp_path/'usage.db'),client=client)
            with pytest.raises(ProviderError,match='http_401'): await t.complete([],run_id='auth')
            assert t.ledger.summary()['requests']==1
    asyncio.run(check())

def test_concurrent_network_limit_and_budget(tmp_path,monkeypatch):
    monkeypatch.setenv('DEEPSEEK_API_KEY','test-key-never-sent')
    async def check():
        active=peak=0
        async def handler(request):
            nonlocal active,peak
            active+=1;peak=max(peak,active);await asyncio.sleep(.01);active-=1
            return httpx.Response(200,json=response())
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            t=AsyncDeepSeek(Ledger(tmp_path/'usage.db'),concurrency=2,client=client)
            await asyncio.gather(*(t.complete([],run_id=str(i)) for i in range(8)))
            assert peak==2 and t.ledger.summary()['unsettled']==0
    asyncio.run(check())

def test_local_access_denied_is_not_retried():
    e=PermissionError(13,'blocked');outer=httpx.ConnectError('masked');outer.__cause__=e
    assert classify(outer).name=='local_access_denied' and not classify(outer).retryable

def test_cancelled_inflight_model_attempt_keeps_full_reservation(tmp_path,monkeypatch):
    monkeypatch.setenv('DEEPSEEK_API_KEY','test-key-never-sent')
    async def run():
        entered=asyncio.Event()
        async def handler(request):entered.set();await asyncio.Event().wait()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider=AsyncDeepSeek(Ledger(tmp_path/'cancel.db'),client=client)
            task=asyncio.create_task(provider.complete([],run_id='cancel'));await entered.wait();task.cancel()
            with pytest.raises(asyncio.CancelledError):await task
            rows=provider.ledger.summary()['rows']
            assert len(rows)==1 and rows[0]['status']=='unknown' and rows[0]['charge'] is None
            assert provider.ledger.summary()['conservative_spend_cny']==rows[0]['reserved']
    asyncio.run(run())
