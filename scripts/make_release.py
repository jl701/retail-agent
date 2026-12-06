"""Package source, evidence and consistent synthetic databases without credentials."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();out=args.output.resolve();out.mkdir(parents=True,exist_ok=True)
    archive=out/'RetailAgent_20261206.zip'
    if archive.exists(): raise SystemExit('Refusing to overwrite an existing release archive')
    files=[Path(p) for p in subprocess.check_output(['git','ls-files','-z'],cwd=ROOT).decode().split('\0') if p]
    head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    expected=[os.environ.get(k,'').encode() for k in ('DEEPSEEK_API_KEY','INTERVIEW_API_KEY') if os.environ.get(k)]
    if not expected: raise SystemExit('Credential not available for exact-value secret scan')
    def check(data,name):
        if any(key in data for key in expected): raise RuntimeError('Sensitive value found in '+name)
    hashes={}
    with zipfile.ZipFile(archive,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for path in files:
            data=(ROOT/path).read_bytes();check(data,str(path))
            hashes[path.as_posix()]=hashlib.sha256(data).hexdigest()
            z.writestr('retail-task-agent/'+path.as_posix(),data)
        databases=[ROOT/'runtime/usage.db',*sorted((ROOT/'runtime/live').glob('*.db'))]
        with tempfile.TemporaryDirectory(prefix='database-snapshot-',dir=out) as tmp:
            assert Path(tmp).resolve().is_relative_to(out)
            for i,source in enumerate(databases):
                copy=Path(tmp)/(str(i)+'.db')
                with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as src:
                    with closing(sqlite3.connect(copy)) as dst: src.backup(dst)
                data=copy.read_bytes();relative=source.relative_to(ROOT).as_posix();check(data,relative)
                hashes[relative]=hashlib.sha256(data).hexdigest()
                z.writestr('retail-task-agent/'+relative,data)
        manifest={'git_commit':head,'branch':'codex/retail-agent',
                  'frozen_experiment_commit':'2e4854e65fe8614c08ce4a88ff58c9dc88c15331',
                  'contents':'Tracked source and receipts; consistent copies of synthetic evaluation databases and cumulative usage ledger.',
                  'credentials_included':False,'database_count':len(databases),'sha256':hashes}
        data=(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n').encode('utf-8')
        z.writestr('retail-task-agent/RELEASE_MANIFEST.json',data)
    with zipfile.ZipFile(archive) as z:
        corrupt=z.testzip()
        if corrupt: raise RuntimeError('Archive integrity failure: '+corrupt)
    (out/'RELEASE_MANIFEST.json').write_bytes(data)
    (out/'RetailAgent_20261206.sha256').write_text(hashlib.sha256(archive.read_bytes()).hexdigest()+'  '+archive.name+'\n',encoding='ascii')
    for name in ['RESUME_EVIDENCE_REPORT.md','INTERVIEW_GUIDE.md','CANDIDATE_CV.md']:
        shutil.copyfile(ROOT/name,out/name)
    print(json.dumps({'archive':str(archive),'bytes':archive.stat().st_size,'source_commit':head,
                      'tracked_files':len(files),'database_count':len(databases),'integrity_verified':True}))

if __name__=='__main__': main()
