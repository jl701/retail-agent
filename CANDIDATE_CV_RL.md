# RetailAgent-RL｜Agent Planner 后训练与可验证奖励

*PyTorch · Transformers · TRL · PEFT LoRA · SFT · GRPO · RLVR · Task DAG · SQLite*

- **数据与任务定义**：在 RetailAgent 模拟售后环境构建 384 条监督规划样本及 192 条强化学习 Prompt，以原始中文、历史对话和可见订单事实生成结构化任务计划；按业务目标图族隔离训练、40 个开发任务和 96 个冻结测试任务，用独立业务规则校验程序标签。
- **SFT 冷启动**：基于 Qwen3-0.6B、BF16 LoRA 与 TRL SFTTrainer 完成 192 步训练，正确屏蔽输入与 padding loss、监督 EOS；保存并重新加载 adapter，验证 392 个可训练张量实际更新。
- **GRPO / RLVR**：设计以任务语义、参数、DAG 和最终业务状态为主体的确定性奖励，并对错误写操作、重复目标和虚构授权施加惩罚；采用 TRL GRPOTrainer 运行 384 个 optimizer steps、768 条组内 rollout（G=4），审计 Advantage、policy ratio clipping 和零方差组；未启用 KL 正则。
- **独立对照与实际结果**：在相同 96 个冻结合成中文任务中，SFT → SFT+GRPO 的严格规划与业务通过率均为 78.1% → 80.2%；等时长继续 SFT 为 90.6%。报告配对区间与全部失败，本次未证实 GRPO 相对 SFT 的稳定增益，也未超过继续 SFT。
- **工程闭环**：将真实训练模型接入原政策、授权、DAG 与事务执行器，提供多订单、依赖分支和政策拦截 Trace；新增 30 项 RL/集成自动测试，原 71 项工程测试保持通过；累计本地训练保守占用 1.59 小时，未新增 API 调用。

适用表述是“Agent Planner 单次规划后训练”。没有使用 QLoRA、完整多轮 Agent RL、PPO 或 DPO 实训；全部标签为程序生成并验证，未称人工金标。若简历篇幅紧张，优先保留数据隔离、真实 GRPO 和实际对照结果，合并工程条目。证据见 `RESUME_EVIDENCE_REPORT_RL.md`，未修改原正式简历。
