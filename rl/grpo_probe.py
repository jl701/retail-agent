"""Training-only rollout diversity diagnostic, explicitly NOT RL training."""
import argparse,json,random,statistics,time
from .common import DATA,read_jsonl,new_output,dump,json_text,sha
from .model import load,generate
from .verifier import evaluate

def main(args):
    import torch
    from transformers import set_seed
    set_seed(20261207)
    out=new_output(args.name);cases=read_jsonl(DATA/'grpo_language.jsonl')
    # Two prompts/category, selected before observing their rewards.
    selected=[]
    for category in sorted({c['category'] for c in cases}):
        selected+=random.Random(42).sample([c for c in cases if c['category']==category],2)
    model,tok=load(args.adapter);started=time.perf_counter();groups=[]
    for c in selected:
        generated=generate(model,tok,[c]*4,sample=True,temperature=args.temperature)
        scored=[{'prediction':p,'metrics':evaluate(p['text'],c)} for p in generated]
        rewards=[r['metrics']['reward'] for r in scored]
        group={'case_id':c['id'],'category':c['category'],'rewards':rewards,'reward_std':statistics.stdev(rewards),
               'unique_completions':len({p['text'] for p in generated}),'candidates':scored}
        groups.append(group)
        with (out/'groups.jsonl').open('a',encoding='utf-8') as f:f.write(json_text(group)+'\n')
        print(args.name,len(groups),'/',len(selected),'reward_std',round(group['reward_std'],4),flush=True)
    summary={'groups':len(groups),'rollouts':len(groups)*4,'zero_variance_groups':sum(g['reward_std']<1e-8 for g in groups),
             'mean_reward':statistics.mean(x for g in groups for x in g['rewards']),
             'temperature':args.temperature,'elapsed_s':time.perf_counter()-started,
             'data_sha256':sha(DATA/'grpo_language.jsonl'),'optimizer_updates':0,
             'label':'Sampling diagnostic only; no GRPO parameter update or checkpoint selection on final tests.'}
    dump(out/'summary.json',summary);print(json.dumps(summary,indent=2),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--adapter',required=True);p.add_argument('--name',required=True)
    p.add_argument('--temperature',type=float,default=.8);main(p.parse_args())
