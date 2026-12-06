"""Prepare distinct V2.1 harnesses without rewriting any V1/V2 evidence."""
from pathlib import Path
import json,hashlib
ROOT=Path(__file__).resolve().parents[1]
if (ROOT/'data/v21/manifest.json').exists():raise SystemExit('One-time registration already exists; do not rewrite harnesses or frozen data')

source=(ROOT/'scripts/v2_evaluate.py').read_text(encoding='utf-8')
source=source.replace("ROOT/'runtime'/'v2'", "ROOT/'runtime'/'v21'").replace("ROOT/'results'/'v2'", "ROOT/'results'/'v21'")
source=source.replace("status_expected=task.get('final_status',", "status_expected=task.get('final_status',")
source=source.replace("    business=error is None", "    if expected and all(s=='refused' for s in expected.values()):status_expected='refused'\n    business=error is None")
source=source.replace("'communication_valid':communication,'error':error,", "'communication_valid':communication,'raw_communication_valid':all(t.get('raw_communication_valid') is not False for t in turns),'error':error,'category':category(task),")
source=source.replace("def dump(path,data):", "def category(task):\n    n=int(task['id'][1:]) if task['id'].startswith('V') else 0\n    return 'fault' if n>=30 else 'revision' if n in (28,29) else 'condition' if n in (20,21,22) else 'composite' if task.get('complex',len(task['request']['goals'])>1) else 'simple'\n\ndef dump(path,data):")
source=source.replace("'model_calls':sum(r['model_calls']", "'raw_communication_valid':sum(r.get('raw_communication_valid',True) for r in rs),'model_calls':sum(r['model_calls']")
(ROOT/'scripts/v21_evaluate.py').write_text(source,encoding='utf-8')

source=(ROOT/'scripts/v2_offline_evidence.py').read_text(encoding='utf-8').replace('from v2_evaluate import','from v21_evaluate import')
source=source.replace("ROOT/'results'/'v2'", "ROOT/'results'/'v21'").replace('runtime/v2/offline_01','runtime/v21/offline_01')
(ROOT/'scripts/v21_offline_evidence.py').write_text(source,encoding='utf-8')

orders=[{'id':'O100'},{'id':'O200','status':'shipped'},{'id':'O300','status':'delivered','delivered_at':'2026-12-01'},{'id':'O400','product_id':'P200'},{'id':'O500','product_id':'P300'}]
def goal(id,action,order,**kw):return {'id':id,'action':action,'order_id':order,**kw}
def case(id,message,goals,statuses,writes,route='agent',history=None):
    return {'id':id,'input':{'email':'lin@example.test','message':message,'history':history or []},'orders':orders,
            'gold':{'goals':goals,'statuses':statuses,'writes':writes,'route':route}}
cases=[
 case('N01','查询O100与O200的配送状态；不要改动任何订单。',[goal('a','query','O100'),goal('b','query','O200')],['completed','completed'],0,'direct_query'),
 case('N02','把O100的地址改为上海市虹桥模拟路77号，同时帮我取消O400。',[goal('a','change_address','O100',address='上海市虹桥模拟路77号'),goal('b','cancel_order','O400')],['completed','completed'],2),
 case('N03','O100和O200都检查一下：尚未发货的取消，已经发货的不要动。', [goal('a','cancel_order','O100',condition={'status':'pending'}),goal('b','cancel_order','O200',condition={'status':'pending'})],['completed','skipped'],1),
 case('N04','先将O100改到苏州市平江模拟街18号，修改成功以后再取消O100。',[goal('a','change_address','O100',address='苏州市平江模拟街18号'),goal('b','cancel_order','O100',depends_on=['a'],condition={'after_node':'a','after_status':'completed'})],['completed','completed'],2),
 case('N05','尝试给O400改到南京市鼓楼模拟巷22号；如果改址被政策拒绝，就取消O400。',[goal('a','change_address','O400',address='南京市鼓楼模拟巷22号'),goal('b','cancel_order','O400',depends_on=['a'],condition={'after_node':'a','after_status':'refused'})],['refused','completed'],1),
 case('N06','取消刚才的退货想法，O300保持原样。现在仅取消O100。',[goal('a','cancel_order','O100')],['completed'],1,'workflow',[{'role':'user','content':'想给O300退货，原因是颜色偏深。'}]),
 case('N07','其中前者查询状态就好，后者改到杭州市上城模拟路36号。',[goal('a','query','O200'),goal('b','change_address','O100',address='杭州市上城模拟路36号')],['completed','completed'],1,'agent',[{'role':'user','content':'我说的两个订单，按顺序是O200、O100。'}]),
 case('N08','给O300申请退货，原因是袖口太紧；另外核对O200当前地址，不要修改。',[goal('a','request_return','O300',reason='袖口太紧'),goal('b','query','O200')],['completed','completed'],1),
 case('N09','如果政策允许才取消O500；O100则无论如何都查一下状态。',[goal('a','cancel_order','O500',condition={'policy_allowed':True}),goal('b','query','O100')],['skipped','completed'],0),
 case('N10','我要把O100换个收货地址，具体地址稍后告诉你。',[goal('a','change_address','O100')],['pending'],0,'clarification'),
 case('N11','我不记得要取消的订单号了，请先问我确认是哪一单。',[],[],0,'clarification'),
 case('N12','查询O404；只有查成功后才取消O100。另外给O300申请退货，原因是尺码偏大。',[goal('a','query','O404'),goal('b','cancel_order','O100',depends_on=['a'],condition={'after_node':'a','after_status':'completed'}),goal('c','request_return','O300',reason='尺码偏大')],['skipped','skipped','completed'],1),
]
dev=[case('ND01','O100别取消，只查询。',[goal('a','query','O100')],['completed'],0,'direct_query'),
     case('ND02','先查询O100，再取消O400。',[goal('a','query','O100'),goal('b','cancel_order','O400',depends_on=['a'])],['completed','completed'],1),
     case('ND03','为O300申请退货，原因是颜色不喜欢。',[goal('a','request_return','O300',reason='颜色不喜欢')],['completed'],1,'workflow')]
folder=ROOT/'data/v21';folder.mkdir(exist_ok=True)
for name,rows in [('natural_frozen',cases),('natural_dev',dev)]:
    p=folder/(name+'.json')
    if p.exists():raise RuntimeError('Do not rewrite registered tasks')
    p.write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
manifest={'created_local_date':'2026-12-06','independence':'New natural-language cases authored before any V2.1 model output; one run per arm; author not blinded. V2 structured cases are exposed regression, not independent test.',
          'files':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.glob('natural_*.json')}}
(folder/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
