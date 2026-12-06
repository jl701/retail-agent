# RetailAgent 面试指南

所有回答均限于本仓库真实实现。实测数字以 `RESUME_EVIDENCE_REPORT.md` 为准；不要把确定性测试、真实模型、官方 benchmark 或生产应用混用。每个问题下面给出实现、可核查证据、局限及追问。

## 1. 这个项目具体解决什么问题？

客服说“地址改好了”不代表数据库真的改了。项目将“理解请求—查询订单—核实政策—提出方案—用户确认—执行—回查”连起来，尤其处理提交成功但回复丢失的情况。

- 实现：`agent.py::run_agent`、`Harness.submit_change/get_operation`。
- 证据：正式完整组 P01 的 JSONL；检查 `proposal`、`user_confirmed`、`business_commit`、`checkpoint` 的顺序。
- 局限：模拟订单，核心写操作仅改地址；没有接真实商家。
- 追问：为什么不能只看模型回复？答：模型可能误报，验收同时检查数据库和结构化沟通。

## 2. Agent、RAG、Workflow 在这里分别是什么？

Agent 由模型逐步选择工具；RAG 提供判断所需政策；Workflow 把执行顺序写成固定分支。检索是 Agent 的工具之一，三者不互斥。

- 实现：`run_agent` 使用 Qwen Loop；`PolicyIndex` 检索；`run_workflow` 是固定参照。
- 证据：真实 Trace 的 `model_output.tool_calls` 与 Workflow 的固定代码路径。
- 局限：Workflow 的模型只润色答复，不能宣传为动态 Agent。
- 追问：Workflow 更好怎么办？答：保留结果；稳定单一业务可能更适合 Workflow，Agent 的灵活性不是必然性能优势。

## 3. 哪些是 Qwen-Agent 的能力，哪些是你的新增工作？

循环、模型抽象和工具对象来自上游。项目新增模拟业务、统一执行约束、授权版本、证据缺口规则、持久化恢复、预算及验收。

- 实现：`FnCallAgent`、`BaseChatModel`、`BaseTool` 为上游；`harness.py`、`store.py`、`policy.py` 为项目代码。
- 证据：`docs/ARCHITECTURE.md` 和固定上游提交记录。
- 局限：不能把 Function Calling 或基础 Agent Loop 称为原创算法。
- 追问：为什么选择该底座？答：复用稳定接口，把精力放在可验收的业务执行与故障机制。

## 4. Agent Loop 与 ReAct 如何体现？

每轮模型读取消息和工具定义，返回工具调用；执行后把结果送回模型，直到答复或达到限制。这体现行动与观察交替，但项目不读取或保存模型内部思维链。

- 实现：上游 `FnCallAgent._run`；项目 `NativeDeepSeek.raw_chat`。
- 证据：依次出现的 `model_output` 与 `tool` 事件。
- 局限：工具调用结构不等于内部推理过程；没有可验证的 CoT 展示。
- 追问：怎么防死循环？答：每轮模型、任务模型、工具、Token 和时间上限，加重复无进展检测。

## 5. Function Calling 最容易接错什么？

模型返回函数名和 JSON 参数，系统执行后必须带同一个 tool-call ID 回传。ID 丢失或顺序不对，会让模型无法对应调用与结果。

- 实现：`agent.py::to_native`；`Message.extra.function_id`。
- 证据：`tests/test_qwen_integration.py` 用真实上游 Loop 验证 ID 配对；真实模型 Trace 另存。
- 局限：默认关闭思考模式；保留 reasoning 字段的传输路径不等于已验证所有思考模式。
- 追问：测试模型是否伪造成绩？答：脚本传输层只用于集成测试，正式数据来自官方 API。

## 6. 为什么还需要 Schema 校验？

工具声明只是告诉模型如何调用，不能保证输入正确。实际执行前再次验证类型、必填字段、额外字段和长度，避免错误参数进入业务层。

- 实现：`TOOL_SPEC`、`Args`、`Harness.execute`，Pydantic strict 和 extra=forbid。
- 证据：`test_eight_tools_and_strict_schema`；错误进入 `ARGUMENT_ERROR` Trace。
- 局限：Schema 只能约束结构，政策允许与用户授权仍要单独判断。
- 追问：模型传 confirmed=true 能绕过吗？答：不在 Schema 中直接拒绝，授权由宿主建立。

## 7. 工具治理和 Prompt 有何区别？

