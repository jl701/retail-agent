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
