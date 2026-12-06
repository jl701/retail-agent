"""Training-only paraphrases, shared by GRPO and continued-SFT comparator.

Never accesses development/test inputs. Known substitutions preserve each
authored action, condition and dependency; labels remain program-generated.
"""
from .common import DATA,read_jsonl,json_text,dump,sha
from .verifier import structure_fingerprint

def main():
    target=DATA/'grpo_language.jsonl'
    if target.exists():raise SystemExit('Refusing overwrite training paraphrases')
    rows=read_jsonl(DATA/'grpo.jsonl')
    for c in rows:
        text=c['input']['message']
        for g in c['gold']['goals']:
            oid=g['order_id']
            text=text.replace(f'查一下{oid}的状态',f'{oid}目前进行到哪一步了，我只想了解情况')
            text=text.replace(f'把{oid}的收货地址改为',f'{oid}这笔请更换配送地点，新地点是')
            text=text.replace(f'取消{oid}',f'{oid}不要继续履约了，我要撤销这笔订单')
            text=text.replace(f'为{oid}申请退货，原因为',f'{oid}不是取消订单，而是办理退货申请，理由填写')
            text=text.replace(f'咨询{oid}的退货规则，不提交申请',f'我只是想了解{oid}退货的规定，请不要真正提交退货申请')
        text=text.replace('只在第1项成功完成的情况下才做这项','第1项必须先办成功，这一项才能继续')
        text=text.replace('只在第1项被政策拒绝的情况下才做这项','第1项若被政策拒绝才启动这一项，否则这一项不要办')
        text=text.replace('只在第1项因条件不符被跳过的情况下才做这项','第1项如果因为条件不符没有执行，再启动这一项；其他情况不要做这一项')
        c['input']['message']=text
        c['id']=c['id'].replace('grpo_','grpo_language_')
        c['source']='programmatic_verified_v3_training_paraphrase'
        c['template_family']='train_paraphrase:'+c['category']
    target.write_text(''.join(json_text(c)+'\n' for c in rows),encoding='utf-8')
    dump(DATA/'grpo_language_manifest.json',{'source_sha256':sha(DATA/'grpo.jsonl'),
        'file_sha256':sha(target),'generator_sha256':sha(__file__),'count':len(rows),
        'graph_families':len({c['graph_family'] for c in rows}),
        'scope':'Training only, same graph families and labels, no development/test reads. Used equally by C and D.',
        'labels':'Program-generated; no human review claimed.'})
    print('Prepared',len(rows),'training-only GRPO/continued-SFT prompts')

if __name__=='__main__':main()
