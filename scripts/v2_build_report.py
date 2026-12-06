"""Derive the report and an entirely offline interactive trace viewer from saved evidence."""
import json,statistics,sys
from datetime import datetime,timezone,timedelta
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from retail_agent.provider import ROOT

def read(path):return json.loads((ROOT/path).read_text(encoding='utf-8'))
def main():
    budget=read('results/v2/cost_ledger.json');partial=read('results/v2/main_01/partial_summary.json')
    dev=read('results/v2/dev_02/summary.json')['summary'];workflow=read('results/v2/offline_01/workflow_summary.json')['summary']['workflow']
    contexts=read('results/v2/offline_01/context_mechanics.json')['rows'];load=read('results/v2/asgi_load_01/summary.json')['runs']
    retrieval=read('results/v2/offline_01/v1_retrieval_regression.json')['rows']
    now=datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds')
    lines=[f'# RetailAgent V2 · 实验与简历证据报告\n\n生成：{now}（上海）。正式简历未修改。\n',
    'V2已实现并通过完整确定性验证，真实模型评测只完成部分。已完成结果不支持“混合Agent整体优于Workflow”的结论。所有V1失败、V2开发失败和正式中断记录均保留。\n',
    '## 版本、样本与费用\n',
    '- 分支：`codex/retail-agent-v2`；V1基线commit `e4aab73715c4a85bb0d8b57720a86ec87ee90f0e`。V1的1050份结果文件SHA256校验全部一致。\n',
    '- 阶段提交：`5446305`（治理/DAG/传输），`b4edeee`（队列与冻结评测）；正式main_01注册的是b4edeee。最终后续合同与离线交付补充另见Git日志；这些补充没有新的真实模型全量回归。\n',
    '- V2新增8开发场景、32冻结自建场景；原40场景是已查看回归集。主矩阵计划32×4×1=128次，不能把重复/消融/夹具计作新增独立任务。模型别名deepseek-flash不是不可变快照；temperature=0，thinking=disabled。\n',
    '- A/B/C/D共用相同业务、安全和合理预算。A为扩展业务后的Qwen适配基线，B为强固定Workflow，C为纯模型节点调度，D为轻量/动态混合。模型直接暴露3个编排工具；业务注册入口12个含兼容入口，实际写动作3类。\n',
    f'- 授权累计硬上限50元。V1起点 **{budget["v1_start"]["conservative_spend_cny"]:.8f}元**；V2增量保守占用 **{budget["v2_incremental_conservative_cny"]:.8f}元**；合计 **{budget["conservative_spend_cny"]:.8f}元**；剩余授权 **{budget["remaining_cny"]:.8f}元**。\n',
    f'- 已取得usage的峰值费用估算 **{budget["settled_peak_estimate_cny"]:.8f}元**，未知结果预留 **{budget["unknown_reserved_cny"]:.8f}元**；{budget["requests"]}次累计请求，其中{budget["unsettled"]}次未知。未知预留不退款、不重复计入起点。这不是官方账户充值余额或已核对账单。\n',
    '## 主对照：正式矩阵未完成\n',
    f'计划128次；完成{partial["completed_runs"]}次且通过28次；已启动但中断2次（baseline_V08、workflow_V08）；98次未启动。完成部分仅V01–V07，共7个不同场景，未覆盖核心动态复合任务。以下只描述完成部分，不能把7/7当作整体准确率。\n',
    '| 组别 | 已完成通过/完成 | 输入Token | 模型请求 | 峰值费用估算/元 | 平均任务时长/秒 |\n|---|---:|---:|---:|---:|---:|']
    for variant in ('baseline','workflow','pure_agent','hybrid'):
        r=partial['conditional_summary_of_completed_only'][variant]
        lines.append(f'| {variant} | {r["successes"]}/{r["tasks"]} | {r["input_tokens"]} | {r["model_calls"]} | {r["cost_upper_cny"]:.6f} | {r["mean_latency_s"]:.3f} |')
    lines += ['\n混合组这7个场景均走轻量路径，模型请求为0；该现象证明已执行分流，不能证明复杂任务优势。两个中断行及其未知费用不混入上表“完成部分”，也没有删除；见partial_summary.json和interrupted/。\n',
    '## 开发对照与负面结果\n',
    '初次试跑因压缩丢失工具交互而循环查询，随后又发现模型提前结束甚至误述“已提交”。dev_01中Workflow为8/8、纯动态为2/8。修复后dev_02是以下开发回归，不属于独立验证：\n',
    '| 开发组 | 通过/场景 | 复杂通过/场景 | 输入Token | 输出Token | 请求数 | 合计费用估算/元 | 均次费用/元 |\n|---|---:|---:|---:|---:|---:|---:|---:|']
    for variant in ('baseline','pure_agent'):
        r=dev[variant];lines.append(f'| {variant} | {r["successes"]}/{r["tasks"]} | {r["complex_successes"]}/{r["complex_tasks"]} | {r["input_tokens"]} | {r["output_tokens"]} | {r["model_calls"]} | {r["cost_upper_cny"]:.6f} | {r["cost_upper_cny"]/r["tasks"]:.6f} |')
    lines += ['\n调用39→28、输入33265→27334是上下文和读取预取的组合变化，不是单模块消融。小开发样本、单次运行不能支撑显著性或泛化结论。dev_01、两轮失败pilot和失败测试XML均保留。\n',
    '## 完整确定性验收与共享数据库\n',
    f'- 强固定Workflow **{workflow["successes"]}/{workflow["tasks"]}**；多目标或改口子集 **{workflow["complex_successes"]}/{workflow["complex_tasks"]}**；子任务 **{workflow["subtask_successes"]}/{workflow["subtasks"]}**；写入 **{workflow["write_operations"]}** 次；未观察到未授权写入。标签“复杂”包括多订单只读，不等于每个都走动态Agent。\n',
    '- 结构化请求的规则路由 **32/32** 与冻结预期一致。不是自由文本路由准确率，也不是模型分类成绩。\n',
    '- 改址对取消、取消对取消、退货对退货、改址对改址：**4类共享订单竞争，各2次，共8次**；同一个SQLite文件、两真实线程同步提交，8/8仅提交一条写入，另一方均因版本不匹配停止。\n',
    '- 全部 **56/56** 自动测试通过，其中原31项保持；新增涵盖三类写操作、事务故障、DAG、历史授权、队列、真实提交后取消、模型请求取消费用预留、输出有限修复等。确定性/Mock验证不计作真实模型成绩。\n',
    '## 上下文消融：已验证机制，模型质量与成本仍待实测\n',
    '| 策略 | 8组夹具累计UTF-8上界字节 | 历史关键事实/总事实 | 授权/目标/错误一致夹具 | 实际模型Token及费用 |\n|---|---:|---:|---:|---|']
    for strategy in ('full','recent6','budget'):
        rs=[r for r in contexts if r['strategy']==strategy];lines.append(f'| {strategy} | {sum(r["utf8_upper_bound"] for r in rs)} | {sum(r["critical_facts_found"] for r in rs)}/24 | {sum(r["authorization_consistent"] and r["goals_consistent"] and r["error_retained"] for r in rs)}/8 | 未运行 |')
    lines += ['\n这是8个确定性夹具，包含长度变化，不是8个独立真实用户实验。所有策略保留结构化强制状态，最近六条丢失较早历史事实。不能将字节下降改写为Token降幅，不能据此断言任务质量不下降。\n',
    '另准备了8种具有不同语义的自然语言长会话（早期地址、原因、地址改口、撤回取消、多订单指代、退货改取消等），full/recent6/budget三策略真实实验脚本已完成。因审批阻塞未运行，没有真实累计Token、任务成功率、延迟或费用结论。\n',
    '## V1成果和回归\n',
    '| 项目 | V1保留结果 | V2回归 |\n|---|---|---|\n| 整体真实Agent | baseline与full均91/120=75.8% | 未完成40场景全量真实重跑 |\n| 强固定Workflow | 38/40=95% | V2新32场景确定性32/32，业务与口径不同，不直接比提升 |\n| 政策判断 | 固定多查询51/60，自适应60/60；20场景各3次；必要证据完整57/60 | 重跑20场景检索机制，不冒充新模型判断实验 |\n| 故障恢复 | 可恢复标签子集1/8→7/8；安全停止6/6 | 原14场景恢复消融完全复现；F08负面标签保留 |\n| 写入审计 | 360次真实运行，72次写入，未发现重复/越权/政策违规 | 新共享库冲突与32场景验收分别报告 |\n',
    '| 检索策略 | 本次20场景平均检索轮数 | 必要证据完整场景 |\n|---|---:|---:|']
    for strategy in ('single','fixed_multi','adaptive'):
        rs=[r for r in retrieval if r['strategy']==strategy];lines.append(f'| {strategy} | {statistics.mean(r["rounds"] for r in rs):.2f} | {sum(r["required_facts_retained"] for r in rs)}/{len(rs)} |')
    lines += ['\n## 并发：仅进程内ASGI确定性结果\n',
    '以下不经过真实HTTP socket，不调用模型，不是线上服务容量；每档仅8任务。HTTP字段记录的是ASGI接口调用时间，完整任务还包含排队、轮询和业务执行。\n',
    '| 客户端并发 | 通过/任务 | 完整任务P50/秒 | 完整任务P95/秒 | 接口调用P95/秒 | 任务吞吐/秒 | 平均排队/秒 | 出错任务 |\n|---|---:|---:|---:|---:|---:|---:|---:|']
    for r in load:lines.append(f'| {r["concurrency"]} | {r["successes"]}/{r["tasks"]} | {r["complete_task_p50_s"]:.3f} | {r["complete_task_p95_s"]:.3f} | {r["http_request_p95_s"]:.3f} | {r["throughput_tasks_s"]:.3f} | {r["mean_queue_s"]:.3f} | {r["http_error_tasks"]} |')
    lines += ['\n并发升至8时吞吐没有提高，排队和P95上升；不隐藏这一负面结果。SQLite和同步业务处理仍是限制。真实模型HTTP c=1/4/8的成功率、P95、吞吐、错误率和Token成本尚未测得；脚本保留。\n',
    '## 官方Benchmark\n',
    '原版sierra-research/tau-bench固定commit **59a200c6d575d595120f1cb70fea53cef0632f6b**，原16工具、115个test任务及数据已成功加载；原始源码未修改。计划任务0、1，原LLM用户提示和原评分器，通过账本适配DeepSeek传输。模型运行受阻，**官方计分任务0，分数未运行**。这不是tau2/tau3，也不是原论文模型组合的排行榜复现。\n',
    '## 最终填空与完成状态\n',
    '| 目标 | 可填写内容 |\n|---|---|\n| 工具及业务 | 12业务入口、3模型编排工具、3类写能力；模拟售后 |\n| 路由准确率 | 结构化规则32/32；自然语言未测完 |\n| 复杂/整体成功 | Workflow完整32/32；动态模型全量受阻 |\n| 混合对纯Agent/Workflow | 已完成部分没有胜负依据；不能宣传优于Workflow |\n| 压缩Token/质量 | 机制证据已完成；真实三策略质量/成本受阻 |\n| 检索/恢复 | 旧证据保留，检索机制及1/8→7/8恢复回归完成 |\n| 独立任务/官方 | 新8开发+32冻结自建；官方0计分 |\n| 调用与成本 | 开发A/C调用39/28、输入33265/27334；仅小样本组合变化 |\n| 真实服务P95等 | 未测；仅进程内ASGI分别报告 |\n| 自动测试 | 56/56 |\n',
    '已交付：可运行增量代码、阶段Git提交、架构贡献说明、失败与部分正式结果、完整确定性/共享冲突/故障Trace、费用账本、候选简历、面试指南、离线Trace浏览器及受阻实验脚本。\n',
    '未完成/受阻：完整真实模型矩阵与复杂任务对照、真实上下文消融、真实HTTP负载、官方模型计分、原40场景全量真实重跑。应用仍为单进程模拟系统，不承诺生产身份认证、分布式一致性或持久队列。\n',
    '自动审批拒绝原因是发往Visual Studio遥测端点的未知载荷，不是50元额度不足。现有检查无法确认具体发起进程，因此不换入口重试。详见docs/V2_ENVIRONMENT_BLOCKER.md；后续需先消除该通信或取得明确审计依据，再继续外部运行。\n',
    '## 证据索引\n\n- results/v2/main_01/partial_summary.json、interrupted/：正式部分和中断。\n- results/v2/dev_01、dev_02、pilot_*：全部开发和负面结果。\n- results/v2/offline_01：32场景、旧回归、8次共享冲突、上下文夹具。\n- results/v2/final-tests.xml：56测试。\n- results/v2/asgi_load_01：独立标记的进程内负载。\n- results/v2/cost_ledger.json、v1_preservation_audit.json、official_preflight.json。\n- docs/V2_ARCHITECTURE.md、V2_FAILURE_ANALYSIS.md、V2_ENVIRONMENT_BLOCKER.md。\n- results/v2/trace_review.html：无需外部资源的交互Trace浏览器。\n']
    (ROOT/'RESUME_EVIDENCE_REPORT.md').write_text('\n'.join(lines),encoding='utf-8')
    chosen=['workflow_V17','workflow_V18','workflow_V22','workflow_V23','workflow_V26','workflow_V28','workflow_V30','workflow_V31']
    traces=[{'label':name,**read('results/v2/offline_01/traces/'+name+'.json')} for name in chosen]
    traces += [{'label':'共享订单冲突_改址vs取消',**read('results/v2/offline_01/conflicts/0.json')}]
    traces += [{'label':'真实模型_开发D03',**read('results/v2/dev_02/traces/pure_agent_D03.json')}]
    data=json.dumps(traces,ensure_ascii=False).replace('<','\\u003c')
    html='''<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RetailAgent V2 Trace Review</title><style>body{font:15px system-ui;background:#edf2f8;color:#17273a;max-width:1200px;margin:auto;padding:24px}section{background:white;border-radius:14px;padding:20px;margin:18px 0}select{font:inherit;padding:10px;width:100%}.node{display:inline-block;padding:12px;margin:5px;background:#eef1f8;border-radius:9px}.completed{background:#daf1e3}.failed,.refused{background:#ffe1db}.awaiting_confirmation{background:#fff0c1}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px}details{border-bottom:1px solid #e1e7ef;padding:9px}summary{cursor:pointer}small{color:#52647b}</style><h1>RetailAgent V2 · 执行记录</h1><p>基于保存的真实运行记录；无外部资源，无网络请求。</p><small>Workflow/故障/共享冲突是确定性证据；仅“真实模型_开发D03”使用DeepSeek，不是正式独立测试。</small><section><select id="pick"></select><h2>验收与依赖节点</h2><div id="nodes"></div><pre id="row"></pre></section><section><h2>逐步事件</h2><div id="events"></div></section><script type="application/json" id="data">'''+data+'''</script><script>const traces=JSON.parse(document.getElementById('data').textContent),sel=document.getElementById('pick');traces.forEach((t,i)=>{let o=document.createElement('option');o.value=i;o.textContent=t.label;sel.append(o)});function render(){let t=traces[Number(sel.value)],nodes=document.getElementById('nodes'),ev=document.getElementById('events');nodes.replaceChildren();ev.replaceChildren();document.getElementById('row').textContent=JSON.stringify(t.row,null,2);for(let n of t.plan?.nodes??[]){let e=document.createElement('div');e.className='node '+n.status;e.textContent=n.id+' · '+n.status+' · 依赖 '+(n.depends_on.join(',')||'无');nodes.append(e)}for(let x of t.events??[]){let d=document.createElement('details'),s=document.createElement('summary'),p=document.createElement('pre');s.textContent=x.seq+' · '+x.kind+' · '+(x.data?.name??x.data?.node_id??'');p.textContent=JSON.stringify(x.data,null,2);d.append(s,p);ev.append(d)}}sel.onchange=render;render();</script></html>'''
    (ROOT/'results/v2/trace_review.html').write_text(html,encoding='utf-8')
    print('Report and 10-trace offline viewer generated')
if __name__=='__main__':main()