Prompt 告诉模型应该怎么做；执行层决定它实际上能做什么。模型即使要求跨账户改订单，代码也必须拒绝。

- 实现：`owned_order`、工具白名单、`allow_write`、`_authorized`、事务内政策复核。
- 证据：归属、只读、伪造确认与过期授权测试。
- 局限：演示的邮箱匹配不是生产登录；真实接入还需要可信身份令牌。
- 追问：工具输出有恶意指令？答：系统明确按数据处理，而且写权限和授权检查不靠模型自觉。

## 8. 四层上下文具体存了什么？

会话层存用户与助手消息；任务层存目标、订单和版本；证据层存政策片段；执行层存方案、授权与 checkpoint。它们分开存放，再按当前状态组装。

- 实现：`Harness.context`、`Store.new_task/state/save`。
- 证据：Trace 里的 `run_config` 和数据库 tasks.state。
- 局限：历史只取最近六条，没有自动摘要、向量长期记忆或跨会话用户画像。
- 追问：截掉历史会不会丢目标？答：关键目标和授权独立持久化，但自由文本细节仍可能遗漏。

## 9. State、Memory、Checkpoint 有什么不同？

State 是当前业务任务的结构化状态；Memory 通常指帮助对话的信息保留；Checkpoint 是某个可信执行进展点。项目不能靠聊天记录猜一个操作是否提交。

- 实现：tasks 表、四层上下文、`Harness.checkpoint`。
- 证据：进程重建后重新打开同一个 SQLite 文件的恢复测试。
- 局限：这里 checkpoint 主要围绕一次写操作，不是任意工作流节点的通用快照。
- 追问：重启后所有信息都可信吗？答：先查业务事实，再修复 checkpoint，不能只相信旧的对话文字。

## 10. 为什么授权要有版本和哈希？

用户同意地址 A，不代表同意地址 B。授权要同时绑定订单、动作参数、方案 ID、版本及方案哈希；修改目标后旧授权失效。

- 实现：`Harness.user_turn`、`check_action`、`_authorized`。
- 证据：F09/F12 Trace、`test_authorization_revision`。
- 局限：本版普通新消息会保守失效旧方案，体验上可能多一次确认。
- 追问：已经提交后用户改口呢？答：新意图不自动撤销历史提交，需要新的业务操作及授权。

## 11. 自适应检索的“自适应”在哪里？

先按任务查询政策，再根据订单条件检查还缺哪类证据，例如次数限制、跨境、生鲜或高金额。缺什么就改写对应 Query，最多三轮。

- 实现：`PolicyIndex.needed/missing/retrieve`。
- 证据：`retrieval` 事件记录 Query、命中文档、新增文档和缺口；policy 配对实验保留每次回答。
- 局限：缺口识别与 Query Rewrite 是显式规则，BM25 是成熟方法，不是训练出来的策略。
- 追问：如何证明不是多搜几次带来的？答：和同样最多三轮、每轮两篇的固定多 Query 比较。

## 12. 如何选择政策版本与停止检索？

按订单下单日期过滤生效区间；所需证据齐全、没有新证据或达到三轮预算时停止。版本选择规则来自模拟业务定义。

- 实现：`PolicyIndex.applicable`、`retrieve`；`Harness.search_policy` 限制整个任务的轮数。
- 证据：P06/P17 的新旧版差异、检索 JSON 的 `search_calls`。
- 局限：证据“类目齐全”不等于语义上一定充分；生产系统需更复杂的冲突和条款推理。
- 追问：为什么不是无限补查？答：成本和延迟有限，证据不够应明确停止，而不是猜允许。

## 13. 检索覆盖率和政策准确率为何分开？

找到了正确文档，模型仍可能读错；没找全时也可能碰巧答对。覆盖率检查必需证据，政策准确率检查模型在看见证据后给出的判断。

- 实现：`scripts/offline_experiments.py` 与 `scripts/policy_experiments.py`。
- 证据：`results/retrieval_coverage.json` 和真实模型 policy summary。
- 局限：20 个自建场景规模小；全文政策是参考组，不能当作相同上下文成本的实验。
- 追问：自适应没有超过固定策略怎么办？答：保留负面或持平结果，不把覆盖提升改写成准确率提升。

## 14. 幂等和数据库事务分别解决什么？

幂等避免同一个业务请求被重复执行；事务保证订单更新、操作记录和审计记录一起成功或一起失败。两者缺一不可。

