"""Local planner demo; never auto-confirms a write proposal."""
import argparse
import asyncio
import json
import uuid
from retail_agent.v2.schema import Request
from retail_agent.v2.business import BusinessStore
from .common import RUNTIME
from .planner import LocalPlanner,begin_local

async def main(args):
    store=BusinessStore(RUNTIME/'demo'/f'{uuid.uuid4().hex}.db')
    store.seed_orders([{'id':'O710001','status':'pending'},{'id':'O710002','status':'shipped'},
                       {'id':'O710003','status':'delivered','delivered_at':'2026-12-01'}])
    planner=LocalPlanner(args.backend)
    engine,result,trace=await begin_local(planner,Request(email='lin@example.test',message=args.message),store,'demo')
    print(json.dumps({'planning':trace,'result':result,'note':'No write is confirmed by this demo.'},ensure_ascii=False,indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--backend',choices=['base','sft','sft_grpo','continued_sft'],default='sft_grpo')
    p.add_argument('--message',required=True);asyncio.run(main(p.parse_args()))
