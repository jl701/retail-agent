"""One official request with metadata-only network auditing; no security setting changes."""
import sys,os,json,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
events=[]
def audit(event,args):
    if event=='socket.getaddrinfo':events.append({'event':event,'host':str(args[0]),'port':args[1]})
    elif event=='socket.connect':events.append({'event':event,'address':str(args[1])})
    elif event=='subprocess.Popen':events.append({'event':event,'executable':Path(str(args[0])).name})
sys.addaudithook(audit)
import asyncio
from retail_agent.provider import Ledger
from retail_agent.v2.transport import AsyncDeepSeek

async def main():
    out=ROOT/'results/v21/environment_probe_01.json'
    if out.exists():raise SystemExit('Refusing overwrite')
    receipt={'python_pid':os.getpid(),'parent_pid':os.getppid(),'python_executable':sys.executable,
             'inherited_powershell_telemetry_optout':os.environ.get('POWERSHELL_TELEMETRY_OPTOUT'),
             'entrypoint':'same tools.exec_command PowerShell; no entrypoint change','success':False}
    if receipt['inherited_powershell_telemetry_optout']!='1':raise RuntimeError('Expected pre-existing optout missing')
    before=Ledger().summary();provider=AsyncDeepSeek(concurrency=1,max_attempts=1)
    async def observe(request):
        receipt.setdefault('http_requests',[]).append({'host':request.url.host,'path':request.url.path,'method':request.method})
    provider.client.event_hooks['request']=[observe]
    started=time.perf_counter()
    try:
        import qwen_agent  # Include framework import in the audit; no model/tool execution here.
        raw,meta=await provider.complete([{'role':'user','content':'Reply exactly READY.'}],max_tokens=16,run_id='v21_environment_probe_01',phase='v21_environment_probe')
        receipt.update(success=raw['choices'][0]['message'].get('content','').strip()=='READY',usage=meta)
    except Exception as exc:receipt['error']=type(exc).__name__+': '+str(exc)[:180]
    finally:
        await provider.close();receipt['elapsed_s']=time.perf_counter()-started;receipt['network_events']=events
        after=Ledger().summary();receipt['conservative_cost_delta_cny']=after['conservative_spend_cny']-before['conservative_spend_cny']
        out.write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(receipt,ensure_ascii=False),flush=True)
if __name__=='__main__':asyncio.run(main())
