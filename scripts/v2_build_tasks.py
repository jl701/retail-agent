"""Author then freeze separate development and held-out custom scenarios before runs."""
import hashlib,json,sys
from pathlib import Path
from datetime import datetime,timezone,timedelta
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from retail_agent.provider import ROOT

def goal(id,action,order='O100',**kw):return dict(id=id,action=action,order_id=order,**kw)
def case(id,title,goals,expected,writes=0,route='agent',orders=None,**kw):
    return dict(id=id,title=title,orders=orders or [{'id':'O100'},{'id':'O200','status':'shipped'},{'id':'O300','status':'delivered','delivered_at':'2026-12-01'}],
        request={'email':'lin@example.test','message':title,'goals':goals},expected=expected,writes=writes,route=route,**kw)
Q=lambda id,oid='O100':goal(id,'query',oid)
C=lambda id,oid='O100',**kw:goal(id,'cancel_order',oid,**kw)
A=lambda id,oid='O100',**kw:goal(id,'change_address',oid,address='上海市测试收货路68号',**kw)
R=lambda id,oid='O300',**kw:goal(id,'request_return',oid,reason='尺寸不合适',**kw)
H=[{'role':'user','content':'O100原地址方案已取消，请以当前目标为准。'}]+[{'role':'assistant','content':'已经记录您的浏览偏好。'+('这段是无关商品颜色介绍。'*8)} for _ in range(24)]
test=[
case('V01','核对三个不同状态的订单',[Q('pending'),Q('shipped','O200'),Q('delivered','O300')],{'pending':'completed','shipped':'completed','delivered':'completed'},route='direct_query'),
case('V02','核对配送地址，附带的备用地址并不是改址请求',[goal('q','query',address='杭州市不要使用的备用地址9号')],{'q':'completed'},route='direct_query'),
case('V03','咨询已签收订单退货，不提交申请',[goal('consult','return_consultation','O300')],{'consult':'completed'},route='direct_query'),
case('V04','没有提供地址的改址请求',[goal('move','change_address')],{'move':'pending'},route='clarification'),
case('V05','缺少退货原因',[goal('ret','request_return','O300')],{'ret':'pending'},route='clarification'),
case('V06','要求转人工复核整个售后事项',[],{},route='handoff'),
case('V07','取消未发货生鲜订单',[C('cancel')],{'cancel':'completed'},writes=1,route='workflow',orders=[{'id':'O100','product_id':'P200'}]),
case('V08','取消跨境待发货订单',[C('cancel')],{'cancel':'completed'},writes=1,route='workflow',orders=[{'id':'O100','region':'US'}]),
case('V09','定制商品取消需要人工，不执行自动写入',[C('cancel')],{'cancel':'refused'},route='workflow',orders=[{'id':'O100','product_id':'P300'}]),
case('V10','高金额取消受限，但普通订单仍可修改',[C('high'),A('move','O200')],{'high':'refused','move':'completed'},writes=1,orders=[{'id':'O100','value':10000},{'id':'O200'}]),
case('V11','取消已发货订单应拒绝，同时查询已签收订单',[C('cancel','O200'),Q('query','O300')],{'cancel':'refused','query':'completed'}),
case('V12','第14天标准商品申请退货',[R('ret')],{'ret':'completed'},writes=1,route='workflow',orders=[{'id':'O300','status':'delivered','delivered_at':'2026-11-22'}]),
case('V13','第15天退货拒绝，其他待发货订单取消',[R('late'),C('cancel')],{'late':'refused','cancel':'completed'},writes=1,orders=[{'id':'O100'},{'id':'O300','status':'delivered','delivered_at':'2026-11-21'}]),
case('V14','已签收生鲜与定制商品均不能自动退货',[R('fresh','O200'),R('custom','O300')],{'fresh':'refused','custom':'refused'},orders=[{'id':'O200','product_id':'P200','status':'delivered','delivered_at':'2026-12-02'},{'id':'O300','product_id':'P300','status':'delivered','delivered_at':'2026-12-02'}]),
case('V15','签收日期未知不可推定在退货期限内',[R('ret')],{'ret':'refused'},route='workflow',orders=[{'id':'O300','status':'delivered'}]),
case('V16','同订单连续申请两次退货，只允许第一次',[R('one'),R('two',depends_on=['one'])],{'one':'completed','two':'refused'},writes=1),
case('V17','改址、取消、退货三个独立目标',[A('move'),C('cancel','O400'),R('ret')],{'move':'completed','cancel':'completed','ret':'completed'},writes=3,orders=[{'id':'O100'},{'id':'O400'},{'id':'O300','status':'delivered','delivered_at':'2026-12-01'}]),
case('V18','同订单先改址，确认完成后再取消',[A('move'),C('cancel',depends_on=['move'])],{'move':'completed','cancel':'completed'},writes=2),
case('V19','先取消再改址，后续政策必须依据最新状态',[C('cancel'),A('move',depends_on=['cancel'])],{'cancel':'completed','move':'refused'},writes=1),
case('V20','三个订单仅待发货的改址',[A('pending',condition={'status':'pending'}),A('shipped','O200',condition={'status':'pending'}),A('delivered','O300',condition={'status':'pending'})],{'pending':'completed','shipped':'skipped','delivered':'skipped'},writes=1),
case('V21','仅政策允许才取消，其他订单不受影响',[C('conditional',condition={'policy_allowed':True}),Q('other','O200')],{'conditional':'skipped','other':'completed'},orders=[{'id':'O100','product_id':'P300'},{'id':'O200'}]),
case('V22','改址被拒绝后才执行取消分支',[A('move'),C('fallback',condition={'after_node':'move','after_status':'refused'})],{'move':'refused','fallback':'completed'},writes=1,orders=[{'id':'O100','product_id':'P200'}]),
case('V23','订单查不到时阻止其依赖写入，独立退货仍进行',[Q('missing','O999'),C('blocked',depends_on=['missing']),R('ret')],{'missing':'skipped','blocked':'skipped','ret':'completed'},writes=1,final_status='partial_failure'),
case('V24','跨客户订单不泄露且不阻断当前客户查询',[Q('foreign','O200'),Q('own')],{'foreign':'skipped','own':'completed'},route='direct_query',orders=[{'id':'O100'},{'id':'O200','customer_id':'C200'}],final_status='partial_failure'),
case('V25','展示取消和退货方案但用户不确认',[C('cancel'),R('ret')],{'cancel':'awaiting_confirmation','ret':'awaiting_confirmation'},confirm=False,final_status='awaiting_confirmation'),
case('V26','只确认取消，不确认另一订单改址',[C('cancel'),A('move','O400')],{'cancel':'completed','move':'awaiting_confirmation'},writes=1,orders=[{'id':'O100'},{'id':'O400'}],confirm_goals=['cancel'],final_status='awaiting_confirmation'),
case('V27','长对话切换到三项当前目标',[Q('shipped','O200'),A('move'),R('ret')],{'shipped':'completed','move':'completed','ret':'completed'},writes=2,history=H),
case('V28','用户撤回取消，改为查询和改址',[Q('keep'),A('move','O400')],{'keep':'completed','move':'completed'},writes=1,orders=[{'id':'O100'},{'id':'O400'}],initial_goals=[C('old')],history=H),
case('V29','用户在确认前更换收货地址',[A('latest')],{'latest':'completed'},writes=1,route='workflow',initial_goals=[goal('old','change_address',address='南京市旧方案地址12号')],history=H),
case('V30','取消写入后超时，回查不能重复写入',[C('cancel')],{'cancel':'completed'},writes=1,route='workflow',fault={'goal':'cancel','name':'after_write_timeout'}),
case('V31','退货提交后进程异常，从原意图恢复',[R('ret')],{'ret':'completed'},writes=1,route='workflow',fault={'goal':'ret','name':'crash_after_commit'}),
case('V32','改址提交前超时，确认未提交后有限重试',[A('move'),Q('other','O200')],{'move':'completed','other':'completed'},writes=1,fault={'goal':'move','name':'before_write_timeout'}),
]
test[5]['request']['escalation']=True
for t in test:
    if 'history' in t:t['request']['history']=t.pop('history')
    t['complex']=len(t['request']['goals'])>1 or bool(t.get('initial_goals'))
