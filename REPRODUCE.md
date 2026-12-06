# RetailAgent-RL 复现说明

本扩展是单次 Agent Planner 后训练：自然语言与允许读取的订单事实输入小模型，输出 `PlanSpec`，再交给原 V2.1 DAG 执行器。原工程依赖与 `.venv` 保留；这里的训练环境、数据、模型和结果均独立。结果以 `RESUME_EVIDENCE_REPORT_RL.md` 及原始 JSON 为准。

## 1. 环境与模型

如果从交付压缩包开始，请先按第 7 节用 Git bundle 克隆仓库，再在克隆目录创建以下环境；评测脚本需要记录 Git commit。

实测 Windows、Python 3.11.14、RTX 5050 Laptop 8 GB、CUDA 12.8。使用 BF16 LoRA，不使用量化。模型为 `Qwen/Qwen3-0.6B`，固定 revision `c1899de289a04d12100db370d81485cdf75e47ca`，Apache-2.0。tokenizer、模型文件和 chat template 的 SHA256 见 `results/rl/environment.json`。不需要 DeepSeek API Key 运行本地训练或测试。

在仓库根目录建立单独环境；下载仅通过获准的官方源。以下命令适用于已有 `uv` 的 PowerShell：

```powershell
$env:UV_CACHE_DIR=Join-Path $PWD '.uv-cache'
$env:HF_HUB_DISABLE_TELEMETRY='1'
$env:PYTHONIOENCODING='utf-8'
uv venv .venv-rl --python 3.11
uv pip install --python .venv-rl/Scripts/python.exe torch==2.10.0 --index-url https://download.pytorch.org/whl/cu128
uv pip install --python .venv-rl/Scripts/python.exe -r rl/requirements-lock.txt
```

`rl/requirements-lock.txt` 记录实际解析的全部版本，核心为 Transformers 4.57.6、TRL 0.22.2、PEFT 0.17.1、Accelerate 1.10.1、Datasets 4.5.0。复现时核对该 lock；不同 GPU/CUDA/库版本不保证逐位一致。报告绘图另用 `rl/requirements-report.txt`，不往训练环境安装额外绘图库。

已有 `runtime/rl/base_model` 时直接使用本地文件；新环境可用 Hugging Face 官方 `snapshot_download` 下载上述固定 revision 到此目录。实际初次下载及来源记录由 `python -m rl.bootstrap` 完成，该脚本还会读取原工程费用账本；在交付副本中复现时不要覆盖原有 `environment.json`。公开基础模型没有重复塞进交付压缩包；交付包包含实际训练 adapter、tokenizer、固定 revision 和文件哈希。

## 2. 先验收交付，再决定是否重训

```powershell
.venv-rl/Scripts/python.exe -m pytest rl/tests -q
.venv/Scripts/python.exe -m pytest tests -q
.venv-rl/Scripts/python.exe -m rl.audit_data
```

最后一条核对程序标签与独立业务规则；不调用模型、不上传数据。不要为了重跑而删除原结果。所有训练和评测目录采用 `exist_ok=False`，同名实验会拒绝覆盖。

直接验证 adapter 可加载并接入原执行器：

```powershell
.venv-rl/Scripts/python.exe -m rl.demo --backend sft --message '查一下O710001，O710002保持不动。'
.venv-rl/Scripts/python.exe -m rl.demo --backend sft_grpo --message 'O710001未发货才取消，另外查询O710002。'
```

此演示只产生待确认方案，不会自动确认写入。程序集成入口 `rl.planner.LocalPlanner` / `begin_local` 返回原 `Engine`，调用方展示具体 proposal 后，才能经 `Engine.confirm` 提供明确确认。DeepSeek 原规划器及服务仍使用原 V2.1 入口和原环境，不因切换本地模型而修改安全规则。

## 3. 数据与实验冻结

使用 `rl/data_v3` 的固定文件，不重新随机切分：384 条 SFT、192 条 GRPO 原始 Prompt、40 个开发任务、96 个最终测试任务。SFT/GRPO 共用 64 个训练图族，开发/测试分别为 40/96 个不同图族。`grpo_language.jsonl` 是同 192 个训练场景的表达改写，C 和 D 使用同一份，不是新增独立任务。

`generate_data.py` 保存种子、历史任务排除记录与图等价去重；`prepare_grpo_language.py` 只访问训练数据。冻结目录存在时生成器拒绝覆盖。程序标签不是人工金标，底层语法与动作词汇在各集合之间共享；96 个独立图族不代表 96 种真实客户场景。旧 `data` / `data_v2` 及失败 Pilot 均保留。

