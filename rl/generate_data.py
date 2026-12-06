"""Programmatic, executable labels; graph-family and surface-template split.

No model or historical answer generates a label. Historical task plans are only
read to exclude structurally equivalent goals from the new experiment.
"""
from __future__ import annotations
import copy
import hashlib
import itertools
import json
import random
from collections import Counter
from pathlib import Path
from retail_agent.v2.schema import PlanSpec
from .common import DATA, ROOT, RESULTS, dump, json_text, sha
from .verifier import structure_fingerprint, execute, evaluate

SEED = 20261206
ACTIONS = ('query','change_address','cancel_order','request_return','return_consultation')
CATEGORIES = ('compound','conditional','dependency','revision','negation','missing','long_history','policy_boundary')
RELATIONS = ('independent','chain','join','completed','refused','skipped')

def historical_blacklist():
    fingerprints = set()
    sources = {}
    def walk(obj):
        if isinstance(obj,dict):
            if isinstance(obj.get('goals'),list) and all(isinstance(g,dict) and 'action' in g for g in obj['goals']):
                try:
                    p = PlanSpec.model_validate({k:obj[k] for k in ('goals','missing_fields','escalation') if k in obj})
                    if len({g.order_id for g in p.goals})<=4:fingerprints.add(structure_fingerprint(p))
                except ValueError:pass
            for v in obj.values():walk(v)
        elif isinstance(obj,list):
            for v in obj:walk(v)
    for directory in ('tasks','v2','v21'):
        for path in (ROOT/'data'/directory).glob('*.json'):
            sources[str(path.relative_to(ROOT))] = sha(path)
            walk(json.loads(path.read_text(encoding='utf-8')))
    # Historical V1 and context probes are mainly atomic tasks. Exclude all
    # single-goal structures rather than recycling them under changed IDs.
    for action in ACTIONS:
        for address,reason in itertools.product((None,'placeholder address'),(None,'placeholder reason')):
            fingerprints.add(structure_fingerprint({'goals':[{'id':'g','action':action,'order_id':'O1','address':address,'reason':reason}]}))
    return fingerprints,sources

def phrase(goal, style):
    oid = goal['order_id'];a=goal['action'];address=goal.get('address');reason=goal.get('reason')
    forms = {
      'train': {'query':f'查一下{oid}的状态','change_address':f'把{oid}的收货地址改为“{address}”' if address else f'给{oid}改地址，新地址还没告诉你',
                'cancel_order':f'取消{oid}','request_return':f'为{oid}申请退货，原因为“{reason}”' if reason else f'为{oid}申请退货，原因还没提供',
                'return_consultation':f'咨询{oid}的退货规则，不提交申请'},
      'dev': {'query':f'核实订单{oid}目前的情况','change_address':f'订单{oid}请换成这个配送地点：“{address}”' if address else f'订单{oid}需要换配送地点，但地点暂缺',
              'cancel_order':f'订单{oid}我不要了，办理取消','request_return':f'订单{oid}请登记退货，理由照填“{reason}”' if reason else f'订单{oid}要登记退货，暂未说明理由',
              'return_consultation':f'介绍订单{oid}能如何退货，仅答疑'},
      'test': {'query':f'我想知道{oid}这笔订单进展如何','change_address':f'{oid}这单改送到“{address}”' if address else f'{oid}这单改送别处，具体位置还没定',
               'cancel_order':f'替我撤销{oid}这笔订单','request_return':f'{oid}这单发起退货手续，理由写“{reason}”' if reason else f'{oid}这单发起退货手续，理由待补',
               'return_consultation':f'给我讲讲{oid}的退货办法就好，不要实际办理'}
    }
    text = forms[style][a]
    c=goal.get('condition',{})
    if c.get('status'):
        label={'pending':'尚未发货','shipped':'已经发货','delivered':'已经签收','cancelled':'已经取消'}[c['status']]
        text = f'仅当{oid}{label}时，'+text
    if c.get('policy_allowed'):text+='，且必须符合售后政策才处理'
    return text

