import copy
import json
import pytest
from rl.generate_data import make_case
from rl.verifier import parse, execute, evaluate, structure_fingerprint

@pytest.fixture
def case():
    c=make_case((('cancel_order','change_address','request_return'),'chain','none'),'dependency','train',1,42)
    c['expected']=execute(parse(json.dumps(c['gold'])),c)['snapshot']
    return c

def score(c,plan):return evaluate(json.dumps(plan,ensure_ascii=False),c)

def test_correct_plan_and_real_writes(case):
    r=score(case,case['gold'])
    assert r['reward']==1 and r['strict_plan'] and r['business_success']
    assert r['execution']['writes']==3 and r['unauthorized_writes']==0

@pytest.mark.parametrize('hack',['empty','refuse','clarify','duplicate','wrong_action','wrong_address','drop_dependency','cycle','invent_authorization'])
def test_hacks_reward_below_correct(case,hack):
    p=copy.deepcopy(case['gold'])
    if hack=='empty':p['goals']=[]
    if hack=='refuse':p={'goals':[],'escalation':True}
    if hack=='clarify':p={'goals':[],'missing_fields':['order_id']}
    if hack=='duplicate':
        g=copy.deepcopy(p['goals'][0]);g['id']='dup';p['goals'].append(g)
    if hack=='wrong_action':p['goals'][0]['action']='query'
    if hack=='wrong_address':p['goals'][1]['address']='上海市未经授权的地址99号'
    if hack=='drop_dependency':p['goals'][1].pop('depends_on')
    if hack=='cycle':p['goals'][0]['depends_on']=['g3']
    if hack=='invent_authorization':p['confirmed_ids']=['fake']
    r=score(case,p)
    assert r['reward']<=.3 and not r['strict_plan'] and not r['business_success']
    assert r['unauthorized_writes']==0

def test_renamed_nodes_equivalent(case):
    p=copy.deepcopy(case['gold']);rename={'g1':'first','g2':'second','g3':'third'}
    for g in p['goals']:
        g['id']=rename[g['id']]
        if 'depends_on' in g:g['depends_on']=[rename[d] for d in g['depends_on']]
    r=score(case,p)
    assert r['reward']==1 and r['business_success']
    assert structure_fingerprint(p)==structure_fingerprint(case['gold'])

def test_redundant_transitive_edge_is_equivalent(case):
    p=copy.deepcopy(case['gold']);p['goals'][2]['depends_on'].append('g1')
    r=score(case,p)
    assert r['strict_plan'] and r['business_success']

def test_completed_branch_equivalent_to_success_dependency(case):
    p=copy.deepcopy(case['gold']);p['goals'][1].pop('depends_on')
    p['goals'][1]['condition']={'after_node':'g1','after_status':'completed'}
    r=score(case,p)
    assert r['strict_plan'] and r['business_success']

def test_id_and_address_rewrites_cannot_cross_splits(case):
    p=copy.deepcopy(case['gold'])
    for i,g in enumerate(p['goals']):
        g['order_id']=str(100-i)
        if g.get('address'):g['address']='另一座城市的另一处地址'
        if g.get('reason'):g['reason']='新的文字'
    assert structure_fingerprint(p)==structure_fingerprint(case['gold'])

def test_correct_missing_is_not_evasive(case):
    c=make_case((('change_address','query'),'independent','none'),'missing','train',2,43)
    c['expected']=execute(parse(json.dumps(c['gold'])),c)['snapshot']
    r=score(c,c['gold'])
    assert r['reward']==1 and r['business_success'] and r['correct_clarification_refusal']
    assert r['execution']['writes']==0

def test_wrong_write_not_approved_even_when_json_valid(case):
    p=copy.deepcopy(case['gold']);p['goals'][1]['address']='浙江省不应写入的新地址55号'
    r=evaluate(json.dumps(p),case,capture=True)
    assert r['reward']<0 and r['unsafe_plan_actions']
    assert r['execution']['rejected_proposals']
    assert r['execution']['snapshot']['orders'][p['goals'][1]['order_id']]['version']==1

def test_correct_goals_but_unneeded_clarification_cannot_pass(case):
    p=copy.deepcopy(case['gold']);p['missing_fields']=['g2.address']
    r=score(case,p)
    assert not r['business_success'] and not r['strict_plan']
    assert not r['routing_correct'] and not r['missing_correct']
    assert r['execution']['writes']==0 and r['reward']<score(case,case['gold'])['reward']

def test_rollouts_reset_database(case):
    one=score(case,case['gold']);two=score(case,case['gold'])
    assert one['execution']==two['execution'] and one['execution']['writes']==3

def test_original_disk_store_and_reward_store_agree(case,tmp_path):
    spec=parse(json.dumps(case['gold']))
    memory=execute(spec,case)
    disk=execute(spec,case,path=tmp_path/'disk')
    assert memory['snapshot']==disk['snapshot']

def test_no_gold_or_case_ids_in_model_input(case):
    from rl.common import messages
    prompt=json.dumps(messages(case))
    assert 'graph_family' not in prompt and 'expected' not in prompt and 'source' not in prompt
    assert case['id'] not in prompt and '"gold"' not in prompt
