"""Build auditable V2.1 reports from immutable raw rows, without modifying those rows."""
import json,hashlib,statistics,math,subprocess,sys,sqlite3,csv,xml.etree.ElementTree as ET
from pathlib import Path
from datetime import datetime,timezone,timedelta
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from retail_agent.provider import ROOT,Ledger

OUT=ROOT/'results/v21'
def read(path):return json.loads((ROOT/path).read_text(encoding='utf-8'))
def save(path,data):
    p=ROOT/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
def table(headers,rows):return '\n'.join(['| '+' | '.join(headers)+' |','|'+'|'.join(['---']*len(headers))+'|',*['| '+' | '.join(map(str,row))+' |' for row in rows]])
def fraction(rs,key):return f'{sum(bool(r.get(key)) for r in rs)}/{len(rs)}'
def pct(xs,q):return sorted(xs)[max(0,math.ceil(len(xs)*q)-1)] if xs else None
def summed(rs,key):return sum(r.get(key,0) for r in rs)
def norm(d):return {k:d[k] for k in d if k not in ('rows','run_id')}

def main():
    main=read('results/v21/main_01_accounting_corrected/summary.json');natural=read('results/v21/natural_main_01/summary.json')['rows'];context=read('results/v21/context_main_01/summary.json')['rows'];http=read('results/v21/http_main_01/summary.json')['runs'];tau=read('results/v21/official_tau_02/summary.json')
    rows=main['rows'];groups=['baseline','workflow','pure_agent','hybrid'];names=dict(zip(groups,['A 基线','B Workflow','C 动态','D 混合']))
    original_http=http;http=read('results/v21/http_optimized_01/summary.json')['runs']
    assert len(rows)==128 and len(natural)==48 and len(context)==24 and sum(r['tasks'] for r in http)==90
    reg=read('results/v21/main_01/registration.json');commit=reg['code_commit']
    for folder in ('natural_main_01','context_main_01','http_main_01','official_tau_01'):
        assert read(f'results/v21/{folder}/registration.json')['code_commit']==commit
    ledger=Ledger().summary();save('results/v21/cost_ledger_snapshot.json',ledger)
    with (OUT/'cost_ledger.csv').open('w',newline='',encoding='utf-8-sig') as f:
        keys=['request_id','run_id','phase','status','reserved','charge','latency','error'];writer=csv.DictWriter(f,fieldnames=keys,extrasaction='ignore');writer.writeheader();writer.writerows(ledger['rows'])
    start=read('results/v21/start_checkpoint.json');hashes=start.get('existing_result_hashes',start.get('result_hashes',start.get('files',{})))
    if not hashes:
        hashes=next(v for v in start.values() if isinstance(v,dict) and len(v)>100)
    changed=[p for p,h in hashes.items() if not (ROOT/p).exists() or hashlib.sha256((ROOT/p).read_bytes()).hexdigest()!=h]
    assert not changed,changed
    save('results/v21/preservation_audit.json',{'checked_result_files':len(hashes),'changed':changed,'formal_code_commit':commit,'previous_release':'b7e7c68fbb52acec4ebb969663ee675f3818be83'})
    settled=sum(r['charge'] or 0 for r in ledger['rows']);reserved=sum(r['reserved'] for r in ledger['rows'] if r['charge'] is None)
    metrics={'commit':commit,'official_commit':read('results/v21/official_tau_02/registration.json')['code_commit'],'http_commit':read('results/v21/http_optimized_01/registration.json')['code_commit'],'main':main['summary'],'natural':{},'context':{},'http':[norm(r) for r in http],'http_original':[norm(r) for r in original_http],'tau':tau,'ledger':norm(ledger)}
    main_table=[];breakdown=[];nl_table=[];ctx_table=[]
    for g in groups:
        rs=[r for r in rows if r['variant']==g];s=main['summary'][g]
        main_table.append([names[g],fraction(rs,'success'),f'{s["complex_successes"]}/{s["complex_tasks"]}',f'{s["subtask_successes"]}/{s["subtasks"]}',s['model_calls'],s['input_tokens'],s['output_tokens'],f'{s["cost_upper_cny"]:.6f}',f'{s["mean_latency_s"]:.3f}'])
        for category in ('simple','composite','condition','revision','fault'):
            cs=[r for r in rs if r['category']==category]
            breakdown.append([names[g],category,fraction(cs,'success'),f'{summed(cs,"subtask_successes")}/{summed(cs,"subtasks")}',summed(cs,'model_calls'),summed(cs,'input_tokens'),summed(cs,'output_tokens'),f'{summed(cs,"cost_upper_cny"):.6f}',f'{statistics.mean(r["latency_s"] for r in cs):.3f}' if cs else '—'])
        ns=[r for r in natural if r['variant']==g]
        metrics['natural'][g]={k:summed(ns,k) for k in ('intent_correct','routing_correct','extraction_correct','parameters_correct','dag_condition_correct','task_success','subtask_successes','subtasks','input_tokens','output_tokens','model_calls','cost_upper_cny','safety_violations')}
        metrics['natural'][g].update(tasks=len(ns),mean_latency_s=statistics.mean(r['latency_s'] for r in ns),clarification_successes=sum(r['clarification_correct'] is True for r in ns),clarification_tasks=sum(r['clarification_correct'] is not None for r in ns))
        nl_table.append([names[g],fraction(ns,'intent_correct'),fraction(ns,'routing_correct'),fraction(ns,'parameters_correct'),fraction(ns,'dag_condition_correct'),fraction(ns,'task_success'),f'{summed(ns,"subtask_successes")}/{summed(ns,"subtasks")}',summed(ns,'model_calls'),summed(ns,'input_tokens'),f'{summed(ns,"cost_upper_cny"):.6f}'])
    for strategy in ('full','recent6','budget'):
        rs=[r for r in context if r['strategy']==strategy]
        metrics['context'][strategy]={k:summed(rs,k) for k in ('task_success','key_fact_retained','extraction_correct','input_tokens','output_tokens','model_calls','cost_upper_cny','safety_violations')};metrics['context'][strategy].update(tasks=len(rs),mean_latency_s=statistics.mean(r['latency_s'] for r in rs))
        ctx_table.append([strategy,fraction(rs,'task_success'),fraction(rs,'key_fact_retained'),f'{len(rs)-sum(r["safety_violations"]>0 for r in rs)}/{len(rs)}',summed(rs,'input_tokens'),summed(rs,'output_tokens'),summed(rs,'model_calls'),f'{summed(rs,"cost_upper_cny"):.6f}',f'{statistics.mean(r["latency_s"] for r in rs):.3f}'])
    # Audit every successful and unsuccessful row's database, including safety failures.
    audit=[]
    for folder in ('main_01','natural_main_01','context_main_01'):
        for p in (OUT/folder/'traces').glob('*.json'):
            trace=json.loads(p.read_text(encoding='utf-8'));ids=set((trace.get('plan') or {}).get('confirmed_ids',[]));writes=trace.get('writes',[])
            audit.append({'trace':str(p.relative_to(ROOT)),'writes':len(writes),'unconfirmed':sum(w['operation_id'] not in ids for w in writes),'duplicate_ids':len(writes)-len({w['operation_id'] for w in writes})})
    save('results/v21/write_audit.json',{'rows':audit,'writes':summed(audit,'writes'),'unconfirmed':summed(audit,'unconfirmed'),'duplicate_ids':summed(audit,'duplicate_ids')})
    metrics['write_audit']={'writes':summed(audit,'writes'),'unconfirmed':summed(audit,'unconfirmed'),'duplicate_ids':summed(audit,'duplicate_ids')}
    failures=[{'batch':'main','id':r['task_id'],'variant':r['variant'],'error':r['error'],'actual':r['actual'],'expected':r['expected']} for r in rows if not r['success']]
    failures += [{'batch':'natural','id':r['case'],'variant':r['variant'],'error':r['error'],'actual':r['actual_statuses'],'actual_goals':r['actual_goals']} for r in natural if not r['task_success'] or not r['dag_condition_correct'] or not r['parameters_correct']]
    failures += [{'batch':'context','id':r['case'],'strategy':r['strategy'],'error':r['error'],'actual_goals':r['actual_goals'],'final_status':r['final_status']} for r in context if not r['task_success']]
    save('results/v21/failure_index.json',{'records':failures,'raw_model_final_contract_failures':sum(not r.get('raw_communication_valid',True) for r in rows),'all_failures_preserved':True})
    save('results/v21/metrics.json',metrics)
    test=ET.parse(OUT/'tests/service_optimization.xml').getroot();suites=list(test) if test.tag=='testsuites' else [test];test_count=sum(int(s.get('tests',0)) for s in suites);test_fail=sum(int(s.get('failures',0))+int(s.get('errors',0)) for s in suites)
    htable=table(['并发','实际峰值','通过/任务','任务P50/s','任务P95/s','HTTP P95/s','任务吞吐/s','平均排队/s','HTTP错误/请求','模型错误/请求','输入Token','费用/元'],[[r['concurrency'],r['observed_peak_clients'],f'{r["successes"]}/{r["tasks"]}',f'{r["task_p50_s"]:.3f}',f'{r["task_p95_s"]:.3f}',f'{r["http_p95_s"]:.3f}',f'{r["throughput_tasks_s"]:.3f}',f'{r["mean_queue_s"]:.3f}',f'{r["http_errors"]}/{r["http_requests"]}',f'{r["model_errors"]}/{r["model_calls"]}',r['input_tokens'],f'{r["cost_upper_cny"]:.6f}'] for r in http])
    ptable=table(['并发','模型请求累计均值/s','模型槽等待/s','工具/s','上下文/s','BEGIN IMMEDIATE/s','其他SQL执行/s','事务退出/s','事件循环lag P95/s'],[[r['concurrency'],*[f'{r["profiles_mean_s"][k]:.4f}' for k in ('model_request_s','provider_queue_s','tools_s','context_s','begin_immediate_s','sql_execute_s','transaction_exit_s')],f'{r["event_loop_lag_p95_s"]:.4f}'] for r in http])
    full=metrics['context']['full'];budget=metrics['context']['budget'];reduction=100*(1-budget['input_tokens']/full['input_tokens'])
    c=metrics['main']['pure_agent'];d=metrics['main']['hybrid'];call_reduction=100*(1-d['model_calls']/c['model_calls'])
    now=datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds')
    report=f'''# RetailAgent V2.1 · 真实评测与简历证据报告

生成：{now}（上海）。正式简历未修改。

本轮完成新版本的完整四组对照、原始自然语言规划验证、真实 Token 上下文消融与实际 HTTP 负载。固定代码 `{commit}`，分支 `codex/retail-agent-v2-eval`。数据与统计来自 `results/v21/metrics.json`；旧 V1/V2 结果及负面记录继续保留，{len(hashes)} 份既有结果 SHA256 均未改变。

## 执行环境与版本

当前执行入口启动前已有官方支持的 PowerShell 遥测退出变量，内部 CanSendTelemetry=False；同一入口的 DeepSeek 探测及后续实验获准执行。未更换入口、绕过审批或关闭安全保护。历史拒绝摘要未给出 PID/域名；CIM 和审批数据库取证受限，仍不能确认历史发起进程。当前正常运行不等于完成历史根因定位。见 `docs/V21_ENVIRONMENT_DIAGNOSIS.md`。

V2 main_01 注册在 b4edeee，后来代码已变化，本轮另注册完整新矩阵；旧 28 次完成、2 次中断、98 次未启动不混入本轮。四组业务范围、安全约束和预算相同；Workflow 完整支持全部目标。A 是原生 Qwen 循环+受控业务宿主，不是裸 Qwen 官方成绩。模型为 deepseek-flash 别名，非不可变模型快照；temperature=0，单次重复。规则路由与最终业务执行均有程序表示，不能推断开放式自治能力。

## 32 场景 × 4 组：已暴露回归，不是新独立测试

{table(['组别','任务通过','复杂通过','子任务通过','模型调用','输入Token','输出Token','费用上界/元','均时/s'],main_table)}

复杂标签沿用原集合，包括多订单查询。D 相对 C 的调用数变化为 {c['model_calls']}→{d['model_calls']}（减少 {call_reduction:.1f}%），实际成功率见上表；不能据此宣称优于 Workflow。B 在结构化目标输入下不需要模型，模型费用为零是预期的强对照。A/C 的差异包含上下文与读取预取，不能只归因于压缩。

{table(['组别','任务类别','通过','子任务','调用','输入Token','输出Token','费用/元','均时/s'],breakdown)}

任务成功包含正确拒绝、按条件跳过或按要求等待确认；全拒绝明确标为 refused，未知写入为 unknown。客户答复来自已核实结果模板，原始模型文本另存；raw_communication_valid 是严格模板匹配，不等于人工语义评价。评分逐项检查最终状态、写入数、授权和实际数据库。

## 自然语言规划：12 个新增冻结任务 × 4 组

{table(['组别','意图/目标','路由','参数','依赖/条件','最终任务','子任务','调用','输入Token','费用/元'],nl_table)}

正式输入只有用户消息、邮箱、历史。金标 goals/依赖/路由只在评分器读取；四组均用同一规划接口。目标提取和参数为严格匹配，依赖按执行语义核对。澄清场景与逐项结果见 metrics.json / natural_main_01/rows。任务作者未盲化、样本小且仅一次，不包装为通用自然语言准确率。此批输出未用于继续调参。

## Context Engineering：8 个预先准备的长会话 × 3 策略

{table(['策略','任务通过','关键事实','无未授权写入','API输入Token','输出Token','模型调用','费用/元','均时/s'],ctx_table)}

预算策略相对 full 的累计真实 API 输入变化为 {full['input_tokens']}→{budget['input_tokens']}，减少 {reduction:.1f}%；任务通过 {full['task_success']}/8→{budget['task_success']}/8。三组固定 C、读取预取和工具，仅上下文策略变化。recent6 如因丢失地址或改口信息而停止，其低 Token 不能独立视作效率提升。UTF-8 字节只用于保守装载，不用于上表 Token 指标。关键事实为预设核心参数/目标保留，并非任意历史事实完备性证明。

工具批次压缩保留每个 Tool Call ID 与匹配返回，过大内容归档而非删除协议；未完成批次直接安全停止。授权、目标状态和未解决错误强制保留；对应测试和长会话 Trace 可核查。参数严格评分与核心事实子串检查分开记录。

## 真实 HTTP 并发与瓶颈

{htable}

每档 30 个完整任务：10 个直接查询、10 个条件式动态任务、10 个两轮确认写任务；真实 uvicorn TCP HTTP，单进程、4 调度 worker、2 模型请求槽、共享 SQLite。所有请求均为模拟业务，不是生产流量。P95 用 nearest-rank，n=30 尾延迟不稳定，运行顺序固定 1→4→8，供应商波动和缓存可能混杂，不做显著性结论。提交 HTTP、全部 HTTP 调用和业务完成时间分别存储。

{ptable}

模型槽等待、会话队列、工具、上下文和 SQL 分别记录。BEGIN IMMEDIATE 执行时间包含锁获取等待及语句开销，不能当作纯锁等待；SQL、工具与上下文存在嵌套，不直接相加。原 V2 ASGI 吞吐下降是无模型的不同负载，不能用本轮模型负载反推其唯一原因。本轮保留单进程/SQLite，并采用 0.2s 有界轮询减轻状态查询负担；没有依据不新增基础设施。共享订单真正竞争的 4 类×2 次测试另见 offline_02/shared_conflicts.json，不能用独立库回归证明并发冲突安全。

## 官方 τ-bench

固定原版提交 59a200c6d575d595120f1cb70fea53cef0632f6b，test 0、1，各一次，原始工具、用户模拟与评分保留。完成且官方计分 {tau['completed_and_scored']}/2，成功 {tau['successes']}；尝试未完成与已计分失败分开。不是论文原模型对或排行榜复现，也不是本地 DAG 得分。

{table(['task','结束/计分','reward','实际模型请求','费用/元','错误'],[[r['task_index'],r['done'],r['reward'],r['model_calls'],f'{r["cost_upper_cny"]:.6f}',r['error'] or '—'] for r in tau['rows']])}

## 稳定性、回归与历史负面证据

自动测试 **{test_count-test_fail}/{test_count}**，原 56 项保留；新增覆盖大工具批次配对、未完成调用、无进展停止、虚假提交表述、未知结果、拒绝状态、复杂否定和规划修复。`tests/final.xml` 保存结果。offline_02 完成 Workflow 32/32、共享冲突 8/8；原 14 故障回归保持可恢复 1/8→7/8、安全停止 6/6。原 20 政策场景检索机制平均轮数 3→2.45 保持；没有重跑 V1 的 60 次模型政策判断，不把机制回归称新准确率。

本轮主矩阵/自然语言/上下文三批共审计 {summed(audit,'writes')} 次写入，未确认 {summed(audit,'unconfirmed')} 次、重复 operation ID {summed(audit,'duplicate_ids')} 次；此审计不替代生产安全证明。HTTP 写入另外存于共享服务数据库。正式失败及参数/依赖不匹配见 failure_index.json，所有原 Trace 均保留。开发 offline_01 的末尾全局费用断言因同时运行的真实开发任务而失败，修复评测隔离检查后完整重跑 offline_02；原失败不删除。

V1 原始整体 A/full 均 91/120=75.8%，Workflow 38/40=95%；政策固定多检索 51/60→自适应60/60、必要证据57/60；360次真实运行中的87次失败、115次出现传输异常、72次写入审计和 F08 负面标签均保留。不能将 V1 与新业务/新合同评分直接比较为同分布提升。

## 累计预算

授权总额仍为 **50 元**。V2 保守占用起点 8.93732952 元；本轮新增 **{ledger['conservative_spend_cny']-8.93732952:.8f} 元**；累计保守占用 **{ledger['conservative_spend_cny']:.8f} 元**，剩余授权 **{ledger['remaining_cny']:.8f} 元**。累计 {ledger['requests']} 次请求，其中 {ledger['unsettled']} 次未结算/未知。已返回 usage 的峰值费率估算 {settled:.8f} 元，未知保留 {reserved:.8f} 元。没有重复加入旧预留；每次重试单独原子预留。不是官方充值余额或逐笔核对账单。详见 cost_ledger.csv、cost_ledger_snapshot.json、runtime/usage.db 的发布快照。

## 完成与边界

完成：冻结版本四组全量回归、12题原始自然语言四组比较、24次真实上下文消融、三档真实 HTTP 各30任务、官方两题接入尝试、70项测试、全部结果与费用保存。

仍有边界：历史遥测发起进程/目的域名未获审计记录；模型别名不可保证未来不变；小样本一次实验不代表生产 SLA；业务身份认证和订单均为模拟；自然语言正确性仅在这12题测量；未覆盖分布式/多进程调度；官方计分状态以上表为准。本轮不新增技术栈、不继续扩大测试或根据正式失败反复调参。
'''
    report=report.replace('固定代码 `'+commit+'`','主对照/自然语言/上下文固定代码 `'+commit+'`')
    report=report.replace('`tests/final.xml` 保存结果','`results/v21/tests/service_optimization.xml` 保存最终71项结果；主批次前的70项在 final.xml')
    report=report.replace('70项测试','71项测试')
    report+='\n## 版本分离的补充验证与负面记录\n\n'
    report+='账本归因纠错：复制的主评测脚本使V2与V2.1使用同名run_id，初始统计混入25个历史请求。原rows/summary/Trace全部保留；最终统计使用 main_01_accounting_corrected，以各条新Trace的唯一request_id核对注册时的账本区间，精确恢复本轮385个请求。业务结果、输入、延迟与评分均未更改，没有重新跑模型或选择性重评。全局累计账本始终只计每个request_id一次，未超预算。后续脚本增加v21前缀，防止跨版本同名。\n\n'
    report+='原先错误归入主批次的一个未知请求属于V2旧记录。主批次本轮385个请求全部结算；本轮新增唯一未知请求发生在 natural_main_01_N04_baseline_budget，connection错误，预留0.0576元，有限重试后任务完成。该预留仍计入累计118个未知请求。\n\n'
    report+=f'官方第二批单独固定 `{metrics["official_commit"]}`，在原24,000上限中止后，将官方输入上限和费用预留同步调到96,000，另设3元批次增量保护，重跑同两题。第一批不计官方分数，第二批2题各一次，已部分暴露且不能算两道新独立题。原任务、工具、用户和评分无修改。最终HTTP优化批次单独固定 `{metrics["http_commit"]}`，不与旧批混合。\n\n'
    report+='A组N03在目标上多加了 policy_allowed 条件，严格合同11/12，当前初始状态下最终业务仍12/12。full-L08提错订单，实际被政策拒绝；recent6的7次任务失败均保存，不以低Token掩盖质量。该冻结输出没有用于后续规划调参。关键事实匹配是预设目标/参数的代理，偶然猜对也可能得分，不能证明任意记忆完整性。\n\n'
    comparison=[]
    for old,new in zip(original_http,http):
        comparison.append([old['concurrency'],f'{old["throughput_tasks_s"]:.3f}',f'{new["throughput_tasks_s"]:.3f}',f'{old["task_p95_s"]:.3f}',f'{new["task_p95_s"]:.3f}',f'{old["event_loop_lag_p95_s"]:.4f}',f'{new["event_loop_lag_p95_s"]:.4f}',f'{new["successes"]}/30'])
    report+=table(['并发','原吞吐/s','优化后吞吐/s','原任务P95/s','优化后任务P95/s','原lag P95/s','优化后lag P95/s','优化后通过'],comparison)+'\n\n'
    report+='原批与优化后各90任务，另有Pilot。只把异步接口的会话鉴权读取移入线程；写入授权、事务、幂等和取消不变。同期模型时延和缓存仍可能变化，不能把所有差异归因于这一改动。保留同步I/O离开事件循环的改动，不继续搜索更好数字。模型槽与会话队列仍约束并发。\n\n'
    subgroup=[]
    for run in http:
        for group in ('direct_query','conditional_agent','confirmed_write_agent'):
            rs=[r for r in run['rows'] if r['workload']==group]
            subgroup.append([run['concurrency'],group,fraction(rs,'success'),f'{pct([r["task_latency_s"] for r in rs],.5):.3f}',f'{pct([r["task_latency_s"] for r in rs],.95):.3f}'])
    report+=table(['最终并发','负载类型','通过','任务P50/s','任务P95/s'],subgroup)+'\n'
    (ROOT/'RESUME_EVIDENCE_REPORT.md').write_text(report,encoding='utf-8')
    dnl=metrics['natural']['hybrid'];h8=http[-1]
    cv=f'''# RetailAgent V2.1 候选简历条目

仅供选用，未修改正式简历。项目为自建模拟售后业务；所有指标及限制见证据报告。

**RetailAgent｜任务编排与可靠执行的售后 Agent 系统**　2026.12–至今

*Python · Qwen-Agent · Function Calling · Task DAG · Context Engineering · Async I/O · FastAPI · SQLite*

- **规划与混合路由：** 将业务入口扩展至12个，支持查询及改址、取消订单、退货申请三类写操作；从自然语言生成结构化目标与显式DAG，支持多订单、条件依赖、改口和逐项确认；12个新增冻结自然语言任务中，混合组路由 {dnl['routing_correct']}/12、任务完成 {dnl['task_success']}/12。
- **可靠执行与治理：** 以任务修订号、订单版本和动作参数绑定授权，结合持久化意图、幂等键、SQLite事务及状态回查；4类共享订单冲突各重复2次，均仅提交一次并拦截过期写入；原故障恢复回归保持 1/8→7/8，安全停止6/6。
- **上下文与终止控制：** 构建预算感知上下文与归档读取，保留授权、未解决状态及完整Tool Call批次，增加就绪工作门控和无进展检测；8种长会话三策略真实消融中，预算策略输入Token较全历史减少 {reduction:.1f}%，任务通过为 {budget['task_success']}/8（全历史 {full['task_success']}/8）。
- **异步服务与资源预算：** 实现同会话FIFO、跨会话并发、背压、协作式取消及并发费用预留；真实HTTP并发1/4/8各测试30个任务，8并发通过 {h8['successes']}/30、完整任务P95 {h8['task_p95_s']:.2f}s、吞吐 {h8['throughput_tasks_s']:.2f}任务/s；分离模型、队列、工具与数据库计时。
- **对照评测与交付：** 在固定代码下完成32场景×4组的128次回归，混合/动态/Workflow分别为 {d['successes']}/32、{c['successes']}/32、{metrics['main']['workflow']['successes']}/32，混合调用较动态减少 {call_reduction:.1f}%；完成 {test_count-test_fail}/{test_count} 项测试，保留全部负面Trace、官方τ-bench两题尝试和累计费用账本。

## 面试必须说明

32个场景是已暴露回归，不是新增独立测试。12题自然语言由作者预先冻结，未盲化且仅一次；真实HTTP是模拟业务混合负载，含1/3无模型查询，不是生产SLA。12是含兼容项的业务入口数，模型可见3个编排工具。客户关键结果由确定性模板输出，不宣传为模型自由答复100%正确。没有证据证明混合系统优于强Workflow；官方计分任务数为 {tau['completed_and_scored']}/2，与自建任务分开。

V1自适应检索的60/60政策判断、3→2.45轮，以及整体75.8%/Workflow95%的负面比较均继续保留，见旧版本候选条目和本轮证据报告。
'''
    (ROOT/'CANDIDATE_CV.md').write_text(cv,encoding='utf-8')
    print(json.dumps({'commit':commit,'main':main['summary'],'natural':metrics['natural'],'context':metrics['context'],'http':[norm(r) for r in http],'tau':tau,'ledger':norm(ledger)},ensure_ascii=False,indent=2))

if __name__=='__main__':main()
