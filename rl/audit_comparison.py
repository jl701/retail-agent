"""Post-run fairness audit; no changes to models, labels, reward or scoring."""
import json
from .common import RESULTS,DATA,read_jsonl,dump,sha

def main():
    assert (RESULTS/'comparison.json').exists()
    names=['formal_base_test','formal_sft_test','formal_grpo_test','continued_sft_test']
    runs={n:read_jsonl(RESULTS/n/'predictions.jsonl') for n in names}
    regs={n:json.loads((RESULTS/n/'registration.json').read_text(encoding='utf-8')) for n in names}
    ids=[c['id'] for c in read_jsonl(DATA/'test.jsonl')]
    first=runs[names[0]];reference=regs[names[0]]
    for name,rows in runs.items():
        assert [r['case_id'] for r in rows]==ids
        assert regs[name]['data_sha256']==sha(DATA/'test.jsonl')
        assert regs[name]['generation']==reference['generation']
        assert regs[name]['parser_reward_source_sha256']==reference['parser_reward_source_sha256']
        assert [r['input_tokens'] for r in rows]==[r['input_tokens'] for r in first]
        assert all(r['batch_size']==1 and 0<r['output_tokens']<=512 for r in rows)
    lock=json.loads((RESULTS/'selection_lock.json').read_text(encoding='utf-8'))
    evidence={'tasks_per_arm':len(ids),'arms':len(runs),'same_case_order':True,'same_input_token_lengths':True,
        'same_input_file_sha256':sha(DATA/'test.jsonl'),'same_generation':reference['generation'],
        'same_parser_reward_source_sha256':reference['parser_reward_source_sha256'],
        'selection_lock_sha256':sha(RESULTS/'selection_lock.json'),
        'model_files_locked_before_test':lock['adapters'],
        'terminated_with_eos':{n:sum(r['finished_eos'] for r in rows) for n,rows in runs.items()},
        'training_seeds':1,'inference_repetitions_per_task':1,
        'latency_caveat':'No claims of hardware-isolated latency improvement; original A collection may overlap other GPU activity.'}
    dump(RESULTS/'comparison_audit.json',evidence)
    print('Fairness audit passed:',len(runs),'arms x',len(ids),'tasks')

if __name__=='__main__':main()
