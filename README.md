# RetailAgent V2

在可靠执行型售后Agent上增量加入任务DAG、混合路由、预算上下文和异步调度。模拟订单支持查询、改址、取消订单和退货申请；每项写入需要明确确认。

**当前状态：56项测试通过；32个新场景的强固定Workflow全部通过。真实模型正式对照被环境审批中断，不能宣称V2整体优于Workflow。**

- [证据与实验报告](RESUME_EVIDENCE_REPORT.md)
- [候选简历五条](CANDIDATE_CV.md) · [面试指南](INTERVIEW_GUIDE.md)
- [架构与个人贡献](docs/V2_ARCHITECTURE.md)
- [失败分析](docs/V2_FAILURE_ANALYSIS.md) · [环境阻塞](docs/V2_ENVIRONMENT_BLOCKER.md)
- [可回放Trace](results/v2/trace_review.html)
- V1完整文档保存在docs/v1/，1050份原结果文件哈希校验无改动。

## 运行

环境为Python3.11.14、Qwen-Agent0.0.34固定提交31a4d36d123688581a9e9744427272b33ce940e0。项目已有.venv；新安装时使用项目pyproject.toml及v2可选依赖（SOCKS支持）。

在项目目录运行：

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m uvicorn retail_agent.v2.api:create_app --factory --host 127.0.0.1 --port 8766 --no-access-log
```

也可运行StartDemoV2.cmd。演示网址为http://127.0.0.1:8766。当前自动执行环境存在未解决的遥测审批阻塞，尚未完成该真实HTTP服务的负载验证；不要绕过该限制。服务仅绑定本机。

默认模拟用户lin@example.test；O100待发货、O200已发货、O300已签收、O400待发货生鲜。示例：

“查询O200；O100改址到上海市静安模拟路88号；O300退货，原因：尺寸不合适”

API使用POST /sessions创建会话；POST /sessions/{sid}/jobs提交request或confirm_ids；GET任务地址轮询。X-Session-Token必须匹配会话。返回202是已入队，不表示业务完成。取消接口阻止新写入，并等待在途结果回查；已提交动作仍显示完成。

模型密钥从DEEPSEEK_API_KEY或INTERVIEW_API_KEY读取，不写入文件。所有调用使用同一runtime/usage.db累计50元硬上限，不要重建账本绕过预算。当前保守占用8.93732952元，授权剩余41.06267048元，含117个未知结果预留。

## 评测与复现

| 入口 | 用途 | 本轮状态 |
|---|---|---|
| scripts/v2_evaluate.py | 32场景A/B/C/D配对矩阵 | main_01完成28次、2次中断、98次未启动 |
| scripts/v2_offline_evidence.py | 完整Workflow、旧机制回归、共享库冲突、上下文检查 | 已完成，零新增模型请求 |
| scripts/v2_context_evaluate.py | 8种自然语言长会话×3上下文策略 | 已备好，外部模型运行受阻 |
| scripts/v2_load.py --mode asgi | 进程内确定性并发1/4/8 | 每档8任务通过 |
| scripts/v2_load.py --mode http | 真实本机HTTP与模型负载 | 未运行，受阻 |
| scripts/v2_official_tau.py | 固定原版tau-bench任务0、1 pilot | 原环境加载成功，模型计分未运行 |

脚本拒绝覆盖已有结果。新运行使用新的--name，先做pilot。恢复中断矩阵不能把原中断行替换为成功行。工作流和模型组支持相同业务与安全约束；模型调度A/C/D共用就绪节点门控。

官方上游需要在runtime/tau-bench-official检出原始commit 59a200c6d575d595120f1cb70fea53cef0632f6b。该独立仓库不是V2代码，不修改其任务、工具或评分器；适配器只替换LLM传输，并通过同一费用账本。原版tau-bench不是tau2/tau3，也不是最新排行榜复现。

## 结构和限制

核心增量位于retail_agent/v2/。12个业务注册入口含旧兼容入口；模型直接使用3个编排工具；真实写能力为3类。政策由宿主校验，模型在DAG就绪节点中调度。

队列为单进程内存队列，业务计划和执行意图持久化到SQLite；不保证排队请求跨进程自动恢复。身份、商品、订单和转人工均是模拟。退货只申请、不退款。上下文字节上界不能替代供应商Token用量。正式简历未修改。

