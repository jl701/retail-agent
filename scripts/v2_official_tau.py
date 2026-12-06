"""Unmodified original tau-bench retail environment + Qwen native loop + ledger transport.

Only the LLM transport import is adapted. Original tools/tasks/user prompt/reward stay intact.
This two-task DeepSeek user pilot is NOT a leaderboard reproduction or a V2 DAG score.
"""
from __future__ import annotations
import asyncio,hashlib,json,random,subprocess,sys,time,types
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from retail_agent.provider import ROOT,MODEL,BudgetExceeded
from retail_agent.v2.transport import AsyncDeepSeek,SyncBridge
from retail_agent.agent import to_native

COMMIT='59a200c6d575d595120f1cb70fea53cef0632f6b'
UPSTREAM=ROOT/'runtime'/'tau-bench-official'
def dump(p,x):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding='utf-8')

def run_task(index,bridge,out):
    from tau_bench.envs.retail import MockRetailDomainEnv
    from tau_bench.types import Action
    from qwen_agent.agents.fncall_agent import FnCallAgent
    from qwen_agent.llm.base import BaseChatModel
    from qwen_agent.llm.schema import Message,FunctionCall
    from qwen_agent.tools.base import BaseTool
    events=[];calls=0;done=False;reward=None;error=None;reward_info=None
    def completion(*,messages,**kwargs):
        nonlocal calls
        calls+=1
        if calls>60:raise BudgetExceeded('Official pilot call cap')
        raw,meta=bridge.complete(messages,max_tokens=700)
        msg=raw['choices'][0]['message'];value=types.SimpleNamespace(content=msg.get('content',''),model_dump=lambda:msg)
        events.append({'kind':'user_model','usage':meta,'message':msg})
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=value)],_hidden_params={'response_cost':meta['cost_upper_cny']})
    # envs.user imports exactly completion. This adapter never invokes LiteLLM networking/telemetry.
    import tau_bench.envs.user as user_module
    user_module.completion=completion
    env=None;messages=[];started=time.perf_counter()
    try:
        random.seed(10)
        env=MockRetailDomainEnv(user_strategy='llm',user_model=MODEL,user_provider='deepseek',task_split='test',task_index=index)
        observation=env.reset(task_index=index).observation
        class Tool(BaseTool):
            def __init__(self,spec):
                fn=spec['function'];self.name=fn['name'];self.description=fn['description'];self.parameters=fn['parameters'];super().__init__()
            def call(self,params,**kwargs):
                nonlocal done,reward,reward_info
                arguments=json.loads(params) if isinstance(params,str) else params
                result=env.step(Action(name=self.name,kwargs=arguments))
                events.append({'kind':'official_tool','name':self.name,'arguments':arguments if self.name!='think' else {'thought':'[internal reasoning omitted]'},'observation':result.observation})
                if result.done:done=True;reward=result.reward;reward_info=result.info.reward_info.model_dump() if result.info.reward_info else None
                return result.observation
        class Model(BaseChatModel):
            def __init__(self):super().__init__({'model':MODEL,'generate_cfg':{'use_raw_api':True,'max_retries':0,'max_input_tokens':0}})
            def raw_chat(self,messages,functions=None,stream=True,generate_cfg=None):
                nonlocal calls
                calls+=1
                if calls>60:raise BudgetExceeded('Official pilot call cap')
                if done:yield [Message(role='assistant',content='Task finished.')];return
                raw,meta=bridge.complete(to_native(messages),[{'type':'function','function':f} for f in functions or []],max_tokens=700)
                msg=raw['choices'][0]['message'];events.append({'kind':'agent_model','usage':meta,'message':{k:v for k,v in msg.items() if k!='reasoning_content'}})
                toolcalls=msg.get('tool_calls') or []
                yield [Message(role='assistant',content=(msg.get('content') or '') if i==0 else '',function_call=FunctionCall(**c['function']),extra={'function_id':c['id']}) for i,c in enumerate(toolcalls)] if toolcalls else [Message(role='assistant',content=msg.get('content') or '')]
            def _chat_with_functions(self,messages,functions,stream,delta_stream,generate_cfg,lang):return self.raw_chat(messages,functions,stream,generate_cfg)
            def _chat_stream(self,messages,delta_stream,generate_cfg):return self.raw_chat(messages,generate_cfg=generate_cfg)
            def _chat_no_stream(self,messages,generate_cfg):return list(self.raw_chat(messages,generate_cfg=generate_cfg))[-1]
        agent=FnCallAgent(function_list=[Tool(t) for t in env.tools_info],llm=Model(),system_message=env.wiki+'\n'+'\n'.join(env.rules))
        for turn in range(30):
            messages.append({'role':'user','content':observation});outputs=[]
            for outputs in agent.run(messages=messages):pass
            messages.extend(outputs)
            if done:break
            answers=[m['content'] for m in outputs if m.get('role')=='assistant' and not m.get('function_call')]
            if not answers:raise RuntimeError('No customer response')
            response=env.step(Action(name='respond',kwargs={'content':answers[-1]}));observation=response.observation
            events.append({'kind':'official_user_turn','observation':observation,'done':response.done})
            if response.done:done=True;reward=response.reward;reward_info=response.info.reward_info.model_dump() if response.info.reward_info else None;break
        if not done:error='TURN_LIMIT'
    except Exception as exc:error=type(exc).__name__+': '+str(exc)[:180]
    row={'task_index':index,'split':'test','done':done,'reward':reward,'success':done and reward==1,'error':error,'latency_s':time.perf_counter()-started,'model_calls':calls}
    dump(out/f'task_{index}.json',{'row':row,'events':events,'original_reward_info':reward_info})
    print('official',row,flush=True);return row

