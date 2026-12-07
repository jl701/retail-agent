# RetailAgent V2.1 + Agent Planner 后训练

本次发布包含原售后 Agent 工程与真实 Qwen3-0.6B BF16 LoRA 后训练实验。

- 原 V1/V2/V2.1 和 RL 的提交、原始实验与失败结果保留在各分支及 `results/`。
- RL 冻结交付提交：`a25d6f2cf1baf6698dfd1cf8fec48a06e24635cd`。
- 96 个按目标图族隔离的自建合成任务：SFT 严格规划及业务通过率均为 75/96；SFT+GRPO 为 77/96；近似等时长继续 SFT 为 87/96。单训练种子，GRPO 相对 SFT 的配对区间跨零，未证实稳定增益。
- 101 项自动测试通过，三条真实本地规划模型集成 Trace 保留。

三个 adapter 包分别对应 SFT、SFT+GRPO 和继续 SFT，包含实际学习到的参数。将需要的包按原目录解压至仓库根目录，基础模型从 `Qwen/Qwen3-0.6B` 的固定 revision `c1899de289a04d12100db370d81485cdf75e47ca` 获取。模型遵循 Apache-2.0，包内保留许可证。

`RetailAgent_RL_source_evidence.zip` 是冻结 RL 交付时的源码、证据与完整 Git bundle；新的 GitHub 首页和发布脚本是其后的展示更新。`RELEASE_MANIFEST.json` 提供归档 SHA256 与本地保留 checkpoint 清单，`ARCHIVE_VALIDATION.json` 记录归档校验结果。

本项目仅训练一次生成结构化计划的 Planner，不是完整多轮 Agent RL；没有使用 QLoRA、PPO/DPO 实训或 GRPO KL 正则。详见根目录证据报告、复现说明与面试指南。
