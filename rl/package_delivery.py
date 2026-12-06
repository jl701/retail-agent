"""Allowlisted release: tracked source/history, evidence and real adapters.

Never packages environment variables, credentials, public base weights or venvs.
Original local optimizer checkpoints remain untouched.
"""
import json,subprocess,zipfile
from datetime import datetime,timezone,timedelta
from .common import ROOT,RESULTS,RUNTIME,dump,sha

def main():
    if subprocess.check_output(['git','status','--porcelain'],cwd=ROOT,text=True).strip():
        raise SystemExit('Commit final source/evidence before packaging')
    lock=json.loads((RESULTS/'selection_lock.json').read_text(encoding='utf-8'))
    audit=json.loads((RESULTS/'delivery_audit.json').read_text(encoding='utf-8'))
    assert audit['integration']['all_requested_examples_present']
    stamp=datetime.now(timezone(timedelta(hours=8))).strftime('%Y%m%d_%H%M%S')
    out=RUNTIME/'delivery'/stamp;out.mkdir(parents=True,exist_ok=False)
    bundle=out/'RetailAgent_all_history.bundle'
    subprocess.run(['git','bundle','create',str(bundle),'--all'],cwd=ROOT,check=True)
    subprocess.run(['git','bundle','verify',str(bundle)],cwd=ROOT,check=True)
    tracked=subprocess.check_output(['git','ls-files','-z'],cwd=ROOT).decode('utf-8').split('\0')
    sources=[(ROOT/p,p) for p in tracked if p and (ROOT/p).is_file()]
    source_archive=out/'RetailAgent_RL_source_evidence.zip'
    with zipfile.ZipFile(source_archive,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for path,relative in sources:z.write(path,relative)
        z.write(bundle,'RetailAgent_all_history.bundle')
        for path in (RUNTIME/'logs').glob('*.log'):z.write(path,'runtime/rl/logs/'+path.name)
        for path in (RUNTIME/'integration').glob('*/business.db'):z.write(path,str(path.relative_to(ROOT)).replace('\\','/'))
    entries=[]
    for backend,record in lock['adapters'].items():
        directory=ROOT/record['path']
        assert sha(directory/'adapter_model.safetensors')==record['sha256']
        destination=out/f'RetailAgent_RL_{backend}_adapter.zip'
        with zipfile.ZipFile(destination,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=4) as z:
            for path in directory.iterdir():
                if path.is_file():z.write(path,str(path.relative_to(ROOT)).replace('\\','/'))
            z.write(RESULTS/'environment.json','results/rl/environment.json')
            z.write(RESULTS/'selection_lock.json','results/rl/selection_lock.json')
            license_file=RUNTIME/'base_model/LICENSE'
            if license_file.exists():z.write(license_file,'MODEL_LICENSE')
        entries.append({'file':str(destination),'bytes':destination.stat().st_size,'sha256':sha(destination),'backend':backend})
    entries.insert(0,{'file':str(source_archive),'bytes':source_archive.stat().st_size,'sha256':sha(source_archive),'contents':'All tracked source/evidence, full Git history, RL logs, integration databases'})
    local_checkpoints=[{'path':str(p.relative_to(ROOT)).replace('\\','/'),'bytes':p.stat().st_size}
        for p in (RUNTIME/'checkpoints').rglob('*') if p.is_file()]
    manifest={'branch':subprocess.check_output(['git','branch','--show-current'],cwd=ROOT,text=True).strip(),
        'commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        'archives':entries,'local_resume_checkpoints_preserved':local_checkpoints,
        'public_base_model':'Qwen/Qwen3-0.6B at c1899de289a04d12100db370d81485cdf75e47ca; download separately',
        'scope':'No secrets, venvs or paid services. Final adapters contain actual learned weights. Optimizer checkpoints preserved locally, not duplicated in the compact model archives.'}
    dump(out/'RELEASE_MANIFEST.json',manifest)
    print(json.dumps({'output':str(out),'commit':manifest['commit'],'archives':entries},indent=2))

if __name__=='__main__':main()