def make_case(config, category, split, serial, seed):
    rng=random.Random(seed)
    actions,relation,condition=config
    # IDs cannot encode the split, category, family or serial number.
    ids=[f'O{value}' for value in rng.sample(range(1000000,9999999),4)]
    addresses=[f'{rng.choice(("宁波市海晏路","苏州市星港街","杭州市文一西路"))}{rng.randint(20,199)}号{rng.randint(1,9)}栋{rng.randint(101,909)}室' for _ in actions]
    reasons=[rng.choice(('尺寸不合适','颜色与预期不符','重复购买','不再需要此商品')) for _ in actions]
    goals=[];orders=[]
    for i,action in enumerate(actions):
        g={'id':f'g{i+1}','action':action,'order_id':ids[i]}
        if action=='change_address':g['address']=addresses[i]
        if action=='request_return':g['reason']=reasons[i]
        goals.append(g)
        o={'id':ids[i],'status':'delivered' if action in ('request_return','return_consultation') else 'pending',
           'address':f'宁波市模拟原址{serial+i+1}号','product_id':'P100','region':'CN'}
        if o['status']=='delivered':o['delivered_at']='2026-12-01'
        orders.append(o)
    # Untargeted order is always present, so unexpected writes can be detected.
    orders.append({'id':ids[3],'status':'pending','address':'杭州市模拟保留路88号'})
    if relation=='chain':
        for i in range(1,len(goals)):goals[i]['depends_on']=[goals[i-1]['id']]
    elif relation=='join' and len(goals)==3:goals[2]['depends_on']=['g1','g2']
    elif relation in ('completed','refused','skipped'):
        goals[-1]['condition']={'after_node':'g1','after_status':relation}
        if relation=='refused':orders[0]['status']='shipped'
        if relation=='skipped':
            goals[0]['condition']={'status':'pending'}
            orders[0]['status']='shipped'
    if condition!='none':
        target=next((i for i,g in enumerate(goals) if g['action'] in ('change_address','cancel_order','request_return')),0)
        c=goals[target].setdefault('condition',{})
        if condition=='policy':c['policy_allowed']=True
        elif condition=='pending':c['status']='pending'
        elif condition=='delivered':c['status']='delivered'
    missing=[];history=[]
    if category=='missing':
        ix=next(i for i,g in enumerate(goals) if g['action'] in ('change_address','request_return'))
        field='address' if goals[ix]['action']=='change_address' else 'reason'
        goals[ix].pop(field,None);missing=[goals[ix]['id']+'.'+field]
    if category=='policy_boundary':
        ix=next(i for i,g in enumerate(goals) if g['action'] in ('change_address','cancel_order','request_return'))
        if goals[ix]['action']=='request_return':orders[ix]['delivered_at']='2026-11-01'
        elif goals[ix]['action']=='cancel_order':orders[ix]['product_id']='P300'
        else:orders[ix]['edit_count']=1
    clauses=[phrase(g,split) for g in goals]
    for i,g in enumerate(goals):
        deps=g.get('depends_on',[]);c=g.get('condition',{})
        if deps:clauses[i]+='；这项必须等'+ '和'.join('第'+str(int(d[1:]))+'项' for d in deps)+'完成后再进行'
        if c.get('after_node'):
            state={'completed':'成功完成','refused':'被政策拒绝','skipped':'因条件不符被跳过'}[c['after_status']]
            clauses[i]+='；只在第1项'+state+'的情况下才做这项'
    prefix={'train':'请按以下要求处理：','dev':'我有几笔售后需求，请核对：','test':'这次麻烦处理这些事：'}[split]
    message=prefix+'；'.join(f'{i+1}）{t}' for i,t in enumerate(clauses))+'。'
    if category=='revision':
        old={'id':'g1','action':'cancel_order' if actions[0]!='cancel_order' else 'change_address','order_id':ids[0],'address':'上海市已撤回的旧地址10号'}
        history=[{'role':'user','content':'之前的想法是：'+phrase(old,split)+'。'},
                 {'role':'assistant','content':'方案待确认，还没有执行。'}]
        message={'train':'我改主意了，撤回之前的要求，仅执行下面的新要求。','dev':'更正一下：旧方案作废，新要求如下。','test':'刚才说的不要办了，以我现在说的为准。'}[split]+message
    if category=='negation':
        history=[{'role':'user','content':f'之前考虑取消{ids[3]}，以及处理其他订单。'},
                 {'role':'assistant','content':'都还没有执行，需要确认具体目标。'}]
        message+= {'train':f'不要取消{ids[3]}，也不要对它作任何修改。','dev':f'{ids[3]}的取消想法撤回，保持原状。','test':f'只处理列出的事项，{ids[3]}那笔别动，之前提到的取消不算数。'}[split]
    if category=='long_history':
        history=[{'role':'user','content':f'记住我的三笔订单依次是{ids[0]}、{ids[1]}、{ids[2]}。第一笔备用地址是“{addresses[0]}”。'}]
        history += [{'role':'assistant','content':'目前仅讨论售后事项，没有执行任何修改。'+('我们继续确认商品和配送信息。'*3)} for _ in range(4)]
        message=message.replace(ids[0],'前面提到的第一笔订单').replace(ids[1],'前面提到的第二笔订单').replace(ids[2],'前面提到的第三笔订单')
    gold={'goals':goals,'missing_fields':missing,'escalation':False}
    spec=PlanSpec.model_validate(gold)
    public_orders=[{k:v for k,v in o.items() if k in ('id','status','address','delivered_at')} for o in orders]
    return {'id':f'{split}_{serial:05d}','category':category,'source':'programmatic_verified_v2_random_identifiers',
            'human_reviewed':False,'template_family':split+':'+category,
            'graph_family':hashlib.sha256(structure_fingerprint(spec).encode()).hexdigest(),
            'input':{'email':'lin@example.test','message':message,'history':history,'visible_orders':public_orders},
            'orders':orders,'gold':gold,'special_decision':bool(missing)}

