# RetailAgent-RL：单次规划后训练

原 V2.1 位于 `retail_agent/`，保持独立运行。此扩展只训练“自然语言 → PlanSpec”，业务执行仍由原 DAG、政策、确认和 SQLite 事务负责。

`common.messages` 明确枚举允许输入；标准计划、任务编号、奖励和验收结果不进入模型输入。`generate_data` 先按匿名业务目标图分组，再划分训练、开发和测试；订单号、地址、节点重命名与等价依赖不构成新组。当前正式数据为 `data_v3/`，前两版仅作为准备及兼容性试跑历史保留。

`verifier` 计算 Schema、目标、参数、依赖、澄清和最终状态奖励。每个 Rollout 拥有独立 SQLite；模拟用户只确认与预设真实意图一致的提案。原磁盘数据库与训练用内存数据库有执行结果一致性测试。内存环境不用于证明服务并发能力。

`train` 调用 TRL 0.22.2 的 SFTTrainer / GRPOTrainer。BF16 基础模型冻结，训练 rank-16 LoRA；没有进行 4-bit 量化，不称为 QLoRA。GRPO 每个 Prompt 实际采样 4 个 Completion，组内标准差归一化、两次优化、epsilon=0.2、beta=0。`memory_compat` 仅对诊断熵按 Token 分块，损失和策略优化仍由 TRL 实现。

`evaluate` 使用相同提示、贪心解码、解析器和执行器。最终集在 checkpoint 选择锁定前封存，初始模型预测在正式 SFT 前完成。`training_resources.json` 包含 Pilot、失败和正式训练的保守时间，累计上限为 6 小时。

完整结果、失败、重载和资源统计见根目录 `RESUME_EVIDENCE_REPORT_RL.md`。复现命令见 `REPRODUCE.md`。
