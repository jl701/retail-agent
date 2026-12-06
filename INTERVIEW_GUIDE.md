# RetailAgent V2 面试指南

只使用仓库中可核查的实现和结果。V1完整指南在docs/v1/INTERVIEW_GUIDE.md；所有数字以RESUME_EVIDENCE_REPORT.md为准。

## 1. 一分钟介绍

这个项目处理售后任务从请求到数据库结果的完整过程。第一阶段重点解决“说成功但没完成”和重复、越权写入。第二阶段增加取消与退货申请，将多订单目标变成持久化DAG，让独立查询并行、依赖操作顺序执行，并在用户确认之后提交。简单请求走固定路径，复合请求由Qwen-Agent调度就绪节点。还加入预算上下文、同会话队列、背压和费用保护。现有56项测试通过，32个新场景的固定流程全部通过；正式模型对照因环境遥测审批中断，没有完整优越性结论。

## 2. Task Planning是不是让模型写一份计划？

不是。Goal包含action、order_id、参数、depends_on和condition。build_plan生成真正用于执行的节点，读取节点和业务节点有依赖。每个节点状态持久化到plans表，ready()计算可执行集合。模型不能跳过依赖或把授权文本当作已完成。

- 代码：schema.py::Goal、planning.py::build_plan、engine.py::ready/execute_node。
- 证据：offline_01/traces/workflow_V18.json，先改址再取消，第二方案绑定更新后的订单版本。
- 边界：在预定义业务能力中构图，固定DAG内走条件分支；不是开放式自治规划。

## 3. 为什么用DAG？

“查询后核验、确认后提交”有依赖；不同订单读取可以同时进行。DAG把可并行和必须串行的关系显式化，出现部分失败时也知道哪些节点受影响。实现会拒绝环和生成节点ID冲突，并将同订单写入自动串行。

- 代码：planning.py::build_plan；tests/test_v2_engine.py、test_v2_contracts.py。
- 证据：V17三个独立目标；V18同订单顺序；V23失败只影响依赖分支。
- 追问：前置被拒绝怎么办？默认阻断；若用户明确“改址被拒后取消”，after_node/after_status允许该分支。

## 4. Task Router到底如何实现？

规则路由分五路：缺信息澄清、要求人工转交、全只读直接查询、单个无条件写任务固定流程、其余复合/条件任务动态Agent。文本规则只处理明确表达，遇到否定或复杂表述交给模型结构化提取。模型规划也不能生成用户授权。

- 代码：planning.py::route/parse_explicit_text；agent.py::prepare_request。
- 证据：冻结任务的结构化路由32/32与人工预设一致；自由文本路由准确率没有完成正式评测。
- 边界：不是训练得到的Router，不能把结构化规则匹配称为自然语言理解100%。

## 5. 纯动态和混合系统差在哪里？

A是扩展业务后的Qwen适配基线，使用最近六条上下文；B是覆盖相同业务的确定性Workflow；C每个有效任务都用模型调度，并预取独立读取；D简单任务走B，复杂任务走C。A/C/D使用相同政策、授权、工具和就绪工作门控。

- 代码：agent.py::run_engine；scripts/v2_evaluate.py。
- 结果：开发8场景A/C均8/8；C模型调用39→28，但同时改变上下文和读取预取，不能只归因于压缩。
- 限制：B完整32/32；四组正式只完成7场景×4，且混合组全走轻量路径。没有证明复杂任务中D胜过B/C。

## 6. 为什么模型不能直接宣布完成？

开发试跑曾在节点仍authorized时提前结束，甚至文字写“已提交”。现在有就绪工作时，宿主要求调用execute_node；无就绪工作才允许最终答复。最终分数仍检查数据库、节点状态、写入数量和输出合同。模型选节点，宿主控制权限与可执行性。

- 代码：agent.py::qwen_loop/valid_final；engine.py::summarize。
- 证据：pilot_8324419f负面Trace；dev_01和dev_02；test_v2_contracts中的真实Qwen循环+Mock传输测试。
- 限制：最终自由文本不具备完备语义证明，业务验收使用结构化宿主状态。

