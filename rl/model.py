"""One identical chat template and generation policy for all model comparisons."""
import time
from .common import RUNTIME,messages

def load(adapter=None,trainable=False,new_lora=False):
    if (RUNTIME/'STOP_GPU').exists():raise RuntimeError('GPU tasks are paused by the user; explicit resume is required')
    import torch
    from transformers import AutoTokenizer,AutoModelForCausalLM
    from peft import LoraConfig,get_peft_model,PeftModel
    torch.set_num_threads(4)
    torch.backends.cuda.matmul.allow_tf32=True
    base=RUNTIME/'base_model'
    tokenizer=AutoTokenizer.from_pretrained(base,local_files_only=True,trust_remote_code=False)
    tokenizer.padding_side='left'
    model=AutoModelForCausalLM.from_pretrained(base,local_files_only=True,trust_remote_code=False,
            torch_dtype=torch.bfloat16,attn_implementation='sdpa',device_map={'':'cuda:0'})
    if adapter:model=PeftModel.from_pretrained(model,adapter,is_trainable=trainable,local_files_only=True)
    elif new_lora:
        model=get_peft_model(model,LoraConfig(r=16,lora_alpha=32,lora_dropout=0.,bias='none',task_type='CAUSAL_LM',
                target_modules=['q_proj','k_proj','v_proj','o_proj','gate_proj','up_proj','down_proj']))
    model.config.pad_token_id=tokenizer.pad_token_id
    return model,tokenizer

def render(tokenizer,case):
    return tokenizer.apply_chat_template(messages(case),tokenize=False,add_generation_prompt=True,enable_thinking=False)

def generate(model,tokenizer,cases,max_new_tokens=512,sample=False,temperature=.8):
    import torch
    prompts=[render(tokenizer,c) for c in cases]
    inputs=tokenizer(prompts,return_tensors='pt',padding=True,add_special_tokens=False).to(model.device)
    if inputs['input_ids'].shape[1]>2304:raise ValueError('Prompt exceeds fixed budget; no silent truncation')
    model.eval();model.config.use_cache=True
    torch.cuda.synchronize();started=time.perf_counter()
    with torch.inference_mode():
        outputs=model.generate(**inputs,max_new_tokens=max_new_tokens,do_sample=sample,
            temperature=temperature if sample else None,top_p=.95 if sample else None,
            top_k=0 if sample else None,pad_token_id=tokenizer.pad_token_id,eos_token_id=tokenizer.eos_token_id)
    torch.cuda.synchronize();elapsed=time.perf_counter()-started
    completions=outputs[:,inputs['input_ids'].shape[1]:]
    results=[]
    for i,tokens in enumerate(completions):
        length=next((j+1 for j,t in enumerate(tokens.tolist()) if t==tokenizer.eos_token_id),len(tokens))
        results.append({'text':tokenizer.decode(tokens[:length],skip_special_tokens=True),
                        'input_tokens':int(inputs['attention_mask'][i].sum()),'output_tokens':length,
                        'latency_s':elapsed/len(cases),'batch_latency_s':elapsed,'batch_size':len(cases),
                        'finished_eos':bool(tokens[length-1]==tokenizer.eos_token_id)})
    return results
