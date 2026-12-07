# RetailAgent V2.1

基于原V1/V2的增量售后Agent工程，保留历史提交、实验与负面结果。当前结果和适用边界见 [RESUME_EVIDENCE_REPORT.md](RESUME_EVIDENCE_REPORT.md)，候选简历和面试指南为独立文档，未修改正式简历。

## 运行

Python 3.11，按 pyproject.toml 安装项目及 v2、dev 可选依赖（例如 python -m pip install -e ".[v2,dev]"）；requirements-live.lock 保存本地依赖快照。DeepSeek凭据通过DEEPSEEK_API_KEY（或已有INTERVIEW_API_KEY）环境变量提供，禁止写入源码或Trace。继续使用发布包里的 runtime/usage.db，不得为继续调用重置账本。累计授权50元，所有未知请求费用继续预留。

```powershell
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/python.exe -m uvicorn retail_agent.v2.api:create_app --factory --host 127.0.0.1 --port 8766
```

运行模型实验之前核实执行环境官方遥测退出配置与网络权限，见 docs/V21_ENVIRONMENT_DIAGNOSIS.md。不通过换入口或关闭安全保护绕过审批。模拟身份邮箱/会话令牌不是生产认证。

## 评测复现

脚本拒绝覆盖已有批次。新复现必须用全新name，且计入同一累计预算；不能选失败项重跑后冒充独立成绩。

```powershell
.venv/Scripts/python.exe scripts/v21_evaluate.py --split frozen --name REPRO_MAIN
.venv/Scripts/python.exe scripts/v21_language_evaluate.py --mode natural --split frozen --name REPRO_NL
.venv/Scripts/python.exe scripts/v21_language_evaluate.py --mode context --name REPRO_CONTEXT
.venv/Scripts/python.exe scripts/v21_http_evaluate.py --requests 9 --name REPRO_HTTP_PILOT
.venv/Scripts/python.exe scripts/v21_http_evaluate.py --requests 30 --name REPRO_HTTP
```

官方环境固定原版Git提交，在独立 runtime/tau-bench-official 目录；原始工具、模拟用户和评分不改。具体提交及尝试结果见 results/v21/official_tau_02。发布包保留源码配置/证据与本项目Git bundle，第三方官方Git仓库不重复打包。

## 证据导航

- 架构与贡献：docs/V21_ARCHITECTURE.md。
- 固定提交、分组与统计口径：docs/V21_EVALUATION_PROTOCOL.md。
- 所有指标：results/v21/metrics.json；原始rows与traces在各批次目录。
- 交互Trace：results/v21/trace_review.html（本地打开，无外部脚本）。
- 共享库竞争与旧恢复回归：results/v21/offline_02/。
- 自动测试：results/v21/tests/service_optimization.xml；费用：cost_ledger.csv、cost_ledger_snapshot.json。
- 原交付文档：docs/v1/、docs/v2_release/；旧失败保留在results原目录及Git历史。

本轮不新增Multi-Agent、MCP、训练或分布式基础设施。详细已完成、未完成及受阻清单见证据报告。
