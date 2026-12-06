"""Print observable events without reconstructing hidden model reasoning."""
import argparse
import json
from pathlib import Path
parser=argparse.ArgumentParser();parser.add_argument('trace',type=Path);parser.add_argument('--failures-only',action='store_true')
args=parser.parse_args()
for line in args.trace.read_text(encoding='utf-8').splitlines():
    e=json.loads(line)
    if args.failures_only and e['kind'] not in ('fault','recovery','handoff','termination','evaluation','authorization_invalidated'): continue
    print(f"{e['seq']:04} {e['kind']}: {json.dumps(e['data'],ensure_ascii=False)}")
