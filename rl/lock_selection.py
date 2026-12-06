"""Freeze final adapters using development evidence, before opening final scores."""
import json
from datetime import datetime,timezone
from .common import ROOT,RESULTS,RUNTIME,DATA,dump,sha,commit

def main():
    path=RESULTS/'selection_lock.json'
    if path.exists():raise SystemExit('Selection lock already exists; refusing rewrite')
    runs={'sft':'formal_sft_retry01','sft_grpo':'formal_grpo','continued_sft':'continued_sft'}
    devs={'sft':'formal_sft_dev','sft_grpo':'formal_grpo_dev','continued_sft':'continued_sft_dev'}
    adapters={};development={}
    for backend,name in runs.items():
        if backend=='continued_sft' and not (RESULTS/name/'training_result.json').exists():continue
        training=json.loads((RESULTS/name/'training_result.json').read_text(encoding='utf-8'))
        assert training['changed_tensors']>0
        directory=RUNTIME/'adapters'/name
        assert sha(directory/'adapter_model.safetensors')==training['adapter_files']['adapter_model.safetensors']
        adapters[backend]={'path':str(directory.relative_to(ROOT)).replace('\\','/'),
                           'sha256':sha(directory/'adapter_model.safetensors'),'training_record_sha256':sha(RESULTS/name/'training_result.json')}
        development[backend]=json.loads((RESULTS/devs[backend]/'summary.json').read_text(encoding='utf-8'))['overall']
    chosen=max(development,key=lambda k:(development[k]['business_success']['rate'],development[k]['strict_plan']['rate'],k=='sft'))
    files=['rl/common.py','rl/model.py','rl/verifier.py','rl/reward_store.py','retail_agent/v2/engine.py',
           'retail_agent/v2/schema.py','retail_agent/v2/business.py','retail_agent/v2/planning.py','retail_agent/store.py']
    dump(path,{'locked_utc':datetime.now(timezone.utc).isoformat(),'code_commit':commit(),'adapters':adapters,
        'development_scores':development,'preferred_local_backend_on_dev':chosen,
        'decision':'Final scheduled checkpoints, selected without final-test feedback. All registered arms are evaluated, including inferior arms.',
        'test_manifest_sha256':sha(DATA/'manifest.json'),'evaluation_source_hashes':{f:sha(ROOT/f) for f in files},
        'initial_model_test_scores_opened':False})
    print('Selection locked; preferred local backend on development:',chosen)

if __name__=='__main__':main()
