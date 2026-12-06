"""Persisted DAG executor. Independent reads overlap; writes require node-bound approval."""
from __future__ import annotations
import asyncio
import json
import threading
import time
from .business import BusinessHarness
from .schema import Request,Goal,NodeReply
from .planning import build_plan,route,WRITES
from .context import ContextBuilder
from ..store import DomainError,dumps
from ..harness import SimulatedCrash

TERMINAL={'completed','refused','failed','skipped','cancelled','unknown'}

class Engine:
    def __init__(self,store,plan,cancel=None,parallel_reads=4):
        self.store=store;self.plan=plan;self.cancel=cancel or threading.Event()
        self.read_slots=asyncio.Semaphore(parallel_reads);self.goals={g['id']:Goal.model_validate(g) for g in plan['request']['goals']}
        self.context=ContextBuilder(store);self.store.save_plan(plan)
    def event(self,kind,data): self.store.event(self.plan['id'],kind,data)
    def node(self,nid):
        for n in self.plan['nodes']:
            if n['id']==nid:return n
        raise DomainError('NODE_NOT_FOUND')
    def harness(self,goal):
        tid=self.plan['id']+':'+goal.id
        try:self.store.state(tid)
        except DomainError:
            self.store.new_task(tid)
            h=BusinessHarness(self.store,tid,cancel=self.cancel)
            h.user_turn(self.plan['request']['message'],{'email':self.plan['request']['email'],'order_id':goal.order_id,
                          'action':goal.action,'address':goal.address,'reason':goal.reason,'goal':goal.action})
            h.execute('resolve_customer',{'email':self.plan['request']['email']})
        return BusinessHarness(self.store,tid,cancel=self.cancel)
    def ready(self):
        result=[]
        for n in self.plan['nodes']:
            if n['status'] not in ('pending','authorized'):continue
            if all(self.node(d)['status'] in TERMINAL for d in n['depends_on']):result.append(n['id'])
        return result
    def summarize(self):
        for n in self.plan['nodes']:
            if n['kind']=='action' and n['status']=='completed' and self.goals[n['goal_id']].action in WRITES and (n.get('result') or {}).get('status')!='committed':
                n.update(status='unknown',error='MISSING_COMMIT_RECEIPT')
        states=[n['status'] for n in self.plan['nodes'] if n['kind']=='action']
        if self.plan['route'] in ('clarification','handoff'):status=self.plan['route']
        elif any(s=='unknown' for s in states):status='unknown'
        elif any(s=='awaiting_confirmation' for s in states):status='awaiting_confirmation'
        elif any(s in ('pending','running','authorized') for s in states):status='incomplete'
        elif any(n['status'] in ('failed','cancelled') for n in self.plan['nodes']):status='partial_failure'
        elif states and all(s=='refused' for s in states):status='refused'
        elif not states:status='incomplete'
        else:status='completed'
        self.plan['status']=status;self.store.save_plan(self.plan)
        result={'plan_id':self.plan['id'],'revision':self.plan['revision'],'status':status,'route':self.plan['route'],
                'missing_fields':self.plan['missing_fields'],'proposals':self.plan['proposals'],
                'results':[{'node_id':n['id'],'status':n['status'],'result':n.get('result'),'error':n.get('error')} for n in self.plan['nodes'] if n['kind']=='action']}
        result['customer_message']=self.customer_message(result)
        return result
    def customer_message(self,summary):
        if summary['status']=='clarification':return '请补充：'+ '、'.join(summary['missing_fields'])+'。尚未执行业务写入。'
        if summary['status']=='handoff':return '此请求需要人工处理，尚未执行业务写入。'
        labels={'pending':'待处理','running':'处理中','authorized':'已确认，待执行','awaiting_confirmation':'待您确认，尚未执行','refused':'政策不允许，未执行','skipped':'条件不满足或前置任务未完成，未执行','failed':'执行失败','cancelled':'已停止处理','unknown':'结果未知，需回查，不可认定成功'}
        lines=[]
        for item in summary['results']:
            goal=self.goals[item['node_id']];value=item.get('result') or {};status=item['status']
            if status=='completed':
                if goal.action=='change_address':text='地址已修改为'+value['address']
                elif goal.action=='cancel_order':text='订单已取消；未执行退款'
                elif goal.action=='request_return':text='退货申请已创建（'+value['return_id']+'）；未执行退款'
                else:
                    order=value.get('order',{});text='查询结果：状态='+order.get('status','未知')+'，地址='+order.get('address','未知')
                    if goal.action=='return_consultation':text+='；仅咨询，未提交退货或退款'
            else:
                text={'query':'查询','return_consultation':'退货咨询','change_address':'修改地址','cancel_order':'取消订单','request_return':'申请退货'}[goal.action]+'：'+labels.get(status,'状态未知')
                if status in ('awaiting_confirmation','authorized'):
                    if goal.address:text+='，拟用地址='+goal.address
                    if goal.reason:text+='，申请原因='+goal.reason
            if value.get('reason'):text+='（'+str(value['reason'])+'）'
            if item.get('error'):text+='（'+item['error']+'）'
            lines.append(goal.order_id+'：'+text+'。')
        return '\n'.join(lines) or '没有可核实的业务结果。'
    def confirm(self,ids):
        if len(ids)!=len(set(ids)):raise DomainError('DUPLICATE_CONFIRMATION')
        available={p['proposal_id']:p for p in self.plan['proposals']}
        if not ids or any(x not in available for x in ids):raise DomainError('STALE_CONFIRMATION')
        # Validate every requested ID before granting any authorizations.
        for oid in ids:
            n=self.node(available[oid]['node_id']);h=self.harness(self.goals[n['goal_id']]);s=h.state()
            if n['status']!='awaiting_confirmation' or s['phase']!='awaiting_confirmation' or s['proposal']['proposal_id']!=oid:raise DomainError('NOT_CONFIRMABLE')
        for oid in ids:
            n=self.node(available[oid]['node_id']);self.harness(self.goals[n['goal_id']]).user_turn('确认',confirm=oid);n['status']='authorized'
        self.plan['confirmed_ids'].extend(ids);self.plan['proposals']=[p for p in self.plan['proposals'] if p['proposal_id'] not in ids]
        self.event('plan_confirmation',{'ids':ids,'revision':self.plan['revision']});self.store.save_plan(self.plan)
    def invalidate(self):
        for n in self.plan['nodes']:
            if n['status'] in ('awaiting_confirmation','authorized'):
                self.harness(self.goals[n['goal_id']]).user_turn('用户更新目标，旧方案失效。')
                n['status']='cancelled'
        self.plan['revision']+=1;self.plan['proposals']=[];self.plan['confirmed_ids']=[]
        self.event('plan_invalidated',{'revision':self.plan['revision']});self.store.save_plan(self.plan)

    async def execute_node(self,node_id):
        started=time.perf_counter()
        n=self.node(node_id);g=self.goals[n['goal_id']]
        if node_id not in self.ready():return {'error':'NODE_NOT_READY','node_id':node_id}
        if self.cancel.is_set():n['status']='cancelled';return self.summarize()
        # Failed dependencies block only dependent work. Explicit outcome branches remain usable.
        failed=[self.node(d) for d in n['depends_on'] if self.node(d)['status'] in ('failed','cancelled','refused','skipped','unknown')]
        branch=g.condition.after_node
        branch_ok=branch and self.node(branch)['status']==g.condition.after_status
        if failed and not branch_ok:
            n.update(status='skipped',result={'reason':'dependency_not_completed'});self.store.save_plan(self.plan);return n
        prior=n['status'];n['status']='running';self.event('node_started',{'node_id':node_id,'kind':n['kind']});self.store.save_plan(self.plan)
        try:
            h=self.harness(g)
            if n['kind']=='read':
                async with self.read_slots:
                    response=await asyncio.to_thread(h.execute,'get_order',{'order_id':g.order_id})
                if not response['ok']:raise DomainError(response['error']['code'])
                n.update(status='completed',result={'order':response['data']})
            else:
                order=h.owned_order(g.order_id)
                if g.condition.status and order['status']!=g.condition.status:
                    n.update(status='skipped',result={'reason':'condition_status_false','order':order})
                elif branch and not branch_ok:
                    n.update(status='skipped',result={'reason':'condition_outcome_false'})
                elif g.action in ('query','return_consultation'):
                    result={'order':order,'status':'query'}
                    if g.action=='return_consultation':result['policy']='仅可核验并申请退货，不执行退款。'
                    n.update(status='completed',result=result)
                elif prior=='authorized':
                    oid=h.state()['proposal']['proposal_id']
                    try:response=await asyncio.to_thread(h.execute,'submit_action',{'proposal_id':oid})
                    except SimulatedCrash:
                        h=self.harness(g);response={'ok':False,'error':{'code':'SIMULATED_CRASH'}}
                    if not response['ok']:
                        recovered=h.recover();self.event('node_recovery',{'node_id':node_id,'result':recovered})
                    verified=h.execute('get_operation',{'operation_id':oid})
                    if verified['ok'] and verified['data']['status']=='committed':n.update(status='completed',result=verified['data'])
                    elif not verified['ok']:raise DomainError('UNVERIFIED_COMMIT')
                    else:raise DomainError(response.get('error',{}).get('code','UNVERIFIED_COMMIT'))
                else:
                    category=h.get_product(order['product_id'])['category'];allowed,why=h.action_policy(g.action,order,category)
                    if g.condition.policy_allowed and not allowed:n.update(status='skipped',result={'reason':why,'condition_policy_false':True})
                    else:
                        evidence=h.execute('search_policy',{'query':'修改地址 订单状态 次数 上限' if g.action=='change_address' else g.action})
                        if not evidence['ok']:raise DomainError(evidence['error']['code'])
                        if evidence['data'].get('missing_facets'):
                            # Existing adaptive retriever has a fixed global 3-round budget.
                            evidence=h.execute('search_policy',{'query':' '.join(evidence['data']['missing_facets'])})
                        ids=h.state()['evidence']
                        response=h.execute('check_business_action',{'order_id':g.order_id,'action':g.action,
                            'address':g.address,'reason':g.reason,'decision':'allow' if allowed else 'deny','evidence_ids':ids})
                        if not response['ok']:raise DomainError(response['error']['code'])
                        if not response['data']['allowed']:n.update(status='refused',result={'reason':response['data']['reason']})
                        else:
                            p={**h.state()['proposal'],'node_id':g.id};self.plan['proposals'].append(p)
                            n.update(status='awaiting_confirmation',result=p)
        except DomainError as exc:n.update(status='unknown' if exc.code in ('RESULT_UNKNOWN','UNVERIFIED_COMMIT','OPERATION_UNAVAILABLE','FINAL_STATE_MISMATCH') else 'failed',error=exc.code)
        self.event('node_finished',{'node_id':node_id,'status':n['status'],'error':n.get('error'),'latency_s':time.perf_counter()-started});self.store.save_plan(self.plan)
        return n

    async def workflow(self):
        if self.plan['route'] in ('clarification','handoff'):return self.summarize()
        for _ in range(40):
            ready=self.ready()
            if not ready:break
            reads=[nid for nid in ready if self.node(nid)['kind']=='read']
            if reads:await asyncio.gather(*(self.execute_node(nid) for nid in reads))
            else:
                for nid in ready:await self.execute_node(nid)
        return self.summarize()
