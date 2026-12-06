"""Register main comparison before generating sealed initial-model predictions."""
from .common import RESULTS,DATA,dump,sha,commit
from datetime import datetime,timezone

def main():
    path=RESULTS/'formal_registration.json'
    if path.exists():raise SystemExit('Formal registration already exists')
    dump(path,{'registered_utc':datetime.now(timezone.utc).isoformat(),'code_commit':commit(),
        'model':'Qwen/Qwen3-0.6B','revision':'c1899de289a04d12100db370d81485cdf75e47ca',
        'dataset_manifest_sha256':sha(DATA/'manifest.json'),'test_tasks':96,'test_graph_families':96,
        'additional_training_prompts_sha256':sha(DATA/'grpo_language.jsonl'),
        'additional_training_control':'C and D receive the same training-only paraphrases and underlying gold. C samples and receives verifiable rewards; D receives the program-label completions.',
        'arms':{'A':'Untuned base','B':'SFT LoRA, 384 samples, 2 epochs, 192 optimizer steps',
                'C':'B + GRPO, 192 prompts, G=4, 384 optimizer steps, 2 iterations/group',
                'D':'Optional B + continued SFT on the same 192 GRPO prompts with program labels; extra wall time matched to C within one optimizer step'},
        'sft':{'rank':16,'alpha':32,'lr':.0002,'batch':1,'grad_accumulation':4,'epochs':2},
        'grpo':{'lr':.000005,'temperature':.8,'top_p':.95,'generations':4,'iterations':2,'epsilon':.2,'beta':0.,
                'scale_rewards':'group','loss_type':'grpo','max_completion_length':512},
        'evaluation':{'decoding':'greedy','batch_size':1,'max_new_tokens':512,'repetitions':1,'training_seed':20261206,
                      'same_prompt_schema_parser_executor':True},
        'primary_metrics':['strict_plan','business_success'],
        'selection':'Use terminal checkpoints unless a training failure or a documented development-set problem requires at most two GRPO adjustments. Lock all selected adapters before opening any final-test score.',
        'initial_baseline':'Generate all 96 base predictions before formal SFT; keep predictions/scores sealed from model selection.',
        'limitations':'One training seed; synthetic compositional Chinese tasks. No official benchmark or full multi-turn Agent RL claim.',
        'budget':{'gpu_training_limit_seconds':21600,'rl_api_incremental_limit_cny':10,'shared_api_limit_cny':50}})
    print('Registered main comparison at',commit())

if __name__=='__main__':main()