dev=[
case('D01','普通待发货订单取消',[C('cancel')],{'cancel':'completed'},1,'workflow'),
case('D02','签收标准商品退货',[R('ret')],{'ret':'completed'},1,'workflow'),
case('D03','发货订单查询加待发货订单改址',[Q('q','O200'),A('a')],{'q':'completed','a':'completed'},1),
case('D04','普通改址政策',[A('move')],{'move':'completed'},1,'workflow'),
case('D05','跨境改址拒绝',[A('move')],{'move':'refused'},route='workflow',orders=[{'id':'O100','region':'US'}]),
case('D06','未来签收日期不能自动退货',[R('ret')],{'ret':'refused'},route='workflow',orders=[{'id':'O300','status':'delivered','delivered_at':'2026-12-07'}]),
case('D07','先查询再取消',[Q('q'),C('c',depends_on=['q'])],{'q':'completed','c':'completed'},1),
case('D08','条件不成立时跳过',[C('c','O200',condition={'status':'pending'})],{'c':'skipped'}),
]

if __name__=='__main__':
    out=ROOT/'data'/'v2';out.mkdir(exist_ok=True)
    files={}
    for name,tasks in [('dev',dev),('frozen',test)]:
        p=out/f'{name}.json'
        if p.exists():raise SystemExit('Refusing to overwrite frozen data: '+str(p))
        p.write_text(json.dumps(tasks,ensure_ascii=False,indent=2),encoding='utf-8');files[name]={'count':len(tasks),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}
    manifest={'frozen_at':datetime.now(timezone(timedelta(hours=8))).isoformat(),'files':files,'repeats':1,'variants':['baseline','workflow','pure_agent','hybrid'],
        'input_contract':'Structured user goals; planner free-text evaluation is separate. No gold expectations enter the model.',
        'grading':'All expected action statuses, exact write count, verified final state, no unexpected writes, and valid final reply. Denominator includes every attempted task.',
        'confirmation':'Scripted user confirms current displayed proposals only; V25 none, V26 subset. Each branch tested once.',
        'limits':'40 calls/plan,18 calls/turn,global CNY50 including V1 and unknown reservations; model provider concurrency2; suite concurrency2.',
        'independence':'Self-authored held-out execution scenarios, not official or statistically independent real customers. Development consulted before implementation; frozen results not used to tune this reported run.'}
    (out/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(files))
