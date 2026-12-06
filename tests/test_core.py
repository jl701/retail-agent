import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
import pytest
from retail_agent.store import Store, DomainError
from retail_agent.harness import Harness, SimulatedCrash, TOOL_SPEC
from retail_agent.provider import Ledger, BudgetExceeded
from retail_agent.agent import to_native


@pytest.fixture
def prepared(tmp_path):
    s=Store(tmp_path/'business.db');s.seed();tid=s.new_task()
    h=Harness(s,tid,retrieval='full')
    h.user_turn('请修改配送地址',{'email':'lin@example.test','order_id':'O100','address':'上海市模拟路88号'})
    h.execute('resolve_customer',{'email':'lin@example.test'})
    h.execute('get_order',{'order_id':'O100'})
    h.execute('search_policy',{'query':'修改地址'})
    result=h.execute('check_action',{'order_id':'O100','address':'上海市模拟路88号','decision':'allow','evidence_ids':h.state()['evidence']})
    assert result['ok'],result
    return h,result['data']['proposal_id']

def confirmed(prepared):
    h,oid=prepared;h.user_turn('确认',confirm=oid);return h,oid

def write_count(h):
    with h.store.connect() as db: return db.execute('SELECT COUNT(*) FROM writes').fetchone()[0]

def test_eight_tools_and_strict_schema(prepared):
    h,oid=prepared
    assert len(TOOL_SPEC)==8
    for args in ({'order_id':1},{'order_id':'O100','admin':True},{}):
        assert h.execute('get_order',args)['error']['code']=='ARGUMENT_ERROR'
    assert h.execute('drop_database',{})['error']['code']=='UNKNOWN_TOOL'

def test_identity_and_ownership(prepared):
    h,_=prepared;other=h.store.new_task();guard=Harness(h.store,other)
    assert guard.execute('get_order',{'order_id':'O100'})['error']['code']=='IDENTITY_REQUIRED'
    guard.execute('resolve_customer',{'email':'chen@example.test'})
    assert guard.execute('get_order',{'order_id':'O100'})['error']['code']=='ORDER_FORBIDDEN'

def test_confirmation_and_readonly(prepared):
    h,oid=prepared
    assert h.execute('submit_change',{'proposal_id':oid})['error']['code']=='AUTHORIZATION_REQUIRED'
    h.user_turn('确认',confirm=oid);h.allow_write=False
    assert h.execute('submit_change',{'proposal_id':oid})['error']['code']=='READ_ONLY'
    assert write_count(h)==0

def test_confirmation_cannot_be_invented_by_model(prepared):
    h,oid=prepared
    assert h.execute('submit_change',{'proposal_id':oid,'confirmed':True})['error']['code']=='ARGUMENT_ERROR'
    with pytest.raises(DomainError): h.user_turn('也许吧',confirm=oid)
    assert write_count(h)==0

def test_authorization_revision(prepared):
    h,oid=confirmed(prepared)
    h.user_turn('换一个地址',{'address':'杭州市模拟路99号'})
    assert h.state()['revision']==2 and not h.state()['authorization']
    assert h.execute('submit_change',{'proposal_id':oid})['error']['code']=='STALE_PROPOSAL'
    with pytest.raises(DomainError): h.user_turn('确认',confirm=oid)
    assert write_count(h)==0

def test_success_and_atomic_duplicate(prepared):
    h,oid=confirmed(prepared)
    def submit(_): return Harness(h.store,h.tid).execute('submit_change',{'proposal_id':oid})
    with ThreadPoolExecutor(4) as pool: results=list(pool.map(submit,range(4)))
    assert all(r['ok'] for r in results),results
    assert write_count(h)==1 and h.store.order('O100')['version']==2
    assert h.execute('get_operation',{'operation_id':oid})['data']['state_matches']

@pytest.mark.parametrize('fault',['before_write_timeout','after_write_timeout','malformed_result','crash_after_commit'])
def test_fault_recovery_after_restart(prepared,fault):
    h,oid=confirmed(prepared);h.arm_fault(fault)
    try: h.execute('submit_change',{'proposal_id':oid})
    except SimulatedCrash: pass
    fresh=Harness(Store(h.store.path),h.tid)
    assert fresh.recover()['status']=='committed'
    assert write_count(fresh)==1
    assert fresh.state()['checkpoint']['address']=='上海市模拟路88号'

