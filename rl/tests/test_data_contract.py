import hashlib,json
from rl.common import DATA,read_jsonl,messages,sha
from rl.verifier import structure_fingerprint

def test_frozen_dataset_hashes():
    manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf-8'))
    for filename,value in manifest['files'].items():assert sha(DATA/filename)==value

def test_train_dev_test_goal_graphs_do_not_overlap():
    groups={s:{structure_fingerprint(c['gold']) for c in read_jsonl(DATA/(s+'.jsonl'))} for s in ('sft','grpo','dev','test')}
    assert groups['sft']==groups['grpo']
    assert not groups['sft']&groups['dev'] and not groups['sft']&groups['test'] and not groups['dev']&groups['test']
    assert len(groups['test'])==96

def test_additional_language_prompts_only_share_training_groups():
    train={c['graph_family'] for c in read_jsonl(DATA/'sft.jsonl')}
    extra=read_jsonl(DATA/'grpo_language.jsonl')
    assert len(extra)==192 and {c['graph_family'] for c in extra}==train
    manifest=json.loads((DATA/'grpo_language_manifest.json').read_text(encoding='utf-8'))
    assert sha(DATA/'grpo_language.jsonl')==manifest['file_sha256']
    for c in extra:
        assert len(messages(c))==2
        assert all(k not in messages(c)[1]['content'] for k in ('"gold":','"expected":','"graph_family":','"reward":'))