正式顺序：基础模型开发集和封存测试推理 → SFT → SFT 开发集 → 训练集采样差异检查 → GRPO 及开发集 → 同输入的继续 SFT 及开发集 → `selection_lock.json` 锁定 adapter → 三个训练模型的相同测试推理 → 汇总。基础模型测试结果在选择锁定前不参与调参。

## 4. 真实训练命令与参数

下列为已执行配置的命令形式。完整真实参数在各 `registration.json`，如需重训请使用新名称，例如后缀 `_repro01`，保留已有数据和结果。训练前须确认没有其他 GPU 作业；不要同时启动多条训练命令。

```powershell
.venv-rl/Scripts/python.exe -m rl.train --mode sft --name sft_repro01 --epochs 2 --accum 4 --lr .0002
.venv-rl/Scripts/python.exe -m rl.grpo_probe --adapter runtime/rl/adapters/sft_repro01 --name diversity_repro01 --temperature 1.0
.venv-rl/Scripts/python.exe -m rl.train --mode grpo --name grpo_repro01 --init runtime/rl/adapters/sft_repro01 --steps 384 --accum 4 --lr .000005 --data-split grpo_language --temperature 1.0
```

最终温度以 `grpo_preflight_decision.json` 为准；上面的 `1.0` 示例须与该记录核对。SFT 为 2 epochs / 192 optimizer steps，LoRA r=16、alpha=32、dropout=0，覆盖注意力与 MLP 七类线性层。只监督 completion 和 EOS，用户输入与 padding 的 labels 为 -100；长度超限报错，不静默截断。

GRPO 的每个 Prompt 实际采样 4 条 completion，组内样本标准差归一化 Advantage，分母加 1e-4；2 次更新复用组内样本，policy ratio clipping epsilon=0.2，`loss_type=grpo`，`scale_rewards=group`。beta=0，没有参考模型 KL 惩罚、Critic 或 vLLM。采样、old-policy 概率、loss、反传和 optimizer 均由安装的 TRL 实现；项目子类仅记录 Advantage。`memory_compat.py` 分块计算日志用 entropy，不替换 RL 目标。

继续 SFT 对照从同一个 B adapter 出发，使用同 192 条追加 Prompt 的程序标签、LR=5e-5、最多 50 epochs，并用 `--time-match-seconds` 设为 GRPO 实测训练秒数。它在下一个 optimizer step 边界停止。比较的是近似墙钟时间，不是严格 FLOPs 或训练 token 相等。

完整有限串行执行器为 `rl/run_remaining.py`。它复用已完成阶段、记录每个子进程 PID，遇到任何失败即停，不无限重试。不要在正式交付目录无意运行该脚本触发新任务。

## 5. 奖励、业务模拟与评测

奖励组成：Schema 0.10、目标 0.20、参数 0.20、DAG 0.15、澄清/路由 0.10、业务状态 0.25；目标不符最多 0.30，错误写操作或重复目标 -0.75，非法输出或越权实际写入 -1。节点重命名、独立顺序、等价成功分支和冗余传递依赖不被当成错误。

每条 rollout 用独立、可重置的 SQLite 状态；为了降低小模型训练的磁盘开销使用独立内存库，业务事务逻辑不变。独立磁盘库等价测试与真实集成 Trace 另有保留。模拟用户仅批准目标、参数及依赖均符合原意的 proposal。执行器拦住错误计划不代表任务成功；严格规划和最终业务状态另行核对。

业务模拟时钟固定为 `AS_OF=2026-12-06`，例如退货 14 天窗口按此日期判断。复现冻结实验时不要改成电脑当天日期，否则初始业务状态和政策判定将发生变化。

所有正式模型相同输入、固定 prompt、chat template、`enable_thinking=False`、greedy、batch=1、max_new_tokens=512，无失败后额外模型修复。模型输入只枚举 `input` 公共字段，不含 gold、图族、奖励或 case ID。测试重复次数为 1，训练随机种子为 1 个，不能将 4 个 rollout 说成四次独立训练。

新复现实验先在开发集验收并固定 checkpoint，再建立新的选择记录后评测测试集；不要因已经看到本交付的测试结果而把继续调参结果称为新的独立测试。结果行保留 raw JSON、所有失败、真实本地 token 数与推理时延。`rl.analyze` 的配对 bootstrap 条件于这 96 个合成任务，不衡量不同训练种子的波动。

## 6. 保存、暂停、资源和证据

