"""Conservative reuse of whole bounded traces with reset, a fixed observer and no cross-trace state."""
from itertools import product
from pathlib import Path
import sys,argparse,json
sys.path.insert(0,str(Path(__file__).resolve().parent))
from spec_only import keys,require,digest
from contrast import read

def index(plan):
    keys(plan,'protocol assertions environment independent')
    p=plan['protocol']
    env=plan['environment']
    keys(env,'runtime artifact build driver collector comparator oracle')
    require(all(env.values()) and type(plan['independent'])==bool,'缺少隔离判断或运行环境')
    cmds=p['actions']
    depth=p['maxSteps']
    require(type(depth)==int and 0<=depth<=40 and isinstance(cmds,dict) and cmds and
            sum(len(cmds)**i for i in range(depth+1))<=25000,'序列不适合直接穷举')
    space=[seq for n in range(depth+1) for seq in product(cmds,repeat=n)]
    expected=plan['assertions']
    keys(expected,'cases rules')
    refs={tuple(x['sequence']):x for x in expected['cases']}
    require(len(refs)==len(expected['cases']) and set(refs)==set(space),'预期重复或缺失')
    common={'environment':digest(env),'protocol':digest({k:x for k,x in p.items() if k!='actions'}),
            'rules':digest(expected['rules'])}
    rows={}
    for seq in space:
        ref=refs[seq]
        require([x['action'] for x in ref['steps']]==list(seq),'预期动作不一致')
        rows[seq]=dict(**common,commands=digest([[a,cmds[a]] for a in seq]),expected=digest(ref))
    return rows

def impact(prev,curr,receipt):
    a=index(prev)
    b=index(curr)
    keys(receipt,'plan result passed')
    require(receipt['plan']==digest(prev) and receipt['result'],'验收与旧计划不匹配')
    passed=set(map(tuple,receipt['passed']))
    require(passed<=set(a) and len(passed)==len(receipt['passed']),'旧验收包含额外或重复记录')
    keep=[]
    rerun=[]
    for seq,key in b.items():
        why=[]
        if not prev['independent'] or not curr['independent']:why.append('isolation')
        if seq not in passed:why.append('unverified')
        if seq in a:why.extend(k for k,value in key.items() if value!=a[seq][k])
        if why:rerun.append(dict(sequence=list(seq),because=why))
        else:keep.append(dict(sequence=list(seq),snapshot=digest(key)))
    out=dict(prior=receipt['result'],current=digest(curr),reuse=keep,run=rerun,
             retired=sorted(set(a)-set(b)),assumption='每条从相同初态开始，无跨条状态。动作含义只取决于已列命令、全局协议与环境。')
    out['seal']=digest(out)
    return out

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    for k in ('previous','current','receipt'):ap.add_argument(k,type=Path)
    ap.add_argument('--out',required=True,type=Path)
    a=ap.parse_args()
    try:
        result=impact(read(a.previous),read(a.current),read(a.receipt))
        with a.out.open('x',encoding='utf8') as f:json.dump(result,f,indent=2,ensure_ascii=False)
        print('reuse',len(result['reuse']),'run',len(result['run']))
    except (ValueError,KeyError,IndexError,TypeError,OSError,AttributeError) as exc:
        print('不能确定复用范围',exc,file=sys.stderr)
        sys.exit(2)
