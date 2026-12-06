"""Offline release checks and concrete limitations. Never issue model requests."""
import json,sqlite3,sys,hashlib,subprocess,shutil,tempfile
from pathlib import Path
from html.parser import HTMLParser
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'results/v21'

def main():
    audits=[]
    for name in ('http_main_01','http_optimized_01'):
        with sqlite3.connect(ROOT/'runtime/v21'/name/'http.db') as db:
            assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
            plans=[json.loads(r[0]) for r in db.execute('SELECT state FROM plans')];ids={x for p in plans for x in p['confirmed_ids']}
            writes=list(db.execute('SELECT operation_id,order_id FROM writes'));tasks=[json.loads(r[0]) for r in db.execute('SELECT state FROM tasks')]
            auth={t['authorization']['proposal_id']:t for t in tasks if t.get('authorization')}
            invalid=[]
            for op,oid in writes:
                task=auth.get(op)
                if op not in ids or not task or task['proposal']['order_id']!=oid or task['authorization']['revision']!=task['revision']:invalid.append(op)
            assert not invalid and len(writes)==30 and len({r[0] for r in writes})==30
            audits.append({'batch':name,'plans':len(plans),'writes':len(writes),'unconfirmed_or_wrong_version':invalid,'unique_operations':len({r[0] for r in writes}),'sqlite_integrity':'ok'})
    path=OUT/'trace_review.html';text=path.read_text(encoding='utf-8')
    class Parser(HTMLParser):
        def __init__(self):super().__init__();self.ids=[];self.external=[]
        def handle_starttag(self,tag,attrs):
            attrs=dict(attrs)
            if 'id' in attrs:self.ids.append(attrs['id'])
            if tag in ('script','iframe','img') and attrs.get('src'):self.external.append(attrs['src'])
    parser=Parser();parser.feed(text);assert len(parser.ids)==len(set(parser.ids)) and not parser.external
    embedded=text.split('const traces=',1)[1].split(';const sel=',1)[0];traces=json.loads(embedded)
    assert len(traces)==9 and all(t.get('events') for t in traces)
    for t in traces:assert (ROOT/t['path']).exists()
    syntax='not_run_node_unavailable'
    if shutil.which('node'):
        script=text.split('<script>',1)[1].split('</script>',1)[0]
        with tempfile.TemporaryDirectory(prefix='retailagent_static_') as temp:
            js=Path(temp)/'trace_syntax.js';js.write_text(script,encoding='utf-8')
            subprocess.run(['node','--check',str(js)],check=True,capture_output=True);syntax='passed_node_check'
    receipt={'http_write_audits':audits,'trace_cases':len(traces),'trace_events':sum(len(t['events']) for t in traces),
             'html_structure':'passed','embedded_data':'passed','external_assets':parser.external,'javascript_syntax':syntax,
             'visual_review':'BLOCKED: browser URL security policy rejected local file:// protocol. No alternate browser, server or rendering workaround used.',
             'trace_sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    (OUT/'final_checks.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
    metrics=json.loads((OUT/'metrics.json').read_text(encoding='utf-8'))
    text=(ROOT/'RESUME_EVIDENCE_REPORT.md').read_text(encoding='utf-8')
    text+='\n## 最终核验补充\n\n'
    text+='HTTP原批与优化批各30次实际取消写入，均通过共享库完整性、operation唯一性、已确认方案、订单及授权修订号核验，详见 final_checks.json。主对照/自然语言/上下文的145次写入另有独立审计，不能将模拟用户确认等同于真实用户意图永远正确。\n\n'
    s=metrics['main'];text+=f'主回归单任务保守成本：A {s["baseline"]["cost_upper_cny"]/32:.6f} 元，B 0 元，C {s["pure_agent"]["cost_upper_cny"]/32:.6f} 元，D {s["hybrid"]["cost_upper_cny"]/32:.6f} 元；包含未知请求预留，费用差异也可能受缓存影响。\n\n'
    text+='最后一项鉴权I/O线程化没有证明尾延迟改善：8并发P95从8.877s升至10.266s，吞吐1.307→1.325任务/s；事件循环lag P95从0.213s降至0.182s，但单次小样本及供应商波动不能支持因果结论。保留此负面结果，停止继续调参。\n\n'
    text+='Trace HTML已完成结构、嵌入数据和源码语法检查；浏览器安全策略拒绝本地file://预览，未尝试绕路，页面视觉/交互验收未完成。该限制不改变已完成的实际HTTP压测结果。\n'
    (ROOT/'RESUME_EVIDENCE_REPORT.md').write_text(text,encoding='utf-8')
    print(json.dumps(receipt,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