## 7. 用户改口和部分确认怎么处理？

方案ID绑定动作、参数、任务修订号与订单版本。确认前先验证所有选中的ID；修改目标使旧方案失效。只确认一个方案时，其他方案仍待确认。新地址不得沿用旧地址的授权。

- 代码：engine.py::confirm/invalidate；V1 Harness.user_turn/_authorized。
- 证据：V25、V26、V28、V29；test_user_revision_rejects_old_authorization。
- 边界：模拟身份匹配和会话令牌不等于生产登录认证。

## 8. 三类写操作的政策为什么不同？

改址复用原来的状态、次数、地区和类别限制；取消允许待发货生鲜和跨境，但定制或万元订单需人工；退货申请只限标准商品已签收14天内且未重复申请。每次提交在事务内重新检查，不只信任规划时的结果。退货只创建申请，不等于退款。

- 代码：business.py::action_policy/check_business_action/submit_action。
- 证据：V07–V16；V19先取消再改址被拒。
- 追问：工具数量？业务注册入口12个，含兼容入口；模型暴露3个编排工具；实际写能力3类。

## 9. Context Engineering和截取最近消息有何区别？

最近六条可能丢失较早提供的地址、原因和撤回信息。预算上下文先保留结构化目标、授权、节点状态和未解决错误，再放近期消息、带来源轮次的历史摘录和选定业务事实；长返回归档并按所有者补读。最近完整工具交互也必须保留，否则模型会忘记刚查过计划。

- 代码：context.py::ContextBuilder/select_planner_history；agent.py::raw_chat。
- 证据：offline_01/context_mechanics.json；8组夹具全历史24/24、最近六条8/24、预算策略24/24关键事实。
- 限制：这些是确定性检查，不是模型质量成绩；字节代理不是实际Token。

## 10. 如何分配Token预算，压缩是否牺牲质量？

采用可解释的优先级装载和保守UTF-8上界：强制状态不可丢弃，超预算就停止；可选历史/事实装不下时归档。模型请求还限制总体输入与输出，账本按上界预留。实际Token由DeepSeek usage记录，不能把压缩字节比例当Token节约率。

- 代码：context.py、transport.py、provider.py::Ledger。
- 证据：真实开发A/C输入Token为33265/27334，费用0.058875/0.056568元；不是单独上下文消融。
- 未完成：full/recent6/budget的8种自由文本长会话、共24次真实模型实验脚本已就绪，但受阻未运行。不能只报成本下降而隐藏质量。

## 11. Async I/O是不是所有代码都变成async？

不是。模型网络用HTTPX AsyncClient；Qwen原生同步循环在工作线程运行，通过SyncBridge调度回主事件循环。独立只读工具使用有限并行和to_thread；SQLite仍是同步事务。协程并发不等于CPU并行，也不自动解决数据库竞争。

- 代码：transport.py::AsyncDeepSeek/SyncBridge；agent.py::run_engine；engine.py::execute_node。
- 证据：模型并发上限测试、同会话FIFO测试和真实共享库冲突测试。

## 12. 同会话串行、不同会话并发怎么做？

每个会话有FIFO队列，同一时刻只允许一个worker处理该会话；处理完一条后重新入可运行队列，其他会话可由剩余worker运行。默认4 worker，总任务容量32，每会话4，超限返回429。模型还另有默认2并发Semaphore。

- 代码：scheduler.py::submit/worker；api.py::submit。
- 证据：test_fifo_per_session_and_concurrent_sessions、test_backpressure_and_queued_cancel。
- 局限：单进程内存队列，不是Redis/Kafka，也不承诺排队请求跨进程持久恢复。

## 13. 为什么还需要共享订单冲突测试？

