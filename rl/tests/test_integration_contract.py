import pytest
from retail_agent.v2.business import BusinessStore
from retail_agent.v2.schema import Request
from rl.planner import visible_orders,LocalPlanner

def test_public_context_excludes_foreign_orders(tmp_path):
    store=BusinessStore(tmp_path/'business.db')
    store.seed_orders([{'id':'O1'},{'id':'O2','customer_id':'C200'}])
    assert [o['id'] for o in visible_orders(store,'lin@example.test')]==['O1']

def test_no_gold_goals_or_prefabricated_confirmation_enter_local_planning():
    planner=object.__new__(LocalPlanner)
    with pytest.raises(ValueError,match='raw user language'):
        planner.plan(Request(email='lin@example.test',message='query',goals=[{'id':'g','action':'query','order_id':'O1'}]),None)
    with pytest.raises(ValueError,match='raw user language'):
        planner.plan(Request(email='lin@example.test',message='query',confirmed_ids=['fake']),None)

def test_invalid_model_plan_keeps_raw_trace_and_cannot_write(tmp_path,monkeypatch):
    import threading
    from rl import model
    from rl.planner import InvalidLocalPlan
    store=BusinessStore(tmp_path/'business.db');store.seed_orders([{'id':'O1'}])
    planner=object.__new__(LocalPlanner)
    planner.model=None;planner.tokenizer=None;planner.backend='test';planner._lock=threading.Lock()
    output='{"goals":[{"id":"g1","action":"cancel_order","order_id":"O1","depends_on":["missing"]}]}'
    monkeypatch.setattr(model,'generate',lambda *a,**k:[{'text':output}])
    with pytest.raises(InvalidLocalPlan,match='UNKNOWN_DEPENDENCY') as captured:
        planner.plan(Request(email='lin@example.test',message='Cancel O1'),store)
    assert captured.value.planning_trace['raw_model_output']['text']==output
    with store.connect() as db:assert db.execute('SELECT count(*) FROM writes').fetchone()[0]==0
