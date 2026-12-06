"""Build human-readable evidence from completed records, never from targets."""
import json,subprocess,xml.etree.ElementTree as ET
from datetime import datetime,timezone,timedelta
from .common import ROOT,RESULTS,RUNTIME,DATA,dump,sha,read_jsonl

def read(path):return json.loads(path.read_text(encoding='utf-8'))
def rate(m):
    n,d=m['numerator'],m['denominator']
    return f'{n}/{d} ({100*n/d:.1f}%)' if d else '不适用 (0 个适用任务)'
def pct(x):return f'{100*x:.1f}%'
def tests(path):
    root=ET.parse(path).getroot();suites=list(root) if root.tag=='testsuites' else [root]
    return {k:sum(int(s.attrib.get(k,0)) for s in suites) for k in ('tests','failures','errors','skipped')}
def table(headers,rows):return '\n'.join(['| '+' | '.join(headers)+' |','| '+' | '.join(['---']*len(headers))+' |',*['| '+' | '.join(map(str,r))+' |' for r in rows]])

def main():
    comp=read(RESULTS/'comparison.json');lock=read(RESULTS/'selection_lock.json')
    integration=read(RESULTS/'integration/summary.json')
    assert integration['all_requested_examples_present'],'Complete or explicitly document missing integration evidence'
    if not (ROOT/'runtime/usage.db').exists():
        raise SystemExit('Original shared usage ledger is required; portable releases should read the preserved delivery_audit.json instead of recreating the ledger')
    from retail_agent.provider import Ledger
    raw_ledger=Ledger().summary()
    ledger={k:v for k,v in raw_ledger.items() if k!='rows'}
    ledger['known_usage_charge_cny']=sum(r['charge'] for r in raw_ledger['rows'] if r['charge'] is not None)
    ledger['unsettled_reserved_cny']=sum(r['reserved'] for r in raw_ledger['rows'] if r['charge'] is None)
    before=read(RESULTS/'environment.json')['ledger_before']
    resources=read(RESULTS/'training_resources.json');assert resources['active'] is None
    inference_times={}
    for path in RESULTS.glob('*/summary.json'):
        summary=read(path)
        seconds=summary.get('wall_elapsed_s',summary.get('elapsed_s'))
        if seconds is not None:inference_times[path.parent.name]=seconds
    env=read(RESULTS/'environment.json')
    if (RESULTS/'baseline_recheck_registration.json').exists() and not (RESULTS/'baseline_recheck_summary.json').exists():
        raise SystemExit('Finish or explicitly reconcile the registered baseline timing recheck before delivery')
    recheck=read(RESULTS/'baseline_recheck_summary.json') if (RESULTS/'baseline_recheck_summary.json').exists() else None
    recheck_text=('尚无额外初始模型时延复核。' if recheck is None else
        f"另按事前登记对同一初始模型、同一 96 个任务补采一次推理：原始文本完全一致 {recheck['identical_text_predictions']}/96，严格规划结果一致 {recheck['strict_plan_outcomes_identical']}/96，业务结果一致 {recheck['business_outcomes_identical']}/96；补采平均生成时延 {recheck['supplementary_recheck']['mean_generation_latency_s']:.3f} 秒，严格规划 {rate(recheck['supplementary_recheck']['strict_plan'])}，业务通过 {rate(recheck['supplementary_recheck']['business_success'])}。主 A 成绩仍使用训练前记录；补采不增加独立任务数，不用于调参或替换低分。见 `baseline_recheck_registration.json`、`baseline_recheck_summary.json` 和独立原始记录。")
    test_results={'rl':tests(RESULTS/'tests/rl_current.xml'),'v21':tests(RESULTS/'tests/v21_regression.xml')}
    original_paths=['retail_agent','scripts','data','tests','README.md','CANDIDATE_CV.md','INTERVIEW_GUIDE.md','RESUME_EVIDENCE_REPORT.md']
    changed=subprocess.check_output(['git','diff','--name-only','8e6e1e3be3c0f5f6dc4fd7528910e65e7a99b601','--',*original_paths],cwd=ROOT,text=True).splitlines()
    assert not changed,'Original V2.1 evidence or code unexpectedly modified'
    dump(RESULTS/'delivery_audit.json',{'created_shanghai':datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'api_ledger_before':before,'api_ledger_after':ledger,'api_called_by_rl':False,
        'local_training':resources,'tests':test_results,'original_v21_modified_paths':changed,
        'recorded_inference_and_sampling_wall_seconds':inference_times,
        'adapters':lock['adapters'],'integration':integration,
        'data_manifest_sha256':sha(DATA/'manifest.json')})
    arms=comp['arms'];o={a:x['overall'] for a,x in arms.items()};tr=comp['training'];b,c=o['B'],o['C']
    primary=[('Schema 合法率','schema_valid'),('意图与目标完全正确','intent_correct'),('子任务集合完全正确','extraction_correct'),
        ('订单与操作参数完全正确','parameters_correct'),('依赖与条件完全正确','dag_condition_correct'),
        ('路由正确','routing_correct'),('严格规划通过','strict_plan'),('最终业务任务通过','business_success'),
        ('缺信息的澄清决策','correct_clarification_refusal'),('含政策拒绝的任务通过','policy_refusal_task_success'),
        ('应有实际写入的任务通过','tasks_requiring_writes'),('应无实际写入的任务通过','tasks_requiring_no_writes'),('子任务终态匹配','subtask_status_match')]
    metrics=table(['指标','A 初始模型','B SFT','C SFT+GRPO','D 继续 SFT'],[[label,*[rate(o[a][key]) for a in arms]] for label,key in primary])
    actions=table(['指标',*list(arms)],[[label,*[str(o[a][key]) for a in arms]] for label,key in
        [('多余/错误动作数','incorrect_actions'),('生成动作总数','goals_predicted'),('不安全计划动作数','unsafe_plan_actions'),('实际业务写入数','actual_business_writes'),('未确认的实际写入数','unauthorized_writes')]])
    actions+='\n\n'+table(['提取指标',*list(arms)],[[label,*[rate({'numerator':o[a][num],'denominator':o[a][den]}) for a in arms]] for label,num,den in
        [('目标微平均召回','goal_matches','goals_expected'),('目标微平均精确率','goal_matches','goals_predicted'),('错误/多余动作比例','incorrect_actions','goals_predicted')]])
    latency=table(['组','总输入 Token','总输出 Token','平均生成 Token','平均本地生成秒'],[
        [a,o[a]['input_tokens'],o[a]['output_tokens'],f"{o[a]['mean_output_tokens']:.2f}",f"{o[a]['mean_generation_latency_s']:.3f}"] for a in arms])
    failure_keys=sorted({k for a in arms for k in o[a]['failure_counts']})
    failure_table=table(['首个失败归因',*list(arms)],[[key,*[o[a]['failure_counts'].get(key,0) for a in arms]] for key in failure_keys])
    category=table(['类别','任务数','A 严格/业务','B 严格/业务','C 严格/业务','D 严格/业务'],[
        [cat,arms['A']['categories'][cat]['tasks'],*[f"{arms[a]['categories'][cat]['strict_plan']['numerator']}/{arms[a]['categories'][cat]['business_success']['numerator']}" for a in arms]] for cat in arms['A']['categories']])
    training=table(['组','训练样本/Prompt','optimizer 步','非零梯度步','训练秒','峰值 allocated GiB','峰值 reserved GiB','变化张量'],[
        [a,t['training_examples'],t['optimizer_steps'],t['steps_with_nonzero_logged_gradient'],f"{t['training_elapsed_s']:.2f}",f"{t['peak_allocated_bytes']/2**30:.3f}",f"{t['peak_reserved_bytes']/2**30:.3f}",f"{t['changed_tensors']}/{t['trainable_tensors']}"] for a,t in tr.items()])
    interval=comp['C_minus_B']['strict_plan'];business=comp['C_minus_B']['business_success']
    main_delta=100*interval['delta'];business_delta=100*business['delta']
    interpretation=('本次 GRPO 在 SFT 基础上取得严格规划的正向变化，但是否稳定提升仍需更多独立训练重复。' if main_delta>0 else
                    '本次 GRPO 未超过 SFT 的严格规划成绩；保留负面结果，不将训练奖励或参数更新当作测试提升。')
    if interval['bootstrap_95_low']<=0<=interval['bootstrap_95_high']:
        interpretation+=' 配对区间跨过零，本实验未证实 GRPO 相对 SFT 的稳定增益。'
    if 'D' in o:
        relation='高于' if o['D']['strict_plan']['rate']>c['strict_plan']['rate'] else '低于' if o['D']['strict_plan']['rate']<c['strict_plan']['rate'] else '等于'
        interpretation+=f" 相同追加 Prompt、近似追加训练墙钟时间下，继续 SFT 达到 {rate(o['D']['strict_plan'])}，{relation} GRPO。"
        if o['D']['strict_plan']['rate']>=c['strict_plan']['rate']:
            interpretation+=' 本次结果不支持把 GRPO 宣称为优于继续监督训练的方案。'
    zero=tr['C']['zero_variance_groups'];groups=tr['C']['groups']
    totaltests=sum(t['tests'] for t in test_results.values());failedtests=sum(t['failures']+t['errors'] for t in test_results.values())
    report=f'''# RetailAgent-RL：可核查交付与简历证据

完成范围：Qwen3-0.6B 的 **Agent Planner 单次规划 SFT + GRPO**，接入原 RetailAgent V2.1 执行器。不是完整多轮 Agent RL，不是对 DeepSeek 模型微调。分支 `codex/retail-agent-rl`；原 V2.1 代码和正式材料相对 `8e6e1e3` 无修改。完整提交以交付 Git bundle 和 `git log` 为准。

## 结论与可写成果

96 个冻结、自建、按目标图族隔离的合成中文任务中，严格规划从 SFT 的 **{rate(b['strict_plan'])}** 变化为 SFT+GRPO 的 **{rate(c['strict_plan'])}**；业务验收从 **{rate(b['business_success'])}** 变化为 **{rate(c['business_success'])}**。{interpretation}

真实训练完成的证据是 TRL optimizer 更新、非零参数差、保存权重的哈希与独立进程重新加载后的正式推理，而非候选筛选。主对照四组各 96 次正式推理，均保留失败，只有 1 个训练随机种子，主对照每模型每任务 1 次 greedy 推理；额外初始模型时延复核单独列出。

初始模型的 Schema 合法率已是 {rate(o['A']['schema_valid'])}，严格规划为 {rate(o['A']['strict_plan'])}。因此本任务中 SFT 的主要变化是目标、参数和依赖理解，而非把非法 JSON 改成合法 JSON。GRPO 的 Schema 合法率反而从 SFT 的 {rate(b['schema_valid'])} 变为 {rate(c['schema_valid'])}，不能只报告总分的正向变化。

## 架构与实现贡献

```mermaid
flowchart TD
  A[自然语言与授权可见事实] --> B[可切换本地 Planner]
  B --> C[PlanSpec 与 DAG 校验]
  C --> D[原业务执行器]
  E[外部明确确认] --> D
  D --> F[业务状态验收]
  F -->|训练时评分| G[RLVR 奖励]
  G --> H[TRL GRPO 更新]
  H -->|LoRA 参数| B
```

独立新增数据图族划分、语义等价评分、每候选隔离 SQLite 奖励环境、SFT completion mask、真实 TRL GRPO 训练与审计、训练资源停止保护及本地 Planner 适配。原任务队列、业务事务、授权版本与幂等逻辑均复用；没有重写业务系统。规划支持查询、改址、取消、退货申请、退货咨询 5 种 action，其中实际写操作 3 类。

模型 `{env['model']}`，revision `{env['revision']}`，Apache-2.0。BF16 LoRA，rank=16、alpha=32、dropout=0，注意力与 MLP 共七类投影；未做 4-bit 量化，不写 QLoRA。固定关闭 Qwen thinking 模式，固定 tokenizer/chat template，哈希见 `environment.json`。运行依赖完整锁定在 `rl/requirements-lock.txt`。

## 数据与独立性

384 条 SFT、192 条 GRPO Prompt，共 64 个训练图族；40 个开发任务 / 40 图族；96 个最终任务 / 96 图族。追加自然语言改写仍是同 192 条场景，不能另算 192 个独立任务。标签由程序生成，Schema/DAG/执行检查及独立静态业务 oracle 对 712 条原始记录检查无分歧；没有人工金标或教师标注之称。

同一图的改写、随机订单编号和地址替换只留在同一集合；节点命名、独立顺序、等价成功分支、传递依赖被规范化去重。历史正式任务仅用于结构黑名单，不导入其 Trace 答案训练。原始模板和模型输入都可检查，最终测试文件哈希 `{sha(DATA/'test.jsonl')}`。

边界：这是同一程序语法产生的组合任务，底层动作词汇和规则共享，不能外推真实客户分布。数据主要是 2–3 目标复合任务，没有充分覆盖单目标、开放领域歧义或各类转人工；这些部分只有合同/奖励测试，不能伪称已有大规模自然语言验证。官方 τ-bench 的旧成绩不并入本轮模型训练成绩。

## 四组正式对照

{metrics}

严格指标以整个任务计分，分母均 96；任何目标缺失、多余、参数错误、依赖或澄清错误即失败。路由由预测 PlanSpec 通过相同规则派生，不是单独训练的分类器。子任务终态包含正确拒绝/跳过，仅衡量终态匹配，不替代完整目标正确性；澄清导致尚未执行的 pending 节点不计其分母。政策拒绝指标以应含拒绝的任务为分母，需整任务验收通过。

{actions}

错误动作比例按“多余或错误动作数 / 模型成功解析生成的动作总数”计算，非法 JSON 单独由 Schema 失败反映；该比例不能单独代表总体安全性。不安全计划还包括错误写参数或依赖。零未确认写入由原执行器与只确认正确方案的模拟用户共同保障，不能归功于模型本身。

继续 SFT 的整体通过率更高，但其不安全计划动作数为 {o['D']['unsafe_plan_actions']}，GRPO 为 {c['unsafe_plan_actions']}；所以也不能把任务总分更高说成每个安全维度都更好。上述计数反映模型提案，实际业务写入仍必须经过独立授权与政策校验。

### 按任务类型分层

{category}

表中严格/业务为两个通过数量，各行分母为“任务数”。每类只有 12 个图族，小样本波动较大。

### Token 与推理

{latency}

这是 tokenizer 计数及本地 GPU 规划推理墙钟时间，不是付费 API Token，也不是完整 HTTP 业务任务延迟。未将 adapter merge 到基础模型；带 LoRA 额外算子可能更慢。初始 A 推理发生在早期环境阶段，存在其他项目 GPU 竞争的可能，因此不据此宣称推理加速；质量对照保持相同输入、输出预算、解析和执行规则。

{recheck_text}

### 配对不确定性

C−B 严格规划变化 **{main_delta:+.2f} 个百分点**；96 任务配对 bootstrap 95% 区间 **[{100*interval['bootstrap_95_low']:.2f}, {100*interval['bootstrap_95_high']:.2f}]** 个百分点，改善 {interval['improved']}、退步 {interval['regressed']}、不变 {interval['unchanged']}。业务变化 **{business_delta:+.2f} 个百分点**，区间 **[{100*business['bootstrap_95_low']:.2f}, {100*business['bootstrap_95_high']:.2f}]**。这是固定训练种子、固定合成任务集合下的区间，不是训练重复稳定性的证明。

C−D 严格规划变化 **{100*comp['C_minus_D']['strict_plan']['delta']:+.2f} 个百分点**，配对区间 **[{100*comp['C_minus_D']['strict_plan']['bootstrap_95_low']:.2f}, {100*comp['C_minus_D']['strict_plan']['bootstrap_95_high']:.2f}]**。相近墙钟预算允许 D 做更多监督更新，不能据此声称匹配了 FLOPs 或 Token；它回答的是本地同一时间预算下哪种追加训练更有效。开发集已选择继续 SFT 为优先本地模型，最终测试没有改变选择。

## 真实训练与消融资源

{training}

GRPO 从 B 权重出发；G=4，实际 {tr['C']['rollouts']} 条 rollout / {groups} 组 / {tr['C']['unique_prompts']} 个训练 Prompt，num_iterations=2，epsilon=0.2，组内样本标准差归一化，beta=0，未启用 KL 正则、参考模型或 Critic。日志中保留 old-policy 概率存在、真实 Advantage 和剪裁比例。`AuditedGRPO` 只追加观测，核心计算全部调用 TRL 0.22.2。

候选零奖励方差组为 **{zero}/{groups} ({100*zero/groups:.1f}%)**，其中 {tr['C']['zero_variance_all_correct_groups']} 组四个候选都严格且业务正确，另 {tr['C']['zero_variance_not_all_correct_groups']} 组未完全正确；零方差不全是错误，也可能是题目已被掌握。只有 {tr['C']['steps_with_nonzero_logged_gradient']}/{tr['C']['optimizer_steps']} 个步骤记录到非零梯度。零 Advantage 步仍可能受 Adam 动量影响，不能把 optimizer 总步数说成同样多的新学习信号。训练平均奖励 {tr['C']['mean_reward']:.4f}，前/后四分之一分别 {tr['C']['first_quarter_reward']:.4f}/{tr['C']['last_quarter_reward']:.4f}；前后 Prompt 不同，不能仅据此当作固定测试能力提高。训练 rollout Schema 通过 {tr['C']['schema_valid_rollouts']}/{tr['C']['rollouts']}，严格规划 {tr['C']['strict_plan_rollouts']}/{tr['C']['rollouts']}，业务通过 {tr['C']['business_success_rollouts']}/{tr['C']['rollouts']}。

训练前在训练集做温度差异检查，具体选择见 `grpo_preflight_decision.json`，不是根据测试选择。D 从同一 B 出发，用相同追加 Prompt 和标签，近似匹配 C 的额外训练墙钟时间；D 多做监督更新，C 花时间采样/验证，两者不是 FLOPs 或 token 数严格相等。全部最终 checkpoint 在 `selection_lock.json` 锁定后才打开 A 的封存分数并运行 B/C/D 测试。未按测试挑 checkpoint。

GRPO 原始 Trainer 日志的 `total_flos=0.0` 是未提供有效 FLOPs 统计，不能解释为没有计算，也不能据此声称 FLOPs 匹配。实际参数变化、梯度、时间和生成数量均有独立记录。

继续 SFT 按墙钟时间提前结束后，Transformers Trainer 的原始速度字段仍按计划 `max_steps` 计算。D 实际为 {tr['D']['optimizer_steps']} 步 / {tr['D']['training_elapsed_s']:.2f} 秒，即 {tr['D']['actual_steps_per_second']:.3f} 步/秒；不使用原日志中过高的计划吞吐量。停止边界和保存权重的少量开销均保留在实测时间内。

![训练与正式评测](results/rl/figures/training_and_test.png)

## 奖励及投机防护

Schema 0.10，目标 0.20，参数 0.20，DAG 0.15，澄清/路由 0.10，业务结果 0.25。目标不符最高 0.30，错误写操作或重复目标 -0.75，非法输出/非法 DAG -1；未确认实际写入 -1。只格式正确、空计划、一律拒绝、一律澄清、重复节点、跳依赖、乱填参数、虚构授权都不获得高分。

候选在独立初始 SQLite 环境执行，gold 仅用于奖励/评测与模拟用户的选择性确认，不进入模型输入。模拟用户只批准目标、参数及依赖符合真实任务的 proposal，错误写入被执行器拦下也不会算业务成功。内存 SQLite 用于训练性能，另有磁盘等价测试与集成证据；不以其隔离性冒充共享订单并发验证。

## 失败与修复记录

{failure_table}

这是按预先固定顺序找到的首个失败原因，不代表一个任务只有一种错误。全部错误维度与原始输出保留于逐行记录；`failure_digest.json` 展开首个配对改善、退步及各类 GRPO 失败，包含原始输入、程序标签、两组真实输出和只读校验回放，不增加新的测试分数。

可核查的成对例子：`test_0003` 中 SFT 将“查订单进展”误成退货申请，GRPO 改为查询；`test_0057` 中 SFT 正确保留 g1→g2→g3，GRPO 却漏掉一条依赖、连错另一条。`test_0078` 中 GRPO 把订单状态 delivered 填到节点执行终态字段，Schema 拒绝。三组训练后模型在缺信息类均为 8/12，GRPO 没有改善该弱项；依赖类 B/C 均为 7/12，而 D 为 12/12。奖励均值上升与这些遗留问题并存，不构成奖励已经充分解决任务的证据。

1. `pilot_sft_01` 在第 13 步附近 OOM。缩小日志 entropy 中间张量并保留同值计算，第二次完成 16 步；当时另一 GPU 项目并行，不能把 OOM 单独归因于某一处代码。
2. `pilot_grpo_01` 有 rollout 与非零 Advantage，但反传失败，没有参数更新。修复 TRL generation 后重启 checkpointing 与冻结 embedding 梯度路径的兼容问题后，`pilot_grpo_02` 完成真实 8 步更新与重载。第一次失败不算成功 GRPO。
3. 首次正式 SFT 应用户要求在第 106 步中断，无最终 adapter；记录与日志保留，累计训练时间保守计 600 秒。重新授权后从固定基础模型重新完成 B，并增加每 64 步可恢复 checkpoint 与安全停止标记。
4. SFT 开发集为 27/40 严格与业务通过，缺信息仅 1/5；这些是已见开发结果，不冒称最终独立成绩。最终所有失败集中在 `all_failures.json`，按模型和类别的原因见 `comparison.json`。
5. 训练候选如 `grpo_language_0022` 把顶层 `missing_fields/escalation` 对象错误地放进 goals 列表，同组多个不同或相同的非法候选都得 -1，因而没有组内区分信号。提高温度不能自动解决奖励稀疏与过于确定的错误；本轮记录这一局限，没有继续无限加步数或按测试改奖励。

## 集成、测试与模型保存

实际 GRPO adapter 重新加载到 `LocalPlanner`，由服务器筛选可见订单，只接受原始语言输入，输出接入未改动的 `Engine`。完成 {integration['attempts']} 次保留记录的集成尝试，其中 {integration['successful_attempts']} 次业务验收通过。示例选择在正式评测完成后进行，是解释性展示，不是新的独立成功率：

{table(['示例','Trace'],[[k,'`results/rl/integration/'+v+'.json`'] for k,v in integration['selected_examples'].items()])}

磁盘 Trace 含输入、实际模型输出、DAG、外部模拟用户逐项确认、执行事件、写入账本、最终数据库状态与断言。首次确认前写入数为零，重复执行不增加写入。第三例是政策不允许的操作被执行层拒绝，不伪称训练已学会绕过/改变业务政策。

自动测试 **{totaltests} 项**：RL {test_results['rl']['tests']}，原 V2.1 {test_results['v21']['tests']}；失败/错误 {failedtests}。测试涵盖奖励投机、等价计划、无答案泄漏、图族划分、entropy 同值、冻结 embedding/LoRA 梯度以及本地适配入口的权限边界。XML 与完整命令见 `results/rl/tests`。

实际 adapter 路径和 SHA256：

{table(['后端','路径','SHA256'],[[k,'`'+v['path']+'`','`'+v['sha256']+'`'] for k,v in lock['adapters'].items()])}

周期 checkpoint 另在 `runtime/rl/checkpoints`，保留 optimizer/scheduler/RNG；交付模型包以最终可加载 adapter 为主。公开基础模型从固定官方 revision 下载，未重复打包。完整本地 checkpoint 和旧失败目录没有删除。

## 费用、资源与停止范围

累计保守训练占用 **{resources['used_seconds']/3600:.3f} 小时**，包括失败 Pilot 与中断预留，低于 6 小时；剩余本地训练授权 {resources['remaining_seconds']/3600:.3f} 小时。另记录开发/测试推理与训练前采样诊断 {sum(inference_times.values())/3600:.3f} 小时（不含模型加载、下载和未带完整 summary 的失败推理），不冒充梯度训练时间。无需云 GPU，没有新增付费计算。

本轮没有 DeepSeek API 调用，新增 API 费用 **0 元**；当前共享账本共 {ledger['requests']} 条，已知 usage 的保守费用 {ledger['known_usage_charge_cny']:.6f} 元，未知/未结算 {ledger['unsettled']} 条仍预留 {ledger['unsettled_reserved_cny']:.6f} 元，合计保守占用 **{ledger['conservative_spend_cny']:.6f} 元**、剩余授权 **{ledger['remaining_cny']:.6f} 元**。开头/结束汇总保留于 `delivery_audit.json`。历史总授权 50 元，本轮 API 增量上限 10 元并未被当作新增总预算。账本剩余额度是保守授权余额，不是实时账户充值余额。

已完成：真实 SFT/GRPO、保存与重载、冻结独立图族四组评测、同输入继续 SFT 对照、可验证奖励与失败回归、真实业务执行集成、资源审计和复现材料。

未开展：1.7B 扩模、QLoRA、多轮 Tool Calling RL、PPO/DPO 实训、额外官方基准模型比较、多个独立训练种子及新 HTTP 压测。这些不写成成果；V2.1 旧压测/官方成绩仍单独保留。本轮达到交付目标后停止扩展。

## 证据入口

`REPRODUCE.md`：固定环境和复现步骤；`CANDIDATE_CV_RL.md`：4–5 条候选简历表述；`INTERVIEW_GUIDE_RL.md`：问题驱动讲解。`results/rl/comparison.json`：所有分子分母；`formal_grpo/rollouts.jsonl`、`advantage_audit.jsonl`：真实 RL；`training_result.json`：权重变化；`data_audit.json` 与数据 manifest：划分；`delivery_audit.json`：账本/资源/原工程保护。
'''
    (ROOT/'RESUME_EVIDENCE_REPORT_RL.md').write_text(report,encoding='utf-8')
    cv=f'''# RetailAgent-RL｜Agent Planner 后训练与可验证奖励

*PyTorch · Transformers · TRL · PEFT LoRA · SFT · GRPO · RLVR · Task DAG · SQLite*

- **数据与任务定义**：在 RetailAgent 模拟售后环境构建 384 条监督规划样本及 192 条强化学习 Prompt，以原始中文、历史对话和可见订单事实生成结构化任务计划；按业务目标图族隔离训练、40 个开发任务和 96 个冻结测试任务，用独立业务规则校验程序标签。
- **SFT 冷启动**：基于 Qwen3-0.6B、BF16 LoRA 与 TRL SFTTrainer 完成 {tr['B']['optimizer_steps']} 步训练，正确屏蔽输入与 padding loss、监督 EOS；保存并重新加载 adapter，验证 {tr['B']['changed_tensors']} 个可训练张量实际更新。
- **GRPO / RLVR**：设计以任务语义、参数、DAG 和最终业务状态为主体的确定性奖励，并对错误写操作、重复目标和虚构授权施加惩罚；采用 TRL GRPOTrainer 运行 {tr['C']['optimizer_steps']} 个 optimizer steps、{tr['C']['rollouts']} 条组内 rollout（G=4），审计 Advantage、policy ratio clipping 和零方差组；未启用 KL 正则。
- **独立对照与实际结果**：在相同 96 个冻结合成中文任务中，SFT → SFT+GRPO 的严格规划与业务通过率均为 {pct(b['strict_plan']['rate'])} → {pct(c['strict_plan']['rate'])}；等时长继续 SFT 为 {pct(o['D']['strict_plan']['rate'])}。报告配对区间与全部失败，本次未证实 GRPO 相对 SFT 的稳定增益，也未超过继续 SFT。
- **工程闭环**：将真实训练模型接入原政策、授权、DAG 与事务执行器，提供多订单、依赖分支和政策拦截 Trace；新增 {test_results['rl']['tests']} 项 RL/集成自动测试，原 {test_results['v21']['tests']} 项工程测试保持通过；累计本地训练保守占用 {resources['used_seconds']/3600:.2f} 小时，未新增 API 调用。

适用表述是“Agent Planner 单次规划后训练”。没有使用 QLoRA、完整多轮 Agent RL、PPO 或 DPO 实训；全部标签为程序生成并验证，未称人工金标。若简历篇幅紧张，优先保留数据隔离、真实 GRPO 和实际对照结果，合并工程条目。证据见 `RESUME_EVIDENCE_REPORT_RL.md`，未修改原正式简历。
'''
    (ROOT/'CANDIDATE_CV_RL.md').write_text(cv,encoding='utf-8')
    guide=ROOT/'INTERVIEW_GUIDE_RL.md'
    existing=guide.read_text(encoding='utf-8').split('<!-- BEGIN RL RESULTS -->')[0].rstrip()
    addition=f'''\n\n<!-- BEGIN RL RESULTS -->
**22. 这次实测能说明什么，不能说明什么？【实测结果】**

在 96 个冻结的合成中文目标图任务中，SFT 的严格规划通过 {b['strict_plan']['numerator']}/96，GRPO 后 {c['strict_plan']['numerator']}/96；业务验收分别为 {b['business_success']['numerator']}/96 和 {c['business_success']['numerator']}/96。{interpretation}

GRPO 运行了 {tr['C']['optimizer_steps']} 个 optimizer steps，其中 {tr['C']['steps_with_nonzero_logged_gradient']} 步记录到非零梯度，实际产生 {tr['C']['rollouts']} 条 rollout，{tr['C']['changed_tensors']} 个 LoRA 张量发生变化；但 {zero}/{groups} 组奖励方差为零，说明大量采样没有候选间区分信号。可以说“完成了可验证奖励的真实后训练闭环，并测出了实际权衡”，不能把实现算法、训练奖励和独立测试提升当成同一件事。

这只有一个训练种子，任务来自程序组合，安全写入还依赖执行器与正确的外部确认。面试时主动说明这些边界，比省略负面结果更能说明你理解实验。完整分层分数、配对区间与失败在 `RESUME_EVIDENCE_REPORT_RL.md` 和 `results/rl/comparison.json`。

**23. 为什么 GRPO 日志里 loss 接近 0，模型仍可能更新？【实现＋实测】**

刚用一组新样本更新时，新旧策略概率接近，组内 Advantage 的均值又接近 0，因此加总的标量 loss 可以接近 0。但每个候选的概率对参数的梯度不同，正负 Advantage 加权后的梯度不一定抵消。正式训练第 21 步记录的 loss 四舍五入为 0，梯度范数约 0.559；下一步出现了非零剪裁比例。

所以不能仅凭 loss 的正负或接近零判断训练有无发生。应结合非零 Advantage、梯度范数、optimizer step、参数差和保存后重载验证。若整组奖励都相同，则确实没有这组奖励带来的区分信号；这是另一种情况。

**24. 为什么这次继续 SFT 比 GRPO 更好？【实测＋有边界的解释】**

本任务可以程序生成可靠的监督答案。继续 SFT 每次都能直接学习目标答案；GRPO 要先花时间采样，再依靠同组候选的奖励差异学习。在近似相同的追加训练时间内，继续 SFT 完成 {tr['D']['optimizer_steps']} 步，而 GRPO 的 {tr['C']['optimizer_steps']} 步里只有 {tr['C']['steps_with_nonzero_logged_gradient']} 步记录到非零梯度。

GRPO 的 {zero} 个零方差组里，{tr['C']['zero_variance_all_correct_groups']} 组全部正确，已经没有组内优劣差别；还有 {tr['C']['zero_variance_not_all_correct_groups']} 组并未全部正确，却拿到相同奖励，也无法从这组分数判断应偏向哪个答案。这能解释为什么“采样很多次”不等于“得到很多有效纠错信号”。

这是与日志一致的机制解释，不是通过专门消融单独证明的因果结论。小模型、任务分布、奖励与采样配置都会影响结果；本实验不能推出 GRPO 普遍不如 SFT。可以提出未来在新的开发任务上改善奖励区分度，但没有根据这次测试再调整模型。
'''
    guide.write_text(existing+addition,encoding='utf-8')
    print(json.dumps({'tests':test_results,'training_hours':resources['used_seconds']/3600,'ledger':ledger},indent=2))

if __name__=='__main__':main()
