"""Four-layer context with mandatory state, extractive history and owned archives."""
import json
import copy
import time
from ..store import dumps,digest,DomainError

def upper_tokens(value):
    # UTF-8 bytes are an intentionally conservative token proxy, NOT DeepSeek usage.
    return len(dumps(value).encode('utf-8'))

def select_planner_history(history,strategy='budget',budget=6000):
    """Extractive, source-indexed planner memory; latest message is supplied separately."""
    if strategy=='full':return history
    if strategy=='recent6':return history[-6:]
    if strategy!='budget':raise ValueError('Unknown context strategy')
    selected=[]
    for i,h in reversed(list(enumerate(history))):
        important=h.get('role')=='user' and any(w in h.get('content','') for w in ('订单','地址','改','取消','不要','退货','原因','O1','O2','O3','O4'))
        if i>=len(history)-2 or important:
            item={**h,'source_turn':i}
            if upper_tokens([item,*selected])<=budget:selected.insert(0,item)
    return selected

def latest_tool_batch(messages,archive,limit=3000):
    """Keep every ID/result in the latest batch; archive payloads, never protocol envelopes."""
    start=next((i for i in range(len(messages)-1,-1,-1) if messages[i].get('tool_calls')),None)
    if start is None:return []
    batch=copy.deepcopy(messages[start:])
    expected=[c['id'] for c in batch[0]['tool_calls']]
    actual=[m.get('tool_call_id') for m in batch if m['role']=='tool']
    if len(set(expected))!=len(expected) or sorted(expected)!=sorted(actual):
        raise DomainError('INCOMPLETE_TOOL_BATCH')
    if upper_tokens(batch)>limit:
        for message in batch:
            if message['role']=='tool' and upper_tokens(message.get('content',''))>400:
                aid=archive(message['content'])
                message['content']=dumps({'archive_id':aid,'note':'完整工具结果已归档；当前计划保存业务状态，可用 load_archive 补读。'})
    return batch

class ContextBuilder:
    def __init__(self,store,budget=12000): self.store=store;self.budget=budget
    def archive(self,owner,value):
        aid='arc_'+digest({'owner':owner,'value':value})[:24]
        with self.store.connect() as db: db.execute('INSERT OR IGNORE INTO archives VALUES (?,?,?)',(aid,owner,dumps(value)))
        return aid
    def load(self,owner,aid):
        with self.store.connect() as db: row=db.execute('SELECT * FROM archives WHERE id=? AND owner=?',(aid,owner)).fetchone()
        if not row: raise DomainError('ARCHIVE_FORBIDDEN')
        return json.loads(row['content'])
    def build(self,plan,strategy='budget'):
        started=time.perf_counter()
        request=plan['request'];nodes=plan['nodes'];owner=plan['id']
        mandatory={'task_state':{'plan_id':owner,'revision':plan['revision'],'email':request.get('email'),
                    'goals':request['goals'],'route':plan['route'],'nodes':[
                      {k:n[k] for k in ('id','goal_id','kind','depends_on','status')} for n in nodes]},
                   'execution_state':{'proposals':plan.get('proposals',[]),'confirmed_ids':plan.get('confirmed_ids',[]),
                    'unresolved_errors':[{'node':n['id'],'error':n.get('error')} for n in nodes if n.get('error')]}}
        history=request.get('history',[])+[{'role':'user','content':request['message']}]
        facts=[{'node_id':n['id'],'result':n.get('result')} for n in nodes if n.get('result')]
        if strategy=='full':
            context={**mandatory,'conversation':history,'evidence_context':facts}
        elif strategy=='recent6':
            context={**mandatory,'conversation':history[-6:],'evidence_context':facts}
        elif strategy=='budget':
            if upper_tokens(mandatory)>self.budget: raise DomainError('MANDATORY_CONTEXT_TOO_LARGE')
            # Extract facts and user corrections into a persistent, source-linked digest.
            summary=[]
            for i,h in enumerate(history[:-2]):
                if h.get('role')=='user' and any(w in h.get('content','') for w in ('地址','取消','不要','退货','保留','订单','O1','O2','O3')):
                    summary.append({'source_turn':i,'text':h['content']})
            context={**mandatory,'conversation':history[-2:],'history_digest':[],
                     'evidence_context':[],'archive_refs':[]}
            for entry in reversed(summary):
                candidate={**context,'history_digest':[entry,*context['history_digest']]}
                if upper_tokens(candidate)<=self.budget: context=candidate
                else: break
            for f in facts:
                # Keep status and business facts; archive verbose tool returns with ownership.
                value=f['result'];trim={k:v for k,v in value.items() if k in ('order','status','reason','address','order_status','return_id','policy','proposal_id')} if isinstance(value,dict) else value
                candidate={**context,'evidence_context':context['evidence_context']+[{'node_id':f['node_id'],'result':trim}]}
                if upper_tokens(candidate)<=self.budget: context=candidate
            if upper_tokens({'history':history,'facts':facts})>upper_tokens({'history':context['conversation'],'facts':context['evidence_context']}):
                context['archive_refs']=[self.archive(owner,{'history':history,'facts':facts})]
            # Never drop authorization or unresolved errors to satisfy the cap.
            while upper_tokens(context)>self.budget and context['history_digest']: context['history_digest'].pop(0)
            if upper_tokens(context)>self.budget: raise DomainError('CONTEXT_BUDGET_EXCEEDED')
        else: raise ValueError('Unknown context strategy')
        self.store.event(owner,'context_build',{'strategy':strategy,'utf8_token_upper_bound':upper_tokens(context),
            'latency_s':time.perf_counter()-started,
            'mandatory_retained':all(context[k]==v for k,v in mandatory.items()),
            'history_turns':len(history),'loaded_turns':len(context.get('conversation',[])),
            'digest_turns':len(context.get('history_digest',[])),'archive_refs':context.get('archive_refs',[])})
        return context