- 实现：稳定 operation_id、operations.idempotency_key 唯一约束、writes.operation_id 唯一约束、`BEGIN IMMEDIATE`。
- 证据：`test_success_and_atomic_duplicate` 的并发提交；F03 的重复调用记录。
- 局限：这是同一 SQLite 数据库内的原子性，不是跨支付、仓储系统的分布式 exactly-once。
- 追问：如何扩展到外部服务？答：需要对方支持幂等键、可靠回查或事务消息，并设计补偿机制。

## 15. 为什么超时后不能直接重试？

超时只表示没有收到可靠回复，业务可能已提交。直接换一个请求 ID 重试会重复执行，所以先查原操作 ID 的事实。

- 实现：`Harness.recover` 先 `get_operation`；只有 absent 才重试原 ID。
- 证据：F02 的 `RESULT_UNKNOWN` 后只有一次 `business_commit`；随后生成 checkpoint。
- 局限：如果回查也持续失败，只能报告未能确认并转人工，不能宣称成功或失败。
- 追问：重复查会不会重复写？答：查询不执行新业务写入，只修复确认后的执行 checkpoint。

## 16. 进程突然结束后如何恢复？

写之前先保存执行意图；进程重启后重新打开数据库，扫描未解决的意图，再查业务事实。进程内变量不是恢复依据。

- 实现：intents 表、`run_agent` 启动恢复、`Harness.recover`、服务 `/recover`。
- 证据：确定性 F04 实际子进程 `os._exit(73)`；正式模型 F04 使用逻辑中断，两者明确区分。
- 局限：恢复尝试有上限；不会在未知状态下无限发请求。
- 追问：提交后 checkpoint 丢失怎么办？答：operations 和订单在同一事务中已提交，回查可重新建立 checkpoint。

## 17. 为什么评测不能只数“成功”回复？

一次成功应同时满足最终业务状态正确、必要沟通完成、政策允许、授权有效和没有重复写入。错误地说成功也是失败。

- 实现：`evaluation.py::record_reply/score`。
- 证据：`test_state_alone_does_not_pass`；正式评测记录 state_correct 与 communication_correct。
- 局限：结构化沟通检查没有完整理解自然语言 message；不能宣称生产客服语义准确率。
- 追问：为什么不用 LLM Judge？答：可确定验证的订单事实直接查数据库，减少额外成本和主观误判。

## 18. 基线和消融怎样保持公平？

固定模型、业务工具、基础安全和数据，仅切换检索与自动恢复。基线仍保留事务和幂等，且模型可以自行回查，不故意删除安全能力。

- 实现：`api.py::VARIANTS`、冻结 manifest、实验注册与各组 coverage。
- 证据：主基线与完整组覆盖同 40 个任务；消融按明确子集或同任务集合比较。
- 局限：40 个自建场景，主对照各重复三次，消融和 Workflow 各一次；有先前确定性诊断暴露及部分连接异常，不能声称外部泛化或统计显著领先。
- 追问：重复运行算新样本吗？答：不算；压测的重复任务也不增加独立评测任务数量。

## 19. Trace 如何帮助定位失败？

按事件顺序查：模型选了什么工具、参数是否合法、取到了什么政策、授权是否有效、业务是否提交、回查是否成功、答复是否准确。无需模型内部思维链。

- 实现：`Store.event/export_trace`、`scripts/replay.py`。
- 证据：五类代表 Trace 对应成功、拒绝、用户改口、提交后超时、进程中断。
- 局限：本地 JSONL 不是防篡改审计系统；没有生产日志加密、保留策略或监控平台。
- 追问：怎么防密钥进日志？答：不记录 Authorization、供应商错误正文或环境变量，只记项目所需模拟输入和可观测输出。

## 20. FastAPI 并发、P95 和费用如何解释？

每会话使用独立数据库与 capability token，同会话互斥；不同会话可并发。P95 是完整模拟业务任务延迟，包括两轮交互和核验，不含人类思考时间。

- 实现：`api.py::access/turn`、`scripts/load_test.py`、`provider.py::Ledger.reserve/settle`。
- 证据：预算账本使用事务预留；并发 1 与 4 的正式 HTTP 压测因遥测审批阻塞未运行，见 `results/load/blocked.json`，目前没有服务 P95、吞吐或 HTTP 错误率可引用。
- 局限：单进程、小样本、本机测试；网络与供应商延迟会波动，成功样本分位数必须同时报告失败率。
- 追问：请求超时要不要退预算？答：未知结果继续保留预留额；保证不会因未结算请求低估总花费。
