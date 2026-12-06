import asyncio
import time
import pytest
from fastapi.testclient import TestClient
from retail_agent.v2.scheduler import Scheduler
from retail_agent.v2.api import create_app
from retail_agent.store import DomainError

def test_fifo_per_session_and_concurrent_sessions():
    async def run():
        active=set();order=[]
        async def runner(j):
            assert j.session_id not in active
            active.add(j.session_id);order.append(j.payload['i']);await asyncio.sleep(.015);active.remove(j.session_id)
            return {'ok':True}
        s=Scheduler(runner,workers=4);await s.start()
        jobs=[s.submit('A',{'i':i}) for i in range(3)]+[s.submit('B',{'i':3})]
        await s.drain();assert order.index(0)<order.index(1)<order.index(2) and s.peak_active==2
        assert all(j.status=='completed' for j in jobs);await s.close()
    asyncio.run(run())

def test_backpressure_and_queued_cancel():
    async def run():
        gate=asyncio.Event();calls=[]
        async def runner(j):calls.append(j.id);await gate.wait();return {}
        s=Scheduler(runner,capacity=2,per_session=2);await s.start()
        a=s.submit('A',{});b=s.submit('A',{})
        with pytest.raises(DomainError,match='QUEUE_FULL'):s.submit('B',{})
        s.cancel_job(b.id);gate.set();await s.drain()
        assert b.status=='cancelled' and b.id not in calls;await s.close()
    asyncio.run(run())

def test_timeout_waits_for_safe_boundary_and_preserves_commit_result():
    async def run():
        async def runner(j):
            await asyncio.sleep(.02)
            assert j.cancel.is_set()
            return {'committed_before_cancel':True}
        s=Scheduler(runner,timeout=.005);await s.start();j=s.submit('A',{});await s.drain()
        assert j.status=='timed_out' and j.result['committed_before_cancel'] and j.public()['execution_s']>=.02
        await s.close()
    asyncio.run(run())

def test_http_inprocess_end_to_end_and_session_isolation(tmp_path):
    app=create_app(tmp_path/'api.db',variant='workflow')
    with TestClient(app) as c:
        session=c.post('/sessions',json={}).json();sid=session['session_id'];headers={'X-Session-Token':session['token']}
        assert c.get(f'/sessions/{sid}/state').status_code==403
        def turn(payload):
            r=c.post(f'/sessions/{sid}/jobs',json=payload,headers=headers);assert r.status_code==202;jid=r.json()['id']
            for _ in range(200):
                j=c.get(f'/sessions/{sid}/jobs/{jid}',headers=headers).json()
                if j['status'] not in ('running','queued'):return j
                time.sleep(.005)
            raise AssertionError('job not complete')
        a=turn({'request':{'message':'Cancel this order','goals':[{'id':'cancel','action':'cancel_order','order_id':'O100'}]}})
        assert a['result']['status']=='awaiting_confirmation'
        b=turn({'confirm_ids':[a['result']['proposals'][0]['proposal_id']]})
        assert b['result']['results'][0]['status']=='completed'
        assert app.state.store.order('O100')['status']=='cancelled'
        trace=c.get(f'/sessions/{sid}/trace',headers=headers).json()
        assert any(e['kind']=='business_commit' for e in trace)
        assert c.get('/').status_code==200

def test_timeout_after_real_commit_drains_and_reports_completed_write(tmp_path,monkeypatch):
    from retail_agent.v2.business import BusinessStore,BusinessHarness
    from retail_agent.v2.schema import Request,Goal
    from retail_agent.v2.engine import Engine
    from retail_agent.v2.planning import build_plan
    original=BusinessHarness.submit_action
    def slow_return(self,proposal_id):
        result=original(self,proposal_id)
        assert self.cancel.wait(1), 'test expects timeout during the post-commit response'
        return result
    async def run():
        store=BusinessStore(tmp_path/'commit.db');store.seed_orders([{'id':'O100'}])
        e=Engine(store,build_plan(Request(email='lin@example.test',message='cancel',goals=[Goal(id='g',action='cancel_order',order_id='O100')]),'s'))
        r=await e.workflow();e.confirm([r['proposals'][0]['proposal_id']])
        monkeypatch.setattr(BusinessHarness,'submit_action',slow_return)
        async def runner(j):e.cancel=j.cancel;return await e.workflow()
        scheduler=Scheduler(runner,timeout=.1);await scheduler.start();j=scheduler.submit('s',{});await scheduler.drain()
        assert j.status=='timed_out' and j.result['results'][0]['status']=='completed'
        with store.connect() as db:assert db.execute('SELECT COUNT(*) FROM writes').fetchone()[0]==1
        assert store.order('O100')['status']=='cancelled';await scheduler.close()
    asyncio.run(run())
