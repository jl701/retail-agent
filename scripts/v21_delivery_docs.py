"""Generate interview notes, architecture and a local observable trace viewer."""
import json,sys,html
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from retail_agent.provider import ROOT

def main():
    base=ROOT/'results/v21';m=json.loads((base/'metrics.json').read_text(encoding='utf-8'))
    def frac(s,key):return f'{s[key]}/{s["tasks"]}'
    d=m['main']['hybrid'];c=m['main']['pure_agent'];nl=m['natural']['hybrid'];ctx=m['context'];h=m['http'][-1];tau=m['tau']
    entries=[
      ('如何一分钟介绍项目？',f'面向模拟售后业务，把查询、改址、取消和退货申请组成可执行DAG；读任务有限并行，写入经逐项确认、版本校验和事务提交。简单请求走轻量流程，复杂请求由Qwen-Agent选择就绪节点。本轮完整回归四组均32/32，混合调用{d["model_calls"]}次、动态{c["model_calls"]}次；Workflow也全部通过，所以结论是资源权衡，不是混合质量更强。','retail_agent/v2/agent.py::run_engine；results/v21/main_01/summary.json'),
      ('自然语言规划是不是把金标计划给模型？',f'不是。正式输入只有用户消息、邮箱和历史。prepare_request先处理明确语法，复杂否定/指代/依赖走PlanSpec提取，随后验证目标唯一、分支完整和DAG无环。gold只在执行后评分。本轮12题混合路由{nl["routing_correct"]}/12、参数{nl["parameters_correct"]}/12、依赖条件{nl["dag_condition_correct"]}/12。样本由开发者预先冻结但未盲化，不声称通用准确率。','scripts/v21_language_evaluate.py::run_one/grade；data/v21/natural_frozen.json'),
      ('为什么不全用Workflow？', '当前有限业务域的强Workflow确实更便宜，结构化目标下不需要模型调用，而且32/32通过。动态循环提供节点选择和统一语言交互接口，但本轮未证明质量增益。四组自然语言都用相同规划器，不能通过给Workflow更差输入来制造优势。若业务长期固定，优先固定流程是合理选择。','docs/V21_EVALUATION_PROTOCOL.md；results/v21/metrics.json'),
      ('DAG有哪些实际作用？', 'Goal有动作、订单、参数、depends_on和condition。build_plan生成读取节点和业务节点；ready()只放行依赖终态节点；同订单写入顺序化。依赖失败只阻止相关分支，明确after_status=refused的备选方案仍能继续。计划、确认和状态写入SQLite plans表，不是Prompt里的一段计划文本。','planning.py::build_plan；engine.py::ready/execute_node；main_01/traces/hybrid_V18.json、hybrid_V22.json'),
      ('自然语言条件全对吗？','没有把所有维度都写成满分。A组N03多生成policy_allowed=true，严格条件合同为11/12；当前初始状态下最终业务结果仍正确。原始目标、实际计划与两个维度的分数均保留，不修改金标使其变成满分。','natural_main_01/rows/natural_main_01_N03_baseline_budget.json'),
      ('改口如何使旧授权失效？','方案绑定任务revision、订单version、动作及参数摘要。用户换目标时invalidate清除旧授权；confirm先核验整批方案再逐项授予。部分确认仅执行选中节点，旧地址授权不能沿用到新地址。','engine.py::confirm/invalidate；business.py::check_business_action；main_01/traces/hybrid_V29.json'),
      ('如何避免模型提前宣布完成？','存在ready节点时强制execute_node工具选择，但不信任供应商一定遵守。每次模型请求前比较节点状态签名，连续三次无进展停止；最终状态由宿主计算。没有ready可能是等待确认、拒绝、失败或未知，不能直接标成功。客户看到的关键业务文本来自已核验结果模板，原模型答复和修复事件保留。','agent.py::ProgressGuard/valid_final/verified_answer；engine.py::summarize/customer_message；tests/test_v21_regressions.py'),
      ('为什么还保存模型原答复？','原模型可能格式错误或与真实状态不一致。保存raw_answer及output_validation可以区分模型原文、一次有限修复后的严格模板匹配，以及最终客户实际收到的可靠模板文本。不能把模板保护后的沟通正确率宣传为模型自由表达的语义准确率。','agent.py::run_engine；results/v21/failure_index.json'),
      ('Context Engineering怎样保留协议？','预算上下文优先保留目标、授权、节点状态和未解决错误；历史用带来源轮次的提取摘要，冗长事实归档并校验归属。最新工具批次保留assistant tool_calls和每个对应tool_call_id。过大结果只裁剪content，保留ID和归档引用；结果未配齐则安全停止，不把工具调用伪装成普通文本。','context.py::latest_tool_batch/ContextBuilder；tests/test_v21_regressions.py'),
      ('真实Token是否节省，质量怎样？',f'只改变上下文策略，读取预取与C组执行相同。8个长会话中full输入{ctx["full"]["input_tokens"]}、budget输入{ctx["budget"]["input_tokens"]} Token，任务{ctx["full"]["task_success"]}/8与{ctx["budget"]["task_success"]}/8；recent6为{ctx["recent6"]["task_success"]}/8。Token来自API usage，不是UTF-8字节。L08 full选错订单被政策拦截；recent6多因缺少早期事实澄清或提错目标。小样本单次不能证明普遍提升。','context_main_01/summary.json；context_main_01/traces/context_main_01_L08_pure_agent_full.json'),
      ('Async I/O是不是把所有函数加async？','模型网络使用HTTPX异步客户端；同步Qwen原生循环在工作线程，SyncBridge把请求交回主事件循环。只读工具有限并行；SQLite是同步事务，部分状态写入仍会阻塞事件循环。必须量测，不能把async关键字当性能结论。','transport.py::AsyncDeepSeek/SyncBridge；engine.py::execute_node；profiling.py'),
      ('队列、并发与取消怎样工作？','每会话FIFO及busy标记保证串行；不同会话由4个worker执行，供应商Semaphore默认2槽。容量32、每会话4，满时429。取消先设置Event，拒绝新写入；已经提交的事务不回滚伪装失败，完成后回查并返回真实结果。超时是协作式安全退出，不保证硬期限瞬间杀死线程。','scheduler.py；tests/test_v2_scheduler.py；api.py::runner'),
      ('真实压测得到了什么？',f'真实uvicorn TCP HTTP，每档30个完整任务，包含1/3直接查询、1/3条件动态、1/3两轮确认写操作。8并发通过{h["successes"]}/30，完整任务P95 {h["task_p95_s"]:.3f}s、吞吐{h["throughput_tasks_s"]:.3f}任务/s。不能把包含无模型轻量请求的混合负载说成纯模型吞吐，也不是生产SLA。','scripts/v21_http_evaluate.py；http_main_01/summary.json'),
      ('如何定位并发瓶颈？','分别记录HTTP提交/轮询、完整任务、会话队列、供应商请求及槽等待、工具、上下文、SQL和事件循环lag。BEGIN IMMEDIATE时长包含锁获取及语句执行，无法纯分离锁等待；嵌套耗时不能相加。客户端8并发不等于8个供应商并发。当前没有证据需要Redis或多进程；原ASGI确定性负载与当前模型负载不同，不能直接推因果。','http_main_01/c1.json、c4.json、c8.json；profiling.py::TimedConnection'),
      ('共享数据库如何防止双写？','不是给两个会话分开数据库。4类竞争场景各两轮，两个真实线程在同一SQLite文件用Barrier同时提交；BEGIN IMMEDIATE内重查订单version和授权，只有一个成功，另一个ORDER_VERSION_CONFLICT。幂等键另外保证同一个operation不会重复写。','offline_02/shared_conflicts.json；offline_02/conflicts/0.json；tests/test_v2_engine.py'),
      ('模型重试和业务重试为何分开？','模型请求429/5xx/网络错误有限指数退避，每次独立费用预留；本地拒绝与认证错误不重试。业务结果未知先查operation和持久化intent，确认未提交且可恢复才重试原幂等操作。取消请求也保留未知模型费用。','transport.py::classify/complete；provider.py::Ledger；harness.py::recover'),
      ('原有检索与恢复结果还有效吗？','V1政策20场景×3次固定多查51/60、自适应60/60，证据充分57/60；检索轮数3→2.45。本轮重跑检索机制而非重新跑政策模型准确率。14个旧故障夹具仍是恢复1/8→7/8、安全停止6/6；V1整体Agent75.8%、Workflow95%的负面对比也保留。','offline_02/v1_fault_regression.json；offline_02/v1_retrieval_regression.json；docs/v1/'),
      ('官方τ-bench跑了多少？',f'固定原版提交59a200c6，test 0和1各尝试一次，原工具、用户模拟和评分未改。当前已结束并计分{tau["completed_and_scored"]}/2、成功{tau["successes"]}；未结束不能虚构官方0分或换成自建题。DeepSeek同时作为Agent和用户模拟，与论文模型对不同；也不是本地DAG成绩。','scripts/v21_official_tau.py；official_tau_01/registration.json、summary.json'),
      ('环境阻塞彻底定位了吗？','没有。当前启动环境已存在官方PowerShell退出遥测变量，CanSendTelemetry=False，同一入口请求通过；历史摘要缺少PID/目的域名，进程和审批数据库取证受限。只报告当前恢复可运行，不把推测当历史根因；没有改入口或绕过安全审批。','docs/V21_ENVIRONMENT_DIAGNOSIS.md；environment_probe_01.json'),
      ('预算与简历边界是什么？',f'累计授权50元，保守占用{m["ledger"]["conservative_spend_cny"]:.6f}，剩余{m["ledger"]["remaining_cny"]:.6f}；未知请求仍预留。不是官方账户余额。32题是已暴露回归，12题自然语言预先冻结但作者未盲化，8题上下文仅一次。最终结果更适合说明工程执行可靠性与开销权衡，不证明开放场景最优。','results/v21/cost_ledger_snapshot.json；RESUME_EVIDENCE_REPORT.md'),
    ]
    guide='# RetailAgent V2.1 面试指南\n\n以实际代码和原始证据为准。下文 paths 未写前缀的结果均位于 results/v21/，Python短文件名位于 retail_agent/v2/；V1/V2旧指南保留在 docs/v1/、docs/v2_release/。\n\n'
    for i,(q,a,p) in enumerate(entries,1):guide+=f'## {i}. {q}\n\n{a}\n\n代码与证据：`{p}`。\n\n'
    guide+='## 个人贡献的准确边界\n\n本项目在既有V1代码上增量完成任务Schema与DAG、混合路由、预算上下文、异步会话队列、服务及评测管线；集成Qwen-Agent和DeepSeek，未声称自研模型或框架。代码与文档由AI编程辅助完成，面试应以自己能够复现、解释和排查的具体模块为贡献依据。既有组件、官方环境和本轮修改分别列出，不把第三方实现写为个人原创。\n'
    guide=guide.replace('http_main_01','http_optimized_01').replace('official_tau_01','official_tau_02').replace('results/v21/main_01/summary.json','results/v21/main_01_accounting_corrected/summary.json')
    guide+='\n官方 official_tau_01 因24,000输入上限中止，official_tau_02才用96,000上限及同步费用预留完整重跑；仍是同两题。HTTP原批与鉴权I/O线程化后的批次分开报告，最终71项测试全部通过。不能把不同提交的结果拼成一个实验。\n'
    guide+='\n主批次初始账本统计曾因跨版本同名run_id混入25个旧请求，最终按Trace的唯一request_id与注册账本区间交叉核对为385个新请求。最终调用数A/B/C/D为199/0/113/73，原文件和纠错派生文件并存。这是费用归因修正，不是重新跑模型或改任务评分。\n'
    (ROOT/'INTERVIEW_GUIDE.md').write_text(guide,encoding='utf-8')
    architecture='''# V2.1 架构与增量贡献

用户消息先经过明确语法或模型PlanSpec提取，再经过程序校验和五路规则路由。B执行完整固定DAG，C所有有效任务进入Qwen循环，D仅复杂任务进入循环。所有写入都由相同业务宿主验证授权、版本、政策、幂等和事务。最终客户文本由核验后的节点结果生成。

```mermaid
flowchart TD
  U["用户文本与历史"] --> P["规则 / PlanSpec 提取"]
  P --> V["Schema 与 DAG 校验"]
  V --> R["Task Router"]
  R --> L["查询 / 固定流程"]
  R --> A["Qwen 动态循环"]
  R --> C["澄清 / 人工"]
  L --> H["授权与事务宿主"]
  A --> H
  H --> S["SQLite 状态 / Trace"]
  S --> O["核验结果与客户答复"]
```

本轮修复：完整工具批次保护、提取结果校验、缺失字段传递、无进展终止、拒绝/未知状态、可信业务文本与模型原文分离。Async I/O继续使用单进程服务、同会话串行与跨会话有限并发；不增加新技术栈。SQL细粒度计时用于实测，不宣称完成生产数据库优化。

个人贡献范围是将既有可靠执行模块集成为上述可验证系统，并设计数据隔离、版本冻结、公平四组对照及费用审计；Qwen原生循环、DeepSeek服务和τ-bench原始环境是复用部分。代码实现为AI辅助开发，需要以可复现证据和本人理解作为面试陈述依据。
'''
    (ROOT/'docs/V21_ARCHITECTURE.md').write_text(architecture,encoding='utf-8')
    chosen=[('三类写操作','main_01/traces/hybrid_V17.json'),('同订单依赖','main_01/traces/hybrid_V18.json'),('拒绝后分支','main_01/traces/hybrid_V22.json'),('用户改口','main_01/traces/hybrid_V29.json'),('提交后恢复','main_01/traces/hybrid_V30.json'),('共享库竞争','offline_02/conflicts/0.json'),('全历史错订单','context_main_01/traces/context_main_01_L08_pure_agent_full.json'),('预算上下文同题','context_main_01/traces/context_main_01_L08_pure_agent_budget.json'),('条件合同差异','natural_main_01/traces/natural_main_01_N03_baseline_budget.json')]
    data=[{'title':title,'path':'results/v21/'+path,**json.loads((base/path).read_text(encoding='utf-8'))} for title,path in chosen]
    encoded=json.dumps(data,ensure_ascii=False).replace('<','\\u003c').replace('>','\\u003e')
    viewer='''<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RetailAgent V2.1 Trace</title><style>body{margin:0;background:#f4f6fa;color:#172038;font:15px/1.65 system-ui}header{background:#142846;color:white;padding:28px 5vw}main{max-width:1180px;margin:24px auto;padding:0 18px}select,input{padding:9px;max-width:100%;margin:5px;border:1px solid #bcc8d9;border-radius:6px}pre{white-space:pre-wrap;word-break:break-word;background:#f0f4fa;padding:12px;border-radius:6px;font-size:12px}article,section{background:white;padding:18px;margin:12px 0;border-radius:10px;box-shadow:0 2px 9px #1720380b}summary{cursor:pointer;font-weight:600}.muted{color:#56647a}h1{margin:0}a{color:#3268ab}</style><header><h1>RetailAgent V2.1 · 可观察执行记录</h1><p>成功、条件分支、改口、未知恢复与失败并列保存。以下为真实记录，不展示内部思维链。</p></header><main><section><label>场景 <select id="case"></select></label><label>事件 <select id="kind"><option value="">全部</option></select></label><label>筛选 <input id="filter" placeholder="节点、订单、错误"></label><p id="source" class="muted"></p></section><section><h2>任务结果与实际计划</h2><pre id="summary"></pre></section><div id="events"></div></main><script>const traces=DATA;const sel=document.getElementById('case'),kind=document.getElementById('kind'),filter=document.getElementById('filter');traces.forEach((x,i)=>{const o=document.createElement('option');o.value=i;o.textContent=x.title;sel.append(o)});function render(reset){const t=traces[+sel.value];if(reset){kind.replaceChildren();['',...new Set((t.events||[]).map(e=>e.kind))].forEach(k=>{const o=document.createElement('option');o.value=k;o.textContent=k||'全部';kind.append(o)})}document.getElementById('source').textContent=t.path;document.getElementById('summary').textContent=JSON.stringify({row:t.row,plan:t.plan,writes:t.writes},null,2);const root=document.getElementById('events');root.replaceChildren();(t.events||[]).filter(e=>(!kind.value||e.kind===kind.value)&&JSON.stringify(e).toLowerCase().includes(filter.value.toLowerCase())).forEach(e=>{const a=document.createElement('article'),d=document.createElement('details'),s=document.createElement('summary'),p=document.createElement('pre');s.textContent='#'+e.seq+' · '+e.kind+' · '+e.run_id;p.textContent=JSON.stringify(e.data,null,2);d.append(s,p);a.append(d);root.append(a)})}sel.onchange=()=>render(true);kind.onchange=()=>render(false);filter.oninput=()=>render(false);render(true);</script></html>'''.replace('DATA',encoded)
    (base/'trace_review.html').write_text(viewer,encoding='utf-8')
    readme='''# RetailAgent V2.1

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

官方环境固定原版Git提交，在独立 runtime/tau-bench-official 目录；原始工具、模拟用户和评分不改。具体提交及尝试结果见 results/v21/official_tau_01。发布包保留源码配置/证据与本项目Git bundle，第三方官方Git仓库不重复打包。

## 证据导航

- 架构与贡献：docs/V21_ARCHITECTURE.md。
- 固定提交、分组与统计口径：docs/V21_EVALUATION_PROTOCOL.md。
- 所有指标：results/v21/metrics.json；原始rows与traces在各批次目录。
- 交互Trace：results/v21/trace_review.html（本地打开，无外部脚本）。
- 共享库竞争与旧恢复回归：results/v21/offline_02/。
- 自动测试：results/v21/tests/final.xml；费用：cost_ledger.csv、cost_ledger_snapshot.json。
- 原交付文档：docs/v1/、docs/v2_release/；旧失败保留在results原目录及Git历史。

本轮不新增Multi-Agent、MCP、训练或分布式基础设施。详细已完成、未完成及受阻清单见证据报告。
'''
    readme=readme.replace('official_tau_01','official_tau_02').replace('results/v21/tests/final.xml','results/v21/tests/service_optimization.xml')
    (ROOT/'README.md').write_text(readme,encoding='utf-8')

if __name__=='__main__':main()
