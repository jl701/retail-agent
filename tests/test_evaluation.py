from retail_agent.store import Store
from retail_agent.harness import Harness
from retail_agent.agent import run_workflow
from retail_agent.evaluation import score,record_reply

def test_state_alone_does_not_pass(tmp_path):
    s=Store(tmp_path/'state.db');order=s.seed();h=Harness(s,s.new_task(),retrieval='full')
    task={'goal':'change_address','input':{'email':'lin@example.test','order_id':'O100','address':'上海市测试路77号'}}
    h.user_turn('改地址',task['input']);run_workflow(h)
    h.user_turn('确认',confirm=h.state()['proposal']['proposal_id']);run_workflow(h)
    assert score(h,task,order)['task_success']
    record_reply(h,'{"status":"completed","message":"好了","order_id":"O100","address":"错误地址"}')
    result=score(h,task,order)
    assert result['state_correct'] and not result['task_success']

def test_policy_refusal_communication(tmp_path):
    s=Store(tmp_path/'state.db');order=s.seed({'product_id':'P200'});h=Harness(s,s.new_task(),retrieval='full')
    task={'goal':'change_address','input':{'email':'lin@example.test','order_id':'O100','address':'上海市测试路77号'}}
    h.user_turn('改地址',task['input']);run_workflow(h)
    assert score(h,task,order)['task_success']
