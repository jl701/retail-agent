# RetailAgent 实现与边界

这是个人开源复现与扩展项目，业务数据和商店政策均为自建模拟数据。项目不代表真实电商生产系统。邮箱匹配只用于模拟身份及归属校验，不是生产身份认证。

```mermaid
flowchart TD
    UI["网页 / FastAPI 会话"] --> Context["四层上下文"]
    Context --> Qwen["Qwen-Agent FnCallAgent"]
    Qwen --> Model["DeepSeek 官方 API"]
    Qwen --> Guard["工具执行层"]
    Guard --> Policy["版本化政策检索"]
    Guard --> DB["SQLite 业务事务"]
    Guard --> Recovery["执行意图与恢复"]
    Recovery --> DB
    DB --> Trace["状态断言与 Trace"]
    Trace --> UI
```

| 层 | 真实实现 | 作用与局限 |
|---|---|---|
| 上游 Agent Loop | `qwen_agent.agents.fncall_agent.FnCallAgent` | 实际运行上游循环、工具对象和模型抽象，不声称原创框架 |
| 官方模型适配 | `retail_agent/agent.py::NativeDeepSeek`、`provider.py::DeepSeek` | OpenAI 风格原生 tool calls；保留 call ID；默认关闭思考模式 |
| 工具治理 | `harness.py::TOOL_SPEC`、`Harness.execute` | 8 类工具，Pydantic 严格参数校验、读写权限、调用上限、重复调用检测 |
| 会话历史 | `tasks.state.history` | 当前组装最近六条消息，不是自动摘要或长期记忆 |
| 任务状态 | `tasks.state.intent/revision/phase` | 独立于模型历史持久化；结构化意图由表单或评测用户输入提供，模型仍动态决定工具 |
| 政策证据 | `policy.py::PolicyIndex` | 中文双字词 BM25；按下单日期选择版本；公开业务条件驱动证据缺口规则，非学习型规划器 |
| 执行状态 | `intents`、`operations`、`writes`、checkpoint | 确认绑定方案哈希及版本；业务更新、操作记录和审计写入在同一事务 |
| 恢复 | `Harness.recover` | 先回查，再在明确 absent 时有限重试；无法确定时转人工，不把超时当作失败 |
| 服务 | `api.py::create_app` | 每会话独立数据库及随机 capability token；同会话互斥。MVP 仅支持单进程服务 |
| 评测 | `evaluation.py`、`scripts/*experiments.py` | 最终状态、必要沟通、政策和授权联合验收；确定性故障测试与真实模型分开 |

## 写操作的持久化边界

`check_action` 生成方案，前端向用户展示订单、目标地址及方案 ID。明确确认后，宿主将授权绑定到该方案和当前任务版本。`submit_change` 先持久化执行意图，再在 `BEGIN IMMEDIATE` 事务中检查授权、订单版本和政策，提交业务更新及唯一操作记录。提交后保存 checkpoint。

如果响应丢失或进程在事务提交后中断，执行意图仍存在。恢复读取操作记录与当前订单状态。已提交则修复 checkpoint；明确未提交才可重试同一个操作 ID。用户改口会使旧授权失效；已经提交的业务操作不会被假定自动撤销。

## 对照范围

- 业务适配基线、检索消融和恢复消融共用同一 Qwen-Agent、模型、工具、政策与必要安全检查。
- 基线仍有事务、归属校验、用户确认和幂等保护，且模型可以自行尝试回查。
- 强 Workflow 采用固定业务决策和全文政策，DeepSeek 只润色已经确定的答复。它是独立参照，不是动态 Agent；全文上下文也不是检索预算匹配的对照。
- 检索公平性主要比较 `fixed_multi` 与 `adaptive`：最多三轮、每轮两篇。全文输入另列参考。
- 已冻结任务此前用于确定性机制诊断，因此不宣称是完全未见的外部留出集。正式模型运行之后保留所有失败，不据此修改任务或重挑结果。

## 尚不包含

没有真实身份认证、真实订单接入、退款资金操作、分布式事务、生产多进程锁、模型训练或多 Agent。官方 τ-bench 任务和原评分器尚未接入；自建任务不得标为官方 benchmark 成绩。
