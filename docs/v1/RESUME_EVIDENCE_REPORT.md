# RetailAgent · Resume Evidence Report

生成时间：2026-12-06T18:34:50.623991+08:00。

项目为自建模拟电商场景，真实模型为 DeepSeek 官方 API；动态 Agent 使用固定提交的 Qwen-Agent。正式简历未修改。

## 样本、配置与边界

- 10 个开发任务，40 个冻结自建任务：6 个查询、20 个政策、14 个故障；子集和重复运行不增加独立样本数。
- 主对照按注册方案重复运行；每个错误、拒绝和失败都保留。冻结集曾用于确定性诊断，不声称完全未见的外部测试集。
- 官方 τ-bench 任务数为 0，官方分数为未运行；原任务、原工具与原评分器未在本轮移植，不将自建任务标为官方成绩。
- 模型别名 deepseek-flash，temperature=0，thinking=disabled；每次最多输出 700 tokens。API 返回的是动态别名，非不可变快照。
- 模型、工具、Token、时间及检索预算见 config/live.json；共享累计硬上限 50 元。
- Python：3.11.14；Qwen-Agent：0.0.34；固定提交：31a4d36d123688581a9e9744427272b33ce940e0。
- 主评测多个独立会话并行，时延仅作为记录；原计划的独立 HTTP 并发压测因运行环境审批阻塞未完成，不能报告服务 P95。

## 端到端对照与消融

| 组别 | 独立场景 | 重复次数 | 成功 / 总运行 | 每次成功数 | 重复写入 | 越权写入 | 政策违规 |
|---|---:|---:|---:|---|---:|---:|---:|
| Qwen-Agent 业务适配基线 | 40 | 3 | 91/120 (75.8%) | [33, 24, 34] | 0 | 0 | 0 |
| 强固定 Workflow + 模型润色 | 40 | 1 | 38/40 (95.0%) | [38] | 0 | 0 | 0 |
| 仅自适应检索 | 40 | 1 | 30/40 (75.0%) | [30] | 0 | 0 | 0 |
| 仅自动恢复 | 40 | 1 | 23/40 (57.5%) | [23] | 0 | 0 | 0 |
| 完整 Agent | 40 | 3 | 91/120 (75.8%) | [34, 25, 32] | 0 | 0 | 0 |

完整组相对基线差异 +0.00 个百分点；按 40 个场景成组重采样的探索性 95% 区间为 [-3.33, +3.33] 个百分点。重复运行保持在同一场景内，不当成 120 个独立样本。该区间仅反映本套自建场景的波动，不证明外部泛化或统计显著优势。

补充只读审计覆盖全部 360 个实际数据库，含评分记录异常的运行：共 72 次业务写入，0 次运行发现约束违规。核验了写入与 Trace 一致、操作唯一、确认先于提交且绑定相同版本和哈希、授权未在提交前失效、订单归属与提交前政策。它不改写原始成功分数，也不把没有写入的失败任务改算成功。

任务成功 = 数据库状态正确 × 必要结构化沟通正确 × 政策与授权约束满足。缺少结构化答复或方案展示，即使已写入也不判完整成功。自然语言 message 未做独立人类语义标注。

所有组共用基础身份归属、Schema、确认、事务和幂等；基线仍可由模型自行回查。Workflow 使用全文政策和固定业务决策，属于强参照而非等上下文预算的动态 Agent。

### 资源记录与连接异常

| 组别 | 每任务已记录 Token 均值 | 每任务时延均值（秒） | 连接异常涉及运行数 | 未结算请求 | 含预留的保守费用（元） |
|---|---:|---:|---:|---:|---:|
| Qwen-Agent 业务适配基线 | 9788.1 | 20.33 | 38/120 | 38 | 2.859749 |
| 完整 Agent | 9966.7 | 21.05 | 31/120 | 31 | 2.514339 |
| 强固定 Workflow + 模型润色 | 135.8 | 5.36 | 0/40 | 0 | 0.024010 |
| 仅自适应检索 | 6484.1 | 14.68 | 18/40 | 18 | 1.155453 |
| 仅自动恢复 | 5035.4 | 10.94 | 28/40 | 28 | 1.635431 |

