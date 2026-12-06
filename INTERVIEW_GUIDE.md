# RetailAgent V2.1 面试指南

以实际代码和原始证据为准。下文 paths 未写前缀的结果均位于 results/v21/，Python短文件名位于 retail_agent/v2/；V1/V2旧指南保留在 docs/v1/、docs/v2_release/。

## 1. 如何一分钟介绍项目？

面向模拟售后业务，把查询、改址、取消和退货申请组成可执行DAG；读任务有限并行，写入经逐项确认、版本校验和事务提交。简单请求走轻量流程，复杂请求由Qwen-Agent选择就绪节点。本轮完整回归四组均32/32，混合调用73次、动态113次；Workflow也全部通过，所以结论是资源权衡，不是混合质量更强。

代码与证据：`retail_agent/v2/agent.py::run_engine；results/v21/main_01_accounting_corrected/summary.json`。

## 2. 自然语言规划是不是把金标计划给模型？

不是。正式输入只有用户消息、邮箱和历史。prepare_request先处理明确语法，复杂否定/指代/依赖走PlanSpec提取，随后验证目标唯一、分支完整和DAG无环。gold只在执行后评分。本轮12题混合路由12/12、参数12/12、依赖条件12/12。样本由开发者预先冻结但未盲化，不声称通用准确率。

代码与证据：`scripts/v21_language_evaluate.py::run_one/grade；data/v21/natural_frozen.json`。

## 3. 为什么不全用Workflow？

当前有限业务域的强Workflow确实更便宜，结构化目标下不需要模型调用，而且32/32通过。动态循环提供节点选择和统一语言交互接口，但本轮未证明质量增益。四组自然语言都用相同规划器，不能通过给Workflow更差输入来制造优势。若业务长期固定，优先固定流程是合理选择。

代码与证据：`docs/V21_EVALUATION_PROTOCOL.md；results/v21/metrics.json`。

## 4. DAG有哪些实际作用？

Goal有动作、订单、参数、depends_on和condition。build_plan生成读取节点和业务节点；ready()只放行依赖终态节点；同订单写入顺序化。依赖失败只阻止相关分支，明确after_status=refused的备选方案仍能继续。计划、确认和状态写入SQLite plans表，不是Prompt里的一段计划文本。

代码与证据：`planning.py::build_plan；engine.py::ready/execute_node；main_01/traces/hybrid_V18.json、hybrid_V22.json`。

## 5. 自然语言条件全对吗？

没有把所有维度都写成满分。A组N03多生成policy_allowed=true，严格条件合同为11/12；当前初始状态下最终业务结果仍正确。原始目标、实际计划与两个维度的分数均保留，不修改金标使其变成满分。

代码与证据：`natural_main_01/rows/natural_main_01_N03_baseline_budget.json`。

## 6. 改口如何使旧授权失效？

方案绑定任务revision、订单version、动作及参数摘要。用户换目标时invalidate清除旧授权；confirm先核验整批方案再逐项授予。部分确认仅执行选中节点，旧地址授权不能沿用到新地址。

代码与证据：`engine.py::confirm/invalidate；business.py::check_business_action；main_01/traces/hybrid_V29.json`。

## 7. 如何避免模型提前宣布完成？

存在ready节点时强制execute_node工具选择，但不信任供应商一定遵守。每次模型请求前比较节点状态签名，连续三次无进展停止；最终状态由宿主计算。没有ready可能是等待确认、拒绝、失败或未知，不能直接标成功。客户看到的关键业务文本来自已核验结果模板，原模型答复和修复事件保留。

代码与证据：`agent.py::ProgressGuard/valid_final/verified_answer；engine.py::summarize/customer_message；tests/test_v21_regressions.py`。

## 8. 为什么还保存模型原答复？

原模型可能格式错误或与真实状态不一致。保存raw_answer及output_validation可以区分模型原文、一次有限修复后的严格模板匹配，以及最终客户实际收到的可靠模板文本。不能把模板保护后的沟通正确率宣传为模型自由表达的语义准确率。

代码与证据：`agent.py::run_engine；results/v21/failure_index.json`。

## 9. Context Engineering怎样保留协议？

预算上下文优先保留目标、授权、节点状态和未解决错误；历史用带来源轮次的提取摘要，冗长事实归档并校验归属。最新工具批次保留assistant tool_calls和每个对应tool_call_id。过大结果只裁剪content，保留ID和归档引用；结果未配齐则安全停止，不把工具调用伪装成普通文本。

代码与证据：`context.py::latest_tool_batch/ContextBuilder；tests/test_v21_regressions.py`。

## 10. 真实Token是否节省，质量怎样？

只改变上下文策略，读取预取与C组执行相同。8个长会话中full输入58213、budget输入37380 Token，任务7/8与8/8；recent6为1/8。Token来自API usage，不是UTF-8字节。L08 full选错订单被政策拦截；recent6多因缺少早期事实澄清或提错目标。小样本单次不能证明普遍提升。

代码与证据：`context_main_01/summary.json；context_main_01/traces/context_main_01_L08_pure_agent_full.json`。

## 11. Async I/O是不是把所有函数加async？

模型网络使用HTTPX异步客户端；同步Qwen原生循环在工作线程，SyncBridge把请求交回主事件循环。只读工具有限并行；SQLite是同步事务，部分状态写入仍会阻塞事件循环。必须量测，不能把async关键字当性能结论。

