"""V2.1 release: original tracked artifacts, consistent simulation DBs, full Git history."""
import argparse,hashlib,json,os,shutil,sqlite3,subprocess,sys,zipfile
from contextlib import closing
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def main(destination):
    dest=Path(destination).resolve()
    allowed=Path(os.environ['TEMP']).resolve()
    if not (dest.is_relative_to(allowed) or dest.is_relative_to(ROOT/'runtime/releases')):raise SystemExit('Release destination must stay in temp or project runtime/releases')
    if dest.exists():raise SystemExit('Refusing overwrite')
    if subprocess.check_output(['git','status','--porcelain'],cwd=ROOT,text=True).strip():raise SystemExit('Commit reviewed changes first')
    dest.mkdir(parents=True);stage=dest/'stage';stage.mkdir();commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    for rel in filter(None,subprocess.check_output(['git','ls-files','-z'],cwd=ROOT).decode('utf-8').split('\0')):
        src=ROOT/rel
        if not src.is_file() or src.name.startswith('.env'):continue
        target=stage/rel;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,target)
    for name in ('live','offline-experiment-v1','policy','v2','v21'):
        base=ROOT/'runtime'/name
        if not base.exists():continue
        for src in base.rglob('*.db'):
            target=stage/src.relative_to(ROOT);target.parent.mkdir(parents=True,exist_ok=True)
            with closing(sqlite3.connect(src)) as source,closing(sqlite3.connect(target)) as sink:source.backup(sink)
    target=stage/'runtime/usage.db';target.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(ROOT/'runtime/usage.db')) as source,closing(sqlite3.connect(target)) as sink:source.backup(sink)
    bundle=stage/'RetailAgent_V1_V2_V21.bundle'
    subprocess.run(['git','bundle','create',str(bundle),'--all'],cwd=ROOT,check=True,capture_output=True)
    subprocess.run(['git','bundle','verify',str(bundle)],cwd=ROOT,check=True,capture_output=True)
    keys=[os.environ[k].encode() for k in ('DEEPSEEK_API_KEY','INTERVIEW_API_KEY') if os.environ.get(k)];entries=[]
    for p in sorted(stage.rglob('*')):
        if not p.is_file():continue
        data=p.read_bytes()
        if any(k in data for k in keys):raise RuntimeError('Credential scan failed; refusing release')
        entries.append({'path':str(p.relative_to(stage)).replace('\\','/'),'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()})
    manifest={'release_commit':commit,'branch':'codex/retail-agent-v2-eval','formal_custom_commit':'df38d2359ef6f8385d65e725a62c1d9ea26d457a',
              'official_scored_commit':'cfdbc4325c4e90232800123b340f94f1d356db17','http_optimized_commit':'fe6dbf965433a8b15c2baafe079c6009fe5a5b2d',
              'files':entries,'credentials_included':False,'upstream':'Official tau-bench is a separately synced external repository; not duplicated. Pinned commit/hash manifest and original observations retained.',
              'budget':'Never reset runtime/usage.db when continuing the cumulative CNY50 authorization.'}
    (stage/'RELEASE_MANIFEST_V21.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    archive=dest/'RetailAgent_V21_20261206.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for p in stage.rglob('*'):
            if p.is_file():z.write(p,'RetailAgent_V21/'+str(p.relative_to(stage)).replace('\\','/'))
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        for e in entries:assert hashlib.sha256(z.read('RetailAgent_V21/'+e['path'])).hexdigest()==e['sha256']
    for src,name in [('RESUME_EVIDENCE_REPORT.md','RESUME_EVIDENCE_REPORT_V21.md'),('CANDIDATE_CV.md','CANDIDATE_CV_V21.md'),('INTERVIEW_GUIDE.md','INTERVIEW_GUIDE_V21.md'),('results/v21/trace_review.html','RetailAgent_V21_Trace_Review.html')]:shutil.copyfile(ROOT/src,dest/name)
    receipt={'commit':commit,'archive':str(archive),'bytes':archive.stat().st_size,'entries':len(entries),'sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'files':[str(p) for p in dest.iterdir() if p.is_file()]}
    (dest/'delivery_receipt.json').write_text(json.dumps(receipt,indent=2),encoding='utf-8');print(json.dumps(receipt))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--destination',required=True);main(p.parse_args().destination)
