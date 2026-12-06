"""Rule router and executable DAG expansion, with conservative free-text parsing."""
import re
import uuid
from .schema import Request,Goal,Condition,PlanSpec
from ..store import DomainError

WRITES={'change_address','cancel_order','request_return'}

def parse_explicit_text(request):
    """Supported deterministic grammar. Unparsed clauses are not silently dropped."""
    if request.goals: return request
    goals=[];email=request.email
    if not email:
        matches=re.findall(r'[\w.+-]+@[\w.-]+\.[A-Za-z]+',request.message)
        if matches: email=matches[0]
    clauses=re.split(r'[；;\n]',request.message)
    for clause in clauses:
        ids=list(dict.fromkeys(re.findall(r'(?<![A-Za-z0-9])O\d+(?![A-Za-z0-9])',clause)))
        if not ids: continue
        if any(w in clause for w in ('不要','不取消','不修改','别','不动','保留','之前','前面','前述','最新','那个','分别','先','再','否则','失败','拒绝','咨询','能否','能不能','不退款','do not','instead','之后','然后')):
            return request.model_copy(update={'email':email})
        actions=sum(any(w in clause for w in words) for words in (
            ('退货','return'),('取消','cancel'),('改址','修改地址','改到','改为','配送到'),('查询','核对','query')))
        if actions!=1:return request.model_copy(update={'email':email})
        if any(w in clause for w in ('退货','return')): action='request_return'
        elif any(w in clause for w in ('取消','cancel')): action='cancel_order'
        elif any(w in clause for w in ('改址','修改地址','改到','改为','配送到')): action='change_address'
        elif any(w in clause for w in ('查询','核对','状态','query')): action='query'
        else: return request.model_copy(update={'email':email})
        condition=Condition()
        if any(w in clause for w in ('如果未发货','若未发货','仅未发货','pending才','未发货的')): condition.status='pending'
        if any(w in clause for w in ('满足政策','符合政策','允许才')): condition.policy_allowed=True
        address=None;reason=None
        if action=='change_address':
            m=re.search(r'(?:改址到|修改地址为|修改地址到|改到|改为|配送到)\s*([^，,。]+)',clause)
            address=m.group(1).strip() if m else None
        if action=='request_return':
            m=re.search(r'(?:原因|理由)[:：]?\s*([^。]+)',clause);reason=m.group(1).strip() if m else None
        for oid in ids: goals.append(Goal(id='g'+str(len(goals)+1),order_id=oid,action=action,address=address,reason=reason,condition=condition))
    return request.model_copy(update={'email':email,'goals':goals})

def missing(request):
    result=list(request.missing_fields)
    if not request.email: result.append('email')
    if not request.goals: result.append('goals')
    for g in request.goals:
        if g.action=='change_address' and (not g.address or len(g.address)<6): result.append(g.id+'.address')
        if g.action=='request_return' and (not g.reason or len(g.reason)<2): result.append(g.id+'.reason')
    return list(dict.fromkeys(result))

def route(request):
    if request.escalation: return 'handoff'
    if missing(request): return 'clarification'
    if all(g.action in ('query','return_consultation') for g in request.goals): return 'direct_query'
    if len(request.goals)==1 and request.goals[0].condition==Condition() and not request.goals[0].depends_on: return 'workflow'
    return 'agent'

def build_plan(request,session_id,plan_id=None):
    known={g.id for g in request.goals};nodes=[];last_write={}
    for goal in request.goals:
        deps=list(goal.depends_on)
        if goal.condition.after_node and goal.condition.after_node not in deps: deps.append(goal.condition.after_node)
        if any(d not in known for d in deps): raise DomainError('UNKNOWN_DEPENDENCY')
        if goal.order_id in last_write and last_write[goal.order_id] not in deps: deps.append(last_write[goal.order_id])
        read_id=goal.id+'_read'
        nodes.append({'id':read_id,'goal_id':goal.id,'kind':'read','depends_on':deps,'status':'pending'})
        nodes.append({'id':goal.id,'goal_id':goal.id,'kind':'action','depends_on':[read_id,*deps],'status':'pending'})
        if goal.action in WRITES: last_write[goal.order_id]=goal.id
    mapping={n['id']:n for n in nodes};visiting=set();visited=set()
    if len(mapping)!=len(nodes):raise DomainError('NODE_ID_COLLISION')
    def visit(nid):
        if nid in visiting: raise DomainError('CYCLIC_PLAN')
        if nid in visited:return
        visiting.add(nid)
        for dependency in mapping[nid]['depends_on']: visit(dependency)
        visiting.remove(nid);visited.add(nid)
    for n in nodes: visit(n['id'])
    return {'id':plan_id or uuid.uuid4().hex,'session_id':session_id,'revision':1,
            'request':request.model_dump(),'route':route(request),'nodes':nodes,'proposals':[],
            'confirmed_ids':[],'status':'planned','missing_fields':missing(request)}
