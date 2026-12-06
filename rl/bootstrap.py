"""Download only the public base model and record immutable provenance."""
import importlib.metadata
import json
import platform
import sqlite3
import sys
from datetime import datetime, timezone
from .common import ROOT, RESULTS, RUNTIME, commit, dump, sha

def main():
    import torch
    from huggingface_hub import HfApi, snapshot_download
    from transformers import AutoTokenizer
    RUNTIME.mkdir(parents=True, exist_ok=True)
    repo = 'Qwen/Qwen3-0.6B'
    info = HfApi().model_info(repo,revision='c1899de289a04d12100db370d81485cdf75e47ca')
    revision = info.sha
    target = RUNTIME / 'base_model'
    snapshot_download(repo, revision=revision, local_dir=target,
                      allow_patterns=['*.json', '*.safetensors', '*.txt', '*.jinja', 'LICENSE', 'README.md'])
    tokenizer = AutoTokenizer.from_pretrained(target, local_files_only=True, trust_remote_code=False)
    db = sqlite3.connect(f'file:{ROOT / "runtime/usage.db"}?mode=ro', uri=True)
    columns = [r[1] for r in db.execute('PRAGMA table_info(requests)')]
    tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    db.close()
    # Actual ledger aggregation uses the existing implementation, never a new ledger.
    from retail_agent.provider import Ledger
    ledger = {k: v for k, v in Ledger().summary().items() if k != 'rows'}
    packages = {n: importlib.metadata.version(n) for n in
                ('torch', 'transformers', 'trl', 'peft', 'accelerate', 'datasets', 'huggingface-hub')}
    record = {'created_utc': datetime.now(timezone.utc).isoformat(), 'parent_commit': commit(),
              'model': repo, 'revision': revision, 'license': str(info.card_data.license),
              'python': sys.version, 'platform': platform.platform(), 'packages': packages,
              'gpu': torch.cuda.get_device_name(0), 'cuda': torch.version.cuda,
              'gpu_bytes': torch.cuda.get_device_properties(0).total_memory,
              'bf16_supported': torch.cuda.is_bf16_supported(), 'cuda_arches': torch.cuda.get_arch_list(),
              'files': {p.name: sha(p) for p in target.iterdir() if p.is_file()},
              'chat_template_sha256': __import__('hashlib').sha256(tokenizer.chat_template.encode()).hexdigest(),
              'chat_template_kwargs': {'enable_thinking': False},
              'ledger_before': ledger, 'rl_api_limit_cny': 10, 'project_api_limit_cny': 50,
              'local_training_limit_seconds': 21600,
              'method': 'BF16 LoRA, no quantization', 'telemetry': 'HF_HUB_DISABLE_TELEMETRY=1; report_to=none'}
    dump(RESULTS / 'environment.json', record)
    print(json.dumps({k: record[k] for k in ('model','revision','gpu','bf16_supported','packages','ledger_before')}, indent=2))

if __name__ == '__main__':
    main()