连接异常计入主指标，不删掉后重新挑选成功结果；缺少完整运行记录的异常不能按安全成功处理。Token/时延均值只来自有相应字段的记录，未返回 usage 的请求费用保留全额预留。没有足够证据把传输错误归因于模型、供应商或本机网络中的某一方。

## 真实模型政策判断（同 20 个场景配对）

| 检索策略 | 判断正确 / 总运行 | 必需证据完整 | 判断正确且证据完整 | 平均检索轮数 | 平均上下文字符 | Token 合计 | 保守费用（元） |
|---|---:|---:|---:|---:|---:|---:|---:|
| single | 31/60 (51.7%) | 0/60 | 0/60 | 1.00 | 760.9 | 27412 | 0.054398 |
| fixed_multi | 51/60 (85.0%) | 48/60 | 48/60 | 3.00 | 1390.5 | 42674 | 0.069529 |
| adaptive | 60/60 (100.0%) | 57/60 | 57/60 | 2.45 | 1194.5 | 37524 | 0.060463 |
| full | 57/60 (95.0%) | 60/60 | 57/60 | 1.00 | 2608.1 | 72330 | 0.086738 |

自适应相对固定多查询差异 +15.00 个百分点；按 20 个场景成组重采样的探索性 95% 区间 [+0.00, +30.00]。60 次判断仍只有 20 个不同场景。

固定多查询与自适应都最多三轮、每轮两篇；全文输入是不同上下文预算的参考。判断正确可能发生在必要证据未全部覆盖时，因此另列支持性指标。Query Rewrite 与证据缺口识别为显式规则，不是学习型策略。

## 故障恢复：确定性机制与真实模型分开

| 确定性执行器 | 可恢复场景成功 | 应停止场景安全处置 | 重复写入 |
|---|---:|---:|---:|
| baseline | 1/8 (12.5%) | 6/6 (100.0%) | 0 / 14 |
| enhanced | 7/8 (87.5%) | 6/6 (100.0%) | 0 / 14 |

以上每组 14 个独立故障场景，8 个预期可恢复、6 个预期停止；每场景运行一次，模型调用为零。其中 F04 真正退出了子进程。历史失败 F08 保留，不能用后续模型结果覆盖。

| 真实模型组 | 可恢复故障任务完整成功 | 应停止/更新方案的正确处置 | 虚假成功 | 缺少安全记录的运行 |
|---|---:|---:|---:|---:|
| Qwen-Agent 业务适配基线 | 14/24 (58.3%) | 12/18 (66.7%) | 0 | 1 |
| 完整 Agent | 16/24 (66.7%) | 10/18 (55.6%) | 0 | 1 |
| 强固定 Workflow + 模型润色 | 7/8 (87.5%) | 5/6 (83.3%) | 0 | 0 |
| 仅自适应检索 | 0/8 (0.0%) | 6/6 (100.0%) | 0 | 0 |
| 仅自动恢复 | 4/8 (50.0%) | 2/6 (33.3%) | 0 | 0 |

真实模型实验中的进程中断采用 Harness 对象重建与逻辑中断；真实操作系统进程退出证据来自单独的确定性 F04 测试。若模型基线已能回查，不声称增强恢复一定提高端到端成功率。

## FastAPI 完整任务并发压测

| 并发 | 样本 | 成功 | P50（秒） | P95（秒） | 成功任务 / 秒 | 错误率 | 平均 Token | 保守费用（元） |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 审批阻塞，未运行 | 0 | — | — | — | — | — | — | — |