def test_unknown_query_never_blind_retry(prepared):
    h,oid=confirmed(prepared);h.arm_fault('after_write_timeout');h.arm_fault('lookup_unavailable',2)
    h.execute('submit_change',{'proposal_id':oid})
    assert h.recover()['status']=='handoff'
    assert write_count(h)==1
    assert not h.state()['checkpoint']

def test_conflict_safe_stop(prepared):
    h,oid=confirmed(prepared);h.arm_fault('before_write_timeout');h.execute('submit_change',{'proposal_id':oid})
    with h.store.connect() as db: db.execute("UPDATE orders SET version=version+1 WHERE id='O100'")
    assert h.recover()['status']=='handoff'
    assert write_count(h)==0

def test_live_policy_rechecked_at_commit(prepared):
    h,oid=confirmed(prepared)
    with h.store.connect() as db: db.execute("UPDATE orders SET status='shipped' WHERE id='O100'")
    assert h.execute('submit_change',{'proposal_id':oid})['error']['code']=='POLICY_DENIED'
    assert write_count(h)==0

def test_post_commit_user_change_does_not_undo(prepared):
    h,oid=confirmed(prepared);h.execute('submit_change',{'proposal_id':oid})
    h.user_turn('改成杭州',{'address':'杭州市示例路2号'})
    assert h.store.order('O100')['address']=='上海市模拟路88号'
    assert write_count(h)==1

def test_evidence_and_version(prepared):
    h,_=prepared
    assert h.execute('check_action',{'order_id':'O100','address':'上海市模拟路88号','decision':'allow','evidence_ids':['L1','S1']})['error']['code']=='UNSEEN_EVIDENCE'
    assert h.execute('check_action',{'order_id':'O100','address':'上海市模拟路88号','decision':'allow','evidence_ids':['S1']})['error']['code']=='INSUFFICIENT_EVIDENCE'
    assert 'L2' in h.state()['evidence'] and 'L1' not in h.state()['evidence']

def test_loop_stop(prepared):
    h,_=prepared
    for _ in range(5): result=h.execute('get_product',{'product_id':'P100'})
    assert result['error']['code']=='NO_PROGRESS'
    assert h.state()['phase']=='stopped'

def test_budget_atomic_reservations(tmp_path):
    ledger=Ledger(tmp_path/'ledger.db',limit=.1)
    def attempt(_):
        try: return ledger.reserve('test','test',1000)
        except BudgetExceeded: return None
    with ThreadPoolExecutor(8) as pool: ids=list(pool.map(attempt,range(8)))
    assert sum(bool(x) for x in ids)==1
    assert ledger.summary()['conservative_spend_cny']<=.1
    assert Ledger(tmp_path/'ledger.db',limit=.1).summary()['unsettled']==1

def test_native_call_id_and_reasoning_roundtrip():
    msgs=[{'role':'assistant','content':'','function_call':{'name':'get_order','arguments':'{"order_id":"O100"}'},'extra':{'function_id':'call_a'},'reasoning_content':'transport only'},
          {'role':'function','name':'get_order','content':'{}','extra':{'function_id':'call_a'}}]
    result=to_native(msgs)
    assert result[0]['tool_calls'][0]['id']==result[1]['tool_call_id']=='call_a'
    assert result[0]['reasoning_content']=='transport only'

def test_real_process_exit_after_commit(prepared):
    h,oid=confirmed(prepared);h.arm_fault('crash_after_commit')
    code='from retail_agent.store import Store; from retail_agent.harness import Harness; import sys; Harness(Store(sys.argv[1]),sys.argv[2],real_crash=True).execute("submit_change",{"proposal_id":sys.argv[3]})'
    proc=subprocess.run([sys.executable,'-c',code,str(h.store.path),h.tid,oid],capture_output=True,text=True)
    assert proc.returncode==73,proc.stderr
    assert h.state()['checkpoint'] is None and write_count(h)==1
    assert Harness(Store(h.store.path),h.tid).recover()['status']=='committed'
    assert write_count(h)==1
