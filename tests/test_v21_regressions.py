import asyncio,json
import pytest
from retail_agent.store import DomainError
from retail_agent.v2.context import latest_tool_batch
from retail_agent.v2.agent import ProgressGuard,valid_final,verified_answer,prepare_request
from retail_agent.v2.agent import run_engine
from retail_agent.v2.schema import Request,Goal
from retail_agent.v2.engine import Engine
from retail_agent.v2.planning import build_plan,parse_explicit_text
from retail_agent.v2.business import BusinessStore

def engine(tmp_path,goals,orders=None):
    s=BusinessStore(tmp_path/'case.db');s.seed_orders(orders or [{'id':'O100'}])
    return Engine(s,build_plan(Request(email='lin@example.test',message='处理订单',goals=goals),'s'))

def test_large_parallel_tool_batch_keeps_all_ids_and_archives_payload():
    saved=[]
    def archive(value):saved.append(value);return 'arc_'+str(len(saved))
    messages=[{'role':'assistant','tool_calls':[{'id':x,'type':'function','function':{'name':'inspect_plan','arguments':'{}'}} for x in ('a','b')]},
              *[{'role':'tool','tool_call_id':x,'content':'业务结果'*2000} for x in ('a','b')]]
    compact=latest_tool_batch(messages,archive)
    assert [m['tool_call_id'] for m in compact[1:]]==['a','b'] and len(saved)==2
    assert len(json.dumps(compact))<len(json.dumps(messages))
    assert '业务结果' in messages[1]['content']

def test_unfinished_tool_batch_is_never_silently_dropped():
    with pytest.raises(DomainError,match='INCOMPLETE_TOOL_BATCH'):
        latest_tool_batch([{'role':'assistant','tool_calls':[{'id':'pending'}]}],lambda _: 'archive')

def test_no_progress_stops_before_global_call_cap():
    guard=ProgressGuard();plan={'nodes':[{'id':'q','status':'pending'}]}
    for _ in range(3):guard.check(plan)
    with pytest.raises(DomainError,match='NO_PROGRESS'):guard.check(plan)
    plan['nodes'][0]['status']='completed';guard.check(plan)

def test_claimed_submission_does_not_pass_waiting_confirmation(tmp_path):
    e=engine(tmp_path,[Goal(id='c',action='cancel_order',order_id='O100')]);s=asyncio.run(e.workflow())
    assert not valid_final(json.dumps({'plan_id':s['plan_id'],'status':s['status'],'message':'订单已取消，退款成功'}),s)
    assert valid_final(verified_answer(s),s) and '尚未执行' in s['customer_message']

def test_allowed_refusal_is_distinct_from_completion(tmp_path):
    e=engine(tmp_path,[Goal(id='c',action='cancel_order',order_id='O100')],[{'id':'O100','status':'shipped'}])
    assert asyncio.run(e.workflow())['status']=='refused'

def test_unverified_write_receipt_cannot_be_completed(tmp_path):
    e=engine(tmp_path,[Goal(id='c',action='cancel_order',order_id='O100')])
    e.node('c_read')['status']='completed';e.node('c').update(status='completed',result={})
    assert e.summarize()['status']=='unknown'

@pytest.mark.parametrize('text',['O100先查询再取消','O100和O200分别查询和取消','为O100咨询退货','请把O100改到之前提到的地址','O100保留，O200取消'])
def test_ambiguous_language_reaches_model_or_clarification(text):
    assert not parse_explicit_text(Request(message=text,email='lin@example.test')).goals

def test_planner_missing_information_is_not_discarded():
    class Provider:
        async def complete(self,*args,**kwargs):
            return {'choices':[{'message':{'content':json.dumps({'goals':[],'missing_fields':['order_reference'],'escalation':False})}}]},{}
    result=asyncio.run(prepare_request(Request(email='lin@example.test',message='处理刚才那个订单'),Provider()))
    assert build_plan(result,'s')['route']=='clarification' and result.missing_fields==['order_reference']

def test_bad_planner_dependencies_have_bounded_repair():
    class Provider:
        calls=0
        async def complete(self,*args,**kwargs):
            self.calls+=1
            return {'choices':[{'message':{'content':json.dumps({'goals':[{'id':'a','action':'query','order_id':'O100','depends_on':['absent']}], 'missing_fields':[]})}}]},{}
    provider=Provider();result=asyncio.run(prepare_request(Request(email='lin@example.test',message='处理这个订单'),provider))
    assert not result.goals and provider.calls==2

def test_model_repeated_inspection_stops_without_claiming_completion(tmp_path):
    class Provider:
        calls=0
        async def complete(self,*args,**kwargs):
            self.calls+=1
            return {'choices':[{'message':{'content':'','tool_calls':[{'id':'call'+str(self.calls),'type':'function','function':{'name':'inspect_plan','arguments':'{}'}}]}}]},{'model':'mock_failure_regression'}
    async def run():
        e=engine(tmp_path,[Goal(id='c',action='cancel_order',order_id='O100')]);provider=Provider()
        result=await run_engine(e,'pure_agent',provider)
        assert result['status']=='incomplete' and result['error']=='NO_PROGRESS'
        assert provider.calls==3 and not e.plan['confirmed_ids']
        assert '待处理' in json.loads(result['answer'])['message']
    asyncio.run(run())

def test_larger_official_context_reserves_matching_cost_under_same_hard_cap(tmp_path):
    from retail_agent.provider import Ledger,BudgetExceeded
    ledger=Ledger(tmp_path/'budget.db',limit=.3)
    ledger.reserve('official','test',700,max_input=96000)
    assert ledger.summary()['conservative_spend_cny']==pytest.approx(.1976)
    with pytest.raises(BudgetExceeded):ledger.reserve('official','test',700,max_input=96000)
    with pytest.raises(ValueError):ledger.reserve('official','test',700,max_input=128001)
