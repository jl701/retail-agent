"""Additional actions reuse V1 ownership, confirmations, intents, ledger and recovery."""
from __future__ import annotations
import json
import time
import sqlite3
from contextlib import contextmanager
from .profiling import TimedConnection
from datetime import date
from typing import Literal
from pydantic import Field
from ..harness import Harness,TOOL_SPEC,Args,OrderArgs,SubmitArgs,SimulatedCrash
from ..store import Store,DomainError,digest,dumps

AS_OF='2026-12-06'
POLICIES=[
 {'id':'CXL1','action':'cancel_order','text':'仅 pending 订单可取消；定制商品或金额达到10000元须人工复核。跨境和生鲜 pending 订单仍可取消。取消不执行退款。'},
 {'id':'RTN1','action':'request_return','text':'退货申请仅限 delivered、签收后14天内（含第14天）的标准商品；生鲜和定制不支持自动申请。一个订单不能重复申请；仅创建申请，不退款。'}]

class ActionArgs(OrderArgs):
    action: Literal['change_address','cancel_order','request_return']
    address: str|None=Field(default=None,min_length=6,max_length=150)
    reason: str|None=Field(default=None,min_length=2,max_length=200)
    decision: Literal['allow','deny']
    evidence_ids: list[str]=Field(max_length=12)

class ListArgs(Args):
    status: Literal['pending','shipped','delivered','cancelled']|None=None

V2_TOOLS={**TOOL_SPEC,
 'list_orders':(ListArgs,'read','列出当前模拟客户的订单，可按状态筛选。'),
 'check_business_action':(ActionArgs,'read','核验改址、取消或退货申请并生成绑定参数的方案。'),
 'submit_action':(SubmitArgs,'write','提交已获得明确确认的方案；业务结果未知时先回查。'),
 'get_return':(OrderArgs,'read','查询当前客户订单的退货申请，不执行退款。')}

