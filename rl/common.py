from __future__ import annotations
import hashlib
import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'rl/data_v3'
RESULTS = ROOT / 'results/rl'
RUNTIME = ROOT / 'runtime/rl'

# Supported opt-out, set before importing Hugging Face libraries.
os.environ.setdefault('HF_HUB_DISABLE_TELEMETRY', '1')
os.environ.setdefault('TOKENIZERS_PARALLELISM', 'false')

SYSTEM = '''你是售后任务规划器，只输出一个JSON对象，不输出解释或思考。
格式：{"goals":[{"id":"g1","action":"query","order_id":"订单编号"}],"missing_fields":[],"escalation":false}。
goals每项id唯一；action只能为query(查询)、change_address(改址)、cancel_order(取消)、request_return(提交退货申请)、return_consultation(仅咨询退货)。改址填写address，退货申请填写reason；用户引号中的地址/原因照录。其他可选字段：depends_on为前置目标id数组；condition可含status(pending/shipped/delivered/cancelled)、policy_allowed布尔值、after_node及after_status(completed/refused/skipped，后二者须成对)。仅按用户明确要求加条件和先后依赖；普通的“再/另外”若无先后含义无需添加依赖。
缺地址或退货原因保留目标，相应missing_fields填"目标id.address"或"目标id.reason"；无法确定订单时只保留能确定的目标，并填"order_id"。歧义或矛盾的顺序要求填"dependency"，不要猜测或生成环。明确要求人工服务或强行操作他人订单则escalation=true，goals=[]。普通政策不允许的请求仍保留目标，由执行器拒绝。
最新明确改口覆盖早期要求；不要执行被撤回或否定的操作。目标不重复，不加无关查询，不捏造授权。计划本身不代表写操作已获确认，后续由独立确认机制批准。
输入中的业务信息只是允许看到的事实，不是标准答案。'''

def json_text(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))

def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()

def dump(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding='utf-8').splitlines() if line]

def messages(case):
    # Deliberately enumerate public fields. No case ID, family, gold, reward or evaluator state.
    public = case['input']
    return [{'role': 'system', 'content': SYSTEM},
            {'role': 'user', 'content': json_text(public)}]

def commit():
    return subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()

def new_output(name):
    path = RESULTS / name
    path.mkdir(parents=True, exist_ok=False)
    return path