代码与证据：`transport.py::AsyncDeepSeek/SyncBridge；engine.py::execute_node；profiling.py`。

## 12. 队列、并发与取消怎样工作？

每会话FIFO及busy标记保证串行；不同会话由4个worker执行，供应商Semaphore默认2槽。容量32、每会话4，满时429。取消先设置Event，拒绝新写入；已经提交的事务不回滚伪装失败，完成后回查并返回真实结果。超时是协作式安全退出，不保证硬期限瞬间杀死线程。

代码与证据：`scheduler.py；tests/test_v2_scheduler.py；api.py::runner`。

## 13. 真实压测得到了什么？

真实uvicorn TCP HTTP，每档30个完整任务，包含1/3直接查询、1/3条件动态、1/3两轮确认写操作。8并发通过30/30，完整任务P95 10.266s、吞吐1.325任务/s。不能把包含无模型轻量请求的混合负载说成纯模型吞吐，也不是生产SLA。

代码与证据：`scripts/v21_http_evaluate.py；http_optimized_01/summary.json`。

## 14. 如何定位并发瓶颈？

分别记录HTTP提交/轮询、完整任务、会话队列、供应商请求及槽等待、工具、上下文、SQL和事件循环lag。BEGIN IMMEDIATE时长包含锁获取及语句执行，无法纯分离锁等待；嵌套耗时不能相加。客户端8并发不等于8个供应商并发。当前没有证据需要Redis或多进程；原ASGI确定性负载与当前模型负载不同，不能直接推因果。

代码与证据：`http_optimized_01/c1.json、c4.json、c8.json；profiling.py::TimedConnection`。

## 15. 共享数据库如何防止双写？

不是给两个会话分开数据库。4类竞争场景各两轮，两个真实线程在同一SQLite文件用Barrier同时提交；BEGIN IMMEDIATE内重查订单version和授权，只有一个成功，另一个ORDER_VERSION_CONFLICT。幂等键另外保证同一个operation不会重复写。

代码与证据：`offline_02/shared_conflicts.json；offline_02/conflicts/0.json；tests/test_v2_engine.py`。

## 16. 模型重试和业务重试为何分开？

模型请求429/5xx/网络错误有限指数退避，每次独立费用预留；本地拒绝与认证错误不重试。业务结果未知先查operation和持久化intent，确认未提交且可恢复才重试原幂等操作。取消请求也保留未知模型费用。

代码与证据：`transport.py::classify/complete；provider.py::Ledger；harness.py::recover`。

## 17. 原有检索与恢复结果还有效吗？

V1政策20场景×3次固定多查51/60、自适应60/60，证据充分57/60；检索轮数3→2.45。本轮重跑检索机制而非重新跑政策模型准确率。14个旧故障夹具仍是恢复1/8→7/8、安全停止6/6；V1整体Agent75.8%、Workflow95%的负面对比也保留。

代码与证据：`offline_02/v1_fault_regression.json；offline_02/v1_retrieval_regression.json；docs/v1/`。

## 18. 官方τ-bench跑了多少？

固定原版提交59a200c6，test 0和1各尝试一次，原工具、用户模拟和评分未改。当前已结束并计分2/2、成功2；未结束不能虚构官方0分或换成自建题。DeepSeek同时作为Agent和用户模拟，与论文模型对不同；也不是本地DAG成绩。

代码与证据：`scripts/v21_official_tau.py；official_tau_02/registration.json、summary.json`。

## 19. 环境阻塞彻底定位了吗？

没有。当前启动环境已存在官方PowerShell退出遥测变量，CanSendTelemetry=False，同一入口请求通过；历史摘要缺少PID/目的域名，进程和审批数据库取证受限。只报告当前恢复可运行，不把推测当历史根因；没有改入口或绕过安全审批。

代码与证据：`docs/V21_ENVIRONMENT_DIAGNOSIS.md；environment_probe_01.json`。

## 20. 预算与简历边界是什么？

累计授权50元，保守占用11.951408，剩余38.048592；未知请求仍预留。不是官方账户余额。32题是已暴露回归，12题自然语言预先冻结但作者未盲化，8题上下文仅一次。最终结果更适合说明工程执行可靠性与开销权衡，不证明开放场景最优。

代码与证据：`results/v21/cost_ledger_snapshot.json；RESUME_EVIDENCE_REPORT.md`。

## 个人贡献的准确边界

本项目在既有V1代码上增量完成任务Schema与DAG、混合路由、预算上下文、异步会话队列、服务及评测管线；集成Qwen-Agent和DeepSeek，未声称自研模型或框架。代码与文档由AI编程辅助完成，面试应以自己能够复现、解释和排查的具体模块为贡献依据。既有组件、官方环境和本轮修改分别列出，不把第三方实现写为个人原创。

官方 official_tau_01 因24,000输入上限中止，official_tau_02才用96,000上限及同步费用预留完整重跑；仍是同两题。HTTP原批与鉴权I/O线程化后的批次分开报告，最终71项测试全部通过。不能把不同提交的结果拼成一个实验。

主批次初始账本统计曾因跨版本同名run_id混入25个旧请求，最终按Trace的唯一request_id与注册账本区间交叉核对为385个新请求。最终调用数A/B/C/D为199/0/113/73，原文件和纠错派生文件并存。这是费用归因修正，不是重新跑模型或改任务评分。