最终 adapter 位于 `runtime/rl/adapters/`；每 64 步另存可恢复 checkpoint 至 `runtime/rl/checkpoints/`。最终 adapter 适合加载推理；带 optimizer/scheduler/RNG 的周期 checkpoint 才适合精确续训。保存文件的 SHA256 与 392 个 LoRA 张量前后差异记录在 `training_result.json`，训练后的重新加载由正式独立推理验证。

训练时建立 `runtime/rl/STOP_GPU` 会在下一 optimizer 边界请求保存并停止，且后续模型加载/串行阶段拒绝启动；轮到长生成时需等该批结束。若进程已无响应，再终止已核实属于本项目的 PID。不要结束不明 GPU 进程，不删除 checkpoint。恢复只能在明确授权后移除此标记；已中断结果要保留并另起实验名。

`training_resources.json` 累计所有训练，包括 Pilot、失败与保守的中断预留，6 小时内停止。API 账本沿用 `runtime/usage.db`；本 RL 实验使用本地开源模型，API 新增费用以最终账本核对为准。未知历史请求的费用预留仍保留。

证据索引：

- `results/rl/environment.json`、`model_inspection.json`：模型、环境与模板。
- `results/rl/formal_registration*.json`、`selection_lock.json`：注册、恢复与最终选择。
- `results/rl/*/registration.json`、`metrics.jsonl`、`training_result.json`：真实配置、loss、更新和模型哈希。
- `results/rl/formal_grpo/rollouts.jsonl`、`advantage_audit.jsonl`：候选、分项奖励与实际 Advantage。
- `results/rl/comparison.json`、`all_failures.json`：完整四组对照与失败。
- `results/rl/integration/`：真实本地模型 → DAG → 磁盘 SQLite → 业务验收。
- `results/rl/tests/`：RL 与原工程自动测试。
- `results/rl/figures/`：独立图表文件；`INTERVIEW_GUIDE_RL.md` 解释术语和实现边界。

## 7. 在交付副本中复核已训练权重

先解压源码证据包，从解压目录使用随包 Git bundle 恢复完整仓库和历史：

```powershell
git clone --branch codex/retail-agent-rl .\RetailAgent_all_history.bundle .\RetailAgent_RL_replay
Set-Location .\RetailAgent_RL_replay
```

在克隆目录建立第 1 节的依赖环境，再把三个 adapter 包解压到该仓库根目录，保持包内的 `runtime/rl/adapters/` 路径。仅解压工作文件不会自动恢复 `.git`，不能直接用于需要记录 commit 的正式评测。公开基础模型没有重复打包；在获准联网的终端下载固定 revision，不需要 DeepSeek 凭据：

```powershell
$env:HF_HUB_DISABLE_TELEMETRY='1'
@'
from huggingface_hub import snapshot_download
snapshot_download(
    'Qwen/Qwen3-0.6B',
    revision='c1899de289a04d12100db370d81485cdf75e47ca',
    local_dir='runtime/rl/base_model',
    allow_patterns=['*.json', '*.safetensors', '*.txt', '*.jinja', 'LICENSE', 'README.md'],
)
'@ | .venv-rl/Scripts/python.exe -
```

以下命令只重新推理，使用独立结果名称，不改历史记录。应逐条执行，避免同一 GPU 上并发加载多个模型：

```powershell
.venv-rl/Scripts/python.exe -m rl.evaluate --name reload_base_01 --split test --sealed
.venv-rl/Scripts/python.exe -m rl.evaluate --name reload_sft_01 --split test --adapter runtime/rl/adapters/formal_sft_retry01
.venv-rl/Scripts/python.exe -m rl.evaluate --name reload_grpo_01 --split test --adapter runtime/rl/adapters/formal_grpo
.venv-rl/Scripts/python.exe -m rl.evaluate --name reload_extra_sft_01 --split test --adapter runtime/rl/adapters/continued_sft
```

每个目录保存 `registration.json`、逐条 `predictions.jsonl` 和 `summary.json`。这属于同一冻结任务集的复核，不增加独立任务数量。原主对照仍读取原始四组目录；`rl.analyze` 不会自动用上述复核结果替换它们。

如果重新训练，应先在开发集验证新权重，另存实验登记与 checkpoint 选择记录；旧 `selection_lock.json` 仅证明本次交付的三个哈希，不能作为新训练的预登记。由于本报告已经公开测试题与失败分析，新实验若据此修改模型，这 96 题只能称历史回归集。

原项目账本 `runtime/usage.db` 没有打包，也不需要为本地推理新建。交付副本中的成本记录以 `results/rl/delivery_audit.json` 为准；原环境专用的 `rl.bootstrap`、`rl.finalize_report` 不应被用来凭空重建历史费用。
