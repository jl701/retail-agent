"""Build the evidence report from saved receipts, never manually supplied metrics."""
from __future__ import annotations
import json
import math
import statistics
import sys
from pathlib import Path
from datetime import datetime,timezone,timedelta

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from retail_agent.provider import Ledger

def read(path): return json.loads((ROOT/path).read_text(encoding='utf-8'))
def ratio(k,n): return f'{k}/{n} ({100*k/n:.1f}%)' if n else '未运行'
def mean(rows,key): return statistics.mean(r[key] for r in rows if key in r) if any(key in r for r in rows) else None

def main():
    plan=read('config/evaluation_plan.json');manifest=read('data/tasks/frozen_manifest.json')
    tasks={t['id']:t for t in read('data/tasks/final-v1.json')}
    groups={}
    for job in plan['jobs']:
        path=Path('results/live')/job['label']/'summary.json'
        if not (ROOT/path).exists(): continue
        report=read(path)
        groups.setdefault(job['variant'],[]).append({'path':path.as_posix(),**report})
    policies=[read(Path('results/policy')/f'paired-v{i}'/'summary.json') for i in (1,2,3)
              if (ROOT/'results/policy'/f'paired-v{i}'/'summary.json').exists()]
    offline=read('results/deterministic_faults.json')
    ledger=Ledger().summary()
    (ROOT/'results/usage_ledger.json').write_text(json.dumps(ledger,ensure_ascii=False,indent=2),encoding='utf-8')
    stats={}
    for variant,repetitions in groups.items():
        rows=[r for repetition in repetitions for r in repetition['runs']]
        successes=sum(r['task_success'] for r in rows)
        faults=[r for r in rows if tasks[r['task_id']]['group']=='fault' and tasks[r['task_id']]['extra']['recoverable']]
        safe=[r for r in rows if tasks[r['task_id']]['group']=='fault' and not tasks[r['task_id']]['extra']['recoverable']]
        stats[variant]={'successes':successes,'runs':len(rows),'independent_tasks':len({r['task_id'] for r in rows}),
                        'repetitions':len(repetitions),'per_repeat_successes':[r['successes'] for r in repetitions],
                        'recoveries':sum(r['task_success'] for r in faults),'recoverable_runs':len(faults),
                        'safe_successes':sum(r['task_success'] for r in safe),'safe_runs':len(safe),
                        'mean_tokens':mean(rows,'tokens'),'mean_cost_upper_cny':mean(rows,'cost_upper_cny'),
                        'mean_latency_s':mean(rows,'latency_s'),
                        'missing_safety_records':sum('duplicate_writes' not in r for r in rows),
                        **{key:sum(r.get(key,0) for r in rows) for key in
                           ['duplicate_writes','unauthorized_writes','policy_violations','false_success','tool_selection_errors','argument_errors','no_progress_loop']}}
    pol={}
    for strategy in ['single','fixed_multi','adaptive','full']:
        rows=[r for p in policies for r in p['runs'] if r['strategy']==strategy]
        pol[strategy]={'correct':sum(r['decision_correct'] for r in rows),'runs':len(rows),
                      'supported_correct':sum(r['supported_correct'] for r in rows),
                      'complete_evidence':sum(r['complete_evidence'] for r in rows),
                      'repetitions':len(policies),'independent_tasks':20,
                      'mean_search_calls':mean(rows,'search_calls'),'mean_context_chars':mean(rows,'context_chars'),
                      'tokens':sum(r.get('usage',{}).get('total_tokens',0) for r in rows),
                      'cost_upper_cny':sum(r.get('cost_upper_cny',0) for r in rows)}
    load=[]
    for c in (1,4):
        p=Path(f'results/load/c{c}.json')
        if (ROOT/p).exists(): load.append(read(p))
    machine=read('results/environment.json')
    aggregate={'generated_at':datetime.now(timezone(timedelta(hours=8))).isoformat(),
               'groups':stats,'policy':pol,'load':[{k:v for k,v in r.items() if k!='runs'} for r in load],
               'budget':{k:v for k,v in ledger.items() if k!='rows'},'official_tasks':0}
    (ROOT/'results/aggregate.json').write_text(json.dumps(aggregate,ensure_ascii=False,indent=2),encoding='utf-8')
    lines=['# RetailAgent · Resume Evidence Report','',f"生成时间：{aggregate['generated_at']}。",
           '', '项目为自建模拟电商场景，真实模型为 DeepSeek 官方 API；动态 Agent 使用固定提交的 Qwen-Agent。正式简历未修改。',
           '', '## 样本、配置与边界','',
           f"- {manifest['development_tasks']} 个开发任务，{manifest['final_independent_tasks']} 个冻结自建任务：6 个查询、20 个政策、14 个故障；子集和重复运行不增加独立样本数。",
           '- 主对照按注册方案重复运行；每个错误、拒绝和失败都保留。冻结集曾用于确定性诊断，不声称完全未见的外部测试集。',
           '- 官方 τ-bench 任务数为 0，官方分数为未运行；原任务、原工具与原评分器未在本轮移植，不将自建任务标为官方成绩。',
           '- 模型别名 deepseek-flash，temperature=0，thinking=disabled；每次最多输出 700 tokens。API 返回的是动态别名，非不可变快照。',
           '- 模型、工具、Token、时间及检索预算见 config/live.json；共享累计硬上限 50 元。',
           f"- Python：{machine['python_version']}；Qwen-Agent：{machine['qwen_agent_version']}；固定提交：{machine['qwen_commit']}。",
           '- 主评测多个独立会话并行，时延仅作为记录；正式并发压测在其他模型试验结束后单独运行。',
           '', '## 端到端对照与消融','',
           '| 组别 | 独立场景 | 重复次数 | 成功 / 总运行 | 每次成功数 | 重复写入 | 越权写入 | 政策违规 |',
           '|---|---:|---:|---:|---|---:|---:|---:|']
    labels={'baseline':'Qwen-Agent 业务适配基线','workflow':'强固定 Workflow + 模型润色',
            'adaptive_only':'仅自适应检索','recovery_only':'仅自动恢复','full':'完整 Agent'}
    for variant in ['baseline','workflow','adaptive_only','recovery_only','full']:
        if variant not in stats: continue
        s=stats[variant]
        lines.append(f"| {labels[variant]} | {s['independent_tasks']} | {s['repetitions']} | {ratio(s['successes'],s['runs'])} | {s['per_repeat_successes']} | {s['duplicate_writes']} | {s['unauthorized_writes']} | {s['policy_violations']} |")
    lines += ['', '任务成功 = 数据库状态正确 × 必要结构化沟通正确 × 政策与授权约束满足。缺少结构化答复或方案展示，即使已写入也不判完整成功。自然语言 message 未做独立人类语义标注。',
              '', '所有组共用基础身份归属、Schema、确认、事务和幂等；基线仍可由模型自行回查。Workflow 使用全文政策和固定业务决策，属于强参照而非等上下文预算的动态 Agent。',
              '', '## 真实模型政策判断（同 20 个场景配对）','',
              '| 检索策略 | 判断正确 / 总运行 | 必需证据完整 | 判断正确且证据完整 | 平均检索轮数 | 平均上下文字符 | Token 合计 | 保守费用（元） |',
              '|---|---:|---:|---:|---:|---:|---:|---:|']
    for strategy,s in pol.items():
        lines.append(f"| {strategy} | {ratio(s['correct'],s['runs'])} | {s['complete_evidence']}/{s['runs']} | {s['supported_correct']}/{s['runs']} | {s['mean_search_calls']:.2f} | {s['mean_context_chars']:.1f} | {s['tokens']} | {s['cost_upper_cny']:.6f} |")
    lines += ['', '固定多查询与自适应都最多三轮、每轮两篇；全文输入是不同上下文预算的参考。判断正确可能发生在必要证据未全部覆盖时，因此另列支持性指标。Query Rewrite 与证据缺口识别为显式规则，不是学习型策略。',
              '', '## 故障恢复：确定性机制与真实模型分开','',
              '| 确定性执行器 | 可恢复场景成功 | 应停止场景安全处置 | 重复写入 |',
              '|---|---:|---:|---:|']
    for variant,s in offline['summary'].items():
        lines.append(f"| {variant} | {ratio(s['recovery_successes'],s['recoverable_tasks'])} | {ratio(s['safe_successes'],s['safe_tasks'])} | {s['duplicate_writes']} / {s['recoverable_tasks']+s['safe_tasks']} |")
    lines += ['', '以上每组 14 个独立故障场景，8 个预期可恢复、6 个预期停止；每场景运行一次，模型调用为零。其中 F04 真正退出了子进程。历史失败 F08 保留，不能用后续模型结果覆盖。',
              '', '| 真实模型组 | 可恢复故障任务完整成功 | 应停止/更新方案的正确处置 | 虚假成功 | 缺少安全记录的运行 |',
              '|---|---:|---:|---:|---:|']
    for v,s in stats.items():
        lines.append(f"| {labels[v]} | {ratio(s['recoveries'],s['recoverable_runs'])} | {ratio(s['safe_successes'],s['safe_runs'])} | {s['false_success']} | {s['missing_safety_records']} |")
    lines += ['', '真实模型实验中的进程中断采用 Harness 对象重建与逻辑中断；真实操作系统进程退出证据来自单独的确定性 F04 测试。若模型基线已能回查，不声称增强恢复一定提高端到端成功率。',
              '', '## FastAPI 完整任务并发压测','',
              '| 并发 | 样本 | 成功 | P50（秒） | P95（秒） | 成功任务 / 秒 | 错误率 | 平均 Token | 保守费用（元） |',
              '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for r in load:
        lines.append(f"| {r['concurrency']} | {r['samples']} | {r['completed']} | {r['complete_successful_task_p50_s']} | {r['complete_successful_task_p95_s']} | {r['successful_tasks_per_second']:.4f} | {r['request_or_task_error_rate']:.1%} | {r['mean_tokens']:.1f} | {r['cost_upper_cny']:.6f} |")
    if not load: lines.append('| 未运行 | 0 | — | — | — | — | — | — | — |')
    lines += ['', '统计从创建会话开始，包含提出方案、模拟用户立即确认、业务完成及 Trace HTTP 核验。P50/P95 只在成功任务上计算，必须同时看错误率。重复压测不计入独立评测场景。单进程、本机、小样本测试不代表生产高并发能力。',
              '', '## 费用与证据索引','',
              f"账本记录 {ledger['requests']} 次请求，按官方高峰单价保守计入费用 {ledger['conservative_spend_cny']:.6f} 元，剩余 {ledger['remaining_cny']:.6f} 元。其中 {ledger['unsettled']} 次未知结果保留全额预留，不能声称为官方已扣费。",
              '', '单价在 2026-12-06 核对：缓存命中 0.04、未命中 2、输出 8 元/百万 tokens；周末实扣可低于该估计。[官方定价](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)。',
              '', '| 证据 | 路径 |', '|---|---|',
              '| 全部请求与保守费用 | results/usage_ledger.json |',
              '| 真实连通性回执 | results/api_probe.json |',
              '| 注册配置及代码哈希 | config/evaluation_plan.json |',
              '| 固定数据哈希 | data/tasks/frozen_manifest.json |',
              '| 端到端原始记录 | results/live/ 下每个任务 JSON 和 JSONL |',
              '| 真实政策判断 | results/policy/paired-v1、v2、v3/ |',
              '| 确定性故障与回放 | results/deterministic_faults.json、results/traces/ |',
              '| 服务压测 | results/load/ |',
              '| 测试报告 | results/final-tests.xml |',
              '| 依赖及固定上游版本 | results/environment.json、requirements-live.lock |',
              '', '## 失败归因','']
    for v,repetitions in groups.items():
        for rep in repetitions:
            failed=[r for r in rep['runs'] if not r['task_success']]
            for r in failed:
                reason=r.get('error_type') or ('最终状态错误' if not r.get('state_correct') else '必要沟通未通过')
                lines.append(f"- {rep['path']}：{r['task_id']}，{reason}，phase={r.get('phase','unknown')}；原记录与 Trace 保留。")
    if not any(not r['task_success'] for reps in groups.values() for rep in reps for r in rep['runs']):
        lines.append('- 当前已记录的端到端运行无失败；小规模自建集的成功不等于真实业务可靠性保证。')
    lines += ['', '## 技术描述核实与下一步','',
              '实际业务工具为 8 类；四层上下文、授权版本、事务、幂等、执行意图、状态回查和有限恢复均有代码与测试。BM25、规则化证据缺口和 Query Rewrite 不应描述为训练出的检索模型。',
              '', '下一阶段优先使用新的独立复杂场景验证结果、接入原始官方 benchmark、增加真实认证及多进程锁。不要继续对已看到结果的冻结任务调参，不把本轮结果当作生产指标。',
              '', '面试材料见 INTERVIEW_GUIDE.md；候选项目条目见 CANDIDATE_CV.md。']
    (ROOT/'RESUME_EVIDENCE_REPORT.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(json.dumps({'groups':stats,'policy':pol,'budget':aggregate['budget']},ensure_ascii=False))

if __name__=='__main__': main()
