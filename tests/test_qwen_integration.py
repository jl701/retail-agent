"""Use the real upstream loop with a scripted transport; not a live-model score."""
import json
import importlib.util
import pytest
if importlib.util.find_spec('qwen_agent') is None:
    pytest.skip('Qwen-Agent is not installed in this offline-only interpreter',allow_module_level=True)
import qwen_agent
from retail_agent.store import Store
from retail_agent.harness import Harness
from retail_agent.agent import run_agent

def test_actual_qwen_loop_preserves_native_tool_call_ids(tmp_path):
    store=Store(tmp_path/'qwen.db');store.seed()
    h=Harness(store,store.new_task())
    h.user_turn('查询订单O100状态，邮箱lin@example.test')
    class Scripted:
        def __init__(self): self.calls=0
        def complete(self,messages,tools=None,**kwargs):
            i=self.calls;self.calls+=1
            if i:
                assert messages[-1]['role']=='tool'
                assert messages[-1]['tool_call_id']=='call_'+str(i-1)
                assert messages[-2]['tool_calls'][0]['id']==messages[-1]['tool_call_id']
            if i<2:
                name,args=[('resolve_customer',{'email':'lin@example.test'}),('get_order',{'order_id':'O100'})][i]
                msg={'role':'assistant','content':None,'tool_calls':[{'id':'call_'+str(i),'type':'function',
                     'function':{'name':name,'arguments':json.dumps(args)}}]}
            else:
                msg={'role':'assistant','content':json.dumps({'status':'query','message':'订单待处理',
                     'order_id':'O100','order_status':'pending'})}
            return {'choices':[{'message':msg}]},{'model':'scripted-test-only'}
    transport=Scripted()
    answer=run_agent(h,provider=transport)
    assert transport.calls==3 and json.loads(answer)['order_status']=='pending'
    tools=[e['data']['name'] for e in store.events(h.tid) if e['kind']=='tool']
    assert tools==['resolve_customer','get_order']
    assert [e['data'] for e in store.events(h.tid) if e['kind']=='communication'][-1]['valid']
