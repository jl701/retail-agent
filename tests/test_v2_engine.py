import asyncio,threading
from concurrent.futures import ThreadPoolExecutor
import pytest
from retail_agent.v2.business import BusinessStore,BusinessHarness
from retail_agent.v2.schema import Request,Goal,Condition
from retail_agent.v2.planning import build_plan,route,parse_explicit_text
from retail_agent.v2.engine import Engine
from retail_agent.v2.context import ContextBuilder
from retail_agent.store import DomainError

def request(goals,**kw):return Request(email='lin@example.test',message='处理这些模拟订单。',goals=goals,**kw)
def store(tmp_path):
    s=BusinessStore(tmp_path/'shared.db')
    s.seed_orders([{'id':'O100'},{'id':'O200','product_id':'P200'},
                   {'id':'O300','status':'delivered','delivered_at':'2026-12-01'}]);return s
def engine(s,r,pid='plan'):return Engine(s,build_plan(r,'session',pid))

def test_three_distinct_writes_require_explicit_node_confirmations(tmp_path):
    async def run():
        s=store(tmp_path);e=engine(s,request([
            Goal(id='address',action='change_address',order_id='O100',address='杭州市模拟花园15号'),
            Goal(id='cancel',action='cancel_order',order_id='O200'),
            Goal(id='return',action='request_return',order_id='O300',reason='尺寸不合适')]))
        p=await e.workflow();assert len(p['proposals'])==3
        with pytest.raises(DomainError,match='DUPLICATE_CONFIRMATION'):
            e.confirm([p['proposals'][0]['proposal_id']]*2)
        assert not e.plan['confirmed_ids']
        with s.connect() as db:assert db.execute('SELECT COUNT(*) FROM writes').fetchone()[0]==0
        e.confirm([p['proposals'][0]['proposal_id']]);await e.workflow()
        with s.connect() as db:assert db.execute('SELECT COUNT(*) FROM writes').fetchone()[0]==1
        e.confirm([p['proposal_id'] for p in e.plan['proposals']]);r=await e.workflow()
        assert r['status']=='completed' and s.order('O200')['status']=='cancelled'
        with s.connect() as db:assert db.execute('SELECT COUNT(*) FROM return_requests').fetchone()[0]==1
        with pytest.raises(DomainError):e.confirm([p['proposals'][0]['proposal_id']])
    asyncio.run(run())

def test_failure_only_blocks_dependants(tmp_path):
    async def run():
        s=store(tmp_path);e=engine(s,request([
            Goal(id='missing',action='query',order_id='O404'),
            Goal(id='dependent',action='cancel_order',order_id='O100',depends_on=['missing']),
            Goal(id='independent',action='query',order_id='O300')]))
        result=await e.workflow();statuses={r['node_id']:r['status'] for r in result['results']}
        assert statuses=={'missing':'skipped','dependent':'skipped','independent':'completed'}
        assert e.node('missing_read')['error']=='ORDER_NOT_FOUND'
        assert result['status']=='partial_failure'
    asyncio.run(run())

def test_dependency_branch_and_cancel_after_address(tmp_path):
    async def run():
        s=store(tmp_path);e=engine(s,request([
            Goal(id='move',action='change_address',order_id='O100',address='上海市静安模拟路89号'),
            Goal(id='cancel',action='cancel_order',order_id='O100',depends_on=['move'])]))
        first=await e.workflow();assert len(first['proposals'])==1
        e.confirm([first['proposals'][0]['proposal_id']]);second=await e.workflow()
        assert len(second['proposals'])==1 and second['proposals'][0]['order_version']==2
        e.confirm([second['proposals'][0]['proposal_id']]);assert (await e.workflow())['status']=='completed'
        assert s.order('O100')['version']==3
    asyncio.run(run())

def test_real_shared_database_version_conflict(tmp_path):
    async def prepare():
        s=store(tmp_path);engines=[]
        for i in range(2):
            e=engine(s,request([Goal(id='move',action='change_address',order_id='O100',address=f'上海市共享冲突路{i+10}号')]),'p'+str(i))
            result=await e.workflow();e.confirm([result['proposals'][0]['proposal_id']]);engines.append(e)
        return s,engines
    s,engines=asyncio.run(prepare());barrier=threading.Barrier(2)
    def submit(e):
        h=e.harness(e.goals['move']);oid=h.state()['proposal']['proposal_id'];barrier.wait()
        return h.execute('submit_action',{'proposal_id':oid})
    with ThreadPoolExecutor(2) as pool:responses=list(pool.map(submit,engines))
    assert sum(r['ok'] for r in responses)==1
    assert [r['error']['code'] for r in responses if not r['ok']]==['ORDER_VERSION_CONFLICT']
    with s.connect() as db:assert db.execute('SELECT COUNT(*) FROM writes').fetchone()[0]==1

@pytest.mark.parametrize('action', ['change_address','cancel_order','request_return'])
def test_post_commit_timeout_queries_before_retry(tmp_path,action):
    async def run():
        s=store(tmp_path);oid='O300' if action=='request_return' else 'O100'
        e=engine(s,request([Goal(id='g',action=action,order_id=oid,address='上海市安全路55号' if action=='change_address' else None,reason='尺寸不适合' if action=='request_return' else None)]))
        result=await e.workflow();e.confirm([result['proposals'][0]['proposal_id']]);h=e.harness(e.goals['g']);h.arm_fault('after_write_timeout')
        assert (await e.workflow())['results'][0]['status']=='completed'
        with s.connect() as db:assert db.execute('SELECT COUNT(*) FROM writes').fetchone()[0]==1
        assert any(x['kind']=='recovery' for x in s.events(h.tid))
    asyncio.run(run())

def test_user_revision_rejects_old_authorization(tmp_path):
    async def run():
        e=engine(store(tmp_path),request([Goal(id='g',action='cancel_order',order_id='O100')]))
        r=await e.workflow();oid=r['proposals'][0]['proposal_id'];e.invalidate()
        with pytest.raises(DomainError,match='STALE_CONFIRMATION'):e.confirm([oid])
    asyncio.run(run())

def test_cyclic_dag_rejected_before_business_access():
    with pytest.raises(DomainError,match='CYCLIC_PLAN'):
        build_plan(request([Goal(id='a',action='query',order_id='O100',depends_on=['b']),
                            Goal(id='b',action='query',order_id='O200',depends_on=['a'])]),'s')

def test_query_does_not_require_or_use_default_new_address():
    r=request([Goal(id='q',action='query',order_id='O100',address='上海市无关默认地址')])
    assert route(r)=='direct_query'
    r=parse_explicit_text(Request(email='lin@example.test',message='请核对O100当前配送地址。'))
    assert r.goals[0].action=='query' and r.goals[0].address is None

def test_mandatory_context_and_archive_ownership(tmp_path):
    s=store(tmp_path);r=request([Goal(id='g',action='query',order_id='O100')],history=[{'role':'user','content':'订单O100不要取消。'+('冗余说明'*30)} for _ in range(16)])
    e=engine(s,r);b=ContextBuilder(s,2000);ctx=b.build(e.plan)
    assert ctx['task_state']['goals']==e.plan['request']['goals'] and ctx['archive_refs']
    assert b.load('plan',ctx['archive_refs'][0])['history'][0]['content']==r.history[0]['content']
    with pytest.raises(DomainError,match='ARCHIVE_FORBIDDEN'):b.load('other',ctx['archive_refs'][0])
