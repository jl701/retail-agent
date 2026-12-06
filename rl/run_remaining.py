"""Finite sequential GPU jobs; explicit stop blocks all subsequent stages."""
import json,os,subprocess,sys,time
from .common import ROOT,RESULTS,RUNTIME,dump,sha

def run(module,arguments,name,completion_file):
    if (RUNTIME/'STOP_GPU').exists():raise SystemExit('GPU tasks explicitly paused')
    if completion_file.exists():
        print('Already completed:',name,flush=True);return
    log_dir=RUNTIME/'logs';log_dir.mkdir(parents=True,exist_ok=True)
    command=[sys.executable,'-u','-m',module,*arguments]
    with (log_dir/(name+'.log')).open('w',encoding='utf-8') as output:
        child=subprocess.Popen(command,cwd=ROOT,stdout=output,stderr=subprocess.STDOUT,
              creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        dump(RUNTIME/'gpu_activity.json',{'stage':name,'pid':child.pid,'started':time.time(),'command':command})
        print('Started:',name,'PID',child.pid,flush=True)
        code=child.wait()
        dump(RUNTIME/'gpu_activity.json',{'stage':name,'pid':child.pid,'exited':time.time(),'exit_code':code})
    if code:raise RuntimeError(f'{name} exited {code}; inspect its preserved log')
    if (RUNTIME/'STOP_GPU').exists():raise SystemExit('GPU tasks explicitly paused after checkpoint')
    if not completion_file.exists():raise RuntimeError('Stage ended without its required completion evidence: '+name)
    print('Completed:',name,flush=True)

def main():
    sft=RUNTIME/'adapters/formal_sft_retry01'
    assert (sft/'adapter_model.safetensors').exists()
    assert (RESULTS/'formal_sft_dev/summary.json').exists()
    run('rl.grpo_probe',['--adapter',str(sft),'--name','grpo_diversity_08','--temperature','.8'],
        'grpo_diversity_08',RESULTS/'grpo_diversity_08/summary.json')
    first=json.loads((RESULTS/'grpo_diversity_08/summary.json').read_text(encoding='utf-8'))
    temperature=.8;checks=[first]
    if first['zero_variance_groups']>first['groups']/2:
        run('rl.grpo_probe',['--adapter',str(sft),'--name','grpo_diversity_10','--temperature','1.0'],
            'grpo_diversity_10',RESULTS/'grpo_diversity_10/summary.json')
        second=json.loads((RESULTS/'grpo_diversity_10/summary.json').read_text(encoding='utf-8'));checks.append(second)
        if second['zero_variance_groups']<first['zero_variance_groups']:temperature=1.
    decision=RESULTS/'grpo_preflight_decision.json'
    if not decision.exists():dump(decision,{'training_only_checks':checks,'selected_temperature':temperature,
        'reason':'One bounded sampling-temperature check when most groups had zero variance; no test feedback and no unbounded increase in training steps.',
        'continued_sft_control':{'learning_rate':.00005,'maximum_epochs':50,'time_match':'GRPO training wall seconds, stop at next optimizer boundary','same_extra_prompts':True}})
    run('rl.train',['--mode','grpo','--name','formal_grpo','--init',str(sft),'--steps','384','--accum','4',
        '--lr','.000005','--data-split','grpo_language','--temperature',str(temperature)],
        'formal_grpo',RESULTS/'formal_grpo/training_result.json')
    run('rl.evaluate',['--name','formal_grpo_dev','--adapter',str(RUNTIME/'adapters/formal_grpo'),'--split','dev'],
        'formal_grpo_dev',RESULTS/'formal_grpo_dev/summary.json')
    grpo=json.loads((RESULTS/'formal_grpo/training_result.json').read_text(encoding='utf-8'))
    run('rl.train',['--mode','sft','--name','continued_sft','--init',str(sft),'--epochs','50','--accum','4',
        '--lr','.00005','--data-split','grpo_language','--time-match-seconds',str(grpo['training_elapsed_s'])],
        'continued_sft',RESULTS/'continued_sft/training_result.json')
    run('rl.evaluate',['--name','continued_sft_dev','--adapter',str(RUNTIME/'adapters/continued_sft'),'--split','dev'],
        'continued_sft_dev',RESULTS/'continued_sft_dev/summary.json')
    run('rl.lock_selection',[],'selection_lock',RESULTS/'selection_lock.json')
    for name,adapter in [('formal_sft_test','formal_sft_retry01'),('formal_grpo_test','formal_grpo'),('continued_sft_test','continued_sft')]:
        run('rl.evaluate',['--name',name,'--adapter',str(RUNTIME/'adapters'/adapter),'--split','test'],name,RESULTS/name/'summary.json')
    run('rl.analyze',[],'analysis',RESULTS/'comparison.json')
    print('Registered main comparison finished. Integration and delivery still required.',flush=True)

if __name__=='__main__':main()