async def main():
    out=ROOT/'results'/'v2'/'official_tau_01'
    if out.exists():raise SystemExit('Refusing overwrite')
    out.mkdir();actual=subprocess.check_output(['git','-C',str(UPSTREAM),'rev-parse','HEAD'],text=True).strip()
    if actual!=COMMIT:raise RuntimeError('Upstream commit mismatch')
    if subprocess.check_output(['git','-C',str(UPSTREAM),'status','--porcelain'],text=True).strip():raise RuntimeError('Upstream modified')
    files={str(p.relative_to(UPSTREAM)).replace('\\','/'):hashlib.sha256(p.read_bytes()).hexdigest() for p in (UPSTREAM/'tau_bench').rglob('*') if p.is_file() and '__pycache__' not in str(p)}
    dump(out/'registration.json',{'repository':'sierra-research/tau-bench','commit':COMMIT,'task_indices':[0,1],'split':'test','repetitions':1,'seed':10,'user_model':MODEL,'agent_model':MODEL,'user_strategy':'original llm','agent':'Qwen FnCallAgent with original tool schemas','max_combined_calls_per_task':60,'files':files,'scoring':'original Env.calculate_reward; no changes','limitation':'two-task integration pilot; not original-paper model pair, not tau2 or tau3, not the local V2 DAG environment'})
    sys.path.insert(0,str(UPSTREAM))
    shim=types.ModuleType('litellm');shim.completion=lambda **kw:(_ for _ in ()).throw(RuntimeError('Unbound transport'));sys.modules['litellm']=shim
    transport=AsyncDeepSeek(concurrency=1);rows=[];before=transport.ledger.summary()
    try:
        for index in (0,1):
            bridge=SyncBridge(transport,asyncio.get_running_loop(),f'official_tau_01_{index}',lambda k,v:None)
            rows.append(await asyncio.to_thread(run_task,index,bridge,out))
    finally:await transport.close()
    usage=[r for r in transport.ledger.summary()['rows'] if r['run_id'] in ('official_tau_01_0','official_tau_01_1')]
    dump(out/'summary.json',{'rows':rows,'successes':sum(r['success'] for r in rows),'tasks':2,'cost_upper_cny':sum(r['charge'] if r['charge'] is not None else r['reserved'] for r in usage)})
if __name__=='__main__':asyncio.run(main())