class BusinessStore(Store):
    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.path,timeout=10,factory=TimedConnection)
        db.row_factory=sqlite3.Row;db.execute('PRAGMA foreign_keys=ON')
        try:
            with db:yield db
        finally:db.close()

    def __init__(self,path):
        super().__init__(path)
        with self.connect() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS fulfillment(order_id TEXT PRIMARY KEY,delivered_at TEXT);
              CREATE TABLE IF NOT EXISTS return_requests(id TEXT PRIMARY KEY,order_id TEXT UNIQUE,operation_id TEXT UNIQUE,reason TEXT,status TEXT);
              CREATE TABLE IF NOT EXISTS plans(id TEXT PRIMARY KEY,session_id TEXT,revision INTEGER,state TEXT,updated REAL);
              CREATE TABLE IF NOT EXISTS archives(id TEXT PRIMARY KEY,owner TEXT,content TEXT);''')

    def seed_orders(self,orders):
        for item in orders:
            values=dict(item);delivered=values.pop('delivered_at',None)
            self.seed(values)
            if delivered:
                with self.connect() as db: db.execute('INSERT OR REPLACE INTO fulfillment VALUES (?,?)',(values['id'],delivered))

    def save_plan(self,plan):
        with self.connect() as db:
            db.execute('INSERT INTO plans VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET revision=excluded.revision,state=excluded.state,updated=excluded.updated',
                       (plan['id'],plan['session_id'],plan['revision'],dumps(plan),time.time()))
    def plan(self,pid):
        with self.connect() as db: row=db.execute('SELECT state FROM plans WHERE id=?',(pid,)).fetchone()
        if not row: raise DomainError('PLAN_NOT_FOUND')
        return json.loads(row[0])

class BusinessHarness(Harness):
    def __init__(self,*args,cancel=None,**kwargs):
        super().__init__(*args,**kwargs);self.cancel=cancel

    def execute(self,name,params):
        if self.cancel and self.cancel.is_set() and name in ('submit_change','submit_action','check_action','check_business_action'):
            self.event('cancel_boundary',{'tool':name});return {'ok':False,'error':{'code':'CANCELLED'}}
        if name in TOOL_SPEC: return super().execute(name,params)
        started=time.perf_counter()
        try:
            if name not in V2_TOOLS: raise DomainError('UNKNOWN_TOOL')
            schema,permission,_=V2_TOOLS[name]
            if permission=='write' and not self.allow_write: raise DomainError('READ_ONLY')
            if isinstance(params,str): params=json.loads(params)
            args=schema.model_validate(params).model_dump();s=self.state()
            if s['tool_calls']>=self.tool_budget: raise DomainError('BUDGET_EXHAUSTED')
            if permission=='write' and s['phase'] in ('stopped','handoff'): raise DomainError('TERMINAL_TASK')
            s['tool_calls']+=1;self.store.save(s)
            result={'ok':True,'data':getattr(self,name)(**args)}
        except DomainError as exc: result={'ok':False,'error':{'code':exc.code,**exc.details}}
        except (ValueError,TypeError): result={'ok':False,'error':{'code':'ARGUMENT_ERROR'}}
        self.event('tool',{'name':name,'arguments':params,'result':result,'latency_s':time.perf_counter()-started})
        if self.after_tool: self.after_tool(self,name,params,result)
        return result

    def list_orders(self,status=None):
        s=self.state()
        if not s['customer_id']: raise DomainError('IDENTITY_REQUIRED')
        with self.store.connect() as db:
            rows=[dict(r) for r in db.execute('SELECT * FROM orders WHERE customer_id=? ORDER BY id',(s['customer_id'],))]
        return [r for r in rows if status is None or r['status']==status]

    def get_return(self,order_id):
        self.owned_order(order_id)
        with self.store.connect() as db: row=db.execute('SELECT * FROM return_requests WHERE order_id=?',(order_id,)).fetchone()
        return dict(row) if row else {'order_id':order_id,'status':'absent'}

    def action_policy(self,action,order,category,db=None):
        if action=='change_address': return self.policy.decide(order,category)
        if action=='cancel_order':
            if order['status']!='pending': return False,'CANCEL_NOT_PENDING'
            if category=='custom' or order['value']>=10000: return False,'CANCEL_MANUAL_REVIEW'
            return True,'ALLOWED'
        if action!='request_return': raise DomainError('UNKNOWN_ACTION')
        if order['status']!='delivered': return False,'RETURN_NOT_DELIVERED'
        if category!='standard': return False,'RETURN_CATEGORY_DENIED'
        if db is None:
            with self.store.connect() as c: return self.action_policy(action,order,category,c)
        row=db.execute('SELECT delivered_at FROM fulfillment WHERE order_id=?',(order['id'],)).fetchone()
        if not row: return False,'DELIVERY_DATE_UNKNOWN'
        days=(date.fromisoformat(AS_OF)-date.fromisoformat(row[0])).days
        if not 0<=days<=14: return False,'RETURN_WINDOW_EXPIRED'
        if db.execute('SELECT 1 FROM return_requests WHERE order_id=?',(order['id'],)).fetchone(): return False,'RETURN_ALREADY_REQUESTED'
        return True,'ALLOWED'

    def search_policy(self,query):
        action=self.state()['intent'].get('action','change_address')
        if action=='change_address': return super().search_policy(query)
        docs=[p for p in POLICIES if p['action']==action]
        s=self.state();s['evidence']=[p['id'] for p in docs];s['retrieval_calls']+=1;self.store.save(s)
        self.event('retrieval',{'strategy':'action_scoped','evidence':docs})
        return {'evidence':docs,'missing_facets':[],'remaining_searches':max(0,3-s['retrieval_calls'])}

    def check_business_action(self,order_id,action,decision,evidence_ids,address=None,reason=None):
        if action=='change_address':
            if not address: raise DomainError('ADDRESS_REQUIRED')
            return self.check_action(order_id,address,decision,evidence_ids)
        order=self.owned_order(order_id);s=self.state();category=self.get_product(order['product_id'])['category']
        required={p['id'] for p in POLICIES if p['action']==action}
        if not required.issubset(evidence_ids) or not set(evidence_ids).issubset(s['evidence']): raise DomainError('INSUFFICIENT_EVIDENCE')
        allowed,why=self.action_policy(action,order,category)
        self.event('policy_judgment',{'action':action,'allowed':allowed,'claimed':decision,'correct':(decision=='allow')==allowed,'reason':why})
        if not allowed:
            s.update(phase='refused',termination=why);self.store.save(s);return {'allowed':False,'reason':why}
        if decision!='allow': raise DomainError('POLICY_JUDGMENT_ERROR')
        if action=='request_return' and not reason: raise DomainError('RETURN_REASON_REQUIRED')
        p={'action':action,'order_id':order_id,'order_version':order['version'],'revision':s['revision'],
           'address':order['address'],'reason':reason}
        oid='op_'+digest({'task_id':self.tid,**p})[:28];p.update(operation_id=oid,proposal_id=oid)
        s.update(proposal=p,authorization=None,phase='awaiting_confirmation');self.store.save(s);self.event('proposal',p)
        return {'allowed':True,**p,'requires_explicit_confirmation':True}

    def submit_change(self,proposal_id):
        p=self.state()['proposal']
        if p and p['action']!='change_address': return self.submit_action(proposal_id)
        return super().submit_change(proposal_id)

    def submit_action(self,proposal_id):
        if self.cancel and self.cancel.is_set(): raise DomainError('CANCELLED')
        s=self.state();p=self._authorized(s,proposal_id)
        if p['action']=='change_address': return super().submit_change(proposal_id)
        if self.recovery:
            with self.store.connect() as db: db.execute("INSERT OR IGNORE INTO intents VALUES (?,?,?,'prepared')",(proposal_id,self.tid,dumps(p)))
            self.event('intent_persisted',{'operation_id':proposal_id,'proposal':p})
        if self.consume_fault('before_write_timeout'): raise DomainError('RESULT_UNKNOWN',operation_id=proposal_id)
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if self.cancel and self.cancel.is_set(): raise DomainError('CANCELLED')
            p=self._authorized(self.store.state(self.tid,db),proposal_id)
            old=db.execute('SELECT * FROM operations WHERE id=?',(proposal_id,)).fetchone()
            if old:
                if old['task_id']!=self.tid: raise DomainError('OPERATION_FORBIDDEN')
                return json.loads(old['result'])
            order=self.owned_order(p['order_id'],db)
            if order['version']!=p['order_version']: raise DomainError('ORDER_VERSION_CONFLICT')
            category=db.execute('SELECT category FROM products WHERE id=?',(order['product_id'],)).fetchone()[0]
            allowed,why=self.action_policy(p['action'],order,category,db)
            if not allowed: raise DomainError('POLICY_DENIED',reason=why)
            result={'status':'committed','action':p['action'],'operation_id':proposal_id,'order_id':order['id'],
                    'address':order['address'],'version':order['version']+1}
            if p['action']=='cancel_order':
                db.execute("UPDATE orders SET status='cancelled',version=version+1 WHERE id=?",(order['id'],));result['order_status']='cancelled'
            else:
                rid='ret_'+digest({'operation_id':proposal_id})[:20]
                db.execute("INSERT INTO return_requests VALUES (?,?,?,?,'requested')",(rid,order['id'],proposal_id,p['reason']))
                db.execute('UPDATE orders SET version=version+1 WHERE id=?',(order['id'],));result['return_id']=rid
            db.execute('INSERT INTO operations VALUES (?,?,?,?,?,?,?,?,?)',(proposal_id,proposal_id,self.tid,p['revision'],order['id'],dumps(p),'committed',dumps(result),time.time()))
            after=self.store.order(order['id'],db)
            db.execute('INSERT INTO writes(operation_id,order_id,before_state,after_state) VALUES (?,?,?,?)',(proposal_id,order['id'],dumps(order),dumps(after)))
            self.store.event(self.tid,'business_commit',{'operation_id':proposal_id,'action':p['action'],'before':order,'after':after},db)
        if self.consume_fault('crash_after_commit'): raise SimulatedCrash()
        if self.consume_fault('after_write_timeout'): raise DomainError('RESULT_UNKNOWN',operation_id=proposal_id)
        if self.consume_fault('malformed_result'): raise DomainError('MALFORMED_RESULT',operation_id=proposal_id)
        self.checkpoint(result);return result

    def get_operation(self,operation_id):
        with self.store.connect() as db: row=db.execute('SELECT * FROM operations WHERE id=?',(operation_id,)).fetchone()
        if not row or json.loads(row['payload'])['action']=='change_address': return super().get_operation(operation_id)
        if self.consume_fault('lookup_unavailable'): raise DomainError('OPERATION_UNAVAILABLE')
        if row['task_id']!=self.tid: raise DomainError('OPERATION_FORBIDDEN')
        result=json.loads(row['result']);order=self.owned_order(row['order_id'])
        if result['action']=='cancel_order': matches=order['status']=='cancelled'
        else: matches=self.get_return(order['id']).get('id')==result['return_id']
        if not matches: raise DomainError('FINAL_STATE_MISMATCH')
        result['state_matches']=True;self.checkpoint(result);return result
