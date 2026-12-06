import asyncio,json
import pytest
from retail_agent.store import DomainError
from retail_agent.v2.context import select_planner_history
from retail_agent.v2.schema import Request,Goal
from retail_agent.v2.planning import build_plan,parse_explicit_text
from retail_agent.v2.agent import run_engine
from retail_agent.v2.business import BusinessStore
from retail_agent.v2.engine import Engine

def test_colliding_generated_node_ids_are_rejected():
    r=Request(email='lin@example.test',message='query',goals=[Goal(id='a',action='query',order_id='O100'),Goal(id='a_read',action='query',order_id='O200')])
    with pytest.raises(DomainError,match='NODE_ID_COLLISION'):build_plan(r,'s')

def test_negative_intent_is_not_silently_parsed_as_a_write():
    r=parse_explicit_text(Request(email='lin@example.test',message='O100不要取消，请核对状态'))
    assert not r.goals

def test_planner_history_keeps_old_facts_and_latest_revision():
    h=[{'role':'user','content':'O100地址为上海市原地址11号'}]+[{'role':'assistant','content':'无关产品颜色介绍'*30} for _ in range(20)]+[{'role':'user','content':'地址改为杭州市当前地址15号'}]
    compact=select_planner_history(h,'budget');recent=select_planner_history(h,'recent6')
    assert compact[0]['source_turn']==0 and compact[-1]['content']==h[-1]['content']
    assert not any('原地址' in r['content'] for r in recent)

def test_real_qwen_loop_has_bounded_output_repair_and_ready_gate(tmp_path):
    class Fake:
        def __init__(self):self.repairs=0;self.gates=[]
        async def complete(self,messages,tools=None,max_tokens=1000,**kw):
            self.gates.append(kw.get('tool_choice'));snapshot=json.loads(messages[1]['content'])
            if tools and snapshot.get('ready_nodes'):
                msg={'role':'assistant','content':'','tool_calls':[{'id':'call1','type':'function','function':{'name':'execute_node','arguments':json.dumps({'node_id':snapshot['ready_nodes'][0]})}}]}
            elif tools:msg={'role':'assistant','content':'not JSON'}
            else:
                self.repairs+=1;msg={'role':'assistant','content':json.dumps({'plan_id':snapshot['plan_id'],'status':snapshot['status'],'message':'verified query'})}
            return {'choices':[{'message':msg}]},{'model':'mock_contract_only'}
    async def run():
        s=BusinessStore(tmp_path/'db');s.seed_orders([{'id':'O100'}]);e=Engine(s,build_plan(Request(email='lin@example.test',message='query',goals=[Goal(id='q',action='query',order_id='O100')]),'s'))
        provider=Fake();result=await run_engine(e,'pure_agent',provider)
        assert result['communication_valid'] and provider.repairs==1 and result['results'][0]['status']=='completed'
        assert any(isinstance(g,dict) and g['function']['name']=='execute_node' for g in provider.gates)
    asyncio.run(run())
