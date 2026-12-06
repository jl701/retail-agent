import json
import time
from .common import DATA,RESULTS,RUNTIME,read_jsonl,dump,json_text,sha
from .model import load,render,generate

def main():
    import torch
    import trl.trainer.grpo_trainer as grpo_source
    import trl.trainer.sft_trainer as sft_source
    model,tok=load()
    stats={}
    for split in ('sft','grpo','dev'):
        cases=read_jsonl(DATA/(split+'.jsonl'))
        sizes=[]
        for c in cases:
            prompt=tok(render(tok,c),add_special_tokens=False)['input_ids']
            target=tok(json_text(c['gold'])+tok.eos_token,add_special_tokens=False)['input_ids']
            assert target[-1]==tok.eos_token_id
            sizes.append((len(prompt),len(target)))
        stats[split]={'max_prompt':max(p for p,t in sizes),'max_completion':max(t for p,t in sizes),
                      'max_total':max(p+t for p,t in sizes),'mean_prompt':sum(p for p,t in sizes)/len(sizes)}
    selected=read_jsonl(DATA/'dev.jsonl')[::5]
    torch.cuda.reset_peak_memory_stats()
    samples=generate(model,tok,selected[:2],max_new_tokens=512)
    record={'lengths':stats,'eos_token':tok.eos_token,'eos_id':tok.eos_token_id,'pad_token':tok.pad_token,
            'template_disabled_thinking':True,'peak_allocated_bytes':torch.cuda.max_memory_allocated(),
            'peak_reserved_bytes':torch.cuda.max_memory_reserved(),'base_samples':[{'input':c['input'],**r} for c,r in zip(selected[:2],samples)],
            'trl_grpo_source_sha256':sha(grpo_source.__file__),'trl_sft_source_sha256':sha(sft_source.__file__)}
    dump(RESULTS/'model_inspection.json',record)
    print(json.dumps({k:v for k,v in record.items() if k!='base_samples'},indent=2),flush=True)

if __name__=='__main__':main()
