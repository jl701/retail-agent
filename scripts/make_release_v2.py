"""Package tracked code/evidence + simulated DB snapshots + all local Git history; no credentials."""
import argparse,hashlib,json,os,shutil,sqlite3,subprocess,sys,zipfile
from contextlib import closing
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
DEST=Path(os.environ['TEMP'])/'retailagent_v2_20261206_release'

def main(destination=None):
    global DEST
    if destination:DEST=Path(destination).resolve()
    if DEST.exists():raise SystemExit('Release directory exists; use a new explicitly named version')
    if subprocess.check_output(['git','status','--porcelain'],cwd=ROOT,text=True).strip():raise SystemExit('Commit reviewed changes before release')
    DEST.mkdir();stage=DEST/'stage';stage.mkdir();commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    files=subprocess.check_output(['git','ls-files','-z'],cwd=ROOT).decode('utf-8').split('\0');entries=[]
    for rel in filter(None,files):
        src=ROOT/rel
        if not src.is_file():continue
        if src.name.startswith('.env') or any(part in ('.venv','__pycache__','.git') for part in Path(rel).parts):continue
        target=stage/rel;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,target)
    # These are simulation-only experiment databases and the budget ledger, never credentials.
    for base in (ROOT/'runtime/live',ROOT/'runtime/offline-experiment-v1',ROOT/'runtime/policy',ROOT/'runtime/v2'):
        if not base.exists():continue
        for src in base.rglob('*.db'):
            target=stage/src.relative_to(ROOT);target.parent.mkdir(parents=True,exist_ok=True)
            with closing(sqlite3.connect(src)) as source,closing(sqlite3.connect(target)) as dest:source.backup(dest)
    target=stage/'runtime/usage.db';target.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(ROOT/'runtime/usage.db')) as source,closing(sqlite3.connect(target)) as dest:source.backup(dest)
    bundle=stage/'RetailAgent_V1_V2.bundle';subprocess.run(['git','bundle','create',str(bundle),'--all'],cwd=ROOT,check=True,capture_output=True)
    subprocess.run(['git','bundle','verify',str(bundle)],cwd=ROOT,check=True,capture_output=True)
    forbidden=[os.environ[k].encode() for k in ('DEEPSEEK_API_KEY','INTERVIEW_API_KEY') if os.environ.get(k)]
    for p in sorted(stage.rglob('*')):
        if not p.is_file():continue
        data=p.read_bytes()
        if any(key in data for key in forbidden):raise RuntimeError('Credential scan failed; refusing deliverable')
        entries.append({'path':str(p.relative_to(stage)).replace('\\','/'),'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()})
    manifest={'release_commit':commit,'branch':'codex/retail-agent-v2','v1_commit':'e4aab73715c4a85bb0d8b57720a86ec87ee90f0e','files':entries,'credentials_included':False,
        'official_upstream':'Separate external repository not bundled; pinned source and clone instructions retained','budget':'runtime/usage.db must not be reset for further authorized calls'}
    (stage/'RELEASE_MANIFEST_V2.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    archive=DEST/'RetailAgent_V2_20261206.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for p in stage.rglob('*'):
            if p.is_file():z.write(p,'RetailAgent_V2/'+str(p.relative_to(stage)).replace('\\','/'))
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        for entry in entries:assert hashlib.sha256(z.read('RetailAgent_V2/'+entry['path'])).hexdigest()==entry['sha256']
    for src,dst in [('RESUME_EVIDENCE_REPORT.md','RESUME_EVIDENCE_REPORT_V2.md'),('CANDIDATE_CV.md','CANDIDATE_CV_V2.md'),('INTERVIEW_GUIDE.md','INTERVIEW_GUIDE_V2.md'),('results/v2/trace_review.html','RetailAgent_V2_Trace_Review.html')]:shutil.copyfile(ROOT/src,DEST/dst)
    receipt={'commit':commit,'archive':str(archive),'bytes':archive.stat().st_size,'entries':len(entries),'sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'delivery_files':[str(p) for p in DEST.iterdir() if p.is_file()]}
    (DEST/'delivery_receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(receipt))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--destination');main(p.parse_args().destination)
