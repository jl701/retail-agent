# V2 运行环境阻塞

2026-12-06（上海时间），自动审批在收集正式评测命令输出时拒绝并终止了命令，原文为：

> The command triggers Visual Studio telemetry to an untrusted external endpoint with an unknown payload, and the user explicitly required not bypassing this unresolved telemetry restriction; the associated evaluation can proceed only after eliminating or separately authorizing that communication.

触发命令依次执行自动测试、Git 阶段提交和 `scripts/v2_evaluate.py --split frozen --name main_01`。测试和提交已完成；正式矩阵在 V08 开始后中断。没有换入口重启被拒绝的外部评测，没有删除失败或退回未知请求预留。

只读检查结果：PowerShell 7.6.9；四个常规 profile 均不存在；安装包含 `Microsoft.ApplicationInsights.dll`；`POWERSHELL_TELEMETRY_OPTOUT` 和 `DOTNET_CLI_TELEMETRY_OPTOUT` 未设置。微软官方文档说明 PowerShell 使用 Application Insights，并且退出遥测的环境变量必须在 PowerShell 启动前设置。因此，在已经启动的命令内设置变量不能证明这次遥测已经消除。审批没有给出具体进程、目标域名或载荷，不能把 PowerShell 推测当作已确认归因。

参考：https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.core/about/about_telemetry

后续只开展无外部通信的业务回归、内存 ASGI 测试、共享 SQLite 冲突测试、静态检查和报告。真实 HTTP 负载、剩余正式模型矩阵、长上下文真实模型消融及官方环境的模型运行均保持受阻；可复现脚本保留。需要执行环境提供已确认禁用非必要遥测的启动方式或具体通信审计信息，才可继续相关运行。不需要扩大 DeepSeek 的 50 元授权。
