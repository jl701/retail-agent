# RetailAgent

基于真实 Qwen-Agent `FnCallAgent` 和 DeepSeek 官方 API 的可靠执行型售后 Agent。主要展示：有明确用户确认的地址变更、版本化政策检索、持久化执行意图、幂等写入、提交结果回查及任务恢复。

业务、顾客及政策均为模拟数据。这是刘珈林个人开源复现与扩展项目，不是企业生产系统。实际指标、失败案例和候选简历条目以 `RESUME_EVIDENCE_REPORT.md` 为准。正式简历未修改。

本轮已完成真实模型试跑 10/10、360 次冻结任务运行及 31 项自动测试。完整 Agent 与基线均为 91/120；模块政策判断自适应 60/60、固定多查询 51/60（20 个场景各三次）。HTTP 并发压测被执行环境的遥测审批拦截，未报告服务延迟成绩。具体限制见 `docs/KNOWN_LIMITATIONS.md`。

## 本机快速演示

当前项目已安装环境时，双击 `Start-Demo.cmd`，或在项目目录运行：

```powershell
.\.venv\Scripts\python.exe -m uvicorn retail_agent.api:app --host 127.0.0.1 --port 8765 --workers 1
```

浏览器访问 `http://127.0.0.1:8765`。选择 DeepSeek Agent，新建会话，使用示例邮箱 `lin@example.test`、订单 `O100` 和目标地址发送请求。检查方案后点击“确认当前方案”；可看到工具调用、授权、最终地址及唯一业务写入。离线 Workflow 是独立的机制演示，不会调用模型。

模拟身份仅用邮箱匹配。页面提供的邮箱不是身份验证服务，演示不使用真实客户资料。

## 安装与密钥

使用 Python 3.11+、Git 和 PowerShell。为避免 Windows 临时目录路径过长，安装脚本先在项目内拉取固定上游提交，再安装：

```powershell
.\scripts\setup.ps1 -Python 'C:\Path\To\python.exe'
```

依赖版本见 `requirements-live.lock`。Qwen-Agent 固定为 `31a4d36d123688581a9e9744427272b33ce940e0`（0.0.34）。脚本不需要系统管理员权限，不改变全局 Git 配置。

本机已有 `INTERVIEW_API_KEY` 时无需重新输入。也支持进程环境变量 `DEEPSEEK_API_KEY`。不要把密钥放进源码、Trace 或提交；`.env.example` 仅说明变量，项目传输层直接读取进程环境。

API 账本在 `runtime/usage.db`。所有真实请求共享 50 元累计上限，请求发出前按输入上界与最大输出预留费用；未知结果保留预留额。不要删除账本来“重置”预算。费用使用官方高峰价作保守估算，不等于官方账单扣费。

## 验证与复现

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe scripts/live_experiments.py --phase pilot --variant full --limit 10 --workers 2 --run-label my-pilot
.\.venv\Scripts\python.exe scripts/live_experiments.py --phase final --variant full --limit 40 --workers 4 --run-label my-full
.\.venv\Scripts\python.exe scripts/live_experiments.py --phase final --variant baseline --limit 40 --workers 4 --run-label my-baseline
.\.venv\Scripts\python.exe scripts/policy_experiments.py --output results/policy/my-paired --workers 4
.\.venv\Scripts\python.exe scripts/load_test.py --base-url http://127.0.0.1:8765 --concurrency 1 --samples 30 --output results/load/my-c1.json
```

上述 live、policy、load 命令会消耗 DeepSeek 余额；单元测试不消耗 API。每次复现使用新的 run label，不覆盖旧结果。`--resume` 仅跳过已完成记录；已中断的任务保留为失败，不选择性重跑来美化成绩。API probe 为 `python -m retail_agent.provider`，会发送一次最小付费请求。

原先确定性故障测试结果已冻结在 `results/deterministic_faults.json`，生成器默认拒绝覆盖。它使用 14 个场景，其中一个真实退出子进程，模型调用为零；它不是 Agent 端到端成功率。

交付 ZIP 包含代码、所有已完成的原始结果、模拟评测数据库和累计费用账本，不包含密钥与虚拟环境。`RELEASE_MANIFEST.json` 提供 Git 提交与逐文件 SHA-256。现有结果可用 `scripts/audit_results.py` 只读复核，再用 `scripts/build_report.py` 重建报告；这两个命令不会调用模型。请保留 `runtime/usage.db` 的累计预算。

## 项目结构

| 路径 | 内容 |
|---|---|
| `retail_agent/agent.py` | 上游循环集成、原生 tool-call 消息适配、强 Workflow |
| `retail_agent/harness.py` | 8 类工具、授权、事务、幂等与恢复 |
| `retail_agent/store.py` | SQLite 状态及 JSONL 事件 |
| `retail_agent/policy.py` | 版本过滤、BM25、证据缺口和执行规则 |
| `retail_agent/provider.py` | 官方 API 与并发安全预算账本 |
| `retail_agent/evaluation.py` | 业务状态、沟通、政策及授权验收 |
| `retail_agent/api.py`、`web/` | 单进程 FastAPI 和最小网页 |
| `data/` | 自建政策、10 个开发任务、40 个冻结任务及 SHA-256 |
| `results/` | 原始模型记录、Trace、测试和评测摘要 |
| `docs/ARCHITECTURE.md` | 架构、上游能力、个人贡献及适用边界 |
| `INTERVIEW_GUIDE.md` | 与真实代码及证据对应的 20 个面试问题 |
| `CANDIDATE_CV.md` | 经证据核对的候选项目条目与指标边界 |
| `docs/KNOWN_LIMITATIONS.md` | 已知失败、评分局限和未完成压测原因 |

## 服务接口

创建 `POST /sessions` 返回会话 ID 与随机 capability token；之后的调用使用 `Authorization: Bearer <session_token>`。可调用 `/sessions/{id}/turn`、`/recover`、状态 GET 与 `/trace`。令牌只保存在调用方内存，服务持久化 SHA-256；跨会话令牌不可读取其他会话。

仅使用一个 Uvicorn worker。会话锁是进程内锁，服务尚不支持生产多进程并发、真实认证、跨系统支付或订单写入。`/health` 的模型验证时间是最近一次成功 probe，不是持续可用性保证。

## 数据及结果解释

40 个冻结任务包含 6 个查询、20 个政策场景、14 个故障场景；子集及重复压测不额外计作独立任务。冻结集此前已用于确定性机制诊断，不宣称是未见的外部留出集。每组正式模型结果均保留失败任务及实际覆盖范围。

没有运行官方 τ-bench 原始任务和评分器，不报告官方得分。该框架只作为任务与评测设计参考；自建中文任务不能宣传为官方 benchmark。

公开依赖、固定提交和许可证调研记录见 `docs/upstream-lock.json`；安装确认记录和实际版本见 `results/environment.json`。项目复用上游能力与个人新增机制的划分见架构文档。
