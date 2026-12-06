# V2.1 环境核查（2026-12-06，上海时间）

V2 原始拒绝摘要保留在 `docs/V2_ENVIRONMENT_BLOCKER.md`，没有覆盖。摘要未包含具体目标域名、PID、父进程或载荷，因此不能把历史通信确定归因于 PowerShell、VS Code 或 Python。

本轮在任何配置修改前，当前执行入口已继承 `POWERSHELL_TELEMETRY_OPTOUT=1`。通过当前 PowerShell 的 `Microsoft.PowerShell.Telemetry.ApplicationInsightsTelemetry.CanSendTelemetry` 只读检查得到 False。没有关闭安全保护，没有更换执行入口，没有申请放行未知遥测。微软支持的机制要求该变量在 PowerShell 启动前设置：https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.core/about/about_telemetry 。本轮不声称是本轮代码修复了宿主配置。

核查边界：CIM 的进程父链查询被环境拒绝；本地审批日志数据库只读打开失败；终端读取连接器失败。当前 VS Code 日志中的 telemetry.log、network-shared.log、extHostTelemetry.log 均为空，不能据此证明历史上未发生通信。Python 启动只有标准 virtualenv/distutils 的 .pth 文件。未读取密钥或请求头。

`results/v21/powershell_telemetry_guard.json` 保存当前 PID、可执行路径和开关状态。`scripts/v21_environment_probe.py` 在相同 PowerShell / exec_command 入口执行一次有费用预留的官方 DeepSeek 请求；HTTP 元数据为 api.deepseek.com /chat/completions，实际 usage 为输入 9、输出 2 Token，账本增加 0.000034 元。请求成功并通过本轮执行审批。

Python 审计仅覆盖该 Python 进程，记录了本地代理 socket 和导入期间 cmd.exe 子进程，未记录命令参数和任何请求载荷；它不是全机器抓包，不能替代历史进程链取证。当前 DeepSeek 请求获准执行与历史发起组件已定位是两个不同结论。历史归因仍列为未解决证据缺口；当前阻塞在本次受控探测中未复现。

后续真实评测继续相同入口，并检查预先存在的遥测退出状态。若重新出现自动审批拒绝则停止受影响通信，不改入口重试。当前无需用户手动操作。

补充导入审计：`results/v21/qwen_import_audit.json` 的只读调用栈将本次 cmd.exe 子进程定位到 helpers.py 导入时调用 Python 标准库 platform.system → uname → win32_ver → _syscmd_ver → subprocess.check_output，即 Windows 版本探测。该结果解释当前 Python 导入产生的子进程，不能用来解释或否认历史 Visual Studio 遥测。没有改用 cmd 作为评测执行入口。
