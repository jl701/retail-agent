"""Standalone publication/export figures. Run in .venv-rl-report, CPU only."""
import json,os
from pathlib import Path
os.environ.setdefault('MPLCONFIGDIR',str(Path(__file__).resolve().parents[1]/'runtime/rl/mpl_config'))
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT=Path(__file__).resolve().parents[1];RESULTS=ROOT/'results/rl'

def rows(path):return [json.loads(s) for s in path.read_text(encoding='utf-8').splitlines() if s]

def main():
    result=json.loads((RESULTS/'comparison.json').read_text(encoding='utf-8'))
    out=RESULTS/'figures';out.mkdir(exist_ok=True)
    plt.rcParams.update({'font.size':10,'axes.spines.top':False,'axes.spines.right':False,'savefig.dpi':180})
    fig,axes=plt.subplots(1,3,figsize=(13.5,3.8),layout='constrained')
    for name,label,color in [('formal_sft_retry01','SFT','#2563eb'),('continued_sft','Continued SFT','#64748b')]:
        if not (RESULTS/name/'metrics.jsonl').exists():continue
        values=[r for r in rows(RESULTS/name/'metrics.jsonl') if 'loss' in r]
        axes[0].plot([r['step'] for r in values],[r['loss'] for r in values],label=label,color=color,alpha=.8)
    axes[0].set(xlabel='Optimizer step',ylabel='Completion-only loss',title='Supervised training');axes[0].legend()
    values=[r for r in rows(RESULTS/'formal_grpo/metrics.jsonl') if 'reward' in r]
    rewards=[r['reward'] for r in values];window=12
    smooth=[sum(rewards[max(0,i-window+1):i+1])/min(i+1,window) for i in range(len(rewards))]
    axes[1].scatter([r['step'] for r in values],rewards,s=7,alpha=.25,color='#059669',label='Observed group')
    axes[1].plot([r['step'] for r in values],smooth,color='#047857',label='12-group trailing mean')
    axes[1].set(xlabel='Optimizer step',ylabel='Verifiable reward',title='GRPO reward (training only)',ylim=(-1.05,1.05));axes[1].legend()
    arms=list(result['arms']);x=list(range(len(arms)))
    strict=[100*result['arms'][a]['overall']['strict_plan']['rate'] for a in arms]
    business=[100*result['arms'][a]['overall']['business_success']['rate'] for a in arms]
    axes[2].bar([i-.18 for i in x],strict,width=.36,label='Strict plan',color='#2563eb')
    axes[2].bar([i+.18 for i in x],business,width=.36,label='Business state',color='#059669')
    axes[2].set(xticks=x,xticklabels=[{'A':'Base','B':'SFT','C':'SFT+GRPO','D':'Extra SFT'}[a] for a in arms],
                ylabel='Passed (%)',ylim=(0,105),title='Frozen test: 96 graph families')
    axes[2].tick_params(axis='x',labelrotation=20);axes[2].legend()
    for i,(s,b) in enumerate(zip(strict,business)):
        axes[2].text(i-.18,s+1,f'{s:.1f}',ha='center',fontsize=8)
        axes[2].text(i+.18,b+1,f'{b:.1f}',ha='center',fontsize=8)
    fig.savefig(out/'training_and_test.png');fig.savefig(out/'training_and_test.pdf');plt.close(fig)

if __name__=='__main__':main()
