"""Eight governed domain tools, authorization revisions and durable execution recovery."""
from __future__ import annotations
import json
import os
import time
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from .store import Store, DomainError, digest, dumps
from .policy import PolicyIndex


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

class Identity(Args):
    email: str = Field(min_length=3,max_length=100)
class OrderArgs(Args):
    order_id: str = Field(min_length=1,max_length=40)
class ProductArgs(Args):
    product_id: str = Field(min_length=1,max_length=40)
class SearchArgs(Args):
    query: str = Field(min_length=1,max_length=160)
class CheckArgs(OrderArgs):
    address: str = Field(min_length=6,max_length=150)
    decision: Literal["allow","deny"]
    evidence_ids: list[str] = Field(max_length=12)
class SubmitArgs(Args):
    proposal_id: str = Field(min_length=1,max_length=80)
class ResultArgs(Args):
    operation_id: str = Field(min_length=1,max_length=80)
class HandoffArgs(Args):
    reason: str = Field(min_length=2,max_length=200)

TOOL_SPEC = {
    "resolve_customer": (Identity,"read","用用户提供的邮箱匹配模拟客户身份，不得猜测邮箱。"),
    "get_order": (OrderArgs,"read","查询已匹配客户的订单、状态及商品编号。"),
    "get_product": (ProductArgs,"read","查询商品分类与名称。"),
    "search_policy": (SearchArgs,"read","按订单下单日期检索版本化模拟政策；缺证据时补充查询。"),
    "check_action": (CheckArgs,"read","提供基于证据的允许/拒绝判断及新地址；核验约束并生成待确认方案，不写订单。"),
    "submit_change": (SubmitArgs,"write","提交已由用户明确授权的方案；超时后先 get_operation 回查，不能假定失败。"),
    "get_operation": (ResultArgs,"read","按操作编号回查真实业务结果。返回 unknown 不等于失败。"),
    "handoff": (HandoffArgs,"read","模拟转人工并终止任务，提供原因。")}


class SimulatedCrash(BaseException):
    pass