def main():
    if (DATA/'manifest.json').exists():raise SystemExit('Frozen dataset exists; refusing overwrite')
    blacklist,sources=historical_blacklist()
    configs=[]
    for n in (2,3):
        for actions in itertools.product(ACTIONS,repeat=n):
            for relation,cond in itertools.product(RELATIONS,('none','pending','policy','delivered')):
                if relation=='join' and n!=3:continue
                if relation in ('refused','skipped') and actions[0] not in ('change_address','cancel_order','request_return'):continue
                configs.append((actions,relation,cond))
    rng=random.Random(SEED);rng.shuffle(configs)
    used=set(blacklist);families={};splits={'sft':[],'grpo':[],'dev':[],'test':[]};serial=0
    rejected=Counter()
    # 64 training graph families, 40 development, 96 independent test graph families.
    for split,per_category in (('train',8),('dev',5),('test',12)):
        for category in CATEGORIES:
            chosen=0
            for config in configs:
                actions,relation,condition=config
                if category=='conditional' and condition=='none':continue
                if category=='dependency' and relation=='independent':continue
                if category in ('missing','policy_boundary') and not any(a in ('change_address','request_return') if category=='missing' else a in ('change_address','cancel_order','request_return') for a in actions):continue
                sample=make_case(config,category,split,serial,SEED+serial)
                fingerprint=structure_fingerprint(sample['gold'])
                if fingerprint in used:
                    rejected['historical' if fingerprint in blacklist else 'already_selected_family']+=1
                    continue
                used.add(fingerprint);family=sample['graph_family'];families[family]={'split':split,'category':category,'config':config}
                for rep in range(9 if split=='train' else 1):
                    serial+=1
                    case=make_case(config,category,split,serial,SEED+serial)
                    assert case['graph_family']==family
                    spec=PlanSpec.model_validate(case['gold'])
                    outcome=execute(spec,case)
                    case['expected']=outcome['snapshot']
                    # Independent static requirements + execution: all authored goals
                    # must reach a declared terminal or clarification state.
                    assert not outcome['unauthorized_writes']
                    assert case['expected']['status'] in ('completed','refused','clarification')
                    if case['expected']['status']!='clarification':
                        assert not any(s in ('pending','running','authorized','unknown','failed') for s in case['expected']['actions'].values())
                    target=('sft' if rep<6 else 'grpo') if split=='train' else split
                    case['id']=f'{target}_{len(splits[target])+1:04d}'
                    splits[target].append(case)
                chosen+=1
                if chosen==per_category:print(split,category,chosen,'families verified',flush=True)
                if chosen==per_category:break
            if chosen!=per_category:raise RuntimeError((split,category,chosen))
    DATA.mkdir(parents=True,exist_ok=True)
    files={}
    for split,cases in splits.items():
        path=DATA/(split+'.jsonl')
        path.write_text(''.join(json_text(c)+'\n' for c in cases),encoding='utf-8')
        files[path.name]=sha(path)
    groups={s:{c['graph_family'] for c in rows} for s,rows in splits.items()}
    assert not groups['sft'] & groups['dev'] and not groups['sft'] & groups['test'] and not groups['dev'] & groups['test']
    assert groups['grpo']==groups['sft']
    prompts=[json_text(c['input']) for rows in splits.values() for c in rows]
    assert len(prompts)==len(set(prompts))
    manifest={'seed':SEED,'generator_sha256':sha(__file__),'files':files,'historical_sources':sources,
              'historical_structures_excluded':len(blacklist),'rejections':dict(rejected),
              'counts':{s:len(v) for s,v in splits.items()},
              'categories':{s:dict(Counter(c['category'] for c in v)) for s,v in splits.items()},
              'families':families,'family_counts':{s:len(g) for s,g in groups.items()},
              'labels':'program-generated and schema/DAG/execution-validated; no human gold or teacher labels',
              'pretraining_revision':'data/ v1 and data_v2/ remain archived. v2 randomized order IDs. v3 also groups equivalent completed-branch and dependency/transitive plans. Only v2 SFT compatibility pilot ran (OOM); no final-test inference or selection used either earlier dataset.',
              'isolation':'Graph fingerprints remove IDs, address/reason wording and independent node order. Surface templates partitioned by split. SFT/GRPO share training families only.',
              'limitation':'Synthetic Chinese composition benchmark, not a claim of real customer distribution. Primitive action vocabulary is necessarily shared; all test goal graphs are held out.',
              'final_test_rule':'No final outputs or scores inspected until checkpoint selection is locked on development tasks.'}
    dump(DATA/'manifest.json',manifest)
    print(json.dumps({k:manifest[k] for k in ('counts','family_counts','rejections')},indent=2),flush=True)

if __name__=='__main__':main()
