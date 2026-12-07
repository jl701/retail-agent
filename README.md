# RetailAgent

**可靠售后 Agent 工程系统，以及面向任务规划的 SFT + GRPO 后训练实验。**

在模拟零售业务中，将自然语言请求转换为可执行任务，结合政策检索、显式 DAG、用户确认、事务和幂等机制完成订单查询、改址、取消及退货申请。后训练扩展使用 Qwen3-0.6B 学习生成结构化计划，实际业务操作仍由原有执行器负责。

*Python · Qwen-Agent · DeepSeek API · FastAPI · SQLite · Task DAG · Context Engineering · Async I/O · PyTorch · Transformers · TRL · PEFT LoRA · SFT · GRPO · RLVR*

## 从哪里开始

| 内容 | 入口 |
|---|---|
| Agent 架构与模块 | [V2.1 架构](docs/V21_ARCHITECTURE.md) |
| Agent 真实模型对照、上下文消融与 HTTP 负载 | [V2.1 证据报告](RESUME_EVIDENCE_REPORT.md) |
| SFT / GRPO 训练、独立评测与失败分析 | [RL 证据报告](RESUME_EVIDENCE_REPORT_RL.md) |
| 固定训练环境、权重加载与复现命令 | [REPRODUCE.md](REPRODUCE.md) |
| 问题驱动的技术讲解 | [Agent 面试指南](INTERVIEW_GUIDE.md) · [后训练面试指南](INTERVIEW_GUIDE_RL.md) |

## 工程实现

- **任务编排**：将目标表示为结构化计划及 DAG，处理条件分支、前置依赖、多订单状态、部分失败与最终验收，支持直接查询、固定 Workflow 和动态 Agent 等路径。
- **执行保障**：统一工具治理、政策证据、显式确认、授权版本、持久化执行意图、幂等键、SQLite 事务和 Checkpoint，保留完整 Trace。
- **上下文与调度**：预算感知上下文构建、历史压缩与工具调用批次保护；会话内串行、跨会话并发、并发上限、背压和协作式取消。
- **模型后训练**：真实 TRL SFTTrainer / GRPOTrainer，BF16 LoRA；以任务语义、参数、DAG 与最终业务状态构造可验证奖励，测试重复目标、错误写入、虚构授权等奖励投机行为。

```mermaid
flowchart TD
    U[用户请求与历史] --> P[可切换任务规划器]
    P --> D[Schema 与 DAG 校验]
    D --> E[政策与事务执行器]
    C[用户明确确认] --> E
    E --> S[业务状态与 Trace]
```

## 后训练实测结果

基础模型为固定 revision 的 **Qwen3-0.6B**；384 条 SFT 样本、192 条 GRPO Prompt、40 个开发任务、96 个冻结测试任务。训练和测试按匿名业务目标图族隔离，同一场景的改写、订单号或地址替换不跨集合。标签由程序生成并验证，不称人工金标。

| 模型 | 严格规划通过 | 最终业务任务通过 |
|---|---:|---:|
| 初始模型 | 0/96（0.0%） | 2/96（2.1%） |
| SFT | 75/96（78.1%） | 75/96（78.1%） |
| SFT + GRPO | 77/96（80.2%） | 77/96（80.2%） |
| 近似等时长继续 SFT | 87/96（90.6%） | 87/96（90.6%） |

GRPO 完成 384 个 optimizer steps、768 条真实 rollout（每组 4 条），保存并重新加载了更新后的 adapter。相对 SFT 多通过 2 题，但配对 bootstrap 95% 区间跨零，**未证实稳定增益，且低于继续 SFT 对照**。176/192 组奖励方差为零，只有 32 个步骤记录到非零梯度；完整负面结果和参数更新证据均保留。

这是单次 **Agent Planner 后训练**，不是完整多轮 Agent RL；只使用一个训练随机种子，任务是自建合成中文组合场景，不能外推生产客户成功率。模型没有训练 PPO / DPO，没有使用 QLoRA 或启用 GRPO KL 正则。

![训练曲线与冻结测试](results/rl/figures/training_and_test.png)

## 运行与复现

Agent 服务和训练使用独立环境。原工程运行入口：

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -e ".[v2,dev]"
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/python.exe -m uvicorn retail_agent.v2.api:create_app --factory --host 127.0.0.1 --port 8766
```

使用 DeepSeek 的真实模型路径需要通过环境变量配置 `DEEPSEEK_API_KEY` 或 `INTERVIEW_API_KEY`；本地 RL 模型不需要该 API Key。原 V2.1 运行和评测说明原样保存在 [归档 README](docs/v21_release_README.md)。训练依赖、固定模型 revision、下载范围和重载命令见 [复现说明](REPRODUCE.md)。

最终 adapter 不放入 Git 提交，三个模型压缩包通过仓库 [Releases](https://github.com/jl701/retail-agent/releases) 提供；按包内目录解压到仓库根目录。公开基础模型从固定官方 revision 下载，模型遵循其 Apache-2.0 许可。

已完成 **101 项自动测试**（原工程 71 项、RL 30 项）和三条真实本地模型集成案例，分别覆盖多订单写入、条件依赖、政策拒绝后的分支。执行层的确认与政策拦截继续独立生效，零未确认写入不等于模型本身没有不安全提案。

## 版本与证据

| 分支 | 内容 |
|---|---|
| `main` | 当前展示入口与完整源码 |
| `codex/retail-agent` | V1 代码和原始实验 |
| `codex/retail-agent-v2` | V2 增量开发与中断、失败记录 |
| `codex/retail-agent-v2-eval` | V2.1 正式真实模型验证 |
| `codex/retail-agent-rl` | SFT / GRPO 冻结实验，交付提交 `a25d6f2` |

`results/` 保存原始评测、失败、费用预留和统计；`results/rl/` 保存数据审计、训练日志、逐条模型预测、配对区间及集成 Trace。V1/V2/V2.1 和 RL 采用不同任务集与实验协议，结果分别报告。发布首页的更新不改变已冻结实验的代码锚点或评分口径。
