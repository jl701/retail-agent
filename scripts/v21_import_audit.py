"""Read-only import diagnostics. Records code origins, never arguments or environment secrets."""
import sys,os,json,traceback
from pathlib import Path
root=Path(__file__).resolve().parents[1]
out=root/'results/v21/qwen_import_audit.json'
if out.exists():raise SystemExit('Refusing overwrite')
events=[]
def audit(kind,args):
    if kind=='subprocess.Popen':
        events.append({'kind':kind,'executable':Path(str(args[0])).name,'python_parent_pid':os.getpid(),
                       'stack':[{'file':Path(x.filename).name,'function':x.name} for x in traceback.extract_stack(limit=12)[:-1]]})
    elif kind=='socket.getaddrinfo':events.append({'kind':kind,'host':str(args[0]),'port':args[1]})
sys.addaudithook(audit)
import qwen_agent
receipt={'pid':os.getpid(),'parent_pid':os.getppid(),'entrypoint':'unchanged Python import through exec_command PowerShell','optout':os.environ.get('POWERSHELL_TELEMETRY_OPTOUT'),'events':events,'scope':'Python process only; not historical Visual Studio attribution'}
out.write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(receipt,ensure_ascii=False))