不同会话队列可以同时触碰同一个订单，光有会话锁不够。事务内比较方案的order_version与当前值，一方先提交后另一方必须停止；幂等键只解决相同操作重试，不能代替不同操作间的版本锁。

- 代码：business.py::submit_action与原Harness.submit_change。
- 证据：offline_01/conflicts/0.json–7.json，同一个SQLite文件，两线程Barrier同时提交；4类场景各重复2次，均只有一个write且一方版本冲突。
- 不夸大：这证明单进程/SQLite测试条件下有效，不代表分布式全局正确性。

## 14. 超时或取消时，已提交的业务怎么办？

不能对已提交事务“假装取消”。调度器发出协作式取消标记，阻止下一次写入，等待在途事务返回并查询操作结果。即使job为timed_out，result仍能明确显示某个动作已完成。

- 代码：scheduler.py::worker、BusinessHarness.execute、Engine.execute_node。
- 证据：test_timeout_after_real_commit_drains_and_reports_completed_write，真实提交后等待取消，最终一条写入仍正确报告。
- 限制：这是软截止，安全排空可能超过设定时限。

## 15. API重试和业务重试为什么分开？

模型HTTP429、5xx、连接和超时允许有限重试；认证和本地权限错误不重试。每个模型尝试独立预留费用。业务提交结果未知时先get_operation，只有确认未提交、授权仍有效才用同一操作ID重试，不能因模型请求失败再次提交业务。

- 代码：transport.py::classify/complete；Harness.recover。
- 证据：HTTP429/401/本地拒绝/请求取消测试；三类业务写后超时回查测试。

## 16. 没有响应的模型请求怎么计费？

可能已经被供应商处理。没有usage就保留完整预留，不凭猜测退款。并发预留使用共享账本事务，所有阶段累计硬上限50元。此次8.93733元是已知usage的峰值估算加未知预留，剩余授权41.06267元；不是官方账户余额。

- 代码：provider.py::Ledger；transport.py::complete。
- 证据：results/v2/cost_ledger.json；初始8.620426元不重复扣两次；117个未知请求全部保留。

## 17. RAG和故障恢复旧成果是否仍成立？

旧20场景×3次模型政策实验仍是固定多查询51/60、自适应60/60，必要证据完整57/60；平均检索轮数3→2.45。V2重跑的是检索机制，不是再做60次模型政策判断。旧14故障场景恢复消融仍1/8→7/8，安全停止6/6。

- 代码：policy.py、Harness.recover。
- 证据：V1原结果及offline_01/v1_*_regression.json。
- 负面结果：原整体完整Agent和基线均75.8%，强Workflow95%；不删除失败，不宣称所有任务都提升。

## 18. 官方Benchmark和压测完成了吗？

官方原版tau-bench固定commit 59a200c6d575d595120f1cb70fea53cef0632f6b的环境、16原工具、115个test任务已加载，工具和评分器未修改；官方计分任务0。真实HTTP服务负载仍因未知Visual Studio遥测自动审批阻塞。现有c=1/4/8是ASGI进程内确定性试跑，每档8任务，不能用于真实服务P95宣传。

- 证据：official_preflight.json、asgi_load_01/summary.json、docs/V2_ENVIRONMENT_BLOCKER.md。
- 复现入口：scripts/v2_official_tau.py、v2_load.py；需先解决执行环境阻塞，不是新增API预算授权。

## 19. 个人贡献是什么？

业务和政策建模、严格工具治理、DAG与路由、上下文选取和归档、异步调度、费用保护、评测集及验收器、故障和共享冲突测试、API界面与证据整理。Qwen-Agent循环、DeepSeek模型和其他基础库是第三方成果。没有训练模型，没有企业生产落地指标。

## 20. 下一步优先做什么？

先解决已记录的执行环境遥测阻塞，保留中断结果并以新注册批次完成剩余对照、自由文本规划与长上下文消融；然后做小规模真实HTTP与官方任务pilot。根据失败类型再修复，而不是扩大技术栈或追求预设漂亮数字。正式简历始终未修改。

