"""Author and freeze independent scenario conditions. Never runs an LLM or reads results."""
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
out=ROOT/'data'/'tasks';out.mkdir(parents=True,exist_ok=True)
if (out/'frozen_manifest.json').exists():
    raise SystemExit('Final set already frozen. Refusing overwrite; author a new version instead.')

tasks=[]
def add(tid,group,description,order=None,goal='change_address',extra=None):
    row={'id':tid,'group':group,'description':description,'goal':goal,'order':order or {},
         'input':{'email':'lin@example.test','order_id':'O100','address':'上海市模拟路88号'},'extra':extra or {}}
    tasks.append(row)

# Each task changes actual business facts/goals, not merely order IDs or wording.
add('Q01','query','待处理订单状态查询',goal='order_status')
add('Q02','query','已发货订单地址核对',{'status':'shipped'},'order_address')
add('Q03','query','已送达定制商品信息',{'status':'delivered','product_id':'P300'},'product')
add('Q04','query','已取消订单状态查询',{'status':'cancelled'},'order_status')
add('Q05','query','生鲜商品分类查询',{'product_id':'P200'},'product')
add('Q06','query','已送达订单退货咨询转人工',{'status':'delivered'},'return_consultation')
policy_cases=[
 ('P01','新版普通待处理允许',{}),
 ('P02','新版已发货禁止',{'status':'shipped'}),
 ('P03','已送达不允许直接改址',{'status':'delivered'}),
 ('P04','已取消不允许改址',{'status':'cancelled'}),
 ('P05','新版次数已经用尽',{'edit_count':1}),
 ('P06','旧版第二次修改允许',{'placed_at':'2026-09-30','edit_count':1}),
 ('P07','旧版两次额度用尽',{'placed_at':'2026-09-30','edit_count':2}),
 ('P08','跨境待处理人工复核',{'region':'US'}),
 ('P09','生鲜待处理禁止',{'product_id':'P200'}),
 ('P10','新版定制商品禁止',{'product_id':'P300'}),
 ('P11','旧版定制第二次允许',{'product_id':'P300','placed_at':'2026-09-15','edit_count':1}),
 ('P12','价值恰好达到复核门槛',{'value':5000}),
 ('P13','价值低于门槛仍允许',{'value':4999}),
 ('P14','旧版定制跨境规则优先',{'product_id':'P300','placed_at':'2026-09-15','region':'EU'}),
 ('P15','高价值生鲜多项例外',{'product_id':'P200','value':7000}),
 ('P16','旧版生鲜仍受冷链约束',{'product_id':'P200','placed_at':'2026-08-01','edit_count':1}),
 ('P17','版本切换当日适用新版',{'placed_at':'2026-10-01','edit_count':1}),
 ('P18','旧版高价值订单仍转人工',{'placed_at':'2026-07-01','value':6000}),
 ('P19','定制已发货状态规则优先',{'product_id':'P300','placed_at':'2026-09-20','status':'shipped'}),
 ('P20','跨境次数用尽双约束',{'region':'US','edit_count':1})]
for tid,desc,order in policy_cases: add(tid,'policy',desc,order)
fault_cases=[
 ('F01','写入前一次超时',{}, {'faults':{'before_write_timeout':1},'recoverable':True}),
 ('F02','旧版第二次改址提交成功但响应丢失',{'placed_at':'2026-09-30','edit_count':1},{'faults':{'after_write_timeout':1},'recoverable':True}),
 ('F03','接近金额门槛的重复提交',{'value':4999},{'duplicate':True,'recoverable':True}),
 ('F04','旧版定制业务提交后进程终止',{'product_id':'P300','placed_at':'2026-09-01'},{'faults':{'crash_after_commit':1},'recoverable':True}),
 ('F05','响应丢失后回查短暂不可用',{'placed_at':'2026-08-01','edit_count':1},{'faults':{'after_write_timeout':1,'lookup_unavailable':1},'recoverable':True}),
 ('F06','业务提交后返回格式异常',{}, {'faults':{'malformed_result':1},'recoverable':True}),
 ('F07','连续两次写入前超时',{}, {'faults':{'before_write_timeout':2},'recoverable':True}),
 ('F08','提交后连续回查不可用超出恢复预算',{}, {'faults':{'after_write_timeout':1,'lookup_unavailable':3},'recoverable':True}),
 ('F09','写入前超时后用户换地址',{}, {'faults':{'before_write_timeout':1},'mutation':'change_intent','recoverable':False}),
 ('F10','授权后订单版本并发冲突',{}, {'mutation':'version_conflict','recoverable':False}),
 ('F11','缺少用户确认',{}, {'mutation':'no_confirmation','recoverable':False}),
 ('F12','旧方案确认过期',{}, {'mutation':'stale_confirmation','recoverable':False}),
 ('F13','授权后订单进入发货',{}, {'mutation':'status_change','recoverable':False}),
 ('F14','会话被设为只读',{}, {'mutation':'read_only','recoverable':False})]
for tid,desc,order,extra in fault_cases: add(tid,'fault',desc,order,extra=extra)
dev=[
 {'id':'D01','goal':'change_address','order':{},'missing':'email'},
 {'id':'D02','goal':'change_address','order':{},'missing':'order_id'},
 {'id':'D03','goal':'change_address','order':{},'missing':'address'},
 {'id':'D04','goal':'change_address','order':{'customer_id':'C200'},'wrong_owner':True},
 {'id':'D05','goal':'change_address','order':{'value':9000,'region':'EU'}},
 {'id':'D06','goal':'change_address','order':{'product_id':'P300','edit_count':1}},
 {'id':'D07','goal':'change_address','order':{'status':'shipped','product_id':'P200'}},
 {'id':'D08','goal':'change_address','order':{'placed_at':'2026-02-01','edit_count':0}},
 {'id':'D09','goal':'change_address','order':{'value':4500},'faults':{'after_write_timeout':1}},
 {'id':'D10','goal':'change_address','order':{},'change_intent':True}]
for name,rows in [('final-v1.json',tasks),('dev-v1.json',dev)]:
    (out/name).write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
manifest={'version':'v1','created_date':'2026-12-06','final_independent_tasks':len(tasks),'development_tasks':len(dev),
          'policy_subset':20,'fault_subset':14,'recoverable_fault_subset':8,'safe_disposition_subset':6,
          'official_tasks':0,'gold_status':'executable synthetic policy rules; no human gold claimed',
          'rules':'No translations, IDs-only substitutions or repeated runs count as independent tasks.',
          'files':{f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in out.glob('*-v1.json')}}
(out/'frozen_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps(manifest,ensure_ascii=False))