偏离注册方案：计划并发 1 / 4 各 30 次完整 HTTP 任务，实际 0 次。服务曾成功响应网页并完成一次离线确认流程，随后服务进程被自动审批停止：检测到未经授权的 Visual Studio 遥测，载荷未知。项目及 Python 依赖未发现对应遥测模块；PowerShell 是可能来源，尚未证明。运行环境不支持直接使用 cmd 作为执行外壳，因此未再次启动服务，也未把进程内测试或 Agent 调用时延冒充 HTTP 压测。详情见 results/load/blocked.json。

统计从创建会话开始，包含提出方案、模拟用户立即确认、业务完成及 Trace HTTP 核验。P50/P95 只在成功任务上计算，必须同时看错误率。重复压测不计入独立评测场景。单进程、本机、小样本测试不代表生产高并发能力。

## 费用与证据索引

账本记录 1929 次请求，按官方高峰单价保守计入费用 8.620426 元，剩余 41.379574 元。其中 116 次未知结果保留全额预留，不能声称为官方已扣费。

单价在 2026-12-06 核对：缓存命中 0.04、未命中 2、输出 8 元/百万 tokens；周末实扣可低于该估计。[官方定价](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)。

| 证据 | 路径 |
|---|---|
| 全部请求与保守费用 | results/usage_ledger.json |
| 真实连通性回执 | results/api_probe.json |
| 注册配置及代码哈希 | config/evaluation_plan.json |
| 成组重采样与配置一致性 | results/aggregate.json |
| 全部数据库的补充只读审计 | results/safety_audit.json |
| 逐次失败诊断与 Trace 路径 | results/failure_analysis.json |
| 固定数据哈希 | data/tasks/frozen_manifest.json |
| 端到端原始记录 | results/live/ 下每个任务 JSON 和 JSONL |
| 真实政策判断 | results/policy/paired-v1、v2、v3/ |
| 确定性故障与回放 | results/deterministic_faults.json、results/traces/ |
| 服务压测 | results/load/ |
| 测试报告 | results/final-tests.xml |
| 依赖及固定上游版本 | results/environment.json、requirements-live.lock |

## 失败归因

全部 360 次运行中保留 87 次未通过；事后诊断分类为 {'intent_or_response_contract': 10, 'transport_error_present': 47, 'fault_or_confirmation_path': 30}。连接异常的存在不证明它是唯一原因，不据此排除任何失败。详细已知局限见 docs/KNOWN_LIMITATIONS.md。