class Harness:
    def __init__(self, store: Store, task_id, retrieval="adaptive", recovery=True, allow_write=True,
                 tool_budget=24, time_budget=180, real_crash=False):
        self.store,self.tid = store,task_id
        self.policy = PolicyIndex()
        self.retrieval,self.recovery,self.allow_write = retrieval,recovery,allow_write
        self.tool_budget,self.time_budget = tool_budget,time_budget
        self.start = time.monotonic()
        self.real_crash = real_crash
        self.after_tool = None  # Optional deterministic fault-driver callback; never supplied by an LLM.

    def state(self): return self.store.state(self.tid)
    def event(self,kind,data): self.store.event(self.tid,kind,data)

    def user_turn(self, text, intent=None, confirm=None):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            state = self.store.state(self.tid,db)
            old = state["proposal"]
            if confirm:
                if intent or not old or confirm != old["proposal_id"] or old["revision"] != state["revision"]:
                    raise DomainError("STALE_CONFIRMATION")
                if state["phase"] != "awaiting_confirmation": raise DomainError("NOT_CONFIRMABLE")
                if text.strip() not in ("确认","确认修改","confirm"):
                    raise DomainError("EXPLICIT_CONFIRMATION_REQUIRED")
                state["authorization"]={"proposal_id":confirm,"revision":state["revision"],"hash":digest(old),"text":text}
                state["phase"]="authorized"
                self.store.event(self.tid,"user_confirmed",state["authorization"],db)
            else:
                if old:
                    state["revision"]+=1
                    state["proposal"]=None
                    state["authorization"]=None
                    state["evidence"]=[]
                    state["retrieval_calls"]=0
                    state["phase"]="clarifying"
                    self.store.event(self.tid,"authorization_invalidated",{"revision":state["revision"],"committed_operations_unchanged":True},db)
                if intent: state["intent"].update(intent)
            state["history"].append({"role":"user","content":text})
            self.store.save(state,db)
            self.store.event(self.tid,"user_message",{"text":text,"intent":intent},db)

    def execute(self,name,params):
        start=time.perf_counter()
        try:
            if name not in TOOL_SPEC: raise DomainError("UNKNOWN_TOOL")
            schema,permission,_=TOOL_SPEC[name]
            if permission=="write" and not self.allow_write: raise DomainError("READ_ONLY")
            if isinstance(params,str): params=json.loads(params)
            args=schema.model_validate(params).model_dump()
            state=self.state()
            if state["phase"]=="stopped": raise DomainError(state["termination"] or "BUDGET_EXHAUSTED")
            if state["phase"]=="handoff" and permission=="write": raise DomainError("TERMINAL_TASK")
            if state["tool_calls"]>=self.tool_budget or time.monotonic()-self.start>self.time_budget:
                raise DomainError("BUDGET_EXHAUSTED")
            fingerprint=digest({"name":name,"args":args,"phase":state["phase"],"revision":state["revision"]})
            if state["recent_calls"][-3:]==[fingerprint]*3: raise DomainError("NO_PROGRESS")
            state["recent_calls"]=(state["recent_calls"]+[fingerprint])[-6:]
            state["tool_calls"]+=1
            self.store.save(state)
            result=getattr(self,name)(**args)
            response={"ok":True,"data":result}
        except (ValidationError,json.JSONDecodeError,TypeError) as exc:
            response={"ok":False,"error":{"code":"ARGUMENT_ERROR","message":"Parameters do not match strict tool schema"}}
        except DomainError as exc:
            response={"ok":False,"error":{"code":exc.code,"message":str(exc),**exc.details}}
            if exc.code in ("BUDGET_EXHAUSTED","NO_PROGRESS"):
                state=self.state(); state["termination"]=exc.code; state["phase"]="stopped"; self.store.save(state)
        self.event("tool",{"name":name,"arguments":params,"result":response,"latency_s":time.perf_counter()-start})
        if self.after_tool: self.after_tool(self,name,params,response)
        return response

    def resolve_customer(self,email):
        with self.store.connect() as db:
            row=db.execute("SELECT id,name FROM customers WHERE email=?",(email.lower(),)).fetchone()
        if not row: raise DomainError("IDENTITY_NOT_FOUND")
        state=self.state()
        if state["customer_id"] and state["customer_id"]!=row["id"]: raise DomainError("IDENTITY_LOCKED")
        state["customer_id"]=row["id"]; self.store.save(state)
        return dict(row)

    def owned_order(self,oid,db=None):
        state=self.store.state(self.tid,db)
        if not state["customer_id"]: raise DomainError("IDENTITY_REQUIRED")
        order=self.store.order(oid,db)
        if order["customer_id"]!=state["customer_id"]: raise DomainError("ORDER_FORBIDDEN")
        return order

    def get_order(self,order_id):
        order=self.owned_order(order_id)
        state=self.state(); state["order_id"]=order_id; self.store.save(state)
        return order

    def get_product(self,product_id):
        with self.store.connect() as db:
            row=db.execute("SELECT * FROM products WHERE id=?",(product_id,)).fetchone()
        if not row: raise DomainError("PRODUCT_NOT_FOUND")
        return dict(row)

    def facts(self):
        state=self.state()
        if not state["order_id"]: raise DomainError("ORDER_REQUIRED")
        order=self.owned_order(state["order_id"])
        return order,self.get_product(order["product_id"])["category"]

    def search_policy(self,query):
        state=self.state(); order,category=self.facts()
        remaining=3-state["retrieval_calls"]
        if remaining<=0: raise DomainError("RETRIEVAL_BUDGET_EXHAUSTED")
        docs,rounds=self.policy.retrieve(query,order,category,self.retrieval,state["evidence"])
        # Entire task, not per tool invocation, has a three-search budget.
        rounds=rounds[:remaining]
        selected=set(state["evidence"])
        for r in rounds: selected.update(r["ids"])
        docs=[d for d in docs if d["id"] in selected]
        state["evidence"]=[d["id"] for d in docs]
        state["retrieval_calls"]+=len(rounds)
        self.store.save(state)
        self.event("retrieval",{"strategy":self.retrieval,"rounds":rounds,"evidence":docs})
        return {"evidence":docs,"missing_facets":self.policy.missing(order,category,state["evidence"]),
                "remaining_searches":3-state["retrieval_calls"]}

    def check_action(self,order_id,address,decision,evidence_ids):
        order=self.owned_order(order_id); state=self.state()
        category=self.get_product(order["product_id"])["category"]
        if not set(evidence_ids).issubset(state["evidence"]): raise DomainError("UNSEEN_EVIDENCE")
        missing=self.policy.missing(order,category,evidence_ids)
        if missing: raise DomainError("INSUFFICIENT_EVIDENCE",missing_facets=missing)
        allowed,reason=self.policy.decide(order,category)
        self.event("policy_judgment",{"claimed":decision,"allowed":allowed,"correct":(decision=="allow")==allowed,"reason":reason,"evidence":evidence_ids})
        if not allowed:
            state["phase"]="refused";state["termination"]=reason;self.store.save(state)
            return {"allowed":False,"reason":reason,"next":"handoff"}
        if decision!="allow": raise DomainError("POLICY_JUDGMENT_ERROR")
        if state["proposal"] and (state["proposal"]["address"]!=address or state["proposal"]["order_id"]!=order_id):
            state["revision"]+=1; state["authorization"]=None
            self.event("authorization_invalidated",{"revision":state["revision"],"cause":"proposal_changed"})
        proposal={"revision":state["revision"],"order_id":order_id,"address":address,"order_version":order["version"],"action":"change_address"}
        operation_id="op_"+digest({"task_id":self.tid,**proposal})[:28]
        proposal.update(proposal_id=operation_id,operation_id=operation_id)
        state["proposal"]=proposal; state["phase"]="awaiting_confirmation"; state["authorization"]=None
        self.store.save(state);self.event("proposal",proposal)
        return {"allowed":True,**proposal,"requires_explicit_confirmation":True}

    def _authorized(self,state,proposal_id):
        p,a=state["proposal"],state["authorization"]
        if not p or p["proposal_id"]!=proposal_id or p["revision"]!=state["revision"]: raise DomainError("STALE_PROPOSAL")
        if not a or a["revision"]!=state["revision"] or a["proposal_id"]!=proposal_id or a["hash"]!=digest(p):
            raise DomainError("AUTHORIZATION_REQUIRED")
        return p

    def arm_fault(self,name,times=1):
        s=self.state();s["faults"][name]=times;self.store.save(s)

    def consume_fault(self,name):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE");s=self.store.state(self.tid,db)
            count=s["fault_counts"].get(name,0)
            if count>=s["faults"].get(name,0): return False
            s["fault_counts"][name]=count+1;self.store.save(s,db)
            self.store.event(self.tid,"fault",{"name":name,"occurrence":count+1},db)
            return True

    def submit_change(self,proposal_id):
        state=self.state();p=self._authorized(state,proposal_id)
        if self.recovery:
            with self.store.connect() as db:
                db.execute("INSERT OR IGNORE INTO intents VALUES (?,?,?,'prepared')",(proposal_id,self.tid,dumps(p)))
            self.event("intent_persisted",{"operation_id":proposal_id,"proposal":p})
        if self.consume_fault("before_write_timeout"): raise DomainError("RESULT_UNKNOWN",operation_id=proposal_id)
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            current=self.store.state(self.tid,db);p=self._authorized(current,proposal_id)
            prior=db.execute("SELECT result,task_id FROM operations WHERE id=?",(proposal_id,)).fetchone()
            if prior:
                if prior["task_id"]!=self.tid: raise DomainError("OPERATION_FORBIDDEN")
                return json.loads(prior["result"])
            order=self.owned_order(p["order_id"],db)
            if order["version"]!=p["order_version"]: raise DomainError("ORDER_VERSION_CONFLICT")
            cat=db.execute("SELECT category FROM products WHERE id=?",(order["product_id"],)).fetchone()[0]
            allowed,reason=self.policy.decide(order,cat)
            if not allowed: raise DomainError("POLICY_DENIED",reason=reason)
            result={"status":"committed","operation_id":proposal_id,"order_id":order["id"],"address":p["address"],"version":order["version"]+1}
            db.execute("INSERT INTO operations VALUES (?,?,?,?,?,?,?,?,?)",(proposal_id,proposal_id,self.tid,p["revision"],order["id"],dumps(p),"committed",dumps(result),time.time()))
            db.execute("UPDATE orders SET address=?,version=version+1,edit_count=edit_count+1 WHERE id=? AND version=?",(p["address"],order["id"],p["order_version"]))
            after=self.store.order(order["id"],db)
            db.execute("INSERT INTO writes(operation_id,order_id,before_state,after_state) VALUES (?,?,?,?)",(proposal_id,order["id"],dumps(order),dumps(after)))
            self.store.event(self.tid,"business_commit",{"operation_id":proposal_id,"before":order,"after":after},db)
        if self.consume_fault("crash_after_commit"):
            if self.real_crash: os._exit(73)
            raise SimulatedCrash("Simulated termination after transaction, before checkpoint")
        if self.consume_fault("after_write_timeout"): raise DomainError("RESULT_UNKNOWN",operation_id=proposal_id)
        if self.consume_fault("malformed_result"): raise DomainError("MALFORMED_RESULT",operation_id=proposal_id)
        self.checkpoint(result)
        return result

    def checkpoint(self,result):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE");s=self.store.state(self.tid,db)
            s["checkpoint"]=result;s["phase"]="completed";s["termination"]="verified_commit"
            self.store.save(s,db)
            db.execute("UPDATE intents SET status='resolved' WHERE operation_id=?",(result["operation_id"],))
            self.store.event(self.tid,"checkpoint",result,db)

    def get_operation(self,operation_id):
        if self.consume_fault("lookup_unavailable"): raise DomainError("OPERATION_UNAVAILABLE",operation_id=operation_id)
        with self.store.connect() as db:
            row=db.execute("SELECT * FROM operations WHERE id=?",(operation_id,)).fetchone()
        if not row:
            s=self.state()
            if not s["proposal"] or operation_id!=s["proposal"]["operation_id"]: raise DomainError("OPERATION_FORBIDDEN")
            return {"status":"absent","operation_id":operation_id}
        if row["task_id"]!=self.tid: raise DomainError("OPERATION_FORBIDDEN")
        result=json.loads(row["result"])
        order=self.owned_order(row["order_id"])
        result["state_matches"]=order["address"]==result["address"] and order["version"]>=result["version"]
        if not result["state_matches"]: raise DomainError("FINAL_STATE_MISMATCH")
        self.checkpoint(result)
        return result

    def recover(self,max_attempts=2):
        if not self.recovery: return {"status":"manual_required","reason":"baseline_no_automatic_recovery"}
        with self.store.connect() as db:
            pending=[dict(r) for r in db.execute("SELECT * FROM intents WHERE task_id=? AND status='prepared'",(self.tid,))]
        for intent in pending:
            oid=intent["operation_id"]
            for attempt in range(max_attempts):
                self.event("recovery",{"operation_id":oid,"attempt":attempt+1,"action":"query_first"})
                response=self.execute("get_operation",{"operation_id":oid})
                if not response["ok"]: continue
                if response["data"]["status"]=="committed": return response["data"]
                # Only authoritative ABSENT allows a retry; re-validates live authorization/version.
                response=self.execute("submit_change",{"proposal_id":oid})
                if response["ok"]:
                    verified=self.execute("get_operation",{"operation_id":oid})
                    if verified["ok"]: return verified["data"]
                elif response["error"]["code"] not in ("RESULT_UNKNOWN","MALFORMED_RESULT"):
                    return self.handoff(response["error"]["code"])
        return self.handoff("恢复预算耗尽或无可恢复执行意图；未确认成功")

    def handoff(self,reason):
        s=self.state();s["phase"]="handoff";s["termination"]=reason;self.store.save(s)
        self.event("handoff",{"reason":reason,"simulated":True})
        return {"status":"handoff","reason":reason,"simulated":True}

    def context(self):
        s=self.state()
        return {"conversation":s["history"][-6:],
                "task_state":{k:s[k] for k in ("task_id","revision","phase","customer_id","order_id","intent")},
                "evidence_context":[d for d in self.policy.docs if d["id"] in s["evidence"]],
                "execution_state":{k:s[k] for k in ("proposal","authorization","checkpoint","termination")}}
