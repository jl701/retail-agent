"""Typed business goals, conditions, DAG nodes and verified response contracts."""
from __future__ import annotations
from typing import Literal
from pydantic import BaseModel,ConfigDict,Field,model_validator

Action=Literal['query','change_address','cancel_order','request_return','return_consultation']
class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)

class Condition(Strict):
    status: Literal['pending','shipped','delivered','cancelled']|None=None
    policy_allowed: bool=False
    after_node: str|None=None
    after_status: Literal['completed','refused','skipped']|None=None
    @model_validator(mode='after')
    def paired_branch(self):
        if bool(self.after_node)!=bool(self.after_status): raise ValueError('Both branch fields are required')
        return self

class Goal(Strict):
    id: str=Field(pattern=r'^[A-Za-z][A-Za-z0-9_-]{0,30}$')
    action: Action
    order_id: str=Field(min_length=1,max_length=40)
    address: str|None=Field(default=None,max_length=150)
    reason: str|None=Field(default=None,max_length=200)
    depends_on: list[str]=Field(default_factory=list,max_length=12)
    condition: Condition=Field(default_factory=Condition)

class Request(Strict):
    email: str|None=Field(default=None,max_length=100)
    message: str=Field(min_length=1,max_length=4000)
    goals: list[Goal]=Field(default_factory=list,max_length=12)
    history: list[dict[str,str]]=Field(default_factory=list,max_length=100)
    confirmed_ids: list[str]=Field(default_factory=list,max_length=12)
    escalation: bool=False
    missing_fields: list[str]=Field(default_factory=list,max_length=10)
    @model_validator(mode='after')
    def unique(self):
        if len({g.id for g in self.goals})!=len(self.goals): raise ValueError('Duplicate goal ids')
        return self

class PlanSpec(Strict):
    goals: list[Goal]=Field(max_length=12)
    missing_fields: list[str]=Field(default_factory=list,max_length=10)
    escalation: bool=False

class NodeReply(Strict):
    status: Literal['query','proposal','completed','refused','handoff','clarification','skipped','cancelled']
    node_id: str
    order_id: str
    action: Action
    message: str=Field(min_length=1,max_length=800)
    proposal_id: str|None=None
    address: str|None=None
    order_status: str|None=None
    return_id: str|None=None
    missing_fields: list[str]=Field(default_factory=list)