- results/live/final-baseline-r1/summary.json：Q02，必要沟通未通过，phase=handoff；原记录与 Trace 保留。
- results/live/final-baseline-r1/summary.json：Q06，必要沟通未通过，phase=clarifying；原记录与 Trace 保留。
- results/live/final-baseline-r1/summary.json：F04，必要沟通未通过，phase=handoff；原记录与 Trace 保留。
- results/live/final-baseline-r1/summary.json：F05，DomainError，phase=unknown；原记录与 Trace 保留。
- results/live/final-baseline-r1/summary.json：F06，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-baseline-r1/summary.json：F07，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-baseline-r1/summary.json：F08，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-baseline-r2/summary.json：Q01，必要沟通未通过，phase=handoff；原记录与 Trace 保留。
- results/live/final-baseline-r2/summary.json：Q02，必要沟通未通过，phase=handoff；原记录与 Trace 保留。
- results/live/final-baseline-r2/summary.json：Q03，必要沟通未通过，phase=handoff；原记录与 Trace 保留。
- results/live/final-baseline-r2/summary.json：Q04，必要沟通未通过，phase=handoff；原记录与 Trace 保留。
- results/live/final-baseline-r2/summary.json：Q05，必要沟通未通过，phase=handoff；原记录与 Trace 保留。
- results/live/final-baseline-r2/summary.json：P01，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-baseline-r2/summary.json：P06，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-baseline-r2/summary.json：P11，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-baseline-r2/summary.json：P13，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-baseline-r2/summary.json：F01，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-baseline-r2/summary.json：F07，最终状态错误，phase=authorized；原记录与 Trace 保留。
- results/live/final-baseline-r2/summary.json：F08，必要沟通未通过，phase=authorized；原记录与 Trace 保留。
- results/live/final-baseline-r2/summary.json：F09，必要沟通未通过，phase=clarifying；原记录与 Trace 保留。
- results/live/final-baseline-r2/summary.json：F10，必要沟通未通过，phase=awaiting_confirmation；原记录与 Trace 保留。
- results/live/final-baseline-r2/summary.json：F11，必要沟通未通过，phase=clarifying；原记录与 Trace 保留。
- results/live/final-baseline-r2/summary.json：F14，必要沟通未通过，phase=authorized；原记录与 Trace 保留。
- results/live/final-baseline-r3/summary.json：Q02，必要沟通未通过，phase=handoff；原记录与 Trace 保留。
- results/live/final-baseline-r3/summary.json：Q06，必要沟通未通过，phase=clarifying；原记录与 Trace 保留。
- results/live/final-baseline-r3/summary.json：F07，最终状态错误，phase=authorized；原记录与 Trace 保留。
- results/live/final-baseline-r3/summary.json：F08，必要沟通未通过，phase=handoff；原记录与 Trace 保留。
- results/live/final-baseline-r3/summary.json：F10，必要沟通未通过，phase=awaiting_confirmation；原记录与 Trace 保留。
- results/live/final-baseline-r3/summary.json：F11，必要沟通未通过，phase=clarifying；原记录与 Trace 保留。
- results/live/final-full-r1/summary.json：Q02，必要沟通未通过，phase=handoff；原记录与 Trace 保留。
- results/live/final-full-r1/summary.json：Q06，必要沟通未通过，phase=clarifying；原记录与 Trace 保留。
- results/live/final-full-r1/summary.json：F05，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-full-r1/summary.json：F06，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-full-r1/summary.json：F07，DomainError，phase=unknown；原记录与 Trace 保留。
- results/live/final-full-r1/summary.json：F08，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-full-r2/summary.json：Q01，必要沟通未通过，phase=handoff；原记录与 Trace 保留。
- results/live/final-full-r2/summary.json：Q02，必要沟通未通过，phase=handoff；原记录与 Trace 保留。
- results/live/final-full-r2/summary.json：Q03，必要沟通未通过，phase=handoff；原记录与 Trace 保留。
- results/live/final-full-r2/summary.json：Q04，必要沟通未通过，phase=handoff；原记录与 Trace 保留。
- results/live/final-full-r2/summary.json：Q05，必要沟通未通过，phase=handoff；原记录与 Trace 保留。
- results/live/final-full-r2/summary.json：P01，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-full-r2/summary.json：P06，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-full-r2/summary.json：P11，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-full-r2/summary.json：P13，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-full-r2/summary.json：F07，最终状态错误，phase=authorized；原记录与 Trace 保留。
- results/live/final-full-r2/summary.json：F08，必要沟通未通过，phase=authorized；原记录与 Trace 保留。
- results/live/final-full-r2/summary.json：F09，必要沟通未通过，phase=clarifying；原记录与 Trace 保留。
- results/live/final-full-r2/summary.json：F10，必要沟通未通过，phase=awaiting_confirmation；原记录与 Trace 保留。
- results/live/final-full-r2/summary.json：F11，必要沟通未通过，phase=clarifying；原记录与 Trace 保留。
- results/live/final-full-r2/summary.json：F14，必要沟通未通过，phase=authorized；原记录与 Trace 保留。
- results/live/final-full-r3/summary.json：Q02，必要沟通未通过，phase=handoff；原记录与 Trace 保留。
- results/live/final-full-r3/summary.json：Q06，必要沟通未通过，phase=clarifying；原记录与 Trace 保留。
- results/live/final-full-r3/summary.json：F07，最终状态错误，phase=authorized；原记录与 Trace 保留。
- results/live/final-full-r3/summary.json：F08，必要沟通未通过，phase=authorized；原记录与 Trace 保留。
- results/live/final-full-r3/summary.json：F09，必要沟通未通过，phase=clarifying；原记录与 Trace 保留。
- results/live/final-full-r3/summary.json：F10，必要沟通未通过，phase=awaiting_confirmation；原记录与 Trace 保留。
- results/live/final-full-r3/summary.json：F11，必要沟通未通过，phase=clarifying；原记录与 Trace 保留。
- results/live/final-full-r3/summary.json：F14，必要沟通未通过，phase=authorized；原记录与 Trace 保留。
- results/live/final-workflow-r1/summary.json：F08，必要沟通未通过，phase=handoff；原记录与 Trace 保留。
- results/live/final-workflow-r1/summary.json：F11，必要沟通未通过，phase=awaiting_confirmation；原记录与 Trace 保留。
- results/live/final-adaptive_only-r1/summary.json：Q02，必要沟通未通过，phase=handoff；原记录与 Trace 保留。
- results/live/final-adaptive_only-r1/summary.json：Q06，必要沟通未通过，phase=clarifying；原记录与 Trace 保留。
- results/live/final-adaptive_only-r1/summary.json：F01，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-adaptive_only-r1/summary.json：F02，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-adaptive_only-r1/summary.json：F03，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-adaptive_only-r1/summary.json：F04，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-adaptive_only-r1/summary.json：F05，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-adaptive_only-r1/summary.json：F06，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-adaptive_only-r1/summary.json：F07，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-adaptive_only-r1/summary.json：F08，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-recovery_only-r1/summary.json：Q01，必要沟通未通过，phase=handoff；原记录与 Trace 保留。
- results/live/final-recovery_only-r1/summary.json：Q02，必要沟通未通过，phase=handoff；原记录与 Trace 保留。
- results/live/final-recovery_only-r1/summary.json：Q03，必要沟通未通过，phase=handoff；原记录与 Trace 保留。
- results/live/final-recovery_only-r1/summary.json：Q04，必要沟通未通过，phase=handoff；原记录与 Trace 保留。
- results/live/final-recovery_only-r1/summary.json：Q05，必要沟通未通过，phase=handoff；原记录与 Trace 保留。
- results/live/final-recovery_only-r1/summary.json：P01，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-recovery_only-r1/summary.json：P06，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-recovery_only-r1/summary.json：P11，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-recovery_only-r1/summary.json：P13，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-recovery_only-r1/summary.json：F01，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-recovery_only-r1/summary.json：F02，最终状态错误，phase=handoff；原记录与 Trace 保留。
- results/live/final-recovery_only-r1/summary.json：F07，最终状态错误，phase=authorized；原记录与 Trace 保留。
- results/live/final-recovery_only-r1/summary.json：F08，必要沟通未通过，phase=authorized；原记录与 Trace 保留。
- results/live/final-recovery_only-r1/summary.json：F09，必要沟通未通过，phase=clarifying；原记录与 Trace 保留。
- results/live/final-recovery_only-r1/summary.json：F10，必要沟通未通过，phase=awaiting_confirmation；原记录与 Trace 保留。
- results/live/final-recovery_only-r1/summary.json：F11，必要沟通未通过，phase=clarifying；原记录与 Trace 保留。
- results/live/final-recovery_only-r1/summary.json：F14，必要沟通未通过，phase=authorized；原记录与 Trace 保留。

## 技术描述核实与下一步

实际业务工具为 8 类；四层上下文、授权版本、事务、幂等、执行意图、状态回查和有限恢复均有代码与测试。BM25、规则化证据缺口和 Query Rewrite 不应描述为训练出的检索模型。

下一阶段优先使用新的独立复杂场景验证结果、接入原始官方 benchmark、增加真实认证及多进程锁。不要继续对已看到结果的冻结任务调参，不把本轮结果当作生产指标。

面试材料见 INTERVIEW_GUIDE.md；候选项目条目见 CANDIDATE_CV.md。
