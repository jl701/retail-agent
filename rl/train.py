"""Real TRL SFTTrainer / GRPOTrainer with LoRA, no hand-written RL optimizer."""
from __future__ import annotations
import argparse
import hashlib
import json
import random
import time
from pathlib import Path
from .common import DATA,RESULTS,RUNTIME,read_jsonl,new_output,dump,json_text,sha,commit
from .model import load,render
from .resources import training_budget
from .verifier import evaluate

def main(args):
    import torch
    from datasets import Dataset
    from transformers import TrainerCallback,set_seed
    from trl import SFTTrainer,SFTConfig,GRPOTrainer,GRPOConfig
    from trl.trainer.sft_trainer import DataCollatorForLanguageModeling
    from .memory_compat import install
    install()
    set_seed(args.seed)
    out=new_output(args.name)
    adapter=RUNTIME/'adapters'/args.name
    if adapter.exists():raise RuntimeError('Refusing overwrite adapter')
    data_name=(args.data_split or ('sft' if args.mode=='sft' else 'grpo'))+'.jsonl'
    rows=read_jsonl(DATA/data_name)
    if args.limit:
        rows=random.Random(args.seed).sample(rows,min(args.limit,len(rows)))
    manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf-8'))
    expected_hash=(json.loads((DATA/'grpo_language_manifest.json').read_text(encoding='utf-8'))['file_sha256']
                   if data_name=='grpo_language.jsonl' else manifest['files'][data_name])
    assert sha(DATA/data_name)==expected_hash
    with training_budget(args.name) as budget:
        model,tok=load(args.init,trainable=bool(args.init),new_lora=not args.init)
        model.config.use_cache=False
        # TRL 0.22.2 re-enables checkpointing with default reentrant behavior
        # after generation. Frozen embeddings therefore need the supported
        # output-gradient hook; the embedding weights themselves stay frozen.
        if args.mode=='grpo':model.enable_input_require_grads()
        before={n:p.detach().float().cpu().clone() for n,p in model.named_parameters() if p.requires_grad}
        torch.cuda.reset_peak_memory_stats()
        start=time.perf_counter()
        class Monitor(TrainerCallback):
            def on_step_begin(self,args,state,control,**kwargs):
                if time.monotonic()>budget['deadline']:control.should_training_stop=True
            def on_step_end(self,args,state,control,**kwargs):
                dump(out/'progress.json',{'step':state.global_step,'elapsed_s':time.perf_counter()-start,
                    'peak_allocated_bytes':torch.cuda.max_memory_allocated(),'peak_reserved_bytes':torch.cuda.max_memory_reserved()})
                if time.monotonic()>budget['deadline']:control.should_training_stop=True
                if main_args.time_match_seconds and time.perf_counter()-start>=main_args.time_match_seconds:control.should_training_stop=True
                if (RUNTIME/'STOP_GPU').exists():control.should_training_stop=True
                if control.should_training_stop:control.should_save=True
                if torch.cuda.memory_reserved()>6*1024**3:torch.cuda.empty_cache()
            def on_log(self,args,state,control,logs=None,**kwargs):
                with (out/'metrics.jsonl').open('a',encoding='utf-8') as f:
                    f.write(json_text({'step':state.global_step,**(logs or {})})+'\n')
        main_args=args
        base=dict(output_dir=str(RUNTIME/'checkpoints'/args.name),per_device_train_batch_size=1,
                  gradient_accumulation_steps=args.accum,learning_rate=args.lr,seed=args.seed,data_seed=args.seed,
                  num_train_epochs=args.epochs,max_steps=args.steps,logging_steps=1,save_strategy='steps',save_steps=64,
                  bf16=True,tf32=True,gradient_checkpointing=True,gradient_checkpointing_kwargs={'use_reentrant':args.mode=='grpo'},
                  optim='adamw_torch',report_to='none',push_to_hub=False,dataloader_num_workers=0,
                  dataloader_pin_memory=False,disable_tqdm=True,lr_scheduler_type='cosine',warmup_ratio=.05,
                  max_grad_norm=1.,weight_decay=0.)
        if args.mode=='sft':
            examples=[];lengths=[]
            for c in rows:
                prompt=tok(render(tok,c),add_special_tokens=False)['input_ids']
                completion=tok(json_text(c['gold'])+tok.eos_token,add_special_tokens=False)['input_ids']
                assert completion[-1]==tok.eos_token_id
                if len(prompt)+len(completion)>2816:raise ValueError('No SFT truncation allowed')
                examples.append({'input_ids':prompt+completion,'completion_mask':[0]*len(prompt)+[1]*len(completion)})
                lengths.append({'prompt':len(prompt),'completion':len(completion)})
            collator=DataCollatorForLanguageModeling(tok.pad_token_id,completion_only_loss=True,padding_free=False,pad_to_multiple_of=128)
            probe=collator(examples[:2])
            for i,e in enumerate(examples[:2]):
                boundary=e['completion_mask'].index(1)
                assert (probe['labels'][i,:boundary]==-100).all()
                assert (probe['labels'][i,boundary:len(e['input_ids'])]!=-100).all()
                assert (probe['labels'][i,len(e['input_ids']):]==-100).all()
            cfg=SFTConfig(**base,max_length=2816,packing=False,completion_only_loss=True,
                          dataset_kwargs={'skip_prepare_dataset':True})
            trainer=SFTTrainer(model=model,args=cfg,train_dataset=Dataset.from_list(examples),
                               processing_class=tok,data_collator=collator,callbacks=[Monitor()])
            dump(out/'mask_audit.json',{'examples':len(examples),'prompt_labels_masked':True,'eos_supervised':True,
                                      'padding_labels_masked':True,'truncated_examples':0,'lengths':lengths})
        else:
            assert args.init,'GRPO starts from an SFT adapter'
            def verifiable_reward(completions,case_json,**kwargs):
                rewards=[]
                for completion,encoded in zip(completions,case_json):
                    text=completion if isinstance(completion,str) else completion[0]['content']
                    case=json.loads(encoded)
                    metrics=evaluate(text,case)
                    rewards.append(metrics['reward'])
                    with (out/'rollouts.jsonl').open('a',encoding='utf-8') as f:
                        f.write(json_text({'case_id':case['id'],'completion':text,
                                          **{k:v for k,v in metrics.items() if k!='execution'}})+'\n')
                return rewards
            class AuditedGRPO(GRPOTrainer):
                # Observational override only. Sampling, advantages, clipping,
                # loss, backward and optimizer remain the installed TRL code.
                def _generate_and_score_completions(self,inputs):
                    value=super()._generate_and_score_completions(inputs)
                    with (out/'advantage_audit.jsonl').open('a',encoding='utf-8') as f:
                        f.write(json_text({'step':self.state.global_step,
                            'advantages':value['advantages'].detach().float().cpu().tolist(),
                            'old_policy_logps_present':value.get('old_per_token_logps') is not None,
                            'reference_logps_present':value.get('ref_per_token_logps') is not None})+'\n')
                    return value
            examples=[{'prompt':render(tok,c),'case_json':json_text(c)} for c in rows]
            assert all(len(tok(e['prompt'],add_special_tokens=False)['input_ids'])<=2304 for e in examples)
            cfg=GRPOConfig(**base,num_generations=4,generation_batch_size=4,max_prompt_length=2304,
                max_completion_length=512,temperature=args.temperature,top_p=.95,top_k=0,
                beta=0.,num_iterations=2,epsilon=.2,loss_type='grpo',scale_rewards='group',
                mask_truncated_completions=False,use_vllm=False,disable_dropout=True,
                generation_kwargs={'use_cache':True},log_completions=False)
            trainer=AuditedGRPO(model=model,args=cfg,train_dataset=Dataset.from_list(examples),
                               processing_class=tok,reward_funcs=verifiable_reward,callbacks=[Monitor()])
        dump(out/'registration.json',{'code_commit':commit(),'mode':args.mode,'args':vars(args),
             'data_manifest_sha256':sha(DATA/'manifest.json'),'training_ids':[c['id'] for c in rows],
             'training_file_sha256':expected_hash,
             'base_model_record_sha256':sha(RESULTS/'environment.json'),'config':cfg.to_dict(),
             'trainable_parameters':sum(p.numel() for p in model.parameters() if p.requires_grad),
             'adapter_initialization':args.init or 'fresh LoRA on fixed Qwen base',
             'evaluation_policy':'No final-test feedback. Pilot or development checkpoint selection only.',
             'reward_source_sha256':sha(Path(__file__).with_name('verifier.py'))})
        try:
            result=trainer.train()
            torch.cuda.synchronize()
            trainer.save_model(str(adapter));tok.save_pretrained(adapter)
            trainer.state.save_to_json(str(out/'trainer_state.json'))
            changes=[]
            for n,p in model.named_parameters():
                if n in before:
                    delta=p.detach().float().cpu()-before[n]
                    changes.append({'name':n,'max_abs_delta':float(delta.abs().max()),'l2_delta':float(delta.norm())})
            record={'optimizer_steps':trainer.state.global_step,'training_elapsed_s':time.perf_counter()-start,
                    'peak_allocated_bytes':torch.cuda.max_memory_allocated(),'peak_reserved_bytes':torch.cuda.max_memory_reserved(),
                    'changed_tensors':sum(x['max_abs_delta']>0 for x in changes),'trainable_tensors':len(changes),
                    'max_abs_parameter_delta':max(x['max_abs_delta'] for x in changes),
                    'tensor_updates':changes,'trainer_metrics':result.metrics,
                    'adapter_files':{p.name:sha(p) for p in adapter.iterdir() if p.is_file()},
                    'adapter_path':str(adapter.relative_to(RUNTIME)),'kl_enabled':False if args.mode=='grpo' else None}
            dump(out/'training_result.json',record)
            budget['record'].update({k:record[k] for k in ('optimizer_steps','training_elapsed_s','peak_allocated_bytes','changed_tensors')})
            if (RUNTIME/'STOP_GPU').exists():budget['record']['status']='stopped_by_user_with_checkpoint'
            print(json.dumps({k:v for k,v in record.items() if k not in ('tensor_updates','adapter_files')},indent=2),flush=True)
            if not record['changed_tensors']:raise RuntimeError('No parameter update: this is not completed training')
        except BaseException as exc:
            dump(out/'failure.json',{'type':type(exc).__name__,'message':str(exc),'elapsed_s':time.perf_counter()-start,
                                   'peak_allocated_bytes':torch.cuda.max_memory_allocated()})
            raise

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--mode',choices=['sft','grpo'],required=True);p.add_argument('--name',required=True)
    p.add_argument('--init');p.add_argument('--steps',type=int,default=-1);p.add_argument('--epochs',type=float,default=2.)
    p.add_argument('--accum',type=int,default=4);p.add_argument('--lr',type=float,default=2e-4)
    p.add_argument('--seed',type=int,default=20261206);p.add_argument('--limit',type=int);p.add_argument('--temperature',type=float,default=.8)
    p.add_argument('--data-split',choices=['sft','grpo','grpo_language']);p.add_argument('--time-match-seconds',type=float)
    main(p.parse_args())
