# RetailAgent V2 工作记录

起点：`e4aab73715c4a85bb0d8b57720a86ec87ee90f0e`；工作分支：`codex/retail-agent-v2`。

V1 文档在 `docs/v1/`，代码和历史结果在原提交保留。V2 不修改正式简历。

累计预算起点 8.62042616 元，其中已结算高峰价估算 2.40829816 元，116 次未知结果预留 6.212128 元。继续使用同一个 `runtime/usage.db`，总限额仍为 50 元；预留不清零。

## P0

已读取 87 次失败诊断和代表 Trace：47 次有传输异常，10 次意图/沟通契约问题，30 次故障或确认路径问题。分类是事后诊断，不是删题依据。V1 查询携带无关新地址、退货咨询被当作改址、暂不确认却要求 missing_fields，以及驱动在不可确认状态仍提交确认等问题分别处理。

新增异步官方传输，最多 2 个供应商并发、最多 3 次模型请求尝试，按错误类型控制重试并指数退避。401/403、参数错误和本地访问拒绝不重试；每次实际尝试单独预留预算。业务写重试仍由原执行层负责。

V2 通过结构化动作区分查询与三类写操作；输出验证可最多修复一次。计划和授权状态由宿主持久化，不依赖模型自行记忆。旧 40 题仅作已暴露回归集；新任务将单独划分开发与冻结评测，正式运行前注册代码及数据哈希。


## Delivery checkpoint

56 automated tests passed; duplicate-confirmation regression additionally passed. Full deterministic Workflow 32/32; shared SQLite conflicts 8/8 (4 scenarios x2); V1 recovery 1/8 vs7/8 and safe stops6/6 reproduced. Live main_01 stopped by automatic approval after 28 complete runs, 2 interrupted, 98 unstarted. Unknown reserve retained; total CNY8.93732952, remaining CNY41.06267048. Official original environment loaded with16 tools/115 tasks; zero official scored tasks. No further rejected external evaluations retried. Final documentation separates real, deterministic, partial and blocked evidence.
